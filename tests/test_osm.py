# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

from road2osm import osm
from road2osm.labels import LabelError, Store
from road2osm.route import Route
from road2osm.synthetic import road_xy
from tests.test_split import Base


class FakeOverpass(BaseHTTPRequestHandler):
    status, answer, asked = 200, {}, []

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        FakeOverpass.asked.append(parse_qs(body)["data"][0])
        self.send_response(FakeOverpass.status)
        self.end_headers()
        self.wfile.write(json.dumps(FakeOverpass.answer).encode())


class OsmTest(Base):
    def setUp(self):
        super().setUp()
        self.route = Route(self.make("car/1", length=1000, stop=None))
        self.store = Store(self.root / "labels.json")
        self.checker = osm.Checker(self.root / "osm.json", self.store)
        FakeOverpass.status, FakeOverpass.answer, FakeOverpass.asked = 200, {"elements": []}, []
        server = HTTPServer(("127.0.0.1", 0), FakeOverpass)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/"

    def add(self, metre, kind="bump", note=""):
        return self.store.save(self.route, "car/1", {"kind": kind, "start_m": metre, "end_m": metre, "note": note})

    def test_only_bumps_are_compared(self):
        self.add(200)
        self.add(600)
        self.add(800, kind="pothole")
        self.add(900, kind="unsure")
        self.assertEqual([g["status"] for g in self.checker.report()["groups"]], ["unknown", "unknown"])
        lat, lon = self.route.coordinates(610)
        FakeOverpass.answer = {
            "elements": [
                {"type": "node", "id": 7, "lat": lat, "lon": lon, "tags": {"traffic_calming": "hump"}},
                {"type": "way", "id": 8, "center": {"lat": 40.2, "lon": -40.1}, "tags": {"traffic_calming": "table"}},
            ]
        }
        self.checker.check(self.url)
        report = self.checker.report()
        self.assertEqual([g["status"] for g in report["groups"]], ["missing", "in osm"])
        self.assertEqual(report["groups"][1]["osm"]["id"], 7)
        self.assertAlmostEqual(report["groups"][1]["osm"]["distance_m"], 10, delta=2)
        self.assertTrue(report["checked"])

    def test_question_does_not_reveal_places(self):
        self.add(200)
        self.checker.check(self.url)
        self.assertIn("nwr[traffic_calming](39.75,-40.25,40.25,-39.75)", FakeOverpass.asked[0])

    def test_far_apart_and_empty(self):
        with self.assertRaisesRegex(osm.OsmError, "no bumps"):
            self.checker.check(self.url)
        with self.assertRaisesRegex(osm.OsmError, "far apart"):
            osm.area([(40, 30), (45, 30)])

    def test_server_problems_keep_the_old_result(self):
        self.add(200)
        self.checker.check(self.url)
        before = (self.root / "osm.json").read_text()
        for status, answer in ((429, {}), (500, {}), (200, []), (200, {"remark": "runtime error: timed out", "elements": []})):
            FakeOverpass.status, FakeOverpass.answer = status, answer
            with self.subTest(status=status, answer=answer), self.assertRaises(osm.OsmError):
                self.checker.check(self.url)
        self.assertEqual((self.root / "osm.json").read_text(), before)

    def test_merging_marks_of_both_directions_lands_in_the_middle(self):
        back = Route(self.make("car/2", length=1000, stop=None, path=lambda s: road_xy(1000 - s, 1000)))
        first = self.add(300)
        # Ters yönde 720. metre, bu yönde yaklaşık 280. metredir.
        second = self.store.save(back, "car/2", {"kind": "bump", "start_m": 720, "end_m": 720})
        places = [label["start"] for label in self.store.all()]
        self.store.merge([first, second])
        (label,) = self.store.all()
        for a, b in zip(places, places[::-1]):
            self.assertAlmostEqual(osm.distance(a, label["start"]), osm.distance(b, label["start"]), delta=0.1)
        (here,), (there,) = self.store.on_route(self.route, "car/1"), self.store.on_route(back, "car/2")
        self.assertAlmostEqual(here["start_m"], 290, delta=12)
        self.assertAlmostEqual(there["start_m"], 710, delta=12)

    def test_close_labels_are_one_bump_and_can_be_merged(self):
        ids = [self.add(200, note="a"), self.add(212), self.add(225, note="b")]
        self.add(500)
        groups = self.checker.report()["groups"]
        self.assertEqual([len(g["labels"]) for g in groups], [3, 1])
        self.assertAlmostEqual(groups[0]["spread_m"], 25, delta=2)
        self.store.merge(ids)
        left = self.store.on_route(self.route, "car/1")
        self.assertEqual([(x["start_m"], x["note"]) for x in left], [(212.3, "a; b"), (500, "")])
        with self.assertRaises(LabelError):
            self.store.merge([left[0]["id"], self.add(214, kind="pothole")])
