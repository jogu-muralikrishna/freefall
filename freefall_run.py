"""Freefall voice runner: Gemini 3.5 Flash, quota/key error detection, auto fallback.

Run by Freefall-Voice.bat with the engine's venv python. Env overrides:
  FREEFALL_MODEL           main model          (default gemini-3.5-flash)
  FREEFALL_STT_MODEL       speech-to-text model (default = main model)
  FREEFALL_FALLBACK_MODEL  used when the main model's quota is gone (default gemini-3.1-flash-lite)
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import deque

BASE = os.path.dirname(os.path.abspath(__file__))
# Works with both layouts: engine in .\engine (old) or engine at the repo root (new).
ENGINE = os.path.join(BASE, "engine") if os.path.isfile(os.path.join(BASE, "engine", "pyproject.toml")) else BASE

MODEL = os.environ.get("FREEFALL_MODEL", "gemini-3.5-flash").strip()
STT = os.environ.get("FREEFALL_STT_MODEL", "").strip() or MODEL
FALLBACK = os.environ.get("FREEFALL_FALLBACK_MODEL", "gemini-3.1-flash-lite").strip()

QUOTA = re.compile(r"HTTP 429|status[ :=]+429|\b429 (?:Too|Client)|RESOURCE_EXHAUSTED|exceeded your current quota|quota exceeded|rate.?limit(?:ed| exceeded)|too many requests", re.I)
BADKEY = re.compile(r"API key not valid|API_KEY_INVALID|API key expired|HTTP 40[13]|status[ :=]+40[13]", re.I)
NOMODEL = re.compile(r"HTTP 404|status[ :=]+404|is not found for API|not supported for generateContent", re.I)
DAILY = re.compile(r"per.?day|daily|PerDayPer", re.I)
API_BASE = os.environ.get("FREEFALL_API_BASE", "https://generativelanguage.googleapis.com/v1beta/models")
SLOW_MS = 6000  # a model slower than this is not good for live voice
DELAY = re.compile(r'retry(?:Delay)?\D{0,12}?(\d+(?:\.\d+)?)\s*s', re.I)


def say(msg=""):
    print(msg, flush=True)


def box(title, lines):
    say()
    say("=" * 58)
    say(f"  {title}")
    for ln in lines:
        say(f"  {ln}")
    say("=" * 58)
    say()


def run_once(main_model, stt_model):
    cmd = [
        sys.executable, "-X", "utf8", "-m", "freefall.cli", "run",
        "--provider", f"gemini:{main_model}",
        "--stt", f"gemini:{stt_model}",
        "--live", "--yes-live", "--no-confirm", "--voice",
    ]
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", FORCE_COLOR="1")
    tail = deque(maxlen=15)
    proc = subprocess.Popen(
        cmd, cwd=ENGINE, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    try:
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            tail.append(line)
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        raise
    return proc.returncode, "\n".join(tail)


def preflight(model, timeout=10):
    """One tiny request before starting: returns (status, detail_ms_or_text)."""
    url = f"{API_BASE}/{model}:generateContent"
    body = json.dumps({"contents": [{"parts": [{"text": "hi"}]}]}).encode()
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "x-goog-api-key": os.environ.get("GEMINI_API_KEY", "").strip(),
    })
    t0 = time.time()
    try:
        urllib.request.urlopen(req, timeout=timeout).read()
        return "ok", int((time.time() - t0) * 1000)
    except urllib.error.HTTPError as e:
        return f"http{e.code}", e.read().decode("utf-8", "replace")[:400]
    except Exception as e:  # timeout or no connection
        return "slow", str(e)


def pick_model(main_model, stt_model):
    """Switch to the fallback model before starting if the main one is too slow or unusable."""
    if main_model == FALLBACK:
        return main_model, stt_model
    say(f"Checking {main_model} speed...")
    status, detail = preflight(main_model)
    problem = None
    if status == "ok":
        if detail > SLOW_MS:
            problem = f"{main_model} answered in {detail} ms (too slow for live voice)."
        else:
            say(f"{main_model} OK ({detail} ms)")
    elif status == "slow":
        problem = f"{main_model} did not answer within 10 seconds."
    elif status in ("http401", "http403") or BADKEY.search(str(detail)):
        return main_model, stt_model  # key problem: the main loop shows the key message
    elif status == "http429":
        problem = f"{main_model} limit is reached right now."
    else:
        problem = f"{main_model} is not available for your key ({status})."
    if problem:
        box("USING THE FASTER BACKUP MODEL", [problem, f"Switching to {FALLBACK} for this session."])
        main_model = FALLBACK
        stt_model = FALLBACK if stt_model == MODEL else stt_model
    return main_model, stt_model


def countdown(seconds):
    for left in range(int(seconds), 0, -1):
        print(f"\r  Waiting {left:>2}s for the limit to reset... ", end="", flush=True)
        time.sleep(1)
    print("\r" + " " * 50 + "\r", end="", flush=True)


def main():
    if not os.environ.get("GEMINI_API_KEY"):
        box("GEMINI_API_KEY missing", ['Run once: setx GEMINI_API_KEY "your-key"', "Then reopen this launcher."])
        return 2

    main_model, stt_model = MODEL, STT
    minute_hits = 0
    main_model, stt_model = pick_model(main_model, stt_model)
    say(f"Model: {main_model}   Speech-to-text: {stt_model}   Fallback: {FALLBACK}")

    while True:
        say()
        say("[Listening for your next voice command...]")
        code, tail = run_once(main_model, stt_model)

        if BADKEY.search(tail):
            box("API KEY PROBLEM", [
                "Google rejected your key (invalid, expired or no access).",
                "Make a new one: https://aistudio.google.com/apikey",
                'Then run: setx GEMINI_API_KEY "new-key"  and reopen.',
                "Test it any time with: Check-GeminiKey.ps1",
            ])
            return 2

        if QUOTA.search(tail):
            daily = bool(DAILY.search(tail))
            m = DELAY.search(tail)
            wait = min(65, max(5, float(m.group(1)))) if m else 30
            if daily:
                if main_model != FALLBACK:
                    box("DAILY LIMIT REACHED (AI key)", [
                        f"{main_model} used up today's free requests.",
                        f"Switching to {FALLBACK} (separate limit) for this session.",
                    ])
                    main_model = FALLBACK
                    stt_model = FALLBACK if stt_model == MODEL else stt_model
                    minute_hits = 0
                    continue
                box("DAILY LIMIT REACHED on both models", [
                    "Free quota is finished for today (resets at midnight Pacific time, about 12:30-1:30 PM IST).",
                    "Options: wait till tomorrow, use a key from a NEW Google",
                    "project in AI Studio, or enable billing on the project.",
                ])
                return 3
            minute_hits += 1
            if minute_hits >= 2 and main_model != FALLBACK:
                box("RATE LIMIT (too many requests per minute)", [
                    f"Switching to {FALLBACK} to keep going.",
                ])
                main_model = FALLBACK
                stt_model = FALLBACK if stt_model == MODEL else stt_model
                minute_hits = 0
                continue
            box("RATE LIMIT (too many requests per minute)", [
                f"Retrying in about {int(wait)}s. Speak slower or less often.",
            ])
            countdown(wait)
            continue

        if NOMODEL.search(tail) and code != 0:
            if main_model != FALLBACK:
                box("MODEL NOT AVAILABLE for your key", [
                    f"{main_model} was not found. Switching to {FALLBACK}.",
                ])
                main_model = FALLBACK
                stt_model = FALLBACK if stt_model == MODEL else stt_model
                continue
            box("MODEL NOT AVAILABLE", ["Run Check-GeminiKey.ps1 to see which models your key can use."])
            return 3

        minute_hits = 0
        time.sleep(0.2)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        say("\nStopped.")
        sys.exit(0)
