# DTF Studio Pro

**English summary**

Prepress application (Python / tkinter) for a **UV flatbed with white + varnish** and a
**DTF roll printer (60 cm)**, both via **SAi Flexi**. Features: UV DTF stickers with CutContour,
varnish relief in N passes (height from colour regions, detail, luminance, edges or an AI depth map),
double-sided prints, height calibration, DTF garments and gang sheets with MaxRects nesting,
cost estimate, job queue and history, and an AI advisor (Ollama / 9router / OpenAI-compatible).
PDF output uses Separation spot colours with overprint and one layer (OCG) per print pass.

The UI and docs are in Greek. **Run:** `pip install pillow numpy opencv-python scipy pypdf`,
then `python app.py`. Tests: `python tests/test_backend.py`. Optional: put the ECI
`ISOcoated_v2_eci.icc` profile in `profiles/` (not redistributable, see `profiles/README.md`).
License: MIT.

---


Προετοιμασία αρχείων για **Grando 6090 UV flatbed + Flexi** και **DTF ρολό 60cm**,
με ανάγλυφο βερνικιού (τύπου eufyMake / xTool).

Εκκίνηση: `python app.py [εικόνα]`. Build σε exe: `build_exe.bat`.

## Λειτουργίες
| Λειτουργία | Σειρά εκτύπωσης | Mirror |
|---|---|---|
| Αυτοκόλλητο UV DTF | White → CMYK → Varnish (+CutContour) | OFF |
| Αυτοκόλλητο με ανάγλυφο | White → CMYK → Relief 1…N → Varnish seal | OFF |
| Ανάγλυφο σε αντικείμενο | (White) → CMYK → Relief 1…N → Seal | OFF |
| Διπλή όψη | Back CMYK (mirror) → White → Front CMYK → Varnish | — |
| Βαθμονόμηση | Τετράγωνα 1…N περασμάτων | OFF |
| DTF ρούχο | CMYK → White | ON |
| Gang sheet | CMYK → White, nesting σε ρολό | ON |

## PDF για Flexi
- CMYK: RGB εικόνα με διαφάνεια (το Flexi κάνει τη μετατροπή με το προφίλ του)
- White / RDG_GLOSS: **Separation spot** σε 1-bit stencil, **overprint ON** (`/OP /op /OPM 1`)
- CutContour: vector, Separation, overprint
- Κάθε στρώμα σε δικό του **layer (OCG)**
- Πολλά περάσματα ίδιου spot (ανάγλυφο) → αυτόματα **σελίδα ανά πέρασμα**
- Τα ονόματα spot αλλάζουν στην καρτέλα «Έξοδος» για να ταιριάζουν με το Flexi.

## Ανάγλυφο
Πηγές ύψους: hybrid, φούσκωμα (ανά χρωματική περιοχή), λεπτομέρεια, φωτεινότητα,
γραμμές, AI (Depth-Anything ONNX, `pip install onnxruntime`), δικός σου χάρτης.
Περάσματα = ύψος / µm ανά πέρασμα. Οι μάσκες είναι σωρευτικές: το 1ο πέρασμα είναι
το φαρδύτερο και κάθε επόμενο βρίσκεται μέσα στο προηγούμενο.
**Πρώτα βαθμονόμηση** (Εργαλεία → Βαθμονόμηση) για σωστό µm/πέρασμα.
Το PDF περιέχει μόνο τις μάσκες των περασμάτων: ταχύτητα, λάμπα UV κ.λπ. ρυθμίζονται στο Flexi.

**Mirror (DTF):** το αρχείο βγαίνει ήδη καθρεφτισμένο → στο Flexi το Mirror πρέπει να είναι ΚΛΕΙΣΤΟ.

Προεπισκόπηση: 3D (κλίση, φως, υπερβολή), φωτισμένη κάτοψη, χάρτης ύψους,
επίπεδα, τομή (κλικ στην εικόνα).

## Δομή
```
core/        image_io, bg_removal, transform, halftone, masks, settings, pipeline
relief/      engine (ύψος + περάσματα), preview (3D), calibration
rip_export/  pdf (Separation/overprint/OCG writer), gang (MaxRects nesting)
ai/          client (Ollama / 9router / OpenAI), advisor (ανάλυση + προτάσεις)
jobflow/    storage, materials, cost, queue, history
ui/          main_window, widgets (form, viewer), tabs (gang, queue, calib, cost, ai_chat)
tests/       test_backend.py, test_gui.py
```
Ρυθμίσεις/ιστορικό: `%APPDATA%\DTF_Studio_Pro\`.

## Συντομεύσεις
Ctrl+O άνοιγμα · Ctrl+E εξαγωγή · F5 ανανέωση · Ctrl+1..4 προβολές · 0 προσαρμογή · 1 = 100% ·
Ctrl+G gang · Ctrl+B ουρά · Ctrl+K κόστος · Ctrl+H ιστορικό · Ctrl+I AI προτάσεις · Ctrl+J βοηθός
