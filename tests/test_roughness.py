# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
import numpy as np

from road2osm.recording import RecordingError
from road2osm.roughness import handled, scores
from road2osm.route import Route
from tests.test_split import Base


def bumpy(s):
    return np.where((s >= 1000) & (s < 1500), 2.0, 0.5)


def spread(result, segments):
    return np.array([result[k].value for k in segments])


class RoughnessTest(Base):
    def test_rough_part_stands_out_at_any_speed_and_phone_position(self):
        # Her kayıtta telefonun yönü başka (seed) ve yatay ivme güçlü.
        passes = [("car/1", 40), ("car/2", 20), ("bicycle/1", 12)]
        recordings = [
            self.make(name, speed_kmh=v, stop=None, seed=i, roughness=bumpy)
            for i, (name, v) in enumerate(passes)
        ]
        route = Route(recordings[0])
        for recording in recordings:
            result = scores(route, recording)
            smooth = spread(result, [*range(1, 9), *range(17, 28)])
            rough = spread(result, range(11, 14))
            self.assertAlmostEqual(np.median(rough) / np.median(smooth), 4, delta=0.5)
            # Beyaz gürültünün 1-20 Hz payı: sqrt(19 / 31.5)
            self.assertAlmostEqual(np.median(smooth), 0.5 * np.sqrt(19 / 31.5), delta=0.05)

    def test_waiting_does_not_change_the_score(self):
        waiting = self.make("car/1", stop=(1250.0, 60.0), seed=1)
        result = scores(Route(waiting), waiting)
        others = spread(result, [k for k in result if 1 <= k <= 28 and k not in (11, 12, 13)])
        self.assertAlmostEqual(result[12].value, np.median(others), delta=0.12)
        self.assertGreater(result[12].speed_kmh, 25)

    def test_handled_phone_is_ignored(self):
        still = self.make("car/1", stop=None)
        moved = self.make("car/2", stop=None, handled_at=100.0)
        self.assertFalse(handled(still).any())
        self.assertTrue(handled(moved)[np.abs(moved.acc_t - 100) < 1.5].all())
        self.assertLess(handled(moved).mean(), 0.03)
        result = scores(Route(moved), moved)
        self.assertLess(max(s.value for s in result.values()), 0.6)

    def test_missing_sensors(self):
        self.make("car/1", length=500, stop=None)
        (self.root / "car/1/Gyroscope.csv").unlink()
        recording = self.load("car/1")
        self.assertTrue(scores(Route(recording), recording))
        (self.root / "car/1/Gravity.csv").unlink()
        recording = self.load("car/1")
        with self.assertRaisesRegex(RecordingError, "Gravity"):
            scores(Route(recording), recording)
