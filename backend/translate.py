"""Translation module with English-pivot architecture, multi-provider fallback, and caching."""
import logging
import re
from functools import lru_cache
import requests
from deep_translator import GoogleTranslator, MyMemoryTranslator
import config

log = logging.getLogger("translate")

# Map two-letter codes to MyMemory regional dialects
MYMEMORY_MAP = {
    "en": "en-US",
    "ta": "ta-IN",
    "hi": "hi-IN",
    "te": "te-IN",
    "ml": "ml-IN",
    "kn": "kn-IN",
}


def clean_text(text: str) -> str:
    """Strips XML/HTML tags and trims whitespace."""
    if not text:
        return ""
    cleaned = re.sub(r"<[^>]+>", "", text)
    return cleaned.strip()


def _translate_single_step(text: str, source: str | None, target: str) -> str:
    cleaned = clean_text(text)
    if not cleaned:
        return ""

    src = source if source in config.LANGS else "auto"
    if src == target:
        return cleaned

    errors = []

    # Strategy 1: Google API client (gtx) with custom headers
    try:
        url = "https://translate.googleapis.com/translate_a/single"
        params = {"client": "gtx", "sl": src, "tl": target, "dt": "t", "q": cleaned}
        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
        r = requests.get(url, params=params, headers=headers, timeout=5)
        if r.status_code == 200:
            data = r.json()
            translated = clean_text("".join(part[0] for part in data[0] if part and part[0]))
            if translated:
                return translated
    except Exception as e:
        errors.append(f"Google API: {e}")

    # Strategy 2: MyMemoryTranslator
    try:
        src_mem = MYMEMORY_MAP.get(src, src)
        tgt_mem = MYMEMORY_MAP.get(target, target)
        if src_mem != "auto":
            res = clean_text(MyMemoryTranslator(source=src_mem, target=tgt_mem).translate(cleaned))
            if res:
                log.info("Translated via MyMemory fallback: '%s' -> '%s'", cleaned, res)
                return res
    except Exception as e:
        errors.append(f"MyMemory: {e}")

    # Strategy 3: Standard deep-translator GoogleTranslator scraper
    try:
        res = clean_text(GoogleTranslator(source=src, target=target).translate(cleaned))
        if res:
            return res
    except Exception as e:
        errors.append(f"GoogleTranslator: {e}")

    log.error("All providers failed for: '%s' (%s -> %s). Errors: %s", cleaned, src, target, errors)
    raise RuntimeError(f"Translation temporarily unavailable ({src} -> {target})")


@lru_cache(maxsize=2048)
def _translate_cached(text: str, source: str | None, target: str) -> str:
    cleaned = clean_text(text)
    if not cleaned:
        return ""

    src = source if source in config.LANGS else "auto"
    if src == target:
        return cleaned

    # Pivot Translation via English for regional-to-regional pairs (e.g. Tamil -> Hindi)
    # Direct regional-to-regional databases often have low quality transliterations (e.g. 'Gud Morning').
    # Pivoting via English produces natural, authentic vocabulary (e.g. 'शुभ प्रभात').
    if src != "en" and target != "en" and src != "auto":
        log.info("Performing English pivot translation: %s -> en -> %s", src, target)
        english_pivot = _translate_single_step(cleaned, src, "en")
        return _translate_single_step(english_pivot, "en", target)

    return _translate_single_step(cleaned, src, target)


def translate(text: str, source: str | None, target: str) -> str:
    if target not in config.LANGS:
        raise ValueError(f"Unsupported target language: {target}")
    return _translate_cached(text, source, target)
