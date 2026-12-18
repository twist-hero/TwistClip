import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

FF = r"C:\Users\CLEMENT\AppData\Local\Programs\ffmpeg\ffmpeg-9.1-essentials_build\bin\ffmpeg.exe"
FP = r"C:\Users\CLEMENT\AppData\Local\Programs\ffmpeg\ffmpeg-9.1-essentials_build\bin\ffprobe.exe"
root = Path(tempfile.mkdtemp(prefix="tc-faceless-smoke-"))
os.environ["TWISTCLIP_DATA"] = str(root / "data")
os.environ["TWISTCLIP_FFMPEG"] = FF
os.environ["TWISTCLIP_FFPROBE"] = FP
os.environ["TWISTCLIP_WORKSPACE"] = "ws_smoke"
os.environ["TWISTCLIP_PLAN"] = "studio"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from twistclip import settings
from twistclip.domain.models import FacelessVideo
from twistclip.pipeline import faceless
from twistclip.store import db, repo

print("save:", settings.save_values({"pollinations_key": "test-key"}))
cfg = settings.refresh()
cfg.ensure_dirs()
db.migrate()
repo.ensure_workspace("ws_smoke", "Smoke", "studio")

img = root / "fake.jpg"
subprocess.run([FF, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=1:duration=1", "-frames:v", "1", str(img)], check=True)
wav = root / "fake.wav"
subprocess.run([FF, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1.3", "-ar", "48000", "-ac", "1", str(wav)], check=True)
img_bytes = img.read_bytes()
wav_bytes = wav.read_bytes()


def fake_chat(url, key, payload, timeout=60):
    return {"choices": [{"message": {"content": json.dumps({
        "title": "Smoke Test Video",
        "scenes": [
            {"narration": "This is the opening hook about a strange ocean secret.", "image_prompt": "ocean at night"},
            {"narration": "The middle scene reveals the twist everyone missed.", "image_prompt": "underwater ruins"},
            {"narration": "Save this video and follow for the next story.", "image_prompt": "glowing submarine"},
        ],
    })}}]}


def fake_get(url, key, timeout=180):
    print("GET", url[:120])
    return img_bytes, "image/jpeg"


def fake_post_bytes(url, key, payload, timeout=120):
    print("TTS", url, payload.get("voice"), len(payload.get("input", "")))
    return wav_bytes, "audio/wav"


faceless._http_post_json = fake_chat
faceless._http_get_bytes = fake_get
faceless._http_post_bytes = fake_post_bytes

spec = faceless.normalize_spec({
    "topic": "Why the ocean is still a mystery",
    "scenes": 3,
    "voice": "nova",
    "language": "en",
    "soundtrack": "thank-u",
    "look": "lego",
    "caption_style": "lime-pop",
    "extras": ["zoom-pan", "animated-scenes", "shake-glitch"],
    "ratio": "9:16",
    "short_side": 360,
    "name": "Ocean Mystery Test",
    "schedule_mode": "schedule",
    "schedule_at": db.now_ms() + 86_400_000,
    "integration_ids": [],
})
now = db.now_ms()
video = FacelessVideo(workspace_id="ws_smoke", title=spec["name"], topic=spec["topic"], status="queued", spec=spec, schedule_mode=spec["schedule_mode"], schedule_at=spec["schedule_at"], created_at=now, updated_at=now)
repo.insert_faceless_video(video)


def on_stage(stage, progress, message=""):
    print(f"STAGE {stage} {progress:.2f} {message}")


result = faceless.run_faceless_job({"video_id": video.id}, on_stage=on_stage)
print("RESULT:", json.dumps({k: result[k] for k in ("title", "url", "bytes", "duration_ms", "width", "height", "fps", "ratio", "extras", "script_source", "schedule")}, default=str))
print("SCENES:", [(s["start_ms"], s["end_ms"], s["audio_ms"]) for s in result["scenes"]])
print("CAPTIONS:", result["captions"])
row = repo.get_faceless_video(video.id)
print("DB:", row.status, row.video_path, row.title)
print("OUT:", root)
