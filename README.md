<p align="center">
  <a href="https://twistclip.site"><img src="docs/images/banner.webp" width="100%" alt="TwistClip. Long video in, short clips out. Three parts of one long video become three tall clips with captions."></a>
</p>

<p align="center">
  <a href="https://github.com/twist-hero/TwistClip/releases/latest/download/TwistClip-Setup.exe"><img src="docs/images/download-windows.webp" width="260" alt="Download for Windows 10 and 11"></a>
  <a href="https://github.com/twist-hero/TwistClip/releases/latest/download/TwistClip-Mac-Apple.dmg"><img src="docs/images/download-mac-apple.webp" width="260" alt="Download for a Mac with an Apple chip, M1 and newer"></a>
  <a href="https://github.com/twist-hero/TwistClip/releases/latest/download/TwistClip-Mac-Intel.dmg"><img src="docs/images/download-mac-intel.webp" width="260" alt="Download for a Mac with an Intel chip, macOS 12 and newer"></a>
</p>

TwistClip finds the best parts of a long video, cuts them to fit a phone and writes the captions. It is free, needs no
account and does the work on your own computer. See more on **[twistclip.site](https://twistclip.site)**.

<p align="center">
  <img src="docs/images/clips-moving.webp" width="640" alt="Three finished clips playing side by side, with captions and moving titles">
</p>

## From one long video to clips you can post

**1. Add a video.** Paste a link, upload a file, or pick one from Google Drive. Then choose the shape, the length and
the caption style. You see how it will look on a phone before anything is made.

<img src="docs/images/screen-options.webp" width="100%" alt="The Make clips page with a phone preview, the shapes and the clip lengths">

**2. Get the best parts.** Every clip has a score and the reason it was picked.

<img src="docs/images/screen-clips.webp" width="100%" alt="A project page with the found clips marked on the long video, and their scores">

**3. Make it yours.** Cut words, change captions, zoom, add music and moving titles. Then export it, or post it to
TikTok from the app.

<img src="docs/images/screen-editor.webp" width="100%" alt="The editor with caption styles on the left, the clip in the middle and the timeline below">

## Make a video without a camera

Type a topic. TwistClip writes the story, reads it aloud, draws the pictures and adds captions and music. Pick a look:

<img src="docs/images/faceless-looks.webp" width="100%" alt="Eight looks: comic stickman, creepy comic, cartoon, anime, cinematic, 3D clay, toy bricks and pixel art">

This part needs an AI that draws. Some are free every day, and the app shows you how to add one.

## Install it

- **Windows:** open `TwistClip-Setup.exe` and press **Install**. If Windows shows a blue warning, press **More info**, then **Run anyway**.
- **Mac:** open the `.dmg` and drag TwistClip to Applications. The first time, macOS blocks it: go to **System Settings**, **Privacy & Security** and press **Open Anyway**.

The warnings appear because TwistClip is not registered with Microsoft or Apple. New versions install by themselves when
you open the app.

## Questions

<details>
<summary><b>Is it really free?</b></summary><br>
Yes. There is no trial and no account. Some jobs can use AI services from other companies. Those need a key from that
company, and its own prices and limits apply.
</details>

<details>
<summary><b>Are my videos uploaded anywhere?</b></summary><br>
Cutting, captions and exporting happen on your computer. If you add an AI key, the app sends that company only what the
job needs, such as the sound for captions or the words for choosing clips.
</details>

<details>
<summary><b>Is there a watermark?</b></summary><br>
There is a small TwistClip logo in one corner. Swap it for your own name or logo under <b>Brand style</b>.
</details>

<details>
<summary><b>Which videos can I use?</b></summary><br>
A link, a Google Drive file, a live stream or a file such as MP4, MOV, MKV or WebM. Only use videos you own or have
permission to use.
</details>

Something not working? [Tell us here](https://github.com/twist-hero/TwistClip/issues).

## For developers

```powershell
python -m pip install -e .
python -m twistclip.cli serve
# open http://localhost:8080
```

You need Python 3.11 or newer and ffmpeg. The [developer guide](docs/DEVELOPER.md) covers the code, the commands, building
the setup files, updates and connecting AI agents over MCP.
