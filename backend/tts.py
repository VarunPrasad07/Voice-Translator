"""Text-to-Speech. Swap this module's body to use another provider."""
from pathlib import Path
from gtts import gTTS
import config


def synthesize(text: str, lang: str, out_path: Path) -> None:
    if lang not in config.LANGS:
        raise ValueError(f"Unsupported TTS language: {lang}")
    gTTS(text=text, lang=lang).save(str(out_path))
