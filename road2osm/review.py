# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
"""Uygulamanın gösterdiği veriler: kayıt listesi ve bir rotanın incelemesi."""

import math
import threading
from pathlib import Path

import numpy as np

from . import bumps, recording, roads, roughness
from .labels import marks_on_route
from .recording import RecordingError
from .route import SAME_ROAD, Route

LINE_STEP_M = 10.0
MARKS = "marks"


class Library:
    """data/ klasöründeki kayıtlar. Okunan kayıtlar ve hesaplar bellekte tutulur."""

    def __init__(self, root):
        self.root = Path(root)
        self._cache = {}
        self._kinds = {}
        self._lock = threading.RLock()
        self._names = roads.Names(self.root / "roads.json")

    def list(self):
        """Kayıtlar, yollara göre sıralı; road yolun numarası, name kullanıcının verdiği ad."""
        kinds = {name: kind for name, kind in self._scan() if kind != MARKS}
        groups, rest = self._roads(kinds)
        names = self._names.of(groups)
        found = [
            {"id": item, "vehicle": kinds[item], "road": number, "name": name}
            for number, (road, name) in enumerate(zip(groups, names), 1)
            for item in road
        ]
        # GPS'i yetersiz kayıtlar da listede kalsın; açılınca nedeni yazar.
        return found + [{"id": item, "vehicle": kinds[item], "road": None, "name": None} for item in rest]

    def rename(self, item, name):
        """Kaydın yoluna ad verir."""
        road = next((road for road in self._roads(self._recordings())[0] if item in road), None)
        if road is None:
            raise RecordingError("this recording has no usable route")
        self._names.save(road, name)

    def _recordings(self):
        return [name for name, kind in self._scan() if kind != MARKS]

    def _roads(self, names):
        """(yollar, yolu bulunamayan kayıtlar); dosyalar değişmedikçe bir kez hesaplanır."""
        versions = {name: self._version(name) for name in names}

        def make():
            usable = []
            for name in names:
                try:
                    self._route(name, versions[name])
                except RecordingError:
                    continue
                epoch = self._track(name, versions[name]).epoch
                usable.append((math.inf if math.isnan(epoch) else epoch, name))
            order = [name for _, name in sorted(usable)]
            groups = roads.group(order, lambda a, b: self._share(a, b, versions[a], versions[b]))
            return groups, [name for name in names if name not in order]

        return self._remember(("roads", tuple(sorted(versions.items()))), make)

    def others(self, reference):
        """Öteki kayıtların bu rotayla ortak kısmı, çok ortak olandan aza."""
        names = self._recordings()
        if reference not in names:
            raise RecordingError("no such recording")
        versions = {name: self._version(name) for name in names}
        track, found = self._track(reference, versions[reference]), []
        for name in names:
            if name == reference:
                continue
            try:
                share = self._share(reference, name, versions[reference], versions[name])
                same = roads.same_drive(track, self._track(name, versions[name]))
            except RecordingError:
                share, same = 0.0, False
            found.append({"id": name, "share": round(share, 2), "same_drive": same})
        return sorted(found, key=lambda other: -other["share"])

    def passes(self, reference):
        """Bu rotanın aynı araç türüyle geçişleri; ilki reference. Aynı sürüş iki kez sayılmaz."""
        kinds, names = dict(self._scan()), [reference]
        for other in self.others(reference):
            if other["share"] < SAME_ROAD or kinds[other["id"]] != kinds[reference]:
                continue
            track = self.track(other["id"])
            if not any(roads.same_drive(track, self.track(name)) for name in names):
                names.append(other["id"])
        return names

    def bumps(self, reference, labels):
        """Kasis adayları; labels bu rotadaki etiketlerdir."""
        names = self.passes(reference)
        key = ("bumps", tuple((name, self._version(name)) for name in names))
        finder = self._remember(
            key, lambda: bumps.Finder(self.route(reference), [self.load(name) for name in names])
        )
        return {"passes": names} | bumps.report(finder, labels)

    def mark_files(self):
        return [self.root / name for name, kind in self._scan() if kind == MARKS]

    def marks(self, name):
        """Telefon işaretlerinin bu kaydın rotasındaki yerleri; dosyalar değişmedikçe bir kez hesaplanır."""
        route, item, files = self.route(name), self.track(name), self.mark_files()
        versions = tuple((str(file), file.stat().st_mtime_ns) for file in files)
        key = ("marks", name, self._version(name), versions)
        return self._remember(key, lambda: marks_on_route(route, item, files))

    def _scan(self):
        """data/ içindeki kayıtlar ve işaret dosyaları: (ad, araç türü ya da MARKS)."""
        items = [file for file in self.root.rglob("*") if file.suffix.lower() == ".zip"]
        items += [file.parent for file in self.root.rglob("Location.csv")]
        found = []
        for item in items:
            name = item.relative_to(self.root).as_posix()
            stamp = item.stat().st_mtime_ns
            if self._kinds.get(name, (None,))[0] != stamp:
                self._kinds[name] = stamp, self._kind(item)
            if self._kinds[name][1]:
                found.append((name, self._kinds[name][1]))
        return sorted(found)

    @staticmethod
    def _kind(item):
        try:
            if recording.text_of(item, "Marks.csv") is not None:
                return MARKS
            return recording.vehicle_of(item)
        except (RecordingError, OSError):
            return None  # yarım kopyalanmış ya da ilgisiz bir zip

    def _remember(self, key, make):
        # Tek kilit: aynı kayıt iki istekte birden okunmasın.
        with self._lock:
            if key not in self._cache:
                self._cache[key] = make()
            return self._cache[key]

    def _version(self, name):
        path = self.root / name
        inside = [path] if path.is_file() else sorted(path.glob("*.csv"))
        return tuple(file.stat().st_mtime_ns for file in inside)

    def _check(self, name):
        """Yalnızca listedeki kayıtlar açılır; adı kullanıcıdan gelir."""
        if name not in self._recordings():
            raise RecordingError("no such recording")
        return self._version(name)

    def load(self, name):
        version = self._check(name)
        return self._remember(("recording", name, version), lambda: recording.load(self.root / name))

    def track(self, name):
        return self._track(name, self._check(name))

    def route(self, name):
        return self._route(name, self._check(name))

    def _track(self, name, version):
        return self._remember(("track", name, version), lambda: recording.load_track(self.root / name))

    def _route(self, name, version):
        return self._remember(("route", name, version), lambda: Route(self._track(name, version)))

    def _share(self, reference, name, reference_version, version):
        key = ("share", reference, name, reference_version, version)
        make = lambda: self._route(reference, reference_version).share(self._track(name, version))  # noqa: E731
        return self._remember(key, make)

    def review(self, names, length):
        """names[0] referans rotadır; ötekiler ona göre bölünür."""
        route = Route(self.load(names[0]), length)
        passes = [self._pass(route, names[0], name, length) for name in names]
        metres = np.append(np.arange(0, route.length, LINE_STEP_M), route.length)
        return {
            "length_m": round(route.length, 1),
            "segment_m": length,
            "line": [[round(x, 6) for x in route.coordinates(metre)] for metre in metres],
            "line_step_m": LINE_STEP_M,
            "passes": passes,
            "others": self.others(names[0]),
        }

    def _pass(self, route, reference, name, length):
        item = self.load(name)
        versions = self._version(reference), self._version(name)

        def make():
            seconds, shake = roughness.stopped(route, item)
            return {
                "id": name,
                "vehicle": item.vehicle,
                "stopped_s": round(seconds),
                "stopped_shake": _number(shake, 2),
                "segments": [
                    {
                        "index": s.index,
                        "score": _number(s.value, 2),
                        "speed": _number(s.speed_kmh, 1),
                        "tilt": _number(s.tilt_deg, 2),
                        "turning": bool(s.turning),
                    }
                    for s in roughness.scores(route, item).values()
                ],
                "shake": [_number(value, 2) for value in roughness.peaks(route, item)],
            }

        return self._remember(("pass", reference, name, versions, length), make)


def _number(value, digits):
    return round(float(value), digits) if math.isfinite(value) else None
