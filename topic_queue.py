"""Weekly fresh-topic queue, fail-closed auto-generator, and used-episode lock for WaitWhatPhysics.

Guarantees:
  - Never repeats any episode_id listed in used_episodes.json.
  - Pre-seeded with 1 generic sample demo spec (ep01_cut_the_string).
  - If fewer than --min (default 2) unused specs remain, attempts to auto-generate fresh
    non-repeating specs via configured Groq/Gemini API (strict schema + physics validation).
  - FAILS CLOSED (exit code 2) if API is unavailable/invalid instead of ever repeating an episode.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
STYLE_SPEC_PATH = ROOT / "style_spec_v2_1.json"
QUEUE_PATH = ROOT / "episode_queue.json"
USED_PATH = ROOT / "used_episodes.json"
EPISODES_DIR = ROOT / "episodes"
BUILD_DIR = ROOT / "build"
ENV_PATH = ROOT / ".env"

SUPPORTED_ENGINES = frozenset({
    "spring_paradox_3d",
    "brachistochrone_3d",
    "falling_slinky_3d",
    "galilean_cannon_3d",
    "pendulum_resonance_3d",
    "orbit_faster_3d",
    "taut_rope_3d",
})

COMMON_PALETTE = {
    "bg": "#060912",
    "bg_elevated": "#0D1526",
    "grid_dot": "rgba(143, 180, 214, 0.24)",
    "grid_line": "rgba(116, 152, 192, 0.085)",
    "chalk": "#F6F7FB",
    "chalk_soft": "#C2D0E2",
    "cyan": "#38E8FF",
    "coral": "#FF6B4A",
    "yellow": "#FFD447",
    "slate": "#A6B8CE",
    "slate_dim": "#4B5D75",
}

COMMON_FONTS = {
    "editorial": "'Bahnschrift SemiCondensed', 'Bahnschrift', 'Segoe UI', sans-serif",
    "sans": "'Bahnschrift', 'Segoe UI', 'Helvetica Neue', Arial, sans-serif",
    "mono": "'Bahnschrift SemiCondensed', 'Bahnschrift', sans-serif",
}

COMMON_SAFE_ZONE = {"x_min": 68, "x_max": 918, "y_min": 165, "y_max": 1540}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _norm_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def load_used_log(path: Path | None = None) -> dict[str, Any]:
    target = USED_PATH if path is None else path
    if not target.exists():
        return {"version": 1, "used": []}
    return json.loads(target.read_text(encoding="utf-8"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def get_used_ids(used_log: dict[str, Any]) -> set[str]:
    return {str(row.get("episode_id", "")).strip() for row in used_log.get("used", []) if row.get("episode_id")}


def get_used_video_sha256s(used_log: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    for row in used_log.get("used", []):
        if not isinstance(row, dict):
            continue
        digest = str(row.get("mp4_sha256") or row.get("video_sha256") or "").strip().lower()
        if re.fullmatch(r"[0-9a-f]{64}", digest):
            out.add(digest)
    return out


STALE_BUILD_ARTIFACTS = (
    "final_short_master_9x16.mp4",
    "video_only_v2_1.mp4",
    "collision_report.json",
    "collision_report_v2_1.json",
    "render_metrics.json",
    "render_metrics_v2_1.json",
    "short_hook_thumbnail.jpg",
    "contact_sheet_v2_1.png",
    "safezone_check_v2_1.png",
    "upload_receipt.json",
)


def purge_stale_build_artifacts(build_dir: Path | None = None) -> list[str]:
    """Delete rendered/report build artifacts so a prior episode's MP4 or QA can never leak into a new episode."""
    target = BUILD_DIR if build_dir is None else build_dir
    removed: list[str] = []
    if not target.exists():
        return removed
    for name in STALE_BUILD_ARTIFACTS:
        p = target / name
        if p.is_file():
            p.unlink()
            removed.append(name)
    return removed


def verify_build_matches_active(build_dir: Path | None = None, used_log_path: Path | None = None) -> tuple[bool, str, dict[str, Any]]:
    """Fail-closed check: active episode_id, reports, MP4 sha256, QA gates, and non-duplicate video hash."""
    bdir = BUILD_DIR if build_dir is None else build_dir
    try:
        active = json.loads((bdir / "active_episode.json").read_text(encoding="utf-8"))
        manifest = json.loads((bdir / "render_manifest.json").read_text(encoding="utf-8"))
        meta = json.loads((bdir / "viral_metadata.json").read_text(encoding="utf-8"))
        col = json.loads((bdir / "collision_report.json").read_text(encoding="utf-8"))
        met = json.loads((bdir / "render_metrics.json").read_text(encoding="utf-8"))
    except Exception as exc:
        return False, f"missing_or_unreadable_build_artifact:{exc}", {}

    master = bdir / "final_short_master_9x16.mp4"
    if not master.is_file():
        return False, "missing_master_mp4", {}

    ep_id = str(active.get("episode_id", "")).strip()
    if not ep_id:
        return False, "missing_active_episode_id", {}
    for label, obj in (("render_manifest", manifest), ("viral_metadata", meta), ("collision_report", col), ("render_metrics", met)):
        got_id = str(obj.get("episode_id", "")).strip()
        if got_id != ep_id:
            return False, f"episode_id_mismatch:{label}={got_id}!=active={ep_id}", {"episode_id": ep_id}

    actual_sha = sha256_file(master)
    for label, obj in (("render_manifest", manifest), ("collision_report", col), ("render_metrics", met)):
        got_sha = str(obj.get("mp4_sha256", "")).strip().lower()
        if not got_sha or got_sha != actual_sha:
            return False, f"mp4_sha256_mismatch:{label}={got_sha[:12]}!=actual={actual_sha[:12]}", {"episode_id": ep_id, "mp4_sha256": actual_sha}

    used_log = load_used_log(used_log_path)
    if ep_id in get_used_ids(used_log):
        return False, f"episode_already_used:{ep_id}", {"episode_id": ep_id, "mp4_sha256": actual_sha}
    if actual_sha in get_used_video_sha256s(used_log):
        return False, f"duplicate_video_sha256:{actual_sha}", {"episode_id": ep_id, "mp4_sha256": actual_sha}

    if int(col.get("overlap_count", 1)) != 0 or int(col.get("safezone_violation_count", 1)) != 0:
        return False, f"collision_or_safezone_violation:{col.get('overlap_count')}/{col.get('safezone_violation_count')}", {"episode_id": ep_id}
    dur = float(col.get("duration_s", 0.0))
    if not (28.0 <= dur <= 38.0):
        return False, f"duration_out_of_range:{dur}", {"episode_id": ep_id}
    return True, "ok", {"episode_id": ep_id, "mp4_sha256": actual_sha, "duration_s": dur, "overlaps": 0, "safezone_violations": 0}


def load_queue(path: Path | None = None) -> dict[str, Any]:
    target = QUEUE_PATH if path is None else path
    if not target.exists():
        return {"version": 1, "episodes": []}
    return json.loads(target.read_text(encoding="utf-8"))


def _base_acts() -> list[dict[str, Any]]:
    return [
        {"id": "hook", "label": "ACT 1 · HOOK (0.0–3.2s)", "start": 0.0, "end": 3.2},
        {"id": "setup", "label": "ACT 2 · SETUP (3.2–8.2s)", "start": 3.2, "end": 8.2},
        {"id": "xray", "label": "ACT 3 · PHYSICS (8.2–14.66s)", "start": 8.2, "end": 14.66},
        {"id": "cut", "label": "ACT 4 · REVEAL (14.66–21.5s)", "start": 14.66, "end": 21.5},
        {"id": "proof", "label": "ACT 5 · PROOF (21.5–26.8s)", "start": 21.5, "end": 26.8},
        {"id": "close", "label": "ACT 6 · QUESTION (26.8–32.0s)", "start": 26.8, "end": 32.0},
    ]


def _base_events() -> dict[str, float]:
    return {
        "hook_hit": 0.0,
        "hook_snip": 1.80,
        "rewind_snap": 3.22,
        "tension_build": 12.60,
        "vacuum_start": 14.66,
        "main_snip": 14.80,
        "rope_whip": 15.22,
        "proof_start": 21.50,
        "proof_badge": 22.10,
        "close_start": 26.80,
        "close_question": 27.20,
    }


def _base_hit_stops() -> list[dict[str, Any]]:
    return [
        {"t": 1.80, "dur": 0.10, "shake": 14, "flash": 0.18, "chroma": 8, "label": "hook_hit"},
        {"t": 14.80, "dur": 0.133, "shake": 20, "flash": 0.22, "chroma": 12, "label": "main_reveal"},
        {"t": 22.10, "dur": 0.10, "shake": 12, "flash": 0.14, "chroma": 6, "label": "proof_lock"},
    ]


def _make_keyframes(ep_id: str) -> list[dict[str, Any]]:
    return [
        {"t": 0.75, "name": f"{ep_id}_01_hook", "label": "1. HOOK (0.75s)"},
        {"t": 5.50, "name": f"{ep_id}_02_setup", "label": "2. SETUP (5.5s)"},
        {"t": 11.00, "name": f"{ep_id}_03_xray", "label": "3. PHYSICS (11.0s)"},
        {"t": 16.40, "name": f"{ep_id}_04_reveal", "label": "4. REVEAL (16.4s)"},
        {"t": 24.00, "name": f"{ep_id}_05_proof", "label": "5. PROOF (24.0s)"},
        {"t": 29.60, "name": f"{ep_id}_06_close", "label": "6. QUESTION (29.6s)"},
    ]


def make_episode_spec(
    episode_id: str,
    title: str,
    topic: str,
    engine: str,
    physics: dict[str, Any],
    copy: dict[str, str],
    description: str,
    tags: list[str],
    bpm: float = 80.0,
    duration_s: float = 32.0,
) -> dict[str, Any]:
    return {
        "meta": {
            "id": episode_id,
            "version": "v2.1",
            "series": "WaitWhatPhysics",
            "handle": "@waitwhatphysics",
            "yt_handle": "@waitwhatphysics8",
            "title": title,
            "topic": topic,
            "duration_s": duration_s,
            "fps": 30,
            "width": 1080,
            "height": 1920,
            "bpm": bpm,
        },
        "safe_zone": COMMON_SAFE_ZONE,
        "assets": {
            "cosmic_nebula_far": "../../assets/cosmic_nebula_far.jpg",
            "cosmic_dust_mid": "../../assets/cosmic_dust_mid.jpg",
        },
        "palette": COMMON_PALETTE,
        "fonts": COMMON_FONTS,
        "engine": engine,
        "physics": physics,
        "rig_layout": {"center_x": 493, "ui_center_x": 493},
        "copy": {
            **copy,
            "close_prompt": copy.get("close_prompt", "Drop your guess below"),
            "handle_tag": "@waitwhatphysics",
        },
        "acts": _base_acts(),
        "events": _base_events(),
        "hit_stops": _base_hit_stops(),
        "keyframes": _make_keyframes(episode_id),
        "extra_keyframes": [],
        "audio": {
            "wav_path": f"soundtrack.wav",
            "beats_path": f"beats.json",
        },
        "publish": {
            "short_title": title,
            "description": description,
            "tags": tags,
        },
    }


BANNED_TITLE_PHRASES = (
    "mind-blowing",
    "mind blowing",
    "defies",
    "defy",
    "paradox",
    "unbelievable",
    "shocking",
    "insane",
    "jaw-dropping",
    "jaw dropping",
    "breaks physics",
    "you won't believe",
    "you wont believe",
    "wait until the end",
    "wait till the end",
    "cinema editorial",
    "glitch in the matrix",
    "#shorts",
)

INTERNAL_TAG_RE = re.compile(r"\bv\d+(?:\.\d+)?\b", re.IGNORECASE)


def validate_title_style(title: str) -> tuple[bool, str]:
    t = str(title or "").strip()
    if not (12 <= len(t) <= 60):
        return False, f"title_length_out_of_range:{len(t)}"
    if ":" in t:
        return False, "title_contains_colon"
    if "—" in t or "–" in t:
        return False, "title_contains_em_dash"
    if "(" in t or ")" in t:
        return False, "title_contains_parentheses"
    if INTERNAL_TAG_RE.search(t):
        return False, "title_contains_version_tag"
    low = t.lower()
    for phrase in BANNED_TITLE_PHRASES:
        if phrase in low:
            return False, f"title_contains_banned_phrase:{phrase}"
    return True, "ok"


def validate_episode_spec(spec: dict[str, Any], existing_ids: set[str], existing_titles: set[str]) -> tuple[bool, str]:
    try:
        meta = spec["meta"]
        ep_id = str(meta["id"]).strip()
        title = str(meta["title"]).strip()
        topic = str(meta["topic"]).strip()
        dur = float(meta["duration_s"])
        engine = str(spec["engine"]).strip()
        copy = spec["copy"]
    except (KeyError, TypeError, ValueError) as exc:
        return False, f"missing_required_field:{exc}"

    if not re.fullmatch(r"[a-z0-9_]{6,64}", ep_id):
        return False, f"invalid_episode_id:{ep_id}"
    if ep_id in existing_ids:
        return False, f"duplicate_episode_id:{ep_id}"
    if _norm_key(title) in existing_titles:
        return False, f"duplicate_title:{title}"
    title_ok, title_reason = validate_title_style(title)
    if not title_ok:
        return False, title_reason
    pub_title = str((spec.get("publish") or {}).get("short_title", "")).strip()
    if pub_title and pub_title != title:
        pub_ok, pub_reason = validate_title_style(pub_title)
        if not pub_ok:
            return False, f"publish_{pub_reason}"
    if not topic:
        return False, "empty_topic"
    if engine not in SUPPORTED_ENGINES:
        return False, f"unsupported_engine:{engine}"
    if not (28.0 <= dur <= 38.0):
        return False, f"duration_out_of_range:{dur}"
    closing = f"{copy.get('close_line2a', '')} {copy.get('close_line2b', '')}".strip()
    if not closing.endswith("?"):
        return False, f"closing_question_missing_question_mark:{closing}"
    if copy.get("handle_tag", "@waitwhatphysics") != "@waitwhatphysics":
        return False, "handle_tag_mismatch"
    if spec.get("safe_zone") != COMMON_SAFE_ZONE:
        return False, "safe_zone_drift"
    return True, "ok"


def seed_default_queue() -> dict[str, Any]:
    """Seed 1 generic sample demo entry (no private scheduled queue bundled)."""
    entries: list[dict[str, Any]] = [
        {
            "episode_id": "ep01_cut_the_string_v2_1",
            "title": "I cut one string and the weight went UP",
            "topic": "Braess's Spring Paradox",
            "engine": "spring_paradox_3d",
            "spec_path": "episodes/ep01_cut_the_string/episode_spec.json",
            "prerendered_mp4": "",
            "status": "ready",
            "source": "sample_demo",
            "seeded_at": _utc_now(),
        }
    ]
    q = {"version": 1, "style_spec": "style_spec_v2_1.json", "episodes": entries}
    _atomic_write_json(QUEUE_PATH, q)
    if not USED_PATH.exists():
        _atomic_write_json(USED_PATH, {"version": 1, "used": []})
    return q

def _load_env_key(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if val:
        return val
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _generate_spec_via_llm(existing_ids: set[str], existing_titles: set[str]) -> tuple[dict[str, Any] | None, str]:
    """Try Groq or Gemini to synthesize 1 fresh non-repeating physics paradox spec. Never logs API keys."""
    engines_list = ", ".join(sorted(SUPPORTED_ENGINES))
    avoid_titles = ", ".join(sorted(existing_titles)[:25])
    prompt = (
        "Return ONLY raw JSON (no markdown) for one new WaitWhatPhysics 32s vertical short episode spec. "
        f"Pick one engine from: [{engines_list}]. "
        f"Do NOT repeat any of these titles/topics: [{avoid_titles}]. "
        "Required keys: episode_id (lowercase a-z0-9_ len 10-40), title, topic, engine, physics (dict of positive floats), "
        "description, tags (list of 5 strings), copy (dict with hook_eyebrow, hook_line2, setup_eyebrow, setup_line2, "
        "setup_bottom, xray_eyebrow, xray_line2, xray_bottom, cut_eyebrow, cut_line2, cut_bottom, proof_eyebrow, "
        "proof_line2, proof_bottom, close_line1, close_line2a, close_line2b ending with '?', close_accent_word). "
        "TITLE RULE (strict): title must be 12-60 chars, conversational, human, and scroll-stopping, tied directly "
        "to the exact visual twist shown on screen (e.g. 'I cut one string and the weight went UP'). "
        "NO colons, NO em-dashes, NO parentheses, NO version tags (v1/v2), NO '#shorts', and NO AI-slop words "
        "('mind-blowing', 'defies', 'paradox', 'unbelievable', 'shocking', 'insane', 'jaw-dropping', 'breaks physics'). "
        "Keep lines concise for mobile readability."
    )

    # Attempt Groq first, then Gemini
    groq_key = _load_env_key("NARRATIVE_GROQ_API_KEY") or _load_env_key("GROQ_API_KEY")
    raw_text = ""
    last_err = "no_llm_api_key"
    if groq_key:
        try:
            body = json.dumps({
                "model": "qwen/qwen3.8-27b",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.7,
                "max_tokens": 900,
            }).encode("utf-8")
            req = urllib.request.Request(
                "https://api.groq.com/openai/v1/chat/completions",
                data=body,
                headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                raw_text = payload["choices"][0]["message"]["content"]
        except Exception as exc:
            last_err = f"groq_failed:{type(exc).__name__}"

    if not raw_text:
        gem_key = _load_env_key("GEMINI_API_KEY")
        if gem_key:
            try:
                body = json.dumps({
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.7, "maxOutputTokens": 900},
                }).encode("utf-8")
                req = urllib.request.Request(
                    f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gem_key}",
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=25) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                    raw_text = payload["candidates"][0]["content"]["parts"][0]["text"]
            except Exception as exc:
                last_err = f"gemini_failed:{type(exc).__name__}"

    if not raw_text:
        return None, last_err

    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.DOTALL).strip()
    try:
        parsed = json.loads(cleaned)
    except Exception:
        return None, "llm_invalid_json"

    spec = make_episode_spec(
        episode_id=str(parsed.get("episode_id", "")).strip(),
        title=str(parsed.get("title", "")).strip(),
        topic=str(parsed.get("topic", "")).strip(),
        engine=str(parsed.get("engine", "")).strip(),
        physics=parsed.get("physics") if isinstance(parsed.get("physics"), dict) else {},
        copy=parsed.get("copy") if isinstance(parsed.get("copy"), dict) else {},
        description=str(parsed.get("description", "")).strip(),
        tags=[str(x) for x in (parsed.get("tags") or ["physics", "waitwhatphysics"])][:6],
    )
    ok, reason = validate_episode_spec(spec, existing_ids, existing_titles)
    if not ok:
        return None, f"llm_validation_failed:{reason}"
    return spec, "ok"


def unused_entries(queue: dict[str, Any], used_log: dict[str, Any]) -> list[dict[str, Any]]:
    used_ids = get_used_ids(used_log)
    return [ep for ep in queue.get("episodes", []) if str(ep.get("episode_id", "")) not in used_ids]


def cmd_ensure_min(min_unused: int, allow_generate: bool = True) -> int:
    q = load_queue()
    used = load_used_log()
    avail = unused_entries(q, used)
    if len(avail) >= min_unused:
        print(json.dumps({"ok": True, "unused_count": len(avail), "min_required": min_unused, "generated": 0}))
        return 0
    if not allow_generate:
        print(json.dumps({"ok": False, "error": "queue_below_minimum_fail_closed", "unused_count": len(avail), "min_required": min_unused}))
        return 2

    existing_ids = get_used_ids(used) | {str(ep.get("episode_id", "")) for ep in q.get("episodes", [])}
    existing_titles = {_norm_key(ep.get("title", "")) for ep in q.get("episodes", [])} | {_norm_key(row.get("title", "")) for row in used.get("used", [])}
    generated = 0
    while len(avail) < min_unused:
        spec, reason = _generate_spec_via_llm(existing_ids, existing_titles)
        if spec is None:
            print(json.dumps({
                "ok": False,
                "error": f"auto_gen_fail_closed:{reason}",
                "unused_count": len(avail),
                "min_required": min_unused,
                "generated": generated,
            }))
            return 2
        ep_id = spec["meta"]["id"]
        ep_dir = EPISODES_DIR / ep_id
        ep_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write_json(ep_dir / "episode_spec.json", spec)
        entry = {
            "episode_id": ep_id,
            "title": spec["meta"]["title"],
            "topic": spec["meta"]["topic"],
            "engine": spec["engine"],
            "spec_path": f"episodes/{ep_id}/episode_spec.json",
            "prerendered_mp4": "",
            "status": "queued",
            "source": "auto_generated",
            "seeded_at": _utc_now(),
        }
        q["episodes"].append(entry)
        existing_ids.add(ep_id)
        existing_titles.add(_norm_key(entry["title"]))
        avail.append(entry)
        generated += 1
        _atomic_write_json(QUEUE_PATH, q)

    print(json.dumps({"ok": True, "unused_count": len(avail), "min_required": min_unused, "generated": generated}))
    return 0


def cmd_prepare_build(episode_id: str = "", ensure_min_n: int = 2, no_autogen: bool = False) -> int:
    q = load_queue()
    used = load_used_log()
    used_ids = get_used_ids(used)

    if ensure_min_n > 0 and len(unused_entries(q, used)) < ensure_min_n:
        rc = cmd_ensure_min(ensure_min_n, allow_generate=not no_autogen)
        if rc != 0:
            return rc
        q = load_queue()

    avail = unused_entries(q, used)
    if episode_id:
        if episode_id in used_ids:
            print(json.dumps({"ok": False, "error": f"episode_already_used:{episode_id}"}))
            return 4
        entry = next((ep for ep in q.get("episodes", []) if ep.get("episode_id") == episode_id), None)
        if entry is None:
            print(json.dumps({"ok": False, "error": f"episode_not_found:{episode_id}"}))
            return 2
    else:
        if not avail:
            print(json.dumps({"ok": False, "error": "no_unused_episodes_fail_closed"}))
            return 2
        entry = avail[0]

    ep_id = entry["episode_id"]
    spec_path = ROOT / entry["spec_path"]
    if not spec_path.exists():
        print(json.dumps({"ok": False, "error": f"spec_missing:{spec_path}"}))
        return 2
    spec = json.loads(spec_path.read_text(encoding="utf-8"))

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    prior_ep_id = ""
    active_file = BUILD_DIR / "active_episode.json"
    if active_file.is_file():
        try:
            prior_ep_id = str(json.loads(active_file.read_text(encoding="utf-8")).get("episode_id", "")).strip()
        except Exception:
            prior_ep_id = ""

    prerender_rel = str(entry.get("prerendered_mp4") or "").strip()
    prerender = (ROOT / prerender_rel) if prerender_rel else None
    has_prerender = bool(prerender and prerender.is_file())
    purged_files: list[str] = []
    # Always purge stale MP4/reports when switching episode_id OR when episode needs a fresh render.
    if prior_ep_id != ep_id or not has_prerender:
        purged_files = purge_stale_build_artifacts(BUILD_DIR)

    pub = spec.get("publish", {})
    title = str(pub.get("short_title") or spec["meta"]["title"]).strip()
    desc = str(pub.get("description") or f"{spec['meta']['topic']} — {spec['copy'].get('close_line2a', '')} {spec['copy'].get('close_line2b', '')}").strip()
    tags = pub.get("tags") or ["physics", "paradox", "science", "waitwhatphysics"]

    meta = {
        "episode_id": ep_id,
        "title": title,
        "short_title": title,
        "longform_title": title,
        "description": desc,
        "tags": tags,
        "handle_ig": "@waitwhatphysics",
        "handle_yt": "@waitwhatphysics8",
        "spec_path": str(spec_path),
    }
    manifest = {
        "episode_id": ep_id,
        "engine": spec["engine"],
        "short_only": True,
        "duration_s": float(spec["meta"]["duration_s"]),
        "mp4_sha256": "",
        "rendered": False,
        "prepared_at": _utc_now(),
    }
    _atomic_write_json(BUILD_DIR / "viral_metadata.json", meta)
    _atomic_write_json(BUILD_DIR / "render_manifest.json", manifest)
    _atomic_write_json(BUILD_DIR / "active_episode.json", {"episode_id": ep_id, "entry": entry, "spec_path": str(spec_path)})

    master_mp4 = BUILD_DIR / "final_short_master_9x16.mp4"
    copied_prerender = False
    mp4_sha = ""
    if has_prerender and prerender is not None:
        candidate_sha = sha256_file(prerender)
        if candidate_sha in get_used_video_sha256s(used):
            print(json.dumps({
                "ok": False,
                "error": f"duplicate_video_sha256:{candidate_sha}",
                "episode_id": ep_id,
                "purged_stale": purged_files,
            }))
            return 4
        shutil.copy2(prerender, master_mp4)
        copied_prerender = True
        mp4_sha = candidate_sha
        manifest["mp4_sha256"] = mp4_sha
        manifest["rendered"] = True
        manifest["rendered_at"] = _utc_now()
        _atomic_write_json(BUILD_DIR / "render_manifest.json", manifest)

        ep_col = ROOT / "out" / "collision_report_v2_1.json"
        if ep_col.is_file():
            col_obj = json.loads(ep_col.read_text(encoding="utf-8"))
            col_obj["episode_id"] = ep_id
            col_obj["engine"] = spec["engine"]
            col_obj["mp4_sha256"] = mp4_sha
            _atomic_write_json(BUILD_DIR / "collision_report.json", col_obj)
        ep_met = ROOT / "out" / "render_metrics_v2_1.json"
        if ep_met.is_file():
            met_obj = json.loads(ep_met.read_text(encoding="utf-8"))
            met_obj["episode_id"] = ep_id
            met_obj["engine"] = spec["engine"]
            met_obj["mp4_sha256"] = mp4_sha
            _atomic_write_json(BUILD_DIR / "render_metrics.json", met_obj)
        thumb = BUILD_DIR / "short_hook_thumbnail.jpg"
        ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
        subprocess.run(
            [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-ss", "1.84", "-i", str(master_mp4), "-frames:v", "1", "-q:v", "2", str(thumb)],
            check=False,
        )

    print(json.dumps({
        "ok": True,
        "episode_id": ep_id,
        "engine": spec["engine"],
        "spec_path": str(spec_path),
        "build_dir": str(BUILD_DIR),
        "prior_episode_id": prior_ep_id,
        "purged_stale": purged_files,
        "prerendered_reused": copied_prerender,
        "mp4_sha256": mp4_sha,
        "unused_remaining_after_post": max(0, len(avail) - 1),
    }))
    return 0


def cmd_is_used(episode_id: str) -> int:
    used = get_used_ids(load_used_log())
    if episode_id in used:
        print(json.dumps({"episode_id": episode_id, "used": True}))
        return 3
    print(json.dumps({"episode_id": episode_id, "used": False}))
    return 0


def cmd_verify_build(build_dir: str = "") -> int:
    bdir = Path(build_dir) if build_dir else BUILD_DIR
    ok, reason, info = verify_build_matches_active(bdir)
    print(json.dumps({"ok": ok, "reason": reason, **info}))
    return 0 if ok else 2


def cmd_mark_used(episode_id: str, receipt_path: str = "", title: str = "", mp4_path: str = "") -> int:
    used_log = load_used_log()
    used_ids = get_used_ids(used_log)
    if episode_id in used_ids:
        print(json.dumps({"ok": False, "error": f"already_marked_used:{episode_id}"}))
        return 4
    resolved_mp4 = Path(mp4_path) if mp4_path else (BUILD_DIR / "final_short_master_9x16.mp4")
    mp4_sha = ""
    if resolved_mp4.is_file():
        mp4_sha = sha256_file(resolved_mp4)
        if mp4_sha in get_used_video_sha256s(used_log):
            print(json.dumps({"ok": False, "error": f"duplicate_video_sha256:{mp4_sha}"}))
            return 4
    receipts: list[dict[str, Any]] = []
    if receipt_path and Path(receipt_path).is_file():
        rdata = json.loads(Path(receipt_path).read_text(encoding="utf-8"))
        receipts = rdata.get("verified_receipts", rdata.get("receipts", [])) if isinstance(rdata, dict) else []
    q = load_queue()
    ep = next((x for x in q.get("episodes", []) if x.get("episode_id") == episode_id), None)
    if ep:
        ep["status"] = "posted"
        ep["posted_at"] = _utc_now()
        if mp4_sha:
            ep["mp4_sha256"] = mp4_sha
        _atomic_write_json(QUEUE_PATH, q)
    used_log.setdefault("used", []).append({
        "episode_id": episode_id,
        "title": title or (ep.get("title", "") if ep else ""),
        "posted_at_utc": _utc_now(),
        "receipts": receipts,
        "mp4_sha256": mp4_sha,
        "sha256_id": hashlib.sha256(episode_id.encode("utf-8")).hexdigest()[:16],
    })
    _atomic_write_json(USED_PATH, used_log)
    print(json.dumps({"ok": True, "episode_id": episode_id, "mp4_sha256": mp4_sha, "used_count": len(used_log["used"])}))
    return 0


def cmd_status() -> int:
    q = load_queue()
    used = load_used_log()
    avail = unused_entries(q, used)
    print(json.dumps({
        "total_in_queue": len(q.get("episodes", [])),
        "unused_count": len(avail),
        "used_count": len(used.get("used", [])),
        "next_episode_id": avail[0]["episode_id"] if avail else None,
        "unused_ids": [ep["episode_id"] for ep in avail],
        "used_ids": sorted(get_used_ids(used)),
    }, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="WaitWhatPhysics weekly topic queue & duplicate lock.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed")
    sub.add_parser("status")
    p_ens = sub.add_parser("ensure-min")
    p_ens.add_argument("--min", type=int, default=2)
    p_ens.add_argument("--no-autogen", action="store_true")
    p_prep = sub.add_parser("prepare-build")
    p_prep.add_argument("--episode-id", default="")
    p_prep.add_argument("--ensure-min", type=int, default=2)
    p_prep.add_argument("--no-autogen", action="store_true")
    p_chk = sub.add_parser("is-used")
    p_chk.add_argument("--episode-id", required=True)
    p_ver = sub.add_parser("verify-build")
    p_ver.add_argument("--build-dir", default="")
    p_purge = sub.add_parser("purge-build")
    p_purge.add_argument("--build-dir", default="")
    p_mk = sub.add_parser("mark-used")
    p_mk.add_argument("--episode-id", required=True)
    p_mk.add_argument("--receipt", default="")
    p_mk.add_argument("--title", default="")
    p_mk.add_argument("--mp4", default="")

    args = ap.parse_args(argv)
    if args.cmd == "seed":
        q = seed_default_queue()
        print(json.dumps({"ok": True, "seeded_total": len(q["episodes"])}))
        return 0
    if args.cmd == "status":
        return cmd_status()
    if args.cmd == "ensure-min":
        return cmd_ensure_min(args.min, allow_generate=not args.no_autogen)
    if args.cmd == "prepare-build":
        return cmd_prepare_build(args.episode_id, ensure_min_n=args.ensure_min, no_autogen=args.no_autogen)
    if args.cmd == "verify-build":
        return cmd_verify_build(args.build_dir)
    if args.cmd == "purge-build":
        removed = purge_stale_build_artifacts(Path(args.build_dir) if args.build_dir else BUILD_DIR)
        print(json.dumps({"ok": True, "purged": removed}))
        return 0
    if args.cmd == "is-used":
        return cmd_is_used(args.episode_id)
    if args.cmd == "mark-used":
        return cmd_mark_used(args.episode_id, receipt_path=args.receipt, title=args.title, mp4_path=args.mp4)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
