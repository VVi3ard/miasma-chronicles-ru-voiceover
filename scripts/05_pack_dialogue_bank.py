import argparse
import csv
import os
import shutil
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
import soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from lib.audio_utils import mix_voiceover, spread_diff_to_pauses
from lib.fmod_utils import parse_fsb5_samples, rebuild_fsb5_section


def mix_item(item: tuple) -> tuple[int, str, str]:
    idx0, aname, orig_p, ru_p, mix_p, fg_gain, bg_low, remix = item
    if remix or not os.path.exists(mix_p):
        orig, _ = sf.read(orig_p, dtype="float32")
        if orig.ndim > 1:
            orig = orig.mean(axis=1)
        ru, _ = sf.read(ru_p, dtype="float32")
        if ru.ndim > 1:
            ru = ru.mean(axis=1)
        ru = spread_diff_to_pauses(ru, len(orig) / 48000.0, sr=48000, delay_s=0.10, max_add_s=1.0)
        mixed = mix_voiceover(orig, ru, delay_s=0.10, bg_start=0.85, bg_low=bg_low, fade_s=0.15, fg_gain=fg_gain)
        sf.write(mix_p, mixed, 48000, subtype="PCM_16")
    return idx0, aname, mix_p


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fg-gain", type=float, default=0.55)
    parser.add_argument("--bg-low", type=float, default=0.30)
    parser.add_argument("--remix", action="store_true")
    parser.add_argument("--deploy", action="store_true")
    args = parser.parse_args()

    fsb_cache = os.path.join(config.BUILD_DIR, "fsb_cache_all")
    all_fsb = os.path.join(config.BUILD_DIR, "patched_all.fsb")
    all_lst = os.path.join(config.BUILD_DIR, "patched_all.lst")
    dst_bank = os.path.join(config.BUILD_DIR, "Dialogue.bank")
    mvm_tsv = os.path.join(config.TEXT_DIR, "master_voice_map.tsv")

    os.makedirs(config.MIXED_DIR, exist_ok=True)
    os.makedirs(fsb_cache, exist_ok=True)
    os.makedirs(config.BUILD_DIR, exist_ok=True)

    tasks = []
    with open(mvm_tsv, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            aname = r["AudioName"]
            idx0 = int(r["BankIdx1"]) - 2
            if idx0 < 0:
                continue
            ru_p = os.path.join(config.RU_RAW_DIR, f"{aname}.wav")
            orig_p = os.path.join(config.ORIG_WAV_DIR, f"{aname}.wav")
            if os.path.exists(ru_p) and os.path.exists(orig_p):
                tasks.append((idx0, aname, orig_p, ru_p, os.path.join(config.MIXED_DIR, f"{aname}.wav"), args.fg_gain, args.bg_low, args.remix))

    print(f"Found {len(tasks)} ready RU tracks. Mixing (8 workers)...", flush=True)
    lst_entries = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for fut in as_completed([ex.submit(mix_item, t) for t in tasks]):
            lst_entries.append(fut.result())

    lst_entries.sort(key=lambda x: x[0])
    with open(all_lst, "w", encoding="utf-8") as f:
        for _, _, p in lst_entries:
            f.write(p + "\n")

    print(f"Encoding {len(lst_entries)} tracks via fsbankcl.exe...", flush=True)
    subprocess.run(
        [config.FSBANKCL, "-o", all_fsb, "-format", "vorbis", "-quality", "75", "-no_loop", "-thread_count", "8", all_lst],
        check=True,
        cwd=fsb_cache,
    )

    _, _, _, _, _, new_recs = parse_fsb5_samples(open(all_fsb, "rb").read())
    assert len(new_recs) == len(lst_entries)
    replacements = {idx0: rec for (idx0, _, _), rec in zip(lst_entries, new_recs)}

    bank = bytearray(open(config.ORIG_DIALOGUE_BANK, "rb").read())
    snd_pos = 284736
    assert bank[snd_pos : snd_pos + 4] == b"SND "
    (orig_snd_size,) = struct.unpack("<I", bank[snd_pos + 4 : snd_pos + 8])
    fsb_start = snd_pos + 8 + 24

    _, _, orig_names, _, _, all_recs = parse_fsb5_samples(bytes(bank[fsb_start:]))
    name_offs = struct.unpack_from(f"<{len(all_recs)}I", orig_names, 0)
    by_name = {}
    for i, noff in enumerate(name_offs):
        end = orig_names.find(b"\x00", noff)
        by_name.setdefault(orig_names[noff:end].decode("utf-8", errors="replace"), []).append(i)

    dup_count = 0
    for idx0, aname, _ in lst_entries:
        rec = replacements[idx0]
        for dup_i in by_name.get(aname, ()):
            if dup_i not in replacements:
                replacements[dup_i] = rec
                dup_count += 1
        for suf in ("_v2", "_v3"):
            for var_i in by_name.get(aname + suf, ()):
                if var_i not in replacements:
                    replacements[var_i] = rec
                    dup_count += 1
    print(f"Propagated replacements to {dup_count} duplicate/variant slots (total {len(replacements)}).")

    new_fsb, orig_fsb_len, delta_total = rebuild_fsb5_section(bytes(bank[fsb_start:]), replacements)
    new_bank = bytearray(bank[:fsb_start]) + new_fsb + bank[fsb_start + orig_fsb_len :]
    struct.pack_into("<I", new_bank, snd_pos + 4, orig_snd_size + delta_total)
    struct.pack_into("<I", new_bank, 4, len(new_bank) - 8)

    with open(dst_bank, "wb") as f:
        f.write(new_bank)
    print(f"Built {dst_bank} ({len(new_bank):,} bytes, delta={delta_total:+d})")

    if args.deploy:
        shutil.copy2(dst_bank, config.GAME_DIALOGUE_BANK)
        print(f"Deployed -> {config.GAME_DIALOGUE_BANK}")


if __name__ == "__main__":
    main()
