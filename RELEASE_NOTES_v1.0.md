# Minibrands Real TV Flasher 1.0

**Put your own video on a sealed Mini Brands / Miniverse "Real TV" tape, with no soldering.**

This is the first release. A custom 30-second music video now plays all the way through on a real TV.

## Downloads

| System | File | How to run |
|---|---|---|
| Windows 10 / 11 (64-bit) | `Minibrands-Real-TV-Flasher-windows-x64.zip` | Unzip, then run `Minibrands Real TV Flasher.exe` inside the folder |
| Linux / SteamOS (64-bit) | `Minibrands-Real-TV-Flasher-linux-x64.tar.gz` | `tar -xzf` it, then run `Minibrands Real TV Flasher` inside the folder |

Keep the unpacked folder together; the program needs the files next to it. No Python or other installs
needed. The Linux build bundles its own web engine, so it's a big download (~240 MB).

**Linux / Steam Deck, one-time setup for flashing:** let your user open the serial port, then log out and
back in:

- SteamOS / Arch: `sudo usermod -aG uucp $USER`
- Ubuntu / Debian / Mint: `sudo usermod -aG dialout $USER`

(On a Steam Deck, set a password with `passwd` first if you haven't.)

## What you need

- A **Waveshare RP2040-Zero** (or any RP2040 board) with stock **MicroPython**
- **Two USB-C breakout boards** (one per tape board revision) and some Dupont wires
- See the main README for wiring photos and pin mapping

## What's in it

### 🎞️ Player
- Opens tape dumps and encoded images and plays them with sound, frames turned upright.
- Marks damaged frames, with an option to hold the last good frame instead.
- Exports to MP4.

### 🎬 Encoder
- Takes **any video format** (via ffmpeg), with a draggable trimmer and Fill / Fit / Stretch framing.
- Picks the **best picture quality that fits** and builds a ready-to-flash 2 MB tape image.
- Uses the **safe layout** found through hardware testing: the video sits past the chip's tape-specific
  stretch (0xB0000–0xE0FFF), and every frame avoids the tape-specific window found every 128 KB.
- **Long clips (experimental):** up to 110 seconds, with a 10 fps (factory) or 5 fps option.

### ⚡ Flasher
- Finds the tape on either breakout automatically and works with both tape revisions.
- Optional backup before writing (two reads compared), with a checkbox to skip it.
- Writes and **verifies every sector**, retrying if needed.
- Every error tells you what to try next (usually: move the tape to the other breakout).

### 🖥️ App
- Runs in **its own window** on Windows and Linux; `--browser` mode is still available.
- Synthwave look, because of course.

## Known issues

- **A short audio glitch at about 15 seconds** into clips longer than ~15 s. The audio has to cross a spot
  on the chip where the scrambling differs from tape to tape. A fix is being tested.
- **Long clips (over 35 s) and 5 fps haven't been tested on a TV yet.** No factory tape is longer than
  34.9 s, and 5 fps only works if the TV reads the frame rate from the tape. Long clips may also glitch
  each time the audio crosses one of those spots, roughly every 22 seconds.
- A few frames per clip may be slightly lower quality where they have to squeeze between those spots.

## Tested on

- Real hardware: rev A tape, RP2040-Zero, MicroPython 1.29.0, test flashes A–G (see the research README's
  hardware test log).
- Builds: Windows x64 and Linux x64 (Ubuntu 22.04 base) through GitHub Actions.

## Thanks

To the RetroVisionMini collaborator, whose keystore and notes on the tape-specific windows made custom
video possible.

## Please

Don't share tape dumps or decoded media from factory tapes; that content belongs to MGA and the rights
holders. Share your own creations and findings instead.
