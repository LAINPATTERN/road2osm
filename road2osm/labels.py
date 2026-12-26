# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
"""İşaretler (kasis, çukur...) ve gözle verilen notlar.

Yerler koordinatla saklanır; böylece aynı yol ters yönde ya da başka bir kayıtla
açılınca da doğru yerde görünür. Dosya data/ içindedir ve depoya girmez.
"""

import json
import os
import threading
import uuid
from pathlib import Path

KINDS = ("bump", "pothole", "surface change", "rough road", "turn", "waiting", "unsure", "rating")
# Yola değil, o geçişe ait işaretler başka kayıtlarda gösterilmez.
PASS_ONLY = ("waiting",)
RATINGS = range(1, 6)  # 1 düzgün, 5 çok bozuk
MAX_NOTE = 500


class LabelError(ValueError):
    pass


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def _read(self):
        if not self.path.exists():
            return []
        return json.loads(self.path.read_text(encoding="utf-8"))["labels"]

    def _write(self, labels):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        text = json.dumps({"version": 1, "labels": labels}, ensure_ascii=False, indent=1)
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, self.path)  # yarım kalan yazma eski işaretleri bozmasın

    def save(self, route, source, data):
        """Yeni işaret ekler; data içinde id varsa o işareti değiştirir."""
        kind, value, note = data.get("kind"), data.get("value"), data.get("note") or ""
        if kind not in KINDS:
            raise LabelError("unknown label")
        if (kind == "rating") != (value is not None) or (value is not None and value not in RATINGS):
            raise LabelError("a rating needs a value from 1 to 5")
        if not isinstance(note, str) or len(note) > MAX_NOTE:
            raise LabelError("the note is too long")
        try:
            start, end = sorted((float(data["start_m"]), float(data["end_m"])))
        except (KeyError, TypeError, ValueError):
            raise LabelError("start and end must be numbers") from None
        if not (0 <= start <= end <= route.length + 1):
            raise LabelError(f"the place must be between 0 and {route.length:.0f} m")
        label = {
            "id": data.get("id") or uuid.uuid4().hex,
            "kind": kind,
            "value": value,
            "note": note,
            "start": route.coordinates(start),
            "end": route.coordinates(end),
            "source": source,
            "source_m": [round(start, 1), round(end, 1)],
        }
        with self._lock:
            labels = self._read()
            if not data.get("id"):
                # Çift tıklama aynı işareti iki kez eklemesin; ikincisi ilkinin yerine geçer.
                label["id"] = next((old["id"] for old in labels if _same(old, label)), label["id"])
            places = [i for i, old in enumerate(labels) if old["id"] == label["id"]]
            if places:
                labels[places[0]] = label
            elif data.get("id"):
                raise LabelError("this label no longer exists")
            else:
                labels.append(label)
            self._write(labels)
        return label["id"]

    def delete(self, label_id):
        with self._lock:
            labels = self._read()
            self._write([label for label in labels if label["id"] != label_id])

    def on_route(self, route, source):
        """Bu rotanın üstüne düşen işaretler, rota metresiyle; koordinat içermez."""
        with self._lock:
            labels = self._read()
        found = []
        for label in labels:
            for start, end in _places(route, source, label):
                found.append(
                    {key: label[key] for key in ("id", "kind", "value", "note")}
                    | {"start_m": round(start, 1), "end_m": round(end, 1)}
                )
        return sorted(found, key=lambda label: label["start_m"])


def _same(a, b):
    return (a["kind"], a["source"]) == (b["kind"], b["source"]) and all(
        abs(x - y) < 1 for x, y in zip(a["source_m"], b["source_m"])
    )


def _places(route, source, label):
    first, last = label["source_m"]
    if label["source"] == source:
        return [(first, last)]
    if label["kind"] in PASS_ONLY:
        return []
    starts = [metre for metre, _ in route.nearest(*label["start"])]
    length = last - first
    if length < 1:
        return [(metre, metre) for metre in starts]
    ends = [metre for metre, _ in route.nearest(*label["end"])]
    tolerance = max(30, 0.2 * length)
    return [
        (min(a, b), max(a, b)) for a in starts for b in ends if abs(abs(b - a) - length) <= tolerance
    ]
