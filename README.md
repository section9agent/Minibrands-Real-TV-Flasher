# Minibrands Real TV Flasher 1.0

Player, encoder and flasher for Miniverse / Mini Brands "Real TV" tapes. Put your own video on a sealed
tape, with no soldering.

## Get it
- **Windows:** download `Minibrands-Real-TV-Flasher-windows-x64.zip` from Releases, unzip it, and run
  `Minibrands Real TV Flasher.exe` inside. Keep the whole folder together.
- **Linux / SteamOS:** download `Minibrands-Real-TV-Flasher-linux-x64.tar.gz`, then:
  ```
  tar -xzf Minibrands-Real-TV-Flasher-linux-x64.tar.gz
  "./Minibrands Real TV Flasher/Minibrands Real TV Flasher"
  ```
  To use the flasher, your user needs access to the serial port (one time, then log out and back in):
  SteamOS / Arch: `sudo usermod -aG uucp $USER` · Ubuntu / Debian / Mint: `sudo usermod -aG dialout $USER`.
  On a Steam Deck, set a password first with `passwd` if you haven't.
- **From source:** Python 3.10+, `pip install -r requirements.txt`, then `python app.py`
  (Windows: double-click `Start Minibrands Real TV Flasher.bat`). `python app.py --browser` opens it in your
  web browser instead of its own window.

Your files are kept in a **`Minibrands Real TV Flasher`** folder in your home folder: `encoded/`, `dumps/`, `backups/`.

## Sections
- **Player:** open a tape dump or encoded image (`.bin`) and play it like a video, with audio. The strip under
  the screen shows clean frames in blue and damaged ones in pink; "Hide damaged frames" holds the last good
  frame instead. Export MP4 saves a normal video file.
- **Encoder:** pick any video (anything ffmpeg reads). Drag the handles (or use *Set start/end here*) to choose
  the clip, choose Fill / Fit / Stretch and the frame rate, and press **Encode**. It picks the best picture
  quality that fits and lays the files out so they avoid the parts of the chip where the scrambling differs
  from tape to tape.
  - Up to about 30 s looks like a factory tape (quality ~80).
  - **Long clips (experimental):** up to 110 s. Quality drops as the clip gets longer; **5 fps** halves the
    video size. Both are untested on the TV so far.
- **Flasher:** choose an image and press **Flash tape**. It finds the tape automatically on either breakout
  (scans GP0–GP3), optionally backs the tape up first (untick to skip), writes, and verifies every sector.
  If it can't find the tape or the write fails, it tells you to move the tape to the **other breakout**.

## Hardware
Waveshare RP2040-Zero with stock MicroPython, two USB-C breakouts (one per tape version), 3V3 / GND / GP0–GP3
wired to both. Close Thonny (or anything else using the board) before flashing.

## Build it yourself
- Windows: `Build Windows exe.bat`
- Linux: `./build_linux.sh`
- GitHub: `.github/workflows/build.yml` builds both on the Actions tab ("Run workflow"), and pushing a tag like
  `v1.0` also creates a **draft release** with both downloads attached.

All three use `minibrands.spec`.

## Good to know
- If the status chip says **"ffmpeg has no MP3 encoder"**, install a full ffmpeg and restart; the app prefers
  an ffmpeg on your PATH over the bundled one.
- Re-encoding a factory tape's own audio and frames reproduces the factory image byte-for-byte (apart from the
  random volume serial).
- `data/keystore.npz` builds on a collaborator's private RetroVision Mini keystore. **Keep the repository
  private** while it's included, and don't publish tape dumps or decoded media.
