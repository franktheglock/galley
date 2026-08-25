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

## Settings

| Field | Local example | OpenRouter |
| --- | --- | --- |
| Base URL | `http://192.168.x.x:8080/v1` | set automatically |
| Model | whatever your server exposes (`qwen2.5-vl`, …) | e.g. `qwen/qwen2.5-vl-32b-instruct` |
| API key | optional | required |
| Parallel pages | match GPU capacity (start at 4–5) | 4–8 |
| DPI | 144 is usually enough | 144 |

Defaults can also come from environment variables (`PDF2MD_*`, see `.env.example`).

## Speed

Five letter pages at 144 DPI, JPEGs capped at 1600px on the long edge, five concurrent requests. Wall clock is dominated by the VLM, not rendering. On a LAN 4B–7B VLMs this should land under 30 seconds if the server can take concurrent vision requests.
