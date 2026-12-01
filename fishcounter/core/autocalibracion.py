"""Calibración automática del movimiento y la talla, con peces pasando NORMALMENTE (no hace falta aislarlos).

La calibración de ``calibracion.py`` sólo usa peces aislados (para estar segura de qué mancha del cuadro
siguiente es el mismo pez): hacen falta ≥150 pares y ≥40 ternas, y en un canal con grupos casi no hay.
Aquí esa seguridad sale del propio movimiento:

1. **Votación de desplazamientos.** Entre dos cuadros seguidos, cada pareja de detecciones «vota» por su
   desplazamiento. Las parejas del mismo pez se amontonan en un valor; las de peces distintos se reparten.
   El pico de esa votación da la DIRECCIÓN y la VELOCIDAD típicas, aunque haya muchos peces juntos.
2. **Emparejamiento guiado.** Cada detección se empareja con la del cuadro siguiente más cercana a la
   predicción (asignación húngara), descartando los casos dudosos (dos candidatos parecidos).
3. **Ajuste** con la misma función de ``calibracion.py`` (``ajustar``), y se repite 2 y 3 con la predicción
   ya ajustada. Además se mide cuántas vistas tiene un pez (``vistas_por_pez``).

Sólo cambia NÚMEROS del perfil; el algoritmo de conteo no cambia.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

from .calibracion import DatosInsuficientes, ajustar
from .perfil import POR_CLAVE, Perfil
from .tracking import H, W, centro

MOVIMIENTO = ("c0", "c1", "c2", "c3", "c4", "sx", "sx2", "rho", "my", "sy", "sy2", "rhoy",
              "slw", "slh", "pob_w", "pob_sw", "pob_h", "pob_sh")
CELDA = 8                                   # px por casilla de la votación


class DireccionIncorrecta(ValueError):
    """Los peces no avanzan de izquierda a derecha (el algoritmo sólo los sigue así)."""

    def __init__(self, dx, dy):
        self.dx, self.dy = dx, dy
        super().__init__(f"los peces se mueven {dx:+.0f}, {dy:+.0f} px por cuadro ({sentido(dx, dy)})")


def sentido(dx: float, dy: float) -> str:
    if abs(dx) >= abs(dy):
        return "hacia la derecha" if dx > 0 else "hacia la izquierda"
    return "hacia abajo" if dy > 0 else "hacia arriba"


@dataclass
class Informe:
    dx: float = 0.0                         # desplazamiento típico (votación), coordenadas del tracking
    dy: float = 0.0
    votos: int = 0                          # parejas de detecciones que votaron
    pares: int = 0
    ternas: int = 0
    vistas: float = 0.0                     # vistas por pez (cadenas de 2 o más)
    cadenas: int = 0


def _centros(c: np.ndarray) -> np.ndarray:
    return np.stack(((c[:, 0] + c[:, 2]) / 2, (c[:, 1] + c[:, 3]) / 2), 1)


def votar(secuencias: list[dict]) -> tuple[float, float, float, float, int]:
    """(dx, dy, dispersión x, dispersión y, votos) del desplazamiento más frecuente entre cuadros seguidos."""
    nx, ny = 2 * W // CELDA + 1, 2 * H // CELDA + 1
    hist = np.zeros((ny, nx), np.float32)
    todos = []
    for c in secuencias:
        for k, A in c.items():
            B = c.get(k + 1)
            if B is None or not len(A) or not len(B):
                continue
            d = (_centros(B)[None] - _centros(A)[:, None]).reshape(-1, 2)
            todos.append(d)
            ix = np.clip(((d[:, 0] + W) / CELDA).astype(int), 0, nx - 1)
            iy = np.clip(((d[:, 1] + H) / CELDA).astype(int), 0, ny - 1)
            np.add.at(hist, (iy, ix), 1)
    if not todos:
        raise DatosInsuficientes("No hay detecciones en cuadros seguidos")
    hist = cv2.GaussianBlur(hist, (0, 0), 1.5)
    iy, ix = np.unravel_index(int(np.argmax(hist)), hist.shape)
    dx, dy = ix * CELDA - W + CELDA / 2, iy * CELDA - H + CELDA / 2
    d = np.concatenate(todos)
    radio = max(40.0, .3 * float(np.hypot(dx, dy)))
    cerca = d[np.hypot(d[:, 0] - dx, d[:, 1] - dy) < radio]
    if len(cerca) >= 10:                     # afina el pico con la mediana de los votos cercanos
        dx, dy = float(np.median(cerca[:, 0])), float(np.median(cerca[:, 1]))
        sx = 1.4826 * float(np.median(np.abs(cerca[:, 0] - dx)))
        sy = 1.4826 * float(np.median(np.abs(cerca[:, 1] - dy)))
    else:
        sx, sy = radio / 2, radio / 2
    return dx, dy, sx, sy, len(d)


def emparejar(secuencias: list[dict], prediccion, sx: float, sy: float, puerta: float = 4.0,
              margen: float = 4.0):
    """(pares, ternas, largos de cadena). ``prediccion(cajas) -> (dx, dy)`` por caja.

    Un emparejamiento se acepta si su distancia normalizada a la predicción es < ``puerta`` y el segundo
    candidato (de la fila y de la columna) está claramente peor (``margen`` en distancia al cuadrado).
    """
    pares, ternas, largos = [], [], []
    for c in secuencias:
        siguiente = {}                       # (k, i) -> j del cuadro k+1
        for k, A in c.items():
            B = c.get(k + 1)
            if B is None or not len(A) or not len(B):
                continue
            pdx, pdy = prediccion(A)
            ca, cb = _centros(A), _centros(B)
            ex = (cb[None, :, 0] - ca[:, None, 0] - pdx[:, None]) / sx
            ey = (cb[None, :, 1] - ca[:, None, 1] - pdy[:, None]) / sy
            D = ex ** 2 + ey ** 2
            filas, cols = linear_sum_assignment(np.minimum(D, 1e6))
            for i, j in zip(filas, cols):
                if D[i, j] >= puerta ** 2:
                    continue
                otros = np.concatenate((np.delete(D[i], j), np.delete(D[:, j], i)))
                if len(otros) and otros.min() < D[i, j] + margen:
                    continue                 # dudoso: otro candidato casi igual de bueno
                siguiente[(k, int(i))] = int(j)
                pares.append((A[i], B[j]))
        # Ternas y cadenas (un pez seguido varios cuadros) a partir de los enlaces
        llegan = {(k + 1, j) for (k, _), j in siguiente.items()}
        for (k, i), j in siguiente.items():
            j2 = siguiente.get((k + 1, j))
            if j2 is not None:
                ternas.append((c[k][i], c[k + 1][j], c[k + 2][j2]))
            if (k, i) not in llegan:             # inicio de una cadena
                n, kk, ii = 1, k, i
                while (kk, ii) in siguiente:
                    ii, kk, n = siguiente[(kk, ii)], kk + 1, n + 1
                largos.append(n)
    return pares, ternas, largos


def limitar(valores: dict) -> tuple[dict, list[str]]:
    """Lleva cada valor al rango que admite el perfil; devuelve los avisos."""
    avisos, v = [], dict(valores)
    for k, x in valores.items():
        q = POR_CLAVE[k]
        y = min(max(float(x), q.minimo), q.maximo)
        if y != x:
            avisos.append(f"{k} ({q.nombre}): medido {float(x):.4g}, se usa {y:.4g} (límite del perfil)")
            v[k] = y
    return v, avisos


def _salto_seguro(valores: dict, pares: list, p: Perfil) -> tuple[dict, list[str]]:
    """El salto se ajusta con una parábola en x y otra en y. Si los peces sólo pasaron por una parte del
    canal, fuera de ella la parábola puede dar saltos absurdos (negativos: el tracking no puede usarlos).
    Se revisa en TODO el canal; si falla, se usa un salto constante (la mediana medida) y su dispersión."""
    q = p.con(**valores)
    rejilla = [q.salto(x, y) for x in range(0, 701, 50) for y in range(0, H + 1, 40)]
    if min(rejilla) > .4 * q.c0 and max(rejilla) < 2.5 * q.c0:
        return valores, []
    from .tracking import desplazamiento
    d = np.array([desplazamiento(a, b, p.borde)[0] for a, b in pares if centro(a)[0] < 560])
    c0 = float(np.median(d))
    sx = 1.4826 * float(np.median(np.abs(d - c0)))
    v = dict(valores, c0=c0, c1=0.0, c2=0.0, c3=0.0, c4=0.0, sx=max(valores["sx"], sx))
    v, av = limitar(v)
    return v, [f"El salto variaba de {min(rejilla):.0f} a {max(rejilla):.0f} según la zona (los peces no "
               f"recorrieron todo el canal): se usa un salto constante de {c0:.0f}"] + av


def autocalibrar(secuencias: list[dict], p: Perfil, vueltas: int = 3) -> tuple[dict, Informe, list[str]]:
    """(valores nuevos del perfil, informe, avisos). Lanza DireccionIncorrecta o DatosInsuficientes."""
    dx, dy, sdx, sdy, votos = votar(secuencias)
    inf = Informe(dx=dx, dy=dy, votos=votos)
    if dx <= 0 or abs(dy) > abs(dx):
        raise DireccionIncorrecta(dx, dy)

    def constante(A):
        return np.full(len(A), dx), np.full(len(A), dy)
    prediccion, sx, sy = constante, max(1.5 * sdx, 15.0), max(1.5 * sdy, 10.0)
    valores, avisos = {}, []
    for _ in range(vueltas):
        pares, ternas, largos = emparejar(secuencias, prediccion, sx, sy)
        inf.pares, inf.ternas = len(pares), len(ternas)
        crudos = ajustar(pares, ternas, p.borde)          # lanza DatosInsuficientes si faltan
        valores, avisos = limitar({k: crudos[k] for k in MOVIMIENTO})
        valores, a = _salto_seguro(valores, pares, p)
        avisos += a
        q = p.con(**valores)

        def ajustada(A, q=q):
            c = _centros(A)
            return np.array([q.salto(x, y) for x, y in c]), np.full(len(A), q.my)
        prediccion, sx, sy = ajustada, max(q.sx, 8.0), max(q.sy, 6.0)
    largos = [n for n in largos if n >= 2]
    if largos:
        inf.vistas, inf.cadenas = float(np.mean(largos)), len(largos)
        v, a = limitar({"vistas_por_pez": inf.vistas})
        valores.update(v)
        avisos += a
    return valores, inf, avisos
