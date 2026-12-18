"""Tests for Gemini key-aware defaults, STT 429/quota fallback, and doctor key validation."""

import asyncio
from unittest.mock import patch

import httpx

from freefall import cli
from freefall.audio import FallbackSTT, make_stt, stt as stt_mod
from freefall.config import Config
from freefall.providers import _http as http_mod

KEY_ENVS = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY", "DEEPSEEK_API_KEY")


def _clear_keys(monkeypatch):
    for name in KEY_ENVS:
        monkeypatch.delenv(name, raising=False)


def test_key_defaults_prefer_gemini_when_only_gemini_key_set(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey123456")
    cfg = Config()
    chosen = cli._apply_key_defaults(cfg)
    assert cfg.provider == "gemini:gemini-3.1-flash-lite"
    assert cfg.stt == "gemini:gemini-3.1-flash-lite"
    assert cfg.decider == "structured:gemini:gemini-3.1-flash-lite"
    assert len(chosen) == 3 and all("GEMINI_API_KEY" in item for item in chosen)


def test_key_defaults_respect_explicitly_named_settings(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey123456")
    cfg = Config(stt="openai:gpt-4o-mini-transcribe", named=frozenset({"stt"}))
    cli._apply_key_defaults(cfg)
    assert cfg.stt == "openai:gpt-4o-mini-transcribe"
    assert cfg.provider == "gemini:gemini-3.1-flash-lite"


def test_stt_429_rate_limit_retries_up_to_3_and_succeeds(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123456")
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls <= 3:
            return httpx.Response(429, headers={"retry-after": "0.01"}, json={"error": {"message": "rate limit"}})
        return httpx.Response(200, json={"text": "open notepad"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            with patch.object(stt_mod, "client", return_value=c):
                rec = make_stt("openai:gpt-4o-mini-transcribe", Config())
                return await rec.transcribe(b"\x00\x10" * 1600, 16000)

    assert asyncio.run(run()) == "open notepad"
    assert calls == 4


def test_stt_insufficient_quota_switches_to_gemini_stt(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123456")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey123456")
    seen_hosts: list[str] = []
    notes: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_hosts.append(req.url.host)
        if req.url.host == "api.openai.com":
            return httpx.Response(
                429,
                json={"error": {"message": "You exceeded your current quota", "code": "insufficient_quota"}},
            )
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "open calc"}]}}]})

    async def run():
        cfg = Config()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            with patch.object(stt_mod, "client", return_value=c):
                primary = make_stt("openai:gpt-4o-mini-transcribe", cfg)
                stt = FallbackSTT(
                    primary,
                    lambda: make_stt("gemini:gemini-3.1-flash-lite", cfg),
                    on_switch=notes.append,
                )
                return await stt.transcribe(b"\x00\x10" * 1600, 16000), stt.name

    text, active_name = asyncio.run(run())
    assert text == "open calc"
    assert active_name == "gemini:gemini-3.1-flash-lite"
    assert seen_hosts == ["api.openai.com", "generativelanguage.googleapis.com"]
    assert notes and "insufficient quota" in notes[0] and "gemini:gemini-3.1-flash-lite" in notes[0]


def test_doctor_key_validation_and_prefix_warnings(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "AIzaGeminiKeyInOpenAI12345")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaValidGeminiKey12345")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-no-credit-12345")

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.openai.com":
            return httpx.Response(401, json={"error": {"message": "Incorrect API key"}})
        if req.url.host == "openrouter.ai":
            return httpx.Response(429, json={"error": {"code": "insufficient_quota"}})
        return httpx.Response(200, json={"models": []})

    async def run():
        cfg = Config()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            with patch.object(http_mod, "client", return_value=c):
                return (
                    await cli._validate_key("openai", cfg),
                    await cli._validate_key("gemini", cfg),
                    await cli._validate_key("openrouter", cfg),
                )

    assert asyncio.run(run()) == ("invalid (401)", "valid", "no credit (429)")
    assert "Gemini" in (cli._key_prefix_warning("openai", "AIzaGeminiKeyInOpenAI12345") or "")
    assert "Gemini" in (cli._key_prefix_warning("openai", "AQ.GeminiKey123") or "")
    assert "OpenAI" in (cli._key_prefix_warning("gemini", "sk-proj-123") or "")
