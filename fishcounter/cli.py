"""Conteo por línea de comandos, sin interfaz:  python -m fishcounter.cli video.mp4 --pez lubina

Con un perfil vertical (canal ``pi5``, perfil ``juguete``) los videos horizontales de la cámara se giran
90° a la derecha antes de contar, igual que en vivo: en la instalación los peces SUBEN en la cámara y el
algoritmo los sigue de izquierda a derecha. ``--giro`` lo fija a mano.
"""
from __future__ import annotations

import argparse
import time

from .core import perfil as pf
from .core.motor import Motor
from .core.video import LectorVideo, estimar_fondo, giro_para


def contar(ruta: str, p: pf.Perfil, giro: int | str = "auto") -> Motor:
    v = LectorVideo(ruta)
    if giro == "auto":
        giro = giro_para(v.ancho, v.alto, p)
    if giro:
        v.cerrar()
        v = LectorVideo(ruta, int(giro))
    if (v.ancho, v.alto) != (p.ancho, p.alto):
        raise SystemExit(f"El video es {v.ancho}x{v.alto} y el perfil se calibró para {p.ancho}x{p.alto}: "
                         "hay que recalibrar.")
    m = Motor(p, estimar_fondo(v, p))
    m.giro = int(giro)
    for k in range(v.total):
        f = v.leer(k)
        if f is None:
            break
        m.procesar(k, f)
    m.finalizar()
    v.cerrar()
    return m


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("videos", nargs="+")
    ap.add_argument("--pez", default="lubina", choices=[i for i, _ in pf.disponibles()])
    ap.add_argument("--giro", default="auto", choices=["auto", "0", "90", "270"],
                    help="girar los cuadros antes de contar (auto: según la orientación del perfil)")
    a = ap.parse_args()
    p = pf.cargar(a.pez)
    for r in a.videos:
        t = time.perf_counter()
        m = contar(r, p, a.giro)
        c = m.conteo
        giro = f", girado {m.giro}°" if m.giro else ""
        print(f"{r}: {c.total} peces ({c.confirmados} confirmados + {c.recuperados} recuperados){giro}, "
              f"{time.perf_counter() - t:.1f} s")


if __name__ == "__main__":
    main()
