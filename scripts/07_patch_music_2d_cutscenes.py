import argparse
import os
import shutil
import struct
import subprocess
import sys
import librosa
import numpy as np
import soundfile as sf
from scipy.signal import correlate

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from lib.audio_utils import apply_duck, spread_diff_to_pauses
from lib.fmod_utils import parse_fsb5_samples, rebuild_fsb5_section


def detect_timings_from_oggs(center: np.ndarray, sr: int, ogg_paths: list[tuple[int, str]]):
    hop = 480
    mel_c = librosa.power_to_db(
        librosa.feature.melspectrogram(y=center, sr=sr, n_fft=2048, hop_length=hop, n_mels=32, fmin=200, fmax=4000)
    )
    mel_c = (mel_c - mel_c.mean(axis=0, keepdims=True)) / (mel_c.std(axis=0, keepdims=True) + 1e-6)

    cur_min = 0
    timings = []
    for idx, p in ogg_paths:
        x, xsr = sf.read(p, dtype="float32")
        if x.ndim > 1:
            x = x.mean(axis=1)
        if xsr != sr:
            x = librosa.resample(x, orig_sr=xsr, target_sr=sr)
        mel_x = librosa.power_to_db(
            librosa.feature.melspectrogram(y=x, sr=sr, n_fft=2048, hop_length=hop, n_mels=32, fmin=200, fmax=4000)
        )
        mel_x = (mel_x - mel_x.mean(axis=0, keepdims=True)) / (mel_x.std(axis=0, keepdims=True) + 1e-6)
        t_len = mel_x.shape[1]
        w_end = min(mel_c.shape[1], cur_min + 2500 + t_len)
        sub_c = mel_c[:, cur_min:w_end]
        scores = np.zeros(sub_c.shape[1] - t_len + 1, dtype=np.float32)
        for b in range(32):
            scores += correlate(sub_c[b], mel_x[b], mode="valid", method="fft")
        scores /= 32 * t_len
        best_rel = int(np.argmax(scores))
        st_f = cur_min + best_rel
        timings.append((idx, st_f * hop / sr, len(x) / sr, float(scores[best_rel])))
        cur_min = st_f + int(t_len * 0.8)
    return timings


def mix_6ch(src_wav: str, out_wav: str, timings, ru_wav_fn, expected_samples: int):
    data, sr = sf.read(src_wav, dtype="float32")
    assert sr == 48000 and data.shape == (expected_samples, 6)
    n_samples = data.shape[0]
    env_fc = np.ones(n_samples, dtype=np.float32)
    env_bg = np.ones(n_samples, dtype=np.float32)
    ru_fc = np.zeros(n_samples, dtype=np.float32)

    fade_n = int(0.15 * sr)
    prev_end_s = 0.0
    prev_s1 = 0
    for k, (idx, st_s, orig_dur, sc) in enumerate(timings):
        ru, rsr = sf.read(ru_wav_fn(idx), dtype="float32")
        if ru.ndim > 1:
            ru = ru.mean(axis=1)
        if rsr != sr:
            ru = librosa.resample(ru, orig_sr=rsr, target_sr=sr)
        ru_trim, _ = librosa.effects.trim(ru, top_db=32)
        place_s = max(st_s + 0.05, prev_end_s + 0.15) if k > 0 else (st_s + 0.05)
        max_end = (timings[k + 1][1] - 0.15) if (k + 1 < len(timings)) else (n_samples / sr - 0.5)
        ru_spread = spread_diff_to_pauses(ru_trim, orig_dur, sr=sr, delay_s=0.05, max_add_s=0.8)
        ru_use = ru_spread if len(ru_spread) / sr <= (max_end - place_s) else ru_trim

        s0 = int(place_s * sr)
        if k > 0:
            assert s0 >= prev_s1 + int(0.10 * sr), f"Overlap at #{idx}"
        s1 = min(n_samples, s0 + len(ru_use))
        prev_end_s, prev_s1 = s1 / sr, s1

        duck_s0 = int(min(st_s, place_s) * sr)
        apply_duck(env_fc, duck_s0, s1, 0.25, fade_n)
        apply_duck(env_bg, duck_s0, s1, 0.80, fade_n)
        ru_fc[s0:s1] += ru_use[: s1 - s0] * 0.65

    out = data.copy()
    out[:, 0] *= env_bg
    out[:, 1] *= env_bg
    out[:, 2] = out[:, 2] * env_fc + ru_fc
    out[:, 4] *= env_bg
    out[:, 5] *= env_bg
    peak = float(np.max(np.abs(out)))
    if peak > 0.98:
        out *= 0.98 / peak
    sf.write(out_wav, out, sr, subtype="PCM_16")


def patch_music_bank(slot_wavs: list[tuple[int, str, int]], deploy: bool = False):
    fsb_cache = os.path.join(config.INTRO_DIR, "fsb_cache_music")
    os.makedirs(fsb_cache, exist_ok=True)
    os.makedirs(config.BUILD_DIR, exist_ok=True)

    replacements = {}
    for slot_idx, wav_p, exp_smps in slot_wavs:
        fsb_p = os.path.join(config.INTRO_DIR, f"music_{slot_idx}.fsb")
        subprocess.run(
            [config.FSBANKCL, "-o", fsb_p, "-format", "vorbis", "-quality", "75", "-no_loop", wav_p],
            check=True,
            cwd=fsb_cache,
        )
        _, _, _, _, _, recs = parse_fsb5_samples(open(fsb_p, "rb").read())
        assert len(recs) == 1
        low7, smps, chunks, raw = recs[0]
        assert smps == exp_smps and low7 == 0x53
        replacements[slot_idx] = (low7, smps, chunks, raw)

    bank = bytearray(open(config.ORIG_MUSIC_BANK, "rb").read())
    snd_pos, fsb_start, sndh_fsb_off = 116918, 116928, 0x1BCFA
    assert bank[snd_pos : snd_pos + 4] == b"SND " and bank[fsb_start : fsb_start + 4] == b"FSB5"
    (orig_snd_size,) = struct.unpack("<I", bank[snd_pos + 4 : snd_pos + 8])

    new_fsb, orig_fsb_len, delta_total = rebuild_fsb5_section(bytes(bank[fsb_start:]), replacements)
    new_bank = bytearray(bank[:fsb_start]) + new_fsb + bank[fsb_start + orig_fsb_len :]
    struct.pack_into("<I", new_bank, snd_pos + 4, orig_snd_size + delta_total)
    (orig_fsb_size,) = struct.unpack("<I", new_bank[sndh_fsb_off : sndh_fsb_off + 4])
    struct.pack_into("<I", new_bank, sndh_fsb_off, orig_fsb_size + delta_total)
    struct.pack_into("<I", new_bank, 4, len(new_bank) - 8)

    out_bank = os.path.join(config.BUILD_DIR, "Music.bank")
    with open(out_bank, "wb") as f:
        f.write(new_bank)
    print(f"Built {out_bank} ({len(new_bank):,} bytes, delta={delta_total:+d})")
    if deploy:
        shutil.copy2(out_bank, config.GAME_MUSIC_BANK)
        print(f"Deployed -> {config.GAME_MUSIC_BANK}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--deploy", action="store_true")
    args = ap.parse_args()

    slots = [
        (14, os.path.join(config.INTRO_DIR, "Miasma_End2D_6ch_RU.wav"), 8588800),
        (37, os.path.join(config.INTRO_DIR, "Miasma_Revelation2D_DX_6ch_RU.wav"), 4816000),
        (43, os.path.join(config.INTRO_DIR, "Miasma_Intro2D_6ch_RU.wav"), 7032000),
    ]
    for _, wp, _ in slots:
        if not os.path.exists(wp):
            raise FileNotFoundError(f"Missing mixed 6ch WAV: {wp}")
    patch_music_bank(slots, deploy=args.deploy)


if __name__ == "__main__":
    main()
