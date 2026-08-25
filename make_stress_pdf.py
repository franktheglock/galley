"""Generate a 100-page stress-test PDF with varied, realistic content.

Every page mixes headings, prose, tables, lists, code blocks, and figure-like
elements so a vision model gets a representative OCR/transcription workout.
"""

import random
import textwrap

from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas

random.seed(42)

W, H = letter
OUT = "stress_test_100.pdf"

TOPICS = [
    "Thermal Regulation in Distributed Compute Clusters",
    "Adaptive Scheduling for Batch Inference Workloads",
    "Memory Pressure and Eviction in Cache Hierarchies",
    "Signal Integrity in High-Speed Interconnects",
    "Load Balancing Across Heterogeneous Accelerators",
    "Quantization Effects on Numerical Stability",
    "Network Partitioning and Consensus Protocols",
    "Energy Proportional Computing at the Edge",
    "Storage Wear Leveling in Flash Arrays",
    "Latency Budgets for Real-Time Pipelines",
]

NOUNS = ("throughput", "latency", "bandwidth", "utilization", "overhead",
         "contention", "locality", "coherence", "saturation", "jitter")
VERBS = ("reduces", "amplifies", "stabilizes", "degrades", "improves",
         "constrains", "obscures", "accelerates", "throttles", "shifts")
ADJ = ("empirical", "stochastic", "deterministic", "marginal", "residual",
       "dominant", "transient", "systematic", "bounded", "periodic")

CODE_SNIPPETS = [
    "def rebalance(nodes, load):\n    for n in nodes:\n        n.target = load / len(nodes)\n    return sorted(nodes, key=lambda n: n.delta)",
    "for epoch in range(n):\n    loss = step(batch)\n    if loss < eps:\n        break",
    "SELECT region, avg(latency_ms)\nFROM requests\nGROUP BY region\nHAVING avg(latency_ms) > 40;",
    "kernel<<<grid, block>>>(d_in, d_out, N);\ncudaDeviceSynchronize();",
    "match state {\n    Idle => schedule(),\n    Busy => poll(queue),\n    Full => backpressure(),\n}",
]


def sentence():
    return (
        f"The {random.choice(ADJ)} relationship between {random.choice(NOUNS)} "
        f"and {random.choice(NOUNS)} {random.choice(VERBS)} overall "
        f"{random.choice(NOUNS)} under {random.choice(ADJ)} conditions."
    )


def paragraph(n=4):
    return " ".join(sentence() for _ in range(n))


def draw_wrapped(c, text, x, y, width_chars, leading=13):
    for line in textwrap.wrap(text, width_chars):
        c.drawString(x, y, line)
        y -= leading
    return y


def draw_table(c, x, y, rows, cols):
    col_w, row_h = 110, 18
    c.setFont("Courier", 8)
    for r in range(rows):
        for col in range(cols):
            cx = x + col * col_w
            c.rect(cx, y - row_h, col_w, row_h, stroke=1, fill=0)
            val = f"{random.uniform(0, 99):.2f}" if r else f"col_{col+1}"
            c.drawString(cx + 4, y - row_h + 5, val)
        y -= row_h
    return y - 10


def draw_bars(c, x, y):
    c.setFont("Helvetica", 7)
    for i in range(6):
        h = random.uniform(20, 80)
        c.rect(x + i * 40, y, 28, h, stroke=1, fill=0)
        c.drawString(x + i * 40, y - 10, f"n={i+1}")
    return y - 24


def draw_page(c, pageno):
    topic = TOPICS[(pageno - 1) % len(TOPICS)]
    x = 0.9 * inch
    y = H - 0.9 * inch

    # header
    c.setFont("Helvetica-Bold", 15)
    c.drawString(x, y, f"{pageno}. {topic}")
    y -= 16
    c.setFont("Helvetica-Oblique", 9)
    c.drawString(x, y, f"Section {(pageno - 1) % 10 + 1} · Technical Memorandum · Rev {random.randint(1, 9)}.{random.randint(0, 9)}")
    y -= 8
    c.line(x, y, W - x, y)
    y -= 22

    # intro paragraph
    c.setFont("Helvetica", 10)
    y = draw_wrapped(c, paragraph(5), x, y, 95)
    y -= 14

    # rotating content blocks by page type
    kind = pageno % 4

    if kind in (0, 2):
        c.setFont("Helvetica-Bold", 11)
        c.drawString(x, y, "Measured Results")
        y -= 16
        y = draw_table(c, x, y, rows=random.randint(4, 7), cols=random.randint(3, 4))
        c.setFont("Helvetica", 10)
        y = draw_wrapped(c, paragraph(3), x, y, 95)
        y -= 12

    if kind in (1, 3):
        c.setFont("Helvetica-Bold", 11)
        c.drawString(x, y, "Observations")
        y -= 16
        c.setFont("Helvetica", 10)
        for i in range(random.randint(3, 5)):
            y = draw_wrapped(c, f"•  {sentence()}", x + 10, y, 90)
            y -= 4
        y -= 10

    if kind in (0, 1):
        c.setFont("Helvetica-Bold", 11)
        c.drawString(x, y, "Reference Implementation")
        y -= 14
        c.setFillGray(0.95)
        snippet = random.choice(CODE_SNIPPETS)
        lines = snippet.split("\n")
        box_h = len(lines) * 11 + 12
        c.rect(x, y - box_h, 5.4 * inch, box_h, stroke=0, fill=1)
        c.setFillGray(0)
        c.setFont("Courier", 8.5)
        ty = y - 12
        for line in lines:
            c.drawString(x + 8, ty, line)
            ty -= 11
        y = y - box_h - 16

    if kind in (2, 3):
        c.setFont("Helvetica-Bold", 11)
        c.drawString(x, y, "Distribution of Samples")
        y -= 12
        y = draw_bars(c, x, y - 90)

    # closing paragraph
    c.setFont("Helvetica", 10)
    y = draw_wrapped(c, paragraph(4), x, max(y, 1.4 * inch), 95)

    # footer
    c.setFont("Courier", 8)
    c.drawCentredString(W / 2, 0.5 * inch, f"— page {pageno} of 100 —")
    c.showPage()


def main():
    c = canvas.Canvas(OUT, pagesize=letter)
    c.setTitle("Stress Test Document (100 pages)")
    for p in range(1, 101):
        draw_page(c, p)
    c.save()
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
