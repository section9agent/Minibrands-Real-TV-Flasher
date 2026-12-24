"""Mini Verse "Real TV" tape image format: parse, decode, build, encrypt.

A tape is a 2 MiB SPI flash holding a FAT12 volume:
    /01/00.MP3   ID3 (32 B) + mono MP3, 48 kbps at 32 kHz or 24 kbps at 16 kHz
    /RES.BIN     "ANIM" container of baseline JPEG frames (stored 128x160 = 160x128 rotated 90 deg CW), 10 fps
File contents are XORed with an address-dependent keystream (same on every tape); the FAT area and the
directory cluster are plain. Slack after each file is raw 0x00, space after the volume is 0xFF, and a fixed
32-byte trailer sits at 0x1FFF00.
"""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

import numpy as np

SIZE = 0x200000
SECTOR = 512
FAT_SECTORS = 12
ROOT_ENTRIES = 512
DATA_SECTOR = 1 + FAT_SECTORS + ROOT_ENTRIES * 32 // SECTOR      # 45
DATA_ADDR = DATA_SECTOR * SECTOR                                  # 0x5A00 (cluster 2 = /01 directory, plain)
MP3_ADDR = DATA_ADDR + SECTOR                                     # 0x5C00 (cluster 3)
TRAILER_ADDR = 0x1FFF00
TRAILER = bytes.fromhex("045a0b990bc1e89f27f9974db8e61139a61b1c79a27615407c0666868c79afb1")
MAX_SECTORS = 4044            # largest volume seen on a real tape; keys beyond it are less certain
FPS = 10
ID3_TAG = b"ID3\x03\x00\x00\x00\x00\x00\x16" + b"\x00" * 22
# Both MPEG-1 and MPEG-2 profiles have 36 ms frames.
MP3_HEADERS = {48: bytes.fromhex("fffb38c0"), 24: bytes.fromhex("fff338c0")}
MP3_FRAME_BYTES = {48: 216, 24: 108}
ANIM_FIXED = 0x34
JPEG_W, JPEG_H = 128, 160     # as stored (portrait); displayed rotated 90 deg CCW -> 160x128

DATA = Path(__file__).resolve().parent.parent / "data"


class TapeError(Exception):
    pass


# ----------------------------------------------------------------------------------------- keystore ----
def recovered_keystream(tables: bytes) -> np.ndarray:
    """Address-only keystream from 17 x 4 KiB tables (recovered model from the "Real TV research handoff v0.2";
    decodes 5,263 / 5,263 factory frames). For 32 KiB chunk c and offset off:
      in chunks with c % 4 == 3, offsets 0x4000-0x45FF, 0x4700-0x473F and 0x4770-0x4777 (except 0x4775)
      use the previous chunk; table group = c // 4 + (c % 4 == 2), except chunks 14/30/46/62 -> 16/0/4/8."""
    t = np.frombuffer(tables, np.uint8)
    if len(t) != 17 * 4096:
        raise ValueError("keystream_tables.bin must be 69,632 bytes")
    a = np.arange(SIZE, dtype=np.int64)
    c, off = a // 0x8000, a % 0x8000
    exc = (c % 4 == 3) & (((off >= 0x4000) & (off < 0x4600)) | ((off >= 0x4700) & (off < 0x4740)) |
                          ((off >= 0x4770) & (off < 0x4778) & (off != 0x4775)))
    c = c - exc
    g = c // 4 + (c % 4 == 2)
    for chunk, grp in ((14, 16), (30, 0), (46, 4), (62, 8)):
        g[c == chunk] = grp
    return t[g * 4096 + (a & 0xFFF)].copy()


class Keystore:
    """One key byte per flash address, plus 'conf' (3 = usable for data the TV decodes).
    layout "compact": the whole media area is usable (factory-style layout).
    layout "safe":    the 128 KB windows and 0xB0000-0xE0FFF are kept free of decoded data, as in hardware test G."""

    def __init__(self, layout: str = "safe", path: Path | None = None):
        self.layout = layout
        tables = DATA / "keystream_tables.bin"
        if path is None and tables.exists():
            self.key = recovered_keystream(tables.read_bytes())
            self.conf = np.full(SIZE, 3, np.uint8)
            self.source = "recovered 17-table model"
        else:                                                    # older per-byte keystore (keystore.npz)
            d = np.load(path or DATA / "keystore.npz")
            self.key = d["key"].astype(np.uint8)
            self.conf = d["conf"].astype(np.uint8)
            self.source = "per-byte keystore"
        if layout == "safe":
            for z in range(ZONE_AT, len(self.conf), ZONE_PERIOD):
                lo, hi = max(0, z - ZONE_LO), min(len(self.conf), z + ZONE_HI)
                self.conf[lo:hi] = np.minimum(self.conf[lo:hi], 1)
            self.conf[BAD_LO:BAD_HI] = np.minimum(self.conf[BAD_LO:BAD_HI], 1)


# ----------------------------------------------------------------------------------------- FAT12 -------
def _fat12_get(fat: bytes, n: int) -> int:
    o = n * 3 // 2
    v = fat[o] | fat[o + 1] << 8
    return v >> 4 if n & 1 else v & 0xFFF


def _fat12_set(fat: bytearray, n: int, val: int):
    o = n * 3 // 2
    if n & 1:
        fat[o] = (fat[o] & 0x0F) | ((val << 4) & 0xF0)
        fat[o + 1] = (val >> 4) & 0xFF
    else:
        fat[o] = val & 0xFF
        fat[o + 1] = (fat[o + 1] & 0xF0) | ((val >> 8) & 0x0F)


def _dir_entries(buf: bytes):
    out = []
    for i in range(0, len(buf), 32):
        e = buf[i:i + 32]
        if e[0] == 0:
            break
        if e[0] == 0xE5 or e[11] == 0x0F:
            continue
        name = e[:8].decode("latin1").strip()
        ext = e[8:11].decode("latin1").strip()
        out.append(dict(name=name + ("." + ext if ext else ""), attr=e[11],
                        cluster=struct.unpack_from("<H", e, 26)[0], size=struct.unpack_from("<I", e, 28)[0]))
    return out


def _chain(img: bytes, first: int) -> list[int]:
    fat = img[SECTOR:SECTOR * (1 + FAT_SECTORS)]
    out, c = [], first
    while 2 <= c < 0xFF0 and len(out) < 5000:
        out.append(c)
        c = _fat12_get(fat, c)
    return out


def _cluster_addr(c: int) -> int:
    return DATA_ADDR + (c - 2) * SECTOR


def file_runs(img: bytes, cluster: int, size: int) -> list[tuple[int, int]]:
    """Flash (address, length) runs that hold a file's bytes."""
    runs, left = [], size
    for c in _chain(img, cluster):
        n = min(SECTOR, left)
        if n <= 0:
            break
        a = _cluster_addr(c)
        if runs and runs[-1][0] + runs[-1][1] == a:
            runs[-1] = (runs[-1][0], runs[-1][1] + n)
        else:
            runs.append((a, n))
        left -= n
    if left > 0:
        raise TapeError("file is shorter on flash than its directory entry says (broken FAT)")
    return runs


def parse_layout(img: bytes) -> dict:
    if len(img) != SIZE:
        raise TapeError(f"a tape dump must be exactly 2 MiB (2,097,152 bytes); this file is {len(img):,} bytes")
    if img[0x1FE:0x200] != b"\x55\xaa" or img[3:11] != b"MSDOS5.0":
        raise TapeError("this doesn't look like a Mini Verse tape dump (no FAT12 boot sector)")
    root = _dir_entries(img[SECTOR * (1 + FAT_SECTORS):DATA_ADDR])
    files = {}
    for e in root:
        if e["attr"] & 0x10 and e["name"] not in (".", ".."):
            for e2 in _dir_entries(img[_cluster_addr(e["cluster"]):_cluster_addr(e["cluster"]) + SECTOR]):
                if e2["name"] not in (".", ".."):
                    files[e["name"] + "/" + e2["name"]] = e2
        elif not e["attr"] & 0x18:
            files[e["name"]] = e
    if "01/00.MP3" not in files or "RES.BIN" not in files:
        raise TapeError("tape is missing 01/00.MP3 or RES.BIN")
    out = dict(total_sectors=struct.unpack_from("<H", img, 0x13)[0], serial=img[0x27:0x2B].hex())
    for k, name in (("mp3", "01/00.MP3"), ("res", "RES.BIN")):
        e = files[name]
        out[k] = dict(cluster=e["cluster"], size=e["size"], runs=file_runs(img, e["cluster"], e["size"]))
    return out


def read_file(img: bytes, ks: Keystore, runs) -> tuple[bytes, np.ndarray]:
    """Decrypt a file; also return the per-byte key confidence."""
    a = np.frombuffer(img, dtype=np.uint8)
    parts, confs = [], []
    for s, n in runs:
        parts.append(a[s:s + n] ^ ks.key[s:s + n])
        confs.append(ks.conf[s:s + n])
    return np.concatenate(parts).tobytes(), np.concatenate(confs)


# ----------------------------------------------------------------------------------------- ANIM --------
def parse_anim(res: bytes) -> dict:
    if res[:4] != b"ANIM":
        raise TapeError("RES.BIN does not start with 'ANIM' (wrong key or not a Mini Verse tape)")
    f04, n, plen, f10, f14, title, f1c = struct.unpack_from("<IIIIIII", res, 4)
    if not 0 < n < 5000:
        raise TapeError(f"implausible frame count {n}")
    tag = res[0x20:0x28].rstrip(b"\0").decode("ascii", "replace")
    _, track, fps = struct.unpack_from("<III", res, 0x28)
    hl = ANIM_FIXED + 8 * n
    table = [struct.unpack_from("<II", res, ANIM_FIXED + 8 * i) for i in range(n)]
    return dict(frames=n, tag=tag, title=title, fps=fps or FPS, header_len=hl, table=table)


def build_anim(frames: list[bytes], title: int, fps: int = FPS) -> bytes:
    n = len(frames)
    tag = f"T1-{title:03d}".encode()[:8].ljust(8, b"\0")
    head = b"ANIM" + struct.pack("<IIIIIII", 2, n, sum(map(len, frames)), 1, 4, title, 6) + tag
    head += struct.pack("<III", 0, n, fps)
    off, table = 0, b""
    for f in frames:
        table += struct.pack("<II", off, len(f))
        off += len(f)
    return head + table + b"".join(frames)


def build_anim_safe(frames: list[bytes], title: int, res_addr: int, conf, mode: str = "gap", fps: int = FPS):
    """Like build_anim, but no frame lands on an unconfirmed key byte; filler bytes take those spots instead.
    mode "gap":  frames placed with unused bytes between them (frame table offsets skip the filler)
    mode "tail": filler appended to the previous frame after its end marker, finishing with another FFD9
    mode "com":  filler inside the frame as a JPEG comment segment right after its start marker
    Returns (res_bytes, filler_bytes)."""
    n = len(frames)
    hl = ANIM_FIXED + 8 * n
    P = res_addr + hl
    ok = (np.asarray(conf) >= 3)

    def clear(a, b):                           # payload-relative [a, b) all confirmed?
        return b <= a or bool(ok[P + a:P + b].all())

    def next_bad(a, b):                        # last unconfirmed position in [a, b), payload-relative
        bad = np.where(~ok[P + a:P + b])[0]
        return a + int(bad[-1])

    if not clear(-hl, 0):
        raise TapeError("RES.BIN header lands on unconfirmed key bytes")
    out = []                                   # final per-frame bytes
    offs = []
    cur = 0
    filler = 0
    for i, f in enumerate(frames):
        if mode == "com":
            s, body = cur, f
            k = 0
            while True:
                body = f if k == 0 else f[:2] + b"\xff\xfe" + struct.pack(">H", k + 2) + b"\0" * k + f[2:]
                if clear(s, s + len(body)):
                    break
                if k == 0:
                    k = 1
                # region that must be clear: SOI+COM header [s, s+6) and the rest after the filler
                if not clear(s, s + 6):
                    raise TapeError(f"frame {i}: comment header lands on an unconfirmed byte")
                tail_start = s + 6 + k
                if clear(tail_start, s + len(body)):
                    break
                k = next_bad(tail_start, s + len(body)) - (s + 6) + 1
                if k > 4000:
                    raise TapeError(f"frame {i}: too much filler needed")
            if len(body) > MAX_FRAME:
                raise TapeError(f"frame {i} is too big after adding filler")
            filler += len(body) - len(f)
            offs.append(s); out.append(body); cur = s + len(body)
            continue
        s = cur
        while not clear(s, s + len(f)) or (mode == "tail" and s > cur and (s - cur < 2 or not clear(s - 2, s))):
            if not clear(s, s + len(f)):
                s = next_bad(s, s + len(f)) + 1
            else:
                s += 1
            if mode == "tail" and s > cur and s - cur < 2:
                s = cur + 2
        if s > cur:
            if mode == "tail":
                if i == 0:
                    raise TapeError("first frame would need filler before it")
                pad = s - cur
                out[-1] = out[-1] + b"\0" * (pad - 2) + b"\xff\xd9"
                if len(out[-1]) > MAX_FRAME:
                    raise TapeError(f"frame {i - 1} is too big after adding filler (prev {len(out[-1]) - pad - 2}, gap {r0 - cur}, spot {r1 - r0 + 1})")
            filler += s - cur
        offs.append(s if mode == "gap" else (offs[-1] + len(out[-1]) if out else 0))
        out.append(f)
        cur = s + len(f)
    tag = f"T1-{title:03d}".encode()[:8].ljust(8, b"\0")
    if mode == "gap":
        payload = bytearray(cur)
        for o, f in zip(offs, out):
            payload[o:o + len(f)] = f
        plen = cur
    else:
        payload = b"".join(out)
        offs = []
        o = 0
        for f in out:
            offs.append(o); o += len(f)
        plen = len(payload)
    head = b"ANIM" + struct.pack("<IIIIIII", 2, n, plen, 1, 4, title, 6) + tag + struct.pack("<III", 0, n, fps)
    table = b"".join(struct.pack("<II", o, len(f)) for o, f in zip(offs, out))
    return head + table + bytes(payload), filler


def build_anim_shaped(srcs, enc, q0: int, title: int, res_addr: int, conf, mode: str = "tail",
                      qmin: int = 30, fps: int = FPS, progress=None, merge: int = 1200, qfloor: int = 8):
    """Frames stay back to back (the TV reads them by size, not by the offset table), but every
    unconfirmed key byte ends up in filler the JPEG decoder skips:
      mode "tail": zeros after a frame's end marker, then a second FFD9
      mode "seg":  a COM segment placed right after the JFIF APP0 header of the next frame
    A frame that would run into an unconfirmed spot is re-encoded a bit smaller so it ends just before it.
    srcs: per-frame sources; enc(src, q) -> JPEG bytes. Returns (res, stats)."""
    n = len(srcs)
    hl = ANIM_FIXED + 8 * n
    P = res_addr + hl
    okb = np.asarray(conf) >= 3
    lim = len(okb) - P

    def first_bad(a, b):
        b = min(b, lim)
        if b <= a:
            return None
        idx = np.flatnonzero(~okb[P + a:P + b])
        return a + int(idx[0]) if len(idx) else None

    def run_end(r):                       # last bad byte of the spot starting at r (spots closer than `merge` join)
        x = r
        while True:
            idx = np.flatnonzero(~okb[P + x + 1:P + x + 1 + merge])
            if not len(idx):
                return x
            x = x + 1 + int(idx[-1])

    if not okb[res_addr:P].all():
        raise TapeError("RES.BIN header lands on unconfirmed key bytes")
    HDR = 20                              # SOI + APP0(JFIF) bytes kept before a COM filler
    out, starts = [], []
    cur, cover = 0, 0                     # seg mode: next frame's COM must cover payload bytes < cover
    filler = shrunk = 0
    lowq = []
    cache = {}

    def jpg(i, q):
        k = (i, q)
        if k not in cache:
            cache[k] = enc(srcs[i], q)
        return cache[k]

    def body_of(f, k):
        if k <= 0:
            return f
        return f[:HDR] + b"\xff\xfe" + struct.pack(">H", k + 2) + b"\0" * k + f[HDR:]

    for i in range(n):
        q = q0
        while True:
            f = jpg(i, q)
            k = 0
            if mode == "seg" and cover > cur:
                k = max(cover - (cur + HDR + 4), 1)
            body = body_of(f, k)
            end = cur + len(body)
            if k:
                r0 = first_bad(cur, cur + HDR + 4)
                if r0 is not None:
                    raise TapeError(f"frame {i}: its header would land on an unconfirmed byte")
                r0 = first_bad(cur + HDR + 4 + k, end)
            else:
                r0 = first_bad(cur, end)
            if r0 is None and len(body) <= MAX_FRAME:
                break
            if r0 is None:                                # only too big (seg filler): go smaller
                if q <= qmin:
                    raise TapeError(f"frame {i} can't fit its filler")
                q = max(qmin, q - 4)
                shrunk += 1
                continue
            # shrink this frame so it ends before the spot (seg: leave room for the next frame's header)
            target = r0 - (HDR + 4 if mode == "seg" else 0)
            q2 = q - 3
            while q2 >= qfloor and cur + len(body_of(jpg(i, q2), k)) > target:
                q2 -= 3 if q2 > qmin else 2
            fits_q2 = q2 >= qfloor and cur + len(body_of(jpg(i, q2), k)) <= target
            r1 = run_end(r0)
            if mode == "tail":
                fallback_ok = bool(out) and len(out[-1]) + (r1 + 3 - cur) <= MAX_FRAME
            else:
                fallback_ok = r0 >= cur + HDR + 4 and len(body_of(jpg(i, q), max(r1 + 1 - (cur + HDR + 4), 1))) <= MAX_FRAME
            if fits_q2 and (q2 >= qmin or not fallback_ok):
                body = body_of(jpg(i, q2), k)
                end = cur + len(body)
                shrunk += 1
                lowq.append((i, q2))
                if mode == "tail":
                    pad = r1 + 1 - end
                    body = body + b"\0" * pad + b"\xff\xd9"
                    filler += pad + 2
                    end = r1 + 3
                    if len(body) > MAX_FRAME:
                        raise TapeError(f"frame {i} is too big after adding filler")
                else:
                    cover = r1 + 1
                break
            # pad over the spot instead (previous frame's tail, or this frame's comment segment)
            if mode == "tail":
                if not out:
                    raise TapeError("first frame lands on an unconfirmed spot")
                pad = r1 + 1 - cur
                out[-1] = out[-1] + b"\0" * pad + b"\xff\xd9"
                filler += pad + 2
                if len(out[-1]) > MAX_FRAME:
                    raise TapeError(f"frame {i - 1} is too big after adding filler (prev {len(out[-1]) - pad - 2}, gap {r0 - cur}, spot {r1 - r0 + 1})")
                cur = r1 + 3
            else:
                if r0 < cur + HDR + 4:
                    raise TapeError(f"frame {i}: unconfirmed spot right at its start")
                cover = max(cover, r1 + 1)
            q = q0
        if k:
            filler += k + 4
        starts.append(cur)
        out.append(body)
        cur = end
        if progress:
            progress((i + 1) / n)
    payload = b"".join(out)
    tag = f"T1-{title:03d}".encode()[:8].ljust(8, b"\0")
    head = b"ANIM" + struct.pack("<IIIIIII", 2, n, len(payload), 1, 4, title, 6) + tag + struct.pack("<III", 0, n, fps)
    table, o = b"", 0
    for b in out:
        table += struct.pack("<II", o, len(b))
        o += len(b)
    return head + table + payload, dict(filler=filler, shrunk=shrunk, max_frame=max(map(len, out)),
                                        lowest_q=min((q for _, q in lowq), default=q0), very_low=[i for i, q in lowq if q < qmin])


# ----------------------------------------------------------------------------------------- JPEG check --
def jpeg_scan_ok(jp: bytes) -> bool:
    """Strict check of a 3-component baseline JPEG: every block of the scan must Huffman-decode exactly.
    Filler after the first end marker (our 'tail' layout) is ignored, like the TV's decoder does."""
    e = jp.find(b"\xff\xd9")
    if 0 <= e < len(jp) - 2:
        jp = jp[:e + 2]
    try:
        return _scan(jp)
    except Exception:
        return False


def _scan(jp: bytes) -> bool:
    if jp[:2] != b"\xff\xd8" or jp[-2:] != b"\xff\xd9":
        return False
    i, dht, comps, sos, w, h, samp = 2, {}, None, None, 0, 0, None
    while i + 4 <= len(jp):
        if jp[i] != 0xFF:
            return False
        m = jp[i + 1]
        L = int.from_bytes(jp[i + 2:i + 4], "big")
        seg = jp[i + 4:i + 2 + L]
        if m == 0xC0:
            h, w = int.from_bytes(seg[1:3], "big"), int.from_bytes(seg[3:5], "big")
            samp = [seg[7 + 3 * k] for k in range(seg[5])]
            if any(s != 0x11 for s in samp):
                return False          # only 4:4:4 is used on these tapes
        elif m == 0xC4:
            j = 0
            while j < len(seg):
                tc = seg[j]
                counts = list(seg[j + 1:j + 17])
                syms = list(seg[j + 17:j + 17 + sum(counts)])
                dht[(tc >> 4, tc & 15)] = _huff(counts, syms)
                j += 17 + sum(counts)
        elif m == 0xDA:
            ns = seg[0]
            comps = [(seg[1 + 2 * k + 1] >> 4, seg[1 + 2 * k + 1] & 15) for k in range(ns)]
            sos = i + 2 + L
            break
        i += 2 + L
    if sos is None or not samp or not comps:
        return False
    nblk = ((w + 7) // 8) * ((h + 7) // 8) * len(comps)
    data = jp[sos:-2]
    bits = _Bits(data)
    for b in range(nblk):
        dc_t, ac_t = comps[b % len(comps)]
        s = _decode(bits, dht[(0, dc_t)])
        if s is None or s > 11 or not bits.skip(s):
            return False
        k = 1
        while k < 64:
            rs = _decode(bits, dht[(1, ac_t)])
            if rs is None:
                return False
            r, s = rs >> 4, rs & 15
            if s == 0:
                if r == 15:
                    k += 16
                    continue
                break
            k += r
            if k > 63 or not bits.skip(s):
                return False
            k += 1
    return bits.only_padding_left()


def _huff(counts, syms):
    code, k, tab = 0, 0, {}
    for l in range(1, 17):
        for _ in range(counts[l - 1]):
            tab[(l, code)] = syms[k]
            k += 1
            code += 1
        code <<= 1
    return tab


class _Bits:
    def __init__(self, data: bytes):
        out, i = bytearray(), 0
        while i < len(data):
            b = data[i]
            if b == 0xFF:
                nxt = data[i + 1] if i + 1 < len(data) else None
                if nxt == 0x00:
                    out.append(0xFF)
                    i += 2
                    continue
                raise ValueError("marker inside scan")
            out.append(b)
            i += 1
        self.v = int.from_bytes(bytes(out), "big") if out else 0
        self.n = len(out) * 8
        self.p = 0

    def bit(self):
        if self.p >= self.n:
            return None
        b = (self.v >> (self.n - 1 - self.p)) & 1
        self.p += 1
        return b

    def skip(self, k):
        self.p += k
        return self.p <= self.n

    def only_padding_left(self):
        left = self.n - self.p
        return 0 <= left < 8 and (self.v & ((1 << left) - 1)) == (1 << left) - 1


def _decode(bits: _Bits, tab):
    code = 0
    for l in range(1, 17):
        b = bits.bit()
        if b is None:
            return None
        code = (code << 1) | b
        if (l, code) in tab:
            return tab[(l, code)]
    return None


# ----------------------------------------------------------------------------------------- decode ------
@dataclass
class Decoded:
    tag: str
    title: int
    fps: int
    mp3: bytes
    frames: list = field(default_factory=list)       # raw JPEG bytes (stored orientation)
    frame_ok: list = field(default_factory=list)     # strict scan passed
    frame_conf: list = field(default_factory=list)   # weakest key confidence among the frame's bytes
    mp3_conf: int = 3
    layout: dict = field(default_factory=dict)

    @property
    def duration(self):
        return max(len(self.frames) / float(playback_fps(self.fps)), mp3_frames(self.mp3) * 0.036)


def decode_dump(img: bytes, ks: Keystore, check=True, progress=None) -> Decoded:
    lay = parse_layout(img)
    mp3, mconf = read_file(img, ks, lay["mp3"]["runs"])
    res, rconf = read_file(img, ks, lay["res"]["runs"])
    a = parse_anim(res)
    d = Decoded(tag=a["tag"], title=a["title"], fps=a["fps"], mp3=mp3, layout=lay, mp3_conf=int(mconf.min()) if len(mconf) else 3)
    n = len(a["table"])
    for i, (o, z) in enumerate(a["table"]):
        s = a["header_len"] + o
        jp = res[s:s + z]
        d.frames.append(jp)
        d.frame_conf.append(int(rconf[s:s + z].min()) if z else 0)
        d.frame_ok.append(jpeg_scan_ok(jp) if check else True)
        if progress and i % 8 == 0:
            progress(i / n)
    return d


# ----------------------------------------------------------------------------------------- build -------
def mp3_kbps(mp3: bytes) -> int:
    # Recognize our MPEG-2 streams, keeping the factory default for damaged dumps.
    return 24 if mp3.startswith(MP3_HEADERS[24][:3], len(ID3_TAG)) else 48


def mp3_frames(mp3: bytes) -> int:
    return max(0, len(mp3) - len(ID3_TAG)) // MP3_FRAME_BYTES[mp3_kbps(mp3)]


def clusters(n: int) -> int:
    return (n + SECTOR - 1) // SECTOR


def capacity_bytes(ks: "Keystore | None" = None) -> int:
    """Bytes available for 00.MP3 + RES.BIN together (cluster-rounded), minus clusters that get skipped."""
    if LAYOUT == "compact":
        return (MAX_SECTORS - DATA_SECTOR - 1) * SECTOR
    # audio sits before the bad zone, video after it; this is the video part plus a typical 30 s MP3
    return (MAX_SECTORS * SECTOR - RES_FLOOR) + 180_000


# Scrambling that varies from tape to tape (found from 4,986 factory frames, matches RetroVisionMini's notes):
#  - every 128 KB, 0x1C000-0x1CFFF ("odd 64 KB block, offset 0xC000"): guarded with filler
#  - 0xB0000-0xE0FFF ("class 6"): bytes in every 1 KB vary, so RES.BIN is placed after it
ZONE_AT, ZONE_PERIOD, ZONE_LO, ZONE_HI = 0x1C000, 0x20000, 0x100, 0x1100
BAD_LO, BAD_HI = 0xB0000, 0xE1000
RES_FLOOR = 0xE1A00                    # RES.BIN starts here (first clean spot for its frame table after the bad zone; (the TV finds it through its directory entry)
SAFE_MODE = "tail"  # how frames dodge unconfirmed key bytes: tail / seg (back-to-back frames), gap (TV ignores it), None
DEFAULT_TITLE = 21   # factory titles are 0-32; T1-021 is the longest factory tape (34.9 s). 900 made the TV stop early.
MAX_SECONDS = 35.0    # longest factory tape is 34.9 s (349 frames)
# Leave room for the ID3 tag, encoder delay, final padding and sector alignment.
FULL_AUDIO_SECONDS = 116
LONG_MAX_SECONDS = 232
FPS_CHOICES = tuple(range(10, 1, -1))
# The TV's frame list holds exactly 512 entries: 512 frames played (test Q); 513, 569, 570 and 600 cut out
# immediately (tests R, S, T, L).
MAX_FRAMES = 512


def audio_kbps(seconds: float) -> int:
    return 48 if seconds <= FULL_AUDIO_SECONDS + 1e-9 else 24


def playback_fps(fps: int) -> Fraction:
    """Frames per audio second. Keep the original integer in the ANIM header."""
    # Model the TV timer as an integer number of centiseconds per frame.
    # Preserve unknown high rates when opening nonstandard dumps.
    return Fraction(100, 100 // fps) if 1 <= fps <= 100 else Fraction(fps or FPS)


def frame_limit(fps: int) -> int:
    """At low frame rates the audio budget runs out before the frame table."""
    return min(MAX_FRAMES, int(LONG_MAX_SECONDS * playback_fps(fps)))


def frame_count(seconds: float, fps: int) -> int:
    # Round half up, like Math.round in the trim UI.
    return max(1, int(seconds * float(playback_fps(fps)) + 0.5))


def plan_repeat(clip: float, repeat, fps_choice) -> tuple[int, int, int]:
    """(repeats, fps, frames per pass) for a clip played `repeat` times ("max" = as many as fit).
    Auto frame rate is chosen for the total length; with "max" it keeps the clip's own auto rate."""
    if repeat == "max":
        fps = auto_fps(clip) if fps_choice == "auto" else int(fps_choice)
        per = frame_count(clip, fps)
        return max(1, frame_limit(fps) // per), fps, per
    n = max(1, int(repeat))
    fps = auto_fps(clip, n) if fps_choice == "auto" else int(fps_choice)
    return n, fps, frame_count(clip, fps)


def auto_fps(seconds: float, repeat: int = 1) -> int:
    """Fastest header whose whole, individually rounded passes fit."""
    for fps in FPS_CHOICES:
        rate = float(playback_fps(fps))
        limit = frame_limit(fps)
        if seconds * repeat <= limit / rate + 1e-9 and frame_count(seconds, fps) * repeat <= limit:
            return fps
    return FPS_CHOICES[-1]


_BAD = None


def bad_clusters(ks: "Keystore") -> set:
    """Clusters holding any key byte that isn't confirmed.
    NOTE: the TV ignores the FAT chain and reads each file as one solid run, so skipping these breaks playback.
    Kept only for analysis; build_image never skips by default."""
    global _BAD
    if _BAD is None:
        c = ks.conf
        _BAD = {cl for cl in range(3, MAX_SECTORS - DATA_SECTOR + 2)
                if c[_cluster_addr(cl):_cluster_addr(cl) + SECTOR].min() < 3}
    return _BAD


LAYOUT = "safe"        # "safe" (hardware-tested test G layout) or "compact" (factory-style); set by the encoder


def res_cluster(mp3_len: int) -> int:
    """First cluster of RES.BIN: right after the MP3 (compact), or never before RES_FLOOR (safe)."""
    if LAYOUT == "compact":
        return 3 + clusters(mp3_len)
    floor = (RES_FLOOR - DATA_ADDR) // SECTOR + 2
    return max(3 + clusters(mp3_len), floor)


def res_addr_for(mp3_len: int) -> int:
    return _cluster_addr(res_cluster(mp3_len))


def allocate(sizes: list[int], ks: "Keystore | None") -> tuple[list[list[int]], int]:
    """Give each file a cluster chain starting at cluster 3, skipping uncertain clusters. Returns (chains, last cluster)."""
    bad = bad_clusters(ks) if ks is not None else set()
    chains, c = [], 3
    for k, n in enumerate(sizes):
        if k == 1:                                   # RES.BIN: past the bad zone
            c = max(c, res_cluster(sizes[0]))
        ch = []
        for _ in range(clusters(n)):
            while c in bad:
                c += 1
            ch.append(c)
            c += 1
        chains.append(ch)
    return chains, c - 1


def fits_safe(mp3_len: int, jpegs: list[bytes], ks: "Keystore | None") -> bool:
    """Does it fit once frames are moved off unconfirmed key bytes (SAFE_MODE)?"""
    if ks is None or not SAFE_MODE:
        return fits(mp3_len, ANIM_FIXED + 8 * len(jpegs) + sum(map(len, jpegs)))
    try:
        res, _ = build_anim_safe(jpegs, DEFAULT_TITLE, res_addr_for(mp3_len), ks.conf, SAFE_MODE)
    except TapeError:
        return False
    return fits(mp3_len, len(res))


def fits(mp3_len: int, res_len: int, ks: "Keystore | None" = None) -> bool:
    if LAYOUT == "safe" and DATA_ADDR + SECTOR + clusters(mp3_len) * SECTOR > BAD_LO:   # audio before the bad zone
        return False
    _, last = allocate([mp3_len, res_len], ks)
    return DATA_SECTOR + last - 1 <= MAX_SECTORS


def _dirent(name: bytes, attr: int, cluster: int, size: int) -> bytes:
    return name.ljust(11, b" ") + bytes([attr]) + b"\0" * 14 + struct.pack("<HI", cluster, size)


def build_plain(mp3: bytes, res: bytes, serial: bytes | None = None, ks: "Keystore | None" = None) -> tuple[bytearray, dict]:
    (ch_mp3, ch_res), last = allocate([len(mp3), len(res)], ks)
    tot = DATA_SECTOR + last - 1
    if tot > MAX_SECTORS:
        raise TapeError("content is too big for a tape")
    img = bytearray(b"\xff" * SIZE)
    img[:SECTOR * tot] = b"\0" * (SECTOR * tot)
    # boot sector (same as factory tapes: MS-DOS 5.0 BPB, jump to self, no boot code)
    bs = bytearray(SECTOR)
    bs[0:3] = b"\xeb\xfe\x90"
    bs[3:11] = b"MSDOS5.0"
    struct.pack_into("<HBHBHHBHHHI", bs, 11, SECTOR, 1, 1, 1, ROOT_ENTRIES, tot, 0xF8, FAT_SECTORS, 0xFF, 0, 0)
    struct.pack_into("<I", bs, 0x20, 0)
    bs[0x24] = 0x80
    bs[0x26] = 0x29
    bs[0x27:0x2B] = serial or os.urandom(4)
    bs[0x2B:0x36] = b"NO NAME    "
    bs[0x36:0x3E] = b"FAT12   "
    bs[0x1FE:0x200] = b"\x55\xaa"
    img[0:SECTOR] = bs
    # FAT (skipped clusters stay free = 0)
    fat = bytearray(FAT_SECTORS * SECTOR)
    _fat12_set(fat, 0, 0xFF8)
    _fat12_set(fat, 1, 0xFFF)
    _fat12_set(fat, 2, 0xFFF)                         # /01 directory
    for ch in (ch_mp3, ch_res):
        for k, c in enumerate(ch):
            _fat12_set(fat, c, ch[k + 1] if k + 1 < len(ch) else 0xFFF)
    img[SECTOR:SECTOR * (1 + FAT_SECTORS)] = fat
    # root directory and /01
    root = SECTOR * (1 + FAT_SECTORS)
    img[root:root + 32] = _dirent(b"01", 0x10, 2, 0)
    img[root + 32:root + 64] = _dirent(b"RES     BIN", 0x20, ch_res[0], len(res))
    d01 = DATA_ADDR
    img[d01:d01 + 32] = _dirent(b".", 0x10, 2, 0)
    img[d01 + 32:d01 + 64] = _dirent(b"..", 0x10, 2, 0)          # factory quirk: '..' points to cluster 2
    img[d01 + 64:d01 + 96] = _dirent(b"00      MP3", 0x20, ch_mp3[0], len(mp3))
    # file data, cluster by cluster (slack stays 0x00)
    lay = dict(total_sectors=tot)
    for key, data, ch in (("mp3", mp3, ch_mp3), ("res", res, ch_res)):
        runs = []
        for k, c in enumerate(ch):
            part = data[k * SECTOR:(k + 1) * SECTOR]
            a = _cluster_addr(c)
            img[a:a + len(part)] = part
            if runs and runs[-1][0] + runs[-1][1] == a:
                runs[-1] = (runs[-1][0], runs[-1][1] + len(part))
            else:
                runs.append((a, len(part)))
        lay[key] = dict(runs=runs, chain=ch)
    lay["skipped_clusters"] = (last - 2) - len(ch_mp3) - len(ch_res)
    img[TRAILER_ADDR:TRAILER_ADDR + len(TRAILER)] = TRAILER
    return img, lay


def encrypt(plain: bytearray, lay: dict, ks: Keystore) -> bytes:
    out = np.frombuffer(bytes(plain), dtype=np.uint8).copy()
    for k in ("mp3", "res"):
        for s, n in lay[k]["runs"]:
            out[s:s + n] ^= ks.key[s:s + n]
    return out.tobytes()


MAX_FRAME = 11666     # largest frame seen on a factory tape


_TAIL_MAPS = {}


def _tail_maps(conf, P):
    """Per payload position: prefix count of bad bytes, next bad byte, end of the bad run."""
    key = (id(conf), P)
    if key not in _TAIL_MAPS:
        bad = (np.asarray(conf)[P:] < 3)
        cum = np.concatenate([[0], np.cumsum(bad, dtype=np.int64)])
        N = len(bad)
        nxt = np.full(N + 1, N, dtype=np.int64)
        pos = np.flatnonzero(bad)
        if len(pos):
            idx = np.searchsorted(pos, np.arange(N))
            nxt[:N] = np.where(idx < len(pos), pos[np.minimum(idx, len(pos) - 1)], N)
        rend = np.full(N + 1, -1, dtype=np.int64)       # for a bad position: last bad byte of its run
        if len(pos):
            brk = np.flatnonzero(np.diff(pos) != 1)
            starts = np.concatenate([[0], brk + 1]); ends = np.concatenate([brk, [len(pos) - 1]])
            for s, e in zip(starts, ends):
                rend[pos[s]:pos[e] + 1] = pos[e]
        _TAIL_MAPS.clear()
        _TAIL_MAPS[key] = (cum, nxt, rend, N)
    return _TAIL_MAPS[key]


def build_anim_tail(srcs, enc, q0: int, title: int, res_addr: int, conf, qmin: int = 30, fps: int = FPS,
                    beam: int = 600, cache: dict | None = None):
    """Back-to-back frames (the TV reads them by size). Every unconfirmed key byte ends up in filler after a
    frame's JPEG end marker (zeros, then a second FFD9). A beam search picks each frame's quality and where the
    filler goes, keeping quality high and filler small, with every frame <= MAX_FRAME."""
    n = len(srcs)
    hl = ANIM_FIXED + 8 * n
    P = res_addr + hl
    okb = np.asarray(conf) >= 3
    if not okb[res_addr:P].all():
        raise TapeError("RES.BIN header lands on unconfirmed key bytes")
    cum, nxt, rend, N = _tail_maps(conf, P)
    cache = {} if cache is None else cache
    levels = sorted({q0, *range(q0, qmin - 1, -5), *[q for q in (24, 18, 12, 8) if q < min(q0, qmin)]}, reverse=True)

    def jp(i, q):
        k = (id(srcs[i]), q)
        if k not in cache:
            cache[k] = enc(srcs[i], q)
        return cache[k]

    def clean(a, b):
        return b <= N and cum[b] == cum[a]

    def pen(q):
        return (q0 - q) if q >= qmin else 60 + (qmin - q) * 6

    states = {0: (0.0, None)}                       # cur -> (score, backpointer)
    for i in range(n):
        new = {}
        for cur, (sc, bp) in states.items():
            for q in levels:
                l = len(jp(i, q))
                end = cur + l
                if l > MAX_FRAME or not clean(cur, end):
                    continue
                s1 = sc + pen(q)
                r0 = int(nxt[end]) if end < N else N
                # plain: next frame starts right after (only useful if there's clean room after)
                if r0 > end:
                    if end not in new or new[end][0] > s1:
                        new[end] = (s1, (cur, bp, q, 0))
                # filler across the next one or more bad runs, ending in FFD9 on clean bytes
                if r0 < N:
                    x = r0
                    for _ in range(400):
                        r1 = int(rend[x])
                        p = r1 + 3                       # next frame start
                        tot = p - cur
                        if tot > MAX_FRAME or p > N:
                            break
                        if clean(r1 + 1, p):
                            s2 = s1 + 0.002 * (p - end)
                            if p not in new or new[p][0] > s2:
                                new[p] = (s2, (cur, bp, q, p - end))
                        x = int(nxt[r1 + 1]) if r1 + 1 < N else N
                        if x >= N:
                            break
        if not new:
            raise TapeError(f"frame {i}: no way to place it around the unconfirmed spots")
        states = dict(sorted(new.items(), key=lambda kv: kv[1][0])[:beam])
    best = min(states.items(), key=lambda kv: kv[1][0])
    # rebuild choices
    picks = []
    bp = best[1][1]
    while bp is not None:
        cur, prev, q, pad = bp
        picks.append((q, pad))
        bp = prev
    picks.reverse()
    out, filler, low = [], 0, []
    for i, (q, pad) in enumerate(picks):
        f = jp(i, q)
        if pad:
            f = f + b"\0" * (pad - 2) + b"\xff\xd9"
            filler += pad
        if q < qmin:
            low.append(i)
        out.append(f)
    payload = b"".join(out)
    tag = f"T1-{title:03d}".encode()[:8].ljust(8, b"\0")
    head = b"ANIM" + struct.pack("<IIIIIII", 2, n, len(payload), 1, 4, title, 6) + tag + struct.pack("<III", 0, n, fps)
    table, o = b"", 0
    for f in out:
        table += struct.pack("<II", o, len(f))
        o += len(f)
    qs_used = [q for q, _ in picks]
    return head + table + payload, dict(filler=filler, max_frame=max(map(len, out)), very_low=low,
                                        lowest_q=min(qs_used), avg_q=round(sum(qs_used) / n, 1),
                                        reduced=sum(1 for q in qs_used if q < q0))


_ENC_CACHE = {"srcs": None, "cache": {}}


def _shaped(mp3_len, srcs, q0, title, ks, mode, fps=FPS):
    from . import media                       # lazy: media imports this module
    if mode == "tail":
        if _ENC_CACHE["srcs"] is not srcs:     # one cache per frame list (kept alive so ids stay valid)
            _ENC_CACHE["srcs"], _ENC_CACHE["cache"] = srcs, {}
        return build_anim_tail(srcs, media.jpeg_frame, q0, title, res_addr_for(mp3_len), ks.conf,
                               cache=_ENC_CACHE["cache"], fps=fps, qmin=min(30, q0))
    return build_anim_shaped(srcs, media.jpeg_frame, q0, title, res_addr_for(mp3_len), ks.conf, mode, fps=fps)


def fits_shaped(mp3_len: int, srcs, q0: int, ks: "Keystore", mode: str = None, fps: int = FPS) -> bool:
    """Fits on the tape, and at most ~2% of frames had to be squeezed to low quality around unconfirmed spots."""
    try:
        res, st = _shaped(mp3_len, srcs, q0, DEFAULT_TITLE, ks, mode or SAFE_MODE, fps)
    except TapeError:
        return False
    return fits(mp3_len, len(res))


def build_image(mp3: bytes, frames: list[bytes], title: int, ks: Keystore, serial: bytes | None = None,
                avoid_uncertain: bool = False, safe_mode: str | None = SAFE_MODE,
                srcs=None, q0: int = 90, fps: int = FPS) -> tuple[bytes, dict]:
    """frames: JPEGs. For tail/seg modes, srcs (PIL images) let frames be re-encoded smaller where needed;
    without srcs the JPEGs are decoded and used as sources."""
    big = [i for i, f in enumerate(frames) if len(f) > MAX_FRAME]
    if big:
        raise TapeError(f"{len(big)} frame(s) are bigger than any factory frame ({MAX_FRAME} bytes); the TV would stop on them.")
    rate = float(playback_fps(fps))
    if mp3_frames(mp3) * 0.036 < len(frames) / rate:
        raise TapeError("The audio is shorter than the video; the TV expects audio to last at least as long.")
    limit = frame_limit(fps)
    if len(frames) > limit:
        raise TapeError(f"At {fps} fps a tape holds {limit} frames ({limit / rate:.2f} s). "
                        f"This clip has {len(frames)}. Shorten it or repeat it fewer times.")
    filler, shape = 0, {}
    if safe_mode in ("tail", "seg"):
        if srcs is None:
            import io
            from PIL import Image
            # stored frames are rotated; turn them back upright (the encoder rotates again when saving)
            srcs = [Image.open(io.BytesIO(f)).convert("RGB").transpose(Image.Transpose.ROTATE_90) for f in frames]
        res, shape = _shaped(len(mp3), srcs, q0, title, ks, safe_mode, fps)
        filler = shape["filler"]
    elif safe_mode == "gap":
        res_addr = res_addr_for(len(mp3))
        res, filler = build_anim_safe(frames, title, res_addr, ks.conf, safe_mode, fps=fps)
    else:
        res = build_anim(frames, title, fps)
    plain, lay = build_plain(mp3, res, serial, ks if avoid_uncertain else None)
    lay["filler_bytes"] = filler
    img = encrypt(plain, lay, ks)
    # risk report: frames / audio bytes that still sit on unconfirmed keys
    pos = np.concatenate([np.arange(s, s + n) for s, n in lay["res"]["runs"]])
    info = parse_anim(res)
    hl = info["header_len"]
    risky = []
    for i, (o, sz) in enumerate(info["table"]):
        st = res[hl + o:hl + o + sz]
        a = hl + o
        if st[20:22] == b"\xff\xfe":                                   # seg: skip the comment filler
            k = struct.unpack(">H", st[22:24])[0] - 2
            idx = list(range(a, a + 24)) + list(range(a + 24 + k, a + sz))
        else:                                                          # tail/gap: the JPEG up to its end marker
            e = st.find(b"\xff\xd9") + 2
            idx = list(range(a, a + (e if e >= 2 else sz)))
        if ks.conf[pos[idx]].min() < 3:
            risky.append(i)
    if ks.conf[pos[:hl]].min() < 3:
        risky.insert(0, -1)
    mpos = np.concatenate([np.arange(s, s + n) for s, n in lay["mp3"]["runs"]])
    lay.update(max_frame=max(sz for _, sz in info["table"]), squeezed=shape.get("very_low", []), risky_frames=risky, mp3_low_conf=int((ks.conf[mpos] < 3).sum()),
               used_bytes=lay["total_sectors"] * SECTOR, free_bytes=(MAX_SECTORS - lay["total_sectors"]) * SECTOR)
    return img, lay
