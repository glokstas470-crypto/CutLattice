"""Original small lighthouse film, drawn procedurally without stock assets."""

import math
import json
import subprocess
from .core import Invalid
from .media import png

W, H = 128, 80


def art(t, red=False):
    pixels = bytearray(W * H * 3)

    def box(x, y, w, h, c):
        left = max(0, int(x))
        r = min(W, int(x + w))
        top = max(0, int(y))
        b = min(H, int(y + h))
        if r <= left:
            return
        for yy in range(top, b):
            k = (yy * W + left) * 3
            pixels[k : k + 3 * (r - left)] = bytes(c) * (r - left)

    box(0, 0, W, H, (122, 69, 72) if red else (20, 44, 68))
    for dy in range(-11, 12):
        dx = int(math.sqrt(max(0, 121 - dy * dy)))
        box(86 - dx, 22 + dy, 2 * dx + 1, 1, (245, 204, 148))
    for i in range(12):
        box(i * 11, 37 - int(4 * math.sin(i / 2)), 12, 22, (32, 69, 90))
    box(0, 55, W, 25, (39, 101, 112))
    for i in range(18):
        box(
            (i * 21 - int(t * 18)) % (W + 10) - 5,
            58 + (i * 5) % 21,
            6 + i % 5,
            1,
            (72, 148, 151),
        )
    x = int(30 - t * 8)
    night = (12, 28, 48)
    amber = (255, 201, 115)
    coral = (246, 119, 84)
    box(x - 6, 29, 11, 28, (236, 184, 124))
    box(x - 6, 36, 11, 5, coral)
    box(x - 5, 22, 9, 8, night)
    box(x - 3, 24, 5, 4, amber)
    box(x - 7, 20, 13, 2, coral)
    box(x - 4, 18, 7, 2, coral)
    box(x - 9, 54, 17, 2, night)
    boat = int(3 + t * 27)
    box(boat, 57, 13, 3, night)
    box(boat + 2, 60, 9, 2, night)
    box(boat + 5, 49, 2, 8, amber)
    box(boat + 7, 52, 4, 4, coral)
    return bytes(pixels)


def create(folder):
    folder.mkdir(exist_ok=False)
    defs = [
        ("01 Cove", "dawn", 24, 0, False),
        ("01 Cove", "long", 30, 0, False),
        ("02 Crossing", "glide", 24, 1, False),
        ("02 Crossing", "sunset", 24, 1, True),
        ("03 Beacon", "landfall", 24, 2, False),
        ("03 Beacon", "short", 18, 2, False),
    ]
    shots = {}
    for s, t, n, phase, red in defs:
        d = folder / s
        d.mkdir(exist_ok=True)
        p = d / (t + ".mp4")
        raw = b"".join(art(phase + i / (n - 1), red) for i in range(n))
        proc = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-pixel_format",
                "rgb24",
                "-video_size",
                f"{W}x{H}",
                "-framerate",
                "24",
                "-i",
                "pipe:0",
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "1",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "16",
                "-n",
                str(p),
            ],
            input=raw,
            capture_output=True,
            timeout=45,
        )
        if proc.returncode:
            raise Invalid("Couldn't create demo: FFmpeg with libx264 required")
        shots.setdefault(s, []).append(
            dict(
                id=t,
                file=p.relative_to(folder).as_posix(),
                penalty=int(t in ("long", "short")),
            )
        )
    (folder / "landing.png").write_bytes(png(art(3), W, H))
    doc = dict(
        schema=1,
        title="Night crossing",
        fps=24,
        target_frames=72,
        shots=[
            dict(id=k, takes=v, **({"tail_ref": "landing.png"} if i == 2 else {}))
            for i, (k, v) in enumerate(shots.items())
        ],
        joins=[dict(kind="match")] * 2,
    )
    p = folder / "project.json"
    p.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return p
