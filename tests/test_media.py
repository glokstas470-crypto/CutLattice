import contextlib
import hashlib
import io
import json
import subprocess
import tempfile
import unittest
import wave
from fractions import Fraction
from pathlib import Path
from cutlattice.app import analyze, deliver, html_review
from cutlattice.core import Invalid, voice
from cutlattice.demo import create
from cutlattice.media import info
from cutlattice.__main__ import cli


class Media(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.m = create(cls.root / "demo")
        cls.original = json.loads(cls.m.read_text())
        cls.a = analyze(cls.m)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def mod(self, fn):
        d = json.loads(json.dumps(self.original))
        fn(d)
        m = self.m.with_name("variant.json")
        m.write_text(json.dumps(d))
        return m

    def test_demo(self):
        r = self.a[0]
        self.assertEqual(
            (r["frames"], r["nearest_below"], r["nearest_above"]), (72, 66, 78)
        )
        self.assertEqual(
            [x["take"] for x in r["selection"]], ["dawn", "glide", "landfall"]
        )
        self.assertLess(r["selection"][-1]["reference_costs"]["tail_ref"], 20)

    def test_report(self):
        h = html_review(self.a)
        self.assertEqual(h.count("data:image/png;base64,"), 20)
        self.assertNotIn(str(self.root), h + json.dumps(self.a[0]))
        self.assertIn("Difference ×3", h)
        self.assertNotRegex(h, r'(src|href)="https?')

    def test_proxy_immutable(self):
        src = self.m.parent / "01 Cove" / "dawn.mp4"
        before = hashlib.sha256(src.read_bytes()).digest()
        out = self.root / "good"
        deliver(self.a, out, True)
        self.assertEqual(info(out / "preview.mp4", Fraction(24))[0], 72)
        self.assertEqual(before, hashlib.sha256(src.read_bytes()).digest())
        with self.assertRaises(Invalid):
            deliver(self.a, out)

    def test_near_status(self):
        m = self.mod(lambda d: d.update(target_frames=74))
        a = analyze(m)
        self.assertEqual(a[0]["frames"], 72)
        with self.assertRaises(Invalid):
            deliver(a, self.root / "near-proxy", True)
        self.assertFalse((self.root / "near-proxy").exists())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                cli(["plan", str(m), "--out", str(self.root / "near-report")]), 2
            )

    def test_pin(self):
        r = analyze(self.m, {"02 Crossing": "sunset"})[0]
        self.assertEqual(r["selection"][1]["take"], "sunset")
        self.assertTrue(r["selection"][1]["pinned"])
        with self.assertRaises(Invalid):
            analyze(self.m, {"typo": "x"})

    def test_source_trim_dissolve(self):
        def edits(d):
            d["joins"] = [
                dict(kind="match", overlap_frames=4),
                dict(kind="match", overlap_frames=2),
            ]
            d["target_frames"] = 62
            for t in d["shots"][1]["takes"]:
                t.update(in_frame=1, out_frame=21)

        a = analyze(self.mod(edits))
        self.assertTrue(a[0]["exact"])
        o = self.root / "dissolve"
        deliver(a, o, True)
        self.assertEqual(info(o / "preview.mp4", Fraction(24))[0], 62)

    def test_bad_paths(self):
        for bad in [
            "../external.mp4",
            "https://example.invalid/file.mp4",
            "/tmp/user.mp4",
            "bad\\path.mp4",
        ]:
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                analyze(self.mod(lambda d: d["shots"][0]["takes"][0].update(file=bad)))

    def test_bad_range(self):
        with self.assertRaises(Invalid):
            analyze(self.mod(lambda d: d["shots"][0]["takes"][0].update(out_frame=900)))

    def test_duplicate_manifest(self):
        bad = self.m.with_name("dup.json")
        bad.write_text('{"schema":1,"schema":2}')
        with self.assertRaises(Invalid):
            analyze(bad)

    def test_fraction_vfr(self):
        f = self.root / "fraction.mp4"
        self.video(f, "24000/1001", 30)
        self.assertEqual(info(f, Fraction(24000, 1001))[0], 30)
        with self.assertRaises(Invalid):
            info(f, Fraction(25))
        v = self.root / "vfr.mp4"
        self.video(
            v, "24", 42, ["-vf", "select='not(between(n,10,12))'", "-fps_mode", "vfr"]
        )
        with self.assertRaises(Invalid):
            info(v, Fraction(24))

    def video(self, p, rate, n, extra=()):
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
                f"testsrc2=size=96x64:rate={rate}",
                *extra,
                "-frames:v",
                str(n),
                "-c:v",
                "libx264",
                "-threads",
                "1",
                str(p),
            ],
            check=True,
        )

    def test_rational_dissolve(self):
        self.timeline("23976", "24000/1001", 47, [4, 0], 137)

    def test_90s_case(self):
        self.timeline("90s", "24", 720, [12, 12], 2136)

    def timeline(self, name, rate, n, over, target):
        d = self.root / name
        d.mkdir()
        src = d / "scene.mp4"
        self.video(src, rate, n)
        p = d / "project.json"
        p.write_text(
            json.dumps(
                dict(
                    schema=1,
                    fps=rate,
                    target_frames=target,
                    shots=[
                        dict(id="s" + str(i), takes=[dict(id="t", file="scene.mp4")])
                        for i in range(len(over) + 1)
                    ],
                    joins=[dict(kind="cut", overlap_frames=o) for o in over],
                )
            )
        )
        a = analyze(p)
        self.assertTrue(a[0]["exact"])
        deliver(a, d / "out", True)
        self.assertEqual(info(d / "out" / "preview.mp4", Fraction(rate))[0], target)

    def test_wav_ceiling_and_truncation(self):
        p = self.root / "guide.wav"
        with wave.open(str(p), "wb") as f:
            f.setparams((1, 2, 8000, 0, "NONE", "NONE"))
            f.writeframes(bytes(48_002))
        self.assertEqual(voice(p, Fraction(24))["required_video_frames"], 73)
        p.write_bytes(p.read_bytes()[:-16_000])
        with self.assertRaisesRegex(Invalid, "Truncated"):
            voice(p, Fraction(24))
