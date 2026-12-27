# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
import json
import threading
import urllib.error
import urllib.parse
import urllib.request

import numpy as np

from road2osm.labels import LabelError, Store, marks_on_route
from road2osm.recording import load
from road2osm.review import Library
from road2osm.route import Route
from road2osm.server import Server
from road2osm.synthetic import road_xy, write_recording
from tests.test_split import Base


class LabelTest(Base):
    def setUp(self):
        super().setUp()
        self.store = Store(self.root / "labels.json")
        self.route = Route(self.make("car/1", length=1000, stop=None))
        self.back = Route(
            self.make("car/2", length=1000, stop=None, seed=9, path=lambda s: road_xy(1000 - s, 1000))
        )

    def add(self, **data):
        return self.store.save(self.route, "car/1", {"kind": "bump", "start_m": 300, "end_m": 300} | data)

    def test_label_is_found_on_the_way_back(self):
        self.add()
        self.add(kind="rough road", start_m=600, end_m=800, note="taşlı")
        self.assertEqual([x["start_m"] for x in self.store.on_route(self.route, "car/1")], [300, 600])
        rough, bump = self.store.on_route(self.back, "car/2")
        self.assertAlmostEqual(bump["start_m"], 700, delta=20)
        self.assertAlmostEqual(rough["start_m"], 200, delta=20)
        self.assertAlmostEqual(rough["end_m"], 400, delta=20)
        self.assertEqual(rough["note"], "taşlı")

    def test_waiting_belongs_to_one_pass(self):
        self.add(kind="waiting")
        self.assertEqual(len(self.store.on_route(self.route, "car/1")), 1)
        self.assertEqual(self.store.on_route(self.back, "car/2"), [])

    def test_change_and_delete(self):
        first, second = self.add(), self.add(start_m=500, end_m=500)
        self.add(id=first, kind="pothole")
        self.assertEqual([x["kind"] for x in self.store.on_route(self.route, "car/1")], ["pothole", "bump"])
        self.store.delete(second)
        self.assertEqual(len(self.store.on_route(self.route, "car/1")), 1)

    def test_same_label_twice_is_one_label(self):
        self.assertEqual(self.add(), self.add(note="again"))
        self.add(kind="pothole")
        self.add(start_m=310, end_m=310)
        found = self.store.on_route(self.route, "car/1")
        self.assertEqual([(x["kind"], x["note"]) for x in found], [("bump", "again"), ("pothole", ""), ("bump", "")])

    def test_bad_labels_are_refused(self):
        for bad in (
            {"kind": "x"},
            {"start_m": -5},
            {"end_m": 5000},
            {"start_m": "abc"},
            {"start_m": float("nan")},
            {"value": 3},
            {"kind": "rating"},
            {"kind": "rating", "value": 6},
            {"note": "x" * 501},
            {"id": "missing"},
        ):
            with self.subTest(bad), self.assertRaises(LabelError):
                self.add(**bad)
        self.assertFalse(self.store.path.exists())


def write_marks(source, folder, delay, marks, shift=0.0):
    """Yolcunun telefonu: aynı sürüşte `delay` saniye sonra açılmış, saati `shift` kadar farklı."""
    folder.mkdir(parents=True)
    rows = (source / "Location.csv").read_text().splitlines()
    out = [rows[0]]
    for row in rows[1:]:
        time, seconds, rest = row.split(",", 2)
        if float(seconds) >= delay:
            out.append(f"{int(time) + round(shift * 1e9)},{float(seconds) - delay},{rest}")
    (folder / "Location.csv").write_text("\n".join(out))
    lines = ["time,seconds_elapsed,seconds_end,kind"]
    lines += [f"0,{start - delay},{end - delay},{kind}" for kind, start, end in marks]
    (folder / "Marks.csv").write_text("\n".join(lines))
    (folder / "Metadata.csv").write_text("version,mode,vehicle\n1,mark,\n")


class PhoneTest(Base):
    def there_and_back(self, s):
        return np.column_stack([500 - np.abs(500 - s), np.zeros_like(s)])

    def test_mark_is_placed_by_time_when_the_road_is_passed_twice(self):
        item = self.make("car/1", speed_kmh=36, length=1000, stop=None, path=self.there_and_back)
        # 36 km/sa = 10 m/sn: 80. saniye 800. metredir, gidişteki 200. metreyle aynı yer.
        marks = self.root / "phone/x_marks"
        write_marks(self.root / "car/1", marks, 12, [("bump", 80, 80), ("rough road", 20, 40)], shift=1.0)
        store, route = Store(self.root / "labels.json"), Route(item)
        rough, bump = sorted(store.pending(marks_on_route(route, item, [marks])), key=lambda m: m["start_m"])
        self.assertAlmostEqual(bump["start_m"], 800, delta=25)
        self.assertAlmostEqual(rough["start_m"], 200, delta=25)
        self.assertAlmostEqual(rough["end_m"], 400, delta=25)

    def test_mark_can_be_accepted_dismissed_and_restored(self):
        item = self.make("car/1", length=1000, stop=None)
        marks = self.root / "phone/x_marks"
        write_marks(self.root / "car/1", marks, 0, [("bump", 30, 30), ("pothole", 50, 50), ("bump", 9999, 9999)])
        store, route = Store(self.root / "labels.json"), Route(item)
        found = store.pending(marks_on_route(route, item, [marks]))
        self.assertEqual([m["kind"] for m in found], ["bump", "pothole"])
        store.save(route, "car/1", {"kind": "bump", "start_m": 300, "end_m": 300})
        for mark in found:
            store.finish(mark["id"])
        self.assertEqual(store.pending(marks_on_route(route, item, [marks])), [])
        self.assertEqual(len(store.on_route(route, "car/1")), 1)
        store.finish(found[1]["id"], undo=True)
        self.assertEqual([m["kind"] for m in store.pending(marks_on_route(route, item, [marks]))], ["pothole"])

    def test_vehicle_comes_from_the_phone_file(self):
        write_recording(self.root / "phone/a", length=300, stop=None)
        (self.root / "phone/a/Metadata.csv").write_text("version,mode,vehicle\n1,record,car-loaded\n")
        self.assertEqual(load(self.root / "phone/a").vehicle, "car-loaded")
        self.assertAlmostEqual(load(self.root / "phone/a").epoch, 1_700_000_000, delta=0.01)
        write_marks(self.root / "phone/a", self.root / "phone/b_marks", 0, [])
        library = Library(self.root)
        self.assertEqual(library.list(), [{"id": "phone/a", "vehicle": "car-loaded", "road": 1, "name": None}])
        self.assertEqual(library.mark_files(), [self.root / "phone/b_marks"])


class ServerTest(Base):
    def setUp(self):
        super().setUp()
        for i, name in enumerate(("car/pass1", "car-loaded/pass1")):
            write_recording(self.root / name, length=600, stop=None, seed=i)
        self.server = Server(self.root)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path, data=None, **headers):
        body = None if data is None else json.dumps(data).encode()
        headers = {"Content-Type": "application/json"} | {k.replace("_", "-"): v for k, v in headers.items()}
        request = urllib.request.Request(self.server.url + path, body, headers)
        try:
            with urllib.request.urlopen(request) as answer:
                return answer.status, answer.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read()

    def test_review_and_labels(self):
        recordings = json.loads(self.ask("api/recordings")[1])
        self.assertEqual([r["id"] for r in recordings], ["car/pass1", "car-loaded/pass1"])
        query = urllib.parse.urlencode({"id": ["car/pass1", "car-loaded/pass1"], "length": 25}, doseq=True)
        status, body = self.ask(f"api/review?{query}")
        self.assertEqual(status, 200)
        review = json.loads(body)
        self.assertEqual(len(review["passes"]), 2)
        self.assertGreater(len(review["passes"][1]["segments"]), 20)
        self.assertEqual(len(review["passes"][0]["shake"]), len(review["passes"][1]["shake"]))

        for length, count in ((10, 58), (100, 6)):
            short = json.loads(self.ask(f"api/review?id=car/pass1&length={length}")[1])
            self.assertEqual(short["segment_m"], length)
            self.assertGreaterEqual(len(short["passes"][0]["segments"]), count)

        label = {"recording": "car/pass1", "kind": "bump", "start_m": 200, "end_m": 200}
        status, body = self.ask("api/labels", label)
        self.assertEqual(status, 200)
        saved = json.loads(body)["labels"][0]
        self.assertEqual(set(saved), {"id", "kind", "value", "note", "start_m", "end_m"})
        self.assertEqual(len(json.loads(self.ask("api/labels?id=car-loaded/pass1")[1])), 1)
        self.ask("api/labels/delete", {"recording": "car/pass1", "id": saved["id"]})
        self.assertEqual(json.loads(self.ask("api/labels?id=car/pass1")[1]), [])

    def test_roads_and_bumps(self):
        status, body = self.ask("api/roads", {"recording": "car/pass1", "name": "  Taş   yolu "})
        self.assertEqual(status, 200)
        self.assertEqual([(r["road"], r["name"]) for r in json.loads(body)], [(1, "Taş yolu")] * 2)
        self.assertEqual(self.ask("api/roads", {"recording": "../secret", "name": "x"})[0], 400)
        review = json.loads(self.ask("api/review?id=car/pass1")[1])
        self.assertEqual([o["id"] for o in review["others"]], ["car-loaded/pass1"])
        self.assertGreater(review["others"][0]["share"], 0.9)

        self.ask("api/labels", {"recording": "car/pass1", "kind": "bump", "start_m": 200, "end_m": 200})
        status, body = self.ask("api/bumps?id=car/pass1")
        self.assertEqual(status, 200)
        found = json.loads(body)
        self.assertEqual(found["passes"], ["car/pass1"])  # yüklü araba ayrı hesaplanır
        self.assertEqual((found["bumps"], len(found["spots"])), (1, 5))
        self.assertEqual(self.ask("api/bumps?id=../secret")[0], 400)

    def test_only_this_page_can_ask(self):
        self.assertEqual(self.ask("")[0], 200)
        self.assertEqual(self.ask("api/recordings", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("api/recordings", Origin="https://evil.example")[0], 403)
        self.assertEqual(self.ask("api/labels", {}, Content_Type="text/plain")[0], 400)

    def test_files_outside_the_page_are_not_served(self):
        for path in ("../server.py", "%2e%2e/server.py", "data/labels.json", "leaflet/LICENSE"):
            self.assertEqual(self.ask(path)[0], 404, path)
        self.assertEqual(self.ask("api/review?id=../secret")[0], 400)
        self.assertEqual(self.ask("api/labels?id=../secret")[0], 400)
