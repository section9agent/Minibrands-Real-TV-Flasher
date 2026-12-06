# tapefw.py - runs ON the RP2040-Zero (MicroPython). You don't copy this file to
# the board yourself: tape_tool.py sends it over USB every time it connects.
#
# Talks to the Miniverse / Mini Brands VHS tape flash (MX25L1606E) in
# "2-wire" (half-duplex) mode: the tape only exposes ONE data line (the DO pad).
# Inside the tape, the chip's DI pin is tied to that same line through R21 (100 ohm),
# so commands go out on the DO line and data comes back on that same line.

import sys
import micropython

try:
    from machine import Pin
except ImportError:  # only when tested on a PC
    Pin = None

VERSION = 'tapefw 1'
OUT = sys.stdout.buffer
INP = sys.stdin.buffer


def say(s):
    OUT.write((s + '\n').encode())


# ---------------------------------------------------------------- fast path ---
# Direct RP2040 SIO register access (GPIO_IN=+0x04, OUT_SET=+0x14, OUT_CLR=+0x18,
# OE_SET=+0x24, OE_CLR=+0x28). Word index = offset / 4.

@micropython.viper
def _fx(cs_m: int, clk_m: int, dio_m: int, tx, ntx: int, rx, nrx: int, dly: int):
    sio = ptr32(0xd0000000)
    t = ptr8(tx)
    r = ptr8(rx)
    sio[6] = clk_m          # CLK low (SPI mode 0)
    sio[6] = cs_m           # CS low
    sio[9] = dio_m          # we drive the data line
    last = ntx - 1
    i = 0
    while i < ntx:
        b = t[i]
        k = 0
        while k < 8:
            if b & 0x80:
                sio[5] = dio_m
            else:
                sio[6] = dio_m
            d = 0
            while d < dly:
                d += 1
            sio[5] = clk_m          # chip samples on rising edge
            if i == last and k == 7:
                sio[10] = dio_m     # release the line BEFORE the chip starts talking
            d = 0
            while d < dly:
                d += 1
            sio[6] = clk_m
            b = b << 1
            k += 1
        i += 1
    sio[10] = dio_m
    i = 0
    while i < nrx:
        v = 0
        k = 0
        while k < 8:
            d = 0
            while d < dly:
                d += 1
            sio[5] = clk_m
            v = v << 1
            if sio[1] & dio_m:
                v = v | 1
            d = 0
            while d < dly:
                d += 1
            sio[6] = clk_m
            k += 1
        r[i] = v
        i += 1
    sio[5] = cs_m           # CS high


@micropython.viper
def _sum(buf, n: int) -> int:
    p = ptr8(buf)
    s = 0
    i = 0
    while i < n:
        s += p[i]
        i += 1
    return s


# ---------------------------------------------------------------- slow path ---

class Bus:
    def __init__(self, cs, clk, dio, fast=True, dly=2):
        self.n = (cs, clk, dio)
        self.cs = Pin(cs, Pin.OUT, value=1)
        self.clk = Pin(clk, Pin.OUT, value=0)
        self.dio = Pin(dio, Pin.IN, Pin.PULL_UP)
        self.fast = fast
        self.dly = dly
        self.m = (1 << cs, 1 << clk, 1 << dio)

    def release(self):
        for g in self.n:
            Pin(g, Pin.IN)

    def xfer(self, tx, nrx=0, rx=None):
        if rx is None:
            rx = bytearray(nrx)
        if self.fast:
            _fx(self.m[0], self.m[1], self.m[2], tx, len(tx), rx, nrx, self.dly)
        else:
            self._slow(tx, nrx, rx)
        return rx

    def _slow(self, tx, nrx, rx):
        cs, clk, dio = self.cs, self.clk, self.dio
        clk.value(0)
        cs.value(0)
        dio.init(Pin.OUT)
        last = len(tx) - 1
        for i in range(len(tx)):
            b = tx[i]
            for k in range(8):
                dio.value(1 if b & 0x80 else 0)
                clk.value(1)
                if i == last and k == 7:
                    dio.init(Pin.IN, Pin.PULL_UP)
                clk.value(0)
                b <<= 1
        dio.init(Pin.IN, Pin.PULL_UP)
        for i in range(nrx):
            v = 0
            for k in range(8):
                clk.value(1)
                v = (v << 1) | dio.value()
                clk.value(0)
            rx[i] = v
        cs.value(1)


# --------------------------------------------------------------- flash ops ---

def jedec(bus):
    return bytes(bus.xfer(b'\x9f', 3))


def status(bus):
    return bus.xfer(b'\x05', 1)[0]


def wait_ready(bus, maxloops=2000000):
    n = 0
    while status(bus) & 1:
        n += 1
        if n > maxloops:
            return False
    return True


def wren(bus):
    bus.xfer(b'\x06')
    return status(bus) & 2


def read(bus, addr, buf, n):
    bus.xfer(bytes((3, (addr >> 16) & 255, (addr >> 8) & 255, addr & 255)), n, buf)


MAKERS = (0xc2, 0xef, 0xc8, 0x20, 0x1c, 0x5e, 0x68, 0x85, 0x0b, 0x9d, 0x1f, 0xbf, 0x01, 0x37, 0xa1, 0xe0, 0x25)


def good_id(i):
    # real JEDEC ID: known maker, and a capacity code between 512 KB and 32 MB
    return i[0] in MAKERS and 0x13 <= i[2] <= 0x19


def scan(cands, fast, dly, raw=False):
    # try every (cs, clk, dio) assignment of the candidate GPIOs
    found = []
    for cs in cands:
        for clk in cands:
            for dio in cands:
                if len({cs, clk, dio}) < 3:
                    continue
                for g in cands:
                    Pin(g, Pin.IN, Pin.PULL_UP)
                b = Bus(cs, clk, dio, fast, dly)
                a = jedec(b)
                c = jedec(b)
                b.release()
                if (raw and a not in (b'\x00\x00\x00', b'\xff\xff\xff')) or (a == c and good_id(a)):
                    found.append((cs, clk, dio, a))
    return found


def main():
    try:
        micropython.kbd_intr(-1)   # binary data may contain 0x03
    except Exception:
        pass
    bus = None
    fast = True
    dly = 2
    buf = bytearray(4096)
    say('READY ' + VERSION)
    while True:
        line = INP.readline()
        if not line:
            continue
        p = line.decode().strip().split()
        if not p:
            continue
        c = p[0].upper()
        a = [int(x, 0) for x in p[1:]]
        try:
            if c == 'PING':
                say('OK ' + VERSION)
            elif c == 'MODE':          # MODE fast(0/1) delay
                fast = bool(a[0])
                dly = a[1] if len(a) > 1 else dly
                if bus:
                    bus.fast, bus.dly = fast, dly
                say('OK')
            elif c in ('SCAN', 'SCANRAW'):  # SCAN gpio gpio gpio [gpio ...]
                r = scan(a, fast, dly, c == 'SCANRAW')
                for cs, clk, dio, i in r:
                    say('HIT %d %d %d %s' % (cs, clk, dio, i.hex()))
                say('OK %d' % len(r))
            elif c == 'PINS':          # PINS cs clk dio
                if bus:
                    bus.release()
                bus = Bus(a[0], a[1], a[2], fast, dly)
                say('OK')
            elif c == 'ID':
                say('OK ' + jedec(bus).hex())
            elif c == 'SR':
                say('OK %02x' % status(bus))
            elif c == 'UNPROTECT':
                wren(bus)
                bus.xfer(b'\x01\x00')
                wait_ready(bus)
                say('OK %02x' % status(bus))
            elif c == 'READ':          # READ addr len  -> raw bytes, then "OK sum"
                addr, n = a[0], a[1]
                s = 0
                while n > 0:
                    k = min(n, 4096)
                    mv = memoryview(buf)[:k]
                    read(bus, addr, mv, k)
                    s = (s + _sum_any(mv, k, fast)) & 0xffffffff
                    OUT.write(mv)
                    addr += k
                    n -= k
                say('OK %08x' % s)
            elif c == 'ERASE4K':       # ERASE4K addr
                if not wren(bus):
                    say('ERR wren')
                    continue
                x = a[0]
                bus.xfer(bytes((0x20, (x >> 16) & 255, (x >> 8) & 255, 0)))
                say('OK' if wait_ready(bus) else 'ERR timeout')
            elif c == 'ERASECHIP':
                if not wren(bus):
                    say('ERR wren')
                    continue
                bus.xfer(b'\x60')
                say('OK' if wait_ready(bus, 50000000) else 'ERR timeout')
            elif c == 'WRITE':         # WRITE addr len(<=4096, page aligned) + raw bytes
                addr, n = a[0], a[1]
                mv = memoryview(buf)[:n]
                got = 0
                while got < n:
                    got += INP.readinto(mv[got:])
                err = None
                o = 0
                while o < n:
                    pg = mv[o:o + 256]
                    if any(x != 0xff for x in pg):
                        if not wren(bus):
                            err = 'wren'
                            break
                        x = addr + o
                        bus.xfer(bytes((2, (x >> 16) & 255, (x >> 8) & 255, x & 255)) + bytes(pg))
                        if not wait_ready(bus):
                            err = 'timeout'
                            break
                    o += 256
                say('ERR ' + err if err else 'OK %08x' % (_sum_any(mv, n, fast) & 0xffffffff))
            elif c == 'QUIT':
                if bus:
                    bus.release()
                say('BYE')
                break
            else:
                say('ERR unknown')
        except Exception as e:
            say('ERR ' + repr(e))
    try:
        micropython.kbd_intr(3)
    except Exception:
        pass


def _sum_any(mv, n, fast):
    if fast:
        return _sum(mv, n)
    s = 0
    for x in mv[:n]:
        s += x
    return s


main()
