import argparse
import json
import sys
from pathlib import Path
from . import __version__, media
from .core import Invalid, ident, fpsvalue, bounded
from .app import analyze, deliver


def scaffold(folder, fps, target):
    fpsvalue(fps)
    bounded(target, 1, 2_000_000, "target_frames")
    shots = []
    for g in sorted(folder.iterdir()):
        if not g.is_dir() or g.is_symlink():
            continue
        takes = [
            dict(id=ident(p.stem), file=p.relative_to(folder).as_posix())
            for p in sorted(g.iterdir())
            if p.is_file() and not p.is_symlink() and p.suffix.lower() in media.FORMATS
        ]
        if takes:
            shots.append(dict(id=ident(g.name), takes=takes))
    if not shots:
        raise Invalid("Put takes in one subfolder for each shot")
    m = folder / "project.json"
    with m.open("x", encoding="utf-8") as f:
        json.dump(
            dict(
                schema=1,
                title="Local edit",
                fps=fps,
                target_frames=target,
                shots=shots,
                joins=[dict(kind="match") for _ in shots[1:]],
            ),
            f,
            indent=2,
            ensure_ascii=False,
        )
    return m


def cli(argv=None):
    p = argparse.ArgumentParser(
        prog="cutlattice",
        description="Exact-runtime offline take selection and visual review",
    )
    p.add_argument("--version", action="version", version="CutLattice " + __version__)
    sub = p.add_subparsers(dest="action", required=True)
    q = sub.add_parser("plan")
    q.add_argument("manifest", type=Path)
    q.add_argument("--out", required=True, type=Path)
    q.add_argument("--preview", action="store_true")
    q.add_argument(
        "--otio",
        action="store_true",
        help="export an editable, exact picture timeline; --out must be inside the project",
    )
    q.add_argument("--pin", action="append", default=[], metavar="SHOT=TAKE")
    q = sub.add_parser("init")
    q.add_argument("folder", type=Path)
    q.add_argument("--fps", required=True)
    q.add_argument("--frames", required=True, type=int)
    q = sub.add_parser("demo")
    q.add_argument("folder", type=Path)
    sub.add_parser("gui")
    a = p.parse_args(argv)
    try:
        if a.action == "init":
            print(scaffold(a.folder, a.fps, a.frames))
            return 0
        if a.action == "demo":
            from .demo import create

            print(create(a.folder))
            return 0
        if a.action == "gui":
            from .gui import gui

            gui()
            return 0
        pins = {}
        for pair in a.pin:
            if "=" not in pair:
                raise Invalid("Use --pin SHOT=TAKE")
            s, t = pair.split("=", 1)
            if s in pins:
                raise Invalid("Duplicate pin")
            pins[s] = t
        data = analyze(a.manifest, pins)
        deliver(
            data,
            a.out,
            a.preview,
            otio_project=a.manifest.resolve().parent if a.otio else None,
        )
        r = data[0]
        print(
            f"{'EXACT' if r['exact'] else 'NEAREST'}: {r['frames']}/{r['target_frames']} frames at {r['fps']} fps"
        )
        for s in r["selection"]:
            print(
                f"  {s['shot']}: {s['take']}, [{s['timeline_in']}, {s['timeline_out']})"
            )
        print(a.out / "review.html")
        if a.otio:
            print(a.out / "timeline.otio")
        return 0 if r["exact"] else 2
    except (ValueError, OSError, ZeroDivisionError, ImportError) as e:
        print("CutLattice:", e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(cli())
