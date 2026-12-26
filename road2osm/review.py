# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
"""Uygulamanın gösterdiği veriler: kayıt listesi ve bir rotanın incelemesi."""

import math
import threading
from pathlib import Path

import numpy as np

from . import recording, roughness
from .recording import VEHICLES, RecordingError
from .route import Route

LINE_STEP_M = 10.0


class Library:
    """data/ klasöründeki kayıtlar. Okunan kayıtlar ve hesaplar bellekte tutulur."""

    def __init__(self, root):
        self.root = Path(root)
        self._cache = {}
        self._lock = threading.Lock()

    def list(self):
        found = []
        for vehicle in VEHICLES:
            for folder in self.root.rglob(vehicle):
                if not folder.is_dir():
                    continue
                for item in folder.iterdir():
                    if item.suffix.lower() == ".zip" or (item / "Location.csv").is_file():
                        name = item.relative_to(self.root).as_posix()
                        found.append({"id": name, "vehicle": vehicle})
        return sorted(found, key=lambda item: item["id"])

    def _remember(self, key, make):
        # Tek kilit: aynı kayıt iki istekte birden okunmasın.
        with self._lock:
            if key not in self._cache:
                self._cache[key] = make()
            return self._cache[key]

    def _path(self, name):
        if name not in {item["id"] for item in self.list()}:
            raise RecordingError("no such recording")
        path = self.root / name
        inside = [path] if path.is_file() else sorted(path.glob("*.csv"))
        return path, tuple(file.stat().st_mtime_ns for file in inside)

    def load(self, name):
        path, version = self._path(name)
        return self._remember(("recording", name, version), lambda: recording.load(path))

    def route(self, name):
        item = self.load(name)
        _, version = self._path(name)
        return self._remember(("route", name, version), lambda: Route(item))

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
        }

    def _pass(self, route, reference, name, length):
        item = self.load(name)
        versions = self._path(reference)[1], self._path(name)[1]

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
                "shake": [_number(value, 2) for value in peaks(route, item)],
            }

        return self._remember(("pass", reference, name, versions, length), make)


def peaks(route, item):
    """Rotanın her metresindeki en büyük dikey ivme (m/s²); ölçülmeyen metre NaN."""
    at = route.positions(item)
    known = np.isfinite(at) & ~roughness.handled(item)
    shake = np.abs(roughness.band_pass(item.acc_t, roughness.vertical(item)))
    result = np.full(math.ceil(route.length), np.nan)
    np.fmax.at(result, at[known].astype(int), shake[known])
    return result


def _number(value, digits):
    return round(float(value), digits) if math.isfinite(value) else None
