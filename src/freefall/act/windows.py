"""Live input injection on Windows via SendInput (ctypes, no new dependencies).

Every event carries OUR_TAG in dwExtraInfo so the low-level input hook can
tell agent input from real user input, like kCGEventSourceUserData on macOS.
"""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

from .._win32 import OUR_TAG, ensure_dpi_aware
from .events import OSEvent

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

WHEEL_DELTA = 120

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _mouse_input(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, OUR_TAG)
    return inp


def _key_input(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.ki = KEYBDINPUT(vk, scan, flags, 0, OUR_TAG)
    return inp


def normalize_absolute(x: float, y: float, left: int, top: int, width: int, height: int) -> tuple[int, int]:
    """Virtual-screen pixel -> SendInput ABSOLUTE 0..65535 coordinates."""

    def axis(value: float, origin: int, span: int) -> int:
        if span <= 1:
            return 0
        scaled = round((value - origin) * 65535 / (span - 1))
        return max(0, min(65535, int(scaled)))

    return axis(x, left, width), axis(y, top, height)


# Pause between typed characters, each in its own SendInput call. The value the
# Windows client measured exact in 30 of 30 runs on Windows 11 Notepad
# (clients/windows/src/keys.rs TYPE_GAP_MS, public #939).
TYPE_GAP_S = 0.015

# Canonical key names from act/keys.py -> Windows virtual-key codes.
VK_NAMES: dict[str, int] = {}
for _ch in "abcdefghijklmnopqrstuvwxyz":
    VK_NAMES[_ch] = ord(_ch.upper())
for _ch in "0123456789":
    VK_NAMES[_ch] = ord(_ch)
VK_NAMES.update(
    {
        "=": 0xBB,
        "+": 0xBB,
        "-": 0xBD,
        "[": 0xDB,
        "]": 0xDD,
        "'": 0xDE,
        ";": 0xBA,
        "\\": 0xDC,
        ",": 0xBC,
        "/": 0xBF,
        ".": 0xBE,
        "`": 0xC0,
        "return": 0x0D,
        "tab": 0x09,
        "space": 0x20,
        "delete": 0x08,
        "escape": 0x1B,
        "forwarddelete": 0x2E,
        "home": 0x24,
        "end": 0x23,
        "pageup": 0x21,
        "pagedown": 0x22,
        "left": 0x25,
        "up": 0x26,
        "right": 0x27,
        "down": 0x28,
        "help": 0x2F,
        "capslock": 0x14,
        "f1": 0x70,
        "f2": 0x71,
        "f3": 0x72,
        "f4": 0x73,
        "f5": 0x74,
        "f6": 0x75,
        "f7": 0x76,
        "f8": 0x77,
        "f9": 0x78,
        "f10": 0x79,
        "f11": 0x7A,
        "f12": 0x7B,
        "volumeup": 0xAF,
        "volumedown": 0xAE,
        "mute": 0xAD,
        # Meta/Super is called cmd in the shared grammar; option is Alt.
        "cmd": 0x5B,
        "shift": 0xA0,
        "option": 0xA4,
        "control": 0xA2,
        "rightcmd": 0x5C,
        "rightshift": 0xA1,
        "rightoption": 0xA5,
        "rightcontrol": 0xA3,
    }
)

EXTENDED_VKS = frozenset(
    {0x2D, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28, 0x90, 0x2C, 0x91, 0x5B, 0x5C, 0xA3, 0xA5}
)

BUTTON_DOWN = {"left": MOUSEEVENTF_LEFTDOWN, "right": MOUSEEVENTF_RIGHTDOWN, "middle": MOUSEEVENTF_MIDDLEDOWN}
BUTTON_UP = {"left": MOUSEEVENTF_LEFTUP, "right": MOUSEEVENTF_RIGHTUP, "middle": MOUSEEVENTF_MIDDLEUP}


class WindowsBackend:
    name = "sendinput"
    # The longest `type` line it takes: one character per TYPE_GAP_S makes
    # 1,000 characters about 15 s, the Windows client's limit
    # (server/dispatch.py WINDOWS_DRIVE_TYPE_CHARS). Executor refuses longer.
    max_type_chars = 1_000

    def __init__(self) -> None:
        ensure_dpi_aware()
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self._user32.SendInput.restype = wintypes.UINT

    def _dispatch(self, inputs: list[INPUT]) -> None:
        if not inputs:
            return
        array = (INPUT * len(inputs))(*inputs)
        sent = self._user32.SendInput(len(inputs), array, ctypes.sizeof(INPUT))
        if sent != len(inputs):
            err = ctypes.get_last_error()
            raise OSError(
                err or 1,
                f"SendInput failed ({sent}/{len(inputs)} events); the target window may be elevated (UIPI)",
            )

    def _virtual_screen(self) -> tuple[int, int, int, int]:
        metrics = self._user32.GetSystemMetrics
        return (
            metrics(SM_XVIRTUALSCREEN),
            metrics(SM_YVIRTUALSCREEN),
            metrics(SM_CXVIRTUALSCREEN),
            metrics(SM_CYVIRTUALSCREEN),
        )

    def _move_inputs(self, x: float, y: float) -> list[INPUT]:
        left, top, width, height = self._virtual_screen()
        nx, ny = normalize_absolute(x, y, left, top, width, height)
        return [_mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)]

    def _vk_inputs(self, vk: int, up: bool) -> list[INPUT]:
        scan = int(self._user32.MapVirtualKeyW(vk, 0)) & 0xFF  # MAPVK_VK_TO_VSC
        flags = KEYEVENTF_KEYUP if up else 0
        if vk in EXTENDED_VKS:
            flags |= KEYEVENTF_EXTENDEDKEY
        return [_key_input(vk=vk, scan=scan, flags=flags)]

    def post(self, e: OSEvent) -> None:
        if e.kind == "sleep":
            time.sleep(e.ms / 1000.0)
            return
        if e.kind in {"mouse_move", "mouse_drag", "mouse_down", "mouse_up", "scroll"}:
            inputs: list[INPUT] = []
            # Mouse down/up and scroll act at the cursor: position it first when
            # the event carries coordinates, matching QuartzBackend's placement.
            if e.x is not None and e.y is not None:
                inputs += self._move_inputs(e.x, e.y)
            if e.kind == "mouse_down":
                if e.button not in BUTTON_DOWN:
                    raise ValueError(f"unknown mouse button {e.button!r}")
                inputs.append(_mouse_input(BUTTON_DOWN[e.button]))
            elif e.kind == "mouse_up":
                if e.button not in BUTTON_UP:
                    raise ValueError(f"unknown mouse button {e.button!r}")
                inputs.append(_mouse_input(BUTTON_UP[e.button]))
            elif e.kind == "scroll":
                # OSEvent scroll deltas are CGEvent line units: vertical negative
                # = down (Windows wheel negative = down), horizontal positive =
                # left (Windows HWHEEL positive = right).
                if e.dy:
                    inputs.append(_mouse_input(MOUSEEVENTF_WHEEL, data=e.dy * WHEEL_DELTA))
                if e.dx:
                    inputs.append(_mouse_input(MOUSEEVENTF_HWHEEL, data=-e.dx * WHEEL_DELTA))
            self._dispatch(inputs)
            return
        if e.kind in {"key_down", "key_up"}:
            vk = VK_NAMES.get(e.key or "")  # already canonicalized by the parser
            if vk is None:
                raise ValueError(f"unavailable key on Windows: {e.key!r}")
            self._dispatch(self._vk_inputs(vk, up=e.kind == "key_up"))
            return
        if e.kind == "unicode":
            # Line breaks and tabs go as VK_RETURN / VK_TAB: most Windows controls
            # ignore a KEYEVENTF_UNICODE LF or TAB. Everything else is UTF-16 units.
            # One character per SendInput call, TYPE_GAP_S apart (public #1260, as
            # the Windows client since public #939): one burst of KEYEVENTF_UNICODE
            # records dropped and repeated characters in Windows 11 Notepad while
            # SendInput accepted every record. A surrogate pair stays in one call.
            text = (e.text or "").replace("\r\n", "\n")
            for n, ch in enumerate(text):
                if n:
                    time.sleep(TYPE_GAP_S)
                inputs = []
                vk = VK_NAMES["return"] if ch in ("\n", "\r") else VK_NAMES["tab"] if ch == "\t" else None
                if vk is not None:
                    inputs.extend(self._vk_inputs(vk, up=False))
                    inputs.extend(self._vk_inputs(vk, up=True))
                else:
                    units = ch.encode("utf-16-le")
                    for i in range(0, len(units), 2):
                        code_unit = units[i] | (units[i + 1] << 8)
                        inputs.append(_key_input(scan=code_unit, flags=KEYEVENTF_UNICODE))
                        inputs.append(_key_input(scan=code_unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
                self._dispatch(inputs)
            if text:
                time.sleep(0.004)
            return
        raise ValueError(f"unknown event kind {e.kind}")


CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_VSCODE_TARGETS = (
    "code",
    r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
    r"%ProgramFiles%\Microsoft VS Code\Code.exe",
    "Visual Studio Code",
)

_APP_ALIASES: dict[str, tuple[str, ...]] = {
    "vs code": _VSCODE_TARGETS,
    "vscode": _VSCODE_TARGETS,
    "visual studio code": _VSCODE_TARGETS,
    "code": _VSCODE_TARGETS,
    "notepad": ("notepad.exe",),
    "calculator": ("calc.exe",),
    "calc": ("calc.exe",),
    "cmd": ("cmd.exe",),
    "command prompt": ("cmd.exe",),
    "powershell": ("powershell.exe",),
    "windows powershell": ("powershell.exe",),
    "terminal": ("wt.exe", "cmd.exe"),
    "windows terminal": ("wt.exe",),
    "explorer": ("explorer.exe",),
    "file explorer": ("explorer.exe",),
    "chrome": ("chrome.exe", r"%ProgramFiles%\Google\Chrome\Application\chrome.exe", "Google Chrome"),
    "google chrome": ("chrome.exe", r"%ProgramFiles%\Google\Chrome\Application\chrome.exe", "Google Chrome"),
    "edge": ("msedge.exe", r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe", "Microsoft Edge"),
    "microsoft edge": ("msedge.exe", r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe", "Microsoft Edge"),
    "firefox": (
        "firefox.exe",
        r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
        r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
        "Mozilla Firefox",
    ),
    "mozilla firefox": (
        "firefox.exe",
        r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
        r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
        "Mozilla Firefox",
    ),
    "brave": (
        "brave.exe",
        r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe",
        "Brave",
    ),
    "brave browser": (
        "brave.exe",
        r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe",
        "Brave",
    ),
    "opera": ("opera.exe", r"%LOCALAPPDATA%\Programs\Opera\opera.exe", "Opera"),
    "browser": ("chrome.exe", "msedge.exe", "firefox.exe", "Google Chrome", "Microsoft Edge"),
    "firefox": ("firefox.exe", r"%ProgramFiles%\Mozilla Firefox\firefox.exe", r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe", "Mozilla Firefox"),
    "mozilla firefox": ("firefox.exe", r"%ProgramFiles%\Mozilla Firefox\firefox.exe", r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe", "Mozilla Firefox"),
    "brave": ("brave.exe", r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe", r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe", "Brave"),
    "brave browser": ("brave.exe", r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe", r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe", "Brave"),
    "opera": ("opera.exe", r"%LOCALAPPDATA%\Programs\Opera\opera.exe", "Opera"),
    "browser": ("chrome.exe", "msedge.exe", "firefox.exe", "Google Chrome", "Microsoft Edge"),
    "telegram": (
        r"%APPDATA%\Telegram Desktop\Telegram.exe",
        r"%LOCALAPPDATA%\Telegram Desktop\Telegram.exe",
        r"%LOCALAPPDATA%\Programs\Telegram Desktop\Telegram.exe",
        r"%ProgramFiles%\Telegram Desktop\Telegram.exe",
        r"%ProgramFiles(x86)%\Telegram Desktop\Telegram.exe",
        "Telegram",
    ),
    "whatsapp": (r"%LOCALAPPDATA%\WhatsApp\WhatsApp.exe", "WhatsApp"),
}


def set_clipboard_text(text: str) -> None:
    """Put `text` onto the Windows clipboard as CF_UNICODETEXT."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE

    payload = (text.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le")
    for attempt in range(5):
        if user32.OpenClipboard(None):
            break
        if attempt == 4:
            raise OSError(ctypes.get_last_error() or 1, "OpenClipboard failed")
        time.sleep(0.01)

    h_mem = None
    try:
        if not user32.EmptyClipboard():
            raise OSError(ctypes.get_last_error() or 1, "EmptyClipboard failed")
        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
        if not h_mem:
            raise OSError(ctypes.get_last_error() or 1, "GlobalAlloc failed")
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            raise OSError(ctypes.get_last_error() or 1, "GlobalLock failed")
        try:
            ctypes.memmove(ptr, payload, len(payload))
        finally:
            kernel32.GlobalUnlock(h_mem)
        if not user32.SetClipboardData(CF_UNICODETEXT, h_mem):
            raise OSError(ctypes.get_last_error() or 1, "SetClipboardData failed")
        h_mem = None  # Windows now owns the global memory handle.
    finally:
        if h_mem:
            kernel32.GlobalFree(h_mem)
        user32.CloseClipboard()


def _find_start_menu_shortcut(name: str) -> Path | None:
    needle = name.strip().lower()
    if not needle:
        return None
    roots = [
        Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs")),
        Path(os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs")),
    ]
    partial: Path | None = None
    for root in roots:
        if not root.is_dir():
            continue
        for lnk in root.rglob("*.lnk"):
            stem = lnk.stem.lower()
            if stem == needle:
                return lnk
            if partial is None and needle in stem:
                partial = lnk
    return partial


def _find_start_app(name: str) -> tuple[str, str] | None:
    """(display name, AppUserModelID) of an app in the Start menu list, or None.

    Microsoft Store apps (WhatsApp, Telegram from the Store, ...) have no .lnk
    file, so the shortcut search above misses them. Get-StartApps lists both.
    The name goes in through the environment, never into the script text."""
    needle = name.strip()
    if not needle or len(needle) > 60:
        return None
    script = (
        "$n = $env:FREEFALL_APP_NAME; "
        "Get-StartApps | Where-Object { $_.Name -like ('*' + $n + '*') } | "
        "Sort-Object { $_.Name.Length } | Select-Object -First 1 | "
        "ForEach-Object { $_.Name + [char]9 + $_.AppID }"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            env=dict(os.environ, FREEFALL_APP_NAME=needle),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    line = out.splitlines()[0] if out else ""
    display, _, app_id = line.partition("\t")
    if display and app_id.strip():
        return display.strip(), app_id.strip()
    return None


def _registered_app_path(name: str) -> str | None:
    """The program the "App Paths" registry key lists for `name`.exe, if any."""
    try:
        import winreg
    except ImportError:
        return None
    exe = name.strip() if name.strip().lower().endswith(".exe") else f"{name.strip()}.exe"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as key:
                value, _ = winreg.QueryValueEx(key, "")
        except OSError:
            continue
        value = os.path.expandvars(str(value).strip().strip('"'))
        if value and os.path.exists(value):
            return value
    return None


def _launch_candidate(candidate: str) -> str | None:
    expanded = os.path.expandvars(os.path.expanduser(candidate))
    if os.path.exists(expanded):
        os.startfile(expanded)
        return Path(expanded).stem
    found = shutil.which(expanded)
    if found:
        subprocess.Popen([found], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return Path(found).stem
    shortcut = _find_start_menu_shortcut(candidate)
    if shortcut is not None:
        os.startfile(str(shortcut))
        return shortcut.stem
    return None


_WEB_FALLBACKS: dict[str, tuple[str, str]] = {
    "whatsapp": ("whatsapp:", "https://web.whatsapp.com"),
    "whatsapp web": ("https://web.whatsapp.com", "https://web.whatsapp.com"),
    "telegram": ("tg:", "https://web.telegram.org"),
    "spotify": ("spotify:", "https://open.spotify.com"),
}


def open_windows(target: str) -> str:
    """Open a URL, file/folder path, or Windows application by name."""
    raw = target.strip()
    if not raw:
        raise ValueError("open needs an app, folder or link")
    if re.match(r"^(?:https?://|mailto:)", raw, re.I):
        os.startfile(raw)
        return raw
    expanded = os.path.expandvars(os.path.expanduser(raw))
    if os.path.exists(expanded):
        os.startfile(expanded)
        return Path(expanded).name or expanded
    for candidate in _APP_ALIASES.get(raw.lower(), ()):
        if launched := _launch_candidate(candidate):
            return launched
    if launched := _launch_candidate(raw):
        return launched
    if not raw.lower().endswith(".exe"):
        if launched := _launch_candidate(f"{raw}.exe"):
            return launched
    if registered := _registered_app_path(raw):
        os.startfile(registered)
        return Path(registered).stem
    if start_app := _find_start_app(raw):
        display, app_id = start_app
        subprocess.Popen(
            ["explorer.exe", f"shell:AppsFolder\\{app_id}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return display
    web = _WEB_FALLBACKS.get(raw.lower())
    if web:
        scheme, url = web
        try:
            os.startfile(scheme)  # the installed app's protocol, if any
            return raw
        except OSError:
            os.startfile(url)  # not installed: open the web version
            return url
    raise FileNotFoundError(f"could not find app or path: {raw}")
