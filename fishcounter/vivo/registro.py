"""El conteo en vivo y su registro en disco (una carpeta por sesión)."""
from __future__ import annotations

import csv
import json
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from ..core import perfil as pf
from ..core.motor import Conteo, Motor


class Contador:
    """Estima el fondo con los primeros cuadros y luego pasa cada cuadro al Motor.

    El fondo se guarda para el cuadro COMPLETO (``fondo_completo``) y se recorta a la ROI: así la ROI
    se puede detectar con él (``al_estimar``) o cambiar después sin volver a estimarlo. La mediana de los
    cuadros completos recortada es igual a la mediana de los cuadros recortados: cuenta lo mismo.
    """

    def __init__(self, p: pf.Perfil, cuadros_fondo: int, al_estimar=None, fondo: np.ndarray | None = None):
        """``fondo``: un fondo ya estimado (el de la calibración) del cuadro completo; se cuenta desde el
        primer cuadro, sin estimarlo otra vez."""
        self.p, self.n_fondo = p, max(cuadros_fondo, 5)
        self.motor: Motor | None = None
        self.muestras: list[np.ndarray] = []
        self.fondo_completo: np.ndarray | None = None
        self.al_estimar = al_estimar          # (fondo_completo) -> Perfil | None: puede cambiar la ROI
        self.previo = Conteo()                # lo contado antes de reestimar el fondo
        self.cuadros = 0                      # cuadros contados (sin los del fondo)
        if fondo is not None:
            self.fondo_completo = np.asarray(fondo, np.float32)
            self.motor = Motor(p, np.ascontiguousarray(self.fondo_completo[p.recorte]))

    @property
    def progreso_fondo(self) -> float:
        return len(self.muestras) / self.n_fondo

    @property
    def conteo(self) -> Conteo:
        c = self.motor.conteo if self.motor else Conteo()
        return Conteo(self.previo.confirmados + c.confirmados, self.previo.recuperados + c.recuperados,
                      c.pendientes)

    def nuevo_fondo(self):
        """Vuelve a estimar el fondo; lo ya contado se conserva (con la decisión definitiva)."""
        if self.motor:
            c = self.motor.finalizar()
            self.previo = Conteo(self.previo.confirmados + c.confirmados, self.previo.recuperados + c.recuperados)
        self.motor, self.muestras = None, []

    def finalizar(self) -> Conteo:
        """Conteo definitivo: revisa otra vez las trayectorias con todo lo visto (como con un video)."""
        if self.motor:
            self.nuevo_fondo()
        return self.previo

    def cambiar_perfil(self, q: pf.Perfil):
        """Otro perfil (p. ej. otra ROI). Lo contado se conserva; si ya hay fondo, sólo se recorta de nuevo."""
        if self.motor:
            c = self.motor.finalizar()
            self.previo = Conteo(self.previo.confirmados + c.confirmados, self.previo.recuperados + c.recuperados)
            self.motor = Motor(q, np.ascontiguousarray(self.fondo_completo[q.recorte]))
        self.p = q

    def procesar(self, f: np.ndarray):
        if self.motor is None:
            self.muestras.append(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY))
            if len(self.muestras) >= self.n_fondo:
                # Igual que estimar_fondo (core/video.py): mediana temporal de fondo_cuadros cuadros repartidos
                n = min(self.p.fondo_cuadros, len(self.muestras))
                idx = np.linspace(0, len(self.muestras) - 1, n).astype(int)
                self.fondo_completo = np.median(np.stack([self.muestras[i] for i in idx]), axis=0).astype(np.float32)
                self.muestras = []
                if self.al_estimar:
                    q = self.al_estimar(self.fondo_completo)
                    if q is not None:
                        self.p = q
                self.motor = Motor(self.p, np.ascontiguousarray(self.fondo_completo[self.p.recorte]))
            return None
        self.cuadros += 1
        return self.motor.procesar(self.motor.siguiente, f)


class Sesion:
    """Carpeta ``<datos>/sesiones/AAAA-MM-DD_HH-MM-SS`` con:

    - ``conteo.csv``: una fila cada vez que cambia el conteo (hora, cuadro, confirmados, recuperados).
    - ``sesion.json``: resumen (perfil, cámara, eventos, grabaciones y conteo final). Se reescribe
      cada minuto, así que sobrevive a un corte de luz.
    - las grabaciones de video hechas durante la sesión.
    """
    COLUMNAS = ["hora", "segundos", "cuadro", "confirmados", "recuperados", "total", "cambio"]

    def __init__(self, raiz: Path, info: dict):
        self.inicio = datetime.now()
        self.t0 = time.monotonic()
        base = Path(raiz).expanduser() / "sesiones" / self.inicio.strftime("%Y-%m-%d_%H-%M-%S")
        base.parent.mkdir(parents=True, exist_ok=True)
        # Dos sesiones en el mismo segundo («Resetear conteo» dos veces): carpetas distintas, nunca la misma
        for n in range(1, 1000):
            self.dir = base if n == 1 else base.with_name(f"{base.name}_{n}")
            try:
                self.dir.mkdir()
                break
            except FileExistsError:
                continue
        self._f = open(self.dir / "conteo.csv", "w", newline="", encoding="utf-8")
        self._csv = csv.writer(self._f)
        self._csv.writerow(self.COLUMNAS)
        self._f.flush()
        self.info = dict(info)
        self.eventos: list[dict] = []
        self.grabaciones: list[dict] = []
        self.ultimo = Conteo()
        self.final: dict | None = None
        self._guardado = 0.0
        self.guardar()

    @property
    def segundos(self) -> float:
        return time.monotonic() - self.t0

    def evento(self, texto: str):
        self.eventos.append(dict(hora=datetime.now().isoformat(timespec="seconds"), evento=texto))
        self.guardar()

    def registrar(self, cuadro: int, c: Conteo):
        """Escribe una fila si el conteo cambió. Un pez recuperado puede volver a descartarse
        (si luego aparece su trayectoria): por eso ``cambio`` puede ser negativo."""
        if (c.confirmados, c.recuperados) != (self.ultimo.confirmados, self.ultimo.recuperados):
            self._csv.writerow([datetime.now().isoformat(timespec="milliseconds"), f"{self.segundos:.2f}",
                                cuadro, c.confirmados, c.recuperados, c.total, c.total - self.ultimo.total])
            self._f.flush()
            self.ultimo = c
        if time.monotonic() - self._guardado > 60:
            self.guardar()

    def resumen(self) -> dict:
        return dict(inicio=self.inicio.isoformat(timespec="seconds"), duracion_s=round(self.segundos, 1),
                    conteo_en_vivo=dict(confirmados=self.ultimo.confirmados, recuperados=self.ultimo.recuperados,
                                        total=self.ultimo.total),
                    conteo_final=self.final, **self.info, eventos=self.eventos, grabaciones=self.grabaciones)

    def guardar(self):
        tmp = self.dir / "sesion.tmp"
        tmp.write_text(json.dumps(self.resumen(), indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.dir / "sesion.json")
        self._guardado = time.monotonic()

    def cerrar(self, final: Conteo, **extra) -> Path:
        self.final = dict(confirmados=final.confirmados, recuperados=final.recuperados, total=final.total)
        self.info.update(extra, fin=datetime.now().isoformat(timespec="seconds"))
        self.guardar()
        self._f.close()
        return self.dir
