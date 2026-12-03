"""«Aprender los peces» en vivo: calibración automática del movimiento y la talla mientras se cuenta.

El cliente deja pasar peces como siempre (solos o en grupo) 1-2 minutos. Mientras tanto se guardan las
cajas que el conteo YA detecta en cada cuadro (no cuesta nada extra); al pulsar «Calcular» se ejecuta
``core/autocalibracion.py`` en otro hilo, y el resultado se puede guardar como un perfil nuevo.

Los cuadros perdidos (la cola llena) cortan la secuencia: así nunca se toma por «cuadro siguiente» uno
que en realidad está dos o más cuadros después.
"""
from __future__ import annotations

import math
import re
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from ..core import perfil as pf
from ..core.autocalibracion import DireccionIncorrecta, autocalibrar, sentido
from ..core.calibracion import MIN_PARES, MIN_TERNAS, DatosInsuficientes

SUGERIDO_S = 90                               # segundos de peces que se recomiendan
MINIMO_S = 10                                 # antes de esto «Calcular» no está disponible


class Aprendizaje:
    """Estados: («esperando» →) «recolectando» → «calculando» → «listo» (resultado) o «error» (mensaje).

    Con ``empezar=False`` espera a ``comenzar()``: el cliente lee las instrucciones con calma y el tiempo
    empieza a correr cuando pulsa «Comenzar a aprender» (no mientras lee).
    """

    def __init__(self, p: pf.Perfil, empezar: bool = True):
        self.p = p
        self.estado = "recolectando" if empezar else "esperando"
        self.t0 = time.monotonic()
        self.cajas: dict[int, np.ndarray] = {}
        self.k = 0
        self.perdidos_previos: int | None = None
        self.detecciones = 0
        self.valores: dict | None = None
        self.filas: list[tuple[str, str]] = []
        self.avisos: list[str] = []
        self.error = ""
        self.titulo_error = ""                # «Faltan peces», «Sentido al revés»...
        self.avance = None                    # 0-1: cuánto de lo necesario había al faltar peces
        self.detalle: list[tuple[str, str]] = []   # los números (para el técnico; quedan en la nota)
        self.resumen = ""
        self._hilo: threading.Thread | None = None

    @property
    def segundos(self) -> float:
        return 0.0 if self.estado == "esperando" else time.monotonic() - self.t0

    def comenzar(self):
        """El cliente pulsó «Comenzar a aprender»: desde ahora se guardan los cuadros y corre el tiempo."""
        if self.estado == "esperando":
            self.t0 = time.monotonic()
            self.estado = "recolectando"

    @property
    def cuadros(self) -> int:
        return len(self.cajas)

    def agregar(self, dets: np.ndarray, perdidos: int):
        """Desde el hilo del conteo, con cada cuadro contado. ``perdidos``: total de la fuente hasta ahora."""
        if self.estado != "recolectando":
            return
        if self.perdidos_previos is not None and perdidos > self.perdidos_previos:
            self.k += perdidos - self.perdidos_previos           # hueco: los perdidos ocupan su lugar
        self.perdidos_previos = perdidos
        self.cajas[self.k] = np.asarray(dets, float)[:, :4].copy()
        self.detecciones += len(dets)
        self.k += 1

    def calcular(self):
        """Lanza el cálculo en otro hilo (unos segundos); el conteo y la pantalla siguen."""
        if self.estado not in ("recolectando", "error"):
            return
        self.estado = "calculando"
        self._hilo = threading.Thread(target=self._calcular, name="aprender", daemon=True)
        self._hilo.start()

    def esperar(self, s: float = 60):
        if self._hilo:
            self._hilo.join(s)

    def seguir(self):
        """Tras un error por falta de datos: seguir juntando cuadros (se conservan los de antes)."""
        if self.estado == "error":
            self.estado = "recolectando"

    def _calcular(self):
        p = self.p
        try:
            valores, inf, avisos = autocalibrar([dict(self.cajas)], p)
            q = p.con(**valores)
        except DireccionIncorrecta as e:
            self.titulo_error = "Los peces van al revés"
            self.error = ("El contador espera los peces en el otro sentido. Avise al técnico: hay que cambiar "
                          f"«Sentido de los peces» en la configuración avanzada. (Detalle: van {sentido(e.dx, e.dy)}.)")
            self.estado = "error"
            return
        except DatosInsuficientes as e:
            self.titulo_error = "Faltan peces"
            if e.pares is not None and e.ternas is not None:
                self.avance = min(1.0, e.pares / MIN_PARES, e.ternas / MIN_TERNAS)
            falta = f" Lleva más o menos el {self.avance:.0%} de lo necesario." if self.avance is not None else ""
            self.error = ("Todavía pasaron pocos peces para aprender." + falta + " Pulse «Seguir aprendiendo», "
                          "deje pasar más peces y vuelva a pulsar «Calcular».")
            self.estado = "error"
            return
        except Exception as e:                # nunca debe tumbar la interfaz
            self.titulo_error = "No se pudo calcular"
            self.error = f"Algo falló al calcular. Pruebe otra vez; si sigue, avise al técnico. (Detalle: {e})"
            self.estado = "error"
            return
        self.valores = valores
        # Los valores que quedaron en un límite del perfil: un aviso simple (el detalle va en la nota)
        self.avisos = (["Algunos valores quedaron en el límite permitido. Si después el conteo no sale bien, "
                        "avise al técnico."] if avisos else [])
        self.resumen = f"{inf.pares} pares y {inf.ternas} ternas; {inf.vistas:.1f} vistas por pez"
        if avisos:
            self.resumen += "; en el límite: " + "; ".join(avisos)
        # Para el cliente, sólo si salió bien; los números quedan en ``detalle`` y en la nota del perfil
        self.filas = [("Hacia dónde van los peces", "correcto  ✓"), ("Tamaño de los peces", "aprendido  ✓"),
                      ("Velocidad al pasar", "aprendida  ✓")]
        self.detalle = [
            ("Dirección", f"{sentido(inf.dx, inf.dy)}  ✓"),
            ("Avance por cuadro", f"{q.salto(350, 360) / p.fx:.0f} px  (antes {p.salto(350, 360) / p.fx:.0f})"),
            ("Tamaño típico", f"{math.exp(q.pob_w) / p.fx:.0f} × {math.exp(q.pob_h) / p.fy:.0f} px  "
                              f"(antes {math.exp(p.pob_w) / p.fx:.0f} × {math.exp(p.pob_h) / p.fy:.0f})"),
            ("Vistas por pez", f"{inf.vistas:.1f}  (antes {p.vistas_por_pez:.1f})"),
            ("Datos usados", f"{inf.pares} pares · {inf.ternas} ternas"),
        ]
        self.estado = "listo"

    def nota(self, hoy: datetime | None = None) -> str:
        """Texto que queda en el perfil: cuándo y con qué se aprendió."""
        p, hoy = self.p, hoy or datetime.now()
        return (f"Movimiento y talla aprendidos en vivo el {hoy:%Y-%m-%d %H:%M} desde «{p.id}» "
                f"({self.cuadros} cuadros, {self.resumen}). Segmentación y separación como «{p.id}». "
                "Falta validar con un lote contado a mano.")

    def guardar(self, carpeta: Path = pf.CARPETA) -> pf.Perfil:
        """(En la PC.) Guarda el resultado como perfil NUEVO (estado «parcial») y lo devuelve. El de partida no cambia."""
        if self.estado != "listo":
            raise RuntimeError("No hay resultado que guardar")
        p, hoy = self.p, datetime.now()
        base = re.sub(r"_auto\d*$", "", p.id)
        existentes = {i for i, _ in pf.disponibles(carpeta)}
        id_ = next(f"{base}_auto{n if n > 1 else ''}" for n in range(1, 1000)
                   if f"{base}_auto{n if n > 1 else ''}" not in existentes)
        nombre = re.sub(r"\s*\(auto[^)]*\)$", "", p.nombre) + f" (auto {hoy:%d/%m %H:%M})"
        pf.guardar_como(p.con(**self.valores), id_, nombre, p.canal or pf.canal_de(p.id, carpeta), carpeta,
                        estado="parcial", nota=self.nota(hoy))
        return pf.cargar(id_, carpeta, p.canal or None)
