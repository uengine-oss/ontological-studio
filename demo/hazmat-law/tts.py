#!/usr/bin/env python3
"""ElevenLabs 나레이션 — narration.json [{scene, text}] → narration/<scene>.mp3 + durations.json

    python3 tts.py --env-file <ELEVENLABS_API_KEY·VOICE_ID 가 든 파일> [--force]

목소리: 안치윤(VOICE_ID). 앞뒤 장면 문장을 previous_text / next_text 로 넘겨 억양이 이어지게 한다.
문장이 같으면 다시 만들지 않는다. 키 값은 출력하지 않는다.
"""
import argparse
import json
import os
import subprocess
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = "eleven_multilingual_v2"
SETTINGS = {"stability": 0.5, "similarity_boost": 0.75, "style": 0.0, "use_speaker_boost": True}


def env_value(path, name):
    for line in open(path):
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"{name} not found in {path}")


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True).stdout.strip()
    return round(float(out), 3)


def synth(key, voice, text, prev_text, next_text):
    body = {"text": text, "model_id": MODEL, "voice_settings": SETTINGS}
    if prev_text:
        body["previous_text"] = prev_text
    if next_text:
        body["next_text"] = next_text
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=mp3_44100_128",
        data=json.dumps(body).encode(), method="POST",
        headers={"xi-api-key": key, "content-type": "application/json", "accept": "audio/mpeg"})
    try:
        with urllib.request.urlopen(req, timeout=180) as res:
            return res.read()
    except urllib.error.HTTPError as err:
        raise SystemExit(f"ElevenLabs {err.code}: {err.read()[:300].decode('utf-8', 'ignore')}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", required=True)
    ap.add_argument("--script", default=os.path.join(HERE, "narration.json"))
    ap.add_argument("--out-dir", default=os.path.join(HERE, "narration"))
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    key, voice = env_value(a.env_file, "ELEVENLABS_API_KEY"), env_value(a.env_file, "VOICE_ID")
    scenes = [s for s in json.load(open(a.script)) if s.get("text")]
    os.makedirs(a.out_dir, exist_ok=True)
    stamp_path = os.path.join(a.out_dir, "texts.json")
    stamps = {} if a.force or not os.path.exists(stamp_path) else json.load(open(stamp_path))
    out = []
    for i, s in enumerate(scenes):
        sid, text = s["scene"], s["text"]
        path = os.path.join(a.out_dir, f"{sid}.mp3")
        if stamps.get(sid) != text or not os.path.exists(path):
            prev_text = scenes[i - 1]["text"] if i > 0 else None
            next_text = scenes[i + 1]["text"] if i + 1 < len(scenes) else None
            open(path, "wb").write(synth(key, voice, text, prev_text, next_text))
            stamps[sid] = text
            json.dump(stamps, open(stamp_path, "w"), ensure_ascii=False, indent=1)
            print(f"  {sid}: 생성")
        d = duration(path)
        out.append({"scene": sid, "file": f"{sid}.mp3", "duration": d, "chars": len(text)})
        print(f"{sid}  {d:6.2f}s  {len(text)}자")
    json.dump(out, open(os.path.join(a.out_dir, "durations.json"), "w"), ensure_ascii=False, indent=1)
    print(f"합계 {sum(x['duration'] for x in out):.1f}s")


if __name__ == "__main__":
    main()
