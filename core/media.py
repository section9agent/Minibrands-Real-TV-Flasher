"""ffmpeg helpers: probing, browser preview, and turning any video into tape-ready MP3 + JPEG frames."""
from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from . import tapefmt as tf

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class MediaError(Exception):
    pass


def ffmpeg_path() -> str:
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise MediaError("ffmpeg was not found. Install it (for example: winget install ffmpeg) "
                         "or run: pip install imageio-ffmpeg")


def check_ffmpeg() -> dict:
    exe = ffmpeg_path()
    out = subprocess.run([exe, "-hide_banner", "-encoders"], capture_output=True, text=True, stdin=subprocess.DEVNULL, creationflags=_NOWIN).stdout
    return dict(path=exe, mp3="libmp3lame" in out, h264="libx264" in out)


def _run(args, progress=None, total=None):
    exe = ffmpeg_path()
    cmd = [exe, "-hide_banner", "-nostdin", "-y"] + args
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, creationflags=_NOWIN)
    err = b""
    for line in iter(p.stderr.readline, b""):
        err += line
        if progress and total:
            m = re.search(rb"time=(\d+):(\d+):([\d.]+)", line)
            if m:
                t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                progress(min(t / total, 1.0))
    if p.wait() != 0:
        raise MediaError("ffmpeg failed:\n" + err.decode(errors="replace")[-1500:])
    return err.decode(errors="replace")


def probe(path: str) -> dict:
    exe = ffmpeg_path()
    r = subprocess.run([exe, "-hide_banner", "-i", path], capture_output=True, text=True, stdin=subprocess.DEVNULL, creationflags=_NOWIN)
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", r.stderr)
    if not m:
        raise MediaError("could not read this file as video/audio")
    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    v = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", r.stderr)
    return dict(duration=dur, has_video=bool(v), width=int(v.group(1)) if v else 0,
                height=int(v.group(2)) if v else 0, has_audio="Audio:" in r.stderr)


def make_preview(src: str, dst: str, duration: float, progress=None):
    """Small H.264/AAC MP4 the built-in browser player can scrub through (for picking in/out points)."""
    _run(["-i", src, "-vf", "scale=480:-2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
          "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ac", "2", "-movflags", "+faststart", dst],
         progress, duration)


def _vf(fit: str, fps: int = tf.FPS, fade_out: float = 0.0, dur: float = 0.0) -> str:
    if fit == "fit":          # letterbox: whole picture, black bars
        s = "scale=160:128:force_original_aspect_ratio=decrease:flags=lanczos,pad=160:128:(ow-iw)/2:(oh-ih)/2"
    elif fit == "stretch":
        s = "scale=160:128:flags=lanczos"
    else:                     # crop: fill the screen
        s = "scale=160:128:force_original_aspect_ratio=increase:flags=lanczos,crop=160:128"
    fade = f",fade=t=out:st={max(0.0, dur - fade_out):.3f}:d={fade_out:.3f}" if fade_out > 0 and dur > 0 else ""
    return f"fps={fps},{s},setsar=1{fade}"


def extract_frames(src: str, start: float, dur: float, fit: str, progress=None, fps: int = tf.FPS,
                   fade_out: float = 0.0) -> list[Image.Image]:
    """Landscape 160x128 RGB frames at `fps` (factory: 10)."""
    with tempfile.TemporaryDirectory() as td:
        _run(["-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", src, "-an", "-vf", _vf(fit, fps, fade_out, dur),
              "-frames:v", str(int(round(dur * fps))), str(Path(td) / "f%05d.png")], progress, dur)
        files = sorted(Path(td).glob("f*.png"))
        return [Image.open(f).convert("RGB") for f in files]


# Largest frame on any of 18 factory titles is 11,666 bytes; the TV most likely has a 12 KiB frame buffer.
# Stay safely below it: a bigger frame makes the TV stop and switch off.
MAX_FRAME = 11000


def _jpeg(im: Image.Image, quality: int) -> bytes:
    b = io.BytesIO()
    im.transpose(Image.Transpose.ROTATE_270).save(b, "JPEG", quality=quality, subsampling=0, optimize=True)
    return b.getvalue()


def jpeg_frame(im: Image.Image, quality: int) -> bytes:
    """Same JPEG flavour as factory tapes (baseline, 4:4:4, optimized Huffman, stored rotated 90 deg CW),
    with this frame's quality lowered as far as needed to stay under MAX_FRAME."""
    q = quality
    jp = _jpeg(im, q)
    while len(jp) > MAX_FRAME and q > 10:
        q -= 5 if q > 40 else 3
        jp = _jpeg(im, q)
    if len(jp) > MAX_FRAME:
        raise MediaError("A frame is too detailed to fit the TV's frame size limit even at minimum quality.")
    return jp


def encode_mp3(src: str, start: float, dur: float, normalize: bool, has_audio: bool, fade_out: float = 0.0,
               repeat: int = 1) -> bytes:
    """ID3 tag + MPEG-1 Layer III 48 kbps 32 kHz mono frames, headers exactly FF FB 38 C0.
    repeat: the clip's sound is repeated sample-exactly (aloop) BEFORE MP3 encoding, so the joins are seamless.
    fade_out: seconds of fade to silence ending where the (last repeat of the) video ends."""
    total = dur * repeat
    adur = total + 0.15        # factory audio always runs ~0.1 s past the last video frame
    af = ["loudnorm=I=-16:TP=-1.5:LRA=11"] if normalize else []
    af += ["aresample=32000", "aformat=sample_fmts=s16:channel_layouts=mono",
           f"atrim=end={dur:.4f}", "asetpts=N/SR/TB"]
    if repeat > 1:
        af += [f"aloop=loop={repeat - 1}:size={int(round(dur * 32000))}", "asetpts=N/SR/TB"]
    if fade_out > 0:
        af += [f"afade=t=out:st={max(0.0, total - fade_out):.3f}:d={fade_out:.3f}"]
    af += [f"atrim=end={total:.4f}", f"apad=whole_dur={adur:.3f}"]
    if has_audio:
        inp = ["-ss", f"{start:.3f}", "-t", f"{dur + 0.25:.3f}", "-i", src, "-vn"]
    else:
        inp = ["-f", "lavfi", "-t", f"{dur + 0.25:.3f}", "-i", "anullsrc=r=32000:cl=mono"]
    with tempfile.TemporaryDirectory() as td:
        out = str(Path(td) / "a.mp3")
        _run(inp + ["-af", ",".join(af)] + [
            "-ac", "1", "-ar", "32000", "-c:a", "libmp3lame", "-b:a", "48k", "-write_xing", "0",
            "-id3v2_version", "0", "-f", "mp3", out])
        raw = Path(out).read_bytes()
    frames, i = [], raw.find(b"\xff\xfb")
    while i >= 0 and i + tf.MP3_FRAME <= len(raw):
        h = raw[i:i + 4]
        if h[:3] != b"\xff\xfb\x38":
            j = raw.find(b"\xff\xfb\x38", i + 1)
            if j < 0:
                break
            i = j
            continue
        fr = bytearray(raw[i:i + tf.MP3_FRAME])
        fr[3] = 0xC0          # mono, no copyright/original/emphasis bits: matches factory tapes
        frames.append(bytes(fr))
        i += tf.MP3_FRAME
    if not frames:
        raise MediaError("MP3 encoding produced no frames (does this ffmpeg have libmp3lame?)")
    return tf.ID3_TAG + b"".join(frames)


def fade_frames(frames: list[Image.Image], fps: int, fade_out: float) -> list[Image.Image]:
    """Fade the last `fade_out` seconds of a frame list to black (same ramp as ffmpeg's fade filter)."""
    if fade_out <= 0:
        return frames
    n, total = len(frames), len(frames) / fps
    out = list(frames)
    black = None
    for i in range(max(0, n - int(round(fade_out * fps)) - 1), n):
        level = max(0.0, min(1.0, (total - i / fps - 1 / fps) / fade_out))
        if level < 1:
            black = black or Image.new("RGB", frames[i].size)
            out[i] = Image.blend(black, frames[i], level)
    return out


def fit_quality(frames: list[Image.Image], mp3_len: int, qmax=90, qmin=30, progress=None, ks=None, fps: int = tf.FPS):
    """Highest JPEG quality (factory tapes use 90) at which audio + video fit on a tape. None if even qmin won't fit."""
    cache = {}

    def build(q):
        if q not in cache:
            jp = [jpeg_frame(f, q) for f in frames]
            cache[q] = ((tf.fits_shaped(mp3_len, frames, q, ks, fps=fps) if ks is not None and tf.SAFE_MODE in ('tail', 'seg') else tf.fits_safe(mp3_len, jp, ks)), jp)
            if progress:
                progress(min(0.95, len(cache) / 7))
        return cache[q]

    if build(qmax)[0]:
        return qmax, cache[qmax][1]
    lo, hi, best = qmin, qmax - 1, None
    while lo <= hi:
        q = (lo + hi) // 2
        if build(q)[0]:
            best, lo = q, q + 1
        else:
            hi = q - 1
    return (best, cache[best][1]) if best is not None else None
