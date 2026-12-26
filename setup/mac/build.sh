#!/bin/bash
# Builds dist/TwistClip-Mac-Apple.dmg or dist/TwistClip-Mac-Intel.dmg, for the kind
# of Mac it runs on. Needs Apple's command line tools. GitHub's Macs run this too
# (.github/workflows/tests.yml).
#
# Build from a commit that is on main: an installed copy compares itself with main
# and updates to it the first time it starts.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
work="$root/build/mac"
app="$work/stage/TwistClip.app"
res="$app/Contents/Resources"
python_from="https://github.com/astral-sh/python-build-standalone/releases/download/20261215"
ffmpeg_from="https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1"

case "$(uname -m)" in
  arm64)
    name=Apple; target=arm64-apple-macos12.0; short=arm64
    python_file="cpython-3.12.16+20261215-aarch64-apple-darwin-install_only_stripped.tar.gz"
    python_sha=608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255
    ffmpeg_sha=8923876afa8db5585022d7860ec7e589af192f441c56793971276d450ed3bbfa
    ffprobe_sha=d986a8ec7b030899fe66a8a288ed809a3543338705a3ce178cfb85869c5d80be ;;
  x86_64)
    name=Intel; target=x86_64-apple-macos12.0; short=x64
    python_file="cpython-3.12.16+20261215-x86_64-apple-darwin-install_only_stripped.tar.gz"
    python_sha=c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995
    ffmpeg_sha=929b375c1182d956c51f7ac25e0b2b0411fb01f6f407aa15c9758efeb4242106
    ffprobe_sha=d4da574d6e2e197bd259b47d69cf262df9e312af24ad960444f6d806d3d4c186 ;;
  *) echo "This kind of Mac is not known: $(uname -m)"; exit 1 ;;
esac

get() { # get <address> <file> <sha256>
  if [ -f "$2" ] && echo "$3  $2" | shasum -a 256 -c - >/dev/null 2>&1; then return; fi
  curl -fsSL --retry 4 --retry-all-errors -o "$2" "$1"
  echo "$3  $2" | shasum -a 256 -c -
}

rm -rf "${work:?}/stage" "${work:?}/icon"
mkdir -p "$work/parts" "$work/icon/TwistClip.iconset" "$app/Contents/MacOS" "$res/ffmpeg" "$res/fonts" "$res/app" "$root/dist"

echo "== Python and ffmpeg"
get "$python_from/${python_file/+/%2B}" "$work/parts/python-$short.tar.gz" "$python_sha"
get "$ffmpeg_from/ffmpeg-darwin-$short.gz" "$work/parts/ffmpeg-$short.gz" "$ffmpeg_sha"
get "$ffmpeg_from/ffprobe-darwin-$short.gz" "$work/parts/ffprobe-$short.gz" "$ffprobe_sha"
tar -xzf "$work/parts/python-$short.tar.gz" -C "$res"
for tool in ffmpeg ffprobe; do
  gunzip -c "$work/parts/$tool-$short.gz" > "$res/ffmpeg/$tool"
  chmod 755 "$res/ffmpeg/$tool"
done
cp "$here/FFMPEG.txt" "$root/setup/licences/GPL-3.0.txt" "$res/ffmpeg/"
curl -fsSL --retry 4 --retry-all-errors -o "$res/ffmpeg/README.txt" "$ffmpeg_from/darwin-$short.README"

echo "== TwistClip itself"
# Only what is in git, as GitHub sends it, without what an update leaves out too.
git -C "$root" archive HEAD | tar -x -C "$res/app"
python="$res/python/bin/python3"
"$python" - "$res/app" "$(git -C "$root" rev-parse HEAD)" <<'PY'
import runpy, shutil, sys
from pathlib import Path
code = Path(sys.argv[1])
start = runpy.run_path(str(code / "scripts" / "start_mac.py"))
for item in list(code.iterdir()):
    if item.name in start["SKIP"] or item.name.startswith("_"):
        shutil.rmtree(item) if item.is_dir() else item.unlink()
(code / start["STAMP"]).write_text(sys.argv[2] + "\n", encoding="ascii")
(Path(sys.prefix) / start["MARKER"]).write_text(start["digest"](code / "pyproject.toml"), encoding="ascii")
PY

echo "== Python packages"
"$python" -c "import tomllib,sys; print('\n'.join(tomllib.load(open(sys.argv[1],'rb'))['project']['dependencies']))" "$res/app/pyproject.toml" > "$work/needs.txt"
PYTHONNOUSERSITE=1 "$python" -m pip install --disable-pip-version-check --no-input --no-warn-script-location --only-binary :all: -q -r "$work/needs.txt"
# TwistClip does not use these.
lib="$res/python/lib"
rm -rf "${lib:?}"/python3.12/{test,idlelib,tkinter,turtledemo,lib2to3,ensurepip}
rm -f "${lib:?}"/python3.12/lib-dynload/_tkinter*.so "${lib:?}"/python3.12/lib-dynload/_test*.so
# These small programs only work in the folder they were made in.
find "$res/python/bin" \( -type f -o -type l \) ! -name python3 ! -name python3.12 -delete
# Compiled now, so Python never writes into the app later.
find "$res" -name '*.pyc' -delete
"$python" -m compileall -q -j 4 --invalidation-mode unchecked-hash "$lib/python3.12"

echo "== The window"
swiftc -O -swift-version 5 -target "$target" -o "$app/Contents/MacOS/TwistClip" "$here/main.swift"
cp "$here/Info.plist" "$app/Contents/Info.plist"
number="$("$python" -c "import tomllib,sys; print(tomllib.load(open(sys.argv[1],'rb'))['project']['version'])" "$res/app/pyproject.toml")"
plutil -replace CFBundleShortVersionString -string "$number" "$app/Contents/Info.plist"
plutil -replace CFBundleVersion -string "$(git -C "$root" show -s --format=%cd --date=format:%Y%m%d.%H%M HEAD)" "$app/Contents/Info.plist"
for font in jakarta-400 jakarta-600 jakarta-700 sora-700; do cp "$root/apps/api/static/fonts/$font.ttf" "$res/fonts/"; done
swiftc -swift-version 5 -o "$work/icon/draw" "$here/icon.swift"
"$work/icon/draw" "$work/icon/icon.png"
for size in 16 32 128 256 512; do
  sips -z $size $size "$work/icon/icon.png" --out "$work/icon/TwistClip.iconset/icon_${size}x${size}.png" >/dev/null
  sips -z $((size * 2)) $((size * 2)) "$work/icon/icon.png" --out "$work/icon/TwistClip.iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns -o "$res/TwistClip.icns" "$work/icon/TwistClip.iconset"

echo "== Checks"
# Every program in the app must run on the oldest macOS that Info.plist promises.
"$python" -I "$here/check_parts.py" "$app" "$(plutil -extract LSMinimumSystemVersion raw "$app/Contents/Info.plist")"
"$res/ffmpeg/ffmpeg" -hide_banner -filters > "$work/filters.txt"
"$res/ffmpeg/ffmpeg" -hide_banner -encoders > "$work/encoders.txt"
for need in ass loudnorm zoompan sidechaincompress overlay; do
  grep -q " $need " "$work/filters.txt" || { echo "ffmpeg has no $need"; exit 1; }
done
for need in libx264 aac; do
  grep -q " $need " "$work/encoders.txt" || { echo "ffmpeg has no $need"; exit 1; }
done

echo "== One file"
# Not registered with Apple yet, so this only shows that nothing in the app was changed.
codesign --force --sign - --identifier site.twistclip.app "$app"
codesign --verify --strict "$app"
ln -s /Applications "$work/stage/Applications"
cp "$here/If your Mac blocks TwistClip.txt" "$work/stage/"
out="$root/dist/TwistClip-Mac-$name.dmg"
# Fill an empty disk first and pack it after that. "hdiutil create -srcfolder" does both at
# once, and hung for minutes on GitHub's Intel Macs.
disk="$work/disk.dmg"
inside="$work/disk"
rm -f "$disk" "$out"
mkdir -p "$inside"
size=$(($(du -sm "$work/stage" | cut -f1) * 12 / 10 + 40))
hdiutil create -size "${size}m" -fs HFS+ -volname TwistClip -type UDIF "$disk"
hdiutil attach "$disk" -nobrowse -noautoopen -mountpoint "$inside"
echo "Copying"
ditto "$work/stage" "$inside"
for try in 1 2 3 4 5; do
  hdiutil detach "$inside" && break
  [ $try != 5 ] || exit 1
  sleep 3
done
echo "Packing"
hdiutil convert "$disk" -format UDZO -o "$out"
rm -f "$disk"
echo "Made $out ($(($(stat -f %z "$out") / 1000000)) MB)"
shasum -a 256 "$out"
