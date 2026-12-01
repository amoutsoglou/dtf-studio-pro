"""Greek translations for the core package and app.py."""

EL = {
    # core/settings.py - MACHINES
    "UV Flatbed / UV DTF (Grando 6090)": "UV Flatbed / UV DTF (Grando 6090)",
    "DTF garments (60cm roll)": "DTF ρούχα (ρολό 60cm)",
    # core/settings.py - MODES titles
    "UV DTF sticker": "Αυτοκόλλητο UV DTF",
    "Sticker with relief": "Αυτοκόλλητο με ανάγλυφο",
    "Relief on object": "Ανάγλυφο σε αντικείμενο",
    "Double-sided glass/acrylic": "Διπλή όψη γυαλί/ακρυλικό",
    "Height calibration": "Βαθμονόμηση ύψους",
    "DTF garment": "DTF ρούχο",
    "Gang sheet 60cm": "Gang sheet 60cm",
    # core/settings.py - MODES descriptions
    "White → CMYK → Varnish · Mirror OFF": "White → CMYK → Varnish · Mirror OFF",
    "White → CMYK → Varnish relief → Seal": "White → CMYK → Varnish relief → Seal",
    "(White) → CMYK → Varnish relief → Seal": "(White) → CMYK → Varnish relief → Seal",
    "Back(mirror) → White → Front → Varnish": "Back(mirror) → White → Front → Varnish",
    "Squares 1…N passes → µm/pass": "Τετράγωνα 1…N περάσματα → µm/πέρασμα",
    "CMYK → White · Mirror ON · choke": "CMYK → White · Mirror ON · choke",
    "Many designs on a roll · nesting": "Πολλά σχέδια σε ρολό · nesting",

    # core/halftone.py - SHAPE_LABELS
    "Round": "Στρογγυλό",
    "Ellipse": "Έλλειψη",
    "Square": "Τετράγωνο",
    "Lines": "Γραμμές",
    "Crosshatch": "Σταυρωτές γραμμές",
    "Dashed lines": "Σπασμένες γραμμές",
    "Waves": "Κύματα",
    "Cross waves": "Σταυρωτά κύματα",
    "Dashed waves": "Σπασμένα κύματα",
    "Concentric circles": "Ομόκεντροι κύκλοι",

    # core/bg_removal.py
    "Invalid colour: {c}": "Άκυρο χρώμα: {c}",
    "A background colour is required (#RRGGBB)": "Χρειάζεται χρώμα φόντου (#RRGGBB)",

    # core/image_io.py
    "File not found: {path}": "Δεν βρέθηκε αρχείο: {path}",
    "Cannot open image {name}: {err}": "Δεν ανοίγει η εικόνα {name}: {err}",

    # core/pipeline.py - progress
    "Loading image": "Φόρτωση εικόνας",
    "Retro look": "Retro look",
    "DTF separation": "Διαχωρισμός DTF",
    "Double-sided": "Διπλή όψη",
    "Sticker shape": "Σχήμα αυτοκόλλητου",
    "Computing relief": "Υπολογισμός ανάγλυφου",
    "Varnish texture": "Υφή βερνικιού",
    "Cut line": "Γραμμή κοπής",
    "Done": "Έτοιμο",
    # core/pipeline.py - errors / warnings / notes
    "Unknown mode: {mode}": "Άγνωστη λειτουργία: {mode}",
    "Image too large ({w}x{h} px). Reduce DPI or size.":
        "Πολύ μεγάλη εικόνα ({w}x{h} px). Μείωσε DPI ή μέγεθος.",
    "The image is completely transparent (check background removal / threshold).":
        "Η εικόνα είναι εντελώς διάφανη (έλεγξε αφαίρεση φόντου / κατώφλι).",
    "The image has no transparency: the whole rectangle will be printed. Use background removal if needed.":
        "Η εικόνα δεν έχει διαφάνεια: θα τυπωθεί ολόκληρο το ορθογώνιο. "
        "Χρησιμοποίησε αφαίρεση φόντου αν χρειάζεται.",
    "{n} pass(es) in the RIP": "{n} πέρασμα(τα) στο RIP",
    "No back image given: using the front one.": "Δεν δόθηκε πίσω εικόνα: χρησιμοποιείται η μπροστινή.",
    "The relief came out empty: lower 'cut' or change the height source.":
        "Το ανάγλυφο βγήκε μηδενικό: μείωσε το 'cut' ή άλλαξε πηγή ύψους.",
    "pattern {p}": "μοτίβο {p}",
    "The varnish texture came out empty: increase the coverage.": "Η υφή βερνικιού βγήκε κενή: αύξησε την κάλυψη.",
    "Layer '{name}' is empty.": "Το στρώμα '{name}' είναι κενό.",
    "Large white choke (>0.6mm): edges without white may be visible.":
        "Μεγάλο choke λευκού (>0.6mm): μπορεί να φαίνονται άκρες χωρίς λευκό.",
    "DPI < 300: low print quality.": "DPI < 300: χαμηλή ποιότητα εκτύπωσης.",

    # app.py
    "Unexpected error:\n{err}": "Απρόσμενο σφάλμα:\n{err}",

    # image halftone (core/screen.py)
    "Image halftone": "Halftone εικόνας",
    "Image halftone is ignored while the retro look is on (retro is already dots).":
        "Το halftone εικόνας αγνοείται όσο είναι ενεργό το retro (το retro είναι ήδη κουκκίδες).",

    # main window - image halftone section
    "Image halftone (break the image into dots)": "Halftone εικόνας (σπάσιμο σε κουκκίδες)",
    "Screen": "Raster",
    "Off (RIP screens the colours)": "Κλειστό (το RIP κάνει το raster)",
    "CMYK dots (4 angles, classic print)": "CMYK κουκκίδες (4 γωνίες, κλασική εκτύπωση)",
    "CMYK grain (stochastic FM)": "CMYK κόκκος (στοχαστικό FM)",
    "Mono (one ink, comic/vintage)": "Μονόχρωμο (ένα μελάνι, comic/vintage)",
    "The colours themselves become dots: every CMYK value is 0 or 100%.\n"
    "Written as DeviceCMYK, the RIP prints the dots as they are.":
        "Τα ίδια τα χρώματα γίνονται κουκκίδες: κάθε τιμή CMYK είναι 0 ή 100%.\n"
        "Γράφεται ως DeviceCMYK, το RIP τυπώνει τις κουκκίδες όπως είναι.",
    "Low = big visible dots (pop-art). 25-35 = clearly visible, 45+ = fine.":
        "Χαμηλό = μεγάλες ορατές κουκκίδες (pop-art). 25-35 = καθαρά ορατές, 45+ = λεπτές.",
    "Angle (K)": "Γωνία (K)",
    "Black angle. C = K−30°, M = K+30°, Y = K−45° (no moiré).":
        "Γωνία μαύρου. C = K−30°, M = K+30°, Y = K−45° (χωρίς moiré).",
    "Organic/irregular dot edges (vintage). 0 = clean.":
        "Οργανικές/ακανόνιστες άκρες κουκκίδας (vintage). 0 = καθαρές.",
    "Minimum dot": "Ελάχιστη κουκκίδα",
    "Lighter tones than this get no dot: clean highlights, no lonely specks.":
        "Πιο ανοιχτοί τόνοι δεν παίρνουν κουκκίδα: καθαρά φωτεινά, χωρίς μοναχικές τελείες.",
    "Mono ink": "Μελάνι μονόχρωμου",
}
