#!/usr/bin/env bash
# Builds Mini Verse Real TV Flasher as a Mac app (no Python needed to run the result).
# The app is built for the Mac you run this on: Apple Silicon (M1 and newer) or Intel.
# Result: dist/Mini Verse Real TV Flasher.app   (drag it to Applications)
# Your tape files live in Documents/Mini Verse Real TV Flasher, so rebuilding never touches them.
set -e
cd "$(dirname "$0")"

python3 -m pip install -r requirements.txt pyinstaller
python3 -m PyInstaller --noconfirm --clean miniverse.spec
codesign --force --deep --sign - "dist/Mini Verse Real TV Flasher.app"
echo
echo "Done: dist/Mini Verse Real TV Flasher.app ($(uname -m))"
