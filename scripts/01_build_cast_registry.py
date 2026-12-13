import collections
import csv
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from lib.ue4_pak_utils import extract_pak_entry, parse_uasset_namemap, read_pak_directory

ALIASES = {
    "bha mahdi": "BhaMahdi",
    "bhamahdi": "BhaMahdi",
    "diesel_d": "DieselD",
    "dieseld": "DieselD",
    "uncle romulus": "Romulus",
    "romulus": "Romulus",
    "axltexeco": "AxelTexaco",
    "axeltexaco": "AxelTexaco",
    "factoryvoice": "Factory_Announcer",
    "factoryannouncer": "Factory_Announcer",
    "factory_announcer": "Factory_Announcer",
    "deepvoice": "DeepVoice_Terminal",
    "terminal": "DeepVoice_Terminal",
    "mavaater": "MaVaater",
    "masparker": "MaSparker",
    "jack2": "Jack",
    "elvis1": "Elvis",
    "preacher": "Preacher",
    "ben": "Preacher",
}

ROBOT_GROUPS = {"GROUP_ROBOTS", "Factory_Announcer", "DeepVoice_Terminal"}


def extract_real_speakers_from_pak() -> dict[str, str]:
    enc_buf, all_entries = read_pak_directory(config.ORIG_PAK)
    files = {
        k: v
        for k, v in all_entries.items()
        if "Content/Dialogue/Dialogues/" in k and (k.endswith(".uasset") or k.endswith(".uexp"))
    }
    audio_to_real = {}
    bases = sorted(set(k[:-7] for k in files if k.endswith(".uasset") and (k[:-7] + ".uexp") in files))
    with open(config.ORIG_PAK, "rb") as f:
        for base in bases:
            try:
                ua = extract_pak_entry(f, enc_buf, files[base + ".uasset"])
                ue = extract_pak_entry(f, enc_buf, files[base + ".uexp"])
                names = parse_uasset_namemap(ua)
            except Exception:
                continue
            for m in re.finditer(rb"MiasmaFMOD/Dialogue/[^/\x00]+/([^\x00]+)\.wav", ue):
                wav_name = m.group(1).decode("utf-8", errors="replace")
                pos_w = m.start()
                if pos_w >= 86:
                    ni, nn = struct.unpack_from("<ii", ue, pos_w - 86)
                    if nn == 0 and 0 <= ni < len(names):
                        cand = names[ni]
                        if cand not in ("None", "Default", "NameProperty", "StructProperty", "DataTableRowHandle"):
                            audio_to_real[wav_name] = cand
    return audio_to_real


def canon_group(real_spk: str, fmod_spk: str, source_uexp: str) -> str:
    if "DT_SystemicDialogue_" in source_uexp:
        dt = source_uexp.split("DT_SystemicDialogue_")[-1].split(".")[0].lower()
        if dt == "halligun":
            return "Halligun"
        if dt == "bodin":
            return "Bodin"
    s = real_spk or fmod_spk
    k = s.strip().lower()
    if k in ALIASES:
        return ALIASES[k]
    if fmod_spk in ("Broken_bot", "Terminal") or any(
        w in k
        for w in (
            "robot", "robo", "bot", "digger", "protocol", "t.r.s",
            "g-nine", "g-four", "aphrobyte", "amu7", "duckranger", "security",
        )
    ):
        if k != "diggs":
            return "GROUP_ROBOTS"
    if re.match(r"^(bandit|grabber|collector|arenathug|thug|frog|guard|soldier|raider|merc)\d*$", k):
        return "GROUP_ENEMIES"
    return s.strip()


def get_tier(cg: str, count: int) -> str:
    if cg in ("Elvis", "Diggs", "Jade", "BhaMahdi"):
        return "1_SQUAD"
    if cg in ("Vyse", "Bertha", "Halligun", "Bodin"):
        return "2_MERCHANT"
    if cg in ROBOT_GROUPS or cg in ("Codex_Narrator", "GROUP_ENEMIES"):
        return "5_SYSTEM"
    if cg in ("Beta", "DenPharless", "Faye", "Hera", "Tragul", "Stubbs", "AxelTexaco"):
        return "3_MAIN_STORY"
    if count >= 20 and cg not in ("BhaJett", "Clancy", "Caleb", "Hattie", "Deacon", "PHD", "Frank", "Georgia", "Pete", "Earle"):
        return "3_MAIN_STORY"
    if count >= 10:
        return "4_MAJOR_NPC"
    return "6_MINOR_NPC"


def main():
    mvm_tsv = os.path.join(config.TEXT_DIR, "master_voice_map.tsv")
    dam_tsv = os.path.join(config.TEXT_DIR, "dialogue_audio_map.tsv")
    out_map = os.path.join(config.TEXT_DIR, "real_speakers_map.tsv")

    audio_to_real = extract_real_speakers_from_pak()
    print(f"Extracted {len(audio_to_real)} AudioName -> RealSpeaker mappings from PAK.")

    with open(dam_tsv, encoding="utf-8-sig") as f:
        dam_src = {r["AudioName"]: r["SourceUexp"] for r in csv.DictReader(f, delimiter="\t")}
    with open(mvm_tsv, encoding="utf-8-sig") as f:
        mvm_rows = list(csv.DictReader(f, delimiter="\t"))

    groups = collections.defaultdict(list)
    for r in mvm_rows:
        an = r["AudioName"]
        real_spk = audio_to_real.get(an, "")
        cg = canon_group(real_spk, r["Speaker"], dam_src.get(an, ""))
        r["_RealSpeaker"] = real_spk
        r["_CanonGroup"] = cg
        groups[cg].append(r)

    with open(out_map, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["BankIdx1", "AudioName", "FMODSpeaker", "RealSpeaker", "CanonGroup", "Tier", "OrigDurationSec", "MaxDataBytes", "TextRU"])
        for r in mvm_rows:
            cg = r["_CanonGroup"]
            tier = get_tier(cg, len(groups[cg]))
            w.writerow([r["BankIdx1"], r["AudioName"], r["Speaker"], r["_RealSpeaker"], cg, tier, r["OrigDurationSec"], r["MaxDataBytes"], r["TextRU"]])

    print(f"Saved {out_map} ({len(mvm_rows)} rows, {len(groups)} canonical groups).")


if __name__ == "__main__":
    main()
