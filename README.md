# Mini Verse "Real TV" VHS Tape Research

Reverse engineering of the mini VHS tapes used by MGA's **Mini Verse "Real TV"** toy:
how to read and write **sealed** tapes with no soldering, what is stored on them, how the media
scrambling works, and how to put **your own video** on a tape.

> **Status (7 Dec 2026):** Reading, backing up, cloning and rewriting sealed tapes all **work**.
> The storage format is fully known. **Custom video plays on a real TV**: 30 s at 10 fps (test G), up to
> 51.2 s at 10 fps and 60 s at 5 fps (tests K, Q, P). **The scrambling is now fully recovered**: a
> 17-table, address-only keystream model by **RandomMan25XX** decodes all 5,263 factory frames (section 6.6).
> The one remaining audio glitch (at ~15.5 s) is explained by 39 key bytes the old keystore had wrong;
> tests U and V check the fix and a factory-style "compact" layout on hardware.

---

## Contents

1. [Quick summary](#1-quick-summary)
2. [Tape hardware](#2-tape-hardware)
3. [Reading tapes without soldering](#3-reading-tapes-without-soldering)
4. [The low-level tool (`tape_tool.py` + `tapefw.py`)](#4-the-low-level-tool)
5. [What is stored on a tape](#5-what-is-stored-on-a-tape)
6. [The scrambling (cipher) findings](#6-the-scrambling-cipher-findings)
7. [How the TV reads a tape (learned from test flashes)](#7-how-the-tv-reads-a-tape)
8. [Writing a custom tape: the safe layout](#8-writing-a-custom-tape-the-safe-layout)
9. [Hardware test log](#9-hardware-test-log)
10. [The app: Mini Verse Real TV Flasher](#10-the-app-mini-verse-real-tv-flasher)
11. [The TV main board](#11-the-tv-main-board)
12. [Dumps collected so far](#12-dumps-collected-so-far)
13. [Dead ends: things that are NOT true](#13-dead-ends-things-that-are-not-true)
14. [Open questions / next steps](#14-open-questions--next-steps)
15. [Suggested repository layout](#15-suggested-repository-layout)
16. [Wiring with the RP2040-Zero and breakout boards](#16-wiring-with-the-rp2040-zero-and-breakout-boards)
17. [Legal note](#17-legal-note)
18. [Credits](#18-credits)

---

## 1. Quick summary

| Topic | Finding |
|---|---|
| Storage chip | 2 MB SPI NOR flash: **Macronix MX25L1606E** (rev A, JEDEC ID `C2 20 15`) or **KH25V1606F** (rev B) |
| Bus | **2-wire (half-duplex) SPI**: the chip's DI and DO are joined by a 100 Ω resistor (R21), so one data line carries both directions |
| Connector | The tape has a **6-pin power-only USB-C socket** that carries the flash signals, **not USB** |
| Board revisions | **At least two**, with **different USB-C pinouts** (tapes 12–18 in the dump set are rev B) |
| Reader/writer | Waveshare **RP2040-Zero** running stock MicroPython + USB-C breakout(s) + Dupont wires. **No soldering.** |
| Filesystem | **FAT12**, unscrambled metadata. Files: `01/00.MP3` (audio) and `RES.BIN` (video) |
| Audio | ID3v2.3 tag (32 bytes), then MPEG-1 Layer III, **48 kbps, 32 kHz, mono**, 216-byte frames |
| Video | `RES.BIN` = "ANIM" container of **baseline JPEG frames, 128×160 stored (160×128 shown), 10 fps** |
| Scrambling | **XOR with a keystream that depends only on the flash address**, the same on every tape and both board revisions. Fully recovered as 17 × 4 KB tables plus a small exception rule (section 6.6). File data only; FAT area is plain. |
| Cloning | A byte-exact 2 MB image copied to a tape plays |
| Custom video | **Works** (section 8). Limits: **512 frames** per tape, 2–10 fps selectable in the encoder, frames ≤ ~11.6 KB |

---

## 2. Tape hardware

### 2.1 Tape PCB, revision A (MX25L1606E)

- **U3**: Macronix **MX25L1606E**, 16 Mbit (2 MB) SPI NOR flash, SOIC-8, 2.7–3.6 V. JEDEC ID **`C2 20 15`**.
- **5 test pads** along one edge: `−`, `+`, `DO`, `CS`, `CLK`. **There is no DI pad.**
- **R21 "101" (100 Ω)** connects the flash's **DI (pin 5)** to the **DO** line.
- **USB-C socket**: a 6-pin, power-only type (6 solder legs). It is used as a cheap 5-wire connector for
  the flash. **It is not USB.**

### 2.2 Tape PCB, revision B (KH25V1606F)

- **U3**: **KH25V1606F** (Macronix-family, 2 MB). Expected JEDEC ID **`C2 23 15`** (*to confirm with `tape_tool.py id`*).
- Extra resistor **R22 "103" (10 kΩ)** next to the chip.
- **Different USB-C pinout from rev A.** Rev B tapes do **not** read on a breakout wired for rev A.
- Same 5 pads (`−`, `+`, `DO`, `CS`, `CLK`) and the same R21 "101" DI↔DO bridge.
- **The scrambling is identical on both revisions.** Rev A and rev B dumps decode with the same keystream.

### 2.3 Why there is no DI pin: "2-wire SPI"

An SPI flash cannot answer a read until it receives a command, so the TV *must* send data to the chip.
Only 5 lines exist (`−`, `+`, `DO`, `CS`, `CLK`), so commands go out on the same line the data comes
back on:

```
            TV / reader data line
                    │
   flash DO (pin 2) ┼───────────────┐
                    │               │
                   R21 100 Ω        │
                    │               │
   flash DI (pin 5) ┘               (one shared "DATA" line on the connector)
```

- The host drives the line for the command and address bytes. The chip reads them through R21.
- The host then **releases** the line, and the chip drives its reply on DO.
- R21 protects the chip and host if both drive the line for a moment.

This is the "2-wire" SPI flash mode used by JieLi chips. **Standard SPI programmers** (CH341A, flashrom,
pico-serprog) **can't read a sealed tape**, because they expect separate DI and DO lines. That is why
`tapefw.py` exists.

### 2.4 USB-C contact mapping

A 6-pin USB-C socket has 6 legs, and each leg reaches these contacts:

| Leg | Contacts | Usual breakout label |
|---|---|---|
| 1 | A1 + B12 | GND |
| 2 | A4 + B9 | VCC |
| 3 | A5 | A5 (CC1) |
| 4 | B5 | B5 (CC2) |
| 5 | A9 + B4 | VCC |
| 6 | A12 + B1 | GND |

So the 5 flash signals sit on pins a breakout calls **GND, VCC, A5 and B5**, not on D+/D-/SBU.

**Rev A (measured, diode test, red probe on `−`):**

| Breakout header pin | Reading | Meaning |
|---|---|---|
| GND (A1) | short | tape `−` |
| VCC (A4) | open in diode test | tape `+` (power) |
| A5 | 552 mV | flash signal |
| VCC (A9) | 429 mV | flash signal |
| GND (A12) | short | tape `−` |
| B5 | 426 mV | flash signal |

Which of A5 / A9 / B5 is DATA, CS and CLK doesn't matter: the scan finds it automatically.

**Rev B:** *fill in from your own continuity mapping (pad → header pin).*

| Tape pad | Rev A header pin | Rev B header pin |
|---|---|---|
| − | GND (A1/A12) | |
| + | VCC (A4) | |
| DO / DATA | one of A5, A9, B5 | |
| CS | one of A5, A9, B5 | |
| CLK | one of A5, A9, B5 | |

### 2.5 Orientation matters

USB-C looks reversible, but this socket is **not wired symmetrically**. Flipping the tape moves every
signal to a different header pin (A1↔A12, A4↔A9, A5↔B5). An upside-down tape:
- reads nothing (`ffffff`, or junk like `7fffff`), and
- puts 3.3 V onto a signal pin. Mark the "up" side of tapes and breakouts.

---

## 3. Reading tapes without soldering

### 3.1 Parts

- **Waveshare RP2040-Zero** (any RP2040 board works) with stock **MicroPython** (tested with v1.29.0).
- **USB-C breakout board(s)** with a **male** plug (the tape has the socket) and **every pin brought out
  separately**. Check with a meter that the board does **not** join its GND pins together or its VCC
  pins together.
- Dupont jumper wires, and optionally a breadboard.

### 3.2 Two-breakout setup (handles both revisions)

Use **one breakout per board revision**, both wired to the same RP2040:

- Breakout A is wired for rev A, breakout B for rev B.
- The RP2040's **3V3**, **GND**, **GP0, GP1, GP2, GP3** each go to the right pin on **both**
  breakouts (two jumpers per row on a breadboard).
- Plug the tape into whichever breakout matches its revision. The idle breakout's contacts touch
  nothing, so it is harmless.
- **Never use 5 V.** Power is the RP2040's 3V3 pin only.
- If a tape won't answer or a write fails on one breakout, **try the other one**. The app says so in
  every error message.

### 3.3 Tested rev A mapping

| RP2040 | Signal |
|---|---|
| 3V3 | tape `+` |
| GND | tape `−` |
| GP0 | DATA (DO/DI shared) |
| GP1 | CS |
| GP2 | CLK |
| GP3 | unused (spare for scanning) |

### 3.4 Meter checks (nothing powered, jumpers removed)

- **Diode mode, red probe on `−`:** a contact that reaches the chip reads about **0.4–0.7 V**, an
  unconnected one reads **`1`** (open).
- Readings around **1.6 V** mean a contact that is only partly touching (about 1 kΩ in the path).

### 3.5 Read reliability

Two separate dumps of the same tape (`Saved_by_the_bell_1.bin` and `backup_20261205_144620.bin`) are
**byte-identical**. Reads through the breakout are reliable, so differences between tapes are real data,
not read errors.

---

## 4. The low-level tool

Files: `tape_tool.py` (runs on the PC, needs `pip install pyserial`) and `tapefw.py` (runs on the RP2040).
Nothing is installed on the RP2040: the PC side uploads `tapefw.py` into RAM through the MicroPython
raw REPL every time it connects. The desktop app (section 10) uses the same firmware.

### 4.1 Commands

```
python tape_tool.py ping                 check the RP2040 answers
python tape_tool.py scan 0 1 2 3         try every CS/CLK/DATA combination, save the working one
python tape_tool.py scan --raw 0 1 2 3   show every reply, even junk (diagnostics, saves nothing)
python tape_tool.py id                   chip ID + status register
python tape_tool.py watch                live ID display while seating a tape
python tape_tool.py selftest             compare fast (viper) and slow (pure Python) reads
python tape_tool.py read  tape.bin       read 2 MB twice, compare, save
python tape_tool.py verify tape.bin      compare tape to a file
python tape_tool.py write tape.bin       back up, confirm, erase/program changed sectors, verify
Options: --port COMx   --slow   --delay N
```

- `read` and `write` **re-scan automatically** if a tape answers on different pins than the saved map.
- `write` always saves `backup_YYYYMMDD_HHMMSS.bin` first, writes only the sectors that changed, and
  verifies every sector afterwards. (The app can skip the backup, see section 10.)
- Real-hardware speed: about **68 KB/s** reading (2 MB in about 30 s).

### 4.2 How `tapefw.py` works

- Bit-bangs SPI mode 0 through direct RP2040 **SIO register** access in a `@micropython.viper` function
  (`GPIO_IN` +0x04, `OUT_SET` +0x14, `OUT_CLR` +0x18, `OE_SET` +0x24, `OE_CLR` +0x28 from base `0xD0000000`).
- **Half-duplex turnaround:** the data pin's output is switched off right after the last command bit's
  rising clock edge, before the chip starts driving. That way host and chip never fight over the line.
- A pure-Python fallback path (`--slow`) is kept for debugging.
- Flash commands used: `9F` (ID), `05` (status), `06` (write enable), `01` (write status, used to clear
  protection bits), `03` (read), `20` (4 KB sector erase), `60` (chip erase), `02` (page program).
- Binary line protocol over USB CDC (`micropython.kbd_intr(-1)`, so `0x03` bytes in data don't break it):
  `PING`, `MODE`, `SCAN`/`SCANRAW`, `PINS`, `ID`, `SR`, `UNPROTECT`, `READ addr len` (raw bytes + `OK <sum32>`),
  `ERASE4K`, `ERASECHIP`, `WRITE addr len` (+ raw bytes), `QUIT`.
- Junk-ID filter: a hit only counts if the maker byte is a known JEDEC maker and the capacity byte is
  `0x13`–`0x19`.

---

## 5. What is stored on a tape

### 5.1 Flash layout (2 MB, FAT12)

| Field | Value |
|---|---|
| Boot sector | `EB FE 90`, OEM `MSDOS5.0`, no boot code, `55 AA` |
| Bytes/sector | 512 |
| Sectors/cluster | 1 |
| Reserved sectors | 1 |
| FATs | 1 × 12 sectors |
| Root entries | 512 (32 sectors) |
| Media byte | `F8` |
| First data sector | 45 (`0x5A00` = cluster 2) |
| Total sectors | **45 + clusters used** (3,852–4,044 on factory tapes; 4,044 is the most seen) |
| Volume serial | 4 random-looking bytes at `0x27`, different on every tape |
| Unused space | file slack is `0x00`; everything after the volume is raw `0xFF` (erased flash) |
| Trailer | 32 constant bytes at `0x1FFF00` on every tape: `045a0b990bc1e89f27f9974db8e61139a61b1c79a27615407c0666868c79afb1` |

The **boot sector, FAT and directory entries are not scrambled.** Only file contents are.

| Path | Location on factory tapes | Notes |
|---|---|---|
| `01/` (directory) | cluster 2 = `0x5A00` | its `..` entry points to cluster 2 (factory quirk, harmless) |
| `01/00.MP3` | **always `0x5C00`** (cluster 3) | 142–210 KB on the tapes seen |
| `RES.BIN` | right after the MP3 on factory tapes | 1.78–1.89 MB. **The TV finds it through its directory entry**, so it can live elsewhere (section 7) |

### 5.2 `00.MP3`

- File offset 0: **ID3v2.3 tag**, `49 44 33 03 00 00 00 00 00 16` (32 bytes in total).
- Then **MP3 frames**, header **`FF FB 38 C0`** = MPEG-1 Layer III, 48 kbps, 32 kHz, mono, no CRC,
  no padding, **216 bytes per frame** (36 ms each). Uses the bit reservoir. **No Xing/Info header.**
- The audio is always slightly **longer than the video**: 0.06–0.15 s on factory tapes.
- Every tape starts with a few seconds of identical silent frames (that's how the keystream was first recovered).

### 5.3 `RES.BIN` (fully understood)

Little-endian throughout.

| Offset | Size | Value |
|---|---|---|
| `0x00` | 4 | `"ANIM"` |
| `0x04` | 7 × u32 | `2`, **frame count n**, **payload length**, `1`, `4`, **title number**, `6` |
| `0x24` | 8 | tag, ASCII `T1-nnn` padded with zeros (n = title number, factory titles 0–32) |
| `0x2C` | 3 × u32 | `0`, **n**, **fps = 10** |
| `0x38` | 8 × n | frame table: (offset from payload start, size) per frame |
| after table | | payload: the JPEG frames, back to back |

Frames:

- **Baseline JPEG**, **4:4:4** (no chroma subsampling), **quality 90**, **optimized Huffman tables**,
  stored **128×160**. The TV shows them rotated as **160×128 landscape**.
- Segment order: `SOI`, `APP0` (JFIF, 16 bytes), `DQT` ×2, `SOF0`, `DHT` ×4 (DC0, AC0, DC1, AC1), `SOS`.
- Pillow (`quality=90, subsampling=0, optimize=True`) reproduces the factory header structure exactly.
  Rebuilding a factory tape from its own decoded content gives a **byte-identical image** apart from
  the 4-byte volume serial.
- Largest factory frame: **11,666 bytes**. Longest factory title: **34.9 s** (349 frames, T1-021).
- In the 4,628 factory frames that decode cleanly, the longest Huffman code is 14 bits.

---

## 6. The scrambling (cipher) findings

### 6.1 What it is

```
stored_byte = plain_byte XOR KS(flash_address)
```

- **XOR only**, so the same operation decrypts and encrypts.
- **KS depends only on the flash address**, and is the same on every tape and both board revisions
  (confirmed by the recovered model decoding every factory frame on all 19 dumps, section 6.6).
- It is **not** the JieLi "ENC" cipher from `jl-misctools` (CRC16 LFSR, poly `0x1021`, 32-byte blocks).
  Re-tested in Dec 2026: no 16-bit LFSR seed (8 bit-order/shift variants) and no byte-wise CRC16 table
  generator (CCITT, reflected CCITT, CRC16, CRC16/ARC) reproduces it. Berlekamp–Massey gives a linear
  complexity of only **~17 for bit 0** of the key bytes, but **~32 (random-like) for bits 1–7**. So the
  generator is structured, but not a plain LFSR. The real algorithm is still unknown, but the recovered
  tables make it unnecessary for decoding and encoding.

### 6.2 Base keystream (exact)

`ks_base_4k.bin` (4096 bytes) is the exact keystream for these addresses:

```
KS(a) = base[a & 0xFFF]     for a in 0x05C00–0x0FFFF   (verified on all 19 tapes)
                            and most of 0x18000–0x1FFFF (except 0x1C000–0x1C5FF, see 6.6)
```

How it was recovered:
1. All 19 tapes contain identical silent MP3 frames at the start of `00.MP3`.
2. The keystream turned out to repeat exactly every 4 KB in that region, and the frames repeat every
   216 bytes. XORing data 4 KB apart cancels the keystream and leaves `P[x] ^ P[x−8]`, which can be
   solved for the silent-frame plaintext.
3. The ID3 header and the `FF FB 38 C0` frame headers confirmed the result: 0 errors on every tape.

First bytes of the table:
```
000: ba 5e fa 9e 42 e5 82 26 8b 6d cb ad 13 f5 53 35
010: f9 1f bd db 81 e6 45 63 ca 6e 0a ae 52 f6 92 36
```

### 6.3 Structure inside the 4 KB table

- **Bits 0–2** of `KS(a)` depend only on `a & 0x7F` (the position in a 128-byte line).
- Boolean (ANF) analysis: **keystream bit *k* depends only on address bits 0…k+4**, and address bit
  *k*+4 appears on its own: the signature of carry-chain (adder) arithmetic on the address.
- **Across the 8 sectors (512 B each) of a 4 KB block**, only the top 3 bits change:
  ```
  KS(j + 512·s) = ( V[j] + 0x20 · k[j] · s ) XOR X[j]     (mod 256)
  j = 0..511, s = sector 0..7, k[j] ∈ {1, 3}
  ```
- Plain closed forms tested and ruled out: `(a·K + C) >> n`, `table[low bits] + K·(a >> n)`,
  `X[j] XOR (y + n·D)`, address XOR/add shifts of the table.

### 6.4 The keystream across 32 KB chunks

- Within a 32 KB chunk the keystream repeats every 4 KB (88% of byte pairs 4 KB apart are equal across
  the whole chip).
- Each chunk is the base table shifted by a whole number of **"steps"**. One step changes each byte by
  **±0x21 or ±0x1F**; differences between chunks are almost always **0x21, 0xE1 or 0x61**.
- Chunks with the same step count use the same keystream.

### 6.5 Full keystore (from 18 tapes of known plaintext)

The video frames gave enough known plaintext (JPEG headers are nearly identical in every frame, and a
strict Huffman decoder rejects wrong keys) to build a keystore for the whole chip. It started from a
collaborator's private keystore (RetroVisionMini, *not redistributed*) plus **154 corrections** from
this dump set.

- With today's keys, **4,628 of 4,986 factory frames (93%) decode perfectly**.
- Essentially every byte of the video area is covered by at least one perfectly decoding factory frame.

### 6.6 The fully recovered keystream (RandomMan25XX, "Real TV research handoff v0.2", Dec 2026)

An independent researcher, **RandomMan25XX**, recovered the whole keystream as **17 tables of 4 KB**
(`keystream_tables.bin`, 69,632 bytes, SHA-256 `112605fe…746352`) plus a short rule. For a flash address
`a`, with 32 KB chunk `c = a // 0x8000` and offset `off = a % 0x8000`:

1. If `c % 4 == 3` and `off` is in `0x4000–0x45FF`, `0x4700–0x473F`, or `0x4770–0x4777` (except `0x4775`),
   use the **previous chunk** (`c -= 1`). These are the "windows" at `0x1C000`, `0x3C000`, … every 128 KB.
2. Table group = `c // 4 + (c % 4 == 2)`, except chunks **14, 30, 46, 62 → groups 16, 0, 4, 8**.
3. `KS(a) = tables[group × 4096 + (a & 0xFFF)]`.

The rule is empirical (found from the data, not from firmware), but it holds up:

| Check (our own strict decoder, our 19 dumps) | Old keystore (v1.2) | Recovered model |
|---|---:|---:|
| Factory frames decoding perfectly | 4,879 / 5,263 | **5,263 / 5,263** |
| Tapes with every frame clean | 0 / 19 | **19 / 19** (incl. `tape18`, T1-000) |

- It differs from the old keystore in **24,807** key bytes, nearly all of them bytes the old keystore
  had flagged as uncertain (920 in the windows, 582 in `0xB0000–0xE0FFF`, the rest scattered).
- In the audio area it differs in exactly **39 bytes**, at `0x1C720–0x1C73F` and `0x1C770–0x1C777`
  (all but `0x1C775`). In a clip those land at **15.49–15.50 s**: the audio glitch in test G.
- The app (from 1.3) builds its keystream from these tables, verified byte-for-byte against RandomMan25XX's
  own `keystream()` function. The old per-byte keystore is no longer shipped.

**Correction.** Earlier versions of this document said the keystream "differs from tape to tape" in the
windows and in `0xB0000–0xE0FFF`. **That was wrong.** It was based on failing factory frames that sat
on bytes where other tapes' frames passed a strict JPEG check. A strict Huffman check can occasionally
pass bytes that are slightly wrong, so "another tape decodes here" did not prove the key was right. The
old keystore was simply wrong in those places. The layout workaround built on that idea (section 8,
"safe" layout) still works, because it kept video away from exactly the bytes that were wrong.

### 6.7 The audio area (cross-tape check)

In the audio area only the 4-byte MP3 frame headers were directly verified. Every tape's audio frames
sit at the same addresses, so a wrong key byte would make every tape click at the same frame. All 19
soundtracks decoded with the old keystore showed no shared noise burst; the 39 wrong bytes (above)
didn't show up because they are only ~0.03 s of audio and fell inside the frames' data, which FFmpeg
decodes without complaint. Both keystreams' audio is accepted by FFmpeg; whether the recovered one
removes the audible glitch on the TV is what test U checks.

## 7. How the TV reads a tape

Learned by flashing test images to a real tape (section 9):

| Behaviour | Evidence |
|---|---|
| **Each file is read as one solid run from its first cluster. The FAT chain is not followed.** | A layout that skipped blocks via the FAT chain broke within a few frames (test "v4"). |
| **The start cluster in the directory entry *is* used.** | `RES.BIN` moved to `0xE1A00` (not right after the MP3) plays (test G). |
| **Frames are read back to back by their sizes**, not by the offsets in the frame table. | Leaving gaps between frames (with correct offsets) stopped playback almost immediately (test B). |
| **The title number doesn't matter** for playback length. | Titles 900, 21 and 5 all stopped at the same spot (test A). |
| **Frames bigger than about 11.6 KB stop the TV.** | First flash with frames up to ~17 KB stopped right away; capping at the factory maximum fixed it. |
| **Bytes after a JPEG's end marker are ignored.** | "Tail" filler (zeros, then a second `FFD9`) plays fine (tests C–G). |
| **A JPEG comment (COM) segment after APP0 is skipped.** | "Seg" filler plays fine up to the tape-specific areas (tests D–G). |
| **Video reads don't starve the audio at normal loads.** | Test G's busiest 3/5/10-frame stretches use at most ~60% of what factory tapes demand, and the 13 s area is ordinary. |
| **A tape can hold at most 512 frames.** 512 plays; 513 or more and playback cuts out immediately. It's a fixed 512-entry frame list, not a byte limit on the header (506 frames = 4,104 B and 512 = 4,152 B both play). So the longest clip is **51.2 s at 10 fps**. | Tests K, L, I, N, O, Q, R, S, T |
| **Playback ends when the video ends**, even if the audio is longer. Long audio (60–100 s) itself is fine. | Tests M, P |
| **The fps field in the `RES.BIN` header is honoured.** At 5 fps, 512 frames last **102.4 s**. For other settings, see the playback timing in section 10. | Test P |
| **Damaged picture data = a glitch; damaged frame header or end marker = playback stops.** | Glitches at 0.9–1.0 s kept playing; damage to frame 40's header (test A) or the end of a frame (test D) stopped it. |
| **There is no play button and no loop.** Playback starts when a tape is inserted and stops at the last frame; the only way to replay is to pull the tape out and put it back. So a "loop" has to be stored on the tape: the app's **Repeat** option writes the clip N times in a row, within the 512-frame limit (for example a 5 s clip × 10 = 50 s). | User report (no play control on the TV); repeat images still to be tested |
| **Frames must be stored rotated (128×160).** | A test with frames rotated twice (160×128) showed garbage. |

---

## 8. Writing a custom tape

The encoder offers two layouts. Both use the recovered keystream (section 6.6) and the same audio:
`01/00.MP3` at `0x5C00`, ID3v2.3 (32 bytes), mono LAME MP3 (48 kbps at 32 kHz or 24 kbps at 16 kHz),
no Xing header and frame byte 3 set to `0xC0`. The encoder adds ~0.15 s of audio padding.
Video frames are back to back (offsets = running sum of sizes), ≤ 11,666 bytes each,
with at most **512 frames** and 2–10 fps in the header.

### 8.1 Safe layout (hardware-tested, test G)

1. **Video** `RES.BIN` starts at **`0xE1A00`**, past `0xB0000–0xE0FFF`. Clusters in between are left free
   (FAT entry 0). Everything stays one contiguous run.
2. **No byte the JPEG decoder reads may sit in** a window `0x1BF00–0x1D0FF` (every 128 KB, with a 256-byte
   margin). Where a frame would cross one, the frame before it is sized to end just short, then gets
   **tail filler**: zeros to the end of the window, then a second `FFD9`. A **beam search** (600 states)
   picks each frame's quality and where filler goes.
3. About **quality 80** for 30 s of video (≈1.15 MB of video space).
4. The audio must end before `0xB0000` (up to 116 s at 48 kbps or 232 s at 24 kbps).

These restrictions were workarounds for the old keystore's wrong bytes. With the recovered keystream
they're no longer needed, but this layout is what has been proven on a TV.

### 8.2 Compact layout (factory-style, new)

Exactly how factory tapes are built: **`RES.BIN` right after the MP3**, no gaps, no filler, the whole
chip (up to sector 4044). About **600 KB more room**: the same 30 s clip reaches **quality 90 with ~160 KB
spare** (safe layout: quality 80). It relies on the recovered keystream being right in the windows and in
`0xB0000–0xE0FFF`; factory tapes put their video there with these keys, and every factory frame decodes.
**Not yet tested on a TV** (test V).

## 9. Hardware test log

Clip: a 30 s music video (300 frames). All tests on the same physical tape.

| Test | What changed | Result on the TV | What it proved |
|---|---|---|---|
| 1st flash | 97 s clip, frames up to ~17 KB | Stopped right away | Frames must stay ≤ ~11.6 KB; clips ≤ 35 s |
| Vide 3 | 30 s, frames ≤ 6.5 KB | Played longer, stopped early; 1–2 glitched frames | |
| v4 "safe layout" | Files split around uncertain blocks via the FAT chain | Stopped within a few frames | **TV ignores the FAT chain** |
| A (title 21 / 5) | Only the title number changed | Both stopped at 4.0 s | Title irrelevant. Stop = frame 40, in window `0x5C000` |
| B "gap" | Gaps between frames, offsets in the table | Stopped right away | **TV reads frames by size, back to back** |
| C tail / seg | Filler inside frames (bug: frames rotated twice) | Garbled picture, ~10 s | Frames must be 128×160 |
| D tail | Tail filler, upright | Stopped ~6–7 s | Died in window `0x7C000` |
| D seg | COM-segment filler | Stopped ~10 s | Died in window `0x9C000` |
| F tail / seg | Guarded windows ±1 KB around `0x1C600` | Stopped ~10–11 s | The guard was too narrow (missed `0x1C000–0x1C1FF`) |
| **G tail** | **Full window guard + RES.BIN moved past `0xB0000–0xE0FFF`** | **Played all the way through.** One split-second audio glitch | **Custom video works.** Glitch = audio in window `0x1C000` |
| G seg | Same layout, COM filler | *(not reported yet)* | |
| G (follow-up) | Owner places the audio glitch "closer to 13 s" | – | The clip's own MP3 is clean at 12–14.5 s, factory soundtracks show no shared noise anywhere (see 6.7), and test G's read load at 13 s is ordinary. The only tape-variable audio is the window at 15.18–15.44 s, so it remains the prime suspect (timing by ear while watching can be off by ~2 s). |
| I (owner's clip) | **110 s** clip from the app's long mode | **Cut out as soon as it started** | The TV rejects something about long clips up front (not a scrambling problem, which would play for a while first). Suspects: frame count / table size (1,100 frames, 8.8 KB table vs factory max 349 / 2.8 KB) or audio size (~660 KB vs factory max ~210 KB). |
| **K** | Music video looped to **40 s, 400 frames** (table 3.2 KB), audio 40 s | **Played all 40 s** | Longer than any factory tape works. 400 frames is fine |
| **L** | **60 s, 600 frames** (table 4.8 KB), audio 60 s | **Cut out immediately** | Too many frames |
| **M** | **30 s video (300 frames) + 60 s audio** | **Played, stopped at 30 s** | 60 s of audio is accepted. **Playback ends when the video ends**, whatever the audio length |
| **N** | 505 frames (header + table = exactly 4,096 B) | **Played ~50 s, all the way** | |
| **O** | 506 frames (4,104 B) | **Played ~50 s, all the way** | **Not** a 4 KB header buffer. Limit is 507–600 frames |
| **Q** | 512 frames (4,152 B) | **Played all the way (~51 s)** | |
| **R** | 513 frames (4,160 B) | **Cut out immediately** | **The TV's frame list holds exactly 512 entries** |
| S | 569 frames (4,608 B = 9 × 512) | Cut out immediately | (consistent with the 512 limit) |
| T | 570 frames (4,616 B) | Cut out immediately | (consistent with the 512 limit) |
| **P** | **5 fps**, 300 frames = 60 s, audio 60 s | **Played the whole 60 s** | **The TV honours the fps field in the header.** If it ignored it, the video would have run at 10 fps and stopped at 30 s (playback ends with the video, test M) |
| J *(planned)* | The same clip at 5 fps | *(pending)* | Does the TV honour the fps field in the header? |
| H | G tail with the 1,568 audio bytes in `0x1C000–0x1C5FF` and `0x1C700–0x1C71F` scrambled with the plain 4 KB keystream | *(superseded, no need to flash)* | The recovered keystream shows the wrong audio bytes are at `0x1C720–0x1C777` instead, which H doesn't touch |
| U *(pending)* | Test G again (safe layout), built with the **recovered keystream**: differs from G in exactly the 39 audio bytes at `0x1C720–0x1C777` | | Expected: no audio glitch at ~15.5 s |
| V *(pending)* | Same clip, **compact layout** (factory-style, `RES.BIN` right after the MP3 at `0x32200`), quality 90 | | Expected: plays fully. If so, the windows and `0xB0000–0xE0FFF` are usable and compact becomes the default |

---

## 10. The app: Mini Verse Real TV Flasher

**Current version: 1.7.** A desktop app (Python) for **Windows, Linux (SteamOS included) and macOS** (Apple Silicon and Intel builds since 1.6; Mac files live in Documents/Mini Verse Real TV Flasher) with three parts:

- **Player:** opens a tape dump or encoded image like a media player, shown inside a retro TV. **Play tape**
  reads the tape in the reader (one checksummed pass over the part of the chip in use, ~30 s at ~68 KB/s;
  too slow to stream, since playback needs ~60 KB/s) and plays it, saving the read to `dumps/` under the tape's name. Rotates frames upright, plays the
  MP3 in sync, marks frames that fail the strict JPEG check, can export to MP4.
- **Encoder:** loads any video format (via ffmpeg), has a draggable in/out trimmer and crop/fit/stretch
  options, a **Tape view** preview that renders the clip exactly as it will be encoded (160×128 on the TV,
  same framing maths as the ffmpeg filters, chosen frame rate, browser JPEG at the expected quality), an
  optional **fade-out** (picture to black via ffmpeg `fade`, sound via `afade`, silent after the last frame),
  a **Volume** slider (10–100%, ffmpeg `volume` filter applied after `loudnorm`; checked: 50% = −6.0 dB, 25% = −12.0 dB),
  a **Repeat** option (2–10 times or "as many as fit": the frames are extracted once and stored N times,
  the audio is looped with ffmpeg `aloop` before MP3 encoding so the joins have no gap or click, verified
  with a sweep tone: each pass is exactly 96,000 samples at 32 kHz; a fade-out only applies to the last pass), fits quality to the tape, and builds the image with the **safe** (tested) or **compact**
  (factory-style, more room) layout from section 8, using the recovered keystream.
  - **Length** is limited to **512 frames** and **232 s** including repeats. The encoder keeps
    48 kbps audio through 116 s and switches to 24 kbps for longer clips.
  - **Auto** picks the smoothest setting from **10 down to 2 fps** that fits. You can also choose
    the frame rate manually. The encoder keeps the integer setting in the header and samples frames
    using a frame interval of `100 // fps` hundredths of a second. For example, at the 6 fps setting
    the TV shows a frame every 160 ms, so 512 frames last **81.92 s**. At 2 fps, the audio limit
    allows **464 frames**. The trimmer shows the expected quality and the limit for the chosen rate.
  - Picture quality can drop to 10 for long clips. At 90 s and 5 fps, the quality estimate was 55
    for real footage (music video, ~3.6 KB/frame at q80) and 25 for a busy test pattern.
    Earlier storage estimates for 60 s at 10 fps gave 40 and 13 respectively. That would take
    600 frames, exceeding the TV's 512-frame limit even if the bytes fit.
- **Flasher:** detects the tape through the RP2040, optionally **backs up** first (two reads compared;
  can be **skipped** with a checkbox), writes, verifies, retries, and tells you to **try the other
  breakout** if anything fails.
- **Back up a tape** (backup only, nothing written): reads the tape twice, checks the reads match, and
  names the file after what's on it. Your own encodes are recognized by content and named after the
  encoded file; factory tapes are named by their show code (`T1-011`) with a thumbnail and a box to type
  the show's name, which is remembered in `tape names.json` so later backups of that show are named
  automatically (`Saved by the Bell - backup 2026-12-07 0412.bin`).
- **Files** live in a **`Tape Files`** folder next to the program (`encoded/`, `backups/`, `dumps/`,
  `cache/`, `tape names.json`), or in your home folder if the program's folder can't be written.
  Versions before 1.3 kept them in `~/Mini Verse Real TV Flasher`; move anything you want to keep.
- **About:** version and credits (section 18).

Runs in **its own window**: pywebview with Edge WebView2 on Windows, and a bundled Qt WebEngine on Linux.
`--browser` opens it in your web browser instead, and it falls back to that automatically if no window
toolkit works.

**Builds:** one PyInstaller recipe (`miniverse.spec`) is used by `Build Windows exe.bat`, `build_linux.sh`
and the GitHub Actions workflow (`.github/workflows/build.yml`). The workflow builds **Windows x64** (zip)
and **Linux x64** (tar.gz, Ubuntu 22.04 base for wide compatibility) and creates a **draft release** with
both attached, either from the Actions tab (**Run workflow**, with a version box, default 1.5) or by pushing a
`v*` tag. The release text comes from `RELEASE_NOTES_v<version>.md`. The Linux build is trimmed to the Qt parts the web
engine needs, but it's still ~240 MB compressed because it carries a whole Chromium engine. On Linux,
flashing needs serial-port access (`uucp` group on SteamOS/Arch, `dialout` on Debian/Ubuntu), and the app
says so if the port is refused. The app ships `data/keystream_tables.bin` (RandomMan25XX's tables) instead of the old
per-byte keystore, which included a collaborator's private work and is no longer needed. RandomMan25XX's package
doesn't choose a license and asks to agree on licensing and credit before public redistribution, so
**check with RandomMan25XX before publishing a release that includes the tables.**

---

## 11. The TV main board

From a photo of an opened TV (another owner's):

| Part | Marking | Notes |
|---|---|---|
| U1 | **JL** logo, **AK26FP00119-51C8**, QFP-48 | JieLi SoC: the decoder, probably with built-in flash |
| U5 | **8002D**, SOIC-8 | audio power amplifier, **not** a flash chip |
| Y1 | 24.000 MHz | crystal |
| Pads | **DM**, (likely **DP**), **GND**, **VCC** | JieLi USB download/debug pads |
| J1 / J4 | FPC connectors | display and tape connector flex |
| Silk | `20260604_V1.6` | board revision/date |

**No external firmware flash to clip onto.** The firmware, and with it the full descrambling rule,
almost certainly lives inside the JieLi chip. It may be readable through the DM/DP pads with
**jl-uboot-tool** (not yet tried). A firmware dump would explain the tape-specific areas in section 6.6.

---

## 12. Dumps collected so far

19 distinct 2 MB tape images (18 new plus the original). `backup_20261205_144620.bin` is byte-identical
to `Saved_by_the_bell_1.bin`. Tapes 12–18 are **rev B** boards. `tape18` (T1-000) is laid out
differently and isn't used for key work yet.

| Image | 00.MP3 size | RES.BIN start | RES.BIN size |
|---|---|---|---|
| original (first dump) | 151,880 | `0x2AE00` | 1,882,632 |
| Saved_by_the_bell_1 | 148,208 | `0x2A000` | 1,870,442 |
| tape2 | 190,544 | `0x34600` | 1,817,086 |
| tape3 | 195,512 | `0x35800` | 1,841,331 |
| tape4 | 160,304 | `0x2D000` | 1,787,628 |
| tape5 | 209,768 | `0x39000` | 1,836,751 |
| tape6 | 153,392 | `0x2B400` | 1,885,850 |
| tape7 | 189,464 | `0x34200` | 1,801,892 |
| tape8 | 156,200 | `0x2C000` | 1,867,604 |
| tape9 | 142,160 | `0x28800` | 1,879,594 |
| tape10 | 168,296 | `0x2EE00` | 1,821,578 |
| tape11 | 175,640 | `0x30C00` | 1,822,215 |
| tape12 | 150,800 | `0x2AA00` | 1,855,885 |
| tape13 | 154,688 | `0x2BA00` | 1,840,231 |
| tape14 | 178,664 | `0x31600` | 1,855,235 |
| tape15 | 156,632 | `0x2C000` | 1,839,329 |
| tape16 | 156,200 | `0x2C000` | 1,807,814 |
| tape17 | 165,056 | `0x2E200` | 1,856,246 |
| tape18 | 166,568 | `0x2E800` | 1,803,287 |

---

## 13. Dead ends: things that are NOT true

These ate a lot of time, so they're listed here to save the next person:

- ❌ "DI isn't routed, so sealed tapes can't be read." DI is bridged to DO through R21.
- ❌ "The signals are on D+/D-/SBU." On rev A they are on the A5, A9 and B5 contacts.
- ❌ "Sealed tapes don't make contact." The failures were **upside-down insertion** and **a different pinout**.
- ❌ "It's the jl-misctools ENC cipher with some chip key." Every key and variant tested: no match.
- ❌ "Each tape has its own key." The keystream is identical on every tape and both board revisions.
- ❌ "**In some areas the keystream varies from tape to tape.**" Believed for a day; wrong. The old keystore
  was wrong there (section 6.6 correction).
- ❌ "If other tapes' frames decode strictly over a byte, its key is right." A strict JPEG check can pass
  slightly wrong bytes; use many independent frames, or better, a model that explains all of them.
- ❌ "The dumps have read errors." Two dumps of the same tape are byte-identical.
- ❌ "The TV follows the FAT chain." It reads each file as one solid run.
- ❌ "The TV uses the frame table's offsets." It reads frames back to back by size.
- ❌ "The title number sets the playback length." It doesn't.
- ❌ "The early stops come from uncertain key bytes in general." They came from the specific places
  where the old keystore was wrong: the windows and `0xB0000–0xE0FFF`.
- ❌ "Our JPEGs are malformed." Their structure matches the factory frames, and data rates are lower than
  factory tapes.
- ❌ Hand-built keystreams guessed sector by sector (stalled around 95%).

---

## 14. Open questions / next steps

- [ ] **Audio glitch at ~15.5 s**: explained by 39 wrong key bytes in the old keystore; test U checks the fix.
- [ ] **Compact layout on hardware** (test V). If it plays, make it the default.
- [x] ~~Find the rule for the windows and `0xB0000–0xE0FFF`~~: solved by RandomMan25XX's recovered keystream.
- [ ] Explain the low linear complexity of bit 0 of the keystream (section 6.1); it may lead to the
      generator.
- [ ] Confirm the rev B JEDEC ID (expected `C2 23 15`) and document the rev B pinout (section 2.4).
- [ ] Decide between "tail" and "seg" filler for good (tail is the current default and is proven).
- [ ] Optional: dump the TV firmware through the DM/DP pads with jl-uboot-tool. **Not possible through the
      TV's tape socket:** that socket only carries the SoC's SPI *master* lines to the tape (the SoC drives
      CS/CLK and powers the tape), while the firmware sits inside the JieLi chip. A breakout on the TV side
      could only *watch* the TV reading a tape (bus sniffing), not read the firmware.
- [ ] Clips shorter than ~15 s avoid the audio window completely; consider offering that as an option.
- [x] Long clips past 35 s play (test K, 40 s).
- [x] Frame limit found: **512 frames** (tests Q/R).
- [x] 5 fps works (test P): clips can reach 102.4 s.
- [ ] Flash a Repeat image (e.g. 5 s × 10) and confirm it plays all passes with no pause at the joins.
- [ ] Spot-check one of 6–9 fps on the TV (same header field, expected to work).
- [ ] Long clips cross more audio windows (~15, 37, 59, 81 s): confirm the glitches and fix them with test H's result.
 Long clips cross more
      audio windows (about every 21.8 s of audio: ~15, 37, 59, 81 s), so expect a glitch at each until the
      window issue is solved.

---

## 15. Suggested repository layout

```
mini-verse-real-tv-flasher/
├── .github/workflows/build.yml   Windows + Linux builds, draft release on v* tags (must be at the repo root)
├── README.md                 ← this document
├── LICENSE
├── app/                      Mini Verse Real TV Flasher (section 10)
│   ├── app.py
│   ├── core/                 tapefmt.py, media.py, flasher.py, tapefw.py
│   ├── web/                  UI (index.html, app.js, style.css, icon)
│   ├── data/                 keystream_tables.bin  (RandomMan25XX; check licensing before publishing)
│   ├── requirements.txt
│   ├── miniverse.spec       PyInstaller recipe shared by every build
│   ├── Build Windows exe.bat
│   ├── build_linux.sh
│   └── RELEASE_NOTES_v1.5.md
├── tools/
│   ├── tape_tool.py          PC-side reader/writer
│   └── tapefw.py             RP2040 MicroPython 2-wire SPI firmware (sent at runtime)
├── docs/
│   ├── hardware.md           section 2 + photos
│   ├── format.md             section 5
│   ├── cipher.md             section 6
│   ├── tv-behaviour.md       sections 7–9
│   └── tv-board.md           section 11
├── research/
│   ├── ks_base_4k.bin        exact 4 KB base keystream (section 6.2)
│   └── scripts/              analysis scripts
└── Images/                   board and wiring photos (your own)
```

**Do not commit tape dumps or decoded media** (see the legal note).

---

## 16. Wiring with the RP2040-Zero and breakout boards

The tapes have two types of chips and each have different wiring<br>
<img src="Images/Version 1.jpg" alt="Version 1" width="200"><br>
Version 1<br><br>

<img src="Images/Version 2.jpg" alt="Version 2" width="200"><br>
Version 2<br><br>

Version 1 breakout board<br>
<img src="Images/brake out board v1.jpg" alt="Version 1 breakout board" width="200"><br><br>

Tape orientation for version 1 breakout board<br>
<img src="Images/wireing for version 1.jpg" alt="Version 1 orientation" width="200"><br><br>

Version 2 breakout board<br>
<img src="Images/brake out board v2.jpg" alt="Version 2 breakout board" width="200"><br><br>

Tape orientation for version 2 breakout board<br>
<img src="Images/wiring for version 2.jpg" alt="Version 2 orientation" width="200"><br><br>

Wiring on the RP2040-Zero<br>
<img src="Images/pi zero.jpg" alt="RP2040-Zero wiring" width="200"><br><br>

`WAVESHARE_RP2040_ZERO-20260824-v1.29.0.uf2` is the firmware used on the RP2040-Zero.

**Amazon links:**<br>
RP2040-Zero - <https://a.co/d/00jnzTXN><br>
Breakout boards - <https://a.co/d/0dZuDpC0>

---

## 17. Legal note

The tape contents (audio, video, characters, show clips) and the Mini Verse / Real TV name and logo belong
to MGA Entertainment and the respective rights holders. The app's background uses their logo; if you publish
the app, consider whether you want to keep it (trademark). Publish the **tools, documentation and findings**, but **not** dumps or
decoded media. The 4 KB base keystream is a hardware/format fact, not media, and is fine to include.
The old per-byte keystore builds on a collaborator's private work: **don't publish it**. The recovered
keystream tables are RandomMan25XX's work: agree licensing and credit with them before public redistribution.
Reverse engineering for interoperability and personal use is the intent here. Check the rules where
you live if you plan to distribute anything beyond tools and documentation.

---

## 18. Credits

- **section9agent**: project lead: hardware reverse engineering, the no-solder reader, tape dumps, every
  hardware test, and the Mini Verse Real TV Flasher app.
- **External_Green6645**: hardware reverse engineering and tape dumping, plus research and collaboration on
  the tapes and their scrambling.
- **RandomMan25XX**: the fully recovered keystream (17-table model, "Real TV research handoff v0.2") that decodes
  every factory frame and makes the compact layout possible.

**AI disclaimer:** AI tools were used in this project: Claude (Anthropic) and ChatGPT (OpenAI) helped with research, code and documentation.
