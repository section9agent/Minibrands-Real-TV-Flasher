#!/usr/bin/env bash
# Builds a standalone Linux version of Mini Verse Real TV Flasher (no Python needed to run the result).
# Result: dist/Mini Verse Real TV Flasher/Mini Verse Real TV Flasher  (keep the whole folder together)
# Your "Tape Files" folder next to the program (encodes, backups, dumps) is kept safe: it is moved aside
# while PyInstaller rebuilds the app folder, then put back (also if the build fails or is interrupted).
set -e
cd "$(dirname "$0")"
APPDIR="dist/Mini Verse Real TV Flasher"
SAFE="_saved_tape_files"

python3 -m pip install -r requirements.txt "pywebview[qt]" pyinstaller

restore() {
  if [ -d "$SAFE/Tape Files" ]; then
    mkdir -p "$APPDIR"
    if mv "$SAFE/Tape Files" "$APPDIR/"; then
      rmdir "$SAFE" 2>/dev/null || true
      echo "Your Tape Files folder is back next to the program."
    else
      echo "WARNING: could not put Tape Files back. It is safe in $SAFE/Tape Files - move it next to the program."
    fi
  fi
}

if [ -d "$SAFE/Tape Files" ]; then
  if [ -d "$APPDIR/Tape Files" ]; then
    echo "Found a 'Tape Files' folder in BOTH $SAFE and the app folder, left over from an earlier"
    echo "build that was interrupted. Please merge them by hand, then run this again. Nothing was changed."
    exit 1
  fi
  echo "Found Tape Files saved by an earlier interrupted build - they will be put back after building."
elif [ -d "$APPDIR/Tape Files" ]; then
  echo "Moving your Tape Files folder aside while building..."
  mkdir -p "$SAFE"
  mv "$APPDIR/Tape Files" "$SAFE/"
fi
trap restore EXIT

python3 -m PyInstaller --noconfirm --clean miniverse.spec
chmod +x "$APPDIR/Mini Verse Real TV Flasher"
echo
echo "Done: $APPDIR/Mini Verse Real TV Flasher"
