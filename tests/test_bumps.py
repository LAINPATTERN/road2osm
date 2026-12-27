# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
import contextlib
import io
import os

import numpy as np

from road2osm import bumps
from road2osm.__main__ import main
from road2osm.labels import Store
from road2osm.recording import RecordingError
from road2osm.route import Route
from road2osm.synthetic import road_xy
from tests.test_split import Base

BUMPS = (500, 1200, 2100)


def road(s):
    """Son bin metresi hep bozuk; üç kasis var."""
    level = np.where(s > 2000, 1.2, 0.3)
    for metre in BUMPS:
        level = np.where(np.abs(s - metre) < 1.5, 8.0, level)
    return level


class BumpTest(Base):
    def passes(self):
        return [
            self.make("car/1", stop=None, seed=1, roughness=road),
            self.make("car/2", stop=(800.0, 30.0), seed=2, speed_kmh=25, roughness=road),
        ]

    def test_bumps_stand_out_even_on_rough_road(self):
        recordings = self.passes()
        finder = bumps.Finder(Route(recordings[0]), recordings)
        best = sorted(spot.metre for spot in finder.best(3))
        for metre, expected in zip(best, BUMPS):
            self.assertAlmostEqual(metre, expected, delta=25)
        self.assertGreater(finder.best(3)[-1].contrast, 1.5 * finder.best(4)[-1].contrast)

    def test_slowly_crossed_bump_is_found(self):
        def weak(s):
            return np.where(np.abs(s - 1500) < 1.5, 3.0, 0.5)

        recordings = [
            self.make(f"car/{i}", stop=None, seed=i, slow=(1470, 1530, 8), roughness=weak) for i in (1, 2)
        ]
        best = bumps.Finder(Route(recordings[0]), recordings).best(1)[0]
        self.assertAlmostEqual(best.metre, 1500, delta=20)
        self.assertLess(best.speed_kmh, 14)

    def test_waiting_is_not_a_bump(self):
        flat = [self.make(f"car/{i}", stop=(1000.0, 40.0), brake=2.0, seed=i, roughness=road) for i in (1, 2)]
        finder = bumps.Finder(Route(flat[0]), flat)
        # Frende hız birkaç saniyelik ortalama olduğundan biraz yanlış; sinyal yine de kasisten zayıf kalmalı.
        stop = np.nanmax(finder.contrast[940:1061])
        self.assertLess(stop, 0.5 * finder.best(3)[-1].contrast)

    def test_other_direction_is_refused(self):
        first = self.passes()[0]
        back = self.make("car/3", stop=None, path=lambda s: road_xy(3000 - s, 3000))
        with self.assertRaisesRegex(RecordingError, "direction"):
            bumps.Finder(Route(first), [first, back])

    def test_counting(self):
        self.assertEqual(bumps.merge([100, 112, 300]), [106, 300])
        spots = [bumps.Spot(m, 0, [], 0, 0, 0, 0) for m in (105, 700)]
        self.assertEqual(bumps.found([95, 115, 300], spots), 1)
        self.assertAlmostEqual(bumps.by_chance([500], 10, 1000), 0.33, delta=0.1)

    def test_report(self):
        for i in (1, 2):
            self.make(f"data/car/{i}", stop=None, seed=i, roughness=road)
        route = Route(self.load("data/car/1"))
        for metre in BUMPS:
            Store(self.root / "data/labels.json").save(
                route, "car/1", {"kind": "bump", "start_m": metre, "end_m": metre}
            )
        before = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, before)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["bumps", "data/car/1", "data/car/2"]), 0)
        self.assertIn("Best 3 spots: 3 of 3 bumps found", output.getvalue())
