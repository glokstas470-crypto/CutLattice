"""Three release-audit regressions, using the public command, not mocks."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    shutil.which("ffprobe") and shutil.which("ffmpeg"), "requires FFmpeg"
)
class ReviewControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="cutlattice-review-controls-")
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        # Both long enough for a real 61s overlap and tiny enough for routine CI.
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-filter_threads",
                "1",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=32x24:rate=1",
                "-frames:v",
                "70",
                "-threads",
                "1",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(cls.root / "take.mp4"),
            ],
            check=True,
            timeout=45,
        )

    @staticmethod
    def take(name, n):
        return {"id": name, "file": "take.mp4", "out_frame": n}

    def plan(self, case, doc, *options, expected=0):
        m = self.root / f"{case}.json"
        out = self.root / case
        m.write_text(json.dumps({"schema": 1, "fps": 1, **doc}), encoding="utf-8")
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "cutlattice",
                "plan",
                str(m),
                "--out",
                str(out),
                *options,
            ],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            timeout=80,
        )
        self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
        return out, result.stderr

    def test_short_alternate_does_not_veto_an_exact_edit(self):
        doc = {
            "target_frames": 17,
            "shots": [
                {"id": "intro", "takes": [self.take("open", 10)]},
                {
                    "id": "end",
                    "takes": [self.take("too-short", 3), self.take("fits", 10)],
                },
            ],
            "joins": [{"kind": "match", "overlap_frames": 3}],
        }
        out, _ = self.plan("mixed", doc, "--preview")
        r = json.loads((out / "plan.json").read_text(encoding="utf-8"))
        self.assertEqual([s["take"] for s in r["selection"]], ["open", "fits"])
        self.assertEqual(r["frames"], 17)
        self.assertTrue(r["exact"])
        self.assertEqual(
            [(t["shot"], t["take"]) for t in r["excluded_takes"]],
            [("end", "too-short")],
        )
        self.assertTrue((out / "preview.mp4").is_file())
        bad, _ = self.plan("pinned-short", doc, "--pin", "end=too-short", expected=1)
        self.assertFalse(bad.exists())

    def test_61_second_overlap_plans_but_refuses_preview_atomically(self):
        doc = {
            "target_frames": 79,
            "shots": [{"id": s, "takes": [self.take("full", 70)]} for s in ("a", "b")],
            "joins": [{"kind": "match", "overlap_frames": 61}],
        }
        out, _ = self.plan("long-plan", doc)
        r = json.loads((out / "plan.json").read_text(encoding="utf-8"))
        self.assertTrue(r["exact"])
        self.assertEqual(r["frames"], 79)
        refused, stderr = self.plan("long-preview", doc, "--preview", expected=1)
        self.assertIn("60", stderr)
        self.assertFalse(
            refused.exists(), "Failure should leave neither the proxy nor its directory"
        )

    def test_truncated_wav_cannot_supply_a_declared_runtime(self):
        wav_path = self.root / "guide.wav"
        with wave.open(str(wav_path), "wb") as f:
            f.setparams((2, 2, 8000, 0, "NONE", "NONE"))
            f.writeframes(bytes(3 * 8000 * 2 * 2))
        doc = {
            "target_frames": 3,
            "shots": [{"id": "a", "takes": [self.take("a", 3)]}],
            "joins": [],
            "voice_wav": "guide.wav",
        }
        ok, _ = self.plan("pcm-valid", doc)
        guide = json.loads((ok / "plan.json").read_text(encoding="utf-8"))[
            "voice_guide"
        ]
        self.assertEqual(guide["required_video_frames"], 3)
        # Header still advertises 3 seconds; even a single missing byte in the
        # last *stereo* sample frame should make the guide invalid.
        wav_path.write_bytes(wav_path.read_bytes()[:-1])
        bad, stderr = self.plan("pcm-truncated", doc, expected=1)
        self.assertIn("truncat", stderr.lower())
        self.assertFalse(bad.exists())


if __name__ == "__main__":
    unittest.main()
