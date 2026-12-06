# Miniverse / Mini Brands "Real TV" VHS Tape Research

Reverse engineering of the mini VHS tapes used by MGA's **Mini Brands / Miniverse "Real TV"** toy:
how to read and write **sealed** tapes with no soldering, what is stored on them, and how far the
scrambling of the media has been worked out.

> **Status (Dec 2026):** Reading, backing up, cloning and rewriting sealed tapes all **work** (tested on
> real hardware). The storage layout is known. The media **scrambling is partly solved**: the first 64 KB of
> the chip is fully descrambled, and the rule for the rest is narrowed down but not yet finished. So a
> decoder/encoder for custom video is **not ready yet**.

---

## Contents

1. [Quick summary](#1-quick-summary)
2. [Tape hardware](#2-tape-hardware)
3. [Reading tapes without soldering](#3-reading-tapes-without-soldering)
4. [The tool (`tape_tool.py` + `tapefw.py`)](#4-the-tool)
5. [What is stored on a tape](#5-what-is-stored-on-a-tape)
6. [The scrambling (cipher) findings](#6-the-scrambling-cipher-findings)
7. [The TV main board](#7-the-tv-main-board)
8. [Dumps collected so far](#8-dumps-collected-so-far)
9. [Dead ends: things that are NOT true](#9-dead-ends-things-that-are-not-true)
10. [Open questions / next steps](#10-open-questions--next-steps)
11. [Suggested repository layout](#11-suggested-repository-layout)
12. [Legal note](#12-legal-note)

---

## 1. Quick summary

| Topic | Finding |
|---|---|
| Storage chip | 2 MB SPI NOR flash: **Macronix MX25L1606E** (rev A, JEDEC ID `C2 20 15`) or **KH25V1606F** (rev B) |
| Bus | **2-wire (half-duplex) SPI**: the chip's DI and DO are joined by a 100 Ω resistor (R21), so one data line carries both directions |
| Connector | The tape has a **6-pin power-only USB-C socket** that carries the flash signals, **not USB** |
| Board revisions | **At least two**, with **different USB-C pinouts** |
| Reader | Waveshare **RP2040-Zero** running stock MicroPython + USB-C breakout(s) + Dupont wires. **No soldering.** |
| Filesystem | **FAT12**, unencrypted metadata. Files: `01/00.MP3` (audio) and `RES.BIN` (video) |
| Audio | ID3v2.3 tag (32 bytes), then MPEG-1 Layer III, **48 kbps, 32 kHz, mono**, 216-byte frames |
| Scrambling | **XOR with a keystream that depends only on flash address.** Same keystream on every tape. File data only; FAT area is plain. |
| Cloning | Works today: a byte-exact 2 MB image copied to any tape (same board revision) plays |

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
- **Different USB-C pinout from rev A.** Rev B tapes do **not** read on a breakout wired for rev A, and
  some contacts land on different signals.
- Same 5 pads (`−`, `+`, `DO`, `CS`, `CLK`) and the same R21 "101" DI↔DO bridge.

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

Which of A5 / A9 / B5 is DATA, CS and CLK doesn't matter: `tape_tool.py scan` finds it automatically.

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

---

## 4. The tool

Files: `tape_tool.py` (runs on the PC, needs `pip install pyserial`) and `tapefw.py` (runs on the RP2040).
Nothing is installed on the RP2040: `tape_tool.py` uploads `tapefw.py` into RAM through the MicroPython
raw REPL every time it connects.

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
  verifies every sector afterwards.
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
| Boot sector OEM | `MSDOS5.0` |
| Bytes/sector | 512 |
| Sectors/cluster | 1 |
| Reserved sectors | 1 |
| FATs | 1 × 12 sectors |
| Root entries | 512 (32 sectors) |
| First data sector | 45 (`0x5A00`) |
| Total sectors | 4021 |

The **boot sector, FAT and directory entries are not scrambled.** Only file contents are.

| Path | Location | Notes |
|---|---|---|
| `01/` (directory) | cluster 2 = `0x5A00` | |
| `01/00.MP3` | **always `0x5C00`** | 142–210 KB on the tapes seen |
| `RES.BIN` | right after the MP3 (`0x28800`–`0x39000` seen) | 1.78–1.89 MB, the video |

### 5.2 `00.MP3` (descrambled for the first 64 KB)

- File offset 0: **ID3v2.3 tag**, `49 44 33 03 00 00 00 00 00 16` (32 bytes in total).
- File offset 32 onward: **MP3 frames**, header **`FF FB 38 C0`** = MPEG-1 Layer III, 48 kbps, 32 kHz,
  mono, no CRC, no padding, **216 bytes per frame**.
- Every tape starts with a few seconds of silent frames. They are identical across tapes, which is what
  made recovering the keystream possible.

### 5.3 `RES.BIN` (partly understood)

- Starts with the ASCII magic **`ANIM`**.
- Fields seen in the header (offsets in bytes):
  - `0x00` `"ANIM"`
  - `0x04` 4 bytes, apparently `42 00 C0 40` (*tentative*)
  - `0x08` u32 LE frame count (e.g. `0xFC` = 252 on one tape)
  - `0x0C` u32 LE data size (e.g. `0x1CB1F4` = file size − `0x814` on the original tape, where the
    first frame sits at offset `0x814` = 2068)
- Then a frame table, then the frames. Earlier analysis (unverified) suggests **JPEG frames, 128×160**.
  This needs confirming once the keystream for those addresses is known.

---

## 6. The scrambling (cipher) findings

### 6.1 What it is

```
stored_byte = plain_byte XOR KS(flash_address)
```

- **XOR only**, so the same operation decrypts and encrypts.
- **KS depends only on the flash address**, not on the tape, not on the data, and not on earlier bytes.
- **Every tape uses the same keystream.** Byte-identical scrambled data appears across all 19 dumps
  wherever the plaintext matches.
- It is **not** the JieLi "ENC" cipher from `jl-misctools` (CRC16 LFSR, poly `0x1021`, 32-byte blocks):
  all 65,536 keys were tested against known plaintext in 2-, 4-, 8- and 32-byte blocks, with no match.

### 6.2 Base keystream (exact)

`ks_base_4k.bin` (4096 bytes) is the exact keystream for these addresses:

```
KS(a) = base[a & 0xFFF]     for a in 0x05C00–0x0FFFF   (verified on all 19 tapes)
                            and most of 0x18000–0x1FFFF (except 0x1C000–0x1C5FF, unexplained)
```

How it was recovered:
1. All 19 tapes contain identical silent MP3 frames at the start of `00.MP3`.
2. The keystream turned out to repeat exactly every 4 KB in that region, and the frames repeat every
   216 bytes. XORing data 4 KB apart cancels the keystream and leaves `P[x] ^ P[x−8]`, which can be
   solved for the silent-frame plaintext.
3. The ID3 header and the `FF FB 38 C0` frame headers confirmed the result. Checked against every frame
   header on all tapes in that range: 0 errors.

First bytes of the table:
```
000: ba 5e fa 9e 42 e5 82 26 8b 6d cb ad 13 f5 53 35
010: f9 1f bd db 81 e6 45 63 ca 6e 0a ae 52 f6 92 36
```

### 6.3 Structure inside the 4 KB table

- **Bits 0–2** of `KS(a)` depend only on `a & 0x7F` (the position in a 128-byte line).
- Boolean (ANF) analysis: **keystream bit *k* depends only on address bits 0…k+4**, and address bit
  *k*+4 appears on its own. That is the signature of carry-chain (adder) arithmetic on the address.
- **Across the 8 sectors (512 B each) of a 4 KB block**, only the top 3 bits change:
  ```
  KS(j + 512·s) = ( V[j] + 0x20 · k[j] · s ) XOR X[j]     (mod 256)
  j = 0..511, s = sector 0..7, k[j] ∈ {1, 3}
  ```
  This fits **all 512** positions (384 use step 1, 128 use step 3).
- Plain closed forms tested and ruled out: `(a·K + C) >> n`, `table[low bits] + K·(a >> n)`,
  `X[j] XOR (y + n·D)`, address XOR/add shifts of the table.

### 6.4 The keystream across 32 KB chunks

Measured with MP3 frame headers as known plaintext (addresses `0x00000`–`0x3FFFF`):

| 32 KB chunk | Address range | Same as base table? | Step count |
|---|---|---|---|
| 0 | `0x00000–0x07FFF` | yes | 0 |
| 1 | `0x08000–0x0FFFF` | yes | 0 |
| 2 | `0x10000–0x17FFF` | no | 1 |
| 3 | `0x18000–0x1FFFF` | yes (except `0x1C000–0x1C5FF`) | 0 |
| 4 | `0x20000–0x27FFF` | no | 1 |
| 5 | `0x28000–0x2FFFF` | no, **identical to chunk 2** | 1 |
| 6 | `0x30000–0x37FFF` | no | 2 |
| 7 | `0x38000–0x3FFFF` | no (little data) | 1 |

- **One step** changes each keystream byte by **±0x21 or ±0x1F** (±0x20 on the top bits, ±1 on the low
  bits). **Two steps** change it by **±0x42 or ±0x3E**.
- Within a chunk the keystream repeats every 4 KB.
- Chunks with the same step count use the same keystream where compared (chunks 2 and 5: 380/380 bytes
  identical).

### 6.5 What is still missing

1. **The step count for each 32 KB chunk** above `0x40000` (chunks 8–63), and the rule behind it.
2. **The exact per-byte effect of one step** (which byte positions get +0x21 versus −0x1F, and so on).
   Known plaintext there is sparse today (4 header bytes per 216-byte MP3 frame).
3. Known plaintext for `RES.BIN` (the JPEG frame headers should be identical in every frame) to extend
   coverage to the rest of the chip.

Once those are filled in, the full 2 MB keystream follows, and decoding, encoding and custom content
become straightforward.

---

## 7. The TV main board

From a photo of an opened TV (another owner's):

| Part | Marking | Notes |
|---|---|---|
| U1 | **JL** logo, **AK26FP00119-51C8**, QFP-48 | JieLi SoC: the decoder, probably with built-in flash |
| U5 | **8002D**, SOIC-8 | audio power amplifier, **not** a flash chip |
| Y1 | 24.000 MHz | crystal |
| Pads | **DM**, (likely **DP**), **GND**, **VCC** | JieLi USB download/debug pads |
| J1 / J4 | FPC connectors | display and tape connector flex |
| Silk | `20260604_V1.6` | board revision/date |

**No external firmware flash to clip onto.** The firmware, and with it the descrambling rule, almost
certainly lives inside the JieLi chip. It may be readable through the DM/DP pads with **jl-uboot-tool**
(not yet tried). A firmware dump would make the cipher trivial to finish.

---

## 8. Dumps collected so far

19 distinct 2 MB tape images (18 new plus the original). `backup_20261205_144620.bin` is byte-identical
to `Saved_by_the_bell_1.bin`.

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

*Recording which tapes are rev A and which are rev B would help.*

---

## 9. Dead ends: things that are NOT true

These ate a lot of time earlier, so they're listed here to save the next person:

- ❌ "DI isn't routed, so sealed tapes can't be read." DI is bridged to DO through R21. The tape reads
  fine in 2-wire mode.
- ❌ "The signals are on D+/D-/SBU." On rev A they are on the A5, A9 and B5 contacts, with power on the
  VCC/GND positions.
- ❌ "Sealed tapes don't make contact." The failures were **upside-down insertion** (rev A) and
  **a different pinout** (rev B).
- ❌ "It's the jl-misctools ENC cipher with some chip key." Every key was tested: no match.
- ❌ "Each tape has its own key." The keystream is identical on every tape.
- ❌ Hand-built keystreams guessed sector by sector (the earlier approach, which stalled around 95%).
  Use known-plaintext analysis like section 6.

---

## 10. Open questions / next steps

- [ ] Confirm the rev B JEDEC ID (expected `C2 23 15`) and document the rev B pinout (section 2.4).
- [ ] Work out the per-32 KB-chunk step rule (section 6.5) using `RES.BIN` JPEG headers as known plaintext.
- [ ] Fully describe the `RES.BIN` header, frame table and frame format.
- [ ] Explain the `0x1C000–0x1C5FF` exception.
- [ ] Optional shortcut: dump the TV firmware through the DM/DP pads with jl-uboot-tool.
- [ ] Then build: **decoder** (tape → MP3 + video), **encoder** (video/audio → tape image), and a
      desktop **app** with a video trimmer (any input format → clip that fits the tape → encode → write).

---

## 11. Suggested repository layout

```
miniverse-tape-tools/
├── README.md                 ← this document (or a shorter intro that links to docs/)
├── LICENSE
├── tools/
│   ├── tape_tool.py          PC-side reader/writer
│   ├── tapefw.py             RP2040 MicroPython 2-wire SPI firmware (sent at runtime)
│   └── README.md             wiring + usage (section 3 and 4)
├── docs/
│   ├── hardware.md           section 2 + photos
│   ├── format.md             section 5
│   ├── cipher.md             section 6
│   └── tv-board.md           section 7
├── research/
│   ├── ks_base_4k.bin        exact 4 KB base keystream (section 6.2)
│   └── scripts/              analysis scripts
└── images/                   board photos (your own)
```

**Do not commit tape dumps** (see below). Keep them local or share them privately.

---
## Wireing with the Pi Zero I used and the brake out boards I used

The tapes have two types of chips and each have different wireing<br>
<img src="Images/Version 1.jpg" alt="Version 1" width="200"><br>
Version 1<br><br>

<img src="Images/Version 2.jpg" alt="Version 1" width="200"><br>
Version 2<br><br>

Version 1 Brake out board<br>
<img src="Images/brake out board v1.jpg" alt="Version 1" width="200"><br><br>

tape orientation for version 1 brake out board<br>
<img src="Images/wireing for version 1.jpg" alt="Version 1" width="200"><br><br>

Version 2 Brake out board<br>
<img src="Images/brake out board v2.jpg" alt="Version 1" width="200"><br><br>

tape orientation for version 2 brake out board<br>
<img src="Images/wiring for version 2.jpg" alt="Version 1" width="200"><br><br>

Wireing on the Pi Zero<br>
<img src="Images/pi zero.jpg" alt="Version 1" width="200"><br><br>

WAVESHARE_RP2040_ZERO-20260824-v1.29.0.uf2 is the firmware used on the Pi Zero

**Amazon links:**<br>
Pi Zero - <https://a.co/d/00jnzTXN><br>
Brake out boards - <https://a.co/d/0dZuDpC0>

## 12. Legal note

The tape contents (audio, video, characters, show clips) are copyrighted by MGA Entertainment and the
respective rights holders. Publish the **tools, documentation and findings**, but **not** dumps or
decoded media. The keystream table is a hardware/format fact, not media, and is fine to include.
Reverse engineering for interoperability and personal use is the intent here. Check the rules where
you live if you plan to distribute anything beyond tools and documentation.
