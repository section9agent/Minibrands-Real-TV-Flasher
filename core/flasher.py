"""Talk to the RP2040-Zero (stock MicroPython) and read/write tapes. Uses tapefw.py (2-wire SPI)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

FW = Path(__file__).resolve().parent / "tapefw.py"
SIZE = 0x200000
SECTOR = 4096
KNOWN = {"c22015": "MX25L1606E (board version 1)", "c22315": "KH25V1606F (board version 2)"}
GPIOS = [0, 1, 2, 3]

TRY_OTHER = ("If the tape is in the right way up, move it to the OTHER breakout board "
             "(the other tape version) and try again.")


class FlashError(Exception):
    pass


def list_ports():
    from serial.tools import list_ports as lp
    out = []
    for p in lp.comports():
        out.append(dict(device=p.device, desc=p.description or "", rp2040=p.vid == 0x2E8A))
    return out


class Board:
    def __init__(self, port: str | None = None, pins_file: Path | None = None):
        import serial
        self.port = port or self._auto()
        try:
            self.s = serial.Serial(self.port, 115200, timeout=0.2)
        except serial.SerialException as e:
            if sys.platform.startswith("linux") and ("ermission" in str(e) or getattr(e, "errno", None) == 13):
                raise FlashError(
                    f"Linux won't let this app open {self.port}. Add yourself to the serial group, then log out and back in: "
                    "SteamOS/Arch: sudo usermod -aG uucp $USER   ·   Ubuntu/Debian/Mint: sudo usermod -aG dialout $USER") from e
            raise FlashError(f"Couldn't open {self.port}: {e}. Close any other program using the board and try again.") from e
        self.pins_file = pins_file
        self.chip = None

    @staticmethod
    def _auto():
        ports = [p for p in list_ports() if p["rp2040"]]
        if not ports:
            raise FlashError("No RP2040 board found. Plug it in, and close Thonny or any other program using it.")
        return ports[0]["device"]

    # -- low level ------------------------------------------------------------------------------------------
    def _until(self, token: bytes, timeout=10):
        buf, end = b"", time.time() + timeout
        while time.time() < end:
            ch = self.s.read(1)
            if ch:
                buf += ch
                if buf.endswith(token):
                    return buf
        raise FlashError(f"The RP2040 stopped answering (waited for {token!r}). Unplug it, plug it back in, and retry.")

    def line(self, timeout=60):
        return self._until(b"\n", timeout).decode(errors="replace").strip()

    def cmd(self, text, timeout=60):
        self.s.write((text + "\n").encode())
        while True:
            r = self.line(timeout)
            if r.startswith(("OK", "ERR", "BYE")):
                break
        if r.startswith("ERR"):
            raise FlashError(f"board error: {r} ({text})")
        return r

    def start(self):
        s = self.s
        s.write(b"\nQUIT\n")
        time.sleep(0.3)
        s.write(b"\r\x03\x03")
        time.sleep(0.3)
        s.reset_input_buffer()
        s.write(b"\r\x01")
        self._until(b"raw REPL; CTRL-B to exit\r\n>", 5)
        code = FW.read_bytes()
        for i in range(0, len(code), 256):
            s.write(code[i:i + 256])
            time.sleep(0.01)
        s.write(b"\x04")
        self._until(b"OK", 5)
        if b"READY" not in self._until(b"\n", 10):
            raise FlashError("The tape firmware did not start on the RP2040.")

    def close(self):
        try:
            self.s.write(b"QUIT\n")
            time.sleep(0.2)
            self.s.write(b"\x02")
            self.s.close()
        except Exception:
            pass

    # -- tape -------------------------------------------------------------------------------------------------
    def scan(self):
        self.s.write(("SCAN " + " ".join(map(str, GPIOS)) + "\n").encode())
        hits = []
        while True:
            r = self.line(120)
            if r.startswith("HIT"):
                _, cs, clk, d, jid = r.split()
                hits.append((int(cs), int(clk), int(d), jid))
            elif r.startswith(("OK", "ERR")):
                return hits

    def attach(self):
        """Find the tape on whichever breakout it is plugged into. Returns chip id."""
        pins = None
        if self.pins_file and self.pins_file.exists():
            try:
                pins = json.loads(self.pins_file.read_text())
            except Exception:
                pins = None
        if pins:
            self.cmd(f"PINS {pins['cs']} {pins['clk']} {pins['data']}")
            jid = self.cmd("ID").split()[1]
            if jid in KNOWN:
                self.chip = jid
                return jid
        hits = self.scan()
        good = [h for h in hits if h[3] in KNOWN] or hits
        if not good:
            raise FlashError("No tape detected. Check it is pushed all the way in and the right way up. " + TRY_OTHER)
        cs, clk, d, jid = good[0]
        self.cmd(f"PINS {cs} {clk} {d}")
        if self.pins_file:
            self.pins_file.write_text(json.dumps(dict(cs=cs, clk=clk, data=d)))
        self.chip = jid
        return jid

    def read(self, addr, n, tries=3):
        for _ in range(tries):
            self.s.write(f"READ {addr} {n}\n".encode())
            data, end = b"", time.time() + 30 + n / 20000
            while len(data) < n and time.time() < end:
                data += self.s.read(n - len(data))
            r = self.line()
            if len(data) == n and r == "OK %08x" % (sum(data) & 0xFFFFFFFF):
                return data
            time.sleep(0.2)
            self.s.reset_input_buffer()
        raise FlashError(f"Reading kept failing at 0x{addr:06x}: the tape contact is flaky. Reseat it. " + TRY_OTHER)

    def read_all(self, progress=None, label="Reading tape"):
        out = bytearray()
        for a in range(0, SIZE, 65536):
            out += self.read(a, 65536)
            if progress:
                progress(len(out) / SIZE, label)
        return bytes(out)

    def write_sector(self, addr, data):
        self.s.write(f"WRITE {addr} {len(data)}\n".encode())
        self.s.write(data)
        r = self.line(30)
        if r != "OK %08x" % (sum(data) & 0xFFFFFFFF):
            raise FlashError(f"Writing failed at 0x{addr:06x} ({r}). " + TRY_OTHER)


def _p(progress, frac, label):
    if progress:
        progress(frac, label)


def detect(port=None, pins_file=None):
    b = Board(port, pins_file)
    try:
        b.start()
        jid = b.attach()
        return dict(port=b.port, chip=jid, name=KNOWN.get(jid, "unknown chip"))
    finally:
        b.close()


def backup(out_path: Path, port=None, pins_file=None, progress=None):
    b = Board(port, pins_file)
    try:
        b.start()
        jid = b.attach()
        a = b.read_all(lambda f, l: _p(progress, f * 0.5, "Reading tape (pass 1 of 2)"))
        c = b.read_all(lambda f, l: _p(progress, 0.5 + f * 0.5, "Reading tape (pass 2 of 2)"))
        if a != c:
            raise FlashError("Two reads of the tape did not match: the contact is flaky. Reseat the tape. " + TRY_OTHER)
        out_path.write_bytes(a)
        return dict(chip=jid, path=str(out_path))
    finally:
        b.close()


def read_for_play(port=None, pins_file=None, progress=None) -> tuple[str, bytes]:
    """One checksummed pass over just the part of the tape in use (the FAT12 volume, from its boot sector),
    padded with 0xFF to 2 MiB. Quicker than a full backup and enough to play the tape."""
    b = Board(port, pins_file)
    try:
        b.start()
        _p(progress, 0.0, "Looking for the tape")
        jid = b.attach()
        boot = b.read(0, 512)
        total = int.from_bytes(boot[19:21], "little") * 512 if boot[510:512] == b"\x55\xaa" else SIZE
        total = min(max(total, 0x6000), SIZE)
        out = bytearray(boot)
        step = 32768
        while len(out) < total:
            n = min(step, total - len(out))
            out += b.read(len(out), n)
            _p(progress, len(out) / total, f"Reading tape ({len(out) // 1024} of {total // 1024} KB)")
        out += b"\xff" * (SIZE - len(out))
        return jid, bytes(out)
    finally:
        b.close()


def flash(image: bytes, backup_dir: Path, port=None, pins_file=None, progress=None, make_backup: bool = True):
    if len(image) != SIZE:
        raise FlashError("The image must be exactly 2 MiB.")
    b = Board(port, pins_file)
    try:
        b.start()
        _p(progress, 0.0, "Looking for the tape")
        jid = b.attach()
        if not make_backup:
            return _flash_blind(b, jid, image, progress)
        cur = b.read_all(lambda f, l: _p(progress, f * 0.15, "Backing up the tape (pass 1)"))
        if cur != b.read_all(lambda f, l: _p(progress, 0.15 + f * 0.15, "Backing up the tape (pass 2)")):
            raise FlashError("Backup reads did not match, so nothing was written. Reseat the tape. " + TRY_OTHER)
        backup_dir.mkdir(parents=True, exist_ok=True)
        bk = backup_dir / time.strftime("backup_%Y%m%d_%H%M%S.bin")
        bk.write_bytes(cur)

        todo = [a for a in range(0, SIZE, SECTOR) if cur[a:a + SECTOR] != image[a:a + SECTOR]]
        if not todo:
            return dict(chip=jid, backup=str(bk), written=0, note="The tape already holds exactly this image.")
        sr = int(b.cmd("SR").split()[1], 16)
        if sr & 0x3C:
            b.cmd("UNPROTECT")
        need_erase = [a for a in todo if any((x & y) != y for x, y in zip(cur[a:a + SECTOR], image[a:a + SECTOR]))]
        if len(need_erase) > 200:
            _p(progress, 0.32, "Erasing the whole chip (about 20 seconds)")
            b.cmd("ERASECHIP", timeout=120)
            todo = [a for a in range(0, SIZE, SECTOR) if image[a:a + SECTOR] != b"\xff" * SECTOR]
        else:
            for i, a in enumerate(need_erase):
                b.cmd(f"ERASE4K {a}")
                _p(progress, 0.30 + 0.1 * (i + 1) / len(need_erase), "Erasing changed sectors")
        for i, a in enumerate(todo):
            b.write_sector(a, image[a:a + SECTOR])
            _p(progress, 0.40 + 0.40 * (i + 1) / len(todo), "Writing")
        back = b.read_all(lambda f, l: _p(progress, 0.80 + f * 0.2, "Verifying"))
        bad = [a for a in range(0, SIZE, SECTOR) if back[a:a + SECTOR] != image[a:a + SECTOR]]
        if bad:
            for a in bad:
                b.cmd(f"ERASE4K {a}")
                b.write_sector(a, image[a:a + SECTOR])
            back = b.read_all(lambda f, l: _p(progress, 0.99, "Verifying again"))
            bad = [a for a in range(0, SIZE, SECTOR) if back[a:a + SECTOR] != image[a:a + SECTOR]]
        if bad:
            raise FlashError(f"Verify failed on {len(bad)} sector(s). Your original tape is saved as {bk.name}. " + TRY_OTHER)
        return dict(chip=jid, backup=str(bk), written=len(todo))
    finally:
        b.close()


def _flash_blind(b: "Board", jid, image: bytes, progress):
    """No backup: erase the whole chip, write every non-blank sector, verify."""
    sr = int(b.cmd("SR").split()[1], 16)
    if sr & 0x3C:
        b.cmd("UNPROTECT")
    _p(progress, 0.02, "Erasing the whole chip (about 20 seconds)")
    b.cmd("ERASECHIP", timeout=120)
    todo = [a for a in range(0, SIZE, SECTOR) if image[a:a + SECTOR] != b"\xff" * SECTOR]
    for i, a in enumerate(todo):
        b.write_sector(a, image[a:a + SECTOR])
        _p(progress, 0.10 + 0.65 * (i + 1) / len(todo), "Writing")
    back = b.read_all(lambda f, l: _p(progress, 0.75 + f * 0.25, "Verifying"))
    bad = [a for a in range(0, SIZE, SECTOR) if back[a:a + SECTOR] != image[a:a + SECTOR]]
    if bad:
        for a in bad:
            b.cmd(f"ERASE4K {a}")
            b.write_sector(a, image[a:a + SECTOR])
        back = b.read_all(lambda f, l: _p(progress, 0.99, "Verifying again"))
        bad = [a for a in range(0, SIZE, SECTOR) if back[a:a + SECTOR] != image[a:a + SECTOR]]
    if bad:
        raise FlashError(f"Verify failed on {len(bad)} sector(s). The tape was erased; flash it again. " + TRY_OTHER)
    return dict(chip=jid, backup=None, written=len(todo))
