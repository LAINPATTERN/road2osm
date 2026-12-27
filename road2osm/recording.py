# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only

"""road2osm telefon uygulamasının ve Sensor Logger'ın kayıtlarını (zip ya da klasör) okur.

Biçim: https://github.com/tszheichoi/awesome-sensor-logger
Araç türü telefon uygulamasının Metadata.csv dosyasından, o yoksa kaydın içinde
bulunduğu klasörün adından alınır:
data/car/pass1.zip, data/car-loaded/pass1.zip, data/bicycle/pass1.zip
"""

import csv
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# Yük süspansiyonun davranışını değiştirir; yüklü araba bu yüzden ayrı türdür.
VEHICLES = ("car", "car-loaded", "bicycle")


class RecordingError(Exception):
    """Kullanıcıya gösterilecek, kayıtla ilgili hata."""


@dataclass
class Track:
    """Kaydın yalnızca GPS'i; yolları karşılaştırmaya yeter ve çok daha çabuk okunur."""

    name: str
    # GPS noktaları; süreler kaydın başından itibaren saniye
    gps_t: np.ndarray
    lat: np.ndarray
    lon: np.ndarray
    accuracy: np.ndarray  # yatay doğruluk, metre
    # Kaydın başladığı an (1970'ten beri saniye); bilinmiyorsa NaN
    epoch: float


@dataclass
class Recording(Track):
    vehicle: str
    # İvme (yerçekimi hariç), m/s²; sütunlar x, y, z
    acc_t: np.ndarray
    acc: np.ndarray
    # Yerçekimi (m/s²) ve dönme hızı (rad/s), acc_t anlarında; sensör kapalıysa None
    gravity: np.ndarray | None = None
    gyro: np.ndarray | None = None


def load(path):
    path = Path(path)
    if not path.exists():
        raise RecordingError(f"{path}: no such recording")
    vehicle = vehicle_of(path)
    if vehicle is None:
        raise RecordingError(
            f"{path}: the recording must be in a folder named one of: {', '.join(VEHICLES)}"
        )
    track = load_track(path)
    acc = read(path, "Accelerometer.csv", ("x", "y", "z"))
    return Recording(
        **vars(track),
        vehicle=vehicle,
        acc_t=acc[:, 0],
        acc=acc[:, 1:],
        gravity=_optional(path, "Gravity.csv", acc[:, 0]),
        gyro=_optional(path, "Gyroscope.csv", acc[:, 0]),
    )


def load_track(path):
    path = Path(path)
    gps = read(path, "Location.csv", ("latitude", "longitude", "horizontalAccuracy"))
    return Track(
        name=path.stem if path.is_file() else path.name,
        gps_t=gps[:, 0],
        lat=gps[:, 1],
        lon=gps[:, 2],
        accuracy=gps[:, 3],
        epoch=start_epoch(path, "Location.csv"),
    )


def vehicle_of(path):
    """Kaydın araç türü; bilinmiyorsa None."""
    path = Path(path)
    for name in (metadata(path).get("vehicle"), path.resolve().parent.name):
        if name in VEHICLES:
            return name
    return None


def metadata(path):
    text = text_of(path, "Metadata.csv")
    return next(csv.DictReader(io.StringIO(text or "", newline="")), None) or {}


def start_epoch(path, filename):
    """time (nanosaniye) ile seconds_elapsed farkından kaydın başlangıç anı."""
    row = next(csv.DictReader(io.StringIO(text_of(path, filename) or "", newline="")), None)
    try:
        return int(row["time"]) / 1e9 - float(row["seconds_elapsed"])
    except (KeyError, TypeError, ValueError):
        return float("nan")


def _optional(path, filename, at):
    """x, y, z sütunlarını `at` anlarına taşır; dosya yoksa None verir."""
    if text_of(path, filename) is None:
        return None
    data = read(path, filename, ("x", "y", "z"))
    return np.column_stack([np.interp(at, data[:, 0], data[:, i]) for i in (1, 2, 3)])


def read(path, filename, columns):
    """İstenen sütunları okur; ilk sütun seconds_elapsed olur, satırlar ona göre sıralanır."""
    columns = ("seconds_elapsed", *columns)
    text = text_of(path, filename)
    if text is None:
        raise RecordingError(f"{path}: {filename} is missing; was this sensor enabled in the app?")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    missing = [c for c in columns if c not in (reader.fieldnames or ())]
    if missing:
        raise RecordingError(f"{path}: {filename} is missing columns: {', '.join(missing)}")
    try:
        data = np.array([[float(row[c]) for c in columns] for row in reader])
    except (TypeError, ValueError) as error:
        raise RecordingError(f"{path}: cannot read {filename}: {error}") from None
    if len(data) == 0:
        raise RecordingError(f"{path}: {filename} is empty")
    # Eksi süreler, kayıt başlamadan önce ölçülmüş eski (önbellekteki) değerlerdir.
    data = data[np.isfinite(data).all(axis=1) & (data[:, 0] >= 0)]
    _, first = np.unique(data[:, 0], return_index=True)
    data = data[first]
    if len(data) < 2:
        raise RecordingError(f"{path}: {filename} has no usable data")
    return data


def text_of(path, filename):
    """Dosyanın içeriği; kayıtta o dosya yoksa None."""
    try:
        if path.is_dir():
            return (path / filename).read_text(encoding="utf-8-sig")
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.rsplit("/", 1)[-1] == filename:
                    return archive.read(name).decode("utf-8-sig")
    except FileNotFoundError:
        pass
    except zipfile.BadZipFile:
        raise RecordingError(f"{path}: not a zip file, or damaged") from None
    return None
