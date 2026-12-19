"""Freefall LIVE conversation mode: talk about what the camera and your screen show.

Say "switch to live mode" to start. You speak, it looks at your camera and your
screen, answers out loud (English, Telugu or another language), and waits for
your next question. It does not click or type anything in this mode.

Say "switch to action mode" to control the computer again, "stop listening" to
go to sleep, "heavy mode" / "normal mode" to change the model.

Needs: sounddevice (pip install -e ".[voice]"). The camera needs OpenCV:
pip install opencv-python-headless  (without it, only the screen is used).
"""

import array
import base64
import io
import json
import math
import os
import queue
import re
import sys
import time
import urllib.error
import urllib.request
import wave
from collections import deque

BASE = os.path.dirname(os.path.abspath(__file__))
_src = os.path.join(BASE, "engine", "src") if os.path.isdir(os.path.join(BASE, "engine", "src")) else os.path.join(BASE, "src")
if os.path.isdir(_src) and _src not in sys.path:
    sys.path.insert(0, _src)

API_BASE = os.environ.get("FREEFALL_API_BASE", "https://generativelanguage.googleapis.com/v1beta/models")
RATE = 16000
CHUNK = 320  # 20 ms of audio
MAX_TURNS = 8  # earlier questions the model remembers

SYSTEM = (
    "You are Krishna, a friendly voice assistant talking with a student. You receive the user's spoken question "
    "as audio, a photo from their camera (what is around them) and a screenshot of their screen. "
    "Answer the question using what you can see and hear. Keep the answer short and natural, one to four "
    "sentences, because it is spoken aloud. No markdown, no bullet points, no emojis. "
    "Reply in the language the user spoke (English, Telugu, Hindi ...). If they spoke Telugu, write Telugu script. "
    "If the picture does not show what they ask about, say so and tell them what you do see. "
    "If you cannot understand the audio, ask them politely to repeat it."
)


def _say(msg=""):
    print(msg, flush=True)


# ---------------------------------------------------------------- what it sees


class Camera:
    def __init__(self):
        self.cap = None
        self.cv2 = None
        try:
            import cv2  # optional
        except ImportError:
            _say("  (camera off: run  pip install opencv-python-headless  to let me see the camera. Using the screen only.)")
            return
        cap = cv2.VideoCapture(0, cv2.CAP_DSHOW) if os.name == "nt" else cv2.VideoCapture(0)
        if not cap.isOpened():
            _say("  (no camera found or it is in use. Using the screen only.)")
            return
        for _ in range(5):  # let the exposure settle
            cap.read()
        self.cv2, self.cap = cv2, cap

    def frame(self):
        if self.cap is None:
            return None
        ok = False
        for _ in range(2):  # skip a stale buffered frame
            ok, img = self.cap.read()
        if not ok:
            return None
        h, w = img.shape[:2]
        scale = 1024 / max(h, w)
        if scale < 1:
            img = self.cv2.resize(img, (int(w * scale), int(h * scale)))
        ok, buf = self.cv2.imencode(".jpg", img, [self.cv2.IMWRITE_JPEG_QUALITY, 75])
        return buf.tobytes() if ok else None

    def close(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None


def screen_jpeg():
    try:
        import mss
        from PIL import Image

        with mss.mss() as sct:
            shot = sct.grab(sct.monitors[1])
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        img.thumbnail((1280, 720))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=70)
        return out.getvalue()
    except Exception as exc:  # never stop the chat because of a screenshot
        _say(f"  (screen not captured: {exc})")
        return None


# ---------------------------------------------------------------- what it hears


def record_utterance(sd, max_s=25.0, silence_s=1.0):
    """Wait for speech, record until a pause. Returns raw 16 kHz mono int16 bytes, or b'' for noise."""
    q = queue.Queue()

    def cb(indata, frames, t, status):
        q.put(bytes(indata))

    manual = os.environ.get("FREEFALL_MIC_THRESHOLD", "").strip()
    pre = deque(maxlen=15)  # 0.3 s before the first word
    voiced, floor = [], []
    started, quiet, loud = False, 0, 0
    thr = float(manual) if manual else None
    with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=CHUNK, callback=cb):
        while True:
            data = q.get()
            a = array.array("h")
            a.frombytes(data)
            rms = math.sqrt(sum(x * x for x in a) / len(a)) if len(a) else 0.0
            if thr is None:
                floor.append(rms)
                pre.append(data)
                if len(floor) >= 15:  # 0.3 s of room noise
                    thr = max(450.0, (sum(floor) / len(floor)) * 3.0)
                continue
            if rms > thr:
                if not started:
                    started = True
                    voiced.extend(pre)
                voiced.append(data)
                loud += 1
                quiet = 0
            elif started:
                voiced.append(data)
                quiet += 1
                if quiet * CHUNK / RATE >= silence_s:
                    break
            else:
                pre.append(data)
            if started and len(voiced) * CHUNK / RATE >= max_s:
                break
    return b"".join(voiced) if loud >= 12 else b""  # under 0.25 s of sound is just noise


def to_wav(pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return buf.getvalue()


# ---------------------------------------------------------------- the model


def _b64(b):
    return base64.b64encode(b).decode("ascii")


def parse_reply(text):
    """The model should return {"heard": ..., "reply": ...}; be forgiving if it does not."""
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.I | re.M).strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return str(data.get("heard", "")).strip(), str(data.get("reply", "")).strip()
    except ValueError:
        pass
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            data = json.loads(m.group(0))
            return str(data.get("heard", "")).strip(), str(data.get("reply", "")).strip()
        except ValueError:
            pass
    return "", text


def ask(model, key, history, wav, cam_jpg, scr_jpg):
    parts = [{"inlineData": {"mimeType": "audio/wav", "data": _b64(wav)}}]
    if cam_jpg:
        parts += [{"text": "Camera photo (what is around the user):"}, {"inlineData": {"mimeType": "image/jpeg", "data": _b64(cam_jpg)}}]
    if scr_jpg:
        parts += [{"text": "Screenshot of the user's screen:"}, {"inlineData": {"mimeType": "image/jpeg", "data": _b64(scr_jpg)}}]
    parts.append({"text": 'Return only JSON: {"heard": "<what the user said>", "reply": "<your spoken answer>"}'})
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": history + [{"role": "user", "parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.6, "maxOutputTokens": 700},
    }
    req = urllib.request.Request(
        f"{API_BASE}/{model}:generateContent",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read().decode("utf-8"))
    cand = (data.get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []))
    return parse_reply(text)


# ---------------------------------------------------------------- main entry


def run(model, speak=None):
    """Run live mode until the user says a control phrase.

    Returns 'stop', 'action', 'heavy', 'normal' or 'exit' (Ctrl+C)."""
    from freefall.control import match_control

    speak = speak or (lambda text: None)
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    try:
        import sounddevice as sd
    except ImportError:
        _say('  Live mode needs the microphone package: pip install -e ".[voice]"')
        return "action"

    _say()
    _say(f"[LIVE MODE on - model {model}. Ask me anything about what I can see. Say 'switch to action mode' to go back.]")
    cam = Camera()
    history = []
    try:
        speak("Live mode is on. I can see your screen and your camera. Ask me anything.")
        while True:
            _say("[Listening...]")
            pcm = record_utterance(sd)
            if not pcm:
                continue
            cam_jpg, scr_jpg = cam.frame(), screen_jpeg()
            t0 = time.time()
            try:
                heard, reply = ask(model, key, history, to_wav(pcm), cam_jpg, scr_jpg)
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:200]
                if e.code == 429:
                    _say("  Rate limit reached. Wait a few seconds and ask again.")
                    speak("The limit is reached. Please ask again in a few seconds.")
                    time.sleep(3)
                    continue
                _say(f"  Model error {e.code}: {detail}")
                speak("Sorry, the model did not answer. Going back to action mode.")
                return "action"
            except Exception as e:
                _say(f"  Could not reach the model: {e}")
                time.sleep(1)
                continue
            _say(f"  You: {heard}")
            ctl = match_control(heard)
            if ctl and ctl != "live":
                speak({"stop": "Okay.", "action": "Action mode.", "heavy": "Heavy mode on.", "normal": "Normal mode on."}[ctl])
                return ctl
            if not reply:
                continue
            _say(f"  Krishna ({int((time.time() - t0) * 1000)} ms): {reply}")
            history += [{"role": "user", "parts": [{"text": heard or "(spoken question)"}]}, {"role": "model", "parts": [{"text": reply}]}]
            history = history[-2 * MAX_TURNS:]
            speak(reply)
    except KeyboardInterrupt:
        return "exit"
    finally:
        cam.close()
