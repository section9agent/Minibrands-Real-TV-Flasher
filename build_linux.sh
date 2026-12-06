#!/usr/bin/env bash
# Builds a standalone Linux version of Minibrands Real TV Flasher (no Python needed to run the result).
# Result: dist/Minibrands Real TV Flasher/Minibrands Real TV Flasher  (keep the whole folder together)
set -e
cd "$(dirname "$0")"
python3 -m pip install -r requirements.txt "pywebview[qt]" pyinstaller
python3 -m PyInstaller --noconfirm --clean minibrands.spec
chmod +x "dist/Minibrands Real TV Flasher/Minibrands Real TV Flasher"
echo
echo "Done: dist/Minibrands Real TV Flasher/Minibrands Real TV Flasher"
