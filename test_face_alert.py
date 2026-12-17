"""Run: .venv/bin/python test_face_alert.py (no camera or Discord needed)"""
import math
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import face_alert as fa

fa.LOG = Path("/dev/null")

# rings only after STREAK frames in a row, one photo per PHOTO_EVERY, stops when the stranger leaves
streak, last, rings, photos = 0, -math.inf, 0, 0
for second in range(fa.STREAK + fa.PHOTO_EVERY):
    streak, ring, photo = fa.step(streak, last, True, second)
    rings += ring
    if photo:
        photos, last = photos + 1, second
assert rings == fa.PHOTO_EVERY + 1 and photos == 2, (rings, photos)
assert fa.step(streak, last, False, 999) == (0, False, False)

# my own vector is me, an unrelated one is a stranger
me = np.eye(128)[:3]
assert not fa.is_stranger(me[1], me)
assert fa.is_stranger(np.eye(128)[50], me)

# both models load and run
detector, recognizer = fa.load_models()
blank = np.zeros((480, 640, 3), np.uint8)
assert fa.find_faces(blank, detector, recognizer) == []
assert recognizer.feature(np.zeros((112, 112, 3), np.uint8)).size == 128

# only a close face with the whole head in the picture counts
assert fa.at_screen([100, 100, 80, 100], 640, 360)
assert not fa.at_screen([100, 100, 40, 50], 640, 360)  # far behind me
assert not fa.at_screen([-10, 100, 80, 100], 640, 360)
assert not fa.at_screen([590, 100, 80, 100], 640, 360)
assert not fa.at_screen([100, 5, 80, 100], 640, 360)


volumes, rested = [], []


def calm(result):
    """No alarm, no photo, no lock."""
    heard, sent = result
    return set(heard) <= {"watching"} and not sent


def watch(seen):
    """Runs watch() on made-up frames: "." nobody, "m" me, "b" a stranger behind me,
    "s" one at the screen, "t" me and one at the screen together, "k" nobody in sight but keys pressed,
    "c" camera covered, "C" covered and keys pressed, "!" stopped, "o" me, not typing,
    "d" me typing in a room as dark as a covered camera."""
    clock, heard, sent = [0.0], [], []
    volumes.clear()
    rested.clear()
    owner, other = np.eye(128)[1], np.eye(128)[50]
    faces = {".": [], "m": [(owner, True)], "b": [(other, False)], "s": [(other, True)], "t": [(owner, True), (other, True)], "o": [(owner, True)], "k": [], "c": [], "C": [], "d": [(owner, True)]}

    def frames(rest):
        for i in range(len(seen)):
            clock[0] = i * 0.2
            if rest():
                rested.append(i)
                continue
            if seen[i] == "!":
                raise KeyboardInterrupt  # like the Mac locking
            yield np.full((8, 8, 3), i * 2, np.uint8)

    def idle():  # "k" and "m" press keys
        now = round(clock[0] / 0.2)
        return min([(now - i) * 0.2 for i in range(now + 1) if seen[i] in "kmCd"], default=99)

    def photo(url, jpeg):
        sent.append(round(cv2.imdecode(np.frombuffer(jpeg, np.uint8), 1).mean() / 2))

    with tempfile.TemporaryDirectory() as folder, mock.patch.multiple(
        fa, ME=Path(folder) / "me.npy", frames=frames, send=photo, load_webhook=lambda: "url",
        find_faces=lambda f, *_: faces[seen[round(f.mean() / 2)]],
        idle_seconds=idle, get_volume=lambda: (13, True), set_volume=lambda *v: volumes.append(v), detail=lambda f: 0 if seen[round(f.mean() / 2)] in "cCd" else 300,
        time=mock.Mock(monotonic=lambda: clock[0]), subprocess=mock.Mock(),
        log=lambda level, message, **_: heard.append(message) if message not in ("owner left", "owner back") else None,
    ):
        np.save(fa.ME, me)
        fa.watch()
        for thread in threading.enumerate():
            if thread is not threading.current_thread():
                thread.join(5)
    return heard, sent


# the cat hears calm, stranger, calm again; one photo, after STREAK frames at the screen
assert watch("." * 30 + "s" * 15 + "." * 20) == (["watching", "stranger alone", "owner away", "watching"], [30 + fa.STREAK - 1])
assert volumes == [(50, False), (13, True)], volumes  # loud while it rings, then as I had it
assert watch("b" * 120) == (["watching", "owner away"], [])  # behind me: no alarm, however long; locked once at 10 s
assert watch("." * 30 + "s" * (fa.STREAK - 1) + "." * 5) == (["watching"], [])  # just walked past
# silent while I am here, whoever is beside me; guards 5 s after I leave, and my face ends it at once
assert watch("t" * 60) == (["watching"], [])
assert watch("t" * 5 + "s" * 20) == (["watching"], [])
heard, sent = watch("t" * 15 + "s" * 45 + "t")
assert heard == ["watching", "stranger alone", "watching"] and len(sent) == 1, (heard, sent)
assert calm(watch("m" * 40))
# someone hiding from the camera: the first key press at an empty desk rings
assert watch("m" + "." * 80 + "k" + "." * 20) == (["watching", "owner away", "touched while away", "watching"], [81])
# I leave: locked at 10 s; I come back and unlock with the keyboard while it does not see me yet: one alarm, then quiet
assert watch("m" * 5 + "." * 49 + "m")[0] == ["watching"]
assert watch("m" * 5 + "." * 50 + "k" * 30 + "m" * 5)[0] == ["watching", "owner away", "touched while away", "watching"]
# I look down or sideways and keep typing, or stop for a few seconds: still me
assert calm(watch("m" * 10 + "k" * 100 + "m" * 5))
assert calm(watch("m" * 5 + ("." * 40 + "k") * 2 + "m"))
# a covered camera alone is fine; one touch with it covered locks at once, and the photo is the last clear one
# a stranger in plain sight gets 2 s of cats, but touching the Mac locks at once
assert watch("m" + "." * 80 + "s" * 15 + "k" + "." * 15)[0] == ["watching", "owner away", "stranger alone", "touched while away", "watching"]
assert calm(watch("m" * 5 + "c" * 40 + "m"))
assert watch("o" * 5 + "c" * 3 + "C" + "c" * 15) == (["watching", "camera covered", "watching"], [4])
try:
    watch("o" * 5 + "c" * 3 + "C!")
except KeyboardInterrupt:
    pass
assert volumes == [(50, False), (13, True)], volumes  # stopped mid-alarm: volume given back
assert calm(watch("m" * 5 + "d" * 60))  # dark, but my face shows: not covered
# the camera rests while I type after it saw me, and is back 3 s after I stop; it then sees I am gone
heard, _ = watch("m" * 3 + "k" * 20 + "." * 80)
assert rested == list(range(1, 23 + 14)), rested  # off from the 2nd look until 3 s after the last key
assert heard == ["watching", "owner away"], heard
# never for a stranger, nor for someone typing at an empty desk
watch("." * 30 + "s" * 15 + "k" * 10)
assert rested == [], rested
watch("m" + "." * 80 + "k" * 10)
assert max(rested) < 80, rested  # only my own typing at the start
assert watch("CCCC" + "m") == (["watching"], [])  # still warming up
hand = cv2.GaussianBlur(np.random.default_rng(0).integers(0, 60, (720, 1280, 3), np.uint8), (0, 0), 3)
room = cv2.resize(np.random.default_rng(0).integers(0, 255, (18, 32, 3), np.uint8), (1280, 720))
slope = np.tile(np.linspace(0, 120, 1280).astype(np.uint8)[None, :, None], (720, 1, 3))  # light leaking past a hand
print("detail: hand", round(fa.detail(hand), 2), "light leak", round(fa.detail(slope), 2), "room", round(fa.detail(room)))
assert fa.detail(hand) < 10 and fa.detail(slope) < fa.COVERED < fa.detail(room)
assert 0 <= fa.idle_seconds() < 1e7

# the upload carries the photo; a failed upload keeps it on disk
got = {}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        got["body"] = self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(404 if self.path == "/bad" else 204)
        self.end_headers()

    def log_message(self, *args):
        pass


server = HTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}"
jpeg = cv2.imencode(".jpg", blank)[1].tobytes()
with tempfile.TemporaryDirectory() as folder:
    fa.UNSENT = Path(folder) / "unsent"
    fa.send(base + "/ok", jpeg)
    assert jpeg in got["body"] and b"payload_json" in got["body"]
    assert not fa.UNSENT.exists()
    fa.send(base + "/bad", jpeg)
    assert [f.read_bytes() for f in fa.UNSENT.iterdir()] == [jpeg]
    fa.make_alarm(Path(folder) / "alarm.wav")
    assert (Path(folder) / "alarm.wav").stat().st_size > 50_000
print("ok")
