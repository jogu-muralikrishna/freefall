"""Cross-platform text-to-speech for spoken voice replies."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys

MAX_SPEECH_CHARS = 600


def clean_for_speech(text: str) -> str:
    """Strip markdown formatting and collapse whitespace for natural speech."""
    if not isinstance(text, str):
        return ""
    cleaned = re.sub(r"[`*_#>]+", " ", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > MAX_SPEECH_CHARS:
        cleaned = cleaned[:MAX_SPEECH_CHARS].rsplit(" ", 1)[0].rstrip(",;:") + "."
    return cleaned


_warned_lang: set[str] = set()


def _lang_of(text: str) -> str:
    if re.search(r"[\u0C00-\u0C7F]", text):
        return "te"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    return ""


def _speech_command(text: str) -> tuple[list[str], dict[str, str]] | None:
    if sys.platform == "win32":
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$picked = $false; "
            "if ($env:FREEFALL_SAY_LANG) { "
            "$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like ($env:FREEFALL_SAY_LANG + '*') } | Select-Object -First 1; "
            "if ($v) { $s.SelectVoice($v.VoiceInfo.Name); $picked = $true } else { exit 4 } } "
            "if (-not $picked) { try { if ($env:FREEFALL_VOICE_GENDER -eq 'male') { "
            "$s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Male) } else { "
            "$s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female) } } catch {} } "
            "$s.Rate = 1; "
            "$s.Speak($env:FREEFALL_SAY_TEXT)"
        )
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script]
        env = {"FREEFALL_SAY_TEXT": text, "FREEFALL_SAY_LANG": _lang_of(text)}
        return cmd, env
    if sys.platform == "darwin":
        if shutil.which("say"):
            return ["say", text], {}
        return None
    for tool in ("spd-say", "espeak-ng", "espeak"):
        if shutil.which(tool):
            return [tool, text], {}
    return None


def speak_text(text: str, *, timeout: float = 30.0) -> bool:
    """Speak `text` aloud using the OS text-to-speech engine. Returns True on success."""
    if os.environ.get("FREEFALL_NO_TTS") == "1":
        return False
    cleaned = clean_for_speech(text)
    if not cleaned:
        return False
    spec = _speech_command(cleaned)
    if spec is None:
        return False
    cmd, extra_env = spec
    env = dict(os.environ, **extra_env) if extra_env else None
    kwargs: dict[str, object] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "timeout": timeout,
        "env": env,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        res = subprocess.run(cmd, **kwargs)  # type: ignore[call-overload]
        if res.returncode == 4:
            lang = _lang_of(cleaned)
            if lang not in _warned_lang:
                _warned_lang.add(lang)
                print(
                    f"[voice] No Windows voice installed for '{lang}'. Add one in Settings > Time & language > "
                    "Speech > Add voices. The reply is shown as text only."
                )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
