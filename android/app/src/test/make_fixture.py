# road2osm - Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
"""ScoreTest dosyalarını üretir: yapay bir kayıt ve bilgisayarın ona verdiği puanlar.

Puan hesabı değişince depo kökünde çalıştır: python android/app/src/test/make_fixture.py
"""

import csv
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[4]))
from road2osm.recording import load  # noqa: E402
from road2osm.roughness import scores  # noqa: E402
from road2osm.route import Route  # noqa: E402
from road2osm.synthetic import write_recording  # noqa: E402

resources = Path(__file__).parent / "resources"
with tempfile.TemporaryDirectory() as temporary:
    folder = Path(temporary) / "car/synthetic"
    write_recording(
        folder,
        length=900,
        speed_kmh=36,
        stop=(410.0, 12.0),
        brake=2.0,
        acc_hz=50,
        seed=4,
        roughness=lambda s: 0.3 + 1.2 * ((s > 300) & (s < 500)) + 6.0 * (np.abs(s - 700) < 1.5),
        tilt=lambda s: np.where((s > 150) & (s < 300), 1.5 * np.sin(s), 0.0),
        turn=lambda s: 100 * np.clip((s - 600) / 15, 0, 1),
        handled_at=20.0,
    )
    for file in folder.glob("*.csv"):  # daha küçük dosya için yuvarla
        rows = list(csv.reader(file.open(encoding="utf-8")))
        digits = 7 if file.name == "Location.csv" else 4
        rows[1:] = [[r[0], *(f"{float(v):.{digits}f}" for v in r[1:])] for r in rows[1:]]
        with file.open("w", newline="", encoding="utf-8") as out:
            csv.writer(out, lineterminator="\n").writerows(rows)
    recording = load(folder)
    lines = [f"{Route(recording).length:.4f}"]
    for size in (25, 100):
        for s in scores(Route(recording, size), recording).values():
            lines.append(f"{size} {s.index} {s.value:.5f} {s.speed_kmh:.4f} {s.tilt_deg:.4f} {int(s.turning)}")
    (resources / "expected.txt").write_text("\n".join(lines) + "\n")
    with zipfile.ZipFile(resources / "synthetic.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(folder.glob("*.csv")):
            archive.write(file, file.name)
