# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
"""Hangi kayıtların aynı yolun, aynı yöndeki geçişleri olduğunu bulur; yollara ad verir."""

import json
import math
import os
import threading
from pathlib import Path

from .route import SAME_ROAD

MAX_NAME = 60


def group(names, share):
    """Kayıtları yollara ayırır; share(a, b): a'nın rotasının b'de geçilen payı.

    names eskiden yeniye sıralı olmalıdır: her yolu ilk kaydı temsil eder, böylece
    yeni kayıt eklenince eski gruplar değişmez.
    """
    roads = []
    for name in names:
        best, road = max(
            ((min(share(road[0], name), share(name, road[0])), road) for road in roads),
            key=lambda item: item[0],
            default=(0, None),
        )
        if best >= SAME_ROAD:
            road.append(name)
        else:
            roads.append([name])
    return roads


def same_drive(a, b):
    """İki kayıt aynı anda mı yapılmış: aynı sürüşte iki uygulama ya da iki telefon."""
    if math.isnan(a.epoch) or math.isnan(b.epoch):
        return False
    (a0, a1), (b0, b1) = ((x.epoch + x.gps_t[0], x.epoch + x.gps_t[-1]) for x in (a, b))
    return bool(max(a0, b0) < min(a1, b1))


class Names:
    """Kullanıcının yollara verdiği adlar. Yer adı içerebilir; data/ içinde kalır."""

    def __init__(self, path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def _read(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["roads"] if self.path.exists() else []

    def of(self, roads):
        """Her yolun adı ya da None."""
        with self._lock:
            saved = self._read()
        return [next((x["name"] for x in saved if set(x["recordings"]) & set(road)), None) for road in roads]

    def save(self, road, name):
        """Yola ad verir; boş ad, adı kaldırır."""
        name = " ".join(name.split())[:MAX_NAME]
        with self._lock:
            saved = [x for x in self._read() if not set(x["recordings"]) & set(road)]
            if name:
                saved.append({"name": name, "recordings": road})
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            text = json.dumps({"version": 1, "roads": saved}, ensure_ascii=False, indent=1)
            temporary.write_text(text, encoding="utf-8")
            os.replace(temporary, self.path)
