# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
"""Her parçaya hıza göre düzeltilmiş bir sarsıntı puanı verir.

Puan, dikey ivmenin 1-20 Hz arasındaki etkin (RMS) değeridir (m/s²), 30 km/sa
hızda geçilmiş gibi düzeltilmiş hali. Büyük puan daha çok sarsıntı demektir.

Hız düzeltmesi: pürüzlü bir yolda RMS ivme kabaca hızın kareköküyle artar
(ISO 8608 yol modeli). Bu bir başlangıç varsayımıdır; aynı yerden farklı hızla
geçilmiş kayıtlar birikince onlarla sınanmalıdır. Tekil çukurlar bu kurala tam
uymaz: çok yavaş geçilince puan olduğundan düşük çıkabilir.
"""

from dataclasses import dataclass

import numpy as np

from .recording import RecordingError

REFERENCE_KMH = 30.0
SPEED_EXPONENT = 0.5
BAND_HZ = (1.0, 20.0)  # altı yokuş ve fren, üstü motor titreşimi
MIN_SPEED_KMH = 5.0  # bundan yavaşken yapılan ölçümler sayılmaz (duruş, ışık)
SPEED_WINDOW_S = 5.0
MIN_COVERAGE = 0.5  # parçanın en az yarısı ölçülmüş olmalı
HANDLED_RAD_S = 1.5  # araba dönüşünden hızlı dönme: telefon oynamıştır
HANDLED_WINDOW_S = 0.5
HANDLED_MARGIN_S = 1.0


@dataclass
class Score:
    index: int
    value: float  # düzeltilmiş puan
    raw: float  # düzeltilmemiş RMS, m/s²
    speed_kmh: float


def vertical(recording):
    """Dikey ivme. Telefon nasıl durursa dursun "aşağı" yönü yerçekiminden bulunur."""
    if recording.gravity is None:
        raise RecordingError(f"{recording.name}: Gravity.csv is missing; scoring needs the Gravity sensor enabled")
    size = np.linalg.norm(recording.gravity, axis=1)
    if size.min() < 1:
        raise RecordingError(f"{recording.name}: Gravity.csv has invalid values")
    return (recording.acc * recording.gravity).sum(axis=1) / size


def band_pass(t, values):
    """Yalnızca BAND_HZ aralığını bırakır."""
    step = float(np.median(np.diff(t)))
    grid = np.arange(t[0], t[-1] + step, step)
    spectrum = np.fft.rfft(np.interp(grid, t, values))
    frequency = np.fft.rfftfreq(len(grid), step)
    spectrum[(frequency < BAND_HZ[0]) | (frequency > BAND_HZ[1])] = 0
    return np.interp(t, grid, np.fft.irfft(spectrum, len(grid)))


def handled(recording):
    """Telefonun elle oynatıldığı ya da devrildiği anlar."""
    t = recording.acc_t
    if recording.gyro is None:
        return np.zeros(len(t), dtype=bool)
    turning = np.linalg.norm(_window_mean(t, recording.gyro, HANDLED_WINDOW_S), axis=1)
    times = t[turning > HANDLED_RAD_S]
    if len(times) == 0:
        return np.zeros(len(t), dtype=bool)
    after = np.searchsorted(times, t)
    nearest = np.minimum(
        np.abs(t - times[np.clip(after, 0, len(times) - 1)]),
        np.abs(t - times[np.clip(after - 1, 0, len(times) - 1)]),
    )
    return nearest <= HANDLED_MARGIN_S


def scores(route, recording):
    """Parça sırasından puana sözlük; güvenilir ölçülemeyen parçalar olmaz."""
    t = recording.acc_t
    at = route.positions(recording)
    half = SPEED_WINDOW_S / 2
    known = np.isfinite(at)
    if not known.any():
        return {}
    early = np.clip(t - half, t[known][0], t[known][-1])
    late = np.clip(t + half, t[known][0], t[known][-1])
    ahead = np.interp(late, t[known], at[known]) - np.interp(early, t[known], at[known])
    speed = ahead / np.maximum(late - early, 1e-9)

    usable = known & (speed * 3.6 >= MIN_SPEED_KMH) & ~handled(recording)
    shake = band_pass(t, vertical(recording))
    result = {}
    for segment in route.split(recording):
        samples = segment.samples[usable[segment.samples]]
        if len(samples) < 2:
            continue
        steps = np.diff(samples) == 1
        seconds = float(np.diff(t[samples])[steps].sum())
        metres = float(np.diff(at[samples])[steps].sum())
        if seconds <= 0 or metres < MIN_COVERAGE * (segment.end_m - segment.start_m):
            continue
        raw = float(np.sqrt(np.mean(shake[samples] ** 2)))
        speed_kmh = metres / seconds * 3.6
        value = raw * (REFERENCE_KMH / speed_kmh) ** SPEED_EXPONENT
        result[segment.index] = Score(segment.index, value, raw, speed_kmh)
    return result


def _window_mean(t, values, seconds):
    step = float(np.median(np.diff(t)))
    width = max(1, round(seconds / step))
    kernel = np.ones(width) / width
    return np.column_stack([np.convolve(column, kernel, mode="same") for column in values.T])
