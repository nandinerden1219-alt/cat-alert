"""While you are away, rings an alarm and posts a photo to Discord when a stranger sits at your Mac
or someone out of sight uses its keyboard or mouse.

  python face_alert.py enroll   save your own face first
  python face_alert.py          watch
"""
import ctypes
import json
import math
import os
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
ME = HERE / "me.npy"
ALARM = HERE / "alarm.wav"
UNSENT = HERE / "unsent"
LOG = HERE / "history.log"

SAME_PERSON = 0.363  # SFace cosine threshold from OpenCV; raise it to be stricter
MIN_FACE_PX = 60  # smaller faces are too blurry to compare
DETECT_WIDTH = 640
STREAK = 10  # frames in a row (~2 s) before it counts: people walking past are gone by then
CLOSE = 0.1  # face width / picture width, about 1 m away; raise it to react only to closer people
# seconds between looks: the battery cost is almost all here
PAUSE, PAUSE_SUSPICIOUS = 0.5, 0.15
PHOTO_EVERY = 60  # seconds between Discord photos while a stranger stays
CALM_AFTER = 2  # seconds without a stranger before the cat calms down
OWNER_GONE = 5  # seconds without your face before you count as away; nothing rings while you are here
# You left once your face AND your hands were gone this long: the Mac locks, and one touch rings the alarm.
# Typing without a break while you look away is still you.
HIDDEN_AFTER = 10
# Picture detail below this means a hand or tape on the camera; see "detail" in history.log.
# Measured here: covered 2-6, a dim room in the evening 12-18, daylight 50-900. A visible face overrides it.
COVERED = 8
ALARM_VOLUME = 50  # percent while the alarm rings, even if the Mac is muted; never lowers a louder Mac
REST_AFTER_QUIET = 3  # the camera stays off while you type, and comes back after this many quiet seconds
WARM_UP = 1  # seconds of dark, unsettled pictures to drop after the camera turns on
SAMPLES = 30


def log(level, message, **fields):
    line = json.dumps({
        "@timestamp": datetime.now(timezone.utc).isoformat(), "level": level, "message": message,
        "service": "face-alert", "env": "local", "request_id": fields.pop("request_id", None),
        "logger": "face_alert", **fields,
    })
    print(line, flush=True)  # the cat app reads this
    with LOG.open("a") as history:
        history.write(line + "\n")


def load_webhook():
    env = HERE / ".env"
    for line in env.read_text().splitlines() if env.exists() else []:
        key, _, value = line.partition("=")
        value = value.strip().strip("\"'")
        if key.strip() == "DISCORD_WEBHOOK_URL" and value:
            if not value.startswith(("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")):
                sys.exit(".env: DISCORD_WEBHOOK_URL is not a Discord webhook link")
            return value
    return None


def post_photo(url, jpeg):
    boundary = uuid.uuid4().hex
    text = json.dumps({"content": f"🚨 Танихгүй хүн байна! {datetime.now():%Y-%m-%d %H:%M:%S}"})
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\n'
        f"Content-Type: application/json\r\n\r\n{text}\r\n"
        f'--{boundary}\r\nContent-Disposition: form-data; name="files[0]"; filename="face.jpg"\r\n'
        f"Content-Type: image/jpeg\r\n\r\n"
    ).encode() + jpeg + f"\r\n--{boundary}--\r\n".encode()
    request = urllib.request.Request(url, body, {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "User-Agent": "face-alert/1.0",  # Discord rejects Python's default one
    })
    urllib.request.urlopen(request, timeout=15).close()


def send(url, jpeg):
    request_id = uuid.uuid4().hex
    try:
        post_photo(url, jpeg)
        log("INFO", "photo sent", request_id=request_id)
    except Exception as error:  # runs in a thread: keep the photo, keep watching
        UNSENT.mkdir(mode=0o700, exist_ok=True)
        (UNSENT / f"{datetime.now():%Y%m%d-%H%M%S}.jpg").write_bytes(jpeg)
        log("ERROR", "photo not sent, saved in unsent folder", request_id=request_id,
            error_type=type(error).__name__, error_code=getattr(error, "code", None))


def make_alarm(path):
    rate = 44100
    samples = []
    for hz, seconds in ((950, 0.35), (0, 0.12), (950, 0.35), (0, 0.25)):  # duud, duud
        for i in range(int(rate * seconds)):
            # clipping the sine makes it harsh, like a real alarm
            samples.append(int(30000 * max(-1, min(1, 3 * math.sin(2 * math.pi * hz * i / rate)))))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def get_volume():
    """(percent, muted) of the Mac's speakers."""
    out = subprocess.run(["osascript", "-e", "get volume settings"], capture_output=True, text=True, timeout=5, check=True).stdout
    settings = dict(part.strip().split(":", 1) for part in out.split(","))
    return int(settings["output volume"]), settings["output muted"] == "true"


def set_volume(percent, muted):
    script = f"set volume output volume {int(percent)} {'with' if muted else 'without'} output muted"
    subprocess.run(["osascript", "-e", script], capture_output=True, timeout=5, check=True)


def loud():
    """Makes the alarm heard. Returns what to put back, or () if the volume could not be read."""
    try:
        before = get_volume()
        set_volume(max(before[0], ALARM_VOLUME), False)
        return before
    except Exception as error:  # for example speakers with no volume control: ring anyway
        log("ERROR", "could not turn the volume up", error_type=type(error).__name__)
        return ()


def put_back(before):
    try:
        set_volume(*before)
    except Exception as error:
        log("ERROR", "could not put the volume back", error_type=type(error).__name__)


def load_models():
    cv2.setNumThreads(1)  # more threads only burn CPU here
    detector = cv2.FaceDetectorYN.create(str(HERE / "models/yunet.onnx"), "", (320, 320), 0.8)
    recognizer = cv2.FaceRecognizerSF.create(str(HERE / "models/sface.onnx"), "")
    return detector, recognizer


def at_screen(face, width, height):
    """Close to the camera, with the whole head in the picture. The box covers only the face, so leave room."""
    x, y, w, h = face[:4]
    return w >= CLOSE * width and x >= w / 4 and y >= h / 4 and x + w * 1.25 <= width and y + h * 1.25 <= height


def find_faces(frame, detector, recognizer):
    """A (vector, is this person at the screen) pair for each face."""
    scale = min(1, DETECT_WIDTH / frame.shape[1])  # finding faces in a small copy is ~10x cheaper
    small = cv2.resize(frame, None, fx=scale, fy=scale)
    detector.setInputSize((small.shape[1], small.shape[0]))
    faces = detector.detect(small)[1]
    found = []
    for face in faces if faces is not None else []:
        face[:14] /= scale  # box and landmarks back to the full picture; [14] is the score
        if face[2] >= MIN_FACE_PX:
            vector = recognizer.feature(recognizer.alignCrop(frame, face)).flatten()
            found.append((vector / np.linalg.norm(vector), at_screen(face, frame.shape[1], frame.shape[0])))
    return found


def detail(frame):
    """How much there is to see: near 0 for a covered camera, hundreds for a normal room."""
    small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (160, 90), interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(small, cv2.CV_64F).var())


def is_stranger(vector, me):
    return float((me @ vector).max()) < SAME_PERSON


def idle_seconds():
    """Seconds since anyone touched the keyboard, trackpad or mouse. macOS tells when, never which key."""
    since = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics").CGEventSourceSecondsSinceLastEventType
    since.restype, since.argtypes = ctypes.c_double, [ctypes.c_int32, ctypes.c_uint32]
    real_hardware = 1
    # keys, modifier keys, clicks, pointer moves and drags, scrolls, trackpad gestures and force touch;
    # not "any input": macOS sends some of its own events every second
    touches = (10, 12, 1, 3, 25, 5, 6, 7, 27, 22, 29, 30, 31, 18, 34)
    return min(since(real_hardware, kind) for kind in touches)


def step(streak, last_photo, stranger, now):
    """One frame: returns the new streak, whether to ring, whether to send a photo."""
    streak = streak + 1 if stranger else 0
    ring = streak >= STREAK
    return streak, ring, ring and now - last_photo >= PHOTO_EVERY


def open_camera():
    camera = cv2.VideoCapture(0)
    # 1280x720 rather than full size; 640x480 saved nothing measurable, and OpenCV on a Mac cannot change the frame rate
    camera.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    return camera


def warm_up(camera):
    start = time.monotonic()
    while time.monotonic() - start < WARM_UP:
        camera.read()
    return camera


def frames(rest=lambda: False):
    """Pictures from the camera. While rest() says so, the camera is off."""
    camera = warm_up(open_camera())
    log("INFO", "camera opened", width=camera.get(cv2.CAP_PROP_FRAME_WIDTH), height=camera.get(cv2.CAP_PROP_FRAME_HEIGHT))
    failures = 0
    try:
        while failures < 30:
            if os.getppid() == 1:  # the cat app died: do not leave the camera on
                return
            if rest():
                camera.release()
                while rest():
                    time.sleep(PAUSE)
                camera = warm_up(open_camera())
            ok, frame = camera.read()
            if ok:
                failures = 0
                yield frame
            else:  # for example just after the Mac wakes up
                failures += 1
                time.sleep(1)
                camera.release()
                camera = open_camera()
    finally:
        camera.release()
    sys.exit("No picture from the camera. Allow it in System Settings > Privacy & Security > Camera.")


def enroll():
    models = load_models()
    print("Камер луу хар. Толгойгоо зүүн, баруун, дээш, доош удаан эргүүл. Ганцаараа бай.")
    saved = []
    for frame in frames():
        faces = find_faces(frame, *models)
        if len(faces) != 1:
            continue
        saved.append(faces[0][0])
        print(f"\r{len(saved)}/{SAMPLES}", end="", flush=True)
        if len(saved) == SAMPLES:
            break
        time.sleep(0.3)
    np.save(ME, np.array(saved))
    ME.chmod(0o600)
    print("\nБүртгэгдлээ.")


def watch():
    if not ME.exists():
        sys.exit("Эхлээд өөрийгөө бүртгүүл: python face_alert.py enroll")
    me = np.load(ME)
    url = load_webhook()
    if not url:
        log("WARN", "no discord webhook in .env, sound only")
    if not ALARM.exists():
        make_alarm(ALARM)
    models = load_models()
    streak, last_photo, last_ring, sound, state, gone = 0, -math.inf, -math.inf, None, None, False
    desk_empty, blind, blind_since, clear, volume_before = False, 0, 0, None, None
    last_me = time.monotonic()  # you started it, so you are here

    resting, me_in_view = False, False

    def typing():
        """You were in the last picture and keep typing: the camera can rest. Each touch counts as seeing you."""
        nonlocal last_me, resting
        now, idle = time.monotonic(), idle_seconds()
        resting = idle < REST_AFTER_QUIET and (resting or me_in_view)
        if resting:
            last_me = max(last_me, now - idle)
        return resting

    try:
        for frame in frames(typing):
            now = time.monotonic()
            sharp = detail(frame)
            faces = [(is_stranger(vector, me), close) for vector, close in find_faces(frame, *models)]
            if sharp >= COVERED or faces:  # a dim room can be as flat as a hand, but a hand hides every face
                blind, clear = 0, frame
            elif clear is not None:  # not while the camera is still warming up
                blind_since = blind_since if blind else now
                blind += 1
            covered = blind >= 2
            me_in_view = any(not unknown for unknown, _ in faces)
            if me_in_view:
                last_me, desk_empty = now, False
            away = now - last_me >= OWNER_GONE
            if away != gone:
                gone = away
                log("INFO", "owner left" if away else "owner back", detail=round(sharp))
            stranger = away and any(unknown and close for unknown, close in faces)
            idle = idle_seconds()
            if min(idle, now - last_me) >= HIDDEN_AFTER and not desk_empty:
                desk_empty = True
                log("WARN", "owner away")  # the cat app locks the Mac
            touched = (desk_empty or covered and idle < now - blind_since) and idle < 1  # after it was covered
            if touched:
                desk_empty = False  # counted once; unlocking it with the keyboard must not ring again
                stranger, streak = True, STREAK  # no face needed, no waiting
            streak, ring, photo = step(streak, last_photo, stranger, now)
            if ring and volume_before is None:
                volume_before = loud()
            if ring and (sound is None or sound.poll() is not None):
                sound = subprocess.Popen(["afplay", str(ALARM)])
            if ring:
                last_ring = now
            # the cat app reads these four messages; your face calms it at once, before the Mac locks
            was, state = state, "watching"
            if now - last_ring < CALM_AFTER and (away or covered):
                if touched:
                    state = "camera covered" if covered else "touched while away"
                else:  # it stays the worst it has been until things calm down
                    state = was if was in ("camera covered", "touched while away") else "stranger alone"
            if state != was:
                log("INFO" if state == "watching" else "WARN", state, detail=round(sharp))
            if volume_before is not None and state == "watching" and (sound is None or sound.poll() is not None):
                if volume_before:
                    put_back(volume_before)
                volume_before = None
            if photo:
                last_photo = now
                if url:
                    jpeg = cv2.imencode(".jpg", clear if covered else frame)[1].tobytes()
                    threading.Thread(target=send, args=(url, jpeg)).start()
            time.sleep(PAUSE_SUSPICIOUS if stranger or blind else PAUSE)
    finally:  # stopped (the Mac locked, or Ctrl+C) in the middle of an alarm: give the volume back
        if volume_before:
            put_back(volume_before)


if __name__ == "__main__":
    try:
        enroll() if sys.argv[1:] == ["enroll"] else watch()
    except KeyboardInterrupt:
        print("\nЗогслоо.")
