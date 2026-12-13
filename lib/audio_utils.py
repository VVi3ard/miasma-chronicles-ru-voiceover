import math
import librosa
import numpy as np
from scipy.signal import resample_poly


def resample_to_48k(y: np.ndarray, sr: int) -> np.ndarray:
    if sr == 48000:
        return y.astype(np.float32)
    g = math.gcd(48000, sr)
    up, down = 48000 // g, sr // g
    if up <= 100 and down <= 100:
        return resample_poly(y.astype(np.float32), up=up, down=down).astype(np.float32)
    return librosa.resample(y.astype(np.float32), orig_sr=sr, target_sr=48000).astype(np.float32)


def split_intervals_with_gaps(y: np.ndarray, sr: int, min_gap_s: float = 0.12, top_db: int = 38):
    intervals = librosa.effects.split(y, top_db=top_db, frame_length=1024, hop_length=256)
    if len(intervals) <= 1:
        return [y], []
    merged = [list(intervals[0])]
    for s, e in intervals[1:]:
        if (s - merged[-1][1]) / sr < min_gap_s:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    segs = [y[s:e] for s, e in merged]
    gaps = [merged[i + 1][0] - merged[i][1] for i in range(len(merged) - 1)]
    return segs, gaps


def spread_diff_to_pauses(
    ru: np.ndarray, orig_dur_s: float, sr: int = 48000, delay_s: float = 0.10, max_add_s: float = 1.0
) -> np.ndarray:
    segs, gaps = split_intervals_with_gaps(ru, sr, min_gap_s=0.12, top_db=38)
    ru_dur = len(ru) / sr
    target_dur = orig_dur_s - delay_s - 0.10
    diff = target_dur - ru_dur
    if diff <= 0.25 or len(gaps) == 0:
        return ru
    add_total = min(diff, len(gaps) * max_add_s)
    weights = np.array(gaps, dtype=np.float64)
    weights = weights / np.sum(weights)
    adds = weights * add_total
    out = [segs[0]]
    for i, seg in enumerate(segs[1:]):
        gap_len = gaps[i] + int(adds[i] * sr)
        out.append(np.zeros(gap_len, dtype=np.float32))
        out.append(seg)
    return np.concatenate(out)


def mix_voiceover(
    orig_48k: np.ndarray,
    fg_48k: np.ndarray,
    delay_s: float = 0.10,
    bg_start: float = 0.85,
    bg_low: float = 0.30,
    fade_s: float = 0.15,
    fg_gain: float = 0.55,
) -> np.ndarray:
    sr = 48000
    delay_n = int(delay_s * sr)
    fade_n = int(fade_s * sr)
    total_len = max(len(orig_48k), delay_n + len(fg_48k))

    bg = np.zeros(total_len, dtype=np.float32)
    bg[: len(orig_48k)] = orig_48k

    fg = np.zeros(total_len, dtype=np.float32)
    fg[delay_n : delay_n + len(fg_48k)] = fg_48k

    env = np.full(total_len, bg_start, dtype=np.float32)
    s0 = max(0, delay_n - fade_n)
    s1 = delay_n
    if s1 > s0:
        env[s0:s1] = np.linspace(bg_start, bg_low, s1 - s0, dtype=np.float32)
    end_fg = delay_n + len(fg_48k)
    env[s1:end_fg] = bg_low
    u0 = end_fg
    u1 = min(total_len, end_fg + fade_n)
    if u1 > u0:
        env[u0:u1] = np.linspace(bg_low, bg_start, u1 - u0, dtype=np.float32)

    mixed = bg * env + fg * fg_gain
    peak = float(np.max(np.abs(mixed)))
    if peak > 0.98:
        mixed = (mixed * (0.98 / peak)).astype(np.float32)
    return mixed.astype(np.float32)


def apply_duck(env: np.ndarray, s0: int, s1: int, low: float, fade_n: int) -> None:
    n = len(env)
    s0_c, s1_c = max(0, s0), min(n, s1)
    if s1_c <= s0_c:
        return
    d0 = max(0, s0_c - fade_n)
    if s0_c > d0:
        env[d0:s0_c] = np.minimum(env[d0:s0_c], np.linspace(1.0, low, s0_c - d0, dtype=np.float32))
    env[s0_c:s1_c] = np.minimum(env[s0_c:s1_c], low)
    u1 = min(n, s1_c + fade_n)
    if u1 > s1_c:
        env[s1_c:u1] = np.minimum(env[s1_c:u1], np.linspace(low, 1.0, u1 - s1_c, dtype=np.float32))
