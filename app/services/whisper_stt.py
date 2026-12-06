from __future__ import annotations

from pathlib import Path
from typing import Tuple

from app.config import settings

DEMO_ROJAK_TRANSCRIPT = (
    "Kelas 2 Bestari hari ni 25 orang faham, 5 orang lagi macam Ahmad Zulkifli "
    "masih keliru tajuk ketumpatan."
)


def is_faster_whisper_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


def transcribe_audio_local(audio_path: Path | None = None, demo_fallback_text: str | None = None) -> Tuple[str, str, float | None]:
    """
    Transcribe local audio using faster-whisper (small, int8) if installed.
    Returns (transcript, engine_name, duration_seconds).
    """
    if audio_path is not None and audio_path.exists() and is_faster_whisper_available():
        from faster_whisper import WhisperModel

        model = WhisperModel(
            settings.whisper_model,
            device="auto",
            compute_type=settings.whisper_compute_type,
        )
        segments, info = model.transcribe(str(audio_path), language="ms", beam_size=3)
        text = " ".join(seg.text.strip() for seg in segments).strip()
        duration = getattr(info, "duration", None)
        return (
            text or (demo_fallback_text or DEMO_ROJAK_TRANSCRIPT),
            f"faster-whisper:{settings.whisper_model}-{settings.whisper_compute_type}",
            duration,
        )

    fallback = (demo_fallback_text or DEMO_ROJAK_TRANSCRIPT).strip()
    return fallback, "edge-stt-demo (faster-whisper not installed)", 9.8
