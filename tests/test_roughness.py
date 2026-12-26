# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
import numpy as np

from road2osm.recording import RecordingError
from road2osm.roughness import consistency, handled, scores, stopped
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
        # Bekleme atılmasa hız 5 km/sa çıkardı. Kalkış ve duruşun birkaç saniyesi hıza
        # girer ama puanı değiştirmez: o sırada ne sarsıntı ne ilerleme vardır.
        self.assertGreater(result[12].speed_kmh, 20)

    def test_crawling_over_bad_road_is_scored(self):
        crawl = self.make("car/1", speed_kmh=4, length=600, stop=None, roughness=lambda s: np.full(len(s), 2.0))
        result = scores(Route(crawl), crawl)
        self.assertGreaterEqual(len(result), 5)
        self.assertAlmostEqual(result[2].speed_kmh, 4, delta=0.7)

    def test_stopped_time_and_shaking(self):
        waiting = self.make("car/1", stop=(1250.0, 60.0))
        seconds, shake = stopped(Route(waiting), waiting)
        self.assertAlmostEqual(seconds, 57, delta=8)
        self.assertLess(shake, 0.15)

    def test_consistency(self):
        def wavy(s):
            return 0.5 + 0.4 * np.sin(s / 150)

        first = self.make("car/1", stop=None, seed=1, roughness=wavy)
        second = self.make("car/2", stop=None, seed=2, speed_kmh=25, roughness=lambda s: 0.6 * wavy(s))
        flat = self.make("car/3", stop=None, seed=3)
        route = Route(first)
        a, b, c = (scores(route, r) for r in (first, second, flat))
        count, rank, ratio = consistency(a, b)
        self.assertGreaterEqual(count, 28)
        self.assertGreater(rank, 0.9)
        self.assertAlmostEqual(ratio, 0.6, delta=0.06)
        self.assertLess(abs(consistency(a, c)[1]), 0.5)
        self.assertIsNone(consistency(a, {}))

    def test_segment_length(self):
        recording = self.make("car/1", length=1000, stop=None)
        result = scores(Route(recording, 25), recording)
        self.assertGreaterEqual(len(result), 39)

    def test_tilt_does_not_depend_on_speed(self):
        def holes(s):
            return np.where((s >= 200) & (s < 400), 2.0 * np.sin(2 * np.pi * s / 5), 0.0)

        for i, speed in enumerate((6, 20, 40)):
            recording = self.make(f"car/{i}", speed_kmh=speed, length=600, stop=None, seed=i, tilt=holes)
            result = scores(Route(recording), recording)
            self.assertAlmostEqual(result[2].tilt_deg, 2 / np.sqrt(2), delta=0.35)
            self.assertLess(result[0].tilt_deg, 0.3)

    def test_sharp_turn_hides_tilt_but_gentle_curves_do_not(self):
        # 300-315 metre arası U dönüşü ve o sırada eğilme; öncesi ve sonrası düz.
        def heading(s):
            return 180 * np.clip((s - 300) / 15, 0, 1) + 40 * np.sin(s / 60)

        def lean(s):
            return 5 * np.exp(-(((s - 307) / 5) ** 2))

        recording = self.make("car/1", length=600, speed_kmh=10, stop=None, turn=heading, tilt=lean)
        result = scores(Route(recording, 25), recording)
        self.assertTrue(result[12].turning)
        self.assertTrue(np.isnan(result[12].tilt_deg))
        for k in (*range(1, 11), *range(14, 23)):
            self.assertFalse(result[k].turning)
            self.assertLess(result[k].tilt_deg, 0.3)

    def test_long_climb_is_not_tilt(self):
        climb = self.make("car/1", length=1000, stop=(550.0, 60.0), tilt=lambda s: 8 * np.sin(2 * np.pi * s / 400))
        result = scores(Route(climb), climb)
        self.assertLess(max(s.tilt_deg for s in result.values()), 0.4)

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
        self.assertTrue(all(np.isnan(s.tilt_deg) for s in scores(Route(recording), recording).values()))
        (self.root / "car/1/Gravity.csv").unlink()
        recording = self.load("car/1")
        with self.assertRaisesRegex(RecordingError, "Gravity"):
            scores(Route(recording), recording)
