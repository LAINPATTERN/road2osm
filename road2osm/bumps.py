# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
"""Kasis adaylarını bulur ve etiketlerle karşılaştırıp ne kadar iyi bulduğunu ölçer.

Mutlak sarsıntıya değil, çevresinden belirgin ayrılan ve bütün geçişlerde tekrarlanan
kısa darbelere bakar. Bozuk yolda her yer sarsılır; kasis ise çevresinden ayrılır.
Kasisten yavaş geçilince darbe küçülür; bu yüzden darbeler önce, puanda kullanılan
kuralla, aynı hızda geçilmiş gibi düzeltilir.
"""

from dataclasses import dataclass

import numpy as np

from . import roughness
from .recording import RecordingError
from .review import peaks

ALIGN_M = 10  # geçişler arasında GPS farkı için pay
NEAR_M, FAR_M = 15, 60  # çevre: darbeden bu uzaklıklar arasındaki yol
SLOWEST_KMH = 5.0  # daha yavaşta düzeltme motor titreşimini büyütür
SPACING_M = 20  # iki aday arasındaki en az mesafe
MATCH_M = 20  # aday ile etiket bu kadar yakınsa aynı yer sayılır
POINTS = ("bump", "pothole", "surface change", "unsure")


@dataclass
class Spot:
    metre: float
    contrast: float  # çevresine göre, hıza göre düzeltilmiş; geçişlerin geometrik ortalaması
    each: list  # her geçişin kontrastı
    peak: float  # m/s², düzeltilmemiş; geçişlerin geometrik ortalaması
    speed_kmh: float
    slowing: float  # oradaki hız / çevredeki en yüksek hız
    tilt_deg: float


class Finder:
    def __init__(self, route, recordings):
        self.route = route
        size = int(np.ceil(route.length))
        self._peaks, self._contrasts, self._speeds, self._tilts = [], [], [], []
        for item in recordings:
            shake = peaks(route, item)
            if np.isfinite(shake).mean() < 0.5:
                raise RecordingError(f"{item.name}: covers less than half of the route in this direction")
            at, speed = roughness.speeds(route, item)
            self._speeds.append(_per_metre(at, speed, size))
            self._peaks.append(_widest(shake, ALIGN_M))
            even = shake * (roughness.REFERENCE_KMH / _filled(self._speeds[-1])) ** roughness.SPEED_EXPONENT
            self._contrasts.append(_widest(even, ALIGN_M) / _surroundings(even))
            lean = np.full(size, np.nan)
            if item.gyro is not None:
                usable = (speed >= roughness.MIN_SPEED_KMH) & ~roughness.handled(item)
                grid, value = roughness.tilt(item, at, usable)
                lean = _per_metre(grid, value, size)
            self._tilts.append(lean)
        with np.errstate(divide="ignore", invalid="ignore"):
            # Bir geçişte ölçülmeyen yer aday olmaz.
            self.contrast = np.exp(np.mean(np.log(self._contrasts), axis=0))

    def spot(self, metre):
        """Verilen yerdeki ölçümler."""
        k = int(np.clip(metre, 0, len(self.contrast) - 1))
        here, around = slice(max(0, k - 5), k + 6), slice(max(0, k - FAR_M), k + FAR_M + 1)
        speeds = [_quiet(np.nanmin, s[here]) for s in self._speeds]
        tops = [_quiet(np.nanmax, s[around]) for s in self._speeds]
        return Spot(
            metre=float(metre),
            contrast=float(self.contrast[k]),
            each=[float(c[k]) for c in self._contrasts],
            peak=float(np.exp(np.mean(np.log([p[k] for p in self._peaks])))),
            speed_kmh=float(np.mean(speeds)),
            slowing=float(np.mean(np.divide(speeds, tops))),
            tilt_deg=float(np.mean([_quiet(np.nanmax, t[here]) for t in self._tilts])),
        )

    def best(self, count):
        """En belirgin `count` aday, en güçlüden zayıfa."""
        left = np.where(np.isfinite(self.contrast), self.contrast, -np.inf)
        found = []
        while len(found) < count and np.isfinite(left.max()):
            # Pencere yüzünden tepe düz çıkar; ortasını al.
            k = int(np.argmax(left))
            flat = k
            while flat + 1 < len(left) and left[flat + 1] >= left[k] * 0.98 and flat - k < 2 * ALIGN_M:
                flat += 1
            middle = (k + flat) // 2
            found.append(self.spot(middle + 0.5))
            left[max(0, middle - SPACING_M) : middle + SPACING_M + 1] = -np.inf
        return found


def merge(metres):
    """Aynı yere konmuş etiketleri tek yer sayar."""
    groups = []
    for metre in sorted(metres):
        if groups and metre - groups[-1][-1] <= MATCH_M:
            groups[-1].append(metre)
        else:
            groups.append([metre])
    return [float(np.mean(group)) for group in groups]


def found(places, spots):
    """places içinden, yakınında aday olanların sayısı. Bir aday tek yere sayılır."""
    free = [spot.metre for spot in spots]
    total = 0
    for place in places:
        near = min(free, key=lambda metre: abs(metre - place), default=None)
        if near is not None and abs(near - place) <= MATCH_M:
            free.remove(near)
            total += 1
    return total


def by_chance(places, count, length, tries=300):
    """Adaylar yola rastgele dağıtılsaydı ortalama kaç yer bulunurdu."""
    rng = np.random.default_rng(0)
    results = []
    for _ in range(tries):
        spots = [Spot(m, 0, [], 0, 0, 0, 0) for m in rng.uniform(0, length, count)]
        results.append(found(places, spots))
    return float(np.mean(results))


def _quiet(function, values):
    return float(function(values)) if np.isfinite(values).any() else float("nan")


def _filled(speed):
    """Ölçüm düşmeyen metreleri komşularından doldurur ve çok yavaşı sınırlar."""
    known = np.flatnonzero(np.isfinite(speed))
    return np.maximum(np.interp(np.arange(len(speed)), known, speed[known]), SLOWEST_KMH)


def _windows(values, before, after):
    padded = np.concatenate([np.full(before, np.nan), values, np.full(after, np.nan)])
    return np.lib.stride_tricks.sliding_window_view(padded, before + after + 1)


def _widest(values, reach):
    filled = np.where(np.isfinite(values), values, -np.inf)
    result = np.nanmax(np.nan_to_num(_windows(filled, reach, reach), nan=-np.inf), axis=1)
    return np.where(np.isfinite(result) & (result > 0), result, np.nan)


def _surroundings(values):
    windows = np.ma.masked_invalid(_windows(values, FAR_M, FAR_M))
    windows = np.ma.array(windows)
    windows[:, FAR_M - NEAR_M : FAR_M + NEAR_M + 1] = np.ma.masked
    result = np.ma.median(windows, axis=1).filled(np.nan)
    enough = windows.count(axis=1) >= FAR_M - NEAR_M
    return np.where(enough & (result > 0), result, np.nan)


def _per_metre(at, values, size):
    """Ölçümlerin metre başına ortalaması; ölçüm düşmeyen metre NaN."""
    known = np.isfinite(at) & np.isfinite(values)
    index = np.clip(at[known].astype(int), 0, size - 1)
    count = np.bincount(index, minlength=size)
    total = np.bincount(index, weights=values[known], minlength=size)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(count > 0, total / count, np.nan)
