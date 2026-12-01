"""Grabación de la imagen de la cámara, sin dibujos, para construir el dataset.

MJPEG en AVI: cada cuadro es una imagen JPEG independiente (calidad 95). Ocupa más que H.264
(~4-5 GB por hora a 1280x720 y 30 fps), pero no mezcla cuadros, se codifica en otro núcleo
(~14 ms por cuadro en la Raspberry Pi 5) y permite ir a cualquier cuadro exacto.
"""
from __future__ import annotations

import json
import os
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

CALIDAD = 95


class Grabadora:
    def __init__(self, cola: int = 90):
        self.cola = cola
        self.ruta: Path | None = None
        self.cuadros = 0
        self.perdidos = 0
        self._q: queue.Queue | None = None
        self._hilo: threading.Thread | None = None
        self._t0 = 0.0
        self._info: dict = {}

    @property
    def activa(self) -> bool:
        return self._q is not None

    @property
    def segundos(self) -> float:
        return time.monotonic() - self._t0 if self.activa else 0.0

    @property
    def tamano_mb(self) -> float:
        try:
            return os.path.getsize(self.ruta) / 1e6 if self.ruta else 0.0
        except OSError:
            return 0.0

    def iniciar(self, carpeta: Path, ancho: int, alto: int, fps: float, info: dict) -> Path:
        if self.activa:
            return self.ruta
        carpeta.mkdir(parents=True, exist_ok=True)
        inicio = datetime.now()
        self.ruta = carpeta / f"grabacion_{inicio:%Y-%m-%d_%H-%M-%S}.avi"
        w = cv2.VideoWriter(str(self.ruta), cv2.VideoWriter_fourcc(*"MJPG"), fps, (ancho, alto))
        if not w.isOpened():
            raise RuntimeError(f"No se pudo crear {self.ruta}")
        w.set(cv2.VIDEOWRITER_PROP_QUALITY, CALIDAD)
        self.cuadros = self.perdidos = 0
        self._info = dict(archivo=self.ruta.name, inicio=inicio.isoformat(timespec="seconds"),
                          ancho=ancho, alto=alto, fps=fps, formato="MJPEG/AVI", calidad=CALIDAD, **info)
        self._q = queue.Queue(maxsize=self.cola)
        self._t0 = time.monotonic()
        self._hilo = threading.Thread(target=self._bucle, args=(w, self._q), daemon=True)
        self._hilo.start()
        return self.ruta

    def poner(self, f: np.ndarray):
        """Se llama desde el hilo de la cámara con cada cuadro; nunca la detiene."""
        q = self._q
        if q is None:
            return
        try:
            q.put_nowait(f)
        except queue.Full:
            self.perdidos += 1

    def _bucle(self, w, q):
        while True:
            f = q.get()
            if f is None:
                break
            w.write(f)
            self.cuadros += 1
        w.release()

    def detener(self) -> dict:
        """Termina el archivo y escribe al lado un .json con sus datos."""
        if not self.activa:
            return {}
        q, self._q = self._q, None
        dur = time.monotonic() - self._t0
        q.put(None)
        self._hilo.join()
        info = dict(self._info, duracion_s=round(dur, 1), cuadros=self.cuadros, perdidos=self.perdidos,
                    fps_real=round(self.cuadros / dur, 2) if dur > 0 else 0, tamano_mb=round(self.tamano_mb, 1))
        self.ruta.with_suffix(".json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
        return info
