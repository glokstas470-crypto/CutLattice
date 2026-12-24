"""An exact, deterministic shortest path over (shot, last take, elapsed frames)."""

from dataclasses import dataclass
from functools import lru_cache
from fractions import Fraction
from pathlib import Path
import json
import wave
import re


class Invalid(ValueError):
    pass


@dataclass(frozen=True)
class Take:
    id: str
    length: int
    head: bytes = b""
    tail: bytes = b""
    cost: int = 0


def diff(a, b):
    if not a or len(a) != len(b):
        raise Invalid("Missing or mismatched endpoint pixels")
    denom = 255 * len(a)
    return (1000 * sum(abs(x - y) for x, y in zip(a, b)) + denom // 2) // denom


def bounded(n, low, high, label):
    if type(n) is not int or not low <= n <= high:
        raise Invalid(f"{label}: expected integer {low}..{high}")
    return n


def ident(s):
    if not isinstance(s, str) or not re.fullmatch(r"[\w][\w .-]{0,79}", s):
        raise Invalid(
            "ID/title must be 1–80 letters, digits, spaces, underscores, dots or dashes"
        )
    return s


def obj(x, allowed, required, label):
    if type(x) is not dict or set(x) - set(allowed) or set(required) - set(x):
        raise Invalid(f"Unknown or missing field in {label}")


def local(root, raw, extensions):
    if (
        not isinstance(raw, str)
        or not raw
        or len(raw) > 1024
        or "\x00" in raw
        or ":" in raw
        or "\\" in raw
    ):
        raise Invalid("Use a local relative filename")
    p = Path(raw)
    if p.is_absolute() or ".." in p.parts:
        raise Invalid("Paths must remain in the project")
    p = (root / p).resolve()
    if (
        not p.is_relative_to(root)
        or not p.is_file()
        or p.suffix.lower() not in extensions
    ):
        raise Invalid("Invalid file in project: " + raw)
    return p


def read_manifest(path):
    def unique(items):
        d = {}
        for k, v in items:
            if k in d:
                raise Invalid("Duplicate JSON key: " + k)
            d[k] = v
        return d

    if not path.is_file() or path.stat().st_size > 1_000_000:
        raise Invalid("Use a manifest under 1 MB")
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def voice(path, fps):
    try:
        with wave.open(str(path), "rb") as w:
            n = w.getnframes()
            sr = w.getframerate()
            if not sr or not n:
                raise Invalid("Empty PCM WAV")
            w.setpos(n - 1)
            if len(w.readframes(1)) != w.getnchannels() * w.getsampwidth():
                raise Invalid("Truncated PCM WAV: missing final sample")
            return {
                "sample_frames": n,
                "sample_rate": sr,
                "required_video_frames": -(
                    -(n * fps.numerator) // (sr * fps.denominator)
                ),
            }
    except (EOFError, wave.Error) as e:
        raise Invalid("Expected a readable PCM WAV") from e


def solve(rows, joins, target, windows=None):
    if not rows or len(joins) != len(rows) - 1:
        raise Invalid("Define one boundary per adjacent shot")
    if (
        len(rows) > 50
        or any(len(row) > 32 for row in rows)
        or sum(map(len, rows)) > 160
    ):
        raise Invalid("Project exceeds 50 shots, 32 takes per shot or 160 takes")
    bounded(target, 1, 2_000_000, "target_frames")
    windows = windows if windows is not None else [None] * len(rows)
    if len(windows) != len(rows):
        raise Invalid("Invalid cue count")
    for w in windows:
        if w is not None and (
            type(w) not in (tuple, list)
            or len(w) != 2
            or not all(type(x) is int for x in w)
            or not 0 <= w[0] <= w[1] <= 2_000_000
        ):
            raise Invalid("End windows are inclusive pairs of timeline frames")
    for kind, n in joins:
        if kind not in ("cut", "match"):
            raise Invalid("Join must be cut/match")
        bounded(n, 0, 2000, "overlap_frames")
    elig = []
    excluded = []
    for i, row in enumerate(rows):
        if not row or len({t.id for t in row}) != len(row):
            raise Invalid("Empty shot or duplicate take")
        handles = (joins[i - 1][1] if i else 0) + (joins[i][1] if i < len(joins) else 0)
        ids = []
        for j, t in enumerate(row):
            if t.cost < 0 or t.length < 1:
                raise Invalid("Invalid take length/cost")
            if t.length > handles:
                ids.append(j)
            else:
                excluded.append([i, j, handles])
        if not ids:
            raise Invalid(f"No take in shot {i + 1} has enough frames for its overlaps")
        elig.append(ids)

    def fits(i, n):
        return windows[i] is None or windows[i][0] <= n <= windows[i][1]

    @lru_cache(None)
    def edge(i, old, new):
        return (
            diff(rows[i][old].tail, rows[i + 1][new].head)
            if joins[i][0] == "match"
            else 0
        )

    state = {
        (k, rows[0][k].length): (rows[0][k].cost, (k,))
        for k in elig[0]
        if fits(0, rows[0][k].length)
    }
    if not state:
        raise Invalid("No take fits the timing cue for shot 1")
    work = 0
    for i in range(1, len(rows)):
        nxt = {}
        for (last, dur), (cost, path) in state.items():
            for k in elig[i]:
                work += 1
                if work > 3_000_000:
                    raise Invalid(
                        "Search limit reached; pin alternatives or split the project"
                    )
                t = rows[i][k]
                end = dur + t.length - joins[i - 1][1]
                if not fits(i, end):
                    continue
                key = (k, end)
                val = (cost + edge(i - 1, last, k) + t.cost, path + (k,))
                if key not in nxt or val < nxt[key]:
                    nxt[key] = val
                if len(nxt) > 300_000:
                    raise Invalid("State limit reached; pin alternatives")
        if not nxt:
            raise Invalid(f"No route fits the cue for shot {i + 1}")
        state = nxt
    by = {}
    for (_, n), v in state.items():
        if n not in by or v < by[n]:
            by[n] = v
    low = max((n for n in by if n < target), default=None)
    high = min((n for n in by if n > target), default=None)
    chosen = min(by, key=lambda n: (abs(n - target), by[n][0], n))
    cost, path = by[chosen]
    return dict(
        target_frames=target,
        frames=chosen,
        exact=chosen == target,
        delta_frames=chosen - target,
        cost=cost,
        nearest_below=low,
        nearest_above=high,
        path=list(path),
        excluded=excluded,
        nearby={str(n): list(by[n][1]) for n in (low, high) if n is not None},
        edge_costs=[edge(i, path[i], path[i + 1]) for i in range(len(joins))],
    )


def fpsvalue(s):
    if type(s) not in (str, int) or len(str(s)) > 20:
        raise Invalid("FPS must be an integer or ratio")
    try:
        f = Fraction(s)
    except (ValueError, ZeroDivisionError) as e:
        raise Invalid("Invalid FPS") from e
    if not 1 <= f <= 120:
        raise Invalid("FPS out of range")
    return f
