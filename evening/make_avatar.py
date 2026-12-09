"""Make Сыроежкина's camera picture: a portrait (OpenAI images), an idle clip from it (Veo through OpenRouter), and a loop.

    .venv/bin/python -m evening.make_avatar portrait   # evening/avatar/portrait.png
    .venv/bin/python -m evening.make_avatar clip       # evening/avatar/clip.mp4, from the portrait
    .venv/bin/python -m evening.make_avatar loop       # evening/avatar/loop.mp4, played by OBS as the camera
    .venv/bin/python -m evening.make_avatar talk       # evening/avatar/talk.mp4: the same, talking, shown while she speaks
    .venv/bin/python -m evening.make_avatar wave       # evening/avatar/wave.png: a still of her waving goodbye, from the portrait
    .venv/bin/python -m evening.make_avatar obs        # OBS profile and scenes "Syroezhkina" for them, remote control on

The obs step needs OBS closed (it rewrites OBS's settings on exit) and OBS_WS_PASSWORD in .env: it turns on
OBS's WebSocket server with that password, so the agent can show the talking clip while she speaks.

Needs OPENAI_API_KEY and OPENROUTER_API_KEY (or OPENROUTER_API_KEY_DEBEDB_GMAIL, used first). Each step reuses what the previous one left, so a step can be redone alone.
"""

import base64
import json
import os
import subprocess
import sys
import time

import requests

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "avatar")
API = "https://api.openai.com/v1"
SIZE = (1280, 720)

PORTRAIT = (
    "Webcam-style head-and-shoulders portrait, 16:9, of a 13-year-old Soviet schoolgirl in 1980, in the look of a "
    "warm stylized 3D animated film (not photographic). Brown school dress with a black apron and a red pioneer "
    "scarf, neat dark-blond bob with straight bangs, large attentive eyes, a calm, composed, very precise "
    "expression with the faintest polite smile, like a top pupil who already knows the answer. She sits upright "
    "facing the camera, centered, eyes to the lens. Behind her, softly out of focus: a green classroom chalkboard "
    "with neat formulas, a globe on a shelf. Soft even daylight, gentle film grain, muted 1980s colors. "
    "No text, no logos."
)
MOTION = (
    "She sits still facing the camera like someone on a video call, waiting calmly: she blinks naturally twice, "
    "breathes softly, tilts her head very slightly and back, and gives one small polite smile. The camera does not "
    "move. No speech, no hand gestures, nothing else changes. The last frame matches the first."
)

WAVE = (
    "The same girl in the same place, same style, same clothes, same lighting and framing: she raises one hand "
    "beside her face and waves goodbye to the camera with an open palm, smiling warmly, eyes to the lens, as at the "
    "end of a video call. Nothing else changes. No text, no logos."
)

TALKING = (
    "She sits facing the camera like someone on a video call and talks calmly and politely to the people on the "
    "call: her lips and jaw move naturally as in ordinary speech, she blinks now and then, her head moves only a "
    "little, and her expression stays composed with the faintest smile. The camera does not move. No hand "
    "gestures, nothing else changes. The last frame matches the first, with her mouth closed."
)


def key():
    k = os.environ.get("OPENAI_API_KEY")
    if not k:
        sys.exit("OPENAI_API_KEY is not set (source ~/.bash_profile)")
    return {"Authorization": f"Bearer {k}"}


def portrait():
    r = requests.post(f"{API}/images/generations", headers=key(), timeout=300, json={
        "model": os.environ.get("AVATAR_IMAGE_MODEL", "gpt-image-2"), "prompt": PORTRAIT, "size": "1536x1024", "n": 1})
    if not r.ok:
        sys.exit(f"images: HTTP {r.status_code}: {r.text[:500]}")
    raw = os.path.join(HERE, "portrait-1536.png")
    with open(raw, "wb") as f:
        f.write(base64.b64decode(r.json()["data"][0]["b64_json"]))
    # Sora wants the reference picture at the clip's size exactly
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-vf",
                    f"scale={SIZE[0]}:-2,crop={SIZE[0]}:{SIZE[1]}", os.path.join(HERE, "portrait.png")], check=True)
    print(os.path.join(HERE, "portrait.png"))


def wave():
    """A still of her waving goodbye, edited from the portrait so she stays the same girl."""
    with open(os.path.join(HERE, "portrait-1536.png"), "rb") as f:
        r = requests.post(f"{API}/images/edits", headers=key(), timeout=300,
                          files={"image[]": ("portrait.png", f, "image/png")},
                          data={"model": os.environ.get("AVATAR_IMAGE_MODEL", "gpt-image-2"), "prompt": WAVE,
                                "size": "1536x1024", "n": 1})
    if not r.ok:
        sys.exit(f"images: HTTP {r.status_code}: {r.text[:500]}")
    raw = os.path.join(HERE, "wave-1536.png")
    with open(raw, "wb") as f:
        f.write(base64.b64decode(r.json()["data"][0]["b64_json"]))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-vf",
                    f"scale={SIZE[0]}:-2,crop={SIZE[0]}:{SIZE[1]}", os.path.join(HERE, "wave.png")], check=True)
    print(os.path.join(HERE, "wave.png"))


def clip(motion=MOTION, name="clip.mp4"):
    """An 8-second clip through OpenRouter's video API, starting and ending on the portrait, so it loops."""
    key = (os.environ.get("OPENROUTER_API_KEY_DEBEDB_GMAIL") or os.environ.get("OPENROUTER_API_KEY")
           or sys.exit("OPENROUTER_API_KEY is not set (source ~/.bash_profile)"))
    auth = {"Authorization": f"Bearer {key}"}
    with open(os.path.join(HERE, "portrait.png"), "rb") as f:
        frame = {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(f.read()).decode()}}
    r = requests.post("https://openrouter.ai/api/v1/videos", headers=auth, timeout=120, json={
        "model": os.environ.get("AVATAR_VIDEO_MODEL", "google/veo-3.1-fast"), "prompt": motion, "duration": 8,
        "resolution": "720p", "aspect_ratio": "16:9", "generate_audio": False,
        "frame_images": [{**frame, "frame_type": "first_frame"}, {**frame, "frame_type": "last_frame"}]})
    if not r.ok:
        sys.exit(f"videos: HTTP {r.status_code}: {r.text[:500]}")
    job = r.json()
    print("video job", job.get("id"))
    status = job
    while status.get("status") not in ("completed", "failed", "cancelled", "expired"):
        time.sleep(15)
        status = requests.get(job["polling_url"], headers=auth, timeout=60).json()
        print(status.get("status"))
    if status.get("status") != "completed":
        sys.exit("video failed: " + json.dumps(status)[:800])
    r = requests.get(status["unsigned_urls"][0], headers=auth, timeout=300)
    r.raise_for_status()
    with open(os.path.join(HERE, name), "wb") as f:
        f.write(r.content)
    print(os.path.join(HERE, name), status.get("usage") or "")


def loop(src="clip.mp4", out="loop.mp4"):
    """The clip starts and ends on the portrait, so it loops as it is: only the sound track is dropped."""
    src, out = os.path.join(HERE, src), os.path.join(HERE, out)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-an", "-c:v", "copy", out], check=True)
    print(out)


def talk():
    clip(TALKING, "clip-talk.mp4")
    loop("clip-talk.mp4", "talk.mp4")


def obs():
    """Add an OBS profile and scene collection, both "Syroezhkina", that play the loop at 1280x720; others are left alone."""
    root = os.path.expanduser("~/Library/Application Support/obs-studio/basic")
    profile = os.path.join(root, "profiles", "Syroezhkina")
    os.makedirs(profile, exist_ok=True)
    with open(os.path.join(profile, "basic.ini"), "w") as f:
        f.write("[General]\nName=Syroezhkina\n\n[Video]\nBaseCX=1280\nBaseCY=720\nOutputCX=1280\nOutputCY=720\n"
                "FPSType=1\nFPSInt=24\n")
    if subprocess.run(["pgrep", "-xq", "OBS"]).returncode == 0:
        sys.exit("quit OBS first: it rewrites its settings when it exits")
    password = os.environ.get("OBS_WS_PASSWORD") or sys.exit("OBS_WS_PASSWORD is not set in .env")
    from evening.talk import IDLE_SCENE, TALK_SCENE

    def media(name, path, restart):
        return {"name": name, "id": "ffmpeg_source", "versioned_id": "ffmpeg_source", "enabled": True,
                "settings": {"is_local_file": True, "local_file": path, "looping": True,
                             "restart_on_activate": restart, "close_when_inactive": False}}

    def scene(name, source):
        return {"name": name, "id": "scene", "versioned_id": "scene", "enabled": True,
                "settings": {"id_counter": 1, "items": [{"name": source, "id": 1, "visible": True, "pos": {"x": 0, "y": 0},
                                                         "scale": {"x": 1, "y": 1}, "align": 5, "bounds_type": 0}]}}

    collection = {
        "name": "Syroezhkina", "current_scene": IDLE_SCENE, "current_program_scene": IDLE_SCENE,
        "scene_order": [{"name": IDLE_SCENE}, {"name": TALK_SCENE}], "groups": [], "transitions": [],
        "sources": [media("loop", os.path.join(HERE, "loop.mp4"), False),
                    media("talk", os.path.join(HERE, "talk.mp4"), True),  # starts on the portrait each time she speaks
                    scene(IDLE_SCENE, "loop"), scene(TALK_SCENE, "talk")],
    }
    with open(os.path.join(root, "scenes", "Syroezhkina.json"), "w") as f:
        json.dump(collection, f, ensure_ascii=False, indent=1)
    ws = os.path.join(os.path.dirname(root), "plugin_config", "obs-websocket", "config.json")
    os.makedirs(os.path.dirname(ws), exist_ok=True)
    settings = json.load(open(ws)) if os.path.exists(ws) else {}
    settings.update(server_enabled=True, auth_required=True, server_password=password, server_port=4455)
    with open(ws, "w") as f:
        json.dump(settings, f, indent=1)
    print("open -a OBS --args --profile Syroezhkina --collection Syroezhkina --startvirtualcam")


if __name__ == "__main__":
    os.makedirs(HERE, exist_ok=True)
    {"portrait": portrait, "clip": clip, "loop": loop, "talk": talk, "wave": wave, "obs": obs}[sys.argv[1]]()
