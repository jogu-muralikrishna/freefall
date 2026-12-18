<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-logo-light.png">
    <img src="assets/freefall-logo-light.png" alt="Freefall" width="320">
  </picture>
</h1>

<p align="center">
  <a href="https://github.com/jogu-muralikrishna/freefall/actions/workflows/ci.yml"><img src="https://github.com/jogu-muralikrishna/freefall/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%2F%2011-0078D4?logo=windows" alt="Windows 10 and 11">
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white" alt="Python 3.12+">
</p>

<p align="center"><b>Talk, it clicks. A voice and screen agent built for Windows.</b></p>

<p align="center">
  <img src="assets/freefall-hook-talk-small.gif" alt="Freefall in motion: you say what you want, and Freefall flies to the right spot on screen and does it." width="420">
</p>

Freefall is a Windows voice and screen automation agent by **[@jogu-muralikrishna](https://github.com/jogu-muralikrishna)** that works with Google Gemini, OpenAI, Anthropic, OpenRouter, or local models. Speak a command naturally and Freefall listens, transcribes your speech, inspects the screen, and executes mouse and keyboard actions safely.

---

## Features for Windows

- **`Freefall-Voice.bat`** — One-click continuous voice loop using `gemini:gemini-3.5-flash-lite` for fast voice + screen actions.
- **`mic_overlay.py`** — Always-on-top `🎤 Freefall Listening` badge in the top-right corner. **Right-click** the badge anytime to hide it, or set `SHOW_MIC_BADGE=0` in `Freefall-Voice.bat`.
- **`Create-Desktop-Shortcut.ps1`** — Creates a **Freefall Voice** shortcut directly on your Windows Desktop.
- **`Freefall-Windows-Setup-Guide.pdf`** — Complete 5-page illustrated setup and troubleshooting guide ([download PDF](https://github.com/jogu-muralikrishna/freefall/raw/main/Freefall-Windows-Setup-Guide.pdf)).
- **Built-in Safety Controls** — Press **Esc twice** at any time to stop an active task, or **Ctrl+C** in the terminal to exit.

---

## Quick Start on Windows (PowerShell)

Requires **Python 3.12+** (Python 3.8 and older are not supported).

```powershell
git clone https://github.com/jogu-muralikrishna/freefall.git "$HOME\freefall"
cd "$HOME\freefall"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip setuptools wheel
.\.venv\Scripts\python.exe -m pip install -e ".[voice]"
setx GEMINI_API_KEY "your-gemini-api-key"
$env:GEMINI_API_KEY = "your-gemini-api-key"
.\.venv\Scripts\freefall.exe doctor
.\.venv\Scripts\freefall.exe run --provider gemini:gemini-3.5-flash-lite --dry-run --text "Open Notepad"
.\.venv\Scripts\freefall.exe run --provider gemini:gemini-3.5-flash-lite --stt gemini:gemini-3.5-flash-lite --dry-run --voice
.\Create-Desktop-Shortcut.ps1
```

After setup, double-click **`Freefall-Voice.bat`** (or the **Freefall Voice** Desktop shortcut) and type `live` to start continuous voice control.

---

## CLI Usage

Run a single text command (dry run, no mouse/keyboard actions):

```powershell
.\.venv\Scripts\freefall.exe run --provider gemini:gemini-3.5-flash-lite --dry-run --text "Open Calculator"
```

Run a single voice command in live mode:

```powershell
.\.venv\Scripts\freefall.exe run --provider gemini:gemini-3.5-flash-lite --stt gemini:gemini-3.5-flash-lite --live --yes-live --voice
```

Check environment, microphone, and provider configuration:

```powershell
.\.venv\Scripts\freefall.exe doctor
```

> **Note on `--provider` and `--stt`:** Pass explicit `--provider` and `--stt` flags when running from the CLI (for example `gemini:gemini-3.5-flash-lite`), or configure them in `Freefall-Voice.bat`. On Python 3.12–3.13, you can also install `.[voice,local-stt]` for offline speech-to-text (`--stt parakeet:v3` or `--stt whisper:small`).

---

## Supported Providers & Speech-to-Text

| Role | Example Specs | Environment Variable |
| --- | --- | --- |
| **Planner (`--provider`)** | `gemini:gemini-3.5-flash-lite`, `openai:gpt-4o`, `anthropic:claude-sonnet-4-5`, `openrouter:...` | `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY` |
| **Speech-to-Text (`--stt`)** | `gemini:gemini-3.5-flash-lite`, `openai:gpt-4o-mini-transcribe`, `groq:whisper-large-v3-turbo`, `parakeet:v3` | Same provider key (no key needed for `parakeet:v3` / `whisper:small`) |

---

## Troubleshooting

- **`speech-to-text failed (HTTP 429)`**: Gemini rate-limited the request. Freefall automatically retries `HTTP 429` with backoff and skips per-second partial STT calls for Gemini by default; wait a few seconds and speak again, or switch `--stt` to another provider or local STT.
- **`PermissionError` on `pythonw.exe` when updating `.venv`**: Close any running `mic_overlay.py` / `pythonw.exe` process first before recreating `.venv`.
- **Voice not detected**: Check Windows **Settings > System > Sound > Input** to confirm your microphone is active and not muted, then run `.\.venv\Scripts\freefall.exe doctor`.
- **Stop an action immediately**: Press **Esc** twice to halt mouse/keyboard control, or **Ctrl+C** in the PowerShell/Command Prompt window.

---

## License

Released under the [MIT License](LICENSE) by [@jogu-muralikrishna](https://github.com/jogu-muralikrishna).
