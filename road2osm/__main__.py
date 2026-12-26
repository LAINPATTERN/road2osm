# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only

"""Komut satırı: python -m road2osm --help"""

import argparse
import sys

from . import recording, roughness, synthetic
from .route import SEGMENT_M, Route


def main(argv=None):
    parser = argparse.ArgumentParser(prog="road2osm")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("split", "split recordings into 100 m segments"),
        ("score", "give each segment a speed-corrected roughness score"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument(
            "recordings", nargs="+", help="Sensor Logger zip or folder; the first one is the reference route"
        )
    commands.add_parser("example", help="write synthetic recordings to data/example")
    args = parser.parse_args(argv)

    if args.command == "example":
        return _example()
    try:
        return {"split": _split, "score": _score}[args.command](args.recordings)
    except recording.RecordingError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def _example():
    passes = [("car/pass1", 40), ("car/pass2", 42), ("car/pass3", 25), ("bicycle/pass1", 16)]
    for seed, (name, speed) in enumerate(passes):
        synthetic.write_recording(f"data/example/{name}", speed_kmh=speed, seed=seed, roughness=_bumpy)
        print(f"data/example/{name}")
    return 0


def _bumpy(s):
    """Yapay yol: 1000-1500 metre arası bozuk."""
    return 0.5 + 1.0 * ((s >= 1000) & (s < 1500))


def _load(paths):
    """Kayıtları ve ilk kayıttan çıkan referans rotayı verir."""
    recordings = [recording.load(path) for path in paths]
    route = Route(recordings[0])
    print(f"Route: {route.length:.0f} m (from pass 1)")
    return recordings, route


# Dosya adında sokak adı olabildiği için çıktılarda yalnızca sıra numarası yazar.


def _split(paths):
    recordings, route = _load(paths)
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


def _score(paths):
    recordings, route = _load(paths)
    results = []
    for number, item in enumerate(recordings, 1):
        results.append(roughness.scores(route, item))
        note = f"{len(results[-1])} segments scored"
        if item.gyro is None:
            note += "; no Gyroscope, so moments when the phone moved could not be removed"
        else:
            note += f"; phone moved {roughness.handled(item).mean() * 100:.1f}% of the time"
        print(f"Pass {number} ({item.vehicle}): {note}")
    if len({item.vehicle for item in recordings}) > 1:
        print("Warning: vehicle types differ; scores of these passes cannot be compared with each other.")

    print("\nScore (speed in km/h); higher is rougher, - means not measured")
    print("segment     metres" + "".join(f"  {f'pass {n}':>11}" for n in range(1, len(results) + 1)))
    for k in sorted(set().union(*results)):
        start = k * SEGMENT_M
        end = min(start + SEGMENT_M, route.length)
        cells = (f"{r[k].value:.2f} ({r[k].speed_kmh:.0f})" if k in r else "-" for r in results)
        print(f"{k + 1:7d}  {start:4.0f}-{end:<5.0f}" + "".join(f"  {cell:>11}" for cell in cells))
    return 0


if __name__ == "__main__":
    # Windows'ta çıktı dosyaya yönlendirilince dosya adlarındaki Türkçe harfler bozulmasın.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
