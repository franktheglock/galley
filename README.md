# Galley

Turn PDF pages into Markdown with a vision language model.

Each page is rasterized (pypdfium2), JPEG-compressed, and sent in parallel to an OpenAI-compatible VLM on your LAN or to OpenRouter.

## Run

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:8765

By default the server listens on `0.0.0.0` so other devices on your LAN can reach it (UI and API) at `http://<your-ip>:8765`. To restrict it to this machine only, set `PDF2MD_HOST=127.0.0.1`.

> **Note:** there is no authentication. Only expose it on networks you trust — anyone who can reach the port can run conversions and use the configured API keys / base URL.

## Benchmark — 100 pages of OCR on an RTX 2060 6 GB:

| Model | Time |
| --- | --- |
| LFM2.5-VL-3B | 305 s |
| LFM2.5-VL-1.6B | 176 s |

Smaller models are faster but less accurate. Information-dense PDFs (small fonts, multi-column layouts, complex tables) are noticeably harder for small models to OCR — if output quality matters more than speed, use the largest model your VRAM allows.

## Settings

| Field | Local example | OpenRouter |
| --- | --- | --- |
| Base URL | `http://192.168.x.x:8080/v1` | set automatically |
| Model | whatever your server exposes (`lfm2.5-vl-3b`, …) | e.g. `deepseek/deepseek-v4-flash-vision-exp` |
| API key | optional | required |
| Parallel pages | match GPU capacity (start at 4–5) | 4–8 |
| DPI | 144 is usually enough | 144 |

Defaults can also come from environment variables (`PDF2MD_*`, see `.env.example`).

## API

Galley also exposes a simple JSON API for scripted OCR. Send a PDF and a quality tier; the server maps each tier to a model you configure.

```bash
curl -X POST http://127.0.0.1:8765/api/v1/ocr \
  -F "file=@document.pdf" \
  -F "quality=fast"        # or "high"
```

Response:

```json
{
  "markdown": "# ...",
  "quality": "fast",
  "model": "lfm2.5-vl-1.6b",
  "pages": 100,
  "elapsed_ms": 176000,
  "errors": []
}
```

The `fast` / `high` tiers map to models via env vars — set them to whatever your server exposes:

```bash
PDF2MD_FAST_MODEL=lfm2.5-vl-1.6b          # default
PDF2MD_HIGH_QUALITY_MODEL=lfm2.5-vl-3b    # default
PDF2MD_FAST_DPI=144                       # default
PDF2MD_HIGH_QUALITY_DPI=200               # default
```

- `GET /api/v1/quality` returns the current tier → model mapping.
- Optional `-F "heal=false"` skips the Markdown-repair pass.
- Optional `Authorization: Bearer <key>` header overrides the configured API key (useful for OpenRouter).
- Interactive docs at `/docs` (Swagger UI).
- **Limit:** uploads are capped at 80 MB. The whole PDF is held in memory on the server while it's rasterized, so very large files are rejected with `413`.

## Recommended models

| Hardware | Model |
| --- | --- |
| CPU + 4 GB RAM | [LiquidAI/LFM2.5-VL-450M](https://huggingface.co/LiquidAI/LFM2.5-VL-450M) |
| CPU + 8 GB RAM | [LiquidAI/LFM2.5-VL-1.6B](https://huggingface.co/LiquidAI/LFM2.5-VL-1.6B) |
| 4 GB GPU | [LiquidAI/LFM2.5-VL-1.6B](https://huggingface.co/LiquidAI/LFM2.5-VL-1.6B) |
| 6 GB GPU | [LiquidAI/LFM2.5-VL-3B](https://huggingface.co/LiquidAI/LFM2.5-VL-3B) or [Qwen/Qwen3.5-2B](https://huggingface.co/Qwen/Qwen3.5-2B) |
| 12 GB GPU | [google/gemma-4-12B-it](https://huggingface.co/google/gemma-4-12B-it) |
| 24 GB GPU | [google/gemma-4-26B-A4B](https://huggingface.co/google/gemma-4-26B-A4B) |

GGUF quants for llama.cpp servers: [450M](https://huggingface.co/LiquidAI/LFM2.5-VL-450M-GGUF) · [1.6B](https://huggingface.co/LiquidAI/LFM2.5-VL-1.6B-GGUF) · [3B](https://huggingface.co/LiquidAI/LFM2.5-VL-3B-GGUF)

## Speed

Five letter pages at 144 DPI, JPEGs capped at 1600px on the long edge, five concurrent requests. Wall clock is dominated by the VLM, not rendering. On a LAN 4B–9B VLMs this should land under 30 seconds if the server can take concurrent vision requests.
