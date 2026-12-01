# DTF Studio Pro (Ελληνικά)

[English](README.md)

Προετοιμασία αρχείων για **Grando 6090 UV flatbed + Flexi** και **DTF ρολό 60cm**,
με ανάγλυφο βερνικιού (τύπου eufyMake / xTool).

Εκκίνηση: `python app.py [εικόνα]`. Build σε exe: `build_exe.bat`.
Γλώσσα: Προβολή → Language (Ελληνικά / English), ισχύει μετά από επανεκκίνηση.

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
- CMYK: εικόνα με διαφάνεια (το Flexi κάνει τη μετατροπή με το προφίλ του)
- White / RDG_GLOSS: **Separation spot** σε 1-bit stencil, **overprint ON** (`/OP /op /OPM 1`)
- CutContour (προαιρετικό): vector, Separation, overprint
- Κάθε στρώμα σε δικό του **layer (OCG)**
- Πολλά περάσματα ίδιου spot (ανάγλυφο) → αυτόματα **σελίδα ανά πέρασμα**
- Τα ονόματα spot αλλάζουν στην καρτέλα «Έξοδος» για να ταιριάζουν με το Flexi.

## Ανάγλυφο
Πηγές ύψους: hybrid, φούσκωμα (ανά χρωματική περιοχή), λεπτομέρεια, φωτεινότητα,
γραμμές, AI (Depth-Anything ONNX, `pip install onnxruntime`), δικός σου χάρτης.
Περάσματα = ύψος / µm ανά πέρασμα. Οι μάσκες είναι σωρευτικές.
**Πρώτα βαθμονόμηση** (Εργαλεία → Βαθμονόμηση) για σωστό µm/πέρασμα.

**Mirror (DTF):** το αρχείο βγαίνει ήδη καθρεφτισμένο → στο Flexi το Mirror πρέπει να είναι ΚΛΕΙΣΤΟ.

## Retro / Υφή
- **Retro look 1–4 χρωμάτων:** η εικόνα σε 1–4 μελάνια + χαρτί, με κουκκίδες/μοτίβα σε δική τους γωνία,
  τραχύτητα, ξεθώριασμα, σκόνη, κόκκο χαρτιού και μετατόπιση πλακών. Τυπώνεται ως CMYK.
- **Μοτίβα halftone:** κουκκίδες, γραμμές, σταυρωτές/σπασμένες γραμμές, κύματα, ομόκεντροι κύκλοι, με τραχύτητα.
- **Υφή βερνικιού:** μοτίβο σε RDG_GLOSS (σε N περάσματα) πάνω από το σχέδιο.

## Συντομεύσεις
Ctrl+O άνοιγμα · Ctrl+E εξαγωγή · F5 ανανέωση · Ctrl+1..4 προβολές · 0 προσαρμογή · 1 = 100% ·
Ctrl+G gang · Ctrl+B ουρά · Ctrl+K κόστος · Ctrl+H ιστορικό · Ctrl+I AI προτάσεις · Ctrl+J βοηθός

Ρυθμίσεις/ιστορικό: `%APPDATA%\DTF_Studio_Pro\`.
