"""Interstellar-meets-moody-phonk-ambient cinematic cosmic score for WaitWhatPhysics v2.

100% original procedural synthesis — ZERO chiptune, ZERO arcade, ZERO marimba plucks.
Reads episode_spec.json and generates:
  - audio/soundtrack_v2.wav  (48 kHz stereo, 24-bit PCM, exact 32.000s)
  - audio/beats_v2.json      (80 BPM grid, hit-stop markers, 30 fps sub/energy curves)

Mastering Targets:
  - HPF ~32 Hz (deep Interstellar sub weight, zero DC mud)
  - Strict mono < 220 Hz
  - Positive stereo correlation (L/R Pearson r >= +0.40)
  - Integrated loudness: -12.5 to -13.8 LUFS
  - True peak ceiling: <= -0.8 dBTP (0 clipped samples)
  - Strong immediate opening presence (0.0–1.5s cosmic horn/sub swell)
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import wave
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.ndimage import minimum_filter1d

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SPEC = ROOT / "episodes" / "ep01_cut_the_string" / "episode_spec.json"
OUT_WAV = ROOT / "audio" / "soundtrack_v2.wav"
OUT_BEATS = ROOT / "audio" / "beats_v2.json"

SR = 48000
RNG = np.random.default_rng(20261224)

NOTE_NAMES = {
    "C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3,
    "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8,
    "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11,
}


def midi_to_hz(m: float) -> float:
    return 440.0 * (2.0 ** ((m - 69.0) / 12.0))


def note_hz(name: str) -> float:
    if len(name) >= 2 and name[1] in ("#", "b"):
        pc = NOTE_NAMES[name[:2]]
        octv = int(name[2:])
    else:
        pc = NOTE_NAMES[name[:1]]
        octv = int(name[1:])
    return midi_to_hz(12 * (octv + 1) + pc)


def stereo_pan(mono: np.ndarray, pan: float) -> np.ndarray:
    angle = (np.clip(pan, -1.0, 1.0) + 1.0) * (np.pi / 4.0)
    return np.column_stack((mono * np.cos(angle), mono * np.sin(angle)))


def add_stereo(buf: np.ndarray, start_s: float, sig: np.ndarray, gain: float = 1.0) -> None:
    idx = int(round(start_s * SR))
    if idx >= buf.shape[0] or sig.shape[0] == 0:
        return
    if idx < 0:
        sig = sig[-idx:]
        idx = 0
    end = min(buf.shape[0], idx + sig.shape[0])
    length = end - idx
    if length > 0:
        buf[idx:end] += sig[:length] * gain


def sos_hp(sig: np.ndarray, cutoff_hz: float, order: int = 4, zero_phase: bool = False) -> np.ndarray:
    c = np.clip(cutoff_hz / (SR * 0.5), 1e-4, 0.99)
    sos = signal.butter(order, c, btype="high", output="sos")
    return signal.sosfiltfilt(sos, sig, axis=0) if zero_phase else signal.sosfilt(sos, sig, axis=0)


def sos_lp(sig: np.ndarray, cutoff_hz: float, order: int = 4, zero_phase: bool = False) -> np.ndarray:
    c = np.clip(cutoff_hz / (SR * 0.5), 1e-4, 0.99)
    sos = signal.butter(order, c, btype="low", output="sos")
    return signal.sosfiltfilt(sos, sig, axis=0) if zero_phase else signal.sosfilt(sos, sig, axis=0)


def sos_bp(sig: np.ndarray, lo_hz: float, hi_hz: float, order: int = 3) -> np.ndarray:
    lo = np.clip(lo_hz / (SR * 0.5), 1e-4, 0.95)
    hi = np.clip(hi_hz / (SR * 0.5), lo + 1e-4, 0.99)
    sos = signal.butter(order, [lo, hi], btype="band", output="sos")
    return signal.sosfilt(sos, sig, axis=0)


def apply_hall_reverb(sig: np.ndarray, decay_s: float = 2.2, wet: float = 0.34, cutoff_hz: float = 4200.0) -> np.ndarray:
    """Clean, lush stereo cathedral convolution reverb (well-correlated IR)."""
    ir_len = int(decay_s * SR)
    t = np.arange(ir_len) / SR
    env = np.exp(-t * (5.0 / decay_s)) * (1.0 - np.exp(-t * 95.0))
    # Shared core + wide cathedral stereo decorrelation (>220Hz spacious IMAX soundstage!)
    base = RNG.standard_normal(ir_len) * 0.65
    diff_l = RNG.standard_normal(ir_len) * 0.76
    diff_r = RNG.standard_normal(ir_len) * 0.76
    ir_l = sos_lp((base + diff_l) * env, cutoff_hz, order=2)
    ir_r = sos_lp((base + diff_r) * env, cutoff_hz, order=2)
    ir_l /= max(np.sqrt(np.sum(ir_l ** 2)), 1e-9)
    ir_r /= max(np.sqrt(np.sum(ir_r ** 2)), 1e-9)
    # Pre-delay 28 ms for cinematic clarity
    pd = int(0.028 * SR)
    wl = signal.fftconvolve(sig[:, 0], ir_l, mode="full")[: sig.shape[0]]
    wr = signal.fftconvolve(sig[:, 1], ir_r, mode="full")[: sig.shape[0]]
    wet_sig = np.zeros_like(sig)
    wet_sig[pd:, 0] = wl[:-pd]
    wet_sig[pd:, 1] = wr[:-pd]
    return sig * (1.0 - wet * 0.35) + wet_sig * wet


def dynamic_lpf_stereo(sig: np.ndarray, cutoff_curve: np.ndarray, order: int = 2, block: int = 2048) -> np.ndarray:
    n = sig.shape[0]
    out = np.zeros_like(sig)
    hop = block // 2
    win = np.hanning(block).astype(np.float64)[:, None]
    norm = np.zeros((n, 1), dtype=np.float64)
    for start in range(0, n, hop):
        end = min(start + block, n)
        seg = sig[start:end]
        if seg.shape[0] < block:
            pad = np.zeros((block, 2))
            pad[: seg.shape[0]] = seg
            seg = pad
        c_mid = float(cutoff_curve[min(start + hop, n - 1)])
        c = np.clip(c_mid / (SR * 0.5), 1e-4, 0.99)
        sos = signal.butter(order, c, btype="low", output="sos")
        filt = signal.sosfilt(sos, seg, axis=0) * win
        L = end - start
        out[start:end] += filt[:L]
        norm[start:end] += win[:L]
    return out / np.maximum(norm, 1e-6)


# ---------------------------------------------------------------------------
# Cinematic Cosmic Instruments (Interstellar Organ + Saw Brass + Dark 808)
# ---------------------------------------------------------------------------
def poly_saw(phase: np.ndarray) -> np.ndarray:
    frac = (phase / (2.0 * np.pi)) % 1.0
    return 2.0 * frac - 1.0


def synth_organ_brass_chord(freqs: list[float], dur: float, amp: float = 0.25, brightness: float = 1.0, attack_s: float = 0.14) -> np.ndarray:
    """Breathing Hans-Zimmer-style cathedral pipe organ + detuned warm brass saw pad."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    env_a = 1.0 - np.exp(-t / max(attack_s, 0.008))
    rel = np.ones(n)
    fade = min(int(0.35 * SR), n // 3)
    if fade > 0:
        rel[-fade:] = np.linspace(1.0, 0.0, fade) ** 1.4
    # Slow dramatic breath swell
    swell = 0.80 + 0.20 * np.sin(np.pi * np.clip(t / dur, 0.0, 1.0))
    env = env_a * rel * swell

    l = np.zeros(n)
    r = np.zeros(n)
    for idx, f in enumerate(freqs):
        # Organ drawbar harmonics + detuned rich saw brass
        for det, w_l, w_r in [(-0.0048, 0.82, 0.18), (0.0, 0.50, 0.50), (0.0048, 0.18, 0.82)]:
            ph = 2.0 * np.pi * f * (1.0 + det) * t + (idx * 0.7)
            organ = (
                np.sin(ph) * 0.58
                + np.sin(2.0 * ph) * 0.28
                + np.sin(3.0 * ph) * 0.14 * brightness
                + np.sin(4.0 * ph) * 0.08 * brightness
            )
            brass = sos_lp(poly_saw(ph), min(3200.0, f * (5.2 * brightness)), order=2) * 0.30
            voice = organ + brass
            l += voice * w_l
            r += voice * w_r

    norm = max(len(freqs), 1) * 2.2
    out = np.column_stack((l, r)) * (env[:, None] * amp / norm)
    # Slow breath filter movement
    c_curve = 620.0 + 1850.0 * brightness * (np.sin(np.pi * np.clip(t / dur, 0.0, 1.0)) ** 0.7)
    return dynamic_lpf_stereo(out, c_curve, order=2)


def synth_cosmic_horn_hit(root_hz: float, dur: float = 2.2) -> np.ndarray:
    """Monumental instant-opening Zimmer BRAAAM / warm detuned brass+sub impact."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    sub = np.sin(2.0 * np.pi * np.cumsum(root_hz * (1.0 + 0.09 * np.exp(-t * 10.0))) / SR) * np.exp(-t * 1.4) * 0.90
    l = sub.copy()
    r = sub.copy()
    for mult, gain_v in [(1.0, 0.42), (1.498, 0.28), (2.0, 0.26), (3.0, 0.12)]:
        for det, wl, wr in [(-0.0055, 0.68, 0.32), (0.0055, 0.32, 0.68)]:
            ph = 2.0 * np.pi * root_hz * mult * (1.0 + det) * t
            saw = poly_saw(ph)
            l += saw * gain_v * wl
            r += saw * gain_v * wr
    raw = np.column_stack((l, r))
    c_curve = 380.0 + 2800.0 * np.exp(-t * 1.65)
    raw = dynamic_lpf_stereo(raw, c_curve, order=3)
    env = (1.0 - np.exp(-t * 140.0)) * np.exp(-t * 1.05)
    return np.tanh(raw * env[:, None] * 1.15) * 0.85


def synth_808_heartbeat(freq: float, dur: float = 0.72, slide_from: float = 0.0, grit: float = 1.35) -> np.ndarray:
    """Deep pulsing dark-phonk-ambient analog 808 sub bass (strict mono!)."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    f_start = slide_from if slide_from > 0 else freq * 2.15
    f = freq + (f_start - freq) * np.exp(-t * (26.0 if slide_from == 0 else 18.0))
    phase = 2.0 * np.pi * np.cumsum(f) / SR
    sig = (
        np.sin(phase) * 0.86
        + np.sin(2.0 * phase) * np.exp(-t * 6.5) * 0.24
    )
    attack = 1.0 - np.exp(-t * 360.0)
    env = attack * np.exp(-t * 3.1)
    out = np.tanh(sig * grit * env) * 0.90
    out[-256:] *= np.linspace(1.0, 0.0, 256)
    return np.column_stack((out, out))


def synth_dark_rim_snare(dur: float = 0.34) -> np.ndarray:
    """Cavernous moody phonk-ambient rim/snare hit."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    body = np.sin(2.0 * np.pi * (185.0 + 165.0 * np.exp(-t * 55.0)) * t) * np.exp(-t * 24.0) * 0.62
    crack = sos_bp(RNG.standard_normal(n), 950.0, 4200.0, order=3) * np.exp(-t * 26.0) * 0.75
    sig = np.tanh((body + crack) * 1.2) * 0.72
    return stereo_pan(sig, 0.0)


def synth_watch_tick(accent: bool = False) -> np.ndarray:
    """Iconic Interstellar mechanical clockwork escapement tick."""
    dur = 0.048
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 3450.0 if accent else 2780.0
    ping = np.sin(2.0 * np.pi * f * t) * np.exp(-t * 210.0) * 0.55
    body = sos_bp(RNG.standard_normal(n), 1900.0, 7400.0, order=3) * np.exp(-t * 170.0) * 0.65
    sig = (ping + body) * (0.40 if accent else 0.24)
    return stereo_pan(sig, -0.18 if accent else 0.18)


def synth_dark_cowbell_ghost(freq: float, dur: float = 0.22) -> np.ndarray:
    """Ultra-tasteful dark low-passed distant cowbell echo (atmosphere only, zero meme phonk!)."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    # Classic dual detuned metallic square-ish ratio smoothed down heavily
    raw = (
        np.tanh(np.sin(2.0 * np.pi * freq * t) * 2.2)
        + np.tanh(np.sin(2.0 * np.pi * freq * 1.482 * t) * 2.2)
    ) * 0.5
    raw = sos_bp(raw, 480.0, 1900.0, order=3)
    env = (1.0 - np.exp(-t * 800.0)) * np.exp(-t * 14.0)
    return stereo_pan(raw * env * 0.22, 0.22 if (int(freq) % 2 == 0) else -0.22)


def synth_glass_shimmer(freq: float, dur: float = 2.6, pan: float = 0.0) -> np.ndarray:
    """Distant haunting bowed-glass / celesta cosmic harmonic."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    attack = 1.0 - np.exp(-t * 24.0)
    env = attack * np.exp(-t * 1.45)
    sig = (
        np.sin(2.0 * np.pi * freq * t) * 0.68
        + np.sin(2.0 * np.pi * freq * 2.0 * t) * np.exp(-t * 1.8) * 0.24
        + np.sin(2.0 * np.pi * freq * 3.004 * t) * np.exp(-t * 3.2) * 0.12
    ) * env * 0.34
    sig[-400:] *= np.linspace(1.0, 0.0, min(400, n))
    return stereo_pan(sig, pan)


# ---------------------------------------------------------------------------
# Cinematic Cut / Whip / Impact SFX
# ---------------------------------------------------------------------------
def sfx_scissor_slice(big: bool = True) -> np.ndarray:
    dur = 0.42 if big else 0.28
    n = int(SR * dur)
    t = np.arange(n) / SR
    scrape = sos_bp(RNG.standard_normal(n), 3000.0, 13000.0, order=3)
    scrape_env = np.exp(-((t - 0.012) ** 2) / (2.0 * 0.007 ** 2)) * 0.72
    shear = sos_bp(RNG.standard_normal(n), 4200.0, 15000.0, order=3)
    shear_env = np.exp(-np.maximum(t - 0.018, 0.0) * 85.0) * (t >= 0.018) * 1.15
    ring = (
        np.sin(2.0 * np.pi * 3880.0 * t) * np.exp(-t * 18.0) * 0.42
        + np.sin(2.0 * np.pi * 6450.0 * t) * np.exp(-t * 25.0) * 0.28
        + np.sin(2.0 * np.pi * 9840.0 * t) * np.exp(-t * 36.0) * 0.14
    ) * (t >= 0.016)
    sig = np.tanh((scrape * scrape_env + shear * shear_env + ring) * 1.25) * (0.95 if big else 0.68)
    return stereo_pan(sig, 0.05)


def sfx_seismic_sub_drop(dur: float = 1.85, f_start: float = 112.0, f_end: float = 36.0) -> np.ndarray:
    """Massive movie-trailer sub-bass impact drop on the main scissor cut."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = f_end + (f_start - f_end) * np.exp(-t * 3.8)
    ph = 2.0 * np.pi * np.cumsum(f) / SR
    sub = np.sin(ph) * np.exp(-t * 1.65)
    crunch = sos_lp(RNG.standard_normal(n), 680.0, order=2) * np.exp(-t * 15.0) * 0.34
    attack = 1.0 - np.exp(-t * 280.0)
    mono = np.tanh((sub * 1.35 + crunch) * attack) * 0.96
    return np.column_stack((mono, mono))


def sfx_cable_whip() -> np.ndarray:
    """Taut titanium safety cable snapping rigid with crisp metallic resonance."""
    dur = 0.55
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 160.0 + 1650.0 * (1.0 - np.exp(-t * 22.0))
    whoosh = sos_bp(RNG.standard_normal(n), 750.0, 5200.0, order=2) * np.sin(np.pi * np.clip(t / 0.12, 0.0, 1.0)) * 0.70
    crack = np.sin(2.0 * np.pi * np.cumsum(f) / SR) * np.exp(-np.maximum(t - 0.055, 0.0) * 38.0) * (t >= 0.055) * 0.52
    twang = (
        np.sin(2.0 * np.pi * 242.0 * t) * 0.36
        + np.sin(2.0 * np.pi * 610.0 * t) * 0.22
    ) * np.exp(-np.maximum(t - 0.055, 0.0) * 7.8) * (t >= 0.055)
    thump = np.sin(2.0 * np.pi * (88.0 + 95.0 * np.exp(-t * 32.0)) * t) * np.exp(-np.maximum(t - 0.055, 0.0) * 18.0) * (t >= 0.055) * 0.72
    return stereo_pan(np.tanh((whoosh + crack + twang + thump) * 1.15) * 0.85, -0.04)


def sfx_metallic_recoil(dur: float = 2.4) -> np.ndarray:
    """Heavy cinema damped metallic spring resonance (zero cartoon boing!)."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    f_curve = 148.0 * (1.0 + 0.34 * np.exp(-t * 1.9) * np.sin(2.0 * np.pi * 4.2 * t))
    ph = 2.0 * np.pi * np.cumsum(f_curve) / SR
    sig = (
        np.sin(ph) * 0.56
        + np.sin(2.38 * ph) * np.exp(-t * 2.5) * 0.24
        + np.sin(4.12 * ph) * np.exp(-t * 4.2) * 0.12
    )
    env = (1.0 - np.exp(-t * 120.0)) * np.exp(-t * 1.85)
    return stereo_pan(sos_lp(sig * env, 2400.0, order=2) * 0.48, 0.0)


def sfx_cosmic_riser(dur: float = 2.06) -> np.ndarray:
    """Sweeping dramatic tension riser abruptly chopped for the vacuum silence drop."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    norm = t / max(dur, 0.1)
    f = 92.0 * (2.0 ** (norm * 3.1))
    saw = poly_saw(2.0 * np.pi * np.cumsum(f) / SR)
    nz = sos_bp(RNG.standard_normal(n), 400.0, 8600.0, order=2)
    raw = np.column_stack((saw * 0.55 + nz * 0.50, saw * 0.52 + nz * 0.53))
    c_curve = 280.0 + 6800.0 * (norm ** 2.1)
    raw = dynamic_lpf_stereo(raw, c_curve, order=2)
    env = (norm ** 2.1) * 0.72
    fade = min(480, n // 8)
    env[-fade:] *= np.linspace(1.0, 0.0, fade)
    return raw * env[:, None]


def sfx_proof_boom_lock() -> np.ndarray:
    """Booming cosmic lock-in impact + angelic harmonic bloom on '+25 cm HIGHER'."""
    dur = 2.2
    out = sfx_seismic_sub_drop(dur=dur, f_start=92.0, f_end=42.0) * 0.78
    add_stereo(out, 0.0, synth_glass_shimmer(note_hz("C5"), dur=2.0, pan=-0.16), gain=0.65)
    add_stereo(out, 0.04, synth_glass_shimmer(note_hz("G5"), dur=2.0, pan=0.16), gain=0.60)
    add_stereo(out, 0.08, synth_glass_shimmer(note_hz("C6"), dur=2.1, pan=0.0), gain=0.52)
    return out


# ---------------------------------------------------------------------------
# Mastering & FFmpeg Verification
# ---------------------------------------------------------------------------
def mono_below_cutoff(sig: np.ndarray, cutoff_hz: float = 220.0) -> np.ndarray:
    low = sos_lp(sig, cutoff_hz, order=4, zero_phase=True)
    high = sig - low
    mono_low = 0.5 * (low[:, 0] + low[:, 1])
    mid_h = 0.5 * (high[:, 0] + high[:, 1])
    side_h = 0.5 * (high[:, 0] - high[:, 1]) * 1.95
    return np.column_stack((mono_low + mid_h + side_h, mono_low + mid_h - side_h))


def true_peak_limit(sig: np.ndarray, ceiling_db: float = -1.0, os_factor: int = 4) -> np.ndarray:
    ceiling = 10.0 ** (ceiling_db / 20.0)
    up = signal.resample_poly(sig, os_factor, 1, axis=0)
    env = np.max(np.abs(up), axis=1)
    n = sig.shape[0]
    pad_env = np.max(env[: n * os_factor].reshape(n, os_factor), axis=1)
    desired = np.where(pad_env > ceiling, ceiling / np.maximum(pad_env, 1e-12), 1.0)
    look = minimum_filter1d(desired, size=max(int(0.0045 * SR), 1), mode="nearest")
    gain = np.empty(n, dtype=np.float64)
    g = 1.0
    rel = math.exp(-1.0 / (0.055 * SR))
    att = math.exp(-1.0 / (0.0012 * SR))
    for i in range(n):
        tgt = look[i]
        g = att * g + (1.0 - att) * tgt if tgt < g else rel * g + (1.0 - rel) * tgt
        gain[i] = g
    out = sig * gain[:, None]
    up2 = signal.resample_poly(out, os_factor, 1, axis=0)
    pk = float(np.max(np.abs(up2)))
    if pk > ceiling:
        out *= ceiling / pk
    return out


def measure_ffmpeg_ebur128(wav_path: Path) -> tuple[float, float]:
    res = subprocess.run([
        "ffmpeg", "-hide_banner", "-nostats",
        "-i", str(wav_path),
        "-af", "ebur128=peak=true",
        "-f", "null", "-",
    ], capture_output=True, text=True, check=False)
    m_i = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", res.stderr)
    m_tp = re.findall(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", res.stderr)
    return (float(m_i[-1]) if m_i else -20.0), (float(m_tp[-1]) if m_tp else 0.0)


def write_wav_24bit(path: Path, sig: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(sig, -1.0, 0.9999998)
    pcm = np.round(clipped * 8388607.0).astype("<i4")
    b = np.frombuffer(pcm.tobytes(), dtype=np.uint8).reshape(-1, 4)[:, :3].tobytes()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(3)
        wf.setframerate(SR)
        wf.writeframes(b)


def build_track(spec_path: Path, out_wav: Path, out_beats: Path) -> dict:
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    duration = float(spec["meta"]["duration_s"])
    bpm = float(spec["meta"].get("bpm", 80.0))
    fps = int(spec["meta"].get("fps", 30))
    ev = spec["events"]

    n_samples = int(round(duration * SR))
    beat = 60.0 / bpm          # 0.750s
    bar = beat * 4.0           # 3.000s
    sixteenth = beat / 4.0     # 0.1875s

    dry_music = np.zeros((n_samples, 2), dtype=np.float64)
    reverb_bus = np.zeros((n_samples, 2), dtype=np.float64)
    sub_bus = np.zeros((n_samples, 2), dtype=np.float64)
    sfx_bus = np.zeros((n_samples, 2), dtype=np.float64)

    rim_snare = synth_dark_rim_snare()
    tick_hi = synth_watch_tick(accent=True)
    tick_lo = synth_watch_tick(accent=False)

    vacuum_start = float(ev.get("vacuum_start", 14.66))
    main_snip = float(ev.get("main_snip", 14.80))
    rope_whip = float(ev.get("rope_whip", 15.22))
    proof_start = float(ev.get("proof_start", 21.50))
    close_start = float(ev.get("close_start", 26.80))

    # Immediate cosmic horn/sub opening hit at exact t=0.000s!
    add_stereo(sub_bus, 0.0, synth_cosmic_horn_hit(note_hz("A1"), dur=2.9), gain=0.92)
    add_stereo(reverb_bus, 0.0, synth_glass_shimmer(note_hz("E5"), dur=2.8, pan=-0.18), gain=0.45)
    add_stereo(reverb_bus, 0.04, synth_glass_shimmer(note_hz("A5"), dur=2.8, pan=0.18), gain=0.42)

    # Cathedral Organ / Detuned Brass Chord Timeline (A minor -> Radiant C Lydian -> Unresolved A)
    chords = [
        (0.0,  3.20, "A1", ["A2", "E3", "B3", "C4"], 0.90),
        (3.2,  5.00, "F1", ["F2", "C3", "G3", "A3"], 0.80),
        (8.2,  3.10, "D2", ["D3", "A3", "E4", "F4"], 0.95),
        (11.3, 3.36, "E1", ["E2", "B2", "E3", "A3"], 1.15),  # Tense climb into vacuum drop!
        (14.85, 3.35, "F1", ["F2", "C3", "A3", "E4"], 1.18), # Radiant post-cut launch!
        (18.2, 3.30, "C2", ["C3", "G3", "D4", "E4"], 1.05),
        (21.5, 5.30, "G1", ["G2", "D3", "A3", "B3", "E4"], 1.12), # Triumph proof hold!
        (26.8, 5.20, "A1", ["A2", "E3", "B3", "C4", "G4"], 0.86), # Awe-filled unresolved question!
    ]
    for st, dr, root, notes, bri in chords:
        pad = synth_organ_brass_chord(
            [note_hz(x) for x in notes],
            dur=dr,
            amp=0.44 if st >= proof_start else 0.36,
            brightness=bri,
            attack_s=0.08 if st == 0.0 else (0.10 if abs(st - 14.85) < 0.1 else 0.24),
        )
        add_stereo(reverb_bus, st, pad, gain=1.0)
        # Keep slight dry body for punch
        add_stereo(dry_music, st, pad, gain=0.42)

    # Haunting Interstellar-like celesta / glass pulse notes
    glass_motifs = [
        (0.75, "E5", -0.22), (1.50, "C6", 0.20),
        (3.75, "A5", -0.18), (5.25, "G5", 0.18), (6.75, "E5", -0.15),
        (8.85, "F5", -0.24), (9.85, "A5", 0.24), (11.10, "B5", -0.12), (12.40, "C6", 0.16),
        (15.55, "A5", -0.20), (16.30, "C6", 0.20), (17.80, "E6", 0.0),
        (19.30, "G5", -0.18), (20.40, "B5", 0.18),
        (22.90, "E6", -0.16), (24.40, "C6", 0.16),
        (27.20, "E5", -0.16), (28.70, "B5", 0.16), (30.20, "G5", 0.0),
    ]
    for gt, gn, gpan in glass_motifs:
        add_stereo(reverb_bus, gt, synth_glass_shimmer(note_hz(gn), dur=2.2, pan=gpan), gain=0.42)

    # Rhythmic 80 BPM Heartbeat 808 + Dark Rim + Mechanical Watch Tick
    beat_times: list[float] = []
    bar_times: list[float] = []
    t_b = 0.0
    b_idx = 0
    while t_b < duration - 0.20:
        beat_times.append(round(t_b, 4))
        if b_idx % 4 == 0:
            bar_times.append(round(t_b, 4))

        # Suppress beat grid inside the dramatic vacuum drop & main snip instant
        in_vacuum = (vacuum_start - 0.06) <= t_b < (rope_whip - 0.02)
        if not in_vacuum:
            # Closing question strips percussion to solemn heartbeat + watch tick!
            if t_b >= close_start:
                if b_idx % 4 == 0:
                    add_stereo(sub_bus, t_b, synth_808_heartbeat(note_hz("A1"), dur=1.4, grit=1.18), gain=0.66)
                if t_b < duration - 0.65:
                    add_stereo(dry_music, t_b, tick_hi if b_idx % 2 == 0 else tick_lo, gain=0.52)
            else:
                # Choose bass root dynamically from active chord
                root_nm = "A1"
                for st, dr, root, _, _ in chords:
                    if st <= t_b < st + dr:
                        root_nm = root
                        break

                # Heavy pulsing 808 heartbeat
                if b_idx % 2 == 0 or (t_b >= 15.3 and t_b < proof_start):
                    slide = note_hz(root_nm) * 1.5 if (t_b >= 15.3 and b_idx % 4 == 3) else 0.0
                    g_808 = 0.88 if t_b >= 15.3 else 0.72
                    add_stereo(sub_bus, t_b, synth_808_heartbeat(note_hz(root_nm), dur=0.72, slide_from=slide, grit=1.32), gain=g_808)

                # Dark cavernous rim/snare on half-time backbeat (beats 2, 6, ... -> every odd bar half)
                if b_idx % 4 == 2 or (15.3 <= t_b < proof_start and b_idx % 2 == 1):
                    add_stereo(reverb_bus, t_b, rim_snare, gain=0.58)
                    add_stereo(dry_music, t_b, rim_snare, gain=0.45)

                # Subtle atmospheric phonk-ambient dark cowbell ghosts (rare, deep low-passed)
                if 8.2 <= t_b < vacuum_start - 0.8 or 15.4 <= t_b < proof_start:
                    if b_idx % 2 == 0:
                        add_stereo(reverb_bus, t_b + beat * 0.5, synth_dark_cowbell_ghost(note_hz("E4" if b_idx % 4 == 0 else "C4")), gain=0.40)

                # Interstellar 16th-note clockwork escapement ticks
                if t_b < vacuum_start - 0.05:
                    for s in range(4):
                        ts = t_b + s * sixteenth
                        if ts < vacuum_start - 0.04 and ts < duration - 0.25:
                            add_stereo(dry_music, ts, tick_hi if s == 0 else tick_lo, gain=0.44 if s == 0 else 0.24)
                            if 12.6 <= ts < vacuum_start - 0.05:
                                # Intensify clock ticks during tension climb!
                                add_stereo(dry_music, ts, tick_hi, gain=0.22 * ((ts - 12.6) / 2.0))

        t_b += beat
        b_idx += 1

    # Apply lush cathedral reverb ONLY to harmonic/atmosphere bus (keep sub_bus 100% punchy!)
    wet_music = apply_hall_reverb(reverb_bus, decay_s=2.4, wet=0.38, cutoff_hz=4500.0)

    # -----------------------------------------------------------------------
    # Synced Cinematic SFX Layer
    # -----------------------------------------------------------------------
    add_stereo(sfx_bus, float(ev.get("hook_snip", 1.80)) - 0.018, sfx_scissor_slice(big=False), gain=0.95)
    add_stereo(sfx_bus, float(ev.get("hook_snip", 1.80)), sfx_seismic_sub_drop(dur=1.1, f_start=96.0, f_end=42.0), gain=0.68)

    add_stereo(sfx_bus, float(ev.get("tension_build", 12.60)), sfx_cosmic_riser(dur=max(0.4, vacuum_start - float(ev.get("tension_build", 12.60)))), gain=0.92)

    # THE MAIN CUT: Seismic Sub-Drop + Steel Scissor Slice + Cable Whip + Metallic Recoil!
    add_stereo(sfx_bus, main_snip - 0.018, sfx_scissor_slice(big=True), gain=1.22)
    add_stereo(sfx_bus, main_snip, sfx_seismic_sub_drop(dur=1.9, f_start=114.0, f_end=34.0), gain=1.08)
    add_stereo(sfx_bus, rope_whip - 0.05, sfx_cable_whip(), gain=0.96)
    add_stereo(sfx_bus, rope_whip + 0.04, sfx_metallic_recoil(dur=2.4), gain=0.72)

    # Proof lock-in booming hit
    add_stereo(sfx_bus, float(ev.get("proof_badge", 22.10)), sfx_proof_boom_lock(), gain=0.92)

    # Subtle rewind whoosh returning to Setup
    add_stereo(sfx_bus, float(ev.get("rewind_snap", 3.22)), sfx_cable_whip() * 0.50, gain=0.55)

    # Assemble master bus
    mix = dry_music + wet_music + sub_bus + sfx_bus

    # Enforce dramatic **0.12s cosmic vacuum silence drop** right before the main snip!
    v0 = int(round(vacuum_start * SR))
    v1 = int(round((main_snip - 0.018) * SR))
    if 0 <= v0 < v1 < n_samples:
        fade_in_v = min(int(0.018 * SR), v1 - v0)
        mix[v0 : v0 + fade_in_v] *= np.linspace(1.0, 0.015, fade_in_v)[:, None]
        mix[v0 + fade_in_v : v1] *= 0.015

    # Clean 2 ms head anti-pop + smooth 0.30s outro fade
    mix[:96] *= np.linspace(0.0, 1.0, 96)[:, None]
    fade_out_n = int(0.32 * SR)
    mix[-fade_out_n:] *= (np.linspace(1.0, 0.0, fade_out_n) ** 1.5)[:, None]

    # HPF 32 Hz (deep sub intact, zero DC mud) + strict mono < 220 Hz
    mix = sos_hp(mix, 32.0, order=4, zero_phase=True)
    mix = mono_below_cutoff(mix, 220.0)

    # Iterative 4x-oversampled peak limiting targeting -13.1 LUFS (center of -12.5..-13.8)
    target_lufs = -13.1
    ceiling_db = -1.05
    gain_db = 0.0
    tmp_wav = out_wav.with_suffix(".tmp.wav")
    measured_lufs = -20.0
    measured_tp = 0.0
    mastered = mix.copy()

    for step in range(8):
        scaled = mix * (10.0 ** (gain_db / 20.0))
        mastered = true_peak_limit(scaled, ceiling_db=ceiling_db, os_factor=4)
        write_wav_24bit(tmp_wav, mastered)
        measured_lufs, measured_tp = measure_ffmpeg_ebur128(tmp_wav)
        err = target_lufs - measured_lufs
        print(f"[audio v2] iter {step+1}: gain={gain_db:+.2f} dB -> {measured_lufs:.2f} LUFS, TP={measured_tp:.2f} dBTP (err={err:+.2f})")
        if -13.7 <= measured_lufs <= -12.6 and measured_tp <= -0.85:
            break
        gain_db += err * 1.15
        gain_db = float(np.clip(gain_db, -18.0, 18.0))

    if tmp_wav.exists():
        tmp_wav.replace(out_wav)

    lr_corr = float(np.corrcoef(mastered[:, 0], mastered[:, 1])[0, 1])
    low_chk = sos_lp(mastered, 180.0, order=4, zero_phase=True)
    low_side_rms = float(np.sqrt(np.mean((0.5 * (low_chk[:, 0] - low_chk[:, 1])) ** 2)))
    low_mid_rms = float(np.sqrt(np.mean((0.5 * (low_chk[:, 0] + low_chk[:, 1])) ** 2)))
    low_side_db = 20.0 * math.log10(max(low_side_rms, 1e-12) / max(low_mid_rms, 1e-12))

    # 30 fps energy + sub-bass curves for camera pulse & cosmic bloom
    n_frames = int(round(duration * fps))
    hop = n_samples / n_frames
    bass_band = sos_lp(mastered, 160.0, order=3)
    rms_curve, bass_curve = [], []
    for fi in range(n_frames):
        s0 = int(round(fi * hop))
        s1 = min(n_samples, int(round((fi + 1) * hop)))
        rms_curve.append(float(np.sqrt(np.mean(mastered[s0:s1] ** 2))))
        bass_curve.append(float(np.sqrt(np.mean(bass_band[s0:s1] ** 2))))

    rms_max = max(max(rms_curve), 1e-9)
    bass_max = max(max(bass_curve), 1e-9)

    payload = {
        "version": "v2_cosmic",
        "bpm": bpm,
        "duration_s": duration,
        "sample_rate": SR,
        "fps": fps,
        "n_samples": n_samples,
        "beats": beat_times,
        "bars": bar_times,
        "events": ev,
        "energy_30fps": [round(v / rms_max, 4) for v in rms_curve],
        "bass_30fps": [round(v / bass_max, 4) for v in bass_curve],
        "mastering": {
            "integrated_lufs": round(measured_lufs, 2),
            "true_peak_dbtp": round(measured_tp, 2),
            "lr_correlation": round(lr_corr, 4),
            "low_band_side_vs_mid_db": round(low_side_db, 2),
            "high_pass_hz": 32,
            "mono_fold_hz": 220,
        },
    }
    out_beats.parent.mkdir(parents=True, exist_ok=True)
    out_beats.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"[audio v2 done] {out_wav} | {duration:.3f}s | {measured_lufs:.2f} LUFS | TP {measured_tp:.2f} dBTP | L/R corr {lr_corr:+.4f} | <180Hz {low_side_db:.1f} dB")
    return payload


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    ap.add_argument("--out-wav", type=Path, default=OUT_WAV)
    ap.add_argument("--out-beats", type=Path, default=OUT_BEATS)
    args = ap.parse_args()
    build_track(args.spec, args.out_wav, args.out_beats)


if __name__ == "__main__":
    main()
