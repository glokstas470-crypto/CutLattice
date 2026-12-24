import base64
import html
import json
from pathlib import Path
from fractions import Fraction
from .core import (
    Invalid,
    Take,
    bounded,
    diff,
    fpsvalue,
    ident,
    local,
    obj,
    read_manifest,
    solve,
    voice,
)
from . import media


def analyze(manifest, pins=None):
    m = Path(manifest)
    root = m.resolve().parent
    doc = read_manifest(m)
    pins = pins or {}
    obj(
        doc,
        ["schema", "title", "fps", "target_frames", "voice_wav", "shots", "joins"],
        ["schema", "fps", "target_frames", "shots", "joins"],
        "manifest",
    )
    if type(doc["schema"]) is not int or doc["schema"] != 1:
        raise Invalid("Expected schema 1")
    rate = fpsvalue(doc["fps"])
    title = ident(doc.get("title", "Untitled"))
    guide = (
        voice(local(root, doc["voice_wav"], {".wav"}), rate)
        if "voice_wav" in doc
        else None
    )
    if (
        not isinstance(doc["shots"], list)
        or not 1 <= len(doc["shots"]) <= 50
        or not isinstance(doc["joins"], list)
        or len(doc["joins"]) != len(doc["shots"]) - 1
    ):
        raise Invalid("Need 1–50 shots and one join per pair of shots")
    joins = []
    rows = []
    recs = []
    ids = []
    windows = []
    probe = {}
    pixels = {}
    refpix = {}
    listed = 0
    for j in doc["joins"]:
        obj(j, ["kind", "overlap_frames"], ["kind"], "join")
        joins.append(
            (j["kind"], bounded(j.get("overlap_frames", 0), 0, 2000, "overlap_frames"))
        )
    for s in doc["shots"]:
        obj(
            s,
            ["id", "takes", "pin", "head_ref", "tail_ref", "end_window"],
            ["id", "takes"],
            "shot",
        )
        name = ident(s["id"])
        if name in ids:
            raise Invalid("Duplicate shot ID")
        ids.append(name)
        windows.append(s.get("end_window"))
        pin = pins.get(name, s.get("pin"))
        if pin is not None:
            ident(pin)
        ts = s["takes"]
        if not isinstance(ts, list) or not 1 <= len(ts) <= 32:
            raise Invalid("Expected 1–32 takes per shot")
        listed += len(ts)
        if listed > 160:
            raise Invalid("Limit: 160 takes")
        refs = {}
        for rk in ("head_ref", "tail_ref"):
            if rk in s:
                f = local(root, s[rk], {".png", ".jpg", ".jpeg"})
                if f not in refpix:
                    refpix[f] = media.still(f)
                refs[rk] = refpix[f]
        rr = []
        dd = []
        seen = set()
        for t in ts:
            obj(
                t,
                ["id", "file", "in_frame", "out_frame", "penalty"],
                ["id", "file"],
                "take",
            )
            tid = ident(t["id"])
            if tid in seen:
                raise Invalid("Duplicate take ID")
            seen.add(tid)
            p = local(root, t["file"], media.FORMATS)
            if pin is not None and pin != tid:
                continue
            if p not in probe:
                probe[p] = media.info(p, rate)
            n, w, h = probe[p]
            lo = bounded(t.get("in_frame", 0), 0, n - 1, "in_frame")
            hi = bounded(t.get("out_frame", n), lo + 1, n, "out_frame")
            cost = bounded(t.get("penalty", 0), 0, 10000, "penalty")
            key = (p, lo, hi)
            if key not in pixels:
                pixels[key] = media.frames(p, [lo, hi - 1])
            head, tail = pixels[key][lo], pixels[key][hi - 1]
            rc = {
                k: diff(v, head if k == "head_ref" else tail) for k, v in refs.items()
            }
            rr.append(Take(tid, hi - lo, head, tail, cost + sum(rc.values())))
            dd.append(
                dict(
                    p=p,
                    w=w,
                    h=h,
                    lo=lo,
                    hi=hi,
                    n=n,
                    cost=cost,
                    pinned=pin is not None,
                    refs=refs,
                    rc=rc,
                )
            )
        if not rr:
            raise Invalid("Unknown pinned take for " + name)
        rows.append(rr)
        recs.append(dd)
    if set(pins) - set(ids):
        raise Invalid("Unknown pinned shot")
    r = solve(rows, joins, doc["target_frames"], windows)
    ix = r.pop("path")
    r["schema"] = 1
    r["title"] = title
    r["fps"] = str(rate)
    r["semantics"] = "frame-count / end-exclusive / prescribed shot order"
    r["alternatives"] = {
        k: [ids[i] + "/" + rows[i][j].id for i, j in enumerate(v)]
        for k, v in r.pop("nearby").items()
    }
    r["excluded_takes"] = [
        dict(
            shot=ids[i],
            take=rows[i][k].id,
            frames=rows[i][k].length,
            reserved_overlap_frames=cnt,
        )
        for i, k, cnt in r.pop("excluded")
    ]
    if guide:
        guide["overrun_frames"] = max(0, guide["required_video_frames"] - r["frames"])
        r["voice_guide"] = guide
    r["selection"] = []
    r["seams"] = []
    start = 0
    for i, k in enumerate(ix):
        t = rows[i][k]
        d = recs[i][k]
        end = start + t.length
        r["selection"].append(
            dict(
                shot=ids[i],
                take=t.id,
                source_in=d["lo"],
                source_out=d["hi"],
                timeline_in=start,
                timeline_out=end,
                source_frame_count=d["n"],
                pinned=d["pinned"],
                penalty=d["cost"],
                reference_costs=d["rc"],
                end_window=windows[i],
            )
        )
        if i < len(joins):
            other = rows[i + 1][ix[i + 1]]
            kind, ol = joins[i]
            start = end - ol
            r["seams"].append(
                dict(
                    left=ids[i] + "/" + t.id,
                    right=ids[i + 1] + "/" + other.id,
                    kind=kind,
                    overlap_frames=ol,
                    timeline_frame=start,
                    rgb_delta_per_mille=diff(t.tail, other.head),
                    scored_cost=r["edge_costs"][i],
                )
            )
        else:
            start = end
    assert start == r["frames"]
    return r, rows, recs, ix, joins


def html_review(a):
    r, rows, recs, ix, joins = a
    e = html.escape

    def image(label, x):
        return f'<figure><img width="96" height="96" alt="{e(label)}" src="data:image/png;base64,{base64.b64encode(media.png(x)).decode()}"><figcaption>{e(label)}</figcaption></figure>'

    style = """*{box-sizing:border-box}body{max-width:1000px;margin:auto;padding:clamp(16px,4vw,52px);background:#101e28;color:#eef4f5;font:16px/1.5 system-ui,sans-serif}h1{font-size:clamp(30px,5vw,52px);margin:6px 0}h2{margin:1.5em 0 .4em}.page{color:#7fe7cb;font-weight:700;letter-spacing:.15em}article,details,.status{background:#1b303a;border:1px solid #3a525b;border-radius:12px;padding:15px;margin:10px 0}.status{border-left:5px solid #63c9ae}.near{border-left-color:#f9ab69}.row{display:flex;gap:14px;flex-wrap:wrap}figure{margin:8px 0;max-width:145px}figcaption,small{font-size:13px;color:#bfd4da}img{border:1px solid #57747b;border-radius:4px}summary{cursor:pointer}code{color:#9be3d9}"""
    out = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'"><title>CutLattice review</title><style>'
        + style
        + '</style></head><body><div class="page">CUTLATTICE / LOCAL EDIT REVIEW</div>',
        f'<h1>{e(r["title"])}</h1><div class="status {"" if r["exact"] else "near"}"><strong>{"EXACT FIT" if r["exact"] else "NEAREST ONLY"}</strong><br>{r["frames"]} / {r["target_frames"]} frames at {e(r["fps"])} fps</div><h2>Selected timeline</h2>',
    ]
    for s in r["selection"]:
        out.append(
            f"<article><strong>{e(s['shot'])} / {e(s['take'])}</strong> · timeline <code>[{s['timeline_in']}, {s['timeline_out']})</code> · source [{s['source_in']}, {s['source_out']})</article>"
        )
    if "voice_guide" in r:
        g = r["voice_guide"]
        out.append(
            f"<p>Voice guide from zero: {g['required_video_frames']} frames required; overrun {g['overrun_frames']} frames. Not mixed.</p>"
        )
    out.append("<h2>Inspect the joins</h2>")
    for i, j in enumerate(r["seams"]):
        x = rows[i][ix[i]].tail
        y = rows[i + 1][ix[i + 1]].head
        out.append(
            f'<article><b>{e(j["left"])} → {e(j["right"])}</b><div class="row">'
            + image("Actual last frame", x)
            + image("Actual first frame", y)
            + image(
                "Difference ×3", bytes(min(255, 3 * abs(a - b)) for a, b in zip(x, y))
            )
            + f"</div>{j['kind']} · overlap {j['overlap_frames']} frames · visual Δ {j['rgb_delta_per_mille']}/1000</article>"
        )
    out.append("<h2>Contact sheets</h2>")
    for i, row in enumerate(rows):
        out.append(
            f"<details><summary>{e(r['selection'][i]['shot'])} · {len(row)} reviewed take(s)</summary>"
        )
        for k, t in enumerate(row):
            d = recs[i][k]
            out.append(
                f'<h3>{e(t.id)} {"· selected" if ix[i] == k else ""}</h3><div class="row">'
                + image("Opening", t.head)
                + image("Closing", t.tail)
                + "".join(
                    image(f"{q} · Δ{d['rc'][q]}", v) for q, v in d["refs"].items()
                )
                + "</div>"
            )
        out.append("</details>")
    if r["excluded_takes"]:
        out.append("<h2>Takes that do not fit the handles</h2>")
        for t in r["excluded_takes"]:
            out.append(
                "<p>"
                + e(t["shot"] + " / " + t["take"])
                + f": {t['frames']} frames against {t['reserved_overlap_frames']} reserved.</p>"
            )
    out.append("<h2>Nearest other runtimes</h2>")
    for k, v in r["alternatives"].items():
        out.append(f"<p>{k} frames: " + e(" → ".join(v)) + "</p>")
    out.append(
        "<p>Visual differences describe color/composition, not motion, identity or acting. This file includes thumbnail pixels from reviewed alternatives and references, even if rejected. Inspect before you share.</p></body></html>"
    )
    return "".join(out)


def preview(a, dest):
    r, rows, recs, ix, joins = a
    rate = Fraction(r["fps"])
    if any(n > 60 * rate for _, n in joins):
        raise Invalid(
            "FFmpeg previews allow up to 60 seconds per dissolve; plan without --preview"
        )
    if not r["exact"]:
        raise Invalid(
            "A near fit cannot be rendered. Plan without --preview for diagnostics."
        )
    media_args = ["ffmpeg", "-v", "error", "-nostdin", "-filter_complex_threads", "1"]
    first = recs[0][ix[0]]
    scale = 480 / max(first["w"], first["h"])
    w = max(2, round(first["w"] * scale / 2) * 2)
    h = max(2, round(first["h"] * scale / 2) * 2)
    ticks = f"{rate.denominator}/{rate.numerator}"
    norm = f"settb={ticks},setpts=N,fps={rate},settb={ticks}"
    f = []
    for i, k in enumerate(ix):
        d = recs[i][k]
        media_args += media.source(d["p"])
        f.append(
            f"[{i}:v:0]trim=start_frame={d['lo']}:end_frame={d['hi']},{norm},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv444p[v{i}]"
        )
    v = "v0"
    span = rows[0][ix[0]].length
    for i, (_, ol) in enumerate(joins):
        op = (
            f"xfade=transition=fade:duration={float(ol / rate):.9f}:offset={float((span - ol) / rate):.9f}"
            if ol
            else "concat=n=2:v=1:a=0"
        )
        f.append(f"[{v}][v{i + 1}]{op},{norm}[j{i}]")
        v = f"j{i}"
        span += rows[i + 1][ix[i + 1]].length - ol
    media.run(
        media_args
        + [
            "-filter_complex",
            ";".join(f),
            "-map",
            f"[{v}]",
            "-an",
            "-sn",
            "-r",
            str(rate),
            "-fps_mode",
            "cfr",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-preset",
            "ultrafast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-n",
            str(dest),
        ],
        240,
    )
    data = json.loads(
        media.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-count_frames",
                "-show_entries",
                "stream=nb_read_frames",
                "-of",
                "json",
                str(dest),
            ]
        )
    )
    if int(data["streams"][0]["nb_read_frames"]) != r["frames"]:
        raise Invalid("Rendered proxy frame count did not match plan")


def deliver(a, out, render=False, *, otio_project=None):
    dest = Path(out)
    try:
        dest.mkdir(exist_ok=False)
    except FileExistsError as e:
        raise Invalid(
            "Choose a new output directory. Existing files are never replaced."
        ) from e
    made = []
    try:
        if otio_project is not None:
            from .timeline import write_timeline

            made.append(dest / "timeline.otio")
            write_timeline(a, made[-1], otio_project)
        if render:
            made.append(dest / "preview.mp4")
            preview(a, made[-1])
        made.append(dest / "plan.json")
        made[-1].write_text(
            json.dumps(a[0], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        made.append(dest / "review.html")
        made[-1].write_text(html_review(a), encoding="utf-8")
    except BaseException:
        for p in made:
            p.unlink(missing_ok=True)
        try:
            dest.rmdir()
        except OSError:
            pass
        raise
