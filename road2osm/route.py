# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only

"""Yolu eşit parçalara (varsayılan 100 metre) böler.

Parçalar her geçişte yolun aynı yerine denk gelmeli. Bu yüzden her kaydın kendi
kat ettiği mesafe değil, tek bir referans geçişin çizgisi kullanılır: öteki
geçişlerin GPS noktaları bu çizginin üstüne izdüşürülür.
"""

from dataclasses import dataclass

import numpy as np

from .recording import RecordingError

SEGMENT_M = 100.0
MAX_ACCURACY_M = 20.0  # bundan kötü GPS noktaları kullanılmaz
ROUTE_SPACING_M = 20.0  # referans çizgide noktalar arası en az mesafe
MAX_OFFSET_M = 30.0  # rotadan bundan uzak noktalar rota dışı sayılır
MAX_SPEED_MS = 40.0  # iki nokta arasında aranacak en uzun ilerleme için
BACKTRACK_M = 20.0  # GPS oynaması için geriye doğru arama payı
SAME_ROAD = 0.5  # rotanın en az bu kadarı aynı yönde geçildiyse kayıt o yolun geçişi sayılır
MAX_GAP_S = 5.0  # GPS bundan uzun kesilirse aradaki konum tahmin edilmez
EARTH_RADIUS_M = 6_371_000.0


@dataclass
class Segment:
    index: int  # 0: rotanın ilk parçası
    start_m: float
    end_m: float
    samples: np.ndarray  # bu parçaya düşen ivme ölçümlerinin sıra numaraları
    seconds: float
    coverage: float  # parçanın ne kadarının ölçüldüğü, 0-1
    speed_kmh: float


class Route:
    """Referans geçişin GPS çizgisi."""

    def __init__(self, recording, segment_m=SEGMENT_M):
        self.segment_m = segment_m
        good = recording.accuracy <= MAX_ACCURACY_M
        if good.sum() < 2:
            raise RecordingError(f"{recording.name}: not enough accurate GPS points")
        self._lat0 = recording.lat[good][0]
        self._lon0 = recording.lon[good][0]
        points = self._to_xy(recording.lat[good], recording.lon[good])
        kept = [points[0]]
        for point in points[1:]:
            if np.linalg.norm(point - kept[-1]) >= ROUTE_SPACING_M:
                kept.append(point)
        if len(kept) < 2:
            raise RecordingError(f"{recording.name}: no movement in the recording")
        self.points = np.array(kept)
        steps = np.diff(self.points, axis=0)
        self._lengths = np.linalg.norm(steps, axis=1)
        self._directions = steps / self._lengths[:, None]
        self._starts = np.concatenate([[0.0], np.cumsum(self._lengths)[:-1]])
        self.length = float(self._lengths.sum())

    def _to_xy(self, lat, lon):
        """Enlem/boylamı metreye çevirir; birkaç km'lik rota için düzlem yeterli."""
        x = np.radians(lon - self._lon0) * np.cos(np.radians(self._lat0))
        y = np.radians(lat - self._lat0)
        return np.column_stack([x, y]) * EARTH_RADIUS_M

    def coordinates(self, metre):
        """Rotanın verilen metresindeki enlem ve boylam."""
        k = int(np.clip(np.searchsorted(self._starts, metre, side="right") - 1, 0, len(self._starts) - 1))
        x, y = self.points[k] + (metre - self._starts[k]) * self._directions[k]
        lat = self._lat0 + np.degrees(y / EARTH_RADIUS_M)
        lon = self._lon0 + np.degrees(x / (EARTH_RADIUS_M * np.cos(np.radians(self._lat0))))
        return float(lat), float(lon)

    def nearest(self, lat, lon):
        """Verilen noktanın rotaya en yakın yerleri: (metre, uzaklık) listesi.

        Rota aynı yerden birden çok kez geçiyorsa her geçiş ayrı ayrı döner.
        """
        relative = self._to_xy(np.array([lat]), np.array([lon]))[0] - self.points[:-1]
        along = np.clip((relative * self._directions).sum(axis=1), 0, self._lengths)
        offset = np.linalg.norm(relative - along[:, None] * self._directions, axis=1)
        found = []
        for k in np.argsort(offset):
            metre = float(self._starts[k] + along[k])
            if offset[k] > MAX_OFFSET_M:
                break
            if all(abs(metre - other) > 100 for other, _ in found):
                found.append((metre, float(offset[k])))
        return sorted(found)

    def locate(self, recording):
        """Her GPS noktasının rota üzerindeki yerini (metre) verir; bulunamayan NaN olur.

        Arama son bulunan yerin çevresiyle sınırlıdır. Böylece rota kendini kestiğinde
        ya da başladığı yere döndüğünde yanlış kola atlanmaz.
        """
        located = self._follow(recording)
        if self._covered(recording, located) < SAME_ROAD:
            # Kayıt rotaya önce ters yönde değmiş olabilir: gidiş ve dönüş tek kayıttaysa
            # dönüş rotasının sonundan başlar. İlk yeri yöne bakarak yeniden ara.
            directed = self._follow(recording, self._headings(recording))
            if self._covered(recording, directed) > self._covered(recording, located):
                return directed
        return located

    def share(self, recording):
        """Rotanın ne kadarının bu kayıtta aynı yönde geçildiği, 0-1."""
        good = recording.accuracy <= MAX_ACCURACY_M
        if not good.any():
            return 0.0
        # Uzaktaki yolları çabucak ele; asıl hesap noktaları tek tek gezer.
        track = self._to_xy(recording.lat[good], recording.lon[good])
        near = [np.min(np.hypot(*(track - point).T)) <= 2 * MAX_OFFSET_M for point in self.points]
        if np.mean(near) < 0.1:
            return 0.0
        return self._covered(recording, self.locate(recording))

    def _covered(self, recording, located):
        known = np.isfinite(located)
        steady = np.diff(recording.gps_t[known]) <= MAX_GAP_S
        return min(float(np.diff(located[known])[steady].sum()) / self.length, 1.0)

    def _headings(self, recording):
        """Her GPS noktasında gidilen yön (birim vektör); 20 metre sonraki iyi noktaya göre."""
        points = self._to_xy(recording.lat, recording.lon)
        good = np.flatnonzero(recording.accuracy <= MAX_ACCURACY_M)
        result = np.full(points.shape, np.nan)
        for n, i in enumerate(good):
            for j in good[n + 1 :]:
                step = points[j] - points[i]
                size = np.linalg.norm(step)
                if size >= ROUTE_SPACING_M:
                    result[i] = step / size
                    break
        return result

    def _follow(self, recording, headings=None):
        points = self._to_xy(recording.lat, recording.lon)
        result = np.full(len(points), np.nan)
        last = last_t = None
        for i, point in enumerate(points):
            if recording.accuracy[i] > MAX_ACCURACY_M:
                continue
            relative = point - self.points[:-1]
            along = np.clip((relative * self._directions).sum(axis=1), 0, self._lengths)
            offset = np.linalg.norm(relative - along[:, None] * self._directions, axis=1)
            position = self._starts + along
            allowed = offset <= MAX_OFFSET_M
            if last is None and headings is not None:
                allowed &= self._directions @ headings[i] > 0.5
            if last is not None:
                reach = MAX_SPEED_MS * (recording.gps_t[i] - last_t) + BACKTRACK_M
                allowed &= (position >= last - BACKTRACK_M) & (position <= last + reach)
            if not allowed.any():
                continue
            if last is None:
                # Döngüsel rotada başlangıç ile bitiş üst üstedir: baştakini seç.
                near = allowed & (offset <= offset[allowed].min() + 10)
                best = int(np.flatnonzero(near)[0])
            else:
                best = int(np.argmin(np.where(allowed, offset, np.inf)))
            # Dururken GPS oynaması geri gidiş gibi görünmesin.
            last = position[best] if last is None else max(last, position[best])
            last_t = recording.gps_t[i]
            result[i] = last
        return result

    def positions(self, recording):
        """Her ivme ölçümünün rota üzerindeki yeri (metre); bilinmiyorsa NaN."""
        located = self.locate(recording)
        ok = np.isfinite(located)
        if ok.sum() < 2:
            return np.full(len(recording.acc_t), np.nan)
        gps_t, position = recording.gps_t[ok], located[ok]

        t = recording.acc_t
        at = np.interp(t, gps_t, position)
        after = np.clip(np.searchsorted(gps_t, t), 1, len(gps_t) - 1)
        known = (t >= gps_t[0]) & (t <= gps_t[-1])
        known &= gps_t[after] - gps_t[after - 1] <= MAX_GAP_S
        # Rotanın ilk ve son noktasında bekleme sürüş değildir; pay, yuvarlama hatası içindir.
        known &= (at > 0) & (at < self.length - 1e-6)
        return np.where(known, at, np.nan)

    def split(self, recording):
        """Kaydı parçalara böler; hiç geçilmeyen parçalar listede olmaz."""
        t = recording.acc_t
        at = self.positions(recording)
        known = np.isfinite(at)
        index = np.where(known, np.nan_to_num(at) // self.segment_m, -1).astype(int)
        segments = []
        for k in np.unique(index[known]):
            samples = np.flatnonzero(index == k)
            steps = np.diff(samples) == 1  # aradaki kopukluk süreye ve yola katılmaz
            seconds = float(np.diff(t[samples])[steps].sum())
            metres = float(np.diff(at[samples])[steps].sum())
            if seconds <= 0:
                continue
            start = k * self.segment_m
            end = min(start + self.segment_m, self.length)
            segments.append(
                Segment(
                    index=int(k),
                    start_m=start,
                    end_m=end,
                    samples=samples,
                    seconds=seconds,
                    coverage=min(metres / (end - start), 1.0),
                    speed_kmh=metres / seconds * 3.6,
                )
            )
        return segments
