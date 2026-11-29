# Slide sources

The source of `../final_presentation.pdf` and `../speaker_notes.md`.

- `deck.json`: slide order (`order`), sections and fonts.
- `slides/<id>.html`: one slide each, 1920 × 1080, inline styles. The text inside `<aside>` is that slide's speaker note.
- Charts come from `results/slides/` (drawn by `benchmarks/analysis/slide_figures.py`) and the replay still from `results/replay/`. In the slide files an image is written as `/_blob/<id>`, its id in the published deck; `build.py` maps each id to its file.

## Rebuild

From the repository root:

```bash
python paper_ieee/slides/source/build.py      # -> source/build/deck.html and ../speaker_notes.md
node paper_ieee/slides/source/render.js       # -> ../final_presentation.pdf
```

`render.js` needs Node and Playwright (`npm install playwright && npx playwright install chromium`). Without them, open `build/deck.html` in Chrome, choose Print → Save as PDF, set Margins to None and turn on Background graphics.

The fonts (Source Serif 4, IBM Plex Sans and Mono, Noto Sans TC for our Chinese names) load from Google Fonts, so build with an internet connection.

To add a chart, put the PNG under `results/`, reference it in the slide as `/_blob/<any new 32-hex id>`, and add that id to `IMAGES` in `build.py`.
