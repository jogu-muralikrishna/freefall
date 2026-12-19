# Freefall — Voice & Desktop Computer-Use Agent

Maintained and updated by **Jogu Muralikrishna**.

Freefall is a desktop computer-use agent that sees your screen, listens to voice or text commands, and operates your computer safely across **Windows**, **macOS**, and **Linux**.

## Key Features

- **Voice Control & Spoken Replies**: Speak commands naturally (`Freefall-Voice.bat`), get spoken answers when you ask questions, and hear confirmations when opening apps (e.g., *"Okay, Telegram is opened."*), while regular tasks run quietly.
- **Coding & Bug Fixing**: Open projects in VS Code or terminal, navigate files/lines, paste multi-line code and fixes cleanly, save, and run tests.
- **Browser Automation & Multi-Step Tasks**: Open Chrome, Edge, Firefox, or Brave, manage tabs (`close tab`, `new tab`), close windows/screens (`close window`), search, and handle multi-step workflows such as ticket booking (pausing for confirmation before any payment or final submission).
- **Safety Gate**: Built-in rule and risk checks protect against destructive shell commands, unintended quits/closes, and unconfirmed payments or submissions.

## Quick Start (Windows Voice Mode)

1. Install Python 3.12+ and create the virtual environment:
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e ".[voice]"
   ```
2. Set your Gemini API key:
   ```powershell
   setx GEMINI_API_KEY "your-gemini-api-key"
   ```
3. Verify your key and models:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\Check-GeminiKey.ps1
   ```
4. Launch continuous voice mode:
   ```powershell
   .\Freefall-Voice.bat
   ```
   Press `Esc` twice to stop an action, or `Ctrl+C` in the terminal to exit.

## Development & Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check .
```

## Author

- **Jogu Muralikrishna** — [github.com/jogu-muralikrishna/freefall](https://github.com/jogu-muralikrishna/freefall)

## License

MIT — see [LICENSE](LICENSE).
