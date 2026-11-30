"""Build the printable deck and the speaker notes from the slide sources.

Reads deck.json (slide order, fonts) and slides/<id>.html, and writes
  build/deck.html          one page per slide, 1920 x 1080, images from results/
  ../speaker_notes.md      the <aside> note of each slide

Usage (from the repository root):
  python paper_ieee/slides/source/build.py
  node paper_ieee/slides/source/render.js     # build/deck.html -> ../final_presentation.pdf
"""
import html
import json
import os
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
BUILD = HERE / "build"

# Images are referenced by the id they have in the published deck; map each to its file in the repo.
IMAGES = {
    "47932e683e01b3cd6d6729518d3fbfd4": "results/slides/synthetic_wcl.png",
    "3a83102086ee135e37733087a1065f38": "results/slides/realload_block.png",
    "be7d4b03a06e266db7d1b5bd672730ef": "results/slides/misses_rboth.png",
    "c8579e571dead234f95ae8d48e8c832c": "results/slides/kernel_cpu3.png",
    "a471111d91089cc6a4eedd95824b22f5": "results/slides/mcu_priority.png",
    "10dd5b7ce47c73e8dda391c48a05147f": "results/slides/chain_delay.png",
    "cd06309f2b1b9ec4999fbc253c3da7d5": "results/replay/replay_rboth_r1.png",
    "a71f53546648dc641d0165b9574d6c57": "results/slides/kernel_cpu3_ipi.png",
    "141ae455bd80c4dbb5470d8179f5fcda": "results/slides/kernel_cpu3_softirq.png",
    "f68e48f6d217ac3956c2f2ed5d775944": "results/slides/kernel_cpu3_busy.png",
}
ARROW = ('<svg viewBox="0 0 100 50" style="width:{w};height:{h}" aria-hidden="true">'
         '<polygon points="0,15 60,15 60,0 100,25 60,50 60,35 0,35" fill="{c}"/></svg>')
ARROW_RE = re.compile(r'<x-shape kind="arrow-right" style="width:(\d+px);height:(\d+px);'
                      r'background:(#[0-9A-Fa-f]+)"></x-shape>')
CSS = ("@page{size:1920px 1080px;margin:0}*{margin:0;box-sizing:border-box}html,body{background:#fff}"
       "section{position:relative;width:1920px;height:1080px;overflow:hidden;break-after:page}"
       "aside{display:none}ul,ol{padding-left:1.3em}h1,h2,h3{font-weight:600}"
       "table{border-collapse:collapse;width:100%}"
       "th,td{padding:.35em .6em;border:1px solid #d6d3cc;text-align:left}th{font-weight:600}")


def image_src(blob_id: str) -> str:
    return Path(os.path.relpath(REPO / IMAGES[blob_id], BUILD)).as_posix()


def main() -> None:
    deck = json.loads((HERE / "deck.json").read_text(encoding="utf-8"))
    sections, notes = [], []
    for i, sid in enumerate(deck["order"], 1):
        s = (HERE / "slides" / f"{sid}.html").read_text(encoding="utf-8")
        s = re.sub(r"/_blob/([0-9a-f]{32})", lambda m: image_src(m.group(1)), s)
        s = ARROW_RE.sub(lambda m: ARROW.format(w=m.group(1), h=m.group(2), c=m.group(3)), s)
        if "x-shape" in s or "/_blob/" in s:
            raise SystemExit(f"{sid}: unmapped image or shape")
        note = re.search(r"<aside>(.*?)</aside>", s, re.S)
        title = re.search(r"<h[12][^>]*>(.*?)</h[12]>", s, re.S) or re.search(r"<p[^>]*>(.*?)</p>", s, re.S)
        heading = html.unescape(re.sub("<[^>]+>", "", title.group(1)))
        notes.append(f"## {i}. {heading}\n\n{html.unescape(note.group(1)) if note else ''}\n")
        sections.append(s)

    fonts = "".join(f'<link rel="stylesheet" href="{f["href"]}">' for f in deck["faces"].values())
    BUILD.mkdir(exist_ok=True)
    (BUILD / "deck.html").write_text(
        f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(deck['title'])}</title>"
        f"{fonts}<style>{CSS}</style></head><body>{''.join(sections)}</body></html>", encoding="utf-8")
    (HERE.parent / "speaker_notes.md").write_text(
        f"# {deck['title']}: speaker notes\n\n" + "\n".join(notes), encoding="utf-8")
    print(f"{len(sections)} slides -> {BUILD / 'deck.html'}, ../speaker_notes.md")


if __name__ == "__main__":
    main()
