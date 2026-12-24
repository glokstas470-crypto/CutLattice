"""Local-only frame inspection: no provider integration, URLs, network or AI inference."""

import json
import shutil
import struct
import subprocess
import zlib
from fractions import Fraction
from .core import Invalid

W = H = 96
FORMATS = {
    ".mp4": "mov",
    ".m4v": "mov",
    ".mov": "mov",
    ".mkv": "matroska",
    ".webm": "matroska",
}
THUMB = f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=area,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,format=rgb24"


def run(cmd, timeout=90):
    if not shutil.which(cmd[0]):
        raise Invalid(cmd[0] + " not found on PATH")
    try:
        p = subprocess.run(
            cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Invalid(cmd[0] + " failed or timed out") from e
    if p.returncode:
        raise Invalid(f"{cmd[0]} could not process the file (exit {p.returncode})")
    return p.stdout


def source(p):
    return [
        "-protocol_whitelist",
        "file,pipe",
        "-threads",
        "1",
        "-f",
        FORMATS[p.suffix.lower()],
        "-i",
        str(p),
    ]


def info(p, rate):
    q = ["ffprobe", "-v", "error", *source(p), "-select_streams", "v:0"]
    meta = json.loads(
        run(
            q
            + [
                "-show_entries",
                "stream=width,height,sample_aspect_ratio,time_base,avg_frame_rate,duration:stream_side_data=rotation:format=duration",
                "-of",
                "json",
            ]
        )
    )
    if not meta.get("streams"):
        raise Invalid("Missing video track: " + p.name)
    s = meta["streams"][0]
    size = int(s["width"]), int(s["height"])
    if any(not 1 <= x <= 8192 for x in size):
        raise Invalid("Unsupported resolution")
    if s.get("sample_aspect_ratio", "1:1") not in ("1:1", "0:1", "N/A") or any(
        q.get("rotation") for q in s.get("side_data_list", [])
    ):
        raise Invalid("Conform to square pixels and bake rotation first")
    duration = s.get("duration") or meta.get("format", {}).get("duration")
    if not duration or duration == "N/A" or not 0 < Fraction(duration) <= 180:
        raise Invalid("Clips must not exceed 180 seconds")
    fs = json.loads(
        run(
            q
            + [
                "-show_frames",
                "-show_entries",
                "frame=best_effort_timestamp,duration,pkt_duration",
                "-of",
                "json",
            ]
        )
    ).get("frames", [])
    if not 2 <= len(fs) <= 22_000:
        raise Invalid("Clip has unsupported frame count")
    try:
        pts = [int(f["best_effort_timestamp"]) for f in fs]
        tb = Fraction(s["time_base"])
    except (ValueError, KeyError, ZeroDivisionError) as e:
        raise Invalid("Missing frame timestamps") from e
    jitter = min(Fraction(1, 10), tb * rate + Fraction(1, 1000000))
    if any(a >= b for a, b in zip(pts, pts[1:])) or any(
        abs((p - pts[0]) * tb * rate - i) > jitter for i, p in enumerate(pts)
    ):
        raise Invalid("Source must be constant frame rate and match project FPS")
    final = fs[-1].get("duration") or fs[-1].get("pkt_duration")
    if final not in ("N/A", None, 0, "0") and abs(int(final) * tb * rate - 1) > jitter:
        raise Invalid("Irregular last frame duration")
    declared = s.get("avg_frame_rate")
    if declared not in ("N/A", None, "0", "0/0") and abs(
        Fraction(declared) - rate
    ) > max(Fraction(1, 1000), rate / 100):
        raise Invalid("Mismatched declared rate")
    return len(fs), *size


def frames(p, idx):
    ix = sorted(set(idx))
    sel = "+".join(f"eq(n\\,{i})" for i in ix)
    raw = run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-filter_threads",
            "1",
            *source(p),
            "-map",
            "0:v:0",
            "-vf",
            f"select={sel},{THUMB}",
            "-fps_mode",
            "passthrough",
            "-frames:v",
            str(len(ix)),
            "-c:v",
            "rawvideo",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
    )
    size = W * H * 3
    if len(raw) != size * len(ix):
        raise Invalid("Could not decode all requested frame edges")
    return {k: raw[i * size : (i + 1) * size] for i, k in enumerate(ix)}


def still(p):
    if p.stat().st_size > 25_000_000:
        raise Invalid("Reference is too large")
    codec = "png" if p.suffix.lower() == ".png" else "mjpeg"
    raw = run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-filter_threads",
            "1",
            "-protocol_whitelist",
            "file,pipe",
            "-threads",
            "1",
            "-f",
            "image2pipe",
            "-c:v",
            codec,
            "-i",
            str(p),
            "-vf",
            THUMB,
            "-frames:v",
            "1",
            "-c:v",
            "rawvideo",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
    )
    if len(raw) != W * H * 3:
        raise Invalid("Reference could not be decoded")
    return raw


def png(rgb, w=W, h=H):
    if len(rgb) != 3 * w * h:
        raise Invalid("Bad RGB buffer")

    def chunk(k, v):
        return (
            struct.pack(">I", len(v))
            + k
            + v
            + struct.pack(">I", zlib.crc32(k + v) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\0" + rgb[i : i + 3 * w] for i in range(0, len(rgb), 3 * w))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 8))
        + chunk(b"IEND", b"")
    )
