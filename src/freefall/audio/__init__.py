"""Audio: sources (WAV, mic), energy VAD, pluggable STT, voice pipeline."""

from .sources import mic_chunks, read_wav, wav_chunks, write_wav
from .speak import speak_text
from .stt import FakeSTT, FallbackSTT, make_stt
from .vad import EnergyVAD, rms_dbfs
from .voice import VoiceEvent, VoicePipeline

__all__ = [
    "EnergyVAD",
    "FakeSTT",
    "FallbackSTT",
    "VoiceEvent",
    "VoicePipeline",
    "make_stt",
    "mic_chunks",
    "read_wav",
    "rms_dbfs",
    "speak_text",
    "wav_chunks",
    "write_wav",
]
