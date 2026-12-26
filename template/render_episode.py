"""Deterministic Playwright + FFmpeg renderer for WaitWhatPhysics v2 (2.5D/3D Cosmic).

Produces:
  - out/video_only.mp4           (H.264 High@4.1, 1080x1920, 30 fps, yuv420p, bt709/bt709/bt709)
  - out/waitwhatphysics_v2_test.mp4 (muxed with soundtrack_v2.wav -> AAC-LC 48kHz stereo 256k, +faststart)
  - out/keyframes/kf_*.png       (6 primary act keyframes + extra impact/whip snapshots)
  - out/contact_sheet_v2.png     (3x2 labeled grid)
  - out/safezone_check_v2.png    (3x2 grid with red safe-zone margin overlay)
  - out/collision_report_v2.json (0.25s audit: overlaps=0, safezone_violations=0)
  - out/render_metrics_v2.json   (ffprobe specs, loudness, TP, L/R corr, duration, collisions)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HTML = ROOT / "template" / "index.html"
DEFAULT_SPEC = ROOT / "episodes" / "ep01_cut_the_string" / "episode_spec.json"
DEFAULT_OUT_DIR = ROOT / "out"
DEFAULT_FINAL_NAME = "waitwhatphysics_v2_1_test.mp4"


def resolve_bin(name: str) -> str:
    import os
    import shutil

    found = shutil.which(name)
    if found:
        return found
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        winget_root = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if winget_root.is_dir():
            hits = list(winget_root.glob(f"Gyan.FFmpeg*/**/bin/{name}.exe"))
            if hits:
                return str(hits[0])
    return name


FFMPEG = resolve_bin("ffmpeg")
FFPROBE = resolve_bin("ffprobe")


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def load_spec_and_beats(spec_path: Path) -> tuple[dict, dict | None, Path | None]:
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    # Rewrite asset relative paths to absolute file:/// URIs so template/index.html loads them cleanly!
    resolved_assets = {}
    for k, rel in spec.get("assets", {}).items():
        ap = (spec_path.parent / rel).resolve()
        resolved_assets[k] = ap.as_uri() if ap.exists() else ""
    spec["assets"] = resolved_assets

    audio_cfg = spec.get("audio", {})
    beats_data = None
    wav_path = None
    if audio_cfg.get("beats_path"):
        bp = (spec_path.parent / audio_cfg["beats_path"]).resolve()
        if bp.exists():
            beats_data = json.loads(bp.read_text(encoding="utf-8"))
    if audio_cfg.get("wav_path"):
        wp = (spec_path.parent / audio_cfg["wav_path"]).resolve()
        if wp.exists():
            wav_path = wp
    return spec, beats_data, wav_path


def boxes_overlap(a: dict, b: dict, pad: float = 2.0) -> bool:
    ax1, ay1 = a["x"] - pad, a["y"] - pad
    ax2, ay2 = a["x"] + a["w"] + pad, a["y"] + a["h"] + pad
    bx1, by1 = b["x"], b["y"]
    bx2, by2 = b["x"] + b["w"], b["y"] + b["h"]
    return not (ax2 <= bx1 or bx2 <= ax1 or ay2 <= by1 or by2 <= ay1)


def audit_collisions(page, spec: dict, step_s: float = 0.25) -> dict:
    dur = float(spec["meta"]["duration_s"])
    sz = spec["safe_zone"]
    times = []
    t = 0.0
    while t <= dur + 1e-6:
        times.append(round(min(t, dur), 4))
        t += step_s

    overlaps, violations = [], []
    max_labels = 0
    for ts in times:
        page.evaluate(f"() => window.renderAtTime({ts:.6f})")
        boxes = page.evaluate("() => window.getLabelBoxes()")
        max_labels = max(max_labels, len(boxes))
        tol = 0.5
        for b in boxes:
            issues = []
            if b["x"] < sz["x_min"] - tol:
                issues.append(f"left={b['x']:.1f}<{sz['x_min']}")
            if b["x"] + b["w"] > sz["x_max"] + tol:
                issues.append(f"right={b['x']+b['w']:.1f}>{sz['x_max']}")
            if b["y"] < sz["y_min"] - tol:
                issues.append(f"top={b['y']:.1f}<{sz['y_min']}")
            if b["y"] + b["h"] > sz["y_max"] + tol:
                issues.append(f"bottom={b['y']+b['h']:.1f}>{sz['y_max']}")
            if issues:
                violations.append({"t": ts, "id": b["id"], "text": b["text"], "box": b, "issues": issues})
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                if boxes_overlap(boxes[i], boxes[j], pad=2.0):
                    overlaps.append({"t": ts, "a": boxes[i], "b": boxes[j]})

    return {
        "step_s": step_s,
        "duration_s": dur,
        "samples_checked": len(times),
        "max_labels_in_frame": max_labels,
        "safe_zone": sz,
        "overlap_count": len(overlaps),
        "safezone_violation_count": len(violations),
        "overlaps": overlaps[:50],
        "safezone_violations": violations[:50],
    }


def make_contact_sheets(frame_items, safe_zone, out_clean: Path, out_safe: Path, width: int = 1080, height: int = 1920) -> None:
    tile_w, tile_h = 540, 960
    pad, label_h, cols, rows = 18, 46, 3, 2
    sx, sy = tile_w / width, tile_h / height
    sheet_w = cols * tile_w + (cols + 1) * pad
    sheet_h = rows * (tile_h + label_h) + (rows + 1) * pad

    sheet = Image.new("RGB", (sheet_w, sheet_h), (6, 9, 18))
    safe_sheet = Image.new("RGB", (sheet_w, sheet_h), (6, 9, 18))
    draw = ImageDraw.Draw(sheet)
    sdraw = ImageDraw.Draw(safe_sheet)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", 22)
        sfont = ImageFont.truetype(r"C:\Windows\Fonts\consola.ttf", 14)
    except OSError:
        font = sfont = ImageFont.load_default()

    for idx, (fp, label) in enumerate(frame_items[:6]):
        r, c = idx // cols, idx % cols
        x = pad + c * (tile_w + pad)
        y = pad + r * (tile_h + label_h + pad)
        im = Image.open(fp).convert("RGB").resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        sheet.paste(im, (x, y))
        draw.rectangle([x, y + tile_h, x + tile_w, y + tile_h + label_h], fill=(14, 21, 36))
        draw.text((x + 14, y + tile_h + 10), label, fill=(255, 212, 71), font=font)

        overlay = Image.new("RGBA", (tile_w, tile_h), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        zx1, zx2 = int(round(safe_zone["x_min"] * sx)), int(round(safe_zone["x_max"] * sx))
        zy1, zy2 = int(round(safe_zone["y_min"] * sy)), int(round(safe_zone["y_max"] * sy))
        rf = (255, 59, 59, 44)
        od.rectangle([0, 0, tile_w, zy1], fill=rf)
        od.rectangle([0, zy2, tile_w, tile_h], fill=rf)
        od.rectangle([0, zy1, zx1, zy2], fill=rf)
        od.rectangle([zx2, zy1, tile_w, zy2], fill=rf)
        od.rectangle([zx1, zy1, zx2, zy2], outline=(255, 72, 72, 235), width=2)
        od.text((zx1 + 6, zy1 + 4), f"SAFE {safe_zone['x_min']}..{safe_zone['x_max']}, {safe_zone['y_min']}..{safe_zone['y_max']}", fill=(255, 115, 115, 240), font=sfont)
        safe_sheet.paste(Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB"), (x, y))
        sdraw.rectangle([x, y + tile_h, x + tile_w, y + tile_h + label_h], fill=(14, 21, 36))
        sdraw.text((x + 14, y + tile_h + 10), f"{label} [SAFE]", fill=(255, 120, 120), font=font)

    out_clean.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_clean, optimize=True)
    safe_sheet.save(out_safe, optimize=True)


def measure_audio_stats(mp4_path: Path) -> dict:
    eb = run_cmd([FFMPEG, "-hide_banner", "-nostats", "-i", str(mp4_path), "-af", "ebur128=peak=true", "-f", "null", "-"], check=False)
    m_i = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", eb.stderr)
    m_tp = re.findall(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", eb.stderr)
    m_lra = re.findall(r"LRA:\s*(-?\d+(?:\.\d+)?)\s*LU", eb.stderr)
    pcm = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(mp4_path), "-vn", "-ac", "2", "-ar", "48000", "-f", "f32le", "-"], capture_output=True, check=False)
    lr_corr, clipped = None, 0
    if pcm.returncode == 0 and len(pcm.stdout) >= 16:
        arr = np.frombuffer(pcm.stdout, dtype=np.float32).reshape(-1, 2)
        lr_corr = round(float(np.corrcoef(arr[:, 0], arr[:, 1])[0, 1]), 4)
        clipped = int(np.sum(np.abs(arr) >= 0.9999))
    return {
        "integrated_lufs": float(m_i[-1]) if m_i else None,
        "true_peak_dbtp": float(m_tp[-1]) if m_tp else None,
        "lra_lu": float(m_lra[-1]) if m_lra else None,
        "post_aac_lr_correlation": lr_corr,
        "clipped_samples": clipped,
    }


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _extract_hook_thumb(mp4_path: Path, thumb_path: Path, seek_s: float = 1.84) -> bool:
    res = run_cmd(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{seek_s:.2f}", "-i", str(mp4_path), "-frames:v", "1", "-q:v", "2", str(thumb_path)],
        check=False,
    )
    return res.returncode == 0 and thumb_path.is_file()


def render_episode(html_path: Path, spec_path: Path, out_dir: Path, final_name: str, audit_only: bool = False) -> int:
    spec, beats, wav_path = load_spec_and_beats(spec_path)
    meta = spec["meta"]
    episode_id = str(meta.get("id", "")).strip()
    engine_name = str(spec.get("engine", "")).strip()
    w, h, fps, dur = int(meta["width"]), int(meta["height"]), int(meta["fps"]), float(meta["duration_s"])
    total_frames = int(round(fps * dur))

    out_dir.mkdir(parents=True, exist_ok=True)
    kf_dir = out_dir / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)
    video_only = out_dir / "video_only_v2_1.mp4"
    final_mp4 = out_dir / final_name
    collision_path = out_dir / "collision_report_v2_1.json"
    collision_std_path = out_dir / "collision_report.json"
    contact_path = out_dir / "contact_sheet_v2_1.png"
    safezone_path = out_dir / "safezone_check_v2_1.png"
    metrics_path = out_dir / "render_metrics_v2_1.json"
    metrics_std_path = out_dir / "render_metrics.json"
    manifest_path = out_dir / "render_manifest.json"
    thumb_path = out_dir / "short_hook_thumbnail.jpg"

    t0 = time.perf_counter()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
        page.goto(html_path.as_uri(), wait_until="load")
        page.evaluate("() => window.episodeReady")
        init_res = page.evaluate("async ([s, b]) => await window.loadEpisode(s, b)", [spec, beats])
        phys = init_res["phys"]
        assets_ok = init_res["assets"]
        print(f"[assets] loaded={assets_ok}")
        if "yM_before" in phys:
            print(f"[physics] yM_before={phys['yM_before']:.2f}m -> yM_after={phys['yM_after']:.2f}m (+{phys['delta_cm']}cm), U={phys['U_before']:.1f}J->{phys['U_after']:.1f}J")
        else:
            print(f"[physics] engine={spec.get('engine')} params={phys}")

        collision = audit_collisions(page, spec, step_s=0.25)
        collision["episode_id"] = episode_id
        collision["engine"] = engine_name
        collision_path.write_text(json.dumps(collision, indent=2), encoding="utf-8")
        collision_std_path.write_text(json.dumps(collision, indent=2), encoding="utf-8")
        print(f"[audit] {collision['samples_checked']} samples | overlaps={collision['overlap_count']} | safezone_violations={collision['safezone_violation_count']}")

        frame_items = []
        for kf in spec.get("keyframes", []):
            ts = float(kf["t"])
            page.evaluate(f"() => window.renderAtTime({ts:.6f})")
            fp = kf_dir / f"{kf['name']}.png"
            page.screenshot(path=str(fp), type="png")
            frame_items.append((fp, kf["label"]))
            print(f"[kf] {fp.name} (t={ts:.2f}s)")
        for xkf in spec.get("extra_keyframes", []):
            page.evaluate(f"() => window.renderAtTime({float(xkf['t']):.6f})")
            page.screenshot(path=str(kf_dir / f"{xkf['name']}.png"), type="png")

        make_contact_sheets(frame_items, spec["safe_zone"], contact_path, safezone_path, w, h)
        print(f"[sheets] Saved {contact_path.name} + {safezone_path.name}")

        if audit_only:
            browser.close()
            return 2 if (collision["overlap_count"] or collision["safezone_violation_count"]) else 0

        if collision["overlap_count"] > 0 or collision["safezone_violation_count"] > 0:
            print("[ERROR] Collisions or safe-zone violations found! Fix before --full.", file=sys.stderr)
            browser.close()
            return 2

        proc = subprocess.Popen([
            FFMPEG, "-y", "-f", "image2pipe", "-vcodec", "mjpeg", "-framerate", str(fps), "-i", "-",
            "-c:v", "libx264", "-profile:v", "high", "-level:v", "4.1", "-preset", "medium", "-crf", "16",
            "-pix_fmt", "yuv420p", "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-r", str(fps), "-frames:v", str(total_frames), "-movflags", "+faststart", str(video_only),
        ], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin is not None
        canvas = page.locator("#c")

        for i in range(total_frames):
            page.evaluate(f"() => window.renderAtTime({(i / fps):.6f})")
            proc.stdin.write(canvas.screenshot(type="jpeg", quality=96))
            if (i + 1) % 120 == 0 or i == 0 or i == total_frames - 1:
                el = time.perf_counter() - t0
                rate = (i + 1) / max(el, 1e-6)
                print(f"[render v2] {i+1:4d}/{total_frames}  t={i/fps:5.2f}s  {rate:5.1f} fps  ETA {(total_frames-i-1)/max(rate,1e-6):4.1f}s", flush=True)
        browser.close()

    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    if proc.wait() != 0:
        print(err[-2000:], file=sys.stderr)
        return 3

    if wav_path and wav_path.exists():
        mres = run_cmd([
            FFMPEG, "-y", "-i", str(video_only), "-i", str(wav_path),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy",
            "-bsf:v", "h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1:video_full_range_flag=0",
            "-af", "alimiter=limit=-2.0dB:attack=2:release=50:level=false",
            "-c:a", "aac", "-profile:a", "aac_low", "-b:a", "256k", "-ar", "48000", "-ac", "2",
            "-t", f"{dur:.3f}", "-movflags", "+faststart", str(final_mp4),
        ], check=False)
        if mres.returncode != 0:
            print("MUX FAILED:\n", mres.stderr[-2000:], file=sys.stderr)
            return mres.returncode
    else:
        final_mp4.write_bytes(video_only.read_bytes())

    probe = json.loads(run_cmd([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(final_mp4)]).stdout)
    v_s = next(s for s in probe["streams"] if s["codec_type"] == "video")
    a_s = next((s for s in probe["streams"] if s["codec_type"] == "audio"), None)
    astats = measure_audio_stats(final_mp4) if a_s else {}
    mp4_sha256 = sha256_file(final_mp4)
    rendered_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    hook_seek = float((spec.get("events") or {}).get("hook_snip", 1.84))
    _extract_hook_thumb(final_mp4, thumb_path, seek_s=min(max(hook_seek, 0.5), max(0.5, dur - 1.0)))

    collision["mp4_sha256"] = mp4_sha256
    collision["rendered_at"] = rendered_at
    collision_path.write_text(json.dumps(collision, indent=2), encoding="utf-8")
    collision_std_path.write_text(json.dumps(collision, indent=2), encoding="utf-8")

    metrics = {
        "episode_id": episode_id,
        "engine": engine_name,
        "mp4_sha256": mp4_sha256,
        "rendered_at": rendered_at,
        "version": meta.get("version", "v2.1"),
        "final_mp4": str(final_mp4),
        "video_only_mp4": str(video_only),
        "size_mb": round(int(probe["format"]["size"]) / (1024 * 1024), 2),
        "duration_s": round(float(probe["format"]["duration"]), 4),
        "assets_loaded": assets_ok,
        "video": {
            "codec": v_s["codec_name"], "profile": v_s.get("profile"), "level": v_s.get("level"),
            "resolution": f"{v_s['width']}x{v_s['height']}", "pix_fmt": v_s.get("pix_fmt"),
            "color_range": v_s.get("color_range"), "color_space": v_s.get("color_space"),
            "color_primaries": v_s.get("color_primaries"), "color_transfer": v_s.get("color_transfer"),
            "fps": v_s.get("r_frame_rate"), "nb_frames": int(v_s.get("nb_frames", 0)),
        },
        "audio": {
            "codec": a_s.get("codec_name") if a_s else None, "profile": a_s.get("profile") if a_s else None,
            "sample_rate": int(a_s.get("sample_rate", 0)) if a_s else None,
            "channels": int(a_s.get("channels", 0)) if a_s else None,
            "kbps": round(int(a_s.get("bit_rate", 0)) / 1000, 1) if a_s else None,
            **astats,
        },
        "collisions": {
            "overlap_count": collision["overlap_count"],
            "safezone_violation_count": collision["safezone_violation_count"],
            "samples_checked": collision["samples_checked"],
        },
        "physics_verified": phys,
        "render_elapsed_s": round(time.perf_counter() - t0, 2),
    }
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    metrics_std_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    manifest_obj = {}
    if manifest_path.is_file():
        try:
            manifest_obj = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest_obj = {}
    manifest_obj.update({
        "episode_id": episode_id,
        "engine": engine_name,
        "short_only": True,
        "duration_s": round(float(probe["format"]["duration"]), 4),
        "mp4_sha256": mp4_sha256,
        "rendered": True,
        "rendered_at": rendered_at,
    })
    manifest_path.write_text(json.dumps(manifest_obj, indent=2), encoding="utf-8")
    print(f"[done v2] {final_mp4} ({metrics['size_mb']} MB, {metrics['duration_s']}s, sha256={mp4_sha256[:12]}...) | "
          f"LUFS={astats.get('integrated_lufs')} TP={astats.get('true_peak_dbtp')} corr={astats.get('post_aac_lr_correlation')} | overlaps={collision['overlap_count']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", type=Path, default=DEFAULT_HTML)
    ap.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    ap.add_argument("--final-name", type=str, default=DEFAULT_FINAL_NAME)
    ap.add_argument("--audit-only", action="store_true")
    args = ap.parse_args()
    return render_episode(args.html, args.spec, args.out_dir, args.final_name, audit_only=args.audit_only)


if __name__ == "__main__":
    raise SystemExit(main())
