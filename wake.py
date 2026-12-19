"""Offline wake name for Freefall: say "Hey Krishna" and it wakes up.

Uses the speech recognizer that is already built into Windows (System.Speech),
so there is nothing to download and no internet or Gemini quota is used while
waiting. It only listens for the wake phrases, nothing else.

Env overrides:
  FREEFALL_WAKE_NAME   name to answer to            (default krishna)
  FREEFALL_WAKE_CONF   minimum confidence 0.0-1.0   (default 0.5; raise it if it wakes by mistake)
"""

import base64
import os
import subprocess
import sys

NAME = os.environ.get("FREEFALL_WAKE_NAME", "krishna").strip().lower() or "krishna"
MIN_CONF = os.environ.get("FREEFALL_WAKE_CONF", "0.5").strip() or "0.5"


def phrases(name=NAME):
    return [f"hey {name}", f"hi {name}", f"ok {name}", f"okay {name}", f"hello {name}", f"hey {name} wake up"]


_PS = r"""
$ErrorActionPreference = 'Stop'
try {
  Add-Type -AssemblyName System.Speech
  $info = $null
  foreach ($ri in [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()) {
    if ($ri.Culture.Name -like 'en-*') { $info = $ri; break }
  }
  if (-not $info) { [Console]::Out.WriteLine('ERROR no English speech recognizer is installed in Windows'); exit 3 }
  $eng = New-Object System.Speech.Recognition.SpeechRecognitionEngine($info)
  $eng.SetInputToDefaultAudioDevice()
  $choices = New-Object System.Speech.Recognition.Choices
  foreach ($p in $env:FREEFALL_WAKE_PHRASES.Split('|')) { [void]$choices.Add($p) }
  $gb = New-Object System.Speech.Recognition.GrammarBuilder
  $gb.Culture = $info.Culture
  $gb.Append($choices)
  $eng.LoadGrammar((New-Object System.Speech.Recognition.Grammar($gb)))
  [Console]::Out.WriteLine('READY'); [Console]::Out.Flush()
  $min = [double]::Parse($env:FREEFALL_WAKE_CONF, [Globalization.CultureInfo]::InvariantCulture)
  while ($true) {
    $r = $eng.Recognize([TimeSpan]::FromSeconds(30))
    if ($r -ne $null -and $r.Confidence -ge $min) {
      [Console]::Out.WriteLine('WAKE ' + $r.Text + ' ' + $r.Confidence); [Console]::Out.Flush(); exit 0
    }
  }
} catch {
  [Console]::Out.WriteLine('ERROR ' + $_.Exception.Message); exit 3
}
"""


def wait_for_wake(say=print):
    """Block until the wake phrase is heard.

    Returns True when heard, or None when wake listening is not possible on this
    PC (the caller then just stays awake)."""
    if os.name != "nt":
        return None
    encoded = base64.b64encode(_PS.encode("utf-16-le")).decode("ascii")
    env = dict(os.environ, FREEFALL_WAKE_PHRASES="|".join(phrases()), FREEFALL_WAKE_CONF=MIN_CONF)
    proc = subprocess.Popen(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("WAKE"):
                return True
            if line.startswith("ERROR"):
                say(f"  Wake name is not available: {line[6:]}")
                return None
        return None
    finally:
        try:
            proc.kill()
        except OSError:
            pass


if __name__ == "__main__":
    print(f"Say 'Hey {NAME.title()}' ... (Ctrl+C to quit)")
    try:
        print("heard!" if wait_for_wake() else "wake listening not available")
    except KeyboardInterrupt:
        pass
