import os
import re
import struct
import sys
import soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from lib.ue4_pak_utils import build_pak, extract_pak_entry, parse_uasset_namemap, read_pak_directory


def main():
    mixed_durs = {}
    if os.path.isdir(config.MIXED_DIR):
        for fn in os.listdir(config.MIXED_DIR):
            if fn.endswith(".wav"):
                mixed_durs[fn[:-4]] = sf.info(os.path.join(config.MIXED_DIR, fn)).duration
    print(f"Loaded {len(mixed_durs)} mixed WAV durations.")

    enc_buf, all_entries = read_pak_directory(config.ORIG_PAK)
    dialogue_files = {
        k: v
        for k, v in all_entries.items()
        if k.startswith("Miasma/Content/Dialogue/Dialogues/") and k.endswith((".uasset", ".uexp"))
    }
    bases = sorted(
        set(k[:-7] for k in dialogue_files if k.endswith(".uasset") and (k[:-7] + ".uexp") in dialogue_files)
    )
    print(f"Scanning {len(bases)} dialogue assets in PAK...")

    pak_entries = []
    patched_assets = patched_nodes = 0

    with open(config.ORIG_PAK, "rb") as f:
        for base in bases:
            ua = extract_pak_entry(f, enc_buf, dialogue_files[base + ".uasset"])
            ue = bytearray(extract_pak_entry(f, enc_buf, dialogue_files[base + ".uexp"]))
            names = parse_uasset_namemap(ua)
            if "SoundDuration" not in names:
                continue
            sd_pat = struct.pack("<ii", names.index("SoundDuration"), 0)

            changed = False
            for m in re.finditer(rb"MiasmaFMOD/Dialogue/[^/\x00]+/([^\x00]+)\.wav", ue):
                an = m.group(1).decode("utf-8", errors="replace")
                if an not in mixed_durs:
                    continue
                sd_m = ue.find(sd_pat, m.start(), m.start() + 500)
                if sd_m < 0:
                    continue
                old_dur = struct.unpack_from("<f", ue, sd_m + 25)[0]
                if mixed_durs[an] + 0.10 > old_dur:
                    struct.pack_into("<f", ue, sd_m + 25, mixed_durs[an] + 0.20)
                    changed = True
                    patched_nodes += 1

            if changed:
                patched_assets += 1
                slash = base.rfind("/")
                pak_entries.append((base[: slash + 1], base[slash + 1 :] + ".uasset", ua))
                pak_entries.append((base[: slash + 1], base[slash + 1 :] + ".uexp", bytes(ue)))

    print(f"Patched assets: {patched_assets}, nodes: {patched_nodes}")
    if pak_entries:
        build_pak(pak_entries, config.OUT_PATCH_PAK)
        print(f"Built {config.OUT_PATCH_PAK} ({os.path.getsize(config.OUT_PATCH_PAK):,} bytes)")


if __name__ == "__main__":
    main()
