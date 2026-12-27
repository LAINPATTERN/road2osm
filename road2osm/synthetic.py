# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only

"""Gerçek kayıt olmadan denemek için yapay kayıt üretir.

Rota Atlas Okyanusu'nun ortasındadır; hiçbir gerçek yolu göstermez.
"""

import csv
from pathlib import Path

import numpy as np

from .roughness import SPEED_EXPONENT
from .route import EARTH_RADIUS_M

LAT0, LON0 = 40.0, -40.0
START_NS = 1_700_000_000_000_000_000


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
    acc_hz=63,
    roughness=None,
    handled_at=None,
    tilt=None,
    turn=None,
    slow=None,
    brake=None,
):
    """Sensor Logger biçiminde Location, Accelerometer, Gravity ve Gyroscope dosyalarını yazar.

    stop: (kaçıncı metrede, kaç saniye) durulacağı ya da None.
    path: s metreyi x, y'ye çeviren işlev; verilmezse kıvrımlı yol kullanılır.
    roughness: s metredeki pürüzü (30 km/sa hızda dikey RMS ivme) veren işlev.
    handled_at: telefonun elle çevrildiği an (saniye) ya da None.
    tilt: s metrede arabanın burnunun açısını (derece) veren işlev.
    slow: (başlangıç, bitiş, km/sa) yavaş geçilen yer ya da None; stop ile birlikte kullanılmaz.
    brake: durağa yaklaşırken ve kalkarken ivme (m/s²); None ise araba bir anda durur.
    turn: s metrede arabanın yönünü (derece) veren işlev; yalnızca jiroskobu etkiler.
    Sarsıntı, puanın varsaydığı gibi hızla artan gürültüdür; gerçek bir süspansiyon benzetimi değildir.
    """
    rng = np.random.default_rng(seed)
    path = path or (lambda s: road_xy(s, length))
    speed = speed_kmh / 3.6
    times, places = [0.0, length / speed], [0.0, length]
    if stop:
        where, wait = stop
        times = [0.0, where / speed, where / speed + wait, length / speed + wait]
        places = [0.0, where, where, length]

        if brake:
            t = np.linspace(0, speed / brake, 60)  # duruştan tam hıza
            ramp = brake * t**2 / 2
            begin = (where - ramp[-1]) / speed
            leave = begin + 2 * t[-1] + wait
            times = [0.0, *(begin + t), *(begin + t[-1] + wait + t), leave + (length - where - ramp[-1]) / speed]
            places = [0.0, *(where - ramp[::-1]), *(where + ramp), length]
    if slow:
        first, last, crawl = slow
        places = [0.0, first, last, length]
        times = np.cumsum([0.0, first / speed, (last - first) / (crawl / 3.6), (length - last) / speed]).tolist()

    gps_t = np.arange(0, times[-1], 1.0)
    xy = path(np.interp(gps_t, times, places)) + rng.normal(0, noise_m, (len(gps_t), 2))
    lat = LAT0 + np.degrees(xy[:, 1] / EARTH_RADIUS_M)
    lon = LON0 + np.degrees(xy[:, 0] / (EARTH_RADIUS_M * np.cos(np.radians(LAT0))))
    acc_t = np.arange(0, times[-1], 1 / acc_hz)
    at = np.interp(acc_t, times, places)
    pace = np.gradient(at, acc_t) * 3.6
    moving = pace > 0.4
    level = roughness(at) if roughness else np.full(len(at), 0.5)
    noise = rng.normal(size=(len(acc_t), 3))
    # x, y: fren ve viraj (yatay); z: yolun sarsıntısı (dikey)
    car = noise * [1.0, 1.0, 0.0]
    car[:, 2] = noise[:, 2] * level * (np.maximum(pace, 0) / 30) ** SPEED_EXPONENT * moving
    # Telefon rastgele bir yönde durur.
    phone, _ = np.linalg.qr(rng.normal(size=(3, 3)))
    acc = car @ phone
    gravity = np.tile(np.array([0, 0, 9.81]) @ phone, (len(acc_t), 1))
    turning = np.zeros((len(acc_t), 3))
    if tilt:
        turning[:, 1] = np.gradient(np.radians(tilt(at)), acc_t)
    if turn:
        turning[:, 2] = np.gradient(np.radians(turn(at)), acc_t)
    gyro = turning @ phone + rng.normal(0, 0.01, (len(acc_t), 3))
    if handled_at is not None:
        touched = np.abs(acc_t - handled_at) < 1
        acc[touched] *= 20
        gyro[touched, 0] += 3

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    start_ns = START_NS + seed * 86_400 * 10**9  # her kayıt başka bir günde
    _write(
        folder / "Location.csv",
        start_ns,
        ("horizontalAccuracy", "longitude", "latitude"),
        gps_t,
        np.column_stack([np.full(len(gps_t), 5.0), lon, lat]),
    )
    for name, values in (("Accelerometer", acc), ("Gravity", gravity), ("Gyroscope", gyro)):
        _write(folder / f"{name}.csv", start_ns, ("z", "y", "x"), acc_t, values[:, ::-1])


def _write(file, start_ns, columns, t, values):
    with open(file, "w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(("time", "seconds_elapsed", *columns))
        for seconds, row in zip(t.tolist(), values.tolist()):
            writer.writerow((start_ns + round(seconds * 1e9), seconds, *row))
