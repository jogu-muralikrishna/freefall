"""Tests for cross-platform voice TTS replies and CLI spoken summary selection."""

from types import SimpleNamespace

from freefall.audio import speak
from freefall.cli import _spoken_reply


def test_clean_for_speech_strips_markdown_and_caps():
    assert speak.clean_for_speech("## Hello `world`\n- **item** one") == "Hello world - item one"
    long = "word " * 200
    cleaned = speak.clean_for_speech(long)
    assert len(cleaned) <= speak.MAX_SPEECH_CHARS + 1
    assert cleaned.endswith(".")


def test_speak_text_disabled_by_env(monkeypatch):
    monkeypatch.setenv("FREEFALL_NO_TTS", "1")
    assert speak.speak_text("Okay, Telegram is opened.") is False


def test_speak_text_runs_platform_command(monkeypatch):
    monkeypatch.delenv("FREEFALL_NO_TTS", raising=False)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(speak.subprocess, "run", fake_run)
    monkeypatch.setattr(speak, "_speech_command", lambda text: (["fake-tts", text], {"FREEFALL_SAY_TEXT": text}))
    assert speak.speak_text("Okay, Telegram is opened.") is True
    assert calls[0][0] == ["fake-tts", "Okay, Telegram is opened."]


def test_spoken_reply_speaks_for_questions_and_open_only():
    brain = SimpleNamespace(said=["The time is 10 AM."], _opened=None)
    res = SimpleNamespace(status="done", summary="Answered", error=None)
    assert _spoken_reply(res, brain, "what time is it") == "The time is 10 AM."

    brain = SimpleNamespace(said=[], _opened="Telegram")
    res = SimpleNamespace(status="done", summary="Okay, Telegram is opened.", error=None)
    assert _spoken_reply(res, brain, "open telegram") == "Okay, Telegram is opened."

    res_generic = SimpleNamespace(status="done", summary="done", error=None)
    assert _spoken_reply(res_generic, brain, "open telegram") == "Okay, Telegram is opened."

    # Silent task: no say/answer, no opened app, not a question -> silent.
    brain_none = SimpleNamespace(said=[], _opened=None)
    res_scroll = SimpleNamespace(status="done", summary="Scrolled down", error=None)
    assert _spoken_reply(res_scroll, brain_none, "scroll down") == ""

    # Question without say/answer -> speaks summary.
    assert _spoken_reply(res, brain_none, "what is on my screen?") == "Okay, Telegram is opened."
