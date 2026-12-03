"""Perfiles de pez en el equipo: los de FÁBRICA (con el programa) y los del CLIENTE (con sus datos).

- **De fábrica**: ``perfiles/`` del código (trucha, lubina, carpín, juguete). Sólo lectura: nunca se
  escriben desde la Pi. Al actualizar el programa se reemplazan, sin tocar nada del cliente.
- **Del cliente**: ``<datos>/perfiles/`` (``~/fishcounter_datos/perfiles``), junto a las sesiones. Ahí
  van los perfiles aprendidos en vivo (``pez_p001.json``...), la zona analizada del equipo (una copia del
  canal, ``canal_pi5.json``) y, en ``versiones/``, la versión anterior de cada perfil cada vez que se
  vuelve a aprender.

Un archivo del cliente con el mismo nombre que uno de fábrica manda sobre él (así la zona analizada
ajustada en la Pi queda en los datos y no en el código).

«Aprender los peces» con un perfil de fábrica crea uno del cliente (con un código ``p001``, ``p002``...
que no cambia aunque se renombre); con uno del cliente, lo actualiza y guarda antes la versión anterior.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from ..core import perfil as pf

LARGO_NOMBRE = 32                             # letras como máximo en el nombre de un perfil
TALLAS = ("4-7 cm", "7-10 cm")                # nombres sugeridos al renombrar (rangos de talla)
PEZ_NUEVO = "trucha"                          # «Crear nuevo perfil de pez» parte de este (de fábrica)


class Almacen:
    def __init__(self, datos: str | Path, canal: str | None = None, fabrica: Path = pf.CARPETA):
        """``canal``: el de la instalación (con la cámara, ``pi5``) para cualquier pez; None = el de cada pez."""
        self.propia = Path(datos) / "perfiles"
        self.fabrica = Path(fabrica)
        self.canal = canal

    # ------------------------------------------------------------------ lectura
    def _ruta(self, nombre: str) -> Path | None:
        for carpeta in (self.propia, self.fabrica):
            r = carpeta / nombre
            if r.exists():
                return r
        return None

    def es_fabrica(self, id_: str) -> bool:
        return not (self.propia / f"pez_{id_}.json").exists()

    def existe(self, id_: str) -> bool:
        return self._ruta(f"pez_{id_}.json") is not None

    def _canal(self, canal: str) -> dict:
        r = self._ruta(f"canal_{canal}.json")
        if r is None:
            raise pf.PerfilInvalido(f"No existe el canal «{canal}»")
        return pf._leer(r)

    def cargar(self, id_: str) -> pf.Perfil:
        r = self._ruta(f"pez_{id_}.json")
        if r is None:
            raise pf.PerfilInvalido(f"No existe el perfil «{id_}»")
        pez = pf._leer(r)
        canal = self.canal or pez["canal"]
        return pf.armar(pez, self._canal(canal), canal)

    def lista(self) -> list[dict]:
        """Los perfiles de pez: primero los del cliente (por fecha de creación), después los de fábrica
        (en su orden). Cada uno: id, nombre, fabrica (bool), aprendido (fecha ISO o "")."""
        propios = [pf._leer(r) for r in sorted(self.propia.glob("pez_*.json"))] if self.propia.exists() else []
        ids = {d["id"] for d in propios}
        fabrica = [d for d in (pf._leer(r) for r in sorted(self.fabrica.glob("pez_*.json"))) if d["id"] not in ids]
        fabrica.sort(key=lambda d: (d.get("orden", 99), d["nombre"]))
        return ([dict(id=d["id"], nombre=d["nombre"], fabrica=False, aprendido=d.get("aprendido", "")) for d in propios]
                + [dict(id=d["id"], nombre=d["nombre"], fabrica=True, aprendido="") for d in fabrica])

    def versiones(self, id_: str) -> list[Path]:
        """Versiones anteriores guardadas de un perfil del cliente, de la más nueva a la más vieja."""
        d = self.propia / "versiones"
        return sorted(d.glob(f"pez_{id_}_*.json"), reverse=True) if d.exists() else []

    # ------------------------------------------------------------------ escritura (sólo en la carpeta propia)
    def _escribir(self, nombre: str, d: dict) -> Path:
        self.propia.mkdir(parents=True, exist_ok=True)
        d["version_esquema"] = pf.VERSION_ESQUEMA
        ruta = self.propia / nombre
        pf._escribir(ruta, d)
        return ruta

    def guardar_roi(self, p: pf.Perfil, roi: dict) -> pf.Perfil:
        """Guarda la zona analizada en el canal del EQUIPO (copia del cliente) y devuelve el perfil con ella.

        El canal de FCDataZJU (el del dataset) no se cambia (PerfilInvalido).
        """
        canal = p.canal
        if canal in pf.CANALES_FIJOS:
            raise pf.PerfilInvalido(f"El canal «{canal}» es el del dataset: su zona analizada no se cambia")
        roi = {k: int(roi[k]) for k in pf.ROI}
        pf.validar({**p.valores, **roi})
        d = self._canal(canal)
        d["valores"].update(roi)
        self._escribir(f"canal_{canal}.json", d)
        # Si el pez del cliente guardaba su propia zona (de versiones anteriores), se quita: la del canal manda
        r = self.propia / f"pez_{p.id}.json"
        if r.exists():
            pez = pf._leer(r)
            if any(k in pez["valores"] for k in pf.ROI):
                for k in pf.ROI:
                    pez["valores"].pop(k, None)
                self._escribir(r.name, pez)
        return self.cargar(p.id)

    def _ruta_version(self, id_: str) -> Path:
        """Archivo nuevo en ``versiones/``; nunca pisa otro (dos en el mismo segundo llevan -00, -01...)."""
        d = self.propia / "versiones"
        d.mkdir(parents=True, exist_ok=True)
        ts = f"{datetime.now():%Y%m%d-%H%M%S}"
        return next(r for r in (d / f"pez_{id_}_{ts}-{n:02d}.json" for n in range(100)) if not r.exists())

    def _nuevo_id(self) -> str:
        usados = {d["id"] for d in self.lista()}
        return next(f"p{n:03d}" for n in range(1, 10000) if f"p{n:03d}" not in usados)

    def guardar_aprendido(self, p: pf.Perfil, valores: dict, nota: str) -> pf.Perfil:
        """Guarda lo aprendido en vivo. Perfil del cliente: se actualiza (antes se guarda su versión
        anterior en ``versiones/``). De fábrica: se crea uno del cliente con el mismo nombre."""
        q = p.con(**valores)
        canal = p.canal
        v = pf.valores_de_pez(q, self._canal(canal)["valores"])
        for k in pf.ROI:                      # la zona es del equipo (canal), no del pez
            v.pop(k, None)
        ahora = datetime.now()
        if self.es_fabrica(p.id):
            id_ = self._nuevo_id()
            nombre = re.sub(r"\s*\(.*\)\s*$", "", p.nombre) or p.nombre     # «Trucha (Oncorhynchus...)» → «Trucha»
            nombres = {x["nombre"] for x in self.lista() if not x["fabrica"]}
            nombre = next(n for n in [nombre] + [f"{nombre} {i}" for i in range(2, 1000)] if n not in nombres)
            d = dict(tipo=pf.PEZ, id=id_, nombre=nombre, canal=canal, base=p.id, orden=50)
        else:
            id_ = p.id
            d = pf._leer(self.propia / f"pez_{id_}.json")
            pf._escribir(self._ruta_version(id_), dict(d))
        d.update(estado="parcial", nota=nota, aprendido=ahora.isoformat(timespec="minutes"), valores=v)
        self._escribir(f"pez_{id_}.json", d)
        return self.cargar(id_)

    # ------------------------------------------------------------------ pantalla «Perfiles de pez»
    def nombre_libre(self, desde: str) -> str:
        """Nombre propuesto para un perfil nuevo a partir de ``desde``: «Trucha», o «Trucha 2»... si ya existe."""
        base = self._base(self.cargar(desde).nombre)
        nombres = {x["nombre"].casefold() for x in self.lista()}
        return next(n for n in [base] + [f"{base} {i}" for i in range(2, 1000)] if n.casefold() not in nombres)

    def nuevo(self, desde: str, nombre: str | None = None) -> pf.Perfil:
        """Perfil del cliente NUEVO a partir de otro (de fábrica o del cliente), «sin aprender»: sus valores
        son el punto de partida hasta que aprenda los peces. Sin ``nombre``, el de ``nombre_libre``."""
        origen = self.cargar(desde)
        if nombre is None:
            nombre = self.nombre_libre(desde)
        else:
            problema = self.problema_nombre(nombre)
            if problema:
                raise pf.PerfilInvalido(problema)
            nombre = self.limpiar_nombre(nombre)
        canal = origen.canal
        v = pf.valores_de_pez(origen, self._canal(canal)["valores"])
        for k in pf.ROI:
            v.pop(k, None)
        id_ = self._nuevo_id()
        d = dict(tipo=pf.PEZ, id=id_, nombre=nombre, canal=canal, base=desde, orden=50, estado="sin_calibrar",
                 nota=f"Creado a partir de «{origen.nombre}» el {datetime.now():%Y-%m-%d %H:%M}; sin aprender.",
                 aprendido="", valores=v)
        self._escribir(f"pez_{id_}.json", d)
        return self.cargar(id_)

    @staticmethod
    def _base(nombre: str) -> str:
        """«Trucha (Oncorhynchus mykiss)», «Trucha 2» o «Trucha 4-7 cm» → «Trucha»."""
        b = re.sub(r"\s*\(.*\)\s*$", "", nombre) or nombre
        b = re.sub(r"\s+\d+(\s*-\s*\d+\s*cm)?$", "", b, flags=re.I)
        return b.strip() or nombre

    @staticmethod
    def limpiar_nombre(nombre: str) -> str:
        return " ".join(nombre.split())

    def problema_nombre(self, nombre: str, id_: str | None = None) -> str:
        """Por qué no sirve ``nombre`` para el perfil ``id_`` ("" si sirve)."""
        n = self.limpiar_nombre(nombre)
        if not n:
            return "Escriba un nombre"
        if len(n) > LARGO_NOMBRE:
            return f"El nombre es muy largo (máximo {LARGO_NOMBRE} letras)"
        if any(x["nombre"].casefold() == n.casefold() for x in self.lista() if x["id"] != id_):
            return f"Ya hay un perfil llamado «{n}»"
        return ""

    def sugerencias(self, id_: str, propio: bool = True) -> list[str]:
        """Nombres por rango de talla («Trucha 4-7 cm»...) que todavía no usa otro perfil. ``propio=False``:
        para un perfil nuevo a partir de ``id_`` (el nombre de ``id_`` tampoco vale)."""
        base = self._base(self.cargar(id_).nombre)
        return [n for n in (f"{base} {t}" for t in TALLAS)
                if len(n) <= LARGO_NOMBRE and not self.problema_nombre(n, id_ if propio else None)]

    def renombrar(self, id_: str, nombre: str) -> pf.Perfil:
        """Cambia el nombre de un perfil del cliente (el código ``p001`` no cambia). No crea una versión:
        el nombre no es algo aprendido. Los de fábrica no se renombran (PerfilInvalido)."""
        if self.es_fabrica(id_):
            raise pf.PerfilInvalido("Los perfiles de fábrica no se renombran")
        problema = self.problema_nombre(nombre, id_)
        if problema:
            raise pf.PerfilInvalido(problema)
        r = self.propia / f"pez_{id_}.json"
        d = pf._leer(r)
        d["nombre"] = self.limpiar_nombre(nombre)
        self._escribir(r.name, d)
        return self.cargar(id_)

    def copiar(self, id_: str) -> pf.Perfil:
        """Copia exacta de un perfil (con lo que aprendió) como perfil del cliente nuevo, llamada
        «<nombre> copia» («copia 2», «copia 3»... si ya existe). De uno de fábrica se quita el nombre
        científico: «Trucha (Oncorhynchus mykiss)» → «Trucha copia»."""
        origen = self.cargar(id_)
        base = re.sub(r"\s*\(.*\)\s*$", "", origen.nombre) or origen.nombre
        nombres = {x["nombre"].casefold() for x in self.lista()}
        for i in range(1, 1000):
            sufijo = " copia" if i == 1 else f" copia {i}"
            nombre = base[:LARGO_NOMBRE - len(sufijo)].rstrip() + sufijo
            if nombre.casefold() not in nombres:
                break
        canal = origen.canal
        v = pf.valores_de_pez(origen, self._canal(canal)["valores"])
        for k in pf.ROI:
            v.pop(k, None)
        id_nuevo = self._nuevo_id()
        d = dict(tipo=pf.PEZ, id=id_nuevo, nombre=nombre, canal=canal, base=id_, orden=50, estado=origen.estado,
                 nota=f"Copia de «{origen.nombre}» del {datetime.now():%Y-%m-%d %H:%M}.",
                 aprendido=origen.aprendido, valores=v)
        self._escribir(f"pez_{id_nuevo}.json", d)
        return self.cargar(id_nuevo)

    def eliminar(self, id_: str) -> Path:
        """Mueve un perfil del cliente a la papelera (``eliminados/``): no se borra del todo. Sus versiones
        anteriores se quedan. Los de fábrica no se eliminan (PerfilInvalido)."""
        if self.es_fabrica(id_):
            raise pf.PerfilInvalido("Los perfiles de fábrica no se eliminan")
        destino = self.propia / "eliminados" / f"pez_{id_}_{datetime.now():%Y%m%d-%H%M%S}.json"
        destino.parent.mkdir(parents=True, exist_ok=True)
        (self.propia / f"pez_{id_}.json").replace(destino)
        return destino

    def volver_a_version(self, id_: str) -> pf.Perfil:
        """Vuelve a la última versión guardada. La actual pasa a ser una versión más (se puede deshacer
        volviendo otra vez)."""
        v = self.versiones(id_)
        if self.es_fabrica(id_) or not v:
            raise pf.PerfilInvalido("Este perfil no tiene una versión anterior")
        actual = self.propia / f"pez_{id_}.json"
        anterior = v[0]
        d = pf._leer(anterior)
        pf.armar(d, self._canal(self.canal or d["canal"]), self.canal or d["canal"])   # que sea válida
        hoy = pf._leer(actual)
        guardada = self._ruta_version(id_)
        pf._escribir(guardada, hoy)                          # la que había queda como versión...
        d["nombre"] = hoy["nombre"]                          # (el nombre no vuelve atrás)
        self._escribir(actual.name, d)                       # ...y la anterior vuelve a ser la actual
        anterior.unlink()
        return self.cargar(id_)
