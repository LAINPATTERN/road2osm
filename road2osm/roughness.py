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
# Bundan yavaşı duruş sayılır. Düşük tutulur: çok bozuk yerden yürüme hızında geçilir,
# o ölçümler atılırsa en kötü yerler puana girmez.
MIN_SPEED_KMH = 2.0
MIN_COMMON = 10  # tutarlılık için iki geçişte ortak parça sayısı en az bu olmalı
SPEED_WINDOW_S = 5.0
TILT_WINDOW_M = 20.0  # bundan uzun eğimler yokuştur, yol bozukluğu değil
TILT_STEP_M = 0.25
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
    tilt_deg: float  # burnun ve yanların inip kalkması (RMS, derece); jiroskop yoksa NaN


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


def tilt(recording, at, usable):
    """Arabanın burnunun ve yanlarının inip kalkması: rota üzerinde yer (m) ve açı (derece).

    Çukurdan yavaş geçen araba az sarsılır ama yine eğilir; açı hıza pek bağlı değildir.
    Dönme hızının yatay kısmı toplanıp açı bulunur, sonra 20 metrelik ortalama çıkarılır.
    Dikey eksendeki dönme (viraj) sayılmaz. Fren ve virajda gövdenin yatması ise sayılır.
    """
    t = recording.acc_t
    up = recording.gravity / np.linalg.norm(recording.gravity, axis=1)[:, None]
    rate = recording.gyro - (recording.gyro * up).sum(axis=1)[:, None] * up
    # Dururken sensör kayması birikmesin.
    rate = np.where(usable[:, None], rate, 0.0)
    angle = np.degrees(np.cumsum(rate * np.gradient(t)[:, None], axis=0))
    place, first = np.unique(at[usable], return_index=True)
    grid = np.arange(place[0], place[-1], TILT_STEP_M)
    along = np.column_stack([np.interp(grid, place, column[usable][first]) for column in angle.T])
    width = round(TILT_WINDOW_M / TILT_STEP_M) + 1
    if len(grid) < width:
        return grid, np.full(len(grid), np.nan)
    weight = np.convolve(np.ones(len(grid)), np.ones(width), mode="same")
    mean = np.column_stack([np.convolve(c, np.ones(width), mode="same") / weight for c in along.T])
    return grid, np.linalg.norm(along - mean, axis=1)


def _speed_kmh(route, recording):
    """Her ivme ölçümünde rota üzerindeki yer (metre) ve hız; bilinmiyorsa NaN."""
    t = recording.acc_t
    at = route.positions(recording)
    half = SPEED_WINDOW_S / 2
    known = np.isfinite(at)
    if not known.any():
        return at, np.full(len(t), np.nan)
    early = np.clip(t - half, t[known][0], t[known][-1])
    late = np.clip(t + half, t[known][0], t[known][-1])
    ahead = np.interp(late, t[known], at[known]) - np.interp(early, t[known], at[known])
    speed = ahead / np.maximum(late - early, 1e-9)
    return at, np.where(known, speed * 3.6, np.nan)


def stopped(route, recording):
    """Yolda dururken (ışık vb.) geçen süre (saniye) ve o sıradaki sarsıntı (RMS, m/s²).

    Dururken yol sarsmaz; kalan titreşim motordan ve sensördendir. Puanlar buna
    yakınsa yolu değil motoru ölçüyoruz demektir.
    """
    _, speed = _speed_kmh(route, recording)
    still = (speed < MIN_SPEED_KMH / 2) & ~handled(recording)
    seconds = float(still.sum() * np.median(np.diff(recording.acc_t)))
    if not still.any():
        return 0.0, float("nan")
    return seconds, float(np.sqrt(np.mean(band_pass(recording.acc_t, vertical(recording))[still] ** 2)))


def consistency(first, second):
    """İki geçişin ortak parçalarında (sayı, sıra korelasyonu, ortanca puan oranı).

    Sıra korelasyonu 1 ise iki geçiş parçaları aynı sıraya diziyor, 0 ise ilişki yok.
    Ortak parça azsa None verir.
    """
    common = sorted(first.keys() & second.keys())
    if len(common) < MIN_COMMON:
        return None
    a = np.array([first[k].value for k in common])
    b = np.array([second[k].value for k in common])
    ranks = [np.argsort(np.argsort(values)) for values in (a, b)]
    return len(common), float(np.corrcoef(*ranks)[0, 1]), float(np.median(b / a))


def scores(route, recording):
    """Parça sırasından puana sözlük; güvenilir ölçülemeyen parçalar olmaz."""
    t = recording.acc_t
    at, speed = _speed_kmh(route, recording)
    usable = (speed >= MIN_SPEED_KMH) & ~handled(recording)
    shake = band_pass(t, vertical(recording))
    grid, lean = np.empty(0), np.empty(0)
    if recording.gyro is not None and usable.sum() > 1:
        grid, lean = tilt(recording, at, usable)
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
        here = lean[(grid >= segment.start_m) & (grid < segment.end_m)]
        tilt_deg = float(np.sqrt(np.mean(here**2))) if len(here) else float("nan")
        result[segment.index] = Score(segment.index, value, raw, speed_kmh, tilt_deg)
    return result


def _window_mean(t, values, seconds):
    step = float(np.median(np.diff(t)))
    width = max(1, round(seconds / step))
    kernel = np.ones(width) / width
    return np.column_stack([np.convolve(column, kernel, mode="same") for column in values.T])
