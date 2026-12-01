"""Validación: compara el conteo automático con conteos hechos a mano.

    python -m fishcounter.validar conteos.xlsx --carpeta datos_juguete --pez juguete juguete_cal
    python -m fishcounter.validar conteos.csv --pez juguete --salida resultados.csv

La tabla (CSV o XLSX, primera hoja) necesita una fila de títulos con:
- una columna del video («Video»): su ruta, su nombre o una parte única del nombre (p. ej. 17-21-02);
- una columna del conteo a mano: la que diga «real» o «mano», o la que se indique con --columna.
Las filas sin un número en el conteo a mano se omiten.

Con varios perfiles se comparan lado a lado (p. ej. antes y después de calibrar). Los videos de
validación NO deben ser los mismos que se usaron para calibrar: si no, el error sale optimista.
"""
from __future__ import annotations

import argparse
import csv
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from .calibrar import EXTENSIONES
from .cli import contar
from .core import perfil as pf

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _leer_xlsx(ruta: Path) -> list[list[str]]:
    """Primera hoja de un .xlsx como filas de texto (sin librerías extra)."""
    with zipfile.ZipFile(ruta) as z:
        textos = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(_NS + "si"):
                textos.append("".join(t.text or "" for t in si.iter(_NS + "t")))
        hoja = sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))[0]
        filas = []
        for fila in ET.fromstring(z.read(hoja)).iter(_NS + "row"):
            celdas = {}
            for c in fila.findall(_NS + "c"):
                ref = "".join(ch for ch in c.get("r", "") if ch.isalpha())
                col = 0
                for ch in ref:
                    col = col * 26 + ord(ch.upper()) - 64
                v = c.find(_NS + "v")
                val = "" if v is None else (v.text or "")
                if c.get("t") == "s" and val:
                    val = textos[int(val)]
                elif c.get("t") == "inlineStr":
                    val = "".join(t.text or "" for t in c.iter(_NS + "t"))
                celdas[col - 1] = val.strip()
            if celdas:
                filas.append([celdas.get(i, "") for i in range(max(celdas) + 1)])
        return filas


def leer_tabla(ruta: Path) -> list[list[str]]:
    if ruta.suffix.lower() == ".xlsx":
        return _leer_xlsx(ruta)
    texto = ruta.read_text(encoding="utf-8-sig")
    dialecto = csv.Sniffer().sniff(texto.splitlines()[0], delimiters=",;\t")
    return [[c.strip() for c in f] for f in csv.reader(texto.splitlines(), dialecto) if any(f)]


def columnas(titulos: list[str], columna: str | None) -> tuple[int, int]:
    """(índice del video, índice del conteo a mano)."""
    bajos = [t.lower() for t in titulos]
    i_video = next((i for i, t in enumerate(bajos) if "video" in t), 0)
    if columna:
        if columna.lower() not in bajos:
            raise SystemExit(f"No hay una columna «{columna}». Columnas: {', '.join(titulos)}")
        return i_video, bajos.index(columna.lower())
    i_real = next((i for i, t in enumerate(bajos) if "real" in t or "mano" in t), None)
    if i_real is None:
        raise SystemExit(f"No sé qué columna es el conteo a mano; use --columna. Columnas: {', '.join(titulos)}")
    return i_video, i_real


def buscar_video(texto: str, carpetas: list[Path]) -> tuple[Path | None, str]:
    """(ruta, '') o (None, motivo). Acepta una ruta o una parte única del nombre."""
    if Path(texto).is_file():
        return Path(texto), ""
    hallados = sorted({q for c in carpetas for q in c.rglob("*")
                       if q.suffix.lower() in EXTENSIONES and texto.lower() in q.name.lower()})
    if len(hallados) == 1:
        return hallados[0], ""
    return None, "no se encontró" if not hallados else f"{len(hallados)} videos coinciden"


def _numero(s: str) -> int | None:
    try:
        x = float(s.replace(",", "."))
    except ValueError:
        return None
    return int(round(x)) if x >= 0 else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m fishcounter.validar", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tabla", type=Path, help="CSV o XLSX con los conteos a mano")
    ap.add_argument("--pez", nargs="+", required=True, help="uno o más perfiles a comparar")
    ap.add_argument("--carpeta", type=Path, action="append",
                    help="dónde buscar los videos (por defecto, la carpeta de la tabla)")
    ap.add_argument("--columna", help="título de la columna del conteo a mano")
    ap.add_argument("--giro", default="auto", choices=["auto", "0", "90", "270"])
    ap.add_argument("--salida", type=Path, help="guardar los resultados en un CSV")
    ap.add_argument("--perfiles", type=Path, default=pf.CARPETA, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)

    filas = leer_tabla(a.tabla)
    if len(filas) < 2:
        raise SystemExit("La tabla no tiene filas de datos")
    iv, ir = columnas(filas[0], a.columna)
    carpetas = a.carpeta or [a.tabla.resolve().parent]
    perfiles = [pf.cargar(i, a.perfiles) for i in a.pez]

    casos = []
    for f in filas[1:]:
        nombre = f[iv] if iv < len(f) else ""
        real = _numero(f[ir]) if ir < len(f) else None
        if not nombre or real is None:
            continue
        ruta, motivo = buscar_video(nombre, carpetas)
        if ruta is None:
            print(f"  {nombre}: se omite ({motivo})")
            continue
        casos.append((nombre, ruta, real))
    if not casos:
        raise SystemExit("Ningún video de la tabla tiene conteo a mano y archivo")

    resultados = {p.id: [] for p in perfiles}
    for nombre, ruta, real in casos:
        for p in perfiles:
            try:
                n = contar(str(ruta), p, a.giro).conteo.total
            except (SystemExit, Exception) as e:          # p. ej. tamaño distinto al del perfil
                print(f"  {nombre} con «{p.id}»: no se pudo contar ({e})")
                n = None
            resultados[p.id].append(n)

    ancho = max(len(c[0]) for c in casos) + 2
    print("\n" + "Video".ljust(ancho) + "A mano" + "".join(f"{p.id:>16}" for p in perfiles))
    for j, (nombre, _, real) in enumerate(casos):
        celdas = []
        for p in perfiles:
            n = resultados[p.id][j]
            celdas.append(f"{'—':>16}" if n is None else f"{n:>8} ({n - real:+d})".rjust(16))
        print(nombre.ljust(ancho) + f"{real:>6}" + "".join(celdas))

    print("\nResumen (sólo videos contados):")
    resumen = {}
    for p in perfiles:
        pares = [(n, r) for n, (_, _, r) in zip(resultados[p.id], casos) if n is not None]
        if not pares:
            continue
        tot_a, tot_r = sum(n for n, _ in pares), sum(r for _, r in pares)
        mae = sum(abs(n - r) for n, r in pares) / len(pares)
        exactos = sum(n == r for n, r in pares)
        err_total = (tot_a - tot_r) / tot_r * 100 if tot_r else float("nan")
        resumen[p.id] = dict(videos=len(pares), real=tot_r, automatico=tot_a, error_total_pct=err_total,
                             error_medio_abs=mae, exactos=exactos)
        print(f"  {p.id}: {tot_a} contados de {tot_r} reales (error total {err_total:+.1f} %), "
              f"error medio por video {mae:.1f} peces, {exactos} de {len(pares)} videos exactos")

    if a.salida:
        with open(a.salida, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["video", "archivo", "a_mano"] + [p.id for p in perfiles])
            for j, (nombre, ruta, real) in enumerate(casos):
                w.writerow([nombre, str(ruta), real] + ["" if resultados[p.id][j] is None else resultados[p.id][j]
                                                        for p in perfiles])
        print(f"\nResultados en {a.salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
