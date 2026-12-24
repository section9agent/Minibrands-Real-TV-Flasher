# Mini Verse Real TV Flasher 1.6

Player, encoder and flasher for Mini Verse "Real TV" tapes. Put your own video on a sealed
tape, with no soldering.

## Get it
- **Windows:** download `Mini-Verse-Real-TV-Flasher-windows-x64.zip` from Releases, unzip it, and run
  `Mini Verse Real TV Flasher.exe` inside. Keep the whole folder together.
- **Linux / SteamOS:** download `Mini-Verse-Real-TV-Flasher-linux-x64.tar.gz`, then:
  ```
  tar -xzf Mini-Verse-Real-TV-Flasher-linux-x64.tar.gz
  "./Mini Verse Real TV Flasher/Mini Verse Real TV Flasher"
  ```
  To use the flasher, your user needs access to the serial port (one time, then log out and back in):
  SteamOS / Arch: `sudo usermod -aG uucp $USER` · Ubuntu / Debian / Mint: `sudo usermod -aG dialout $USER`.
  On a Steam Deck, set a password first with `passwd` if you haven't.
- **Mac:** download `Mini-Verse-Real-TV-Flasher-macos-M-series-Apple-Silicon.dmg` (M-series Macs: M1, M2, M3, M4 and newer) or
  `Mini-Verse-Real-TV-Flasher-macos-Intel-x86.dmg` (Intel x86 Macs, macOS 11 or newer), open it and drag the app to Applications.
  The first time, macOS blocks it because it isn't signed with a paid Apple certificate: try to open it once,
  then **System Settings → Privacy & Security → Open Anyway**. The RP2040 reader needs no driver on a Mac.
- **From source:** Python 3.10+, `pip install -r requirements.txt`, then `python app.py`
  (Windows: double-click `Start Mini Verse Real TV Flasher.bat`). `python app.py --browser` opens it in your
  web browser instead of its own window.

Your files are kept in a **`Tape Files`** folder next to the program: `encoded/`, `backups/`, `dumps/`
(if that folder can't be written, the app uses `Mini Verse Real TV Flasher` in your home folder instead).
On a **Mac** they're always in **Documents → Mini Verse Real TV Flasher** (an app bundle isn't a good place
for your files).

## Sections
- **Player:** press **📼 Play tape** to read the tape in the reader (about 30 s) and play it, or open a tape
  dump / encoded image (`.bin`) and play it like a video, with audio, on the retro TV. The strip under
  the screen shows clean frames in blue and damaged ones in pink; "Hide damaged frames" holds the last good
  frame instead. Export MP4 saves a normal video file.
- **Encoder:** pick any video (anything ffmpeg reads). Drag the handles (or use *Set start/end here*) to choose
  the clip, choose Fill / Fit / Stretch, the frame rate, an optional fade-out and how many times to **Repeat** the clip (the TV has no play button, so repeating is the only way to loop), and press **Encode**. The
  **Tape view** preview shows exactly what will be encoded; **Original** shows the source video. It picks the best picture
  quality that fits. **Tape layout:** *Safe* is the layout proven on a real TV; *Compact* is factory-style
  with about 600 KB more room (higher quality), not yet tested on a TV.
  - Up to about 30 s looks like a factory tape (quality ~80).
  - **Longer clips:** up to **232 s**. **Auto** picks the smoothest setting from 10 down to 2 fps that fits
    the 512-frame limit. The encoder samples at the TV's playback rate for each setting. For example,
    6 fps plays at 6.25 fps and holds 81.92 s. Audio switches from 48 to 24 kbps above 116 s including repeats.
    Picture quality depends on how much space the frames need.
- **Back up a tape** (Flasher tab): reads the tape twice and saves it to `backups/`, named after what's on
  it. Name a factory show once and later backups of it are named automatically.
- **Flasher:** choose an image and press **Flash tape**. It finds the tape automatically on either breakout
  (scans GP0–GP3), optionally backs the tape up first (untick to skip), writes, and verifies every sector.
  If it can't find the tape or the write fails, it tells you to move the tape to the **other breakout**.

## Hardware
Waveshare RP2040-Zero with stock MicroPython, two USB-C breakouts (one per tape version), 3V3 / GND / GP0–GP3
wired to both. Close Thonny (or anything else using the board) before flashing.

## Build it yourself
- Windows: `Build Windows exe.bat`
- Linux: `./build_linux.sh`
- Mac: `./build_mac.sh` (builds for the Mac you run it on, Apple Silicon or Intel; result:
  `dist/Mini Verse Real TV Flasher.app`)

Rebuilding is safe for your files: the Windows and Linux scripts move the **Tape Files** folder next to the program aside while
PyInstaller rebuilds the app folder, then put it back (also if the build fails). If a build was interrupted,
the next run puts the saved folder back from `_saved_tape_files`.
- GitHub: `.github/workflows/build.yml` builds all four (Windows, Linux, Mac Apple Silicon, Mac Intel) and creates a **draft release** when you press "Run workflow"
  on the Actions tab (enter the version, default 1.6), or when you push a tag like `v1.6`. The release text
  comes from `RELEASE_NOTES_v<version>.md`; review the draft, then press Publish.

All of them use `miniverse.spec`.

## Good to know
- If the status chip says **"ffmpeg has no MP3 encoder"**, install a full ffmpeg and restart; the app prefers
  an ffmpeg on your PATH over the bundled one.
- Re-encoding a factory tape's own audio and frames reproduces the factory image byte-for-byte (apart from the
  random volume serial).
- `data/keystream_tables.bin` is RandomMan25XX's recovered keystream. Agree licensing and credit with them before
  publishing it, and don't publish tape dumps or decoded media.

## Credits
section9agent (project lead, hardware, testing, the app) · External_Green6645 (hardware reverse engineering, tape dumping, research) ·
RandomMan25XX (the fully recovered keystream).

**AI disclaimer:** AI tools were used in this project: Claude (Anthropic) and ChatGPT (OpenAI) helped with research, code and documentation.
