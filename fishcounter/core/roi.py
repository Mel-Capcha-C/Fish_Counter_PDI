"""Detección automática de la ROI con el fondo del canal vacío.

Busca, desde los bordes de la imagen, estructuras OSCURAS y FIJAS (paredes, líneas, rieles) y devuelve
los márgenes del mayor rectángulo que no las contiene. Sólo umbralización y conteo por filas y columnas:
    1. un píxel del fondo es «oscuro» si es más oscuro que OSCURO × el gris bien iluminado (percentil 90);
       así el viñeteado (esquinas a ~40 % del centro) no cuenta como estructura;
    2. una columna tiene una estructura si tiene MIN_PX píxeles oscuros o más (una mota de polvo, menos),
       sin contar las filas oscuras casi enteras (un riel horizontal no debe marcar todas las columnas);
    3. se elige el tramo más largo de columnas sin estructura y, dentro de él, el de filas;
    4. se deja una HOLGURA hacia cada estructura (no hacia el borde de la imagen).
"""
from __future__ import annotations

import numpy as np

OSCURO = .25
MIN_PX = 30
HOLGURA = 8


def _tramo_mas_largo(bueno: np.ndarray) -> tuple[int, int] | None:
    """[a, b) del tramo más largo de valores True, o None si no hay ninguno."""
    b = np.concatenate([[False], np.asarray(bueno, bool), [False]]).astype(np.int8)
    d = np.diff(b)
    inicios, fines = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
    if not len(inicios):
        return None
    i = int(np.argmax(fines - inicios))
    return int(inicios[i]), int(fines[i])


def detectar(fondo: np.ndarray, oscuro: float = OSCURO, min_px: int = MIN_PX,
             holgura: int = HOLGURA) -> dict | None:
    """Márgenes {roi_x0, roi_y0, roi_der, roi_inf} para un fondo en gris del cuadro COMPLETO.

    None si lo que queda sin estructuras es menos de la mitad del ancho o del alto (algo tapa la cámara
    o el canal no estaba vacío): entonces no conviene cambiar la ROI.
    """
    g = np.asarray(fondo, np.float32)
    H, W = g.shape
    d = g < oscuro * float(np.percentile(g, 90))
    rieles = d.mean(1) > .5                           # filas oscuras de lado a lado
    cols = _tramo_mas_largo(d[~rieles].sum(0) < min_px)
    if cols is None:
        return None
    x0, x1 = cols
    filas = _tramo_mas_largo(d[:, x0:x1].sum(1) < min_px)
    if filas is None:
        return None
    y0, y1 = filas
    x0, y0 = (x0 + holgura if x0 > 0 else 0), (y0 + holgura if y0 > 0 else 0)
    x1, y1 = (x1 - holgura if x1 < W else W), (y1 - holgura if y1 < H else H)
    if x1 - x0 < W / 2 or y1 - y0 < H / 2:
        return None
    return dict(roi_x0=int(x0), roi_y0=int(y0), roi_der=int(W - x1), roi_inf=int(H - y1))
