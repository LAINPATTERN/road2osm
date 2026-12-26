# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only

"""Sensor Logger kayıtlarını (zip ya da açılmış klasör) okur.

Biçim: https://github.com/tszheichoi/awesome-sensor-logger
Araç türü, kaydın içinde bulunduğu klasörün adından alınır:
data/araba/gecis1.zip, data/bisiklet/gecis1.zip
"""

import csv
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

VEHICLES = ("araba", "bisiklet")


class RecordingError(Exception):
    """Kullanıcıya gösterilecek, kayıtla ilgili hata."""


@dataclass
class Recording:
    name: str
    vehicle: str
    # GPS noktaları; süreler kaydın başından itibaren saniye
    gps_t: np.ndarray
    lat: np.ndarray
    lon: np.ndarray
    accuracy: np.ndarray  # yatay doğruluk, metre
    # İvme (yerçekimi hariç), m/s²; sütunlar x, y, z
    acc_t: np.ndarray
    acc: np.ndarray


def load(path):
    path = Path(path)
    if not path.exists():
        raise RecordingError(f"{path}: böyle bir kayıt yok")
    vehicle = path.resolve().parent.name
    if vehicle not in VEHICLES:
        raise RecordingError(
            f"{path}: kayıt 'araba' ya da 'bisiklet' adlı bir klasörün içinde olmalı"
        )
    gps = _read(path, "Location.csv", ("latitude", "longitude", "horizontalAccuracy"))
    acc = _read(path, "Accelerometer.csv", ("x", "y", "z"))
    return Recording(
        name=path.stem if path.is_file() else path.name,
        vehicle=vehicle,
        gps_t=gps[:, 0],
        lat=gps[:, 1],
        lon=gps[:, 2],
        accuracy=gps[:, 3],
        acc_t=acc[:, 0],
        acc=acc[:, 1:],
    )


def _read(path, filename, columns):
    """İstenen sütunları okur; ilk sütun seconds_elapsed olur, satırlar ona göre sıralanır."""
    columns = ("seconds_elapsed", *columns)
    reader = csv.DictReader(io.StringIO(_text(path, filename), newline=""))
    missing = [c for c in columns if c not in (reader.fieldnames or ())]
    if missing:
        raise RecordingError(f"{path}: {filename} içinde sütun eksik: {', '.join(missing)}")
    try:
        data = np.array([[float(row[c]) for c in columns] for row in reader])
    except (TypeError, ValueError) as error:
        raise RecordingError(f"{path}: {filename} okunamadı: {error}") from None
    if len(data) == 0:
        raise RecordingError(f"{path}: {filename} boş")
    # Eksi süreler, kayıt başlamadan önce ölçülmüş eski (önbellekteki) değerlerdir.
    data = data[np.isfinite(data).all(axis=1) & (data[:, 0] >= 0)]
    _, first = np.unique(data[:, 0], return_index=True)
    data = data[first]
    if len(data) < 2:
        raise RecordingError(f"{path}: {filename} içinde kullanılabilir veri yok")
    return data


def _text(path, filename):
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
        raise RecordingError(f"{path}: zip dosyası değil ya da bozuk") from None
    raise RecordingError(f"{path}: {filename} yok; uygulamada bu sensör açık mıydı?")
