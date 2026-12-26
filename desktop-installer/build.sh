#!/bin/bash
set -euo pipefail

desktop="$(cd "$(dirname "$0")" && pwd)"
workspace="$(cd "$desktop/.." && pwd)"
source_repo="${SG1_INSTALLER_SOURCE:-$workspace}"
out="${1:-$workspace/dist}"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
cd "$desktop"

work="$(mktemp -d)"
trap 'python3 -c "import shutil, sys; shutil.rmtree(sys.argv[1])" "$work"' EXIT
if [[ ${SG1_LOW_SPACE_BUILD:-0} == 1 ]]; then
  # V režimu s omezeným místem držíme mezipaměť jen pro jedno sestavení.
  export GOCACHE="$work/go-cache"
fi

# Přibalíme ověřený balíček pro instalaci s obnovou.
python3 build_recovery.py "$source_repo"
# Use the license from the same source archive as the embedded payload.
if [[ -f "$source_repo" ]]; then
  python3 - "$source_repo" "$work/LICENSE-ADDON.txt" <<'PYLICENSE'
import sys, tarfile
from pathlib import Path
with tarfile.open(sys.argv[1]) as archive:
    Path(sys.argv[2]).write_bytes(archive.extractfile("addon/LICENSE").read())
PYLICENSE
else
  cp "$source_repo/LICENSE" "$work/LICENSE-ADDON.txt"
fi
go test ./...

clear_build_cache() {
  if [[ ${SG1_LOW_SPACE_BUILD:-0} == 1 ]]; then
    go clean -cache
  fi
}
clear_build_cache
app="$work/SG1 Spoken Messages Installer.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp Info.plist "$app/Contents/Info.plist"
cp installer.icns "$app/Contents/Resources/installer.icns"
cp "$work/LICENSE-ADDON.txt" "$app/Contents/Resources/LICENSE-ADDON.txt"
cp retro-snapshot/RETRO-LICENSE.txt "$app/Contents/Resources/LICENSE-RETRO.txt"
cp README.md "$app/Contents/Resources/README.md"
for arch in arm64 amd64; do
  CGO_ENABLED=0 GOOS=darwin GOARCH=$arch go build -trimpath -ldflags '-s -w' -o "$work/mac-$arch" .
  clear_build_cache
done
lipo -create "$work/mac-arm64" "$work/mac-amd64" -output "$app/Contents/MacOS/sg1-server"
/usr/bin/clang -fobjc-arc -fblocks -arch arm64 -arch x86_64 -mmacosx-version-min=12.0 -framework AppKit -framework WebKit macos/Launcher.m -o "$app/Contents/MacOS/sg1-installer"
codesign --force --sign - "$app/Contents/MacOS/sg1-server"
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"
ditto -c -k --keepParent "$app" "$out/SG1-Spoken-Messages-Desktop-macOS-1.15-beta.zip"

go run github.com/tc-hib/go-winres@v0.3.3 simply --arch amd64,arm64 --icon icon.png --manifest gui --product-name "SG1 Spoken Messages Installer" --product-version 1.15.0.0
for arch in amd64 arm64; do
  mkdir -p "$work/windows-$arch"
  CGO_ENABLED=0 GOOS=windows GOARCH=$arch go build -trimpath -ldflags '-s -w -H windowsgui' \
    -o "$work/windows-$arch/SG1 Spoken Messages Installer.exe" .
  cp "$work/LICENSE-ADDON.txt" "$work/windows-$arch/LICENSE-ADDON.txt"
  cp retro-snapshot/RETRO-LICENSE.txt "$work/windows-$arch/LICENSE-RETRO.txt"
  cp README.md "$work/windows-$arch/README.md"
  ditto -c -k "$work/windows-$arch" "$out/SG1-Spoken-Messages-Desktop-Windows-$arch-1.15-beta.zip"
  clear_build_cache
done
