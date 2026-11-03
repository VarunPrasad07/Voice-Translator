"""Speech-to-Text. Swap this module's body to use another provider."""
from faster_whisper import WhisperModel
import config

_model = None


def load():
    global _model
    if _model is None:
        _model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
    return _model


def transcribe(path: str, language: str | None = None) -> dict:
    """language=None means auto-detect."""
    segments, info = load().transcribe(
        path,
        language=language,
        vad_filter=True,
        beam_size=5,
        # Each upload is one isolated utterance, so there is no previous
        # context to condition on. Letting Whisper carry text over from the
        # previous clip makes it repeat itself on short or noisy audio.
        condition_on_previous_text=False,
        # Do not pad short clips with silence, which confuses the decoder
        # on segments that are only a couple of seconds long.
        without_timestamps=True,
    )
    text = " ".join(s.text.strip() for s in segments).strip()
    return {"text": text, "language": info.language}
