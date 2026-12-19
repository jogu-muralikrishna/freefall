"""Freefall voice runner: Gemini, key checks, speed check, auto fallback, app-not-found help.

Run by Freefall-Voice.bat with the engine's venv python. Env overrides:
  FREEFALL_MODEL           main model          (default gemini-3.5-flash)
  FREEFALL_STT_MODEL       speech-to-text model (default = main model)
  FREEFALL_FALLBACK_MODEL  used when the main model is slow, limited or missing (default gemini-3.1-flash-lite)
  FREEFALL_NO_CACHE=1      always re-test the main model at start (ignore the 2-hour memory)

What this launcher protects your users from:
  * a stale or badly pasted GEMINI_API_KEY (it reads the saved key, trims spaces and quotes)
  * a placeholder key such as "your-key-here"
  * a main model that hangs or is slow (it switches to the fast backup before starting)
  * waiting 10 seconds on every start when the main model is known to be slow
  * "could not find app or path: X" (it looks for the app and adds a Start menu shortcut)
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque

BASE = os.path.dirname(os.path.abspath(__file__))
# Works with both layouts: engine in .\engine (old) or engine at the repo root (new).
ENGINE = os.path.join(BASE, "engine") if os.path.isfile(os.path.join(BASE, "engine", "pyproject.toml")) else BASE

FALLBACK = os.environ.get("FREEFALL_FALLBACK_MODEL", "gemini-3.1-flash-lite").strip()
MODEL = os.environ.get("FREEFALL_MODEL", FALLBACK).strip()  # normal work: fast and light
HEAVY = os.environ.get("FREEFALL_HEAVY_MODEL", "gemini-3.5-flash").strip()  # heavy projects: used directly
STT = os.environ.get("FREEFALL_STT_MODEL", "").strip() or FALLBACK
LANG = os.environ.get("FREEFALL_LANG", "").strip()  # e.g. te for Telugu, hi for Hindi; empty = auto
NAME = os.environ.get("FREEFALL_WAKE_NAME", "krishna").strip().title() or "Krishna"

QUOTA = re.compile(
    r"HTTP 429|status[ :=]+429|\b429 (?:Too|Client)|RESOURCE_EXHAUSTED|exceeded your current quota|quota exceeded|rate.?limit(?:ed| exceeded)|too many requests",
    re.I,
)
BADKEY = re.compile(r"API key not valid|API_KEY_INVALID|API key expired|HTTP 40[13]|status[ :=]+40[13]", re.I)
NOMODEL = re.compile(r"HTTP 404|status[ :=]+404|is not found for API|not supported for generateContent", re.I)
DAILY = re.compile(r"per.?day|daily|PerDayPer", re.I)
DELAY = re.compile(r"retry(?:Delay)?\D{0,12}?(\d+(?:\.\d+)?)\s*s", re.I)
APPFAIL = re.compile(r"could not find app or path:\s*(.+?)\s*$", re.I)
API_BASE = os.environ.get("FREEFALL_API_BASE", "https://generativelanguage.googleapis.com/v1beta/models")
SLOW_MS = 6000  # a model slower than this is not good for live voice
PREFLIGHT_SECS = 10  # give up waiting after this long
CACHE_TTL = 2 * 3600  # remember "main model was slow" for 2 hours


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


# ---------------------------------------------------------------- API key


def load_key():
    """Return the key to use. On Windows the key saved with setx wins over a stale
    value left in an old PowerShell window. Spaces and quotes are trimmed."""
    saved = ""
    if os.name == "nt":
        try:
            import winreg

            places = (
                (winreg.HKEY_CURRENT_USER, "Environment"),
                (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
            )
            for hive, path in places:
                try:
                    with winreg.OpenKey(hive, path) as k:
                        val, _ = winreg.QueryValueEx(k, "GEMINI_API_KEY")
                    if str(val).strip():
                        saved = str(val)
                        break
                except OSError:
                    continue
        except Exception:
            pass
    proc = os.environ.get("GEMINI_API_KEY", "")

    def clean(s):
        return s.strip().strip('"').strip("'").strip()

    key = clean(saved) or clean(proc)
    stale = bool(clean(saved)) and bool(clean(proc)) and clean(saved) != clean(proc)
    if key:
        os.environ["GEMINI_API_KEY"] = key  # the engine inherits the cleaned key
    return key, stale


def key_problem(key):
    """Return a short message when the key is clearly not a real key, else ''."""
    low = key.lower()
    if re.search(r"\s", key):
        return "The key has a space inside it (bad copy and paste)."
    if len(key) < 20:
        return f"The key is only {len(key)} characters long. Real keys are much longer."
    if any(w in low for w in ("your-key", "your_key", "yourkey", "paste", "api-key", "api_key", "here", "...")):
        return "The key looks like placeholder text, not a real key."
    return ""


# ---------------------------------------------------------------- engine process


def run_once(main_model, stt_model):
    cmd = [
        sys.executable,
        "-X",
        "utf8",
        "-m",
        "freefall.cli",
        "run",
        "--provider",
        f"gemini:{main_model}",
        "--stt",
        f"gemini:{stt_model}",
        "--live",
        "--yes-live",
        "--no-confirm",
        "--voice",
    ]
    if LANG:
        cmd += ["--stt-language", LANG]
    control = None
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", FORCE_COLOR="1")
    tail = deque(maxlen=15)
    hinted = set()
    proc = subprocess.Popen(
        cmd,
        cwd=ENGINE,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    try:
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            tail.append(line)
            mc = re.search(r"\[\[CONTROL:(\w+)\]\]", line)
            if mc:
                control = mc.group(1)
            m = APPFAIL.search(re.sub(r"\x1b\[[0-9;]*m", "", line))
            if m:
                name = m.group(1).strip().strip("\"'.")
                if name and name.lower() not in hinted:
                    hinted.add(name.lower())
                    threading.Thread(target=app_help, args=(name,), daemon=True).start()
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        raise
    return proc.returncode, "\n".join(tail), control


def tts(text):
    """Say something out loud with the engine's voice (girl voice by default). Never raises."""
    try:
        src = os.path.join(ENGINE, "src")
        if os.path.isdir(src) and src not in sys.path:
            sys.path.insert(0, src)
        from freefall.audio.speak import speak_text

        speak_text(text)
    except Exception:
        pass


# ---------------------------------------------------------------- "could not find app" help


def _ps(script, extra_env=None, timeout=20):
    env = dict(os.environ, **(extra_env or {}))
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )
    return (r.stdout or "").strip()


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def find_exe(name):
    """Look for NAME's program in the usual install folders (shallow search)."""
    key = _norm(name)
    if len(key) < 3:
        return None
    roots = [
        os.environ.get("APPDATA"),
        os.environ.get("LOCALAPPDATA"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs") if os.environ.get("LOCALAPPDATA") else None,
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramFiles(x86)"),
    ]
    skip = re.compile(r"unins|update|setup|crash|helper|installer", re.I)
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        try:
            entries = os.listdir(root)
        except OSError:
            continue
        for d in entries:
            if key not in _norm(d):
                continue
            base = os.path.join(root, d)
            if not os.path.isdir(base):
                continue
            for cur, dirs, files in os.walk(base):
                if cur[len(base) :].count(os.sep) >= 2:
                    dirs[:] = []
                for f in files:
                    if f.lower().endswith(".exe") and key in _norm(f[:-4]) and not skip.search(f):
                        return os.path.join(cur, f)
    return None


def app_help(name):
    """Runs in the background when Freefall says it could not open an app."""
    try:
        if os.name != "nt":
            return
        # 1) Windows may list it under a longer name, e.g. "Telegram Desktop".
        found = _ps(
            'Get-StartApps | Where-Object { $_.Name -like ("*" + $env:FF_NAME + "*") } | '
            "Select-Object -First 3 -ExpandProperty Name",
            {"FF_NAME": name},
        )
        names = [n.strip() for n in found.splitlines() if n.strip()]
        if names:
            box(
                f"CAN'T OPEN '{name}' BY THAT NAME",
                [
                    "Windows lists it as: " + ", ".join(names),
                    f'Say it exactly like that, for example: "Open {names[0]}".',
                ],
            )
            return
        # 2) Installed, but not in the Start menu: add a shortcut with the spoken name.
        exe = find_exe(name)
        if exe:
            start = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")
            lnk = os.path.join(start, name.strip().title() + ".lnk")
            _ps(
                "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:FF_LNK);"
                "$s.TargetPath=$env:FF_EXE;$s.Save()",
                {"FF_LNK": lnk, "FF_EXE": exe},
            )
            if os.path.isfile(lnk):
                box(
                    f"FIXED: ADDED '{name}' TO THE START MENU",
                    [
                        f"Found it at: {exe}",
                        f'Now say the command again: "Open {name}".',
                    ],
                )
                return
        # 3) Not installed.
        box(
            f"'{name}' IS NOT INSTALLED (or has another name)",
            [
                "Install it first, then say the command again.",
                f"To search: winget search {name}",
                "Tip: say the app's name exactly as the Start menu shows it.",
            ],
        )
    except Exception:
        pass


# ---------------------------------------------------------------- model speed check


def _cache_file():
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = os.path.join(root, "Freefall")
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        return None
    return os.path.join(folder, "model_check.json")


def _key_id():
    return hashlib.sha256(os.environ.get("GEMINI_API_KEY", "").encode()).hexdigest()[:12]


def cache_read(model):
    if os.environ.get("FREEFALL_NO_CACHE"):
        return None
    path = _cache_file()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        if d.get("model") == model and d.get("key") == _key_id() and time.time() - d.get("time", 0) < CACHE_TTL:
            return d
    except Exception:
        pass
    return None


def cache_write(model, problem):
    path = _cache_file()
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as fh:
            if problem:
                json.dump({"model": model, "key": _key_id(), "time": time.time(), "problem": problem}, fh)
            else:
                json.dump({}, fh)
    except Exception:
        pass


def preflight(model, timeout=PREFLIGHT_SECS):
    """One tiny request before starting: returns (status, detail_ms_or_text)."""
    url = f"{API_BASE}/{model}:generateContent"
    body = json.dumps({"contents": [{"parts": [{"text": "hi"}]}]}).encode()
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": os.environ.get("GEMINI_API_KEY", "").strip(),
        },
    )
    t0 = time.time()
    try:
        urllib.request.urlopen(req, timeout=timeout).read()
        return "ok", int((time.time() - t0) * 1000)
    except urllib.error.HTTPError as e:
        return f"http{e.code}", e.read().decode("utf-8", "replace")[:400]
    except Exception as e:  # timeout or no connection
        return "slow", str(e)


def pick_model(main_model, stt_model):
    """Returns (main, stt, fatal). Switches to the fallback before starting if the main
    model is too slow or unusable. fatal=True means the key itself is wrong."""
    if main_model == FALLBACK:
        return main_model, stt_model, False

    cached = cache_read(main_model)
    if cached:
        mins = max(1, int((CACHE_TTL - (time.time() - cached["time"])) / 60))
        box(
            "USING THE FASTER BACKUP MODEL",
            [
                cached.get("problem", f"{main_model} was slow earlier."),
                f"Switching to {FALLBACK} (will test {main_model} again in about {mins} min).",
            ],
        )
        return FALLBACK, (FALLBACK if stt_model == MODEL else stt_model), False

    say(f"Checking {main_model} speed (up to {PREFLIGHT_SECS} seconds)...")
    status, detail = preflight(main_model)
    problem = None
    if status == "ok":
        if detail > SLOW_MS:
            problem = f"{main_model} answered in {detail} ms (too slow for live voice)."
        else:
            say(f"{main_model} OK ({detail} ms)")
            cache_write(main_model, None)
    elif status == "slow":
        problem = f"{main_model} did not answer within {PREFLIGHT_SECS} seconds."
    elif (
        BADKEY.search(str(detail))
        or status in ("http401", "http403")
        or (status == "http400" and re.search(r"API key|API_KEY", str(detail), re.I))
    ):
        box(
            "API KEY PROBLEM",
            [
                "Google rejected your key (invalid, expired or no access).",
                "Make a new one: https://aistudio.google.com/apikey",
                'Then run: setx GEMINI_API_KEY "new-key"  and reopen this launcher.',
                "Test it any time with: Check-GeminiKey.ps1",
            ],
        )
        return main_model, stt_model, True
    elif status == "http429":
        problem = f"{main_model} limit is reached right now."
    else:
        problem = f"{main_model} is not available for your key ({status})."

    if problem:
        cache_write(main_model, problem)
        box("USING THE FASTER BACKUP MODEL", [problem, f"Switching to {FALLBACK} for this session."])
        main_model = FALLBACK
        stt_model = FALLBACK if stt_model == MODEL else stt_model
    return main_model, stt_model, False


def countdown(seconds):
    for left in range(int(seconds), 0, -1):
        print(f"\r  Waiting {left:>2}s for the limit to reset... ", end="", flush=True)
        time.sleep(1)
    print("\r" + " " * 50 + "\r", end="", flush=True)


# ---------------------------------------------------------------- main loop


def main():
    key, stale = load_key()
    if not key:
        box(
            "GEMINI_API_KEY missing",
            [
                "Get a key: https://aistudio.google.com/apikey",
                'Run once: setx GEMINI_API_KEY "your-real-key"',
                "Then close PowerShell and reopen this launcher.",
            ],
        )
        return 2
    bad = key_problem(key)
    if bad:
        box(
            "YOUR API KEY LOOKS WRONG",
            [
                bad,
                "Make a new one: https://aistudio.google.com/apikey",
                'Then run: setx GEMINI_API_KEY "your-real-key"  and reopen.',
            ],
        )
        return 2
    if stale:
        say("Note: an older key was left in this window. Using the key you saved with setx.")

    argv = sys.argv[1:]
    main_model, stt_model = (HEAVY if "--heavy" in argv else MODEL), STT
    minute_hits = 0
    if main_model not in (FALLBACK, HEAVY):  # a custom model: test it first. Normal and heavy start directly.
        main_model, stt_model, fatal = pick_model(main_model, stt_model)
        if fatal:
            return 2
    say(f"Model: {main_model}   Speech-to-text: {stt_model}   Fallback: {FALLBACK}")
    say(f"Say: 'Hey {NAME}' wake | 'stop listening' sleep | 'switch to live mode' | 'switch to action mode' | 'heavy mode' | 'normal mode'")
    wake_on = "--no-wake" not in argv and os.environ.get("FREEFALL_WAKE", "1") != "0"
    mode = "live" if "--live-chat" in argv else "action"
    awake = not wake_on
    while True:
        if not awake:
            say()
            say(f"[Sleeping. Say 'Hey {NAME}' to wake me. Ctrl+C to quit.]")
            import wake

            if wake.wait_for_wake(say) is None:
                say("  Staying awake (wake name unavailable on this PC).")
                wake_on = False
            else:
                tts(f"Yes, I am listening.")
            awake = True
        if mode == "live":
            import live_chat

            ctl = live_chat.run(main_model, tts)
            code, tail = 0, ""
        else:
            say()
            say("[Listening for your next voice command...]")
            code, tail, ctl = run_once(main_model, stt_model)
        if ctl:
            if ctl == "stop":
                if wake_on:
                    awake = False
                    tts(f"Okay, going to sleep. Say hey {NAME} when you need me.")
                else:
                    tts("Stopped listening. Goodbye.")
                    return 0
            elif ctl == "live":
                mode = "live"
            elif ctl == "action":
                mode = "action"
                say("[Action mode: I control the computer again.]")
                tts("Action mode.")
            elif ctl == "heavy":
                main_model = HEAVY
                minute_hits = 0
                say(f"[Heavy mode: using {HEAVY}]")
                if mode == "action":
                    tts("Heavy mode on.")
            elif ctl == "normal":
                main_model = MODEL
                minute_hits = 0
                say(f"[Normal mode: using {MODEL}]")
                if mode == "action":
                    tts("Normal mode on.")
            elif ctl == "exit":
                return 0
            continue
        if re.search(r"voice input unavailable|needs the voice extra", tail, re.I):
            box(
                "MICROPHONE SUPPORT NOT INSTALLED",
                [
                    "Run this once, then start again:",
                    'pip install -e ".[voice]"',
                    "(or: pip install sounddevice)",
                ],
            )
            return 2

        if BADKEY.search(tail):
            box(
                "API KEY PROBLEM",
                [
                    "Google rejected your key (invalid, expired or no access).",
                    "Make a new one: https://aistudio.google.com/apikey",
                    'Then run: setx GEMINI_API_KEY "new-key"  and reopen.',
                    "Test it any time with: Check-GeminiKey.ps1",
                ],
            )
            return 2

        if QUOTA.search(tail):
            daily = bool(DAILY.search(tail))
            m = DELAY.search(tail)
            wait = min(65, max(5, float(m.group(1)))) if m else 30
            if daily:
                if main_model != FALLBACK:
                    box(
                        "DAILY LIMIT REACHED (AI key)",
                        [
                            f"{main_model} used up today's free requests.",
                            f"Switching to {FALLBACK} (separate limit) for this session.",
                        ],
                    )
                    main_model = FALLBACK
                    stt_model = FALLBACK if stt_model == MODEL else stt_model
                    minute_hits = 0
                    continue
                box(
                    "DAILY LIMIT REACHED on both models",
                    [
                        "Free quota is finished for today (resets at midnight Pacific time, about 12:30-1:30 PM IST).",
                        "Options: wait till tomorrow, use a key from a NEW Google",
                        "project in AI Studio, or enable billing on the project.",
                    ],
                )
                return 3
            minute_hits += 1
            if minute_hits >= 2 and main_model != FALLBACK:
                box(
                    "RATE LIMIT (too many requests per minute)",
                    [
                        f"Switching to {FALLBACK} to keep going.",
                    ],
                )
                main_model = FALLBACK
                stt_model = FALLBACK if stt_model == MODEL else stt_model
                minute_hits = 0
                continue
            countdown(min(wait, 5))  # never more than 5 seconds
            continue

        if NOMODEL.search(tail) and code != 0:
            if main_model != FALLBACK:
                box(
                    "MODEL NOT AVAILABLE for your key",
                    [
                        f"{main_model} was not found. Switching to {FALLBACK}.",
                    ],
                )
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
