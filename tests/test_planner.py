import itertools
import random
import unittest
from cutlattice.core import Invalid, Take, solve


def t(n, length, c=0, p=0):
    return Take(n, length, bytes([c]) * 3, bytes([c]) * 3, p)


class Solver(unittest.TestCase):
    def test_oracle_300(self):
        rng = random.Random(2026)
        for _ in range(300):
            count = rng.randint(1, 5)
            rows = [
                [
                    t(str(j), rng.randint(5, 12), rng.randrange(256), rng.randrange(10))
                    for j in range(rng.randint(1, 4))
                ]
                for i in range(count)
            ]
            joins = [
                (rng.choice(["match", "cut"]), rng.randrange(3))
                for i in range(count - 1)
            ]
            target = rng.randint(1, 58)
            allpaths = []
            for path in itertools.product(*(range(len(row)) for row in rows)):
                a = [row[k] for row, k in zip(rows, path)]
                n = sum(v.length for v in a) - sum(j[1] for j in joins)
                cost = sum(v.cost for v in a) + sum(
                    round(abs(x.tail[0] - y.head[0]) * 1000 / 255)
                    for (kind, _), x, y in zip(joins, a, a[1:])
                    if kind == "match"
                )
                allpaths.append((abs(n - target), cost, n, path))
            exp = min(allpaths)
            r = solve(rows, joins, target)
            self.assertEqual(
                (abs(r["frames"] - target), r["cost"], r["frames"], tuple(r["path"])),
                exp,
            )

    def test_non_greedy(self):
        rows = [
            [t("open", 5)],
            [Take("bad_tail", 5, b"\x00" * 3, b"\xff" * 3), t("better", 5, 10)],
            [t("end", 5)],
        ]
        self.assertEqual(solve(rows, [("match", 0)] * 2, 15)["path"], [0, 1, 0])

    def test_intentional_cut(self):
        self.assertEqual(
            solve([[t("a", 5)], [t("b", 5, 255), t("c", 5, 0, 5)]], [("cut", 0)], 10)[
                "path"
            ],
            [0, 0],
        )

    def test_cues(self):
        x = [[t("a", 8), t("b", 6)], [t("c", 4), t("d", 6)]]
        self.assertEqual(solve(x, [("cut", 0)], 12, [(6, 6), None])["path"], [1, 1])
        with self.assertRaisesRegex(Invalid, "shot 2"):
            solve(x, [("cut", 0)], 12, [None, (50, 51)])

    def test_midpoint(self):
        a = solve([[t("a", 4), t("b", 6)]], [], 5)
        self.assertEqual(
            (a["nearest_below"], a["frames"], a["nearest_above"]), (4, 4, 6)
        )

    def test_short_alternative(self):
        a = solve([[t("intro", 10)], [t("short", 3), t("long", 10)]], [("cut", 3)], 17)
        self.assertEqual(a["path"], [0, 1])
        self.assertEqual(a["excluded"], [[1, 0, 3]])

    def test_invalid_eligibility(self):
        with self.assertRaises(Invalid):
            solve([[t("a", 2)], [t("b", 2)]], [("cut", 3)], 10)

    def test_exact_prefer_to_pretty(self):
        self.assertEqual(
            solve([[t("a", 8)], [t("x", 4, 255, 999), t("y", 3)]], [("match", 2)], 10)[
                "path"
            ],
            [0, 0],
        )

    def test_stable_tie(self):
        self.assertEqual(solve([[t("z", 5), t("a", 5)]], [], 5)["path"], [0])
