# Mini Verse Real TV Flasher 1.6

**Put your own video on a sealed Mini Verse "Real TV" tape, with no soldering.**

A custom music video now plays all the way through on a real TV, and clips can run up to 102 seconds.

## What's new in 1.6

- **Mac support**: native apps for both kinds of Mac, **Apple Silicon** (M1 and newer) and **Intel**. The
  app opens in its own window (using macOS's built-in WebKit, so the download is small), the RP2040 reader
  works with no driver, and your files are kept in **Documents → Mini Verse Real TV Flasher**.
- **Repeat (loop)**: the TV has no play button and stops when the video ends, so the encoder can store
  your clip several times in a row: 2, 3, 4, 5, 6, 8 or 10 times, or **As many as fit** (fills the TV's
  512-frame limit). The sound is repeated before it is compressed, so the joins are seamless, and the
  picture is encoded once and reused. The fade-out only happens on the last pass. The timeline, Tape view
  and fit estimate all show the total length (for example `5.0 s × 10 = 50.0 s`).

## New in 1.5

- **Tape view in the encoder**: the preview shows exactly what will be encoded: 160×128 on the TV, with
  your Fill / Fit / Stretch choice, the chosen frame rate and (approximately) the picture quality.
  **Original** shows the source with a box marking what Fill keeps.
- **Fade out at the end**: fades the picture to black and the sound to silence over the last 1–3 seconds
  (2 s by default). The preview shows it too.

## New in 1.4

- **Now called Mini Verse Real TV Flasher** (it was mistakenly named after Mini Brands). The downloads are
  now `Mini-Verse-Real-TV-Flasher-windows-x64.zip` and `Mini-Verse-Real-TV-Flasher-linux-x64.tar.gz`.
- **Play a tape straight from the reader**: the Player's **Play tape** button reads the tape plugged into
  the RP2040 (about 30 s) and plays it, keeping the read as a named dump for instant replays.
- **New look**: the video plays inside a retro TV recolored to the app's theme, and the Mini Verse Real TV
  logo glows in the background sky.
- Rebuilding the exe keeps your **Tape Files** folder safe.

## New in 1.3

- **Fully recovered scrambling key** (thanks to **RandomMan25XX**): every factory frame now decodes, so the Player
  shows factory tapes perfectly, and the ~15 s audio glitch on custom tapes should be gone.
- **Two tape layouts:** **Safe** (the layout proven on a real TV) and **Compact** (factory-style, ~600 KB
  more room: a 30 s clip reaches top quality). Compact hasn't been tested on a TV yet.
- **Back up a tape**: a backup-only button that names the file after what's on the tape. Factory shows are
  named once and remembered; your own encodes are recognized automatically.
- **Files are kept next to the program** in a `Tape Files` folder (encoded, backups, dumps).
- **About** panel with credits.

## New in 1.2

- **Clips up to 102 seconds** (was 35). Hardware tests found the TV's real limits: at most **512 frames**
  per tape, and it **honours the frame rate** stored on the tape.
- **Auto frame rate:** keeps 10 fps up to 51.2 s, then lowers it just enough to fit (8 fps at 60 s, 5 fps
  at 100 s). Manual 10–5 fps too.
- The encoder never builds a tape the TV would reject (too many frames), and the trimmer shows the limit
  and the frame rate Auto will use.
- Linux builds alongside Windows, a clear message when Linux blocks the serial port, and a fallback to
  browser mode if the app window can't open.

## Downloads

| System | File | How to run |
|---|---|---|
| Windows 10 / 11 (64-bit) | `Mini-Verse-Real-TV-Flasher-windows-x64.zip` | Unzip, then run `Mini Verse Real TV Flasher.exe` inside the folder |
| Linux / SteamOS (64-bit) | `Mini-Verse-Real-TV-Flasher-linux-x64.tar.gz` | `tar -xzf` it, then run `Mini Verse Real TV Flasher` inside the folder |
| Mac with an M-series chip (M1, M2, M3, M4 and newer) | `Mini-Verse-Real-TV-Flasher-macos-M-series-Apple-Silicon.dmg` | Open it and drag the app to Applications |
| Mac with an Intel (x86) chip, macOS 11 or newer | `Mini-Verse-Real-TV-Flasher-macos-Intel-x86.dmg` | Open it and drag the app to Applications |

Not sure which Mac you have? Apple menu → **About This Mac**: "Chip: Apple M…" means Apple Silicon,
"Processor: … Intel" means Intel.

Keep the unpacked folder together; the program needs the files next to it. No Python or other installs
needed. The Linux build bundles its own web engine, so it's a big download (~240 MB).

**Linux / Steam Deck, one-time setup for flashing:** let your user open the serial port, then log out and
back in:

- SteamOS / Arch: `sudo usermod -aG uucp $USER`
- Ubuntu / Debian / Mint: `sudo usermod -aG dialout $USER`

(On a Steam Deck, set a password with `passwd` first if you haven't.)

**Mac, first launch:** the app isn't signed with a paid Apple developer certificate, so macOS blocks it the
first time. Try to open it once, then go to **System Settings → Privacy & Security**, scroll down and press
**Open Anyway**. You only need to do this once. Your files go in **Documents → Mini Verse Real TV Flasher**.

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
- **Clips up to 102 seconds.** The TV holds 512 frames per tape, so the **Auto frame rate** keeps factory
  10 fps up to 51.2 s, then lowers it just enough for longer clips: 8 fps at 60 s, 6 fps at 80 s, 5 fps at
  100 s. Manual frame rates from 10 to 5 fps are available too. Tested on a real TV at 10 and 5 fps.

### ⚡ Flasher
- Finds the tape on either breakout automatically and works with both tape revisions.
- Optional backup before writing (two reads compared), with a checkbox to skip it.
- Writes and **verifies every sector**, retrying if needed.
- Every error tells you what to try next (usually: move the tape to the other breakout).

### 🖥️ App
- Runs in **its own window** on Windows, Linux and macOS; `--browser` mode is still available.
- Synthwave look, because of course.

## Known issues

- **The Mac versions are new and haven't been tried on a real Mac yet.** They are built and started up
  automatically on GitHub's Macs, but please report anything odd (window, encoder, finding the reader).
- **Repeat hasn't been flashed to a real tape yet** (it plays correctly in the app's Player).

- **Compact layout is new and not yet tested on a TV.** Safe is the default until it is.
- Tapes encoded with earlier versions keep their audio glitch at ~15 s; re-encode them to get the fix.
- **The TV holds at most 512 frames per tape**; with more, playback cuts out immediately. The app never builds
  more than that.
- Longer clips are choppier (lower frame rate) and lower quality, since the same space holds more seconds.
- Longer clips may glitch each time the audio crosses one of the tape-specific spots (about every 22 s).
- A few frames per clip may be slightly lower quality where they have to squeeze between those spots.

## Tested on

- Real hardware: rev A tape, RP2040-Zero, MicroPython 1.29.0, test flashes A–G (see the research README's
  hardware test log).
- Builds: Windows x64, Linux x64 (Ubuntu 22.04 base), macOS Apple Silicon and macOS Intel (macOS 15)
  through GitHub Actions.

## Credits

- **section9agent**: project lead, hardware, testing and the app
- **External_Green6645**: hardware reverse engineering, tape dumping, research and collaboration
- **RandomMan25XX**: the fully recovered keystream
- Thanks also to the RetroVisionMini collaborator, whose keystore got custom video started.

**AI disclaimer:** AI tools were used in this project: Claude (Anthropic) and ChatGPT (OpenAI) helped with research, code and documentation.

## Please

Don't share tape dumps or decoded media from factory tapes; that content belongs to MGA and the rights
holders. Share your own creations and findings instead.
