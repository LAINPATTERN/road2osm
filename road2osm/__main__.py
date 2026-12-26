# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only

"""Komut satırı: python -m road2osm --help"""

import argparse
import sys

from . import recording, synthetic
from .route import Route


def main(argv=None):
    parser = argparse.ArgumentParser(prog="road2osm")
    commands = parser.add_subparsers(dest="command", required=True)
    split = commands.add_parser("parcala", help="kayıtları 100 metrelik parçalara böl")
    split.add_argument("kayitlar", nargs="+", help="Sensor Logger zip'i ya da klasörü; ilki referans rota olur")
    commands.add_parser("ornek", help="data/ornek içine yapay kayıtlar yaz")
    args = parser.parse_args(argv)

    if args.command == "ornek":
        return _example()
    try:
        return _split(args.kayitlar)
    except recording.RecordingError as error:
        print(f"Hata: {error}", file=sys.stderr)
        return 1


def _example():
    passes = [("araba/gecis1", 40), ("araba/gecis2", 42), ("araba/gecis3", 25), ("bisiklet/gecis1", 16)]
    for seed, (name, speed) in enumerate(passes):
        synthetic.write_recording(f"data/ornek/{name}", speed_kmh=speed, seed=seed)
        print(f"data/ornek/{name}")
    return 0


def _split(paths):
    recordings = [recording.load(path) for path in paths]
    route = Route(recordings[0])
    print(f"Rota: {route.length:.0f} m (referans: {recordings[0].vehicle}/{recordings[0].name})")
    for item in recordings:
        segments = route.split(item)
        covered = sum(s.coverage * (s.end_m - s.start_m) for s in segments) / route.length
        print(f"\n{item.vehicle}/{item.name}: rotanın %{covered * 100:.0f} kadarı ölçüldü")
        if covered < 0.5:
            print("  Uyarı: az eşleşme. Ters yönde ya da başka bir yolda kaydedilmiş olabilir.")
        if not segments:
            continue
        print("  parça       metre   süre(s)  hız(km/sa)  ölçüm  kapsama")
        for s in segments:
            print(
                f"  {s.index + 1:5d}  {s.start_m:4.0f}-{s.end_m:<5.0f}  {s.seconds:7.1f}"
                f"  {s.speed_kmh:10.1f}  {len(s.samples):5d}  %{s.coverage * 100:.0f}"
            )
    return 0


if __name__ == "__main__":
    # Windows'ta çıktı dosyaya yönlendirilince Türkçe harfler bozulmasın.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
