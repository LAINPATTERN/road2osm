# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only

"""Gerçek kayıt olmadan denemek için yapay kayıt üretir.

Rota Atlas Okyanusu'nun ortasındadır; hiçbir gerçek yolu göstermez.
"""

import csv
from pathlib import Path

import numpy as np

from .route import EARTH_RADIUS_M

LAT0, LON0 = 40.0, -40.0


def road_xy(s, length):
    """Hafif kıvrımlı bir yolda s metredeki nokta (yaklaşık olarak metre başına metre)."""
    grid = np.arange(0, length + 2.0)
    heading = 0.6 * np.sin(grid / 400)
    x = np.concatenate([[0], np.cumsum(np.cos(heading))])
    y = np.concatenate([[0], np.cumsum(np.sin(heading))])
    at = np.arange(len(x))
    return np.column_stack([np.interp(s, at, x), np.interp(s, at, y)])


def write_recording(
    folder,
    *,
    speed_kmh=40.0,
    length=3000.0,
    stop=(1250.0, 20.0),
    noise_m=2.0,
    seed=0,
    path=None,
    acc_hz=100,
):
    """Sensor Logger biçiminde Location.csv ve Accelerometer.csv yazar.

    stop: (kaçıncı metrede, kaç saniye) durulacağı ya da None.
    path: s metreyi x, y'ye çeviren işlev; verilmezse kıvrımlı yol kullanılır.
    Araç hareketi dışında bir şey taklit etmez; ivme değerleri yalnızca gürültüdür.
    """
    rng = np.random.default_rng(seed)
    path = path or (lambda s: road_xy(s, length))
    speed = speed_kmh / 3.6
    times, places = [0.0, length / speed], [0.0, length]
    if stop:
        where, wait = stop
        times = [0.0, where / speed, where / speed + wait, length / speed + wait]
        places = [0.0, where, where, length]

    gps_t = np.arange(0, times[-1], 1.0)
    xy = path(np.interp(gps_t, times, places)) + rng.normal(0, noise_m, (len(gps_t), 2))
    lat = LAT0 + np.degrees(xy[:, 1] / EARTH_RADIUS_M)
    lon = LON0 + np.degrees(xy[:, 0] / (EARTH_RADIUS_M * np.cos(np.radians(LAT0))))
    acc_t = np.arange(0, times[-1], 1 / acc_hz)
    acc = rng.normal(0, 0.5, (len(acc_t), 3))

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    _write(
        folder / "Location.csv",
        ("horizontalAccuracy", "longitude", "latitude"),
        gps_t,
        np.column_stack([np.full(len(gps_t), 5.0), lon, lat]),
    )
    _write(folder / "Accelerometer.csv", ("z", "y", "x"), acc_t, acc)


def _write(file, columns, t, values):
    start_ns = 1_700_000_000_000_000_000
    with open(file, "w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(("time", "seconds_elapsed", *columns))
        for seconds, row in zip(t.tolist(), values.tolist()):
            writer.writerow((start_ns + round(seconds * 1e9), seconds, *row))
