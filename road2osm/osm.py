# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
"""Onaylanmış kasisleri OpenStreetMap'te kayıtlı olanlarla karşılaştırır.

OSM'ye hiçbir şey yazmaz. Sunucuya yalnızca geniş ve yuvarlatılmış bir bölge sorulur;
kasislerin ya da rotanın yeri gönderilmez.
"""

import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

URL = "https://overpass-api.de/api/interpreter"
GRID_DEG = 0.25  # sorulan bölgenin kenarları bu katlara yuvarlanır (yaklaşık 20-28 km)
MARGIN_DEG = 0.01
MAX_DEG = 2.0
SAME_M = 30  # bu kadar yakın kasis etiketleri aynı kasis olabilir
IN_OSM_M = 30


class OsmError(ValueError):
    pass


def distance(a, b):
    """İki (enlem, boylam) arası metre; kısa mesafeler için."""
    x = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(x, math.radians(b[0] - a[0])) * 6_371_000


def area(points):
    """Noktaları kapsayan (güney, batı, kuzey, doğu); köşeler yer belli etmesin diye yuvarlanır."""
    lats, lons = zip(*points)
    low = [math.floor((min(v) - MARGIN_DEG) / GRID_DEG) * GRID_DEG for v in (lats, lons)]
    high = [math.ceil((max(v) + MARGIN_DEG) / GRID_DEG) * GRID_DEG for v in (lats, lons)]
    if max(h - l for h, l in zip(high, low)) > MAX_DEG:
        raise OsmError("the labels are too far apart to check at once")
    return [*low, *high]


def fetch(box, url=None):
    """Bölgedeki traffic_calming nesneleri: [{type, id, value, place}]."""
    query = f"[out:json][timeout:50];nwr[traffic_calming]({','.join(f'{v:.2f}' for v in box)});out center;"
    request = urllib.request.Request(
        url or URL, urllib.parse.urlencode({"data": query}).encode(), {"User-Agent": "road2osm/0.1"}
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:
            data = json.load(answer)
        # Sunucu yarıda kesilen sorguya da 200 dönüp bunu "remark" ile bildirir.
        if "error" in data.get("remark", ""):
            raise ValueError
        found = []
        for item in data["elements"]:
            at = item.get("center", item)
            found.append(
                {
                    "type": item["type"],
                    "id": item["id"],
                    "value": item["tags"]["traffic_calming"],
                    "place": [at["lat"], at["lon"]],
                }
            )
        return found
    except urllib.error.HTTPError as error:
        busy = error.code in (429, 504)
        raise OsmError("the OSM server is busy, try again in a minute" if busy else f"OSM server error {error.code}") from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise OsmError("could not read from the OSM server") from None


class Checker:
    """Son sorgunun sonucunu data/osm.json içinde tutar."""

    def __init__(self, path, labels):
        self.path = Path(path)
        self.labels = labels

    def _bumps(self):
        return [label for label in self.labels.all() if label["kind"] == "bump"]

    def check(self, url=None):
        bumps = self._bumps()
        if not bumps:
            raise OsmError("there are no bumps to check")
        box = area([_middle(label) for label in bumps])
        saved = {
            "checked": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "box": box,
            "items": fetch(box, url),
        }
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(saved), encoding="utf-8")
        os.replace(temporary, self.path)

    def report(self):
        saved = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else None
        groups = []
        for group in _groups(self._bumps()):
            places = [_middle(label) for label in group]
            centre = [sum(v) / len(places) for v in zip(*places)]
            entry = {
                "place": centre,
                "labels": [{"id": x["id"], "place": p, "note": x["note"]} for x, p in zip(group, places)],
                "spread_m": round(max(distance(a, b) for a in places for b in places)),
                "status": "unknown",
                "osm": None,
            }
            if saved and _inside(saved["box"], centre):
                near = min(
                    ((min(distance(p, item["place"]) for p in places), item) for item in saved["items"]),
                    key=lambda pair: pair[0],
                    default=(math.inf, None),
                )
                entry["status"] = "in osm" if near[0] <= IN_OSM_M else "missing"
                if near[0] <= IN_OSM_M:
                    entry["osm"] = near[1] | {"distance_m": round(near[0])}
            groups.append(entry)
        return {"checked": saved and saved["checked"], "groups": groups}


def _middle(label):
    return [(a + b) / 2 for a, b in zip(label["start"], label["end"])]


def _inside(box, place):
    return box[0] <= place[0] <= box[2] and box[1] <= place[1] <= box[3]


def _groups(labels):
    """Birbirine SAME_M'den yakın etiketleri toplar; güneyden kuzeye değil, etiket sırasıyla."""
    groups = []
    for label in labels:
        near = [g for g in groups if any(distance(_middle(label), _middle(x)) <= SAME_M for x in g)]
        joined = [x for g in near for x in g] + [label]
        groups = [g for g in groups if g not in near] + [joined]
    return groups
