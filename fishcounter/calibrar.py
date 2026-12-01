"""Calibración del movimiento y la talla de los peces con grabaciones, sin etiquetas ni conteos a mano.

    python -m fishcounter.calibrar video1.avi video2.avi ... --pez juguete --nuevo juguete_cal
    python -m fishcounter.calibrar datos_juguete --pez juguete --ver       # sólo mirar, sin guardar

Qué hace:
1. Lee cada video (girado 90° si el perfil es vertical, como en vivo) y estima su fondo.
2. Detecta los peces de cada cuadro con la segmentación y la separación del perfil (sin tracking).
3. Reconoce al mismo pez en cuadros seguidos («pares» y «ternas»):
   - método ``auto`` (por defecto, ``core/autocalibracion.py``): los peces pasan NORMALMENTE, en grupo o
     solos. Primero se mide la dirección y la velocidad típicas votando los desplazamientos, y con eso
     se empareja cada pez con el del cuadro siguiente. Con 1-2 minutos de video suele bastar.
   - método ``aislados`` (``core/calibracion.py``): sólo peces solos en su zona; hacen falta ≥150 pares
     y ≥40 ternas, así que los peces deben pasar de uno en uno.
4. Ajusta lo que el tracking espera de un pez: cuánto avanza por cuadro (c0…c4, sx, sx2, rho), cuánto se
   desvía (my, sy, sy2, rhoy), cuánto cambia de forma (slw, slh), su talla (pob_*) y, en ``auto``,
   cuántas veces se ve cada pez (vistas_por_pez).
5. Escribe un perfil NUEVO con esos valores (estado «parcial»); el perfil de partida no cambia.

No toca la segmentación ni la separación (umbral, área mínima, cimas): eso se ajusta antes, mirando
las pestañas de la interfaz de la PC. Tampoco cambia el algoritmo: sólo números del perfil.
"""
from __future__ import annotations

import argparse
import math
import sys
from datetime import date
from pathlib import Path

from .core import perfil as pf
from .core.autocalibracion import MOVIMIENTO, DireccionIncorrecta, autocalibrar, limitar, sentido
from .core.calibracion import MIN_PARES, MIN_TERNAS, DatosInsuficientes, aislados, ajustar
from .core.motor import Motor
from .core.video import LectorVideo, estimar_fondo, giro_para

EXTENSIONES = (".avi", ".mp4", ".mkv", ".mov")


def videos_de(rutas: list[str]) -> list[Path]:
    """Expande carpetas a sus videos (recursivo), en orden."""
    L = []
    for r in map(Path, rutas):
        if r.is_dir():
            L += sorted(q for q in r.rglob("*") if q.suffix.lower() in EXTENSIONES)
        else:
            L.append(r)
    return L


def detecciones(ruta: Path, p: pf.Perfil, giro: int | str = "auto") -> tuple[dict, int]:
    """({cuadro: cajas (n, 4) en coordenadas 1280x720 del tracking}, giro aplicado)."""
    v = LectorVideo(ruta)
    if giro == "auto":
        giro = giro_para(v.ancho, v.alto, p)
    if giro:
        v.cerrar()
        v = LectorVideo(ruta, int(giro))
    if (v.ancho, v.alto) != (p.ancho, p.alto):
        v.cerrar()
        raise ValueError(f"mide {v.ancho}x{v.alto} y el perfil, {p.ancho}x{p.alto}")
    m = Motor(p, estimar_fondo(v, p), contar=False)
    cajas = {}
    for k in range(v.total):
        f = v.leer(k)
        if f is None:
            break
        cajas[k] = m.procesar(k, f).dets[:, :4]
        m.resultados[-1] = None                       # sólo hacen falta las cajas
    v.cerrar()
    return cajas, int(giro)


def _fmt(x) -> str:
    return f"{x:.4g}" if isinstance(x, float) else str(x)


def calibrar_aislados(secuencias, p: pf.Perfil) -> tuple[dict, list[str], str]:
    pares, ternas = aislados(secuencias, p.borde)
    resumen = f"{len(pares)} pares y {len(ternas)} ternas de peces aislados (hacen falta {MIN_PARES} y {MIN_TERNAS})"
    print(f"\nTotal: {resumen}.")
    try:
        crudos = ajustar(pares, ternas, p.borde)
    except DatosInsuficientes:
        print(f"Faltan datos: {max(MIN_PARES - len(pares), 0)} pares y {max(MIN_TERNAS - len(ternas), 0)} "
              "ternas más. Grabe más pasadas con los peces DE UNO EN UNO (cada pez solo en su zona del "
              "canal durante unos cuadros) o use el método automático (sin --metodo aislados).")
        raise
    valores, avisos = limitar({k: crudos[k] for k in MOVIMIENTO})
    return valores, avisos, resumen


def calibrar_auto(secuencias, p: pf.Perfil) -> tuple[dict, list[str], str]:
    try:
        valores, inf, avisos = autocalibrar(secuencias, p)
    except DireccionIncorrecta as e:
        print(f"\nLos peces no avanzan de izquierda a derecha: {e}. El algoritmo sólo los sigue de "
              "izquierda a derecha: revise el giro (--giro) o el volteo de la cámara.")
        raise
    except DatosInsuficientes:
        print("\nNo hay suficientes peces reconocibles de un cuadro al siguiente (hacen falta "
              f"{MIN_PARES} pares y {MIN_TERNAS} ternas). Grabe más tiempo con peces pasando.")
        raise
    print(f"\nDirección medida: {sentido(inf.dx, inf.dy)}, {inf.dx / p.fx:.0f} px por cuadro en la imagen "
          f"({inf.votos} votos).")
    resumen = (f"{inf.pares} pares y {inf.ternas} ternas emparejados por movimiento; "
               f"{inf.vistas:.2f} vistas por pez en {inf.cadenas} recorridos")
    print(f"Emparejados: {resumen}.")
    return valores, avisos, resumen


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m fishcounter.calibrar", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("videos", nargs="+", help="videos o carpetas con videos")
    ap.add_argument("--pez", required=True, help="perfil de partida (su segmentación y separación se usan tal cual)")
    ap.add_argument("--nuevo", help="id del perfil nuevo (letras sin acento, números y _)")
    ap.add_argument("--nombre", help="nombre del perfil nuevo (por defecto, el del perfil de partida + «calibrado»)")
    ap.add_argument("--metodo", default="auto", choices=["auto", "aislados"])
    ap.add_argument("--giro", default="auto", choices=["auto", "0", "90", "270"])
    ap.add_argument("--ver", action="store_true", help="sólo mostrar el resultado, sin guardar")
    ap.add_argument("--perfiles", type=Path, default=pf.CARPETA, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if not a.ver and not a.nuevo:
        ap.error("falta --nuevo (id del perfil que se va a crear) o --ver")

    p = pf.cargar(a.pez, a.perfiles)
    vids = videos_de(a.videos)
    if not vids:
        print("No hay videos.", file=sys.stderr)
        return 1
    print(f"Perfil de partida: {p.id} ({p.ancho}x{p.alto}). {len(vids)} videos. Método: {a.metodo}.\n")
    secuencias, usados = [], []
    for r in vids:
        try:
            cajas, giro = detecciones(r, p, a.giro)
        except Exception as e:                          # un video malo no detiene el resto
            print(f"  {r.name}: se omite ({e})")
            continue
        n_det = sum(len(c) for c in cajas.values())
        g = f", girado {giro}°" if giro else ""
        print(f"  {r.name}: {len(cajas)} cuadros, {n_det} detecciones{g}")
        secuencias.append(cajas)
        usados.append(r.name)
    if not secuencias:
        return 1
    try:
        calibrar_f = calibrar_auto if a.metodo == "auto" else calibrar_aislados
        nuevos, avisos, resumen = calibrar_f(secuencias, p)
    except (DatosInsuficientes, DireccionIncorrecta):
        return 2

    print("\nParámetro           antes        ahora")
    for k in nuevos:
        print(f"  {k:<16}{_fmt(p.valores[k]):>10}   {_fmt(nuevos[k]):>10}")
    if avisos:
        print("\nAjustados al límite permitido:\n  " + "\n  ".join(avisos))
    try:
        p2 = p.con(**{k: float(v) if pf.POR_CLAVE[k].tipo is float else v for k, v in nuevos.items()})
    except pf.PerfilInvalido as e:
        print(f"\nLos valores medidos no son válidos para un perfil: {e}", file=sys.stderr)
        return 3
    # Lo mismo en palabras, en píxeles de la imagen (a media altura y a un cuarto del canal)
    print(f"\nEn la imagen, un pez avanza por cuadro: {p.salto(350, 360) / p.fx:.0f} px según «{p.id}»; "
          f"medido: {p2.salto(350, 360) / p.fx:.0f} px.")
    print(f"Talla típica: {math.exp(p.pob_w) / p.fx:.0f}x{math.exp(p.pob_h) / p.fy:.0f} px según «{p.id}»; "
          f"medida: {math.exp(p2.pob_w) / p.fx:.0f}x{math.exp(p2.pob_h) / p.fy:.0f} px.")
    if a.ver:
        print("\n(--ver: no se guardó nada)")
        return 0
    nota = (f"Movimiento y talla calibrados ({a.metodo}) el {date.today():%Y-%m-%d} desde «{p.id}» con "
            f"{len(usados)} videos ({resumen}): {', '.join(usados)}. Segmentación y separación como «{p.id}». "
            "Falta validar con conteos a mano (python -m fishcounter.validar).")
    try:
        ruta = pf.guardar_como(p2, a.nuevo, a.nombre or f"{p.nombre} (calibrado)", pf.canal_de(p.id, a.perfiles),
                               a.perfiles, estado="parcial", nota=nota)
    except pf.PerfilInvalido as e:
        print(f"\nNo se guardó: {e}", file=sys.stderr)
        return 3
    print(f"\nPerfil nuevo: {ruta}  (estado «parcial»). Siguiente paso: validarlo con\n"
          f"  python -m fishcounter.validar conteos.csv --pez {p.id} {a.nuevo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
