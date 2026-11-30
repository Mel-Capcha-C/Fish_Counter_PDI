"""Conteo en vivo: lee la cámara, cuenta, graba, registra y dibuja.

Hilos:
- cámara (``fuentes``): lee los cuadros y los deja en una cola; también los pasa a la grabadora.
- conteo (``App._contar``): saca cada cuadro de la cola, EN ORDEN y sin saltarse ninguno, lo cuenta y
  publica una «instantánea» (último cuadro, detecciones y conteo).
- principal: botones, teclas y dibujo de la pantalla. Sólo LEE la instantánea, así que el video no
  espera al conteo y el conteo no espera al dibujo.
Las acciones (nueva sesión, fondo, ajustes...) toman el mismo cerrojo que el conteo de un cuadro:
nunca cambian el contador a medias.
"""
from __future__ import annotations

import argparse
import queue
import signal
import sys
import threading
import time
import traceback
from pathlib import Path

import cv2
import numpy as np

from .. import __version__
from ..core import perfil as pf
from ..core.motor import Conteo
from . import ajustes as aj, sistema
from .fuentes import CamaraPi, Captura, Fuente
from .grabadora import Grabadora
from .pantalla import NARANJA, ROJO, VERDE, Estado, Pantalla, tamano
from .registro import Contador, Sesion
from .salidas import Ninguna, Ventana, Web, ip_local

SALIR, ERROR, APAGAR = 0, 2, 3               # códigos de salida (el arranque automático los usa)


class App:
    def __init__(self, a: argparse.Namespace, cfg: aj.Configuracion):
        self.a, self.cfg = a, cfg
        self.p = pf.cargar(cfg.perfil)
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
        self.fin_avisado = False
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
            self.fuente = CamaraPi(self.p.ancho, self.p.alto, self.cfg.camara, self.a.cola)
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
                    if fuente is not self.fuente or self.contador is None:
                        continue              # cuadro de una cámara ya reiniciada
                    if f.shape[:2] != (self.p.alto, self.p.ancho):
                        self.error = (f"La imagen es {f.shape[1]}x{f.shape[0]} y el perfil se calibro para "
                                      f"{self.p.ancho}x{self.p.alto}")
                        self.codigo = ERROR
                        return
                    t = time.perf_counter()
                    r = self.contador.procesar(f)
                    if r is not None:
                        dt = (time.perf_counter() - t) * 1e3
                        self.ms = dt if self.ms is None else .9 * self.ms + .1 * dt
                        self.r = r
                        self.sesion.registrar(self.n_cuadros, self.contador.conteo)
                    self.cuadro = f
                    self.n_cuadros += 1
                    self._publicar()
        except Exception:
            self.error = traceback.format_exc()
            self.codigo = ERROR

    def _info_sesion(self) -> dict:
        return dict(version=__version__, perfil=self.p.id, perfil_estado=self.p.estado, fuente=self.a.fuente,
                    camara=vars(aj.copiar(self.cfg.camara)) if self.a.fuente == "camara" else None)

    def _nueva_sesion(self):
        self._cerrar_sesion()
        self.contador = Contador(self.p, round(self.a.fondo_s * self.fuente.fps_nominal))
        self.sesion = Sesion(self.cfg.datos, self._info_sesion())
        self.r = None

    def _cerrar_sesion(self) -> Path | None:
        if not (self.sesion and self.contador):
            return None
        if self.grabadora.activa:
            self._detener_grabacion()
        final = self.contador.finalizar()
        d = self.sesion.cerrar(final, cuadros=self.contador.cuadros, perdidos=self.fuente.perdidos if self.fuente else 0)
        print(f"Sesion guardada en {d}: {final.total} peces ({final.confirmados} confirmados + "
              f"{final.recuperados} recuperados)", flush=True)
        self.sesion = self.contador = None
        return d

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
        if a == "cancelar":
            if pa.dialogo:
                pa.dialogo = None
            elif pa.vista == "camara":
                pa.vista = "principal"
            return
        if pa.dialogo and a in ("salir_si", "apagar_si"):
            pa.dialogo = None
            self.codigo = SALIR if a == "salir_si" else APAGAR
            return
        if pa.vista == "camara":
            return self._accion_ajustes(a)
        if a == "grabar":
            if self.grabadora.activa:
                self._detener_grabacion()
            else:
                try:
                    r = self.grabadora.iniciar(self.sesion.dir, self.p.ancho, self.p.alto, self.fuente.fps_nominal,
                                               dict(perfil=self.p.id, camara=self._info_sesion()["camara"]))
                    self.sesion.evento(f"inicio de grabacion {r.name}")
                    self._avisar(f"Grabando {r.name}")
                except RuntimeError as e:
                    self._avisar(str(e), ROJO)
        elif a == "sesion":
            d = self._cerrar_sesion()
            self._nueva_sesion()
            self._avisar(f"Sesión anterior guardada: {d.name}" if d else "Nueva sesión")
        elif a == "fondo":
            self.contador.nuevo_fondo()
            self.sesion.evento("fondo estimado otra vez")
            self.r = None
        elif a == "camara":
            self.borrador = aj.copiar(self.cfg.camara)
            self.perfil_borrador = self.cfg.perfil
            self.nitidez_max = 0.0
            pa.vista = "camara"
        elif a == "salir":
            pa.preguntar("¿Cerrar el contador?\nLa sesión se guarda antes de cerrar.", "salir_si", "Sí, salir")
        elif a == "apagar":
            pa.preguntar("¿Apagar la Raspberry Pi?\nLa sesión se guarda antes de apagar.", "apagar_si", "Sí, apagar")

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
        elif clave == "vol":
            b.volteo = aj.VOLTEOS[(aj.VOLTEOS.index(b.volteo) + signo) % len(aj.VOLTEOS)]
        elif clave == "per":
            ids = [i for i, _ in pf.disponibles()]
            self.perfil_borrador = ids[(ids.index(self.perfil_borrador) + signo) % len(ids)]
        elif a == "fijar" and m.get("ExposureTime"):
            b.exposicion_us = int(m["ExposureTime"])
            b.ganancia = round(float(m["AnalogueGain"]), 2)
            g = m.get("ColourGains")
            b.balance = [round(g[0], 4), round(g[1], 4)] if g else b.balance
        elif a == "aplicar":
            self._aplicar()

    def _aplicar(self):
        cambio_cam = vars(self.borrador) != vars(self.cfg.camara)
        cambio_perfil = self.perfil_borrador != self.cfg.perfil
        self.cfg.camara, self.cfg.perfil = self.borrador, self.perfil_borrador
        aj.guardar(self.cfg, self.a.config)
        self.pantalla.vista = "principal"
        if cambio_perfil:
            self.p = pf.cargar(self.cfg.perfil)
        if cambio_cam and self.a.fuente == "camara":
            if self.grabadora.activa:
                self._detener_grabacion()
            self.fuente.cerrar()
            self._abrir_fuente()
            self.cuadro = None
        if cambio_perfil:
            self._nueva_sesion()
            self._avisar(f"Perfil {self.p.nombre}: nueva sesión")
        elif cambio_cam:
            self.contador.nuevo_fondo()
            self.sesion.evento("ajustes de camara: " + " ".join(self.cfg.camara.argumentos()))
            self.sesion.info["camara"] = self._info_sesion()["camara"]
            self.r = None
            self._avisar("Ajustes aplicados: se estima el fondo otra vez")

    # ------------------------------------------------------------------ dibujo
    def _estado(self) -> Estado:
        """Lo que se dibuja. Sólo lee la instantánea del conteo: no espera a que termine un cuadro."""
        f, g, ins = self.fuente, self.grabadora, self.instantanea
        k: Conteo = ins.get("conteo") or Conteo()
        cuadro = ins.get("cuadro")
        p = self.p
        avisos = []
        if self.a.fuente == "camara" and self.cfg.camara.automatica:
            avisos.append(("Exposición, ganancia o balance automáticos: fíjalos antes de contar (Ajustes de cámara)", NARANJA))
        if p.estado != "calibrado":
            avisos.append((f"Perfil «{p.id}» sin calibrar: el conteo todavía no es fiable", NARANJA))
        if f.error:
            avisos.append(("Error de la cámara: " + f.error.splitlines()[0][:80], ROJO))
        elif f.fin and not f.en_vivo:
            avisos.append(("Fin del video", NARANJA))
        if f.perdidos:
            avisos.append((f"Se perdieron {f.perdidos} cuadros: el proceso no alcanza a la cámara", ROJO))
        if self.mensaje and time.monotonic() > self.mensaje_hasta:
            self.mensaje = None
        nit = None
        if cuadro is not None and self.pantalla.vista == "camara":
            gris = cv2.cvtColor(cuadro[p.roi_y0:, p.roi_x0:], cv2.COLOR_BGR2GRAY)
            nit = float(cv2.Laplacian(cv2.resize(gris, None, fx=.5, fy=.5), cv2.CV_32F).var())
            self.nitidez_max = max(self.nitidez_max, nit)
        disco = sistema.disco_libre_gb(self.cfg.datos)
        if disco is not None and disco < 5:
            avisos.append((f"Quedan {disco:.1f} GB libres", ROJO))
        return Estado(
            cuadro=cuadro, dets=ins.get("dets"), perfil=p,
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
            teclado=any(s.teclado for s in self.salidas))

    # ------------------------------------------------------------------ bucle
    def ejecutar(self) -> int:
        self._abrir_fuente()
        self._nueva_sesion()
        print(f"Perfil: {self.p.nombre} [{self.p.estado}]. Estimando el fondo {self.a.fondo_s:g} s: "
              f"el canal debe estar vacio. Datos en {Path(self.cfg.datos).expanduser()}", flush=True)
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
    ap.add_argument("--pez", choices=[i for i, _ in pf.disponibles()],
                    help="perfil de pez (por defecto, el último elegido en Ajustes)")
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
    ap.add_argument("--salir-al-terminar", action="store_true", help="con un video: cerrar al terminarlo")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    a = argumentos(argv)
    cfg = aj.cargar(a.config)
    if a.pez:
        cfg.perfil = a.pez
    if a.datos:
        cfg.datos = a.datos
    if cfg.perfil not in [i for i, _ in pf.disponibles()]:
        cfg.perfil = aj.Configuracion().perfil
    # Si se corta el SSH (SIGHUP) o el sistema lo detiene (SIGTERM), cerrar igual que con Ctrl+C:
    # se guarda la sesión, se termina la grabación y la pantalla queda en negro.
    def _interrumpir(*_):
        raise KeyboardInterrupt
    for nombre in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, nombre):
            signal.signal(getattr(signal, nombre), _interrumpir)
    return App(a, cfg).ejecutar()
