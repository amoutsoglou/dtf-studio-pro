# DTF Studio Pro

[Ελληνικά](README.el.md)

Prepress application (Python / Tkinter) for a **UV flatbed printer with white + varnish**
(tested target: Grando 6090) and a **60 cm DTF roll printer**, both driven by **SAi Flexi**.
It turns an image into print-ready, layered PDF files with spot-colour separations.

The interface is available in **English** and **Greek** (View → Language; restart to apply).

## Features
- **UV DTF stickers**: white underbase with choke, CMYK, varnish, white or clear border, optional CutContour.
- **Varnish relief** in N cumulative passes. Height from colour regions (inflate), detail,
  luminance, edges, an AI depth map (Depth-Anything ONNX) or your own height map.
  3D / shaded / height / cross-section preview.
- **Height calibration** chart and µm-per-pass fit.
- **Double-sided** prints for glass/acrylic (mirrored back, white blocker, front).
- **DTF garments**: mirrored output, halftoned soft edges, black knockout, **gang sheets** with MaxRects nesting.
- **Halftone**: AM (round, ellipse, square, lines, crosshatch, dashed lines, waves, cross waves,
  dashed waves, concentric circles) with exact tone reproduction, dot-gain compensation and
  optional **roughness** (organic dot edges); FM blue noise; Bayer.
- **Retro look**: re-colours the image as a 1–4 ink print on paper (colour-matched or
  luminance-band separation, simulated overprint, per-ink screen angles, fade, dust, paper grain,
  plate drift). Printed as CMYK.
- **Varnish texture**: any pattern printed in varnish (N passes) over the artwork for a tactile finish.
- Cost estimate, materials library, batch queue, job history.
- **AI advisor** (Ollama / 9router / any OpenAI-compatible API) plus rule-based suggestions.

## PDF output (for Flexi)
- CMYK image (ISO Coated v2 ICC if available) with overprint, so it does not knock out the white.
- `White` / `RDG_GLOSS` as **Separation spot colours**, vector paths, overprint ON (`/OP /op /OPM 1`).
- Optional `CutContour` vector path (0 width).
- One **layer (OCG)** per print pass. Default: one PDF, one page. Multiple passes of the same
  spot (relief) automatically become one page per pass.
- Spot names are configurable (Output tab). In Flexi untick *Ignore Overprint* and map the spots
  under Job Properties → Separations if your names differ.
- **Mirror (DTF):** the file is already mirrored, so keep Mirror OFF in Flexi.

| Mode | Print order | Mirror |
|---|---|---|
| UV DTF sticker | White → CMYK → Varnish (+CutContour) | OFF |
| Sticker with relief | White → CMYK → Relief 1…N → Varnish seal | OFF |
| Relief on object | (White) → CMYK → Relief 1…N → Seal | OFF |
| Double-sided | Back CMYK (mirror) → White → Front CMYK → Varnish | — |
| Height calibration | Squares of 1…N passes | OFF |
| DTF garment | CMYK → White | ON |
| Gang sheet | CMYK → White, nested on the roll | ON |

## Install and run
```
pip install pillow numpy opencv-python scipy pypdf
python app.py [image]
```
Optional: `pip install onnxruntime` for AI depth. Put the ECI `ISOcoated_v2_eci.icc` profile in
`profiles/` (not redistributable, see `profiles/README.md`).

Build a Windows exe (PyInstaller): `build_exe.bat`.

Tests: `python tests/test_backend.py` and `python tests/test_gui.py`.

## Project layout
```
core/        image_io, bg_removal, transform, halftone, masks, settings, pipeline, retro, i18n
relief/      engine (height + passes), preview (3D), calibration
rip_export/  pdf (Separation / overprint / OCG writer), gang (MaxRects nesting)
ai/          client (Ollama / 9router / OpenAI), advisor
jobflow/     storage, materials, cost, queue, history
ui/          main_window, widgets (form, viewer), tabs (gang, queue, calib, cost, ai_chat)
locales/     translations (el_*.py: English source text → Greek)
tests/       test_backend.py, test_gui.py
```
User settings and history: `%APPDATA%\DTF_Studio_Pro\`.

### Adding a language
Source strings in the code are English and wrapped in `tr()` (`core/i18n.py`). Add
`locales/<code>_*.py` files each defining `<CODE> = {"English text": "translation"}` and add the
code to `LANGUAGES` in `core/i18n.py`.

## Shortcuts
Ctrl+O open · Ctrl+E export · F5 refresh · Ctrl+1..4 views · 0 fit · 1 = 100% ·
Ctrl+G gang · Ctrl+B queue · Ctrl+K cost · Ctrl+H history · Ctrl+I AI suggestions · Ctrl+J assistant

## Status
Personal project. Output has not yet been verified on every Flexi/printer combination: test
with a small print first.

## License
MIT, see [LICENSE](LICENSE).
