"""Public CLI to independent official OTIO reader, including source handle checks."""

import importlib.util
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import subprocess
import sys
import unittest
from unittest.mock import patch
from urllib.parse import unquote
from cutlattice.app import deliver
from cutlattice.core import Invalid
from cutlattice.timeline import write_timeline


def fake(root, lengths, overlaps, rate="24000/1001"):
    selected, recs = [], []
    for i, length in enumerate(lengths):
        extent = length + 11
        trim = i % 7
        selected.append(
            dict(
                shot=f"shot{i}",
                take="picked",
                source_in=trim,
                source_out=trim + length,
                source_frame_count=extent,
            )
        )
        recs.append([{"p": root / f"take {i} café#%.mp4"}])
    n = sum(lengths) - sum(overlaps)
    r = dict(
        exact=True,
        frames=n,
        target_frames=n,
        title="Timeline",
        fps=rate,
        selection=selected,
    )
    return r, [], recs, [0] * len(recs), [("match", x) for x in overlaps]


class OptionalControls(unittest.TestCase):
    def test_missing_extra_is_actionable_and_atomic(self):
        with (
            TemporaryDirectory() as temp,
            patch.dict(sys.modules, {"opentimelineio": None}),
        ):
            root = Path(temp)
            with self.assertRaisesRegex(Invalid, "pip install"):
                deliver(fake(root, [10], []), root / "review", otio_project=root)
            self.assertFalse((root / "review").exists())

    def test_outside_project_and_near_fit_rejected_before_import(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            data = fake(root, [10], [])
            with self.assertRaisesRegex(Invalid, "inside the project"):
                write_timeline(data, root.parent / "unused.otio", root)
            data[0]["exact"] = False
            with self.assertRaisesRegex(Invalid, "exact"):
                deliver(data, root / "review", otio_project=root)
            self.assertFalse((root / "review").exists())


@unittest.skipUnless(
    importlib.util.find_spec("opentimelineio"), "install optional timeline extra"
)
class RoundTrip(unittest.TestCase):
    def test_cli_relinks_only_selected_clips_after_move(self):
        import opentimelineio as otio

        with TemporaryDirectory() as temp:
            root = Path(temp) / "user-project"
            root.mkdir()
            video = root / "кино #100%.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=32x32:rate=24",
                    "-frames:v",
                    "16",
                    "-threads",
                    "1",
                    "-c:v",
                    "libx264",
                    str(video),
                ],
                check=True,
            )
            rejected = root / "rejected.mp4"
            rejected.write_bytes(video.read_bytes())
            takes = [
                {"id": "first", "file": video.name, "in_frame": 2, "out_frame": 12},
                {"id": "rejected", "file": rejected.name, "penalty": 900},
            ]
            doc = {
                "schema": 1,
                "fps": 24,
                "target_frames": 17,
                "shots": [
                    {"id": "A", "takes": takes},
                    {"id": "B", "takes": [takes[0]]},
                ],
                "joins": [{"kind": "match", "overlap_frames": 3}],
            }
            m = root / "project.json"
            m.write_text(json.dumps(doc), encoding="utf-8")
            out = root / "private-reviews"
            out.mkdir()
            run = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "cutlattice",
                    "plan",
                    str(m),
                    "--out",
                    str(out / "edit"),
                    "--otio",
                    "--preview",
                ],
                capture_output=True,
                text=True,
                timeout=80,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            root = root.rename(root.with_name("moved"))
            timeline_file = root / "private-reviews" / "edit" / "timeline.otio"
            serialized = timeline_file.read_text(encoding="utf-8")
            for forbidden in (
                str(Path(temp)),
                "user-project",
                "rejected",
                "preview.mp4",
            ):
                self.assertNotIn(forbidden, serialized)
            timeline = otio.adapters.read_from_file(str(timeline_file))
            self.assertEqual(len(timeline.tracks), 1)
            track = timeline.tracks[0]
            self.assertEqual(track.kind, "Video")
            self.assertEqual(timeline.duration().value, 17)
            for clip in track.find_clips():
                self.assertEqual(
                    (
                        timeline_file.parent / unquote(clip.media_reference.target_url)
                    ).resolve(),
                    root / video.name,
                )
                self.assertEqual(clip.visible_range().start_time.value, 2)
                self.assertEqual(clip.visible_range().duration.value, 10)
            self.assertEqual(track[1].range_in_parent().start_time.value, 7)
            self.assertEqual(track[1].range_in_parent().duration.value, 3)
            self.assertEqual(
                (track[1].in_offset.value, track[1].out_offset.value), (1, 2)
            )

    def test_200_mixed_cut_dissolve_timelines(self):
        import opentimelineio as otio

        with TemporaryDirectory() as temp:
            root = Path(temp)
            file = root / "timeline.otio"
            rng = Random(7519)
            for case in range(200):
                count = rng.randint(1, 12)
                overlaps = [rng.randrange(8) for _ in range(count - 1)]
                lengths = [
                    a + b + rng.randint(1, 20)
                    for a, b in zip([0] + overlaps, overlaps + [0])
                ]
                analysis = fake(root, lengths, overlaps)
                write_timeline(analysis, file, root)
                t = otio.adapters.read_from_file(str(file))
                track = t.tracks[0]
                start = 0
                self.assertEqual(t.duration().value, sum(lengths) - sum(overlaps))
                self.assertEqual(t.global_start_time.rate, 24000 / 1001)
                transitions = [
                    x for x in track if isinstance(x, otio.schema.Transition)
                ]
                for i, clip in enumerate(track.find_clips()):
                    self.assertEqual(clip.visible_range().start_time.value, i % 7)
                    self.assertEqual(clip.visible_range().duration.value, lengths[i])
                    self.assertEqual(
                        clip.media_reference.available_range.duration.value,
                        lengths[i] + 11,
                    )
                    if i < len(overlaps):
                        start += lengths[i] - overlaps[i]
                        if overlaps[i]:
                            tr = transitions.pop(0)
                            self.assertEqual(
                                (
                                    tr.range_in_parent().start_time.value,
                                    tr.range_in_parent().duration.value,
                                ),
                                (start, overlaps[i]),
                                case,
                            )
                self.assertFalse(transitions)
