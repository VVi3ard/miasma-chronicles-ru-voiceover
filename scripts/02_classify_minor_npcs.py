import base64
import collections
import csv
import io
import json
import os
import sys
import time
import librosa
import numpy as np
import requests
import soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

MODEL = "gemini-3.5-flash-lite"
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"


def encode_wav_16k_b64(wav_path: str, max_sec: float = 4.5) -> str:
    y, sr = sf.read(wav_path, dtype="float32")
    if y.ndim > 1:
        y = y.mean(axis=1)
    if len(y) > int(sr * max_sec):
        y = y[: int(sr * max_sec)]
    if sr != 16000:
        y = librosa.resample(y, orig_sr=sr, target_sr=16000)
    buf = io.BytesIO()
    sf.write(buf, np.clip(y, -1.0, 1.0), 16000, format="WAV", subtype="PCM_16")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def main():
    map_tsv = os.path.join(config.TEXT_DIR, "real_speakers_map.tsv")
    out_json = os.path.join(config.TEXT_DIR, "minor_npc_genders.json")

    with open(map_tsv, encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))

    minor_groups = collections.defaultdict(list)
    for r in rows:
        if r["Tier"] == "6_MINOR_NPC":
            minor_groups[r["CanonGroup"]].append(r)

    cache = {}
    if os.path.exists(out_json):
        with open(out_json, encoding="utf-8") as f:
            cache = json.load(f)

    todo = []
    for cg, cgr in sorted(minor_groups.items()):
        if cg in cache:
            continue
        cands = []
        for r in cgr:
            wp = os.path.join(config.ORIG_WAV_DIR, f"{r['AudioName']}.wav")
            if os.path.exists(wp):
                dur = float(r["OrigDurationSec"])
                cands.append((0 if 2.0 <= dur <= 6.0 else 1, abs(dur - 3.5), wp))
        if cands:
            cands.sort(key=lambda x: (x[0], x[1]))
            todo.append((cg, cands[0][2]))

    print(f"Minor NPCs total={len(minor_groups)}, cached={len(cache)}, todo={len(todo)}")
    sess = requests.Session()
    batch_size = 12

    for i in range(0, len(todo), batch_size):
        chunk = todo[i : i + batch_size]
        parts = [
            {
                "text": (
                    "Listen to each speaker's voice clip carefully and classify each speaker as:\n"
                    '- "M" (male human voice, including high-pitched or emotional male)\n'
                    '- "F" (female human voice)\n'
                    '- "ROBOT" (robotic, synthetic, or heavily vocoded machine voice)\n'
                    "Return a JSON object mapping each Speaker name exactly to M, F, or ROBOT."
                )
            }
        ]
        for cg, wp in chunk:
            parts.append({"text": f"Speaker: {cg}"})
            parts.append({"inlineData": {"mimeType": "audio/wav", "data": encode_wav_16k_b64(wp)}})

        payload = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0},
        }
        resp = None
        for _ in range(4):
            r = sess.post(
                URL,
                headers={"x-goog-api-key": config.API_KEY, "Content-Type": "application/json"},
                json=payload,
                proxies=config.PROXIES,
                timeout=120,
            )
            if r.status_code == 429:
                time.sleep(15)
                continue
            r.raise_for_status()
            resp = r.json()
            break
        if resp is None:
            raise RuntimeError("Rate limit 429 after 4 retries")
        time.sleep(1.0)

        parsed = json.loads(resp["candidates"][0]["content"]["parts"][0]["text"])
        for cg, _ in chunk:
            val = str(parsed.get(cg, "M")).strip().upper()
            cache[cg] = val if val in ("M", "F", "ROBOT") else "M"

        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
        print(f"  Batch {i // batch_size + 1}/{(len(todo) + batch_size - 1) // batch_size}: {len(cache)}/{len(minor_groups)}")

    print("Classification summary:", dict(collections.Counter(cache.values())))


if __name__ == "__main__":
    main()
