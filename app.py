"""Mini Verse Real TV Flasher: player, encoder and flasher for Mini Verse "Real TV" tapes.

Run:  python app.py             (opens its own window; needs pywebview)
      python app.py --browser   (old way: opens in your web browser)
"""
from __future__ import annotations

APP_VERSION = "1.6"

import base64
import io
import json
import mimetypes
import os
import re
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, unquote

from PIL import Image

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from core import tapefmt as tf, media, flasher  # noqa: E402

PORT = int(os.environ.get("TAPEDECK_PORT", "8765"))
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT
OLD_HOME = Path.home() / "Minibrands Real TV Flasher"          # where versions before 1.3 kept files (not used; for reference)
HOME_FALLBACK = Path.home() / "Mini Verse Real TV Flasher"     # used if the program's own folder can't be written
MAC_HOME = Path.home() / "Documents" / "Mini Verse Real TV Flasher"   # macOS: files live in Documents


def _pick_workspace() -> Path:
    """Windows/Linux: files live in a 'Tape Files' folder next to the program; if that folder can't be
    written (e.g. the app sits in a read-only place), fall back to the home folder.
    macOS: an app is a sealed .app bundle (and macOS may run a downloaded one from a hidden read-only copy),
    so files always go to Documents/Mini Verse Real TV Flasher."""
    if os.environ.get("TAPEDECK_HOME"):
        return Path(os.environ["TAPEDECK_HOME"])
    cands = (MAC_HOME, HOME_FALLBACK) if sys.platform == "darwin" else (APP_DIR / "Tape Files", HOME_FALLBACK)
    for cand in cands:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            probe = cand / ".write_test"
            probe.write_bytes(b"ok"); probe.unlink()
            return cand
        except OSError:
            continue
    return HOME_FALLBACK


WORK = _pick_workspace()
for sub in ("encoded", "dumps", "backups", "cache"):
    (WORK / sub).mkdir(parents=True, exist_ok=True)
NAMES = WORK / "tape names.json"                                 # T1-code -> show name, learned from backups
PINS = WORK / "tape_pins.json"

KS_SAFE = tf.Keystore("safe")          # hardware-tested placement (test G)
KS_COMPACT = tf.Keystore("compact")    # factory-style placement, whole chip
KS = KS_SAFE                           # same key in both; used for decoding
LOCK = threading.Lock()
JOBS: dict[str, dict] = {}
STATE = dict(player=None, player_path=None, frames_cache={}, encoder=None, flash_lock=threading.Lock())


# ------------------------------------------------------------------------------------------- jobs ------
def start_job(fn, *args):
    jid = uuid.uuid4().hex[:10]
    job = dict(id=jid, state="running", progress=0.0, label="", result=None, error=None, started=time.time())
    JOBS[jid] = job

    def progress(frac, label=None):
        job["progress"] = float(max(0.0, min(1.0, frac)))
        if label:
            job["label"] = label

    def run():
        try:
            job["result"] = fn(progress, *args)
            job["state"] = "done"
            job["progress"] = 1.0
        except (tf.TapeError, media.MediaError, flasher.FlashError) as e:
            job["state"], job["error"] = "error", str(e)
        except Exception as e:
            traceback.print_exc()
            msg = str(e)
            if "could not open port" in msg.lower() or "access is denied" in msg.lower():
                msg = "The RP2040's port is busy. Close Thonny / other serial programs and try again."
            job["state"], job["error"] = "error", msg or e.__class__.__name__

    threading.Thread(target=run, daemon=True).start()
    return jid


# ------------------------------------------------------------------------------------------- dialogs ---
WINDOW = None                            # pywebview window when running as a desktop app

_FT = {"video": ("Video and audio (*.mp4;*.mkv;*.mov;*.avi;*.webm;*.m4v;*.wmv;*.flv;*.mpg;*.mpeg;*.ts;*.gif;*.mp3;*.wav)", "All files (*.*)"),
       "dump": ("Tape image (*.bin)", "All files (*.*)"), "image": ("Tape image (*.bin)", "All files (*.*)"),
       "save_dump": ("Tape image (*.bin)",), "save_mp4": ("MP4 video (*.mp4)",)}


def _pick_webview(kind: str, suggested: str):
    import webview
    save = kind.startswith("save")
    FD = getattr(webview, "FileDialog", None)
    OPEN, SAVE = (FD.OPEN, FD.SAVE) if FD else (webview.OPEN_DIALOG, webview.SAVE_DIALOG)
    d = {"video": "", "dump": str(WORK), "image": str(WORK / "encoded"), "save_dump": str(WORK / "dumps"), "save_mp4": ""}.get(kind, "")
    ft = _FT.get(kind, ("All files (*.*)",))
    if save:
        name = suggested or ("tape.mp4" if kind == "save_mp4" else "tape.bin")
        r = WINDOW.create_file_dialog(SAVE, directory=d, save_filename=name, file_types=ft)
    else:
        r = WINDOW.create_file_dialog(OPEN, directory=d, file_types=ft)
    if not r:
        return ""
    p = r if isinstance(r, str) else r[0]
    ext = ".mp4" if kind == "save_mp4" else ".bin" if kind == "save_dump" else ""
    if ext and not p.lower().endswith(ext):
        p += ext
    return p


def pick(kind: str, suggested: str = ""):
    """Native open/save dialog. Returns a path or ''."""
    if WINDOW is not None:
        return _pick_webview(kind, suggested)
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception:
        return None                      # UI falls back to typing a path
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        if kind == "video":
            p = filedialog.askopenfilename(title="Choose a video", filetypes=[
                ("Video / audio", "*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.wmv *.flv *.mpg *.mpeg *.ts *.gif *.mp3 *.wav"),
                ("All files", "*.*")])
        elif kind in ("dump", "image"):
            p = filedialog.askopenfilename(title="Choose a tape file (.bin)", initialdir=str(WORK),
                                           filetypes=[("Tape image", "*.bin"), ("All files", "*.*")])
        elif kind == "save_dump":
            p = filedialog.asksaveasfilename(title="Save tape backup as", initialdir=str(WORK / "dumps"),
                                             initialfile=suggested or "tape.bin", defaultextension=".bin",
                                             filetypes=[("Tape image", "*.bin")])
        elif kind == "save_mp4":
            p = filedialog.asksaveasfilename(title="Export video as", initialfile=suggested or "tape.mp4",
                                             defaultextension=".mp4", filetypes=[("MP4 video", "*.mp4")])
        else:
            p = ""
    finally:
        root.destroy()
    return p or ""


# ------------------------------------------------------------------------------------------- player ----
def player_open(progress, path):
    img = Path(path).read_bytes()
    progress(0.02, "Decoding")
    d = tf.decode_dump(img, KS, progress=lambda f: progress(0.05 + 0.9 * f, "Checking frames"))
    with LOCK:
        STATE["player"], STATE["player_path"], STATE["frames_cache"] = d, path, {}
    return player_meta()


def player_meta():
    d = STATE["player"]
    if not d:
        return None
    return dict(path=STATE["player_path"], name=Path(STATE["player_path"]).name, tag=d.tag, title=d.title,
                fps=d.fps, playback_fps=float(tf.playback_fps(d.fps)), frames=len(d.frames), ok=d.frame_ok, good=sum(d.frame_ok),
                max_frame=max(map(len, d.frames)) if d.frames else 0, frame_limit=tf.MAX_FRAME,
                duration=round(d.duration, 2), mp3_bytes=len(d.mp3), audio_kbps=tf.mp3_kbps(d.mp3),
                audio_seconds=round(tf.mp3_frames(d.mp3) * 0.036, 2))


def frame_png(i: int, scale: int = 1) -> bytes:
    d = STATE["player"]
    cache = STATE["frames_cache"]
    if i in cache:
        return cache[i]
    try:
        im = Image.open(io.BytesIO(d.frames[i]))
        im.load()
        im = im.convert("RGB").transpose(Image.Transpose.ROTATE_90)   # stored portrait -> 160x128 landscape
    except Exception:
        im = Image.new("RGB", (160, 128), (20, 0, 40))
    b = io.BytesIO()
    im.save(b, "PNG")
    cache[i] = b.getvalue()
    return cache[i]


def player_export(progress, out):
    d = STATE["player"]
    if not d:
        raise tf.TapeError("Open a tape first.")
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        last = None
        for i in range(len(d.frames)):
            if d.frame_ok[i] or last is None:
                last = frame_png(i)
            Path(td, f"f{i:05d}.png").write_bytes(last)
            if i % 10 == 0:
                progress(0.7 * i / len(d.frames), "Writing frames")
        Path(td, "a.mp3").write_bytes(d.mp3)
        progress(0.75, "Making MP4")
        media._run(["-framerate", str(tf.playback_fps(d.fps)), "-i", str(Path(td, "f%05d.png")), "-i", str(Path(td, "a.mp3")),
                    "-vf", "scale=640:512:flags=neighbor", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
                    "-c:a", "aac", "-b:a", "128k", "-shortest", out])
    return dict(path=out)


# ------------------------------------------------------------------------------------------- encoder ---
def encoder_load(progress, path):
    info = media.probe(path)
    if not info["has_video"]:
        raise media.MediaError("This file has no video track.")
    prev = WORK / "cache" / (uuid.uuid4().hex[:8] + "_preview.mp4")
    progress(0.01, "Making a preview you can scrub through")
    media.make_preview(path, str(prev), info["duration"], lambda f: progress(f, "Making preview"))
    STATE["encoder"] = dict(src=path, info=info, preview=str(prev))
    return dict(src=path, name=Path(path).name, preview="/media/preview", **info,
                auto_rates=tf.FPS_CHOICES, full_audio_seconds=tf.FULL_AUDIO_SECONDS,
                timing={f: dict(rate=float(tf.playback_fps(f)), limit=tf.frame_limit(f)) for f in tf.FPS_CHOICES})


def encoder_estimate(start, dur, fit, fps=tf.FPS, layout="safe", total=None):
    e = STATE["encoder"]
    if not e:
        raise tf.TapeError("Load a video first.")
    n = 12
    sample = []
    for k in range(n):
        t = start + (k + 0.5) * dur / n
        sample += media.extract_frames(e["src"], t, 0.1, fit)[:1]
    avg = sum(len(media.jpeg_frame(f, 90)) for f in sample) / max(1, len(sample))
    total = min(total or dur, tf.LONG_MAX_SECONDS)
    if layout == "compact":
        audio_bytes = total * tf.audio_kbps(total) * 125
        video = int((tf.MAX_SECTORS - tf.DATA_SECTOR - 1) * tf.SECTOR - audio_bytes - 4096)
    else:                       # video space after the bad zone, minus filler
        video = int((tf.MAX_SECTORS * tf.SECTOR - tf.RES_FLOOR) * 0.93)
    rate = float(tf.playback_fps(fps))
    limit = tf.frame_limit(fps) / rate
    mx = min(video / ((avg + 8) * rate), limit)                 # seconds at quality 90
    q_at = {}
    for q in (60, 40, 25, 15):                                   # rough length at lower qualities
        a_q = sum(len(media.jpeg_frame(f, q)) for f in sample) / max(1, len(sample))
        q_at[q] = round(min(video / ((a_q + 8) * rate), limit), 1)
    return dict(avg_frame=int(avg), max_seconds_q90=round(mx, 1), fits_q90=total <= mx, limit=round(limit, 2),
                factory_max=tf.MAX_SECONDS, seconds_at_q=q_at)


def encoder_encode(progress, opts):
    e = STATE["encoder"]
    if not e:
        raise tf.TapeError("Load a video first.")
    start, dur = float(opts["start"]), float(opts["duration"])
    if dur < 1:
        raise tf.TapeError("The clip must be at least 1 second long.")
    fit = opts.get("fit", "crop")
    rep = opts.get("repeat") or 1
    rep = "max" if rep == "max" else max(1, min(50, int(rep)))
    f = opts.get("fps") or "auto"
    n, fps, per = tf.plan_repeat(dur, rep, f if f == "auto" else int(f))
    if fps not in tf.FPS_CHOICES:
        fps = tf.FPS
        n, fps, per = tf.plan_repeat(dur, rep, fps)
    rate = float(tf.playback_fps(fps))
    clip = per / rate                                  # whole frames, so sound and picture stay in step on every pass
    total = clip * n
    layout = "compact" if opts.get("layout") == "compact" else "safe"
    ks = KS_COMPACT if layout == "compact" else KS_SAFE
    tf.LAYOUT = layout
    limit = tf.frame_limit(fps)
    if n * per > limit:
        what = f"{n} × {clip:.1f} s = {total:.1f} s" if n > 1 else f"{total:.1f} s"
        raise tf.TapeError(f"At {fps} fps a tape holds at most {limit / rate:.2f} s ({limit} frames); "
                           f"this is {what}. Shorten the selection, repeat it fewer times"
                           f"{' or pick a lower frame rate' if fps > min(tf.FPS_CHOICES) else ''}.")
    progress(0.02, "Encoding audio")
    fade = max(0.0, min(float(opts.get("fade_out") or 0), total / 2))
    mp3 = media.encode_mp3(e["src"], start, clip, bool(opts.get("normalize", True)), e["info"]["has_audio"], fade, n)
    progress(0.10, "Grabbing frames")
    once = media.extract_frames(e["src"], start, clip, fit, lambda f: progress(0.10 + 0.3 * f, "Grabbing frames"), fps=fps,
                                fade_out=fade if n == 1 else 0.0)
    if not once:
        raise media.MediaError("No frames came out of that part of the video.")
    # If the source ends just short of a whole frame, keep each pass aligned with aloop.
    if len(once) == per - 1:
        once.append(once[-1])
    elif len(once) != per:
        raise media.MediaError("Too few video frames for the selected duration. Shorten the selection.")
    frames = once * n if n > 1 else once
    if n > 1 and fade:
        frames = media.fade_frames(frames, fps, fade)
    dur = total
    progress(0.45, "Fitting picture quality to the tape")
    best = media.fit_quality(frames, len(mp3), progress=lambda f: progress(0.45 + 0.35 * f, "Fitting quality"), ks=ks,
                             fps=fps, qmin=10 if dur > tf.MAX_SECONDS else 30)
    if not best:
        raise tf.TapeError("This clip is too long to fit on a tape even at low quality. Make it shorter.")
    q, jp = best
    progress(0.85, "Building the tape image")
    title = int(opts.get("title") or tf.DEFAULT_TITLE)
    if not 0 <= title <= 32:
        title = tf.DEFAULT_TITLE
    img, lay = tf.build_image(mp3, jp, title, ks, srcs=frames, q0=q, fps=fps)
    name = re.sub(r"[^A-Za-z0-9 _.-]", "", opts.get("name") or Path(e["src"]).stem).strip() or "clip"
    out = WORK / "encoded" / f"{name}.bin"
    i = 2
    while out.exists():
        out = WORK / "encoded" / f"{name} {i}.bin"
        i += 1
    out.write_bytes(img)
    return dict(path=str(out), name=out.name, quality=q, frames=len(jp), seconds=round(len(jp) / rate, 1), fps=fps, long=dur > tf.MAX_SECONDS, layout=layout,
                repeat=n, audio_kbps=tf.mp3_kbps(mp3), clip_seconds=round(clip, 2),
                risky=len(lay["risky_frames"]), squeezed=len(lay.get("squeezed", [])), max_frame=lay["max_frame"], used_kb=lay["used_bytes"] // 1024, free_kb=lay["free_bytes"] // 1024)


# ------------------------------------------------------------------------------------------- flasher ---
def flash_job(progress, path, port, make_backup=True):
    img = Path(path).read_bytes()
    try:
        tf.parse_layout(img)
    except tf.TapeError as e:
        raise flasher.FlashError(f"That file isn't a valid tape image: {e}")
    with STATE["flash_lock"]:
        return flasher.flash(img, WORK / "backups", port or None, PINS, progress, make_backup)


def _names() -> dict:
    try:
        return json.loads(NAMES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _safe_name(s: str) -> str:
    s = re.sub(r"[^\w .\-]+", " ", s, flags=re.UNICODE)
    return re.sub(r"\s+", " ", s).strip(" .")[:80] or "tape"


def identify_tape(img: bytes) -> dict:
    """What's on a tape image: our own encode (matched by content), or a factory title by its T1 code."""
    info = dict(tag=None, name=None, known=False, custom=False, seconds=None, frames=None, thumb=None)
    for f in sorted((WORK / "encoded").glob("*.bin")):
        try:
            if f.stat().st_size == len(img) and f.read_bytes() == img:
                info.update(name=f.stem, known=True, custom=True)
                break
        except OSError:
            pass
    try:
        d = tf.decode_dump(img, KS, check=False)
        info.update(tag=d.tag, frames=len(d.frames), seconds=round(len(d.frames) / float(tf.playback_fps(d.fps)), 1))
        if d.frames:
            im = Image.open(io.BytesIO(d.frames[min(len(d.frames) - 1, len(d.frames) // 4)])).convert("RGB")
            im = im.transpose(Image.Transpose.ROTATE_90).resize((240, 192))
            buf = io.BytesIO(); im.save(buf, "JPEG", quality=85)
            info["thumb"] = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        pass
    if not info["known"] and info["tag"] and info["tag"] in _names():
        info.update(name=_names()[info["tag"]], known=True)
    return info


def backup_job(progress, out, port):
    with STATE["flash_lock"]:
        tmp = WORK / "backups" / time.strftime(".reading_%Y%m%d_%H%M%S.bin")
        r = flasher.backup(tmp, port or None, PINS, progress)
    img = tmp.read_bytes()
    info = identify_tape(img)
    base = info["name"] or (info["tag"] or "Unknown tape")
    dest = Path(out) if out else WORK / "backups" / f"{_safe_name(base)} - backup {time.strftime('%Y-%m-%d %H%M')}.bin"
    n = 2
    while dest.exists():
        dest = dest.with_name(f"{dest.stem} ({n}){dest.suffix}"); n += 1
    tmp.replace(dest)
    r.update(path=str(dest), **{k: v for k, v in info.items()})
    return r


def play_tape_job(progress, port):
    """Read the tape in the reader (only the used part) and save it to dumps/ for the Player."""
    with STATE["flash_lock"]:
        jid, img = flasher.read_for_play(port or None, PINS, lambda f, l: progress(f * 0.95, l))
    progress(0.97, "Identifying the tape")
    info = identify_tape(img)
    base = info["name"] or info["tag"] or "Tape"
    dest = WORK / "dumps" / f"{_safe_name(base)} - read {time.strftime('%Y-%m-%d %H%M')}.bin"
    n = 2
    while dest.exists():
        dest = dest.with_name(f"{dest.stem} ({n}){dest.suffix}"); n += 1
    dest.write_bytes(img)
    return dict(path=str(dest), chip=jid, **{k: v for k, v in info.items() if k != "thumb"})


def name_backup(path: str, tag: str | None, name: str) -> dict:
    """Remember a show name for a T1 code and rename this backup to match."""
    name = name.strip()
    if not name:
        raise tf.TapeError("Type a name first.")
    if tag:
        names = _names(); names[tag] = name
        NAMES.write_text(json.dumps(names, indent=1, ensure_ascii=False), encoding="utf-8")
    p = Path(path)
    stamp = re.search(r"backup \d{4}-\d{2}-\d{2} \d{4}( \(\d+\))?$", p.stem)
    new = p.with_name(f"{_safe_name(name)} - {stamp.group(0) if stamp else 'backup ' + time.strftime('%Y-%m-%d %H%M')}{p.suffix}")
    if new != p:
        n = 2
        while new.exists():
            new = new.with_name(f"{new.stem} ({n}){new.suffix}"); n += 1
        p.rename(new)
    return dict(path=str(new), name=name, tag=tag)


def detect_job(progress, port):
    with STATE["flash_lock"]:
        return flasher.detect(port or None, PINS)


# ------------------------------------------------------------------------------------------- http ------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body: bytes, ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj).encode())

    def _err(self, msg, code=400):
        self._json(dict(error=msg), code)

    def _file(self, path: Path, ctype=None):
        size = path.stat().st_size
        ctype = ctype or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        if rng and (m := re.match(r"bytes=(\d*)-(\d*)", rng)):
            a = int(m.group(1)) if m.group(1) else max(0, size - int(m.group(2)))
            b = int(m.group(2)) if m.group(1) and m.group(2) else size - 1
            b = min(b, size - 1)
            with open(path, "rb") as f:
                f.seek(a)
                data = f.read(b - a + 1)
            return self._send(206, data, ctype, {"Content-Range": f"bytes {a}-{b}/{size}", "Accept-Ranges": "bytes"})
        self._send(200, path.read_bytes(), ctype, {"Accept-Ranges": "bytes"})

    def _bytes_ranged(self, data: bytes, ctype):
        size = len(data)
        rng = self.headers.get("Range")
        if rng and (m := re.match(r"bytes=(\d*)-(\d*)", rng)) and m.group(1):
            a = int(m.group(1))
            b = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
            return self._send(206, data[a:b + 1], ctype, {"Content-Range": f"bytes {a}-{b}/{size}", "Accept-Ranges": "bytes"})
        self._send(200, data, ctype, {"Accept-Ranges": "bytes"})

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urlparse(self.path)
        p = unquote(u.path)
        try:
            if p == "/" or p.startswith("/static/"):
                f = ROOT / "web" / ("index.html" if p == "/" else p[len("/static/"):])
                if not f.resolve().is_relative_to((ROOT / "web").resolve()) or not f.is_file():
                    return self._err("not found", 404)
                return self._file(f)
            if p == "/api/info":
                try:
                    ff = media.check_ffmpeg()
                except media.MediaError as e:
                    ff = dict(error=str(e))
                return self._json(dict(version=APP_VERSION, workspace=str(WORK), ffmpeg=ff, dialogs=pick_available(),
                                       player=player_meta(), encoder=bool(STATE["encoder"])))
            if p.startswith("/api/job/"):
                j = JOBS.get(p.rsplit("/", 1)[1])
                return self._json(j) if j else self._err("no such job", 404)
            if p.startswith("/media/frame/"):
                if not STATE["player"]:
                    return self._err("no tape open", 404)
                i = int(p.rsplit("/", 1)[1])
                if not 0 <= i < len(STATE["player"].frames):
                    return self._err("bad frame", 404)
                return self._send(200, frame_png(i), "image/png")
            if p == "/media/audio.mp3":
                if not STATE["player"]:
                    return self._err("no tape open", 404)
                return self._bytes_ranged(STATE["player"].mp3, "audio/mpeg")
            if p == "/media/preview":
                e = STATE["encoder"]
                if not e:
                    return self._err("no video", 404)
                return self._file(Path(e["preview"]), "video/mp4")
            if p == "/api/files":
                out = []
                for sub in ("encoded", "dumps", "backups"):
                    for f in sorted((WORK / sub).glob("*.bin"), key=lambda x: -x.stat().st_mtime):
                        out.append(dict(kind=sub, name=f.name, path=str(f), mtime=f.stat().st_mtime))
                return self._json(out)
            if p == "/api/ports":
                try:
                    return self._json(flasher.list_ports())
                except Exception as e:
                    return self._err(f"pyserial problem: {e}")
            return self._err("not found", 404)
        except Exception as e:
            traceback.print_exc()
            return self._err(str(e), 500)

    def do_POST(self):
        p = urlparse(self.path).path
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._err("bad json")
        try:
            if p == "/api/pick":
                r = pick(body.get("kind", ""), body.get("suggested", ""))
                return self._json(dict(path=r, available=r is not None))
            if p == "/api/player/open":
                path = body.get("path", "")
                if not Path(path).is_file():
                    return self._err("File not found.")
                return self._json(dict(job=start_job(player_open, path)))
            if p == "/api/player/export":
                return self._json(dict(job=start_job(player_export, body["path"])))
            if p == "/api/encoder/load":
                path = body.get("path", "")
                if not Path(path).is_file():
                    return self._err("File not found.")
                return self._json(dict(job=start_job(encoder_load, path)))
            if p == "/api/encoder/estimate":
                f = body.get("fps") or "auto"
                d_ = float(body["duration"])
                return self._json(encoder_estimate(float(body["start"]), d_, body.get("fit", "crop"),
                                                  tf.auto_fps(d_) if f == "auto" else int(f),
                                                  "compact" if body.get("layout") == "compact" else "safe",
                                                  total=float(body.get("total", d_))))
            if p == "/api/encoder/encode":
                return self._json(dict(job=start_job(encoder_encode, body)))
            if p == "/api/flasher/detect":
                return self._json(dict(job=start_job(detect_job, body.get("port"))))
            if p == "/api/flasher/flash":
                path = body.get("path", "")
                if not Path(path).is_file():
                    return self._err("Image file not found.")
                return self._json(dict(job=start_job(flash_job, path, body.get("port"), bool(body.get("backup", True)))))
            if p == "/api/flasher/backup":
                return self._json(dict(job=start_job(backup_job, body.get("path") or None, body.get("port"))))
            if p == "/api/player/from_tape":
                return self._json(dict(job=start_job(play_tape_job, body.get("port"))))
            if p == "/api/backup/name":
                return self._json(name_backup(body.get("path", ""), body.get("tag"), body.get("name", "")))
            if p == "/api/reveal":
                path = Path(body.get("path", ""))
                if path.exists():
                    if os.name == "nt":
                        os.startfile(path.parent if path.is_file() else path)  # type: ignore[attr-defined]
                    elif sys.platform == "darwin":       # Finder, with the file selected
                        import subprocess
                        subprocess.Popen(["open", "-R", str(path)] if path.is_file() else ["open", str(path)])
                return self._json(dict(ok=True))
            return self._err("not found", 404)
        except (tf.TapeError, media.MediaError, flasher.FlashError) as e:
            return self._err(str(e))
        except Exception as e:
            traceback.print_exc()
            return self._err(str(e), 500)


_PICK = None


def pick_available():
    global _PICK
    if WINDOW is not None:
        return True
    if _PICK is None:
        try:
            import tkinter  # noqa: F401
            _PICK = True
        except Exception:
            _PICK = False
    return _PICK


def _server(port):
    try:
        return ThreadingHTTPServer(("127.0.0.1", port), H)
    except OSError:
        return ThreadingHTTPServer(("127.0.0.1", 0), H)   # port taken: pick any free one


def main():
    browser = "--browser" in sys.argv or "--no-browser" in sys.argv
    webview = None
    if not browser:
        try:
            import webview  # type: ignore
        except Exception:
            print("pywebview isn't installed, so opening in your web browser instead.")
            browser = True
    srv = _server(PORT if browser else 0)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    if browser:
        print(f"Mini Verse Real TV Flasher running at {url}  (workspace: {WORK})\nClose this window to quit.")
        if "--no-browser" not in sys.argv:
            threading.Timer(0.8, lambda: webbrowser.open(url)).start()
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        return
    global WINDOW
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    WINDOW = webview.create_window(f"Mini Verse Real TV Flasher {APP_VERSION}", url, width=1280, height=860, min_size=(980, 680),
                                   background_color="#0d0221")
    gui = "qt" if sys.platform.startswith("linux") and getattr(sys, "frozen", False) else None
    if gui == "qt" and hasattr(os, "geteuid") and os.geteuid() == 0:   # Chromium refuses its sandbox as root
        os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox")
    try:
        webview.start(gui=gui, private_mode=False, storage_path=str(WORK / "cache" / "webview"))
    except Exception as e:                     # no usable window toolkit (e.g. missing system library)
        WINDOW = None
        print(f"Couldn't open the app window ({e}); opening in your web browser instead.")
        webbrowser.open(url)
        try:
            threading.Event().wait()            # keep serving until the process is closed
        except KeyboardInterrupt:
            pass
    srv.shutdown()


if __name__ == "__main__":
    main()
