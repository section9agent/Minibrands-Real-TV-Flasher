#!/usr/bin/env python3
"""
tape_tool.py - read / write Miniverse (Mini Brands Real TV) VHS tapes through a
USB-C breakout board and a Waveshare RP2040-Zero running stock MicroPython.

No soldering, no special RP2040 firmware: every time this tool connects, it sends
tapefw.py (sitting next to this file) to the board's RAM and runs it.

    python tape_tool.py ping
    python tape_tool.py scan 0 1 2 3        find which GPIO is CS / CLK / DATA
    python tape_tool.py id
    python tape_tool.py watch               live ID display while you seat a tape
    python tape_tool.py read  mytape.bin
    python tape_tool.py write other.bin     (backs the tape up first, then asks)
    python tape_tool.py verify other.bin

Needs: pip install pyserial
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(HERE, 'tape_pins.json')
FW = os.path.join(HERE, 'tapefw.py')
SIZE = 0x200000          # 2 MB (MX25L1606E)
SECTOR = 4096
KNOWN = {'c22015': 'Macronix MX25L1606E, 2 MB', 'c22315': 'Macronix MX25V1606F / KH25V1606F, 2 MB'}


class Board:
    def __init__(self, ser):
        self.s = ser

    # ---- low level -------------------------------------------------------
    def _read_until(self, token, timeout=10):
        buf = b''
        end = time.time() + timeout
        while time.time() < end:
            ch = self.s.read(1)
            if ch:
                buf += ch
                if buf.endswith(token):
                    return buf
        raise RuntimeError('board did not answer (waited for %r, got %r)' % (token, buf[-200:]))

    def line(self, timeout=60):
        return self._read_until(b'\n', timeout).decode(errors='replace').strip()

    def cmd(self, text, timeout=60):
        self.s.write((text + '\n').encode())
        while True:
            r = self.line(timeout)
            if r.startswith('OK') or r.startswith('ERR') or r.startswith('BYE'):
                break
        if r.startswith('ERR'):
            raise RuntimeError('board said: %s (command: %s)' % (r, text))
        return r

    def start(self):
        s = self.s
        # if a previous run is still going, ask it to stop
        s.write(b'\nQUIT\n')
        time.sleep(0.3)
        s.write(b'\r\x03\x03')
        time.sleep(0.3)
        s.reset_input_buffer()
        s.write(b'\r\x01')                       # raw REPL
        self._read_until(b'raw REPL; CTRL-B to exit\r\n>', 5)
        code = open(FW, 'rb').read()
        for i in range(0, len(code), 256):
            s.write(code[i:i + 256])
            time.sleep(0.01)
        s.write(b'\x04')
        self._read_until(b'OK', 5)
        r = self._read_until(b'\n', 10)
        if b'READY' not in r:
            raise RuntimeError('tape firmware did not start: %r' % r)

    def stop(self):
        try:
            self.s.write(b'QUIT\n')
            time.sleep(0.2)
            self.s.write(b'\x02')                # leave raw REPL
        except Exception:
            pass

    # ---- flash helpers ---------------------------------------------------
    def read(self, addr, n, tries=3):
        for t in range(tries):
            self.s.write(('READ %d %d\n' % (addr, n)).encode())
            data = b''
            end = time.time() + 30 + n / 20000
            while len(data) < n and time.time() < end:
                data += self.s.read(n - len(data))
            r = self.line()
            if len(data) == n and r == 'OK %08x' % (sum(data) & 0xffffffff):
                return data
            time.sleep(0.2)
            self.s.reset_input_buffer()
        raise RuntimeError('read at 0x%06x kept failing (bad contact?)' % addr)

    def write_sector(self, addr, data):
        self.s.write(('WRITE %d %d\n' % (addr, len(data))).encode())
        self.s.write(data)
        r = self.line(30)
        if r != 'OK %08x' % (sum(data) & 0xffffffff):
            raise RuntimeError('write at 0x%06x failed: %s' % (addr, r))


def find_port(given):
    if given:
        return given
    from serial.tools import list_ports
    ports = [p for p in list_ports.comports() if p.vid == 0x2E8A]
    if not ports:
        sys.exit('No RP2040 found. Plug it in (and close Thonny/mpremote), or pass --port COMx')
    return ports[0].device


def connect(args):
    import serial
    s = serial.Serial(find_port(args.port), 115200, timeout=0.2)
    b = Board(s)
    b.start()
    if args.slow:
        b.cmd('MODE 0 0')
    elif args.delay is not None:
        b.cmd('MODE 1 %d' % args.delay)
    return b


def load_pins():
    if not os.path.exists(CFG):
        sys.exit('No pin map yet - put the OPEN tape in and run:  python tape_tool.py scan 0 1 2 3')
    return json.load(open(CFG))


def do_scan(b, gp, raw=False):
    b.s.write(('%s %s\n' % ('SCANRAW' if raw else 'SCAN', ' '.join(map(str, gp)))).encode())
    hits = []
    while True:
        r = b.line(120)
        if r.startswith('HIT'):
            _, cs, clk, d, jid = r.split()
            hits.append((int(cs), int(clk), int(d), jid))
        elif r.startswith('OK') or r.startswith('ERR'):
            return hits


def attach(args):
    b = connect(args)
    p = load_pins()
    b.cmd('PINS %d %d %d' % (p['cs'], p['clk'], p['data']))
    jid = b.cmd('ID').split()[1]
    if jid in ('000000', 'ffffff'):
        gp = p.get('candidates', [0, 1, 2, 3])
        print('Tape not answering on the saved pins (ID %s) - re-scanning GPIOs %s ...' % (jid, gp))
        hits = do_scan(b, gp)
        if not hits:
            b.stop()
            sys.exit('Tape not answering on any pin combination.\n'
                     'The plug is probably not making full contact (see "Closed tapes" in the README),\n'
                     'or try:  python tape_tool.py watch   and press/wiggle the tape until it shows an ID.')
        cs, clk, d, jid = ([h for h in hits if h[3] in KNOWN] or hits)[0]
        print('This tape answers on CS=GP%d CLK=GP%d DATA=GP%d (different from the saved map)' % (cs, clk, d))
        b.cmd('PINS %d %d %d' % (cs, clk, d))
    print('Tape flash ID: %s  %s' % (jid, KNOWN.get(jid, '(unknown chip - be careful)')))
    return b


def c_watch(args):
    b = connect(args)
    p = load_pins()
    b.cmd('PINS %d %d %d' % (p['cs'], p['clk'], p['data']))
    print('Showing the tape ID live. Push/wiggle the tape; Ctrl+C to stop.')
    last = None
    good = 0
    try:
        while True:
            jid = b.cmd('ID').split()[1]
            ok = jid in KNOWN
            good = good + 1 if ok else 0
            if jid != last:
                print('  %s  %s' % (jid, 'ANSWERING' if ok else 'no answer'))
                last = jid
            if good == 20:
                print('  steady for 20 reads - contact is good, leave it there and run read/write')
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    b.stop()


def progress(done, total, t0, what, kb=False):
    pct = done * 100 // total
    extra = '  (%d KB/s)' % (done / max(time.time() - t0, 1e-6) / 1024) if kb else ''
    sys.stdout.write('\r%s %3d%%%s   ' % (what, pct, extra))
    sys.stdout.flush()


def read_all(b, size=None):
    size = size or SIZE
    out = bytearray()
    t0 = time.time()
    step = 65536
    for a in range(0, size, step):
        out += b.read(a, min(step, size - a))
        progress(len(out), size, t0, 'Reading', kb=True)
    print()
    return bytes(out)


# ---------------------------------------------------------------- commands ---

def c_ping(args):
    b = connect(args)
    print(b.cmd('PING'))
    b.stop()


def c_scan(args):
    b = connect(args)
    gp = args.gpio or [0, 1, 2, 3]
    print('Trying every CS/CLK/DATA combination on GPIOs %s ...' % gp)
    hits = do_scan(b, gp, args.raw)
    for cs, clk, d, jid in hits:
        print('  %s: CS=GP%d CLK=GP%d DATA=GP%d  ID=%s' % ('answer' if args.raw else 'works', cs, clk, d, jid))
    if args.raw:
        b.stop()
        print('(raw mode: nothing saved)' if hits else 'Raw scan: no pin combination answered at all.')
        return
    b.stop()
    if not hits:
        print('\nNothing answered. Check: tape fully inserted, + and - wired to 3V3/GND,')
        print('try flipping the tape over, and see the guide for the meter checks.')
        return
    good = [h for h in hits if h[3] in KNOWN] or hits
    cs, clk, d, jid = good[0]
    json.dump({'cs': cs, 'clk': clk, 'data': d, 'candidates': gp}, open(CFG, 'w'))
    print('\nSaved: CS=GP%d CLK=GP%d DATA=GP%d  ->  %s' % (cs, clk, d, CFG))


def c_id(args):
    b = attach(args)
    print('Status register: %s' % b.cmd('SR').split()[1])
    b.stop()


def c_selftest(args):
    b = attach(args)
    fast = b.read(0, 65536)
    b.cmd('MODE 0 0')
    slow = b.read(0, 65536)
    b.stop()
    print('fast and slow reads match' if fast == slow else
          'MISMATCH - use --slow or --delay 8 for now')


def c_read(args):
    b = attach(args)
    a = read_all(b)
    c = read_all(b) if not args.once else a
    b.stop()
    if a != c:
        sys.exit('Two reads of the tape did not match - contact is flaky. Reseat the tape and retry.')
    open(args.file, 'wb').write(a)
    print('Saved %d bytes to %s%s' % (len(a), args.file, '' if args.once else ' (read twice, identical)'))


def c_verify(args):
    img = open(args.file, 'rb').read()
    b = attach(args)
    cur = read_all(b, len(img))
    b.stop()
    bad = [i for i in range(0, len(img), SECTOR) if cur[i:i + SECTOR] != img[i:i + SECTOR]]
    print('Tape matches %s' % args.file if not bad else
          '%d sector(s) differ, first at 0x%06x' % (len(bad), bad[0]))


def c_write(args):
    img = open(args.file, 'rb').read()
    if len(img) > SIZE:
        sys.exit('%s is bigger than 2 MB' % args.file)
    img = img + b'\xff' * (SIZE - len(img))
    b = attach(args)

    print('Backing up the tape first...')
    cur = read_all(b)
    if cur != read_all(b):
        b.stop()
        sys.exit('Backup reads did not match - contact is flaky. Reseat the tape and retry. Nothing was written.')
    bk = os.path.join(HERE, time.strftime('backup_%Y%m%d_%H%M%S.bin'))
    open(bk, 'wb').write(cur)
    print('Backup saved: %s' % bk)

    todo = [a for a in range(0, SIZE, SECTOR) if cur[a:a + SECTOR] != img[a:a + SECTOR]]
    if not todo:
        b.stop()
        print('Tape already holds exactly this image. Nothing to do.')
        return
    if not args.yes:
        ok = input('Overwrite %d of 512 sectors on this tape with %s? Type YES: '
                   % (len(todo), os.path.basename(args.file)))
        if ok.strip() != 'YES':
            b.stop()
            print('Cancelled, nothing written.')
            return

    sr = int(b.cmd('SR').split()[1], 16)
    if sr & 0x3C:
        print('Clearing write protection bits (status was %02x)' % sr)
        b.cmd('UNPROTECT')

    need_erase = [a for a in todo
                  if any((c & n) != n for c, n in zip(cur[a:a + SECTOR], img[a:a + SECTOR]))]
    t0 = time.time()
    if len(need_erase) > 200:
        print('Erasing whole chip (about 15-30 s)...')
        b.cmd('ERASECHIP', timeout=120)
        todo = [a for a in range(0, SIZE, SECTOR) if img[a:a + SECTOR] != b'\xff' * SECTOR]
    else:
        for i, a in enumerate(need_erase):
            b.cmd('ERASE4K %d' % a)
            progress(i + 1, len(need_erase), t0, 'Erasing')
        print()
    t0 = time.time()
    for i, a in enumerate(todo):
        b.write_sector(a, img[a:a + SECTOR])
        progress(i + 1, len(todo), t0, 'Writing')
    print()

    print('Verifying...')
    back = read_all(b)
    bad = [a for a in range(0, SIZE, SECTOR) if back[a:a + SECTOR] != img[a:a + SECTOR]]
    if bad:
        print('Retrying %d bad sector(s)...' % len(bad))
        for a in bad:
            b.cmd('ERASE4K %d' % a)
            b.write_sector(a, img[a:a + SECTOR])
        back = read_all(b)
        bad = [a for a in range(0, SIZE, SECTOR) if back[a:a + SECTOR] != img[a:a + SECTOR]]
    b.stop()
    if bad:
        sys.exit('Verify FAILED on %d sector(s). Your backup is %s' % (len(bad), bk))
    print('Done - tape written and verified.')


def main():
    ap = argparse.ArgumentParser(description='Miniverse VHS tape reader/writer')
    ap.add_argument('--port', help='COM port (auto-detected if omitted)')
    ap.add_argument('--slow', action='store_true', help='plain-Python bit-banging (very slow, for troubleshooting)')
    ap.add_argument('--delay', type=int, help='extra clock delay for long/flaky wires (default 2)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('ping').set_defaults(f=c_ping)
    p = sub.add_parser('scan'); p.add_argument('gpio', type=int, nargs='*'); p.add_argument('--raw', action='store_true', help='show every reply, even junk; saves nothing'); p.set_defaults(f=c_scan)
    sub.add_parser('id').set_defaults(f=c_id)
    sub.add_parser('selftest').set_defaults(f=c_selftest)
    sub.add_parser('watch').set_defaults(f=c_watch)
    p = sub.add_parser('read'); p.add_argument('file'); p.add_argument('--once', action='store_true'); p.set_defaults(f=c_read)
    p = sub.add_parser('verify'); p.add_argument('file'); p.set_defaults(f=c_verify)
    p = sub.add_parser('write'); p.add_argument('file'); p.add_argument('--yes', action='store_true'); p.set_defaults(f=c_write)
    args = ap.parse_args()
    args.f(args)


if __name__ == '__main__':
    main()
