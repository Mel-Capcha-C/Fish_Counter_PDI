"""Conteo en vivo: lee la cámara, cuenta, graba, registra y dibuja.

Hilos:
- cámara (``fuentes``): lee los cuadros y los deja en una cola; también los pasa a la grabadora.
- conteo (``App._contar``): saca cada cuadro de la cola, EN ORDEN y sin saltarse ninguno, lo cuenta y
  publica una «instantánea» (último cuadro, detecciones y conteo).
- principal: botones, teclas y dibujo de la pantalla. Sólo LEE la instantánea, así que el video no
  espera al conteo y el conteo no espera al dibujo.
Las acciones (nueva sesión, fondo, ajustes...) toman el mismo cerrojo que el conteo de un cuadro:
nunca cambian el contador a medias.

Recorrido del cliente:
- «inicio»: sin video. «Comenzar conteo» → (si el equipo nunca se calibró, se sugiere «Calibrar») →
  «revisando» 2-3 s con el fondo guardado (objeto quieto o luz distinta → «aviso_canal») → «contando».
- «Calibrar»: tutorial de 4 pasos (imagen y exposición, fondo del canal vacío, zona analizada, aprender
  los peces). Al terminar guarda el fondo, el perfil aprendido y la fecha de la calibración.
- «Configuración avanzada»: ajustes de cámara y perfil, ROI a mano, volver a estimar el fondo, salir.
La cámara funciona siempre (la imagen está lista y la exposición estable); sólo se cuenta en «contando»
y durante la calibración.
"""
from __future__ import annotations

import argparse
import queue
import signal
import sys
import threading
import time
import traceback
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from .. import __version__
from ..core import perfil as pf, roi as deteccion_roi
from ..core.motor import Conteo
from . import ajustes as aj, revision as rv, sistema
from .aprender import MINIMO_S, Aprendizaje
from .fuentes import CamaraPi, Captura, Fuente
from .grabadora import Grabadora
from .perfiles import LARGO_NOMBRE, PEZ_NUEVO, Almacen
from .pantalla import FILAS_PERFILES, NARANJA, ROJO, VERDE, Estado, Pantalla, margenes_vista, tamano
from .registro import Contador, Sesion
from .salidas import Ninguna, Ventana, Web, ip_local

SALIR, ERROR, APAGAR = 0, 2, 3               # códigos de salida (el arranque automático los usa)
SIN_IMAGEN_S = 2.0                           # segundos sin cuadros de la cámara para avisar


class App:
    def __init__(self, a: argparse.Namespace, cfg: aj.Configuracion):
        self.a, self.cfg = a, cfg
        # Perfiles de fábrica (código) y del cliente (datos); con la cámara, sobre el canal del equipo
        self.almacen = Almacen(Path(cfg.datos).expanduser(), aj.CANAL if a.fuente == "camara" else None)
        self.p = self._cargar_perfil(cfg.perfil)
        self.pantalla = Pantalla(*self._tamano())
        self.salidas = self._salidas()
        self.grabadora = Grabadora()
        self.fuente: Fuente | None = None
        self.contador: Contador | None = None
        self.sesion: Sesion | None = None
        self.cuadro = self.r = None
        self.ms: float | None = None
        self.mensaje: tuple | None = None
        self.mensaje_hasta = 0.0
        self.borrador: aj.AjustesCamara | None = None
        self.perfil_borrador = cfg.perfil
        self.nitidez_max = 0.0
        self.roi_borrador: dict | None = None          # márgenes en edición (vista de la ROI)
        self.roi_paso = 10
        self.roi_auto_borrador = cfg.roi_auto
        self.roi_detectada: dict | None = None         # última detección automática (con el último fondo)
        self.aprendizaje: Aprendizaje | None = None    # «Aprender los peces» en curso
        self.revisor: rv.Revisor | None = None          # revisión del canal antes de contar
        self.revision: rv.Resultado | None = None       # lo que encontró (vista «aviso_canal»)
        self.paso: int | None = None                    # paso del tutorial «Calibrar»
        self.solo_fondo = False                         # el tutorial sólo para el fondo (desde avanzada)
        self.solo_pez = False                           # sólo «Aprender los peces» (el equipo ya está calibrado)
        self.perfil_sel: str = cfg.perfil               # elegido en «Perfiles de pez»
        self.perfil_pag = 0
        self.nombre_borrador = ""                       # «Renombrar»: lo escrito con el teclado
        self.mayus = True                               # la próxima letra va en mayúscula
        self.nombre_nuevo = False                       # se pone nombre a un perfil por crear
        self.pin_borrador = ""                          # PIN de la configuración avanzada (lo escrito)
        self.volver = "avanzada"                        # adónde vuelven los ajustes y la ROI
        self.camara_previa: aj.AjustesCamara | None = None   # la de antes de «Calibrar» (para cancelar)
        self.roi_previa: dict | None = None             # propuesta de ROI del tutorial antes de «Ajustar a mano»
        self.ultima: tuple | None = None                # (fecha, total) del último conteo terminado
        self.fin_avisado = False
        self.sin_imagen = False               # la cámara dejó de enviar cuadros (ya se avisó)
        self.giro = 0                         # giro aplicado a cada cuadro de la cámara (lo decide el canal)
        self.n_cuadros = 0                    # cuadros recibidos desde que arrancó (columna «cuadro» del CSV)
        self.codigo: int | None = None
        self.cerrojo = threading.RLock()      # un cuadro contado o una acción, nunca a la vez
        self.instantanea: dict = {}           # lo que el dibujo lee; se reemplaza entera (sin cerrojo)
        self.terminado = False                # la fuente terminó y la cola está vacía
        self.error = ""
        self.pantalla_fps: float | None = None
        self._parar = threading.Event()

    # ------------------------------------------------------------------ preparación
    def _tamano(self) -> tuple[int, int]:
        if self.a.pantalla:
            w, h = self.a.pantalla.lower().split("x")
            return int(w), int(h)
        return sistema.tamano_pantalla() or (1920, 1080)

    def _salidas(self) -> list:
        s = []
        if self.a.salida in ("ventana", "ambas"):
            s.append(Ventana(not self.a.no_completa))
        if self.a.salida in ("web", "ambas"):
            s.append(Web(self.a.puerto))
            print(f"Abrir en el navegador: http://{ip_local()}:{self.a.puerto}", flush=True)
        return s or [Ninguna()]

    def _abrir_fuente(self):
        if self.a.fuente == "camara":
            # El giro sale del canal de la instalación: la imagen girada siempre mide lo que el perfil
            self.giro = aj.giro(self.p)
            self.fuente = CamaraPi(*aj.captura(self.p), self.cfg.camara, self.a.cola, self.giro)
        else:
            self.fuente = Captura(self.a.fuente, self.a.cola, self.a.tiempo_real)
        self.fuente.al_llegar = self.grabadora.poner
        self.fuente.iniciar()
        self.fin_avisado = self.terminado = False

    def _publicar(self):
        """Copia para el dibujo lo que necesita del conteo (se llama con el cerrojo tomado)."""
        c = self.contador
        self.instantanea = dict(
            cuadro=self.cuadro, dets=self.r.dets if self.r is not None else None,
            conteo=c.conteo if c else Conteo(),
            progreso=c.progreso_fondo if c is not None and c.motor is None else None)

    # ------------------------------------------------------------------ hilo del conteo
    def _contar(self):
        try:
            while not self._parar.is_set():
                fuente = self.fuente
                try:
                    f = fuente.q.get(timeout=.05)
                except queue.Empty:
                    if fuente.fin and fuente is self.fuente:
                        self.terminado = True
                    continue
                with self.cerrojo:
                    if fuente is not self.fuente:
                        continue              # cuadro de una cámara ya reiniciada
                    if not self._cuadro(f):
                        return
        except Exception:
            self.error = traceback.format_exc()
            self.codigo = ERROR

    def _cuadro(self, f: np.ndarray) -> bool:
        """Un cuadro de la cámara, en orden (con el cerrojo tomado). False si hay que parar."""
        if f.shape[:2] != (self.p.alto, self.p.ancho):
            self.error = (f"La imagen es {f.shape[1]}x{f.shape[0]} y el perfil se calibro para "
                          f"{self.p.ancho}x{self.p.alto}")
            self.codigo = ERROR
            return False
        if self.revisor is not None:
            self.revisor.agregar(f)
        if self.contador is not None:         # sin contador (inicio, ajustes): sólo se muestra
            t = time.perf_counter()
            r = self.contador.procesar(f)
            if r is not None:
                dt = (time.perf_counter() - t) * 1e3
                self.ms = dt if self.ms is None else .9 * self.ms + .1 * dt
                self.r = r
                if self.sesion is not None:   # en la calibración no se registra
                    self.sesion.registrar(self.n_cuadros, self.contador.conteo)
                if self.aprendizaje is not None:
                    self.aprendizaje.agregar(r.dets, self.fuente.perdidos)
        self.cuadro = f
        self.n_cuadros += 1
        self._publicar()
        return True

    def _cargar_perfil(self, id_: str) -> pf.Perfil:
        """Con la cámara, el pez va sobre el canal de la instalación (``pi5``), sea cual sea la especie:
        el tamaño, la zona y el giro son del equipo, no del pez. Con un video, sobre su propio canal."""
        return self.almacen.cargar(id_)

    def _info_camara(self) -> dict | None:
        """Ajustes de la cámara y la orientación APLICADA (para la sesión y las grabaciones)."""
        if self.a.fuente != "camara":
            return None
        cam = self.cfg.camara
        return dict(vars(aj.copiar(cam)), canal=self.p.canal, giro_aplicado=self.giro,
                    sentido=aj.nombre_sentido(self.p, cam.invertido))

    def _info_sesion(self) -> dict:
        return dict(version=__version__, perfil=self.p.id, perfil_estado=self.p.estado, fuente=self.a.fuente,
                    camara=self._info_camara(), roi=self._roi_actual())

    def _roi_actual(self) -> dict:
        return {k: getattr(self.p, k) for k in pf.ROI}

    def _usar_roi(self, q: pf.Perfil, motivo: str):
        """El perfil ya tiene la ROI nueva (guardada): se usa y queda en la sesión."""
        self.p = q
        r = self._roi_actual()
        # como se ve en la pantalla (sin girar)
        texto = " · ".join(f"{n} {r[k]}" for n, k in zip(("izq.", "sup.", "der.", "inf."), margenes_vista(self.giro))) + " px"
        if self.sesion:
            self.sesion.info["roi"] = r
            self.sesion.evento(f"{motivo}: {texto}")
        self._avisar(f"{motivo}: {texto}")

    def _al_estimar(self, fondo: np.ndarray) -> pf.Perfil | None:
        """Con cada fondo nuevo (hilo del conteo): detectar la ROI y, si está activado y cambió, usarla."""
        d = deteccion_roi.detectar(fondo)
        self.roi_detectada = d
        if not self.cfg.roi_auto:
            return None
        if d is None:
            self._avisar("No se encontraron los bordes del canal: se usa la zona anterior", NARANJA)
            return None
        if all(abs(d[k] - v) <= 4 for k, v in self._roi_actual().items()):
            return None                       # casi igual: no se reescribe el perfil por unos píxeles
        try:
            q = self.almacen.guardar_roi(self.p, d)
        except pf.PerfilInvalido as e:        # p. ej. el canal de FCDataZJU: no se toca
            print(e, flush=True)
            return None
        self._usar_roi(q, "ROI detectada")
        return q

    def _cuadros_fondo(self) -> int:
        return round(self.a.fondo_s * self.fuente.fps_nominal)

    def _nueva_sesion(self, fondo: np.ndarray | None = None):
        """Sesión y contador nuevos. Con ``fondo`` (el guardado) se cuenta desde el primer cuadro; sin él
        se estima con los primeros segundos (el canal debe estar vacío)."""
        self._cerrar_sesion()
        self.contador = Contador(self.p, self._cuadros_fondo(), self._al_estimar, fondo=fondo)
        self.sesion = Sesion(self.cfg.datos, self._info_sesion())
        self.sesion.evento("fondo de la calibracion" if fondo is not None else "fondo estimado al comenzar")
        self.r = None

    def _cerrar_sesion(self) -> Path | None:
        if not (self.sesion and self.contador):
            self.contador = None
            return None
        if self.grabadora.activa:
            self._detener_grabacion()
        final = self.contador.finalizar()
        d = self.sesion.cerrar(final, cuadros=self.contador.cuadros, perdidos=self.fuente.perdidos if self.fuente else 0)
        print(f"Sesion guardada en {d}: {final.total} peces ({final.confirmados} confirmados + "
              f"{final.recuperados} recuperados)", flush=True)
        self.ultima = (datetime.now(), final.total)
        self.sesion = self.contador = None
        return d

    # ------------------------------------------------------------------ comenzar y detener
    def _equipo_calibrado(self) -> bool:
        """El EQUIPO (luz, fondo y zona) se calibró con el tutorial, el fondo sigue guardado y, con la
        cámara, la luz, los cuadros por segundo y el sentido no cambiaron después."""
        c = self.cfg.equipo or {}
        misma_camara = self.a.fuente != "camara" or c.get("camara") == self.cfg.camara.huella()
        return bool(c.get("fecha")) and misma_camara and rv.ruta_fondo(self.cfg.datos).exists()

    def _calibrado(self) -> bool:
        """Listo para contar: el equipo calibrado y el perfil en uso aprendido en vivo."""
        return self._equipo_calibrado() and bool(self.p.aprendido)

    def _comenzar(self, sugerir: bool = True):
        pa = self.pantalla
        if sugerir and not self._equipo_calibrado():
            pa.preguntar("Este equipo todavía no está calibrado\nSin calibrar, el conteo podría ser erróneo.\n"
                         "Se recomienda calibrar antes de contar.", "calibrar", "Calibrar ahora",
                         "contar_igual", "Contar igual")
            return
        if sugerir and not self.p.aprendido:
            # El equipo está bien: sólo falta que este perfil conozca a los peces (paso 4 del tutorial)
            pa.preguntar(f"El perfil «{self.p.nombre}» todavía no conoce a los peces\n"
                         "El equipo ya está calibrado: sólo falta dejar pasar peces 1-2 minutos.\n"
                         "Sin esto, el conteo podría ser erróneo.", "aprender_pez", "Aprender ahora",
                         "contar_igual", "Contar igual")
            return
        fondo = rv.cargar_fondo(self.cfg.datos, self.p)
        if fondo is None:                     # sin fondo guardado: se estima al empezar (canal vacío)
            self._empezar(None)
            return
        self.revisor, self.revision = rv.Revisor(self.p, fondo), None
        pa.vista = "revisando"

    def _empezar(self, fondo: np.ndarray | None):
        self.revisor = self.revision = None
        self._nueva_sesion(fondo)
        self.pantalla.vista = "contando"
        if fondo is None:
            self._avisar("Preparando el conteo: deje el canal vacío unos segundos", NARANJA, 8)

    def _detener(self):
        inicio = self.sesion.inicio if self.sesion else None
        d = self._cerrar_sesion()
        self.pantalla.vista = "inicio"
        if d and self.ultima:
            horas = f" (de {inicio:%H:%M} a {datetime.now():%H:%M})" if inicio else ""
            self._avisar(f"Conteo terminado: {self.ultima[1]} peces{horas}. Quedó guardado.", VERDE, 30)

    def _avanzar(self):
        """Lo que pasa solo, sin que se pulse nada (desde el bucle principal, con el cerrojo tomado)."""
        pa = self.pantalla
        if pa.vista == "revisando" and self.revisor is not None:
            rev = self.revisor
            if rev.listo:
                res = rev.resultado()
                if res.limpio:
                    self._empezar(rv.cargar_fondo(self.cfg.datos, self.p))
                else:
                    self.revisor, self.revision = None, res
                    pa.vista = "aviso_canal"
                    if res.objetos:
                        print(f"Objeto quieto en el canal: {res.objetos}", flush=True)
            elif rev.progreso >= 1 and time.monotonic() - rev.t0 > rev.segundos + 5:
                self.revisor = None           # no llegan cuadros
                pa.vista = "inicio"
                self._avisar("No llega imagen de la cámara: no se puede comenzar", ROJO, 10)
        if pa.vista == "calibrar" and self.paso == 1 and self.contador is not None and self.contador.motor is not None:
            self._fondo_listo()

    # ------------------------------------------------------------------ tutorial «Calibrar»
    def _calibrar(self, solo_fondo: bool = False, solo_pez: bool = False):
        self._cerrar_sesion()
        self.revisor = self.revision = None
        fondo = rv.cargar_fondo(self.cfg.datos, self.p) if solo_pez else None
        solo_pez = solo_pez and fondo is not None       # sin fondo guardado: el tutorial completo
        self.solo_fondo, self.solo_pez = solo_fondo, solo_pez
        self.paso = 1 if solo_fondo else 0
        self.nitidez_max = 0.0
        self.pantalla.vista = "calibrar"
        if solo_pez:
            # Directo al paso 4, con el fondo y la zona del equipo
            self.contador = Contador(self.p, self._cuadros_fondo(), fondo=fondo)
            self.aprendizaje = Aprendizaje(self.p, empezar=False)
            self.paso = 3
            return
        cam = self.cfg.camara
        if not solo_fondo and self.a.fuente == "camara" and (cam.exposicion_us or cam.ganancia or cam.balance):
            # Paso 1: la cámara vuelve a automático para medir la luz de HOY (si quedara con los valores
            # fijos de una calibración anterior, otra luz daría una imagen muy oscura o muy clara). No se
            # guarda: al pulsar «Continuar» se fijan los valores nuevos; al cancelar vuelven los de antes.
            self.camara_previa = aj.copiar(cam)
            self.cfg.camara = replace(aj.copiar(cam), exposicion_us=0, ganancia=0.0, balance=None)
            self._reiniciar_camara()

    def _guardar_equipo(self):
        """Fin del paso 3: luz, fondo y zona ya están; el EQUIPO queda calibrado aunque después no se
        logre aprender los peces (p. ej. hoy pasan pocos) o se cancele el paso 4."""
        rv.guardar_fondo(self.contador.fondo_completo, self.cfg.datos)
        self.cfg.equipo = dict(fecha=datetime.now().isoformat(timespec="minutes"), camara=self.cfg.camara.huella())
        self.camara_previa = None             # los valores fijados en el paso 1 quedan
        aj.guardar(self.cfg, self.a.config)
        self._avisar("Equipo calibrado (luz, fondo y zona). Falta que aprenda los peces.", VERDE, 8)

    def _reiniciar_camara(self):
        """Vuelve a abrir la cámara con ``cfg.camara`` (rpicam-vid toma los ajustes al arrancar)."""
        if self.a.fuente == "camara":
            self.fuente.cerrar()
            self._abrir_fuente()
            self.cuadro = None

    def _al_estimar_calibracion(self, fondo: np.ndarray):
        """Fondo de la calibración: se detecta la ROI y se propone en el paso siguiente (no se aplica sola)."""
        self.roi_detectada = deteccion_roi.detectar(fondo)
        return None

    def _fondo_listo(self):
        fondo = self.contador.fondo_completo
        if self.solo_fondo:
            rv.guardar_fondo(fondo, self.cfg.datos)
            self.contador, self.paso = None, None
            self.pantalla.vista = "avanzada"
            self._avisar("Fondo nuevo guardado: se usará en cada conteo")
            return
        self.roi_borrador = dict(self.roi_detectada) if self.roi_detectada else self._roi_actual()
        self.paso = 2

    def _fijar_exposicion(self):
        """Paso 1 → 2: con la cámara en automático, se fijan los valores que está usando (luz actual)."""
        m = (self.fuente.meta if self.fuente else {}) or {}
        cam = self.cfg.camara
        if self.a.fuente != "camara" or not cam.automatica or not m.get("ExposureTime"):
            return
        cam = aj.copiar(cam)
        cam.exposicion_us = int(m["ExposureTime"])
        cam.ganancia = round(float(m["AnalogueGain"]), 2)
        g = m.get("ColourGains")
        cam.balance = [round(g[0], 4), round(g[1], 4)] if g else cam.balance
        self.cfg.camara = cam
        aj.guardar(self.cfg, self.a.config)
        self._reiniciar_camara()
        self._avisar(f"Exposición fijada: {cam.exposicion_us} µs · ganancia {cam.ganancia:g}")

    def _accion_calibrar(self, a: str):
        if self.paso == 3:
            return self._accion_aprender(a)
        if a == "continuar":
            if self.paso == 0:
                f = self.fuente
                corte = f.en_vivo and not f.fin and f.sin_imagen_s > SIN_IMAGEN_S
                b = self._brillo(None if corte else self.cuadro)
                if b["estado"] in ("oscura", "sin_imagen"):   # sin luz el fondo y la exposición no sirven
                    self._avisar(b["texto"], ROJO, 8)
                    return
                self._fijar_exposicion()
                self.paso = 1
            elif self.paso == 1 and self.contador is None:
                self.roi_detectada = None
                self.contador = Contador(self.p, self._cuadros_fondo(), self._al_estimar_calibracion)
            elif self.paso == 2:
                if self.roi_borrador != self._roi_actual():
                    self.roi_auto_borrador = self.cfg.roi_auto
                    self._aplicar_roi(volver="calibrar")
                self._guardar_equipo()
                self.aprendizaje = Aprendizaje(self.p, empezar=False)   # empieza con «Comenzar a aprender»
                self.paso = 3
        elif a == "ajustar_roi" and self.paso == 2:
            self.roi_previa = dict(self.roi_borrador)
            self.roi_auto_borrador = self.cfg.roi_auto
            self.volver = "calibrar"
            self.pantalla.vista = "roi"

    def _cancelar_calibracion(self):
        self.contador = self.aprendizaje = None
        self.solo_pez = False
        if self.camara_previa is not None:    # calibración a medias: la cámara queda como estaba
            self.cfg.camara, self.camara_previa = self.camara_previa, None
            aj.guardar(self.cfg, self.a.config)
            self._reiniciar_camara()
        self.pantalla.vista = "avanzada" if self.solo_fondo else "inicio"
        self.paso, self.solo_fondo = None, False

    def _avisar(self, texto: str, color=VERDE, segundos=6.0):
        self.mensaje, self.mensaje_hasta = (texto, color), time.monotonic() + segundos
        print(texto, flush=True)

    # ------------------------------------------------------------------ acciones
    def _detener_grabacion(self):
        info = self.grabadora.detener()
        if info and self.sesion:
            self.sesion.grabaciones.append(info)
            self.sesion.evento(f"fin de grabacion {info['archivo']}")
        if info:
            perd = f", {info['perdidos']} cuadros perdidos" if info["perdidos"] else ""
            self._avisar(f"Grabación guardada: {info['archivo']} ({tamano(info['tamano_mb'])}{perd})",
                         ROJO if info["perdidos"] else VERDE)

    def accion(self, a: str):
        if a:
            with self.cerrojo:
                self._accion(a)
                self._publicar()

    def _accion(self, a: str):
        pa = self.pantalla
        if pa.dialogo:                        # cualquier respuesta cierra el diálogo
            pa.dialogo = None
            if a == "cancelar":
                return
            if a in ("salir_si", "apagar_si"):
                self.codigo = SALIR if a == "salir_si" else APAGAR
                return
            if a == "sesion_si":
                d = self._cerrar_sesion()
                self._nueva_sesion(rv.cargar_fondo(self.cfg.datos, self.p))
                self._avisar(f"Conteo en cero. El anterior ({self.ultima[1]} peces) quedó guardado."
                             if d and self.ultima else "Conteo en cero")
                return
            if a == "contar_igual":
                self._comenzar(sugerir=False)
                return
            if a == "detener_si":
                self._detener()
                return
            if a == "eliminar_si":
                self._confirmar_perfil(a)
                return
        v = pa.vista
        if a == "cancelar":
            if v in ("camara", "roi"):
                if v == "roi" and self.volver == "calibrar":
                    self.roi_borrador = self.roi_previa      # vuelve la propuesta del paso 3
                pa.vista = self.volver
            elif v == "calibrar":
                self._cancelar_calibracion()
            elif v in ("renombrar", "pin"):
                pa.vista = "perfiles" if v == "renombrar" else "inicio"     # (crear: no se creó nada)
            elif v in ("revisando", "aviso_canal", "avanzada", "perfiles"):
                self.revisor = self.revision = None
                pa.vista = "inicio"
            return
        if a == "salir" and v in ("avanzada", "inicio"):
            pa.preguntar("¿Cerrar el contador?\nLa sesión se guarda antes de cerrar.", "salir_si", "Sí, salir")
        elif a == "apagar" and v == "inicio":
            pa.preguntar("¿Apagar la Raspberry Pi?\nEspere a que la pantalla quede negra antes de desenchufar.",
                         "apagar_si", "Sí, apagar")
        elif a == "calibrar" and v in ("inicio", "aviso_canal"):
            self._calibrar()
        elif a == "aprender_pez" and v == "inicio":
            self._calibrar(solo_pez=True)
        elif v == "inicio":
            if a == "comenzar":
                self._comenzar()
            elif a == "avanzada":
                self.pin_borrador = ""
                pa.vista = "pin" if self.cfg.pin else "avanzada"
            elif a == "perfiles":
                self._seleccionar(self.p.id)
                pa.vista = "perfiles"
        elif v == "perfiles":
            self._accion_perfiles(a)
        elif v == "renombrar":
            self._accion_renombrar(a)
        elif v == "pin":
            self._accion_pin(a)
        elif v == "aviso_canal":
            if a == "revisar":
                self._comenzar(sugerir=False)
            elif a == "contar_igual":
                res = self.revision
                # Con otra luz el fondo guardado ya no sirve: se estima uno nuevo (canal vacío)
                self._empezar(None if res is not None and res.luz_cambio
                              else rv.cargar_fondo(self.cfg.datos, self.p))
                if res is not None and self.sesion:
                    self.sesion.evento(f"se conto con aviso: {len(res.objetos)} objetos, luz {res.luz:+.0%}")
        elif v == "calibrar":
            self._accion_calibrar(a)
        elif v == "camara":
            self._accion_ajustes(a)
        elif v == "roi":
            self._accion_roi(a)
        elif v == "avanzada":
            self.volver = "avanzada"
            if a == "camara":
                self.borrador = aj.copiar(self.cfg.camara)
                self.perfil_borrador = self.cfg.perfil
                self.nitidez_max = 0.0
                pa.vista = "camara"
            elif a == "roi":
                self.roi_borrador = self._roi_actual()
                self.roi_auto_borrador = self.cfg.roi_auto
                pa.vista = "roi"
            elif a == "fondo":
                self._calibrar(solo_fondo=True)
        elif v == "contando":
            self._accion_contando(a)

    def _accion_contando(self, a: str):
        pa = self.pantalla
        if a == "detener":
            total = (self.instantanea.get("conteo") or Conteo()).total
            pa.preguntar(f"¿Detener el conteo?\nVan {total} peces. El conteo se guarda y vuelve al inicio.",
                         "detener_si", "Sí, detener", texto_no="Seguir contando")
        elif a == "sesion":
            pa.preguntar("¿Poner el conteo en cero?\nEl conteo actual queda guardado en el registro.", "sesion_si",
                         "Sí, a cero")
        elif a == "grabar":
            if self.grabadora.activa:
                self._detener_grabacion()
            else:
                try:
                    r = self.grabadora.iniciar(self.sesion.dir, self.p.ancho, self.p.alto, self.fuente.fps_nominal,
                                               dict(perfil=self.p.id, camara=self._info_camara(),
                                                    roi=self._roi_actual()))
                    self.sesion.evento(f"inicio de grabacion {r.name}")
                    self._avisar(f"Grabando {r.name}")
                except RuntimeError as e:
                    self._avisar(str(e), ROJO)

    # ------------------------------------------------------------------ aprender los peces
    def _accion_aprender(self, a: str):
        ap = self.aprendizaje
        if ap is None:
            return
        if a in ("empezar", "continuar") and ap.estado == "esperando":
            ap.comenzar()
        elif a == "calcular" and ap.estado == "recolectando" and ap.segundos >= MINIMO_S and ap.cuadros:
            ap.calcular()                     # en otro hilo: el conteo y la pantalla siguen
        elif a == "seguir":
            ap.seguir()
        elif a == "guardar" and ap.estado == "listo":
            try:
                # Un perfil del cliente se actualiza (su versión anterior queda guardada); uno de fábrica
                # da lugar a uno del cliente con el mismo nombre
                q = self.almacen.guardar_aprendido(ap.p, ap.valores, ap.nota())
            except Exception as e:
                self._avisar(f"No se pudo guardar el perfil: {e}", ROJO, 10)
                return
            self.cfg.perfil, self.perfil_borrador = q.id, q.id   # (el equipo se guardó al terminar el paso 3)
            aj.guardar(self.cfg, self.a.config)
            self.p = q
            self.contador = self.aprendizaje = self.paso = None
            self.solo_fondo = self.solo_pez = False
            self.pantalla.vista = "inicio"
            self._avisar(f"Guardado: el perfil «{q.nombre}» ya conoce a los peces. Puede comenzar a contar.",
                         VERDE, 15)

    # ------------------------------------------------------------------ perfiles de pez
    def _usar_perfil(self, id_: str):
        if id_ == self.cfg.perfil:
            return
        self.p = self._cargar_perfil(id_)
        self.cfg.perfil = self.perfil_borrador = id_
        aj.guardar(self.cfg, self.a.config)
        self._avisar(f"Perfil en uso: «{self.p.nombre}»" + ("" if self.p.aprendido else
                                                             " (todavía no aprendió los peces)"),
                     VERDE if self.p.aprendido else NARANJA)

    def _accion_perfiles(self, a: str):
        pa, al = self.pantalla, self.almacen
        if a.startswith("sel:"):
            self.perfil_sel = a[4:]
            return
        if a in ("pag-", "pag+"):
            self.perfil_pag = max(0, self.perfil_pag + (1 if a == "pag+" else -1))
            return
        sel = self.perfil_sel
        try:
            if a == "crear":                                        # «Crear nuevo perfil de pez»: primero
                self._abrir_renombrar(nuevo=True)                   # el nombre; se crea al guardarlo
                return
            if not al.existe(sel):
                return
            if a == "usar":
                self._usar_perfil(sel)
            elif a == "aprender":
                self._usar_perfil(sel)
                self._calibrar(solo_pez=self._equipo_calibrado())   # sin el equipo, el tutorial completo
            elif a == "copiar":
                q = al.copiar(sel)
                self._seleccionar(q.id)
                self._avisar(f"Copia creada: «{q.nombre}». Con «Cambiar el nombre» se le pone otro", VERDE, 8)
            elif a == "renombrar" and not al.es_fabrica(sel):
                self._abrir_renombrar()
            elif a == "eliminar" and not al.es_fabrica(sel) and sel != self.p.id:
                pa.preguntar(f"¿Eliminar el perfil «{al.cargar(sel).nombre}»?\nSe mueve a la papelera del equipo: "
                             "el técnico puede recuperarlo.", "eliminar_si", "Sí, eliminar")
        except (pf.PerfilInvalido, OSError, ValueError) as e:
            self._avisar(f"No se pudo: {e}", ROJO, 10)

    def _accion_pin(self, a: str):
        """Teclado numérico de la configuración avanzada: «d:<n>», borrar, entrar_pin."""
        if a.startswith("d:") and a[2:].isdigit() and len(self.pin_borrador) < 8:
            self.pin_borrador += a[2:]
            self.mensaje = None
        elif a == "borrar":
            self.pin_borrador = self.pin_borrador[:-1]
        elif a == "entrar_pin":
            if self.pin_borrador == self.cfg.pin:
                self.pantalla.vista = "avanzada"
                self.mensaje = None
            else:
                self._avisar("PIN incorrecto. La configuración avanzada es para el técnico.", ROJO, 6)
            self.pin_borrador = ""

    def _seleccionar(self, id_: str):
        """Elige un perfil en la lista y pasa a su página."""
        self.perfil_sel = id_
        ids = [x["id"] for x in self.almacen.lista()]
        self.perfil_pag = ids.index(id_) // FILAS_PERFILES if id_ in ids else 0

    def _abrir_renombrar(self, nuevo: bool = False):
        al = self.almacen
        self.nombre_borrador = al.nombre_libre(PEZ_NUEVO) if nuevo else al.cargar(self.perfil_sel).nombre
        self.mayus, self.nombre_nuevo = False, nuevo
        self.mensaje = None
        self.pantalla.vista = "renombrar"

    def _accion_renombrar(self, a: str):
        """Teclado en pantalla (y el teclado físico): «k:<letra>», espacio, borrar, limpiar, mayus,
        «sug:<n>» (un nombre sugerido) y guardar."""
        n = self.nombre_borrador
        if a.startswith("k:") and len(a) == 3:
            c = a[2]
            if c.isprintable() and len(n) < LARGO_NOMBRE:
                if self.mayus and c.isalpha():
                    c = c.upper()
                n += c
                self.mayus = False
        elif a == "espacio" and n and not n.endswith(" ") and len(n) < LARGO_NOMBRE:
            n += " "
        elif a == "borrar":
            n = n[:-1]
        elif a == "limpiar":
            n = ""
        elif a == "mayus":
            self.mayus = not self.mayus
        elif a.startswith("sug:"):
            sug = self._sugerencias()
            i = int(a[4:]) if a[4:].isdigit() else -1
            if 0 <= i < len(sug):
                n = sug[i]
        elif a == "guardar_nombre":
            try:
                if self.nombre_nuevo:
                    q = self.almacen.nuevo(PEZ_NUEVO, n)
                    self._seleccionar(q.id)
                else:
                    q = self.almacen.renombrar(self.perfil_sel, n)
            except (pf.PerfilInvalido, OSError, ValueError) as e:
                self._avisar(str(e), ROJO, 8)
                return
            if q.id == self.p.id:
                self.p = q
            self.pantalla.vista = "perfiles"
            self._avisar(f"Perfil «{q.nombre}» " + ("creado, sin aprender. Para usarlo: «Usar este perfil» y "
                                                    "«Aprender los peces»" if self.nombre_nuevo else "renombrado"),
                         VERDE, 10 if self.nombre_nuevo else 6)
            return
        if not n:
            self.mayus = True                               # la primera letra, en mayúscula
        if n != self.nombre_borrador:
            self.mensaje = None                             # al escribir se borra el aviso anterior
        self.nombre_borrador = n

    def _sugerencias(self) -> list[str]:
        try:
            if self.nombre_nuevo:
                return self.almacen.sugerencias(PEZ_NUEVO, propio=False)
            return self.almacen.sugerencias(self.perfil_sel)
        except (pf.PerfilInvalido, OSError, ValueError):
            return []

    def _confirmar_perfil(self, a: str):
        al, sel = self.almacen, self.perfil_sel
        try:
            if a == "eliminar_si" and sel != self.p.id:
                nombre = al.cargar(sel).nombre
                al.eliminar(sel)
                self.perfil_sel = self.p.id
                self._avisar(f"Perfil «{nombre}» eliminado (en la papelera del equipo)", VERDE)
        except (pf.PerfilInvalido, OSError, ValueError) as e:
            self._avisar(f"No se pudo: {e}", ROJO, 10)

    def _info_perfiles(self) -> list[dict]:
        if self.pantalla.vista not in ("perfiles", "renombrar"):
            return []
        return [dict(x, aprendido=self._fecha(x["aprendido"])[:10], en_uso=x["id"] == self.p.id)
                for x in self.almacen.lista()]

    # ------------------------------------------------------------------ ROI
    CLAVES_ROI = {"rx0": "roi_x0", "ry0": "roi_y0", "rde": "roi_der", "rin": "roi_inf"}

    def _poner_roi(self, clave: str, valor):
        """Cambia un margen del borrador si la ROI sigue siendo válida (no se sale ni queda diminuta)."""
        nuevo = dict(self.roi_borrador, **{clave: max(0, int(valor))})
        try:
            pf.validar({**self.p.valores, **nuevo})
        except pf.PerfilInvalido:
            return
        self.roi_borrador = nuevo

    def _accion_roi(self, a: str):
        b, signo = self.roi_borrador, (1 if a.endswith("+") else -1)
        if a.startswith("roi_en:"):           # toque en la imagen: el borde más cercano va a ese punto
            x, y = (int(v) for v in a[7:].split(","))
            W, H = self.p.ancho, self.p.alto
            dist = {"roi_x0": abs(x - b["roi_x0"]), "roi_der": abs(x - (W - b["roi_der"])),
                    "roi_y0": abs(y - b["roi_y0"]), "roi_inf": abs(y - (H - b["roi_inf"]))}
            k = min(dist, key=dist.get)
            self._poner_roi(k, {"roi_x0": x, "roi_der": W - x, "roi_y0": y, "roi_inf": H - y}[k])
        elif a[:-1] in self.CLAVES_ROI:
            k = self.CLAVES_ROI[a[:-1]]
            self._poner_roi(k, b[k] + signo * self.roi_paso)
        elif a[:-1] == "paso":
            self.roi_paso = aj.siguiente(aj.PASOS_ROI, self.roi_paso, signo)
        elif a[:-1] == "auto" and self.volver != "calibrar":   # desde el tutorial no se muestra
            self.roi_auto_borrador = not self.roi_auto_borrador
        elif a == "detectar":
            fondo = self.contador.fondo_completo if self.contador else None
            if fondo is None:
                fondo = rv.cargar_fondo(self.cfg.datos, self.p)
            if fondo is None:
                self._avisar("Todavía no hay fondo: estímelo primero (canal vacío)", NARANJA)
                return
            self.roi_detectada = deteccion_roi.detectar(fondo)
            if self.roi_detectada:
                self.roi_borrador = dict(self.roi_detectada)
            else:
                self._avisar("No se encontró la zona del canal (¿estaba vacío?)", NARANJA)
        elif a == "aplicar":
            self._aplicar_roi()

    def _aplicar_roi(self, volver: str | None = None):
        nuevo = dict(self.roi_borrador)
        cambio = nuevo != self._roi_actual()
        if cambio and self.roi_auto_borrador and nuevo != self.roi_detectada:
            # Una ROI hecha a mano se perdería con la próxima detección automática
            self.roi_auto_borrador = False
            self._avisar("ROI manual: la detección automática queda desactivada", NARANJA)
        self.cfg.roi_auto = self.roi_auto_borrador
        aj.guardar(self.cfg, self.a.config)
        self.pantalla.vista = volver or self.volver
        if not cambio:
            return
        try:
            q = self.almacen.guardar_roi(self.p, nuevo)
        except pf.PerfilInvalido as e:
            self._avisar(str(e), ROJO, 10)
            return
        if self.contador is not None:
            self.contador.cambiar_perfil(q)   # se recorta el mismo fondo: no hay que estimarlo otra vez
        self.r = None
        self._usar_roi(q, "ROI aplicada")
        self.roi_borrador = self._roi_actual()

    def _accion_ajustes(self, a: str):
        b, m = self.borrador, (self.fuente.meta if self.fuente else {}) or {}
        signo = 1 if a.endswith("+") else -1
        clave = a[:-1]
        if clave == "exp":
            b.exposicion_us = aj.siguiente(aj.EXPOSICIONES, b.exposicion_us, signo, b.exposicion_max)
        elif clave == "gan":
            b.ganancia = aj.siguiente(aj.GANANCIAS, b.ganancia, signo)
        elif clave == "bal":
            g = m.get("ColourGains")
            b.balance = None if b.balance else ([round(g[0], 4), round(g[1], 4)] if g else None)
        elif clave == "fps":
            b.fps = aj.siguiente(aj.CUADROS_S, b.fps, signo)
            b.exposicion_us = min(b.exposicion_us, b.exposicion_max)
        elif clave == "sen":
            b.invertido = not b.invertido
        elif clave == "per":
            ids = [x["id"] for x in self.almacen.lista()]
            self.perfil_borrador = ids[(ids.index(self.perfil_borrador) + signo) % len(ids)]
        elif a == "fijar" and m.get("ExposureTime"):
            b.exposicion_us = int(m["ExposureTime"])
            b.ganancia = round(float(m["AnalogueGain"]), 2)
            g = m.get("ColourGains")
            b.balance = [round(g[0], 4), round(g[1], 4)] if g else b.balance
        elif a == "aplicar":
            self._aplicar()

    def _aplicar(self):
        calibrado = self._calibrado()
        cambio_cam = vars(self.borrador) != vars(self.cfg.camara)
        cambio_perfil = self.perfil_borrador != self.cfg.perfil
        self.cfg.camara, self.cfg.perfil = self.borrador, self.perfil_borrador
        aj.guardar(self.cfg, self.a.config)
        self.pantalla.vista = self.volver
        if cambio_perfil:
            self.p = self._cargar_perfil(self.cfg.perfil)
        # Con la cámara el canal no cambia con el pez: el giro y el tamaño siguen iguales; sólo se reinicia
        # la cámara si cambió algún ajuste suyo (o, con otro canal, el giro)
        if (cambio_cam or aj.giro(self.p) != self.giro) and self.a.fuente == "camara":
            self.fuente.cerrar()
            self._abrir_fuente()
            self.cuadro = None
        # (fuera de «contando»: no hay sesión ni contador que cambiar)
        if cambio_perfil:
            self._avisar(f"Perfil {self.p.nombre}" + ("" if self._calibrado() else
                                                       ": sin calibrar con este equipo"), NARANJA, 8)
        elif calibrado and not self._calibrado():
            self._avisar("Cambió la luz, los cuadros por segundo o el sentido: vuelva a pasar por «Calibrar»",
                         NARANJA, 10)
        elif cambio_cam:
            self._avisar("Ajustes aplicados", VERDE)

    # ------------------------------------------------------------------ dibujo
    def _vigilar_imagen(self, sin: float):
        """Deja en la sesión (y en la terminal) cuándo la cámara dejó de enviar imagen y cuándo volvió."""
        corte = sin > SIN_IMAGEN_S
        if corte == self.sin_imagen:
            return
        self.sin_imagen = corte
        texto = "la camara dejo de enviar imagen" if corte else "la camara volvio a enviar imagen"
        print(texto, flush=True)
        with self.cerrojo:                    # la sesión también la escribe el hilo del conteo
            if self.sesion:
                self.sesion.evento(texto)

    def _estado(self) -> Estado:
        """Lo que se dibuja. Sólo lee la instantánea del conteo: no espera a que termine un cuadro."""
        f, g, ins = self.fuente, self.grabadora, self.instantanea
        k: Conteo = ins.get("conteo") or Conteo()
        cuadro = ins.get("cuadro")
        p = self.p
        avisos = []
        calibrado = self._calibrado()
        if not self._equipo_calibrado():
            avisos.append(("Equipo sin calibrar: el conteo podría ser erróneo (pulse «Calibrar» en el inicio)", NARANJA))
        elif not calibrado:
            avisos.append((f"El perfil «{p.nombre}» no conoce a los peces: el conteo podría ser erróneo", NARANJA))
        if self.a.fuente == "camara" and self.cfg.camara.automatica:
            avisos.append(("La luz de la cámara no está fijada: pulse «Calibrar» en el inicio", NARANJA))
        sin = f.sin_imagen_s if f.en_vivo and not f.fin else 0.0
        self._vigilar_imagen(sin)
        if sin > SIN_IMAGEN_S:
            avisos.insert(0, (f"La cámara no envía imagen desde hace {sin:.0f} s: apague, revise el cable y "
                              "encienda" + (" (la grabación no avanza)" if g.activa else ""), ROJO))
        if f.error:
            avisos.append(("Error de la cámara: " + f.error.splitlines()[0][:80], ROJO))
        elif f.fin and not f.en_vivo:
            avisos.append(("Fin del video", NARANJA))
        if f.perdidos:
            avisos.append((f"El equipo no alcanzó a mirar {f.perdidos} imágenes: si sigue pasando, avise al técnico",
                           ROJO))
        if self.mensaje and time.monotonic() > self.mensaje_hasta:
            self.mensaje = None
        nit = None
        vista = self.pantalla.vista
        brillo = self._brillo(cuadro if sin <= SIN_IMAGEN_S else None) if vista == "calibrar" and self.paso == 0 else None
        if cuadro is not None and vista == "camara":   # el enfoque es del técnico (al instalar)
            gris = cv2.cvtColor(cuadro[p.recorte], cv2.COLOR_BGR2GRAY)
            nit = float(cv2.Laplacian(cv2.resize(gris, None, fx=.5, fy=.5), cv2.CV_32F).var())
            self.nitidez_max = max(self.nitidez_max, nit)
        disco = sistema.disco_libre_gb(self.cfg.datos)
        if disco is not None and disco < 5:
            avisos.append((f"Quedan {disco:.1f} GB libres", ROJO))
        return Estado(
            cuadro=cuadro, dets=ins.get("dets"), perfil=p, giro=self.giro if self.a.fuente == "camara" else 0,
            sin_imagen=sin > SIN_IMAGEN_S,
            total=k.total, confirmados=k.confirmados, recuperados=k.recuperados, pendientes=k.pendientes,
            estimando_fondo=ins.get("progreso") if not f.fin else None,
            sesion_inicio=self.sesion.inicio if self.sesion else None,
            sesion_s=self.sesion.segundos if self.sesion else 0, fuente=f.nombre, fps=f.fps,
            fps_nominal=f.fps_nominal, ms=self.ms, pantalla_fps=self.pantalla_fps, cola=f.q.qsize(), perdidos=f.perdidos, meta=f.meta,
            ajustes=self.cfg.camara, borrador=self.borrador, perfil_borrador=self.perfil_borrador,
            grabando=g.activa, grabacion_s=g.segundos, grabacion_mb=g.tamano_mb, grabacion_perdidos=g.perdidos,
            memoria_mb=sistema.memoria_mb(), temperatura=sistema.temperatura(), disco_gb=disco,
            carpeta=str(self.sesion.dir) if self.sesion else "", nitidez=nit,
            nitidez_max=self.nitidez_max if nit is not None else None, avisos=avisos, mensaje=self.mensaje,
            teclado=any(s.teclado for s in self.salidas),
            roi_borrador=self.roi_borrador, roi_paso=self.roi_paso, roi_auto=self.roi_auto_borrador,
            roi_tutorial=self.volver == "calibrar",
            roi_detectada=self.roi_detectada,
            hay_fondo=bool(self.contador is not None and self.contador.fondo_completo is not None)
            or rv.ruta_fondo(self.cfg.datos).exists(),
            aprender=self._estado_aprender(), calibrado=calibrado, calibracion_fecha=self._fecha_calibracion(),
            equipo_calibrado=self._equipo_calibrado(), aprendido_fecha=self._fecha(self.p.aprendido),
            perfil_borrador_nombre=self._nombre_perfil(self.perfil_borrador),
            perfiles=self._info_perfiles(), perfil_sel=self.perfil_sel, perfil_pag=self.perfil_pag,
            nombre_borrador=self.nombre_borrador, mayus=self.mayus, nombre_nuevo=self.nombre_nuevo,
            pin_largo=len(self.pin_borrador),
            sugerencias=self._sugerencias() if self.pantalla.vista == "renombrar" else [],
            ultima=self.ultima, revision=self.revisor.progreso if self.revisor else None,
            objetos=list(self.revision.objetos) if self.revision else [],
            luz=self.revision.luz if self.revision and self.revision.luz_cambio else None,
            paso=self.paso, solo_fondo=self.solo_fondo, solo_pez=self.solo_pez, brillo=brillo,
            camara_auto=self.a.fuente == "camara" and self.cfg.camara.automatica)

    def _brillo(self, cuadro) -> dict:
        """Paso 1 del tutorial: ¿hay luz? (con la cámara en automático, también mira si la exposición
        está al límite, porque entonces compensa la falta de luz)."""
        cam = self.cfg.camara
        auto = self.a.fuente == "camara" and cam.automatica
        return rv.evaluar_brillo(cuadro, self.p, self.fuente.meta if self.fuente else None,
                                 cam.exposicion_max if auto else None)

    @staticmethod
    def _fecha(iso: str | None) -> str:
        try:
            return f"{datetime.fromisoformat(iso):%d/%m/%Y %H:%M}"
        except (TypeError, ValueError):
            return ""

    def _fecha_calibracion(self) -> str:
        """Fecha de la calibración del EQUIPO (vacía si nunca o si ya no vale)."""
        return self._fecha((self.cfg.equipo or {}).get("fecha")) if self._equipo_calibrado() else ""

    def _nombre_perfil(self, id_: str) -> str:
        if id_ == self.p.id:
            return self.p.nombre
        try:
            return self.almacen.cargar(id_).nombre
        except (pf.PerfilInvalido, OSError, ValueError):
            return id_

    def _estado_aprender(self) -> dict | None:
        ap = self.aprendizaje
        if ap is None:
            return None
        return dict(estado=ap.estado, segundos=ap.segundos, cuadros=ap.cuadros, detecciones=ap.detecciones,
                    filas=list(ap.filas), avisos=list(ap.avisos), error=ap.error, titulo_error=ap.titulo_error,
                    avance=ap.avance)

    # ------------------------------------------------------------------ bucle
    def ejecutar(self) -> int:
        self._abrir_fuente()
        estado = ("calibrado" if self._equipo_calibrado() else "SIN CALIBRAR") + (
            "" if self.p.aprendido else "; perfil sin aprender")
        print(f"Perfil: {self.p.nombre} [{self.p.estado}]; equipo {estado}. Datos en "
              f"{Path(self.cfg.datos).expanduser()}", flush=True)
        if self.a.comenzar or self.a.salir_al_terminar:
            # Contar desde ya, sin pantalla de inicio ni revisión (pruebas con videos)
            self._empezar(rv.cargar_fondo(self.cfg.datos, self.p))
        self._publicar()
        hilo = threading.Thread(target=self._contar, name="conteo", daemon=True)
        hilo.start()
        t_vista, periodo = 0.0, 1 / self.a.vista_fps
        try:
            while self.codigo is None:
                for s in self.salidas:
                    for tipo, v in s.eventos():
                        if tipo == "clic":
                            self.accion(self.pantalla.clic(*v))
                        elif tipo == "tecla":
                            self.accion(self.pantalla.tecla(v))
                        elif tipo == "cerrada":
                            self.codigo = SALIR
                if self.terminado and not self.fin_avisado:
                    self.fin_avisado = True
                    if self.fuente.error:
                        print(self.fuente.error, file=sys.stderr, flush=True)
                    elif self.a.salir_al_terminar:
                        self.codigo = SALIR
                with self.cerrojo:
                    self._avanzar()
                ahora = time.perf_counter()
                if ahora - t_vista >= periodo:
                    if t_vista:
                        fps = 1 / (ahora - t_vista)
                        self.pantalla_fps = fps if self.pantalla_fps is None else .9 * self.pantalla_fps + .1 * fps
                    t_vista = ahora
                    im = self.pantalla.dibujar(self._estado())
                    for s in self.salidas:
                        s.mostrar(im)
                else:
                    time.sleep(min(.005, periodo - (ahora - t_vista)))
        except KeyboardInterrupt:
            self.codigo = SALIR
        finally:
            self._parar.set()
            hilo.join(timeout=10)
            with self.cerrojo:
                if self.fuente:
                    self.fuente.cerrar()
                self._cerrar_sesion()
            for s in self.salidas:
                s.cerrar()
        if self.error:
            print(self.error, file=sys.stderr, flush=True)
        if self.codigo == APAGAR:
            err = sistema.apagar()
            if err:
                print(err, file=sys.stderr, flush=True)
        return self.codigo or SALIR


def argumentos(argv=None) -> argparse.Namespace:
    import fishcounter.vivo as paquete
    ap = argparse.ArgumentParser(prog="python3 -m fishcounter.vivo", description=paquete.__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("fuente", nargs="?", default="camara",
                    help="'camara' (Raspberry Pi), un número de cámara USB o un archivo de video")
    ap.add_argument("--pez", help="código del perfil de pez, p. ej. trucha o p001 (por defecto, el último elegido)")
    ap.add_argument("--fondo-s", type=float, default=3, help="segundos para estimar el fondo")
    ap.add_argument("--cola", type=int, default=60, help="cuadros que pueden esperar a ser procesados")
    ap.add_argument("--salida", choices=("ventana", "web", "ambas", "ninguna"), default="ventana")
    ap.add_argument("--puerto", type=int, default=8000)
    ap.add_argument("--pantalla", help="tamaño de la pantalla, p. ej. 1920x1080 (por defecto, el de la HDMI)")
    ap.add_argument("--no-completa", action="store_true", help="ventana normal en lugar de pantalla completa")
    ap.add_argument("--vista-fps", type=float, default=20, help="veces por segundo que se redibuja la pantalla")
    ap.add_argument("--datos", help="carpeta de sesiones y grabaciones (por defecto ~/fishcounter_datos)")
    ap.add_argument("--config", type=Path, default=aj.RUTA, help="archivo de configuración")
    ap.add_argument("--tiempo-real", action="store_true", help="con un video: reproducirlo a su velocidad")
    ap.add_argument("--salir-al-terminar", action="store_true",
                    help="con un video: contar desde el principio y cerrar al terminarlo")
    ap.add_argument("--comenzar", action="store_true",
                    help="contar desde el arranque, sin pantalla de inicio ni revisión del canal")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    a = argumentos(argv)
    cfg = aj.cargar(a.config)
    if a.pez:
        cfg.perfil = a.pez
    if a.datos:
        cfg.datos = a.datos
    if not Almacen(Path(cfg.datos).expanduser()).existe(cfg.perfil):
        cfg.perfil = aj.Configuracion().perfil
    # Si se corta el SSH (SIGHUP) o el sistema lo detiene (SIGTERM), cerrar igual que con Ctrl+C:
    # se guarda la sesión, se termina la grabación y la pantalla queda en negro.
    def _interrumpir(*_):
        raise KeyboardInterrupt
    for nombre in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, nombre):
            signal.signal(getattr(signal, nombre), _interrumpir)
    return App(a, cfg).ejecutar()
