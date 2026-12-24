#!/usr/bin/env python3
"""Reproduce five camera-footage controls entirely offline (BYO Xiph WebMs)."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
# catalogue: https://media.xiph.org/video/derf/ (each named entry → Lossy WebM)
# name, original SHA-256, scenario, target, expected planned duration, expected take
CASES = [
    (
        "FourPeople_1280x720_60.webm",
        "1e4a5df7e67ae985370321cc2c91b8595f7e3433ad8ee1e84da7a26ff5254deb",
        "continuity",
        96,
        96,
        "unchanged",
    ),
    (
        "Johnny_1280x720_60.webm",
        "58e58fb9d7f980b241123b04146058b12f386f59a6a56db6f293199824772ace",
        "trim+dissolve",
        87,
        87,
        "unchanged",
    ),
    (
        "KristenAndSara_1280x720_60.webm",
        "7d32a6d6864804b986832272ed570a2e4b43552d5958fc1f614d1e7e0fbd2436",
        "intentional-cut",
        96,
        96,
        "negative",
    ),
    (
        "vidyo1_720p_60fps.webm",
        "a090e17dd2c781f16604b2a56989482db05249dd1ac92d36ec0050ea516e36c3",
        "impossible-target",
        100,
        96,
        "unchanged",
    ),
    (
        "vidyo3_720p_60fps.webm",
        "3257e93c21e91abc7b6a5b58e59d89d9fccfa14d98dd15dfb4a1dd07b7e3c70e",
        "director-pin",
        96,
        96,
        "negative",
    ),
]


def need(condition, text):
    if not condition:
        raise ValueError(text)


def sha(path):
    with path.open("rb") as file:
        h = hashlib.sha256()
        for block in iter(lambda: file.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def run(cmd, expected=0):
    p = subprocess.run(
        [os.fspath(arg) for arg in cmd],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=180,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    need(
        p.returncode == expected,
        f"{cmd[0]}: expected exit {expected}, got {p.returncode}: {p.stdout[-1000:]} {p.stderr[-1000:]}",
    )
    return p.stdout


def stream_info(path):
    return json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-threads",
                "1",
                "-count_frames",
                "-show_entries",
                "stream=codec_type,width,height,nb_read_frames,avg_frame_rate",
                "-of",
                "json",
                path,
            ]
        )
    )["streams"]


def prepare(src, d, case):
    name, expected_sha, scenario, target, _, _ = case
    need(
        src.is_file() and sha(src) == expected_sha,
        f"Missing or unexpected Xiph file: {name}",
    )
    d.mkdir()
    # Time-normalization here creates fixtures only; no retiming by CutLattice.
    for ident, skip, fx in (
        ("lead", 0, ""),
        ("unchanged", 2, ""),
        ("negative", 2, ",negate"),
    ):
        run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-filter_threads",
                "1",
                "-threads",
                "1",
                "-ss",
                str(skip),
                "-i",
                src,
                "-map",
                "0:v:0",
                "-vf",
                "fps=24,scale=320:180:flags=area" + fx,
                "-frames:v",
                "48",
                "-an",
                "-sn",
                "-dn",
                "-map_metadata",
                "-1",
                "-c:v",
                "libx264",
                "-threads",
                "1",
                "-pix_fmt",
                "yuv420p",
                "-n",
                d / (ident + ".mp4"),
            ]
        )
    lead = {"id": "lead", "file": "lead.mp4"}
    neg = {"id": "negative", "file": "negative.mp4"}
    pos = {"id": "unchanged", "file": "unchanged.mp4"}
    join = {"kind": "match"}
    if scenario == "trim+dissolve":
        lead["in_frame"] = 3
        join["overlap_frames"] = 6
    if scenario == "intentional-cut":
        join["kind"] = "cut"
        pos["penalty"] = 1
    manifest = {
        "schema": 1,
        "title": "Camera control",
        "fps": 24,
        "target_frames": target,
        "shots": [{"id": "A", "takes": [lead]}, {"id": "B", "takes": [neg, pos]}],
        "joins": [join],
    }
    (d / "project.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )


def exercise(src, d, case, check_otio=False):
    name, expected_sha, scenario, target, planned, take = case
    originals = {
        n: sha(d / n)
        for n in ("lead.mp4", "unchanged.mp4", "negative.mp4", "project.json")
    }
    exact = planned == target
    dest = d / "review"
    base = [sys.executable, "-m", "cutlattice", "plan", d / "project.json"]
    cmd = base + ["--out", dest]
    if check_otio and exact:
        cmd.append("--otio")
    if scenario == "director-pin":
        cmd += ["--pin", "B=negative"]
    run(cmd + (["--preview"] if exact else []), expected=0 if exact else 2)
    r = json.loads((dest / "plan.json").read_text(encoding="utf-8"))
    need(
        r["frames"] == planned and r["exact"] == exact and r["target_frames"] == target,
        f"{name}: unexpected solution",
    )
    need(
        [x["take"] for x in r["selection"]] == ["lead", take],
        f"{name}: unexpected selected takes",
    )
    seam = r["seams"][0]
    rgb = seam["rgb_delta_per_mille"]
    need(isinstance(rgb, int) and 0 <= rgb <= 1000, f"{name}: invalid boundary score")
    if scenario == "intentional-cut":
        need(
            rgb > 30 and seam["scored_cost"] == 0,
            f"{name}: deliberate cut was charged or negative control missing",
        )
    if not exact:
        need(
            r["nearest_below"] == planned and r["nearest_above"] is None,
            f"{name}: incorrect near-fit witnesses",
        )
    a, b = r["selection"]
    end_a, start_b = (45, 39) if scenario == "trim+dissolve" else (48, 48)
    need(
        (a["timeline_in"], a["timeline_out"], b["timeline_in"], b["timeline_out"])
        == (0, end_a, start_b, planned),
        f"{name}: bad half-open timeline",
    )
    proxy = dest / "preview.mp4"
    decoded = None
    if exact:
        streams = stream_info(proxy)
        need(
            len(streams) == 1 and streams[0]["codec_type"] == "video",
            f"{name}: unexpected proxy streams",
        )
        decoded = int(streams[0]["nb_read_frames"])
        need(decoded == planned, f"{name}: decoded {decoded}, expected {planned}")
    else:
        need(not proxy.exists(), f"{name}: near-fit proxy was emitted")
        # Prove a caller cannot accidentally render an inexact edit.
        reject_dir = d / "near-preview-refused"
        run(base + ["--out", reject_dir, "--preview"], expected=1)
        need(not (reject_dir / "preview.mp4").exists(), f"{name}: near fit rendered")
    exported = None
    if check_otio:
        if exact:
            import opentimelineio as otio
            from urllib.parse import unquote

            edit = otio.adapters.read_from_file(str(dest / "timeline.otio"))
            exported = int(edit.duration().value)
            need(
                edit.duration().value == planned and len(edit.tracks) == 1,
                f"{name}: incorrect editable duration",
            )
            track = edit.tracks[0]
            clips = list(track.find_clips())
            need(
                track.kind == "Video" and len(clips) == 2,
                f"{name}: incorrect track/clip count",
            )
            for clip, row in zip(clips, (a, b)):
                need(
                    (dest / unquote(clip.media_reference.target_url)).resolve()
                    == (d / (row["take"] + ".mp4")).resolve(),
                    f"{name}: wrong source reference",
                )
                need(
                    (
                        clip.visible_range().start_time.value,
                        clip.visible_range().end_time_exclusive().value,
                    )
                    == (row["source_in"], row["source_out"]),
                    f"{name}: wrong visible source range",
                )
            if scenario == "trim+dissolve":
                transition = track[1]
                need(
                    isinstance(transition, otio.schema.Transition)
                    and (
                        transition.range_in_parent().start_time.value,
                        transition.range_in_parent().duration.value,
                    )
                    == (39, 6),
                    f"{name}: incorrect transition",
                )
            else:
                need(len(track) == 2, f"{name}: spurious transition")
        else:
            refused = d / "near-edit-refused"
            run(base + ["--out", refused, "--otio"], expected=1)
            need(not refused.exists(), f"{name}: partial near-fit edit was left")
    html = (dest / "review.html").read_text(encoding="utf-8")
    need(str(d) not in html and str(src) not in html, f"{name}: local path exposed")
    need(
        sha(src) == expected_sha and all(sha(d / n) == h for n, h in originals.items()),
        f"{name}: originals changed",
    )
    return dict(
        sample=name,
        scenario=scenario,
        source_sha256=expected_sha,
        status="pass",
        chosen=take,
        target=target,
        planned=planned,
        decoded_proxy=decoded,
        seam_delta_per_mille=rgb,
        **({"editable_frames": exported} if check_otio else {}),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "media", type=Path, help="local folder with the five unmodified Lossy WebMs"
    )
    p.add_argument(
        "--prepare-only",
        type=Path,
        metavar="NEW_FOLDER",
        help="only create 15 small derived fixtures and 5 manifests",
    )
    p.add_argument(
        "--otio",
        action="store_true",
        help="also round-trip exact picture edits through the official OTIO reader",
    )
    args = p.parse_args()
    collection = args.media.resolve()
    with tempfile.TemporaryDirectory(prefix="cutlattice-camera-") as tmp:
        base = Path(tmp)
        if args.prepare_only:
            base = args.prepare_only.resolve()
            base.mkdir(exist_ok=False)
        rows = []
        for i, case in enumerate(CASES):
            src = collection / case[0]
            d = base / str(i + 1)
            prepare(src, d, case)
            if not args.prepare_only:
                rows.append(exercise(src, d, case, args.otio))
            print(
                f"{case[0]}: {'prepared' if args.prepare_only else 'passed'}",
                file=sys.stderr,
            )
        if not args.prepare_only:
            print(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
        sys.exit(f"Field check failed: {e}")
