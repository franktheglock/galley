"""PDF → Markdown via a vision language model (local OpenAI-compat or OpenRouter)."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import time
from typing import Any, AsyncIterator, Literal

import httpx
import pypdfium2 as pdfium
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from heal import HEAL_SYSTEM, heal_markdown

OPENROUTER_URL = "https://openrouter.ai/api/v1"

SYSTEM_PROMPT = """You transcribe a scanned page into Markdown. You are not an assistant.

Output the page text as Markdown and nothing else.
Forbidden:
- commentary, analysis, opinions, summaries, captions about the page
- greetings, preambles, closings ("here is", "this page shows", "note that")
- markdown fences around the whole answer
- HTML comments
- thinking, reasoning, or explanations

Allowed: the document's own headings, lists, tables, emphasis, code, math, and exact numbers.
Tables MUST be GitHub pipe tables, like:
| Col A | Col B |
| --- | --- |
| val | val |
Never use <fcel>, <nl>, HTML tables, or any custom cell tags.
Unreadable glyphs: best-effort transcription. Do not invent sections that are not on the page.
Ignore scanner noise, punch holes, and page edges.
"""

USER_PROMPT = (
    "Transcribe page {page} of {total}. "
    "Return only the Markdown of the visible text. No other words."
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PDF2MD_", extra="ignore")

    provider: Literal["local", "openrouter"] = "local"
    base_url: str = "http://192.168.1.129:8084/v1"
    model: str = "Qwen3.5-2B"
    api_key: str = ""
    concurrency: int = 2
    dpi: int = 144
    jpeg_quality: int = 82
    # API quality tiers: which server-side model each maps to
    fast_model: str = "lfm2.5-vl-1.6b"
    high_quality_model: str = "lfm2.5-vl-3b"
    fast_dpi: int = 144
    high_quality_dpi: int = 200


settings = Settings()
app = FastAPI(title="Galley", version="1.0.0")
app.mount("/static", StaticFiles(directory="static"), name="static")


class JobOptions(BaseModel):
    provider: Literal["local", "openrouter"] = Field(default_factory=lambda: settings.provider)
    base_url: str = Field(default_factory=lambda: settings.base_url)
    model: str = Field(default_factory=lambda: settings.model)
    api_key: str = Field(default_factory=lambda: settings.api_key)
    concurrency: int = Field(default=settings.concurrency, ge=1, le=16)
    dpi: int = Field(default=settings.dpi, ge=72, le=300)
    jpeg_quality: int = Field(default=settings.jpeg_quality, ge=50, le=95)
    heal: bool = True

    @model_validator(mode="after")
    def fill_blanks(self) -> "JobOptions":
        if not (self.base_url or "").strip():
            self.base_url = settings.base_url if self.provider == "local" else OPENROUTER_URL
        if not (self.model or "").strip():
            self.model = settings.model
        return self


def _openai_root(opts: JobOptions) -> str:
    if opts.provider == "openrouter":
        return OPENROUTER_URL
    base = (opts.base_url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/completions", "/models"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
    while base.endswith("/v1/v1"):
        base = base[:-3]
    return base


def _endpoint(opts: JobOptions) -> tuple[str, dict[str, str]]:
    root = _openai_root(opts)
    v1 = root if root.endswith("/v1") else f"{root}/v1"
    url = f"{v1}/chat/completions"
    headers: dict[str, str] = {}
    if opts.provider == "openrouter":
        headers = {
            "Authorization": f"Bearer {opts.api_key}",
            "HTTP-Referer": "http://localhost:8765",
            "X-Title": "Galley PDF2MD",
        }
    elif opts.api_key:
        headers["Authorization"] = f"Bearer {opts.api_key}"
    return url, headers


def _model_list_urls(opts: JobOptions) -> list[str]:
    root = _openai_root(opts)
    urls: list[str] = []
    if root.endswith("/v1"):
        urls.append(f"{root}/models")
        urls.append(f"{root[:-3]}/models")
    else:
        urls.append(f"{root}/v1/models")
        urls.append(f"{root}/models")
    seen: set[str] = set()
    out: list[str] = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def render_pages(pdf_bytes: bytes, dpi: int, jpeg_quality: int) -> list[bytes]:
    doc = pdfium.PdfDocument(pdf_bytes)
    scale = dpi / 72.0
    out: list[bytes] = []
    try:
        for i in range(len(doc)):
            page = doc[i]
            bitmap = page.render(scale=scale, rev_byteorder=True)
            pil = bitmap.to_pil()
            if pil.mode != "RGB":
                pil = pil.convert("RGB")
            # Cap long edge so payloads stay small for local VLMs
            max_edge = 1600
            w, h = pil.size
            if max(w, h) > max_edge:
                ratio = max_edge / max(w, h)
                pil = pil.resize((int(w * ratio), int(h * ratio)), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            pil.save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
            out.append(buf.getvalue())
    finally:
        doc.close()
    return out


_PREAMBLE = re.compile(
    r"^(?:sure[,.]?\s+|here(?:'s| is)\s+(?:the\s+)?(?:markdown|transcription|text)[:.\s]*|"
    r"this page (?:shows|contains|is)[:.\s]*|the (?:document|page) (?:shows|contains|reads)[:.\s]*|"
    r"below is[:.\s]*|output[:.\s]*|markdown[:.\s]+)+",
    re.I,
)
_CLOSING = re.compile(
    r"\n+(?:let me know.*|if you (?:need|want).*|i (?:can|hope|notice).*)\s*$",
    re.I,
)


def _fcel_to_gfm(text: str) -> str:
    if re.search(r"<fcel>", text, re.I) is None:
        return text
    text = re.sub(r"<nl>", "\n", text, flags=re.I)
    lines = text.split("\n")
    out: list[str] = []
    buf: list[str] = []

    def cells(line: str) -> list[str]:
        parts = re.split(r"<fcel>", line, flags=re.I)
        if line.lstrip().lower().startswith("<fcel>"):
            parts = parts[1:]
        return [p.strip() for p in parts]

    def flush() -> None:
        nonlocal buf
        if not buf:
            return
        rows = [cells(line) for line in buf]
        rows = [r for r in rows if r]
        buf = []
        if not rows:
            return
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]

        def esc(c: str) -> str:
            return c.replace("|", "\\|").replace("\n", " ")

        out.append("| " + " | ".join(esc(c) for c in rows[0]) + " |")
        out.append("| " + " | ".join("---" for _ in range(width)) + " |")
        for r in rows[1:]:
            out.append("| " + " | ".join(esc(c) for c in r) + " |")

    for line in lines:
        if re.search(r"<fcel>", line, re.I):
            buf.append(line)
        elif not line.strip() and buf:
            continue
        else:
            flush()
            out.append(line)
    flush()
    return "\n".join(out)


def _strip_fences(text: str) -> str:
    t = text.strip()
    t = re.sub(r"<think>[\s\S]*?</think>", "", t, flags=re.I)
    t = re.sub(r"<thought>[\s\S]*?</thought>", "", t, flags=re.I)
    t = re.sub(r"<!--[\s\S]*?-->", "", t)
    if t.startswith("```"):
        t = re.sub(r"^```(?:markdown|md)?\s*", "", t, flags=re.I)
        t = re.sub(r"\s*```$", "", t)
    t = t.strip()
    t = _PREAMBLE.sub("", t).strip()
    t = _CLOSING.sub("", t).strip()
    t = _fcel_to_gfm(t)
    return t


def _delta_text(obj: dict[str, Any]) -> str:
    choices = obj.get("choices") or [{}]
    ch0 = choices[0] if choices else {}
    delta = ch0.get("delta") or {}
    piece = delta.get("content")
    if piece is None:
        msg = ch0.get("message") or {}
        piece = msg.get("content")
    if isinstance(piece, list):
        piece = "".join(
            p.get("text", "") if isinstance(p, dict) else str(p) for p in piece
        )
    return str(piece or "")


async def transcribe_page(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    model: str,
    jpeg: bytes,
    page: int,
    total: int,
    on_delta: Any | None = None,
) -> str:
    b64 = base64.b64encode(jpeg).decode("ascii")
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0,
        "max_tokens": 4096,
        "stream": True,
        "chat_template_kwargs": {"enable_thinking": False},
        "enable_thinking": False,
        "reasoning": False,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": USER_PROMPT.format(page=page, total=total)},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                    },
                ],
            },
        ],
    }
    acc: list[str] = []
    pending = ""
    last_emit = 0.0

    async def pump(force: bool = False) -> None:
        nonlocal pending, last_emit
        now = time.perf_counter()
        if not pending or on_delta is None:
            return
        if not force and now - last_emit < 0.04:
            return
        await on_delta(pending)
        pending = ""
        last_emit = now

    async with client.stream("POST", url, headers=headers, json=payload) as r:
        if r.status_code >= 400:
            body = (await r.aread()).decode("utf-8", "replace")[:400]
            raise RuntimeError(f"VLM HTTP {r.status_code}: {body}")
        buf = ""
        async for chunk in r.aiter_text():
            buf += chunk
            while "\n" in buf:
                line, buf = buf.split("\n", 1)
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    buf = ""
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                piece = _delta_text(obj)
                if piece:
                    acc.append(piece)
                    pending += piece
                    await pump()
        await pump(force=True)
    return _strip_fences("".join(acc))


async def complete_text(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    model: str,
    system: str,
    user: str,
    on_delta: Any | None = None,
) -> str:
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0,
        "max_tokens": 8192,
        "stream": True,
        "chat_template_kwargs": {"enable_thinking": False},
        "enable_thinking": False,
        "reasoning": False,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    acc: list[str] = []
    pending = ""
    last_emit = 0.0

    async def pump(force: bool = False) -> None:
        nonlocal pending, last_emit
        now = time.perf_counter()
        if not pending or on_delta is None:
            return
        if not force and now - last_emit < 0.04:
            return
        await on_delta(pending)
        pending = ""
        last_emit = now

    async with client.stream("POST", url, headers=headers, json=payload) as r:
        if r.status_code >= 400:
            body = (await r.aread()).decode("utf-8", "replace")[:400]
            raise RuntimeError(f"heal HTTP {r.status_code}: {body}")
        buf = ""
        async for chunk in r.aiter_text():
            buf += chunk
            while "\n" in buf:
                line, buf = buf.split("\n", 1)
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    buf = ""
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                piece = _delta_text(obj)
                if piece:
                    acc.append(piece)
                    pending += piece
                    await pump()
        await pump(force=True)
    return _strip_fences("".join(acc))


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def run_pipeline(
    pdf_bytes: bytes,
    opts: JobOptions,
    emit: Any | None = None,
) -> dict[str, Any]:
    """Render pages, transcribe each with the VLM, heal, return the Markdown.

    `emit(event, payload)` is called for progress (page-start/page-done/...).
    Pass None to run silently (JSON API).
    """
    t0 = time.perf_counter()

    async def _emit(event: str, payload: dict[str, Any]) -> None:
        if emit is not None:
            await emit(event, payload)

    await _emit("status", {"stage": "render", "message": "Rasterizing pages"})
    jpegs = await asyncio.to_thread(render_pages, pdf_bytes, opts.dpi, opts.jpeg_quality)
    total = len(jpegs)
    await _emit(
        "pages",
        {
            "total": total,
            "thumbs": [base64.b64encode(j).decode("ascii") for j in jpegs],
            "bytes": sum(len(j) for j in jpegs),
            "render_ms": int((time.perf_counter() - t0) * 1000),
        },
    )

    url, headers = _endpoint(opts)
    sem = asyncio.Semaphore(opts.concurrency)
    results: list[str | None] = [None] * total
    errors: list[str] = []

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(180.0, connect=15.0),
        trust_env=False,
    ) as client:

        async def one(i: int, jpeg: bytes) -> None:
            async with sem:
                yield_t = time.perf_counter()
                await _emit("page-start", {"index": i, "page": i + 1})
                try:
                    async def on_delta(chunk: str, idx: int = i) -> None:
                        await _emit("page-delta", {"index": idx, "page": idx + 1, "text": chunk})

                    text = await transcribe_page(
                        client, url, headers, opts.model, jpeg, i + 1, total,
                        on_delta=on_delta if emit is not None else None,
                    )
                    results[i] = text
                    await _emit(
                        "page-done",
                        {
                            "index": i,
                            "page": i + 1,
                            "markdown": text,
                            "ms": int((time.perf_counter() - yield_t) * 1000),
                        },
                    )
                except Exception as e:  # noqa: BLE001
                    msg = str(e)
                    errors.append(f"Page {i + 1}: {msg}")
                    results[i] = f"<!-- failed page {i + 1}: {msg} -->"
                    await _emit("page-error", {"index": i, "page": i + 1, "message": msg})

        await asyncio.gather(*(one(i, j) for i, j in enumerate(jpegs)))

    body = "\n\n".join(p or "" for p in results).strip() + "\n"
    body = heal_markdown(body)

    if opts.heal and body.strip():
        await _emit("heal-start", {"message": "Healing Markdown", "markdown": body})
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(180.0, connect=15.0),
                trust_env=False,
            ) as heal_client:
                async def pump_heal(chunk: str) -> None:
                    await _emit("heal-delta", {"text": chunk})

                repaired = await complete_text(
                    heal_client, url, headers, opts.model, HEAL_SYSTEM,
                    "Repair this Markdown. Output the full document only.\n\n" + body,
                    on_delta=pump_heal if emit is not None else None,
                )
            if repaired and len(repaired) >= int(len(body) * 0.55):
                body = heal_markdown(repaired)
            await _emit("heal-done", {"markdown": body})
        except Exception as e:  # noqa: BLE001
            errors.append(f"Heal: {e}")
            await _emit("heal-done", {"markdown": body, "skipped": str(e)})

    return {
        "markdown": body,
        "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        "pages": total,
        "errors": errors,
    }


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    with open("static/index.html", encoding="utf-8") as f:
        return HTMLResponse(f.read())


@app.get("/api/defaults")
async def defaults() -> dict[str, Any]:
    return {
        "provider": settings.provider,
        "base_url": settings.base_url,
        "model": settings.model,
        "api_key": settings.api_key,
        "concurrency": settings.concurrency,
        "dpi": settings.dpi,
        "jpeg_quality": settings.jpeg_quality,
        "heal": True,
    }


@app.post("/api/models")
async def list_models(opts: JobOptions) -> dict[str, Any]:
    _, headers = _endpoint(opts)
    if opts.provider == "local":
        headers = {}
    errors: list[str] = []
    data: dict[str, Any] | None = None
    try:
        async with httpx.AsyncClient(timeout=30.0, trust_env=False, follow_redirects=True) as client:
            for models_url in _model_list_urls(opts):
                try:
                    r = await client.get(models_url, headers=headers)
                    if r.status_code >= 400:
                        errors.append(f"{models_url} → HTTP {r.status_code}")
                        continue
                    data = r.json()
                    break
                except Exception as e:
                    errors.append(f"{models_url} → {e}")
    except Exception as e:
        return {"models": [], "error": str(e)}
    if data is None:
        return {"models": [], "error": "; ".join(errors) or "No model list from server"}
    raw = data.get("data") if isinstance(data, dict) else data
    if isinstance(raw, dict):
        raw = list(raw.values())
    if not isinstance(raw, list):
        raw = []
    parsed: list[dict[str, Any]] = [m for m in raw if isinstance(m, dict) and m.get("id")]
    ids = [
        m["id"]
        for m in parsed
        if _is_vision_model(m) and not str(m["id"]).lower().startswith("mmproj")
    ]
    if not ids:
        ids = [m["id"] for m in parsed if not str(m["id"]).lower().startswith("mmproj")]
    return {"models": ids, "error": None}


def _is_vision_model(m: dict[str, Any]) -> bool:
    arch = m.get("architecture") or {}
    inputs = arch.get("input_modalities") or arch.get("input_modality") or []
    if isinstance(inputs, str):
        inputs = [inputs]
    if any(str(x).lower() in {"image", "vision"} for x in inputs):
        return True
    modality = str(arch.get("modality") or "").lower()
    return "image" in modality or "vision" in modality


@app.post("/api/convert")
async def convert(
    file: UploadFile = File(...),
    options: str = Form("{}"),
) -> StreamingResponse:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Upload a PDF.")
    try:
        opts = JobOptions.model_validate_json(options)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Bad options: {e}") from e
    if opts.provider == "openrouter" and not opts.api_key:
        raise HTTPException(status_code=400, detail="OpenRouter needs an API key.")

    pdf_bytes = await file.read()
    if len(pdf_bytes) > 80 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="PDF is larger than 80 MB.")
    stem = os.path.splitext(file.filename or "document")[0]

    async def events() -> AsyncIterator[str]:
        queue: asyncio.Queue[str | None] = asyncio.Queue()

        async def emit(event: str, payload: dict[str, Any]) -> None:
            await queue.put(sse(event, payload))

        async def run() -> None:
            try:
                result = await run_pipeline(pdf_bytes, opts, emit=emit)
            except Exception as e:  # noqa: BLE001
                await queue.put(sse("error", {"message": f"Could not render PDF: {e}"}))
            else:
                await queue.put(sse("complete", {**result, "filename": f"{stem}.md"}))
            finally:
                await queue.put(None)

        task = asyncio.create_task(run())
        while True:
            item = await queue.get()
            if item is None:
                break
            yield item
        await task

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# Simple JSON API
# ---------------------------------------------------------------------------

QUALITY_TIERS: dict[str, dict[str, Any]] = {
    "fast": {"model": settings.fast_model, "dpi": settings.fast_dpi},
    "high": {"model": settings.high_quality_model, "dpi": settings.high_quality_dpi},
}


@app.get("/api/v1/quality")
async def api_quality() -> dict[str, Any]:
    return {
        tier: {"model": cfg["model"], "dpi": cfg["dpi"]}
        for tier, cfg in QUALITY_TIERS.items()
    }


@app.post("/api/v1/ocr")
async def api_ocr(
    request: Request,
    file: UploadFile = File(...),
    quality: Literal["fast", "high"] = Form("fast"),
    heal: bool = Form(True),
) -> dict[str, Any]:
    """OCR a PDF to Markdown. `quality` selects the server-configured model tier."""
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Upload a PDF.")
    pdf_bytes = await file.read()
    if len(pdf_bytes) > 80 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="PDF is larger than 80 MB.")

    # Bearer token overrides the configured key (e.g. for OpenRouter).
    api_key = settings.api_key
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        api_key = auth.split(None, 1)[1].strip()
    if settings.provider == "openrouter" and not api_key:
        raise HTTPException(status_code=400, detail="OpenRouter needs an API key.")

    tier = QUALITY_TIERS[quality]
    opts = JobOptions(
        provider=settings.provider,
        base_url=settings.base_url,
        model=tier["model"],
        api_key=api_key,
        concurrency=settings.concurrency,
        dpi=tier["dpi"],
        jpeg_quality=settings.jpeg_quality,
        heal=heal,
    )
    try:
        result = await run_pipeline(pdf_bytes, opts, emit=None)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=f"Could not process PDF: {e}") from e

    return {
        "markdown": result["markdown"],
        "quality": quality,
        "model": tier["model"],
        "pages": result["pages"],
        "elapsed_ms": result["elapsed_ms"],
        "errors": result["errors"],
    }


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("PDF2MD_HOST", "0.0.0.0")
    port = int(os.environ.get("PDF2MD_PORT", "8765"))
    uvicorn.run("app:app", host=host, port=port, reload=True)
