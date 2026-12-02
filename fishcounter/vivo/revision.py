"""Fondo guardado en la calibración y revisión del canal al pulsar «Comenzar conteo».

El fondo (el canal vacío) se estima en el tutorial «Calibrar» y se guarda en disco: así «Comenzar
conteo» no tiene que pedir que se vacíe el canal. Antes de contar se mira el canal 2-3 s y se compara
con ese fondo:

- **objeto quieto**: una mancha oscura que está en TODOS los cuadros de la revisión (un pez que pasa
  sólo aparece en algunos, así que no se avisa por él);
- **luz distinta**: el brillo típico de la zona analizada cambió mucho desde la calibración.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..core import perfil as pf

REVISION_S = 2.5          # segundos que se mira el canal antes de contar
MIN_CUADROS = 5
OSCURO = 35               # niveles de gris más oscuro que el fondo para ser «algo»
LUZ = .15                 # cambio relativo del brillo que se avisa (15 %)


def ruta_fondo(datos: str | Path) -> Path:
    return Path(datos).expanduser() / "calibracion" / "fondo.npy"


def guardar_fondo(fondo: np.ndarray, datos: str | Path) -> Path:
    r = ruta_fondo(datos)
    r.parent.mkdir(parents=True, exist_ok=True)
    tmp = r.with_name("fondo.tmp.npy")
    np.save(tmp, np.asarray(fondo, np.float32))
    tmp.replace(r)
    return r


def cargar_fondo(datos: str | Path, p: pf.Perfil) -> np.ndarray | None:
    """El fondo guardado, si existe y mide lo que el perfil (si no, None: hay que estimarlo)."""
    try:
        f = np.load(ruta_fondo(datos))
    except (OSError, ValueError):
        return None
    return f if f.shape == (p.alto, p.ancho) else None


@dataclass
class Resultado:
    cuadros: int = 0
    objetos: list = field(default_factory=list)     # [(x0, y0, x1, y1)] en el cuadro completo
    luz: float = 0.0                                # cambio relativo del brillo (+ más clara, − más oscura)
    cuadro: np.ndarray | None = None                # el último cuadro visto (para mostrar los objetos)

    @property
    def luz_cambio(self) -> bool:
        return abs(self.luz) > LUZ

    @property
    def limpio(self) -> bool:
        return self.cuadros > 0 and not self.objetos and not self.luz_cambio


class Revisor:
    """Se alimenta desde el hilo del conteo con cada cuadro; ``listo`` cuando pasó ``REVISION_S``."""

    def __init__(self, p: pf.Perfil, fondo: np.ndarray, segundos: float = REVISION_S):
        self.p, self.segundos = p, segundos
        self.fondo = np.asarray(fondo, np.float32)[p.recorte]
        self.t0 = time.monotonic()
        self.n = 0
        self.siempre: np.ndarray | None = None      # oscuro en todos los cuadros vistos
        self.brillos: list[float] = []
        self.ultimo: np.ndarray | None = None

    @property
    def progreso(self) -> float:
        return min((time.monotonic() - self.t0) / self.segundos, 1.0)

    @property
    def listo(self) -> bool:
        return self.progreso >= 1 and self.n >= MIN_CUADROS

    def agregar(self, f: np.ndarray):
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)[self.p.recorte].astype(np.float32)
        oscuro = (self.fondo - g) > OSCURO
        self.siempre = oscuro if self.siempre is None else self.siempre & oscuro
        self.brillos.append(float(np.median(g)))
        self.ultimo = f
        self.n += 1

    def resultado(self) -> Resultado:
        p = self.p
        r = Resultado(cuadros=self.n, cuadro=self.ultimo)
        if not self.n:
            return r
        base = float(np.median(self.fondo))
        r.luz = (float(np.median(self.brillos)) - base) / max(base, 1.0)
        if r.luz_cambio:                  # con otra luz todo parece «distinto»: sólo se avisa de la luz
            return r
        m = cv2.morphologyEx(self.siempre.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        # Más de una décima del tamaño típico de un pez (en píxeles de la cámara)
        minimo = max(100.0, .1 * math.exp(p.pob_w) / p.fx * math.exp(p.pob_h) / p.fy)
        n, _, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        for i in range(1, n):
            x, y, w, h, area = st[i]
            if area >= minimo:
                r.objetos.append((int(x) + p.roi_x0, int(y) + p.roi_y0, int(x + w) + p.roi_x0, int(y + h) + p.roi_y0))
        return r


# ---------------------------------------------------------------------- brillo (paso 1 del tutorial)
OSCURA = 60               # brillo típico (mediana, 0-255) por debajo del cual falta luz
QUEMADO = .05             # fracción de píxeles blancos (≥ 250) desde la que hay reflejos o demasiada luz


def evaluar_brillo(cuadro: np.ndarray | None, p: pf.Perfil, meta: dict | None = None,
                   exposicion_max: int | None = None) -> dict:
    """¿La imagen tiene la luz adecuada? Lo que el cliente sí puede arreglar (la luz del canal).

    El canal es retroiluminado: con la luz encendida la zona analizada se ve clara. Devuelve
    ``{estado, texto, nivel}`` con estado «ok», «oscura», «clara» o «sin_imagen». Con la cámara en
    automático, una imagen oscura se compensa alargando la exposición: si la exposición está casi al
    máximo de un cuadro, también falta luz aunque la imagen no se vea tan oscura.
    """
    if cuadro is None:
        return dict(estado="sin_imagen", texto="No llega imagen de la cámara: revise el cable.", nivel=None)
    g = cv2.cvtColor(cuadro[p.recorte], cv2.COLOR_BGR2GRAY)[::4, ::4]
    nivel = int(np.median(g))
    quemado = float((g >= 250).mean())
    exp = (meta or {}).get("ExposureTime")
    al_limite = bool(exp and exposicion_max and exp >= .9 * exposicion_max)
    if nivel < OSCURA or al_limite:
        return dict(estado="oscura", nivel=nivel,
                    texto="Muy oscura: ¿está encendida la luz del canal? ¿Algo tapa la cámara?")
    if quemado > QUEMADO:
        return dict(estado="clara", nivel=nivel,
                    texto="Demasiado clara en partes: hay reflejos o la luz es muy fuerte. Se puede continuar, "
                          "pero conviene revisarlo.")
    return dict(estado="ok", nivel=nivel, texto="Imagen correcta")
