# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only

import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np

from road2osm.recording import RecordingError, load
from road2osm.route import Route
from road2osm.synthetic import road_xy, write_recording


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def make(self, name, **options):
        write_recording(self.root / name, **options)
        return self.load(name)

    def load(self, name):
        return load(self.root / name)


class RecordingTest(Base):
    def test_zip_and_folder_give_same_data(self):
        folder = self.make("car/a", length=300)
        with zipfile.ZipFile(self.root / "car/b.zip", "w") as archive:
            for file in (self.root / "car/a").iterdir():
                archive.write(file, f"2026-01-01_10-00-00/{file.name}")
        zipped = load(self.root / "car/b.zip")
        np.testing.assert_array_equal(folder.lat, zipped.lat)
        np.testing.assert_array_equal(folder.acc, zipped.acc)
        self.assertEqual((zipped.name, zipped.vehicle), ("b", "car"))

    def test_columns_are_read_by_name(self):
        self.make("bicycle/a", length=300)
        file = self.root / "bicycle/a/Accelerometer.csv"
        file.write_text("time,seconds_elapsed,z,y,x\n0,-0.5,9,9,9\n0,1.0,3,2,1\n0,0.5,6,5,4\n")
        recording = load(self.root / "bicycle/a")
        # Eksi süre atılır, satırlar süreye göre sıralanır, sütunlar x, y, z olur.
        np.testing.assert_array_equal(recording.acc, [[4, 5, 6], [1, 2, 3]])

    def test_clear_errors(self):
        write_recording(self.root / "other/a", length=300)
        with self.assertRaisesRegex(RecordingError, "car"):
            load(self.root / "other/a")
        write_recording(self.root / "car/a", length=300)
        (self.root / "car/a/Location.csv").unlink()
        with self.assertRaisesRegex(RecordingError, "Location.csv is missing"):
            load(self.root / "car/a")
        with self.assertRaisesRegex(RecordingError, "no such recording"):
            load(self.root / "car/missing")


class RouteTest(Base):
    def true_position(self, recording, speed_kmh, stop):
        where, wait = stop
        moving = recording.acc_t * speed_kmh / 3.6
        return np.where(moving <= where, moving, np.maximum(where, moving - wait * speed_kmh / 3.6))

    def test_segments_match_the_same_place_in_every_pass(self):
        stop = (1250.0, 20.0)
        passes = [("car/1", 40), ("car/2", 42), ("car/3", 25), ("bicycle/1", 16)]
        recordings = [
            self.make(name, speed_kmh=speed, stop=stop, seed=i) for i, (name, speed) in enumerate(passes)
        ]
        route = Route(recordings[0])
        self.assertAlmostEqual(route.length, 3000, delta=90)
        starts = []
        for recording, (_, speed) in zip(recordings, passes):
            segments = route.split(recording)
            self.assertGreaterEqual(len(segments), 29)
            true = self.true_position(recording, speed, stop)
            starts.append([true[s.samples[0]] for s in segments[1:28]])
            for s in segments[1:28]:
                self.assertGreater(s.coverage, 0.95)
        spread = np.ptp(np.array(starts), axis=0)
        self.assertLess(spread.max(), 25)

    def test_speed_and_stop(self):
        recording = self.make("car/1", speed_kmh=36, stop=(1250.0, 20.0))
        segments = Route(recording).split(recording)
        speeds = np.array([s.speed_kmh for s in segments])
        # 100 m 10 saniye sürer; durulan parça 20 saniye daha uzundur.
        self.assertAlmostEqual(np.median(speeds), 36, delta=3)
        self.assertAlmostEqual(speeds.min(), 12, delta=3)
        self.assertIn(int(np.argmin(speeds)), (11, 12))

    def test_coordinates_match_gps(self):
        recording = self.make("car/1", stop=None)
        route = Route(recording)
        located = route.locate(recording)
        for i in range(5, len(located) - 5, 20):
            lat, lon = route.coordinates(located[i])
            off = np.hypot(lat - recording.lat[i], (lon - recording.lon[i]) * np.cos(np.radians(lat)))
            self.assertLess(np.radians(off) * 6_371_000, 15)

    def test_nearest_finds_every_pass_of_the_same_place(self):
        def there_and_back(s):
            return np.column_stack([1000 - np.abs(1000 - s), np.zeros_like(s)])

        route = Route(self.make("car/1", length=2000, stop=None, path=there_and_back))
        found = [metre for metre, _ in route.nearest(*route.coordinates(300))]
        self.assertEqual(len(found), 2)
        self.assertAlmostEqual(found[0], 300, delta=15)
        self.assertAlmostEqual(found[1], 1700, delta=30)
        self.assertEqual(route.nearest(41.0, -40.0), [])

    def test_no_sample_belongs_to_two_segments(self):
        recording = self.make("car/1")
        samples = np.concatenate([s.samples for s in Route(recording).split(recording)])
        self.assertEqual(len(samples), len(np.unique(samples)))

    def test_loop_route_is_not_matched_to_its_end(self):
        radius = 300.0
        length = 2 * np.pi * radius

        def circle(s):
            return radius * np.column_stack([np.sin(s / radius), 1 - np.cos(s / radius)])

        recording = self.make("car/1", length=length, stop=None, path=circle)
        route = Route(recording)
        located = route.locate(recording)
        true = recording.gps_t * 40 / 3.6
        self.assertLess(np.nanmax(np.abs(located - true)), 60)

    def test_out_and_back_on_the_same_road(self):
        # Gidiş ve dönüş aynı çizgide: 200. metre ile 1800. metre aynı noktadır.
        def there_and_back(s):
            return np.column_stack([1000 - np.abs(1000 - s), np.zeros_like(s)])

        recording = self.make("car/1", length=2000, stop=None, path=there_and_back)
        located = Route(recording).locate(recording)
        true = recording.gps_t * 40 / 3.6
        self.assertLess(np.nanmax(np.abs(located - true)), 60)

    def test_gps_gap_is_not_guessed(self):
        recording = self.make("car/1", stop=None)
        route = Route(recording)
        keep = (recording.gps_t < 60) | (recording.gps_t > 100)
        recording.gps_t, recording.lat = recording.gps_t[keep], recording.lat[keep]
        recording.lon, recording.accuracy = recording.lon[keep], recording.accuracy[keep]
        used = np.concatenate([recording.acc_t[s.samples] for s in route.split(recording)])
        self.assertFalse(((used > 61) & (used < 100)).any())
        self.assertGreater(used.max(), 200)

    def test_reverse_and_other_road_do_not_match(self):
        reference = self.make("car/1", stop=None)
        route = Route(reference)
        reverse = self.make("car/reverse", stop=None, path=lambda s: road_xy(3000 - s, 3000))
        other = self.make("car/other", stop=None, path=lambda s: road_xy(s, 3000) + 500)
        for recording in (reverse, other):
            covered = sum(s.coverage for s in route.split(recording))
            self.assertLess(covered, 3)


if __name__ == "__main__":
    unittest.main()
