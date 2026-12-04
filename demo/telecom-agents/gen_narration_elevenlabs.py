#!/usr/bin/env python3
"""ElevenLabs 나레이션 생성 — gen_narration_openai.py 와 같은 입출력.

입력: narration.json — [{"scene": 1, "text": "..."}, ...]
출력: <out-dir>/scene-NN.wav + <out-dir>/durations.json

    python3 gen_narration_elevenlabs.py --script narration.json --out-dir narration \
        --env-file ~/.config/ontological-demo/elevenlabs.env

키: env 파일의 ELEVENLABS_API_KEY (값은 출력하지 않는다). 기본 ~/.config/ontological-demo/elevenlabs.env
목소리: 안치윤(VOICE 상수). --voice-id 로 바꾸고, --voice-id env 면 env 파일의 VOICE_ID 를 쓴다.
앞뒤 장면 문장을 previous_text / next_text 로 넘겨 장면이 바뀔 때 억양이 끊기지 않게 한다.
이미 만든 장면은 문장이 같으면 다시 만들지 않는다(--force 로 전부 다시).
"""
import argparse
import hashlib
import json
import os
import subprocess
import urllib.error
import urllib.request

MODEL = "eleven_multilingual_v2"
SETTINGS = {"stability": 0.5, "similarity_boost": 0.75, "style": 0.0, "use_speaker_boost": True}


def env_value(path, name):
    with open(path) as f:
        for line in f:
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"{name} not found in {path}")


def duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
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
        data=json.dumps(body).encode("utf-8"),
        headers={"xi-api-key": key, "content-type": "application/json", "accept": "audio/mpeg"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as res:
            return res.read()
    except urllib.error.HTTPError as err:
        raise SystemExit(f"ElevenLabs {err.code}: {err.read()[:300].decode('utf-8', 'ignore')}")


VOICE = "1PdAOcPlPTz12RwMyFVp"  # 안치윤


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--env-file", default=os.path.expanduser("~/.config/ontological-demo/elevenlabs.env"))
    ap.add_argument("--voice-id", default=VOICE)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    key = env_value(a.env_file, "ELEVENLABS_API_KEY")
    voice = env_value(a.env_file, "VOICE_ID") if a.voice_id == "env" else a.voice_id
    scenes = sorted(json.load(open(a.script)), key=lambda s: s["scene"])
    os.makedirs(a.out_dir, exist_ok=True)
    stamp_path = os.path.join(a.out_dir, "texts.json")
    stamps = json.load(open(stamp_path)) if os.path.exists(stamp_path) and not a.force else {}

    durations = []
    for i, s in enumerate(scenes):
        n, text = s["scene"], s["text"]
        wav = os.path.join(a.out_dir, f"scene-{n:02d}.wav")
        digest = hashlib.sha256(f"{voice}|{MODEL}|{text}".encode()).hexdigest()
        if stamps.get(str(n)) != digest or not os.path.exists(wav):
            prev_text = scenes[i - 1]["text"] if i > 0 else ""
            next_text = scenes[i + 1]["text"] if i + 1 < len(scenes) else ""
            mp3 = wav[:-4] + ".mp3"
            with open(mp3, "wb") as f:
                f.write(synth(key, voice, text, prev_text, next_text))
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3, "-ar", "44100", "-ac", "1", wav], check=True)
            os.remove(mp3)
            stamps[str(n)] = digest
            json.dump(stamps, open(stamp_path, "w"))
            status = "생성"
        else:
            status = "재사용"
        d = duration(wav)
        durations.append({"scene": n, "duration": d, "file": os.path.basename(wav)})
        print(f"scene {n:02d}  {d:6.2f}s  {len(text):4d}자  {status}")

    json.dump(durations, open(os.path.join(a.out_dir, "durations.json"), "w"), ensure_ascii=False, indent=1)
    total = sum(d["duration"] for d in durations)
    print(f"합계 {total:.1f}s ({total / 60:.1f}분) · 평균 {sum(len(s['text']) for s in scenes) / total:.1f}자/초")


if __name__ == "__main__":
    main()
