"""Deterministic Markdown repair after page-wise VLM transcription."""

from __future__ import annotations

import re

_OCR = [
    (re.compile(r"\bflk/s\b", re.I), "tok/s"),
    (re.compile(r"\btok/5\b", re.I), "tok/s"),
    (re.compile(r"\bgml backend\b", re.I), "ggml backend"),
    (re.compile(r"\bcu[Dd]a\b"), "CUDA"),
    (re.compile(r"\bPCIe\s+3\.0\s+x1[06]\b"), "PCIe 3.0 x16"),
]

_THOUSANDS = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{3})(?![\d.])")
_NEG_TILDE = re.compile(r"^(\s*[-*]\s+)-(\d)", re.M)
_PAREN_TILDE = re.compile(r"\(-(\d)")
_DBL_BULLET = re.compile(r"^(\s*)-\s+-\s+", re.M)
_BOLD_WHOLE_LI = re.compile(r"^(\s*[-*]\s+)\*\*(.+)\*\*\s*$", re.M)


def _ocr(text: str) -> str:
    for pat, repl in _OCR:
        text = pat.sub(repl, text)
    text = _THOUSANDS.sub(r"\1,\2", text)
    text = _NEG_TILDE.sub(r"\1~\2", text)
    text = _PAREN_TILDE.sub(r"(~\1", text)
    text = _DBL_BULLET.sub(r"\1- ", text)
    return text


def _normalize_tables(text: str) -> str:
    lines = text.split("\n")
    out: list[str] = []
    i = 0

    def is_row(line: str) -> bool:
        s = line.strip()
        return s.startswith("|") and s.count("|") >= 2

    def is_sep(line: str) -> bool:
        s = line.strip().strip("|").replace(" ", "")
        return bool(s) and set(s) <= {"-", ":", "|"}

    def cells(line: str) -> list[str]:
        s = line.strip()
        if s.startswith("|"):
            s = s[1:]
        if s.endswith("|"):
            s = s[:-1]
        return [c.strip() for c in s.split("|")]

    while i < len(lines):
        if is_row(lines[i]) and not is_sep(lines[i]):
            block = [lines[i]]
            j = i + 1
            while j < len(lines) and (is_row(lines[j]) or not lines[j].strip()):
                if lines[j].strip():
                    block.append(lines[j])
                j += 1
            parsed = [cells(r) for r in block]
            width = max(len(r) for r in parsed) if parsed else 0
            parsed = [r + [""] * (width - len(r)) for r in parsed]
            header, rest = parsed[0], parsed[1:]
            if rest and is_sep(block[1]):
                body = rest[1:]
            else:
                body = rest
            out.append("| " + " | ".join(header) + " |")
            out.append("| " + " | ".join("---" for _ in range(width)) + " |")
            for r in body:
                out.append("| " + " | ".join(r) + " |")
            i = j
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


_NUMBERED = re.compile(r"^(#{1,6})\s+(\d+)[.)]\s+(.*)$")
_ANY_H = re.compile(r"^(#{1,6})\s+(.*)$")


def _headings(text: str) -> str:
    lines = text.split("\n")
    numbered = sum(1 for ln in lines if _NUMBERED.match(ln))
    if numbered < 2:
        return text
    out: list[str] = []
    for ln in lines:
        m = _NUMBERED.match(ln)
        if m:
            out.append(f"# {m.group(2)}. {m.group(3).strip()}")
            continue
        h = _ANY_H.match(ln)
        if h and not h.group(2).startswith("#"):
            title = h.group(2).strip()
            out.append(f"## {title}")
            continue
        out.append(ln)
    return "\n".join(out)


def _unbold_list_dump(text: str) -> str:
    """If a whole bullet list is wrapped in bold, drop the wrapping."""
    lines = text.split("\n")
    i = 0
    out: list[str] = []
    while i < len(lines):
        m = _BOLD_WHOLE_LI.match(lines[i])
        if m:
            run = [i]
            j = i + 1
            while j < len(lines) and _BOLD_WHOLE_LI.match(lines[j]):
                run.append(j)
                j += 1
            if len(run) >= 3:
                for k in run:
                    mm = _BOLD_WHOLE_LI.match(lines[k])
                    assert mm
                    out.append(f"{mm.group(1)}{mm.group(2)}")
                i = j
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def _blanks(text: str) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


def heal_markdown(text: str) -> str:
    text = _ocr(text)
    text = _normalize_tables(text)
    text = _headings(text)
    text = _unbold_list_dump(text)
    return _blanks(text)


HEAL_SYSTEM = """You repair Markdown produced by OCR / a vision model.
Fix only:
- heading hierarchy: numbered chapters (# 2. Title) stay ATX h1; their subsections are h2
- GitHub pipe tables with a separator row and equal columns
- obvious OCR (tok/s not flk/s, CUDA, ggml, ~ not a leading minus on magnitudes, 2,682 not 2.682)
- doubled list markers, whole-list bold dumps
Do not add sections, opinions, or summaries. Do not drop numbers. Output the full repaired Markdown only — no fences, no preamble.
"""
