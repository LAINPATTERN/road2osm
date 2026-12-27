# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
import contextlib
import io
import os
import shutil

import numpy as np

from road2osm import bumps
from road2osm.__main__ import main
from road2osm.review import Library
from road2osm.route import Route
from road2osm.synthetic import road_xy
from tests.test_bumps import road
from tests.test_split import Base

LENGTH = 1500


def there(s):
    return road_xy(s, LENGTH)


def back(s):
    return road_xy(LENGTH - s, LENGTH)


def round_trip(s):
    return road_xy(LENGTH - np.abs(LENGTH - s), LENGTH)


def side_street(s):
    """İlk 900 metresi aynı yol, sonra dik bir sokak."""
    return road_xy(np.minimum(s, 900), LENGTH) + np.column_stack([0 * s, np.maximum(s - 900, 0)])


class RoadTest(Base):
    def drive(self, name, path, seed, length=LENGTH, **options):
        return self.make(name, path=path, length=length, stop=None, seed=seed, **options)

    def roads(self, library):
        found = {}
        for item in library.list():
            found.setdefault((item["road"], item["name"]), []).append(item["id"])
        return found

    def test_passes_are_grouped_by_road_and_direction(self):
        self.drive("car/a", there, 1)
        self.drive("car/b", back, 2)
        self.drive("car-loaded/c", there, 3)
        self.drive("car/d", back, 4)
        self.drive("car/e", lambda s: road_xy(s, LENGTH) + [0, 5000], 5)
        self.drive("car/f", side_street, 6)
        library = Library(self.root)
        self.assertEqual(
            list(self.roads(library).values()), [["car/a", "car-loaded/c", "car/f"], ["car/b", "car/d"], ["car/e"]]
        )
        self.assertEqual(library.passes("car/a"), ["car/a", "car/f"])
        self.assertEqual(library.passes("car/b"), ["car/b", "car/d"])
        shares = {other["id"]: other["share"] for other in library.others("car/a")}
        self.assertAlmostEqual(shares["car/f"], 0.6, delta=0.05)
        self.assertGreater(shares["car-loaded/c"], 0.95)
        self.assertLess(max(shares["car/b"], shares["car/e"]), 0.1)

    def test_way_back_is_found_inside_a_round_trip(self):
        way_back = Route(self.drive("car/a", back, 1))
        both = self.drive("car/b", round_trip, 2, length=2 * LENGTH)
        self.assertGreater(way_back.share(both), 0.95)
        self.assertGreater(Route(self.drive("car/c", there, 3)).share(both), 0.95)

    def test_one_drive_recorded_twice_is_one_pass(self):
        self.drive("car/a", there, 1)
        self.drive("car/b", there, 2)
        shutil.copytree(self.root / "car/b", self.root / "car/other_app")
        library = Library(self.root)
        self.assertEqual(library.passes("car/a"), ["car/a", "car/b"])
        self.assertEqual(library.passes("car/other_app"), ["car/other_app", "car/a"])
        self.assertTrue(next(o for o in library.others("car/b") if o["id"] == "car/other_app")["same_drive"])

    def test_name_is_kept_when_passes_come_and_go(self):
        self.drive("car/a", there, 1)
        self.drive("car/b", back, 2)
        library = Library(self.root)
        library.rename("car/a", "gidiş")
        self.drive("car/c", there, 3)
        self.assertEqual(self.roads(library), {(1, "gidiş"): ["car/a", "car/c"], (2, None): ["car/b"]})
        library.rename("car/c", "Taş yolu")
        shutil.rmtree(self.root / "car/a")
        self.assertEqual(self.roads(library), {(1, None): ["car/b"], (2, "Taş yolu"): ["car/c"]})
        library.rename("car/c", " ")
        self.assertEqual(library.list()[1]["name"], None)

    def test_recording_without_a_route_stays_in_the_list(self):
        self.drive("car/a", there, 1)
        self.drive("car/still", lambda s: np.zeros((len(s), 2)), 2, noise_m=0.1)
        self.assertEqual(self.roads(Library(self.root)), {(1, None): ["car/a"], (None, None): ["car/still"]})

    def test_part_missing_from_one_pass_still_gets_spots(self):
        first = self.make("car/1", stop=None, seed=1, roughness=road)
        short = self.make("car/2", stop=None, seed=2, roughness=road, length=1700, path=lambda s: road_xy(s, 3000))
        finder = bumps.Finder(Route(first), [first, short])
        self.assertAlmostEqual(finder.best(3)[0].contrast, np.nanmax(finder.contrast), delta=0.5)
        spots = sorted(spot.metre for spot in finder.best(3))
        for metre, expected in zip(spots, (500, 1200, 2100)):
            self.assertAlmostEqual(metre, expected, delta=25)
        self.assertIsNone(bumps.describe(finder.spot(2100))["each"][1])

    def test_bumps_command_finds_the_other_pass(self):
        self.drive("data/car/a", there, 1)
        self.drive("data/car/b", there, 2)
        self.drive("data/car/c", back, 3)
        before = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, before)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["bumps", "data/car/a"]), 0)
        self.assertIn("2 passes", output.getvalue())
        self.assertRegex(output.getvalue(), r"Pass 2 \(car\): 2023-11-1\d \d\d:\d\d, \d+% of the route")
