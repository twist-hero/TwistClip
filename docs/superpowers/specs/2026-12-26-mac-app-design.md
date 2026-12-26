# TwistClip for Mac

## Why
People with MacBooks visit twistclip.site and can only be offered a Windows file. They should get
the same app, with the same updates, without knowing what Python is.

## Goals
- `TwistClip-Mac-Apple.dmg` (Apple chip) and `TwistClip-Mac-Intel.dmg`, with Python and ffmpeg inside.
- One code base. Windows and Mac both update themselves from `main`, without asking.
- Every push is tested on Windows and on both kinds of Mac.
- Windows people notice nothing.

## Not now
- Apple signing and notarization (99 USD a year). The first start needs System Settings, Privacy &
  Security, Open Anyway. The website has to explain it.
- App Store, Linux, moving projects between a PC and a Mac.
- The website button stays hidden until a person has installed it on a real MacBook and made a clip.

## Approaches
1. **A real Mac app (chosen).** Download, drag, open. Most work.
2. An install command for Terminal. Little work, puts most people off.
3. An online version. Servers cost money and videos would leave people's computers.

## How it works
- `TwistClip.app` holds a small window (Swift, `setup/mac/`), Python, ffmpeg and a copy of the code.
  Nothing inside the app is ever written to, so its seal stays whole.
- On the first start the code is copied to `~/Library/Application Support/TwistClip App/app`. The name
  differs from the data folder `TWISTCLIP`, because Mac file names ignore capitals.
- The window runs `scripts/start_mac.py` from that copy: look for a new version, swap it in (and back
  when that fails), add new Python packages, start the server. It is part of the code, so it gets
  updates too. Extra packages go to `~/Library/Application Support/TwistClip App/packages`.
- A new DMG is only needed when Python, ffmpeg or the window changes, the same as on Windows.
- Saved keys: AES-256 with a check on top, through the Mac's own CommonCrypto. The key for it lives
  in the login Keychain. When the Keychain says no, nothing is saved in the open.
- Voice for faceless videos and dubbing: the Mac's `say`.
- Moving graphics: the same Node.js version as on Windows, with the hash checked.

## Testing
GitHub's Macs build the DMG, open the app from it, wait for the page, make a clip, install a pretend
update, and take a picture of the window. Windows runs the same tests on every push.
They cannot show how Apple's warning behaves after a real download: that needs a person.
