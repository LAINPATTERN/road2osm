# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
"""İşaretler (kasis, çukur...) ve gözle verilen notlar.

Yerler koordinatla saklanır; böylece aynı yol ters yönde ya da başka bir kayıtla
açılınca da doğru yerde görünür. Dosya data/ içindedir ve depoya girmez.
"""

import csv
import io
import json
import os
import threading
import uuid
from pathlib import Path

import numpy as np

from .recording import RecordingError, read, start_epoch, text_of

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

    def _load(self):
        if not self.path.exists():
            return {"labels": [], "done": []}
        return {"done": []} | json.loads(self.path.read_text(encoding="utf-8"))

    def _read(self):
        return self._load()["labels"]

    def _write(self, labels, done=None):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        # done: telefondan gelip onaylanmış ya da silinmiş işaretler; bir daha gösterilmez.
        done = self._load()["done"] if done is None else done
        text = json.dumps({"version": 1, "labels": labels, "done": done}, ensure_ascii=False, indent=1)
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

    def all(self):
        with self._lock:
            return self._read()

    def merge(self, ids):
        """Aynı yere konmuş etiketleri, yerlerinin ortasında tek etiket yapar; notlar birleşir."""
        with self._lock:
            labels = self._read()
            group = [label for label in labels if label["id"] in ids]
            if len(group) < 2 or len({label["kind"] for label in group}) > 1:
                raise LabelError("these labels cannot be merged")
            kept = group[0]
            for end in ("start", "end"):
                kept[end] = np.mean([label[end] for label in group], axis=0).tolist()
            metres = np.mean([label["source_m"] for label in group], axis=0)
            if len({label["source"] for label in group}) > 1:
                # Metreler farklı rotalara ait; yer artık her rotada koordinattan bulunur.
                kept["source"] = ""
                metres = metres - metres[0]
            kept["source_m"] = [round(float(metre), 1) for metre in metres]
            notes = list(dict.fromkeys(label["note"] for label in group if label["note"]))
            kept["note"] = "; ".join(notes)[:MAX_NOTE]
            gone = {label["id"] for label in group} - {kept["id"]}
            self._write([label for label in labels if label["id"] not in gone])

    def finish(self, mark_id, undo=False):
        """Telefondan gelen işareti onay bekleyenlerden çıkarır; undo ile geri koyar."""
        with self._lock:
            data = self._load()
            done = [item for item in data["done"] if item != mark_id]
            self._write(data["labels"], done if undo else [*done, mark_id])

    def pending(self, marks):
        """marks_on_route() sonucundan henüz onaylanmamış ya da silinmemiş olanlar."""
        with self._lock:
            done = set(self._load()["done"])
        return [mark for mark in marks if mark["id"] not in done]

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


def read_marks(path):
    """Telefon uygulamasının işaretleri; yerleri aynı telefonun GPS'inden basılan ana göre bulunur."""
    gps = read(path, "Location.csv", ("latitude", "longitude"))
    epoch = start_epoch(path, "Location.csv")
    found = []
    for row in csv.DictReader(io.StringIO(text_of(path, "Marks.csv") or "", newline="")):
        try:
            kind, start, end = row["kind"], float(row["seconds_elapsed"]), float(row["seconds_end"])
        except (KeyError, TypeError, ValueError):
            continue
        end = max(start, end)
        if kind not in KINDS or start < gps[0, 0] - 5 or start > gps[-1, 0] + 5:
            continue  # GPS yokken basılmış; yeri bilinmiyor
        places = [tuple(float(np.interp(t, gps[:, 0], gps[:, i])) for i in (1, 2)) for t in (start, end)]
        found.append(
            {
                "id": f"mark:{Path(path).name}:{row['seconds_elapsed']}:{kind}",
                "kind": kind,
                "epochs": (epoch + start, epoch + end),
                "places": places,
            }
        )
    return found


def marks_on_route(route, item, files):
    """Telefonda konmuş işaretlerin bu rotadaki yerleri. Yavaştır; sonucu saklanmalıdır."""
    located = route.locate(item)
    found = []
    for file in files:
        try:
            marks = read_marks(file)
        except (RecordingError, OSError):
            continue  # bozuk bir işaret dosyası incelemeyi engellemesin
        for mark in marks:
            place = _mark_place(route, item, located, mark)
            if place:
                found.append(
                    {"id": mark["id"], "kind": mark["kind"], "value": None, "note": "", "pending": True}
                    | {"start_m": round(place[0], 1), "end_m": round(place[1], 1)}
                )
    return found


def _mark_place(route, item, located, mark):
    """İşaretin rotadaki (başlangıç, bitiş) metresi ya da None.

    İşaret bu kaydın sürüşünde konduysa rotanın aynı yerden ikinci geçişi saatle ayırt edilir.
    """
    known = np.isfinite(located)
    result = []
    for epoch, place in zip(mark["epochs"], mark["places"]):
        choices = [metre for metre, _ in route.nearest(*place)]
        if not choices:
            return None
        seconds = epoch - item.epoch
        times = item.gps_t[known]
        if len(times) and times[0] - 5 <= seconds <= times[-1] + 5:
            expected = np.interp(seconds, times, located[known])
            result.append(min(choices, key=lambda metre: abs(metre - expected)))
        else:
            result.append(min(choices))
    return min(result), max(result)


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
