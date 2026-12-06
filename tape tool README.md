# Miniverse VHS tape reader/writer (no soldering)

## The thing that kept you stuck

The tape board has only 5 pads: `-  +  DO  CS  CLK`. The TV still has to *send* a read
command to the flash chip before the chip says anything. So the TV must send that command on
one of those 5 lines. The chip's DI pin (U3 pin 5) is joined to the **DO line through R21
(the "101" = 100 ohm resistor)**. That's JieLi's "2-wire SPI" mode: one data line carries
commands out and data back.

That's why:
* touching your DI wire to R21 gave `c22015`. Your DI wire and your DO wire were on the same line, with R21 keeping them from fighting.
* your friend could dump with only the 5 pads;
* there is no DI pin to find on the USB-C side. Gemini's "DI isn't routed to the connector" was half right.
  It doesn't need its own pin, because it shares the DO line.

A normal SPI tool (pico-serprog, flashrom, CH341A) expects separate DI and DO lines, so it can't talk to
a sealed tape. `tapefw.py` does the 2-wire protocol: it sends the command on the data line, lets go of
the line, then reads the reply on that same line. **You only need 3 GPIO wires + power.**

## What the tape's USB-C port probably is

From your photo, the tape's connector has only **6 solder legs**. That's a power-only 6-pin USB-C socket.
Each leg reaches these contacts:

| leg | USB-C contacts | label on your breakout (left column = A1..A12, right = B12..B1) |
|---|---|---|
| 1 | A1 + B12 | `GND` (top of left column) |
| 2 | A4 + B9  | `VCC` (4th in left column) |
| 3 | A5       | `A5` |
| 4 | B5       | `B5` (right column) |
| 5 | A9 + B4  | `VCC` (9th in left column) |
| 6 | A12 + B1 | `GND` (bottom of left column) |

So the tape's 5 signals are almost certainly on pins your breakout calls **GND, VCC, A5, B5**. That's
why probing D+/D-/SBU found nothing. Treat that table as a starting guess and confirm it with the meter checks below.

## Step 1. Check the breakout board (nothing plugged in, meter on 200 ohm)

Touch the meter between the two `GND` header pins at the top and bottom of the left column, then
between the two `VCC` pins of the left column.

* **Open / no reading**: good, the pins are separate.
* **Beeps / ~0 ohm**: the board joins those pins together. Then it **will short the tape's signals
  together** and can't work for this, so stop here. You'd need a breakout where every pin is separate. Tell me
  if this happens.

## Step 2. Find + and - (one time, using the tape you already opened)

1. Mark the top of the breakout and the top of the tape (Sharpie dot). **Always insert tapes this way.**
2. Push the open tape fully onto the breakout's male plug. Make sure the cassette shell isn't stopping it short.
3. Meter on 200 ohm. Put one probe on the tape's `-` pad and touch the 6 header pins from the
   table. Note which one reads about 0. Do the same for the `+` pad.
   (Optional: do DO, CS and CLK too. The scan below finds those anyway.)

If nothing reads about 0, flip the tape over and try again. Then use that orientation from now on.

## Step 3. Wire the RP2040-Zero (jumper wires only)

* header pin that matched `+` → **3V3** (never 5V)
* header pin that matched `-` → **GND**
* the other candidate pins → **GP0, GP1, GP2, GP3**, one each, in any order.

Leave any other pin unconnected. **Don't connect a pin you haven't identified to 3V3 or GND.**

## Step 4. Run it (Windows, in the folder with these files)

```
pip install pyserial
python tape_tool.py ping              (should print: OK tapefw 1)
python tape_tool.py scan 0 1 2 3      (tries every CS/CLK/DATA combo, saves the answer)
python tape_tool.py selftest          (checks the fast mode against the slow mode)
python tape_tool.py read tape1.bin    (reads twice and compares)
python tape_tool.py write tape1.bin   (backs the tape up first, asks before writing, verifies after)
```

* Close Thonny or any `mpremote` session first, because they lock the COM port. The tool finds the RP2040 by itself
  (or add `--port COM4`).
* Nothing needs to be copied to the RP2040. The stock MicroPython you already have is enough, and the tool
  sends `tapefw.py` to it each time.
* If `scan` finds nothing: reseat the tape, then try `python tape_tool.py --slow scan 0 1 2 3`.
  If `selftest` says MISMATCH, add `--delay 8` (or `--slow`) to your commands.
* Every `write` saves a `backup_YYYYMMDD_HHMMSS.bin` of the tape first.

## Closed tapes that say "ID ffffff"

`ffffff` means the data line has nothing driving it. So the chip either has no power or isn't seeing CS/CLK.
On a closed tape, the usual cause is that **the plug isn't fully seated**. The cassette shell can stop the
breakout's plug a millimetre short, so only some contacts touch. The open tape has no shell, so it seats fully.

1. `python tape_tool.py watch` shows the ID live, 10 times a second. Push the tape firmly onto the plug,
   tilt it slightly, and watch for `c22015 ANSWERING`. If it only answers while you press, the problem is
   insertion depth.
2. **Meter diode test (no need to open the tape).** Meter on the diode setting. Put the **red** probe on the
   breakout pin you use for `-` and touch the **black** probe to each of the other wired pins (`+` and the GP0–GP3 pins).
   A pin that reaches the chip reads about **0.4–0.7**. A pin that isn't connected reads **1** (open).
   Do it on the open tape first, then on a closed tape, and compare.
3. `read` and `write` now re-scan by themselves if a tape answers on different pins than the saved ones.

## What "reflash" can do today

* **Back up, restore and swap whole tapes:** yes. Copying an exact 2 MB image keeps the encrypted data at
  the same addresses. Also, the two tapes you dumped have the same scrambled bytes at the start of
  `00.MP3`, so the scrambling depends on position, not on the individual tape.
* **Your own video/audio:** still needs the scrambling solved. Note that it is **not** the jl-misctools
  "ENC" cipher Gemini focused on. I tried all 65,536 keys against the dump and none fit.
  The most useful thing now is clean dumps of several *different* tapes. They share the same scrambling
  at each address, so comparing them gives known-plaintext to work from.
