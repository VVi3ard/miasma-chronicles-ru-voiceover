import csv
import json
import os
import re
import subprocess
import sys
import zlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config


def clean_text(txt: str) -> str:
    t = re.sub(r"<[^>]+>", "", txt)
    t = " ".join(t.split())
    t = t.replace("М.Г.Р.", "Эм Гэ Эр")
    return t


def pick_voice(cg: str, cast_cfg: dict, minor_genders: dict) -> str:
    exact = cast_cfg["exact"]
    if cg in exact:
        return exact[cg]
    pools = cast_cfg["pools"]
    g = minor_genders.get(cg, "M")
    arr = pools.get(g) or pools["M"]
    return arr[zlib.crc32(cg.encode("utf-8")) % len(arr)]


def extract_wav(row: dict) -> dict:
    idx1 = row["BankIdx1"]
    aname = row["AudioName"]
    wav_p = os.path.join(config.ORIG_WAV_DIR, f"{aname}.wav")
    if not os.path.exists(wav_p):
        subprocess.run(
            [config.VGMSTREAM, "-s", idx1, "-o", wav_p, config.ORIG_DIALOGUE_BANK],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return row


def main():
    os.makedirs(config.ORIG_WAV_DIR, exist_ok=True)
    os.makedirs(config.JSONL_DIR, exist_ok=True)

    map_tsv = os.path.join(config.TEXT_DIR, "real_speakers_map.tsv")
    minor_json = os.path.join(config.TEXT_DIR, "minor_npc_genders.json")

    with open(config.CAST_CONFIG_PATH, encoding="utf-8") as f:
        cast_cfg = json.load(f)
    minor_genders = {}
    if os.path.exists(minor_json):
        with open(minor_json, encoding="utf-8") as f:
            minor_genders = json.load(f)

    with open(map_tsv, encoding="utf-8") as f:
        all_rows = list(csv.DictReader(f, delimiter="\t"))

    target_rows = [
        r for r in all_rows if r["CanonGroup"] != "Codex_Narrator" and clean_text(r["TextRU"])
    ]
    print(f"Extracting {len(target_rows)} original WAVs (8 workers)...")
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(extract_wav, r) for r in target_rows]
        for fut in as_completed(futs):
            fut.result()

    dp_rows = [r for r in target_rows if r["AudioName"].startswith("DP_")]
    bark_rows = [r for r in target_rows if not r["AudioName"].startswith("DP_")]

    by_loc = defaultdict(list)
    for r in dp_rows:
        parts = r["AudioName"].split("_")
        loc = parts[1] if len(parts) > 1 else "OTHER"
        by_loc[loc].append(r)

    ordered_locs = ["SED"] + sorted([k for k in by_loc if k != "SED"], key=lambda k: (-len(by_loc[k]), k))
    batches = []
    small_buf = []
    for loc in ordered_locs:
        items = sorted(by_loc[loc], key=lambda x: x["AudioName"])
        if len(items) >= 80:
            for start in range(0, len(items), 200):
                sub = items[start : start + 200]
                tag = f"{loc}_{start // 200 + 1}" if len(items) > 200 else loc
                batches.append((tag, sub))
        else:
            if len(small_buf) + len(items) > 200 and small_buf:
                batches.append((f"MISC_{len(batches) + 1}", small_buf))
                small_buf = []
            small_buf.extend(items)
    if small_buf:
        batches.append((f"MISC_{len(batches) + 1}", small_buf))

    bark_sorted = sorted(bark_rows, key=lambda x: x["AudioName"])
    for i, start in enumerate(range(0, len(bark_sorted), 200), 1):
        batches.append((f"BARKS_{i}", bark_sorted[start : start + 200]))

    with open(config.MANIFEST_TSV, "w", encoding="utf-8", newline="") as mf:
        w = csv.writer(mf, delimiter="\t")
        w.writerow(["BatchFile", "BankIdx1", "AudioName", "Speaker", "Voice", "OrigDurationSec", "TextClean"])

        for b_idx, (tag, items) in enumerate(batches, 1):
            fname = f"batch_{b_idx:02d}_{tag}_{len(items)}.jsonl"
            fpath = os.path.join(config.JSONL_DIR, fname)
            with open(fpath, "w", encoding="utf-8") as jf:
                for r in items:
                    voice = pick_voice(r["CanonGroup"], cast_cfg, minor_genders)
                    txt = clean_text(r["TextRU"])
                    obj = {
                        "key": r["AudioName"],
                        "request": {
                            "contents": [{"role": "user", "parts": [{"text": txt}]}],
                            "generationConfig": {
                                "responseModalities": ["AUDIO"],
                                "speechConfig": {
                                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}
                                },
                            },
                        },
                    }
                    jf.write(json.dumps(obj, ensure_ascii=False) + "\n")
                    w.writerow([fname, r["BankIdx1"], r["AudioName"], r["CanonGroup"], voice, r["OrigDurationSec"], txt])

    print(f"Created {len(batches)} JSONL batches in {config.JSONL_DIR}")


if __name__ == "__main__":
    main()
