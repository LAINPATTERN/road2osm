# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only

"""Komut satırı: python -m road2osm --help"""

import argparse
import itertools
import math
import re
import sys
from datetime import datetime
from pathlib import Path

from . import bumps, recording, roughness, server, synthetic
from .labels import Store
from .review import Library
from .route import SEGMENT_M, Route


def main(argv=None):
    parser = argparse.ArgumentParser(prog="road2osm")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("split", "split recordings into segments of equal length"),
        ("score", "give each segment a speed-corrected roughness score"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument(
            "recordings", nargs="+", help="Sensor Logger zip or folder; the first one is the reference route"
        )
        command.add_argument(
            "--length", type=float, default=SEGMENT_M, metavar="M", help="segment length in metres (default: 100)"
        )
    finder = commands.add_parser("bumps", help="look for speed bumps and compare them with your labels")
    finder.add_argument("recordings", nargs="+", metavar="recording", help="a recording in data/; other passes of the same road, direction and"
        " vehicle are found by themselves. Give several to choose the passes yourself")
    commands.add_parser("app", help="review recordings and label places in the browser")
    where = commands.add_parser("where", help="print map links for places along the route")
    where.add_argument("recording", help="Sensor Logger zip or folder")
    where.add_argument("metres", nargs="+", type=float, help="distance from the start of the route, e.g. 8200")
    find = commands.add_parser("find", help="tell how far along the route a place on the map is")
    find.add_argument("recording", help="Sensor Logger zip or folder")
    find.add_argument("places", nargs="+", help='"latitude, longitude" or an openstreetmap.org link, in quotes')
    commands.add_parser("example", help="write synthetic recordings to data/example")
    args = parser.parse_args(argv)
    if args.command in ("split", "score") and not args.length >= 10:
        parser.error("--length must be at least 10; GPS is not precise enough for shorter segments")

    if args.command == "example":
        return _example()
    if args.command == "app":
        return server.run("data")
    try:
        if args.command == "bumps":
            return _bumps(args.recordings)
        if args.command == "where":
            return _where(args.recording, args.metres)
        if args.command == "find":
            return _find(args.recording, args.places)
        return {"split": _split, "score": _score}[args.command](args.recordings, args.length)
    except recording.RecordingError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def _example():
    passes = [("car/pass1", 40), ("car/pass2", 42), ("car/pass3", 25), ("bicycle/pass1", 16)]
    for seed, (name, speed) in enumerate(passes):
        synthetic.write_recording(f"data/example/{name}", speed_kmh=speed, seed=seed, roughness=_bumpy)
        print(f"data/example/{name}")
    return 0


def _bumps(paths):
    recordings = [recording.load(path) for path in paths]
    route = Route(recordings[0])
    try:
        source = Path(paths[0]).resolve().relative_to(Path("data").resolve()).as_posix()
    except ValueError:
        raise recording.RecordingError(f"{paths[0]}: the recording must be inside data") from None
    if len(paths) == 1:
        library = Library("data")
        recordings += [library.load(name) for name in library.passes(source)[1:]]
    finder = bumps.Finder(route, recordings)
    labels = Store(Path("data") / "labels.json").on_route(route, source)
    points = bumps.points(labels)
    known = bumps.merge(points["bump"])
    others = [m for kind in ("bump", "pothole", "surface change") for m in points[kind]]
    print(f"Route: {route.length:.0f} m, {len(recordings)} passes, {len(known)} labelled bumps")
    for number, item in enumerate(recordings, 1):
        when = "unknown time" if math.isnan(item.epoch) else f"{datetime.fromtimestamp(item.epoch):%Y-%m-%d %H:%M}"
        print(f"Pass {number} ({item.vehicle}): {when}, {route.share(item) * 100:.0f}% of the route")
    if known:
        for count in (len(known), 2 * len(known), 3 * len(known)):
            spots = finder.best(count)
            chance = bumps.by_chance(known, count, route.length)
            useful = sum(any(abs(s.metre - m) <= bumps.MATCH_M for m in others) for s in spots)
            print(
                f"Best {count} spots: {bumps.found(known, spots)} of {len(known)} bumps found"
                f" (by chance {chance:.1f}); {useful} spots have some label"
            )

    def show(spot, name):
        each = " ".join(f"{c:.1f}" for c in spot.each)
        print(
            f"{spot.metre:7.0f}  {spot.contrast:8.1f}  {each:>12}  {spot.peak:5.1f}  {spot.speed_kmh:4.0f}"
            f"  {spot.slowing:7.2f}  {spot.tilt_deg:5.1f}  {name}"
        )

    head = "  metre  contrast   each pass   peak  km/h  slowing   tilt  "
    print("\nBest spots\n" + head + "label within 20 m")
    for spot in finder.best(max(30, 2 * len(known))):
        show(spot, bumps.nearest(labels, spot.metre) or "-")
    print("\nYour labels\n" + head + "label")
    for metre, kind in sorted((m, kind) for kind in points for m in points[kind]):
        show(finder.spot(metre), kind)
    return 0


def _where(path, metres):
    route = Route(recording.load(path))
    print("These links contain real coordinates; do not share the ones near your home.")
    for metre in metres:
        if not 0 <= metre <= route.length:
            print(f"{metre:.0f} m: outside the route (0-{route.length:.0f} m)")
            continue
        lat, lon = route.coordinates(metre)
        print(f"{metre:.0f} m: https://www.openstreetmap.org/?mlat={lat:.5f}&mlon={lon:.5f}#map=18/{lat:.5f}/{lon:.5f}")
    return 0


def _find(path, places):
    points = []
    for number, place in enumerate(places, 1):
        match = re.search(r"#map=[\d.]+/(-?[\d.]+)/(-?[\d.]+)", place) or re.fullmatch(
            r"\s*(-?\d+\.\d+)\s*[,\s]\s*(-?\d+\.\d+)\s*", place
        )
        if not match:
            print(f'Error: place {number} is not "latitude, longitude" or an openstreetmap.org link', file=sys.stderr)
            return 1
        points.append((float(match[1]), float(match[2])))
    route = Route(recording.load(path))
    # Koordinat yazılmaz; bu çıktı rahatça paylaşılabilsin.
    for number, point in enumerate(points, 1):
        found = route.nearest(*point)
        text = ", ".join(f"{metre:.0f} m ({offset:.0f} m off the line)" for metre, offset in found)
        print(f"Place {number}: {text or 'not on the route'}")
    return 0


def _tilt(score):
    if score.turning:
        return "turn"
    return "-" if math.isnan(score.tilt_deg) else f"{score.tilt_deg:.1f}°"


def _bumpy(s):
    """Yapay yol: 1000-1500 metre arası bozuk."""
    return 0.5 + 1.0 * ((s >= 1000) & (s < 1500))


def _load(paths, length):
    """Kayıtları ve ilk kayıttan çıkan referans rotayı verir."""
    recordings = [recording.load(path) for path in paths]
    route = Route(recordings[0], length)
    print(f"Route: {route.length:.0f} m (from pass 1)")
    return recordings, route


# Dosya adında sokak adı olabildiği için çıktılarda yalnızca sıra numarası yazar.


def _split(paths, length):
    recordings, route = _load(paths, length)
    for number, item in enumerate(recordings, 1):
        segments = route.split(item)
        covered = sum(s.coverage * (s.end_m - s.start_m) for s in segments) / route.length
        print(f"\nPass {number} ({item.vehicle}): {covered * 100:.0f}% of the route measured")
        if covered < 0.5:
            print("  Warning: poor match. It may cover part of the route, another road, or the opposite direction.")
        if not segments:
            continue
        print("  segment     metres  time(s)  speed(km/h)  samples  coverage")
        for s in segments:
            print(
                f"  {s.index + 1:7d}  {s.start_m:4.0f}-{s.end_m:<5.0f}  {s.seconds:6.1f}"
                f"  {s.speed_kmh:11.1f}  {len(s.samples):7d}  {s.coverage * 100:7.0f}%"
            )
    return 0


def _score(paths, length):
    recordings, route = _load(paths, length)
    results = []
    for number, item in enumerate(recordings, 1):
        results.append(roughness.scores(route, item))
        note = f"{len(results[-1])} segments scored"
        if item.gyro is None:
            note += "; no Gyroscope, so moments when the phone moved could not be removed"
        else:
            note += f"; phone moved {roughness.handled(item).mean() * 100:.1f}% of the time"
        seconds, shake = roughness.stopped(route, item)
        if seconds >= 5:
            note += f"; shaking while stopped {shake:.2f} m/s² ({seconds:.0f} s)"
        print(f"Pass {number} ({item.vehicle}): {note}")
    if len({item.vehicle for item in recordings}) > 1:
        print("Warning: vehicle types differ; scores of these passes cannot be compared with each other.")
    for (i, a), (j, b) in itertools.combinations(enumerate(recordings), 2):
        found = roughness.consistency(results[i], results[j]) if a.vehicle == b.vehicle else None
        if found:
            count, rank, ratio = found
            print(
                f"Consistency of passes {i + 1} and {j + 1}: rank correlation {rank:.2f} over {count} segments"
                f" (1 = same order, 0 = unrelated); pass {j + 1} scores are {ratio:.2f}x pass {i + 1}"
            )

    print("\nScore (speed in km/h, tilt in degrees); higher is rougher, - means not measured, turn means a sharp turn hides the tilt")
    print("segment     metres" + "".join(f"  {f'pass {n}':>16}" for n in range(1, len(results) + 1)))
    for k in sorted(set().union(*results)):
        start = k * length
        end = min(start + length, route.length)
        cells = (f"{r[k].value:.2f} ({r[k].speed_kmh:.0f}, {_tilt(r[k])})" if k in r else "-" for r in results)
        print(f"{k + 1:7d}  {start:4.0f}-{end:<5.0f}" + "".join(f"  {cell:>16}" for cell in cells))
    return 0


if __name__ == "__main__":
    # Windows'ta çıktı dosyaya yönlendirilince dosya adlarındaki Türkçe harfler bozulmasın.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
