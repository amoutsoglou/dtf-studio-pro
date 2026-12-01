"""
i18n.py - Minimal UI translation layer.

Source strings in the code are English. Other languages are dictionaries
{english_text: translated_text} in the ``locales`` package (one module per area,
e.g. ``locales/el_ui.py`` defines ``EL = {...}``). All modules whose name starts
with the language code are merged.

Usage:
    from core.i18n import tr
    label = tr("White passes")
    msg = tr("Ready in {t}s", t=1.2)      # placeholders are filled AFTER translation

Rules:
- Call tr() at display time, never at import time (module-level constants stay
  English and are translated where they are shown).
- The language is chosen once at startup (set_lang); changing it needs a restart.
- Missing translations fall back to English.
"""
import importlib
import pkgutil

LANGUAGES = {"en": "English", "el": "Ελληνικά"}

_lang = "en"
_table = {}


def _load(lang: str) -> dict:
    table = {}
    if lang == "en":
        return table
    try:
        import locales
    except ImportError:
        return table
    for mod in pkgutil.iter_modules(locales.__path__):
        if not mod.name.startswith(lang + "_"):
            continue
        m = importlib.import_module(f"locales.{mod.name}")
        table.update(getattr(m, lang.upper(), {}) or {})
    return table


def set_lang(lang: str) -> None:
    global _lang, _table
    _lang = lang if lang in LANGUAGES else "en"
    _table = _load(_lang)


def get_lang() -> str:
    return _lang


def tr(text: str, **kw) -> str:
    out = _table.get(text, text) if _table else text
    if kw:
        try:
            return out.format(**kw)
        except (KeyError, IndexError, ValueError):
            return text.format(**kw)
    return out
