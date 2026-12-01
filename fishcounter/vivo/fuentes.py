"""Fuentes de imagen: la cámara de la Raspberry Pi, una cámara USB o un archivo de video."""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Callable

import cv2
import numpy as np

from .ajustes import AjustesCamara


_GIROS_CV = {90: cv2.ROTATE_90_CLOCKWISE, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}


def girar(f: np.ndarray, giro: int) -> np.ndarray:
    """Gira la imagen 90° a la derecha (90) o a la izquierda (270); 0 la deja igual.

    El algoritmo sigue a los peces de IZQUIERDA a DERECHA: con 90° a la derecha, un pez que sube en la
    cámara avanza hacia la derecha en la imagen girada (y una de 1280x720 queda de 720x1280).
    """
    return cv2.rotate(f, _GIROS_CV[giro]) if giro in _GIROS_CV else f


class Fuente:
    """Lee cuadros en un hilo y los deja en una cola, para no perder cuadros mientras se procesa.

    En vivo, si la cola se llena se descarta el cuadro y se cuenta como perdido (un cuadro perdido
    puede romper una trayectoria). Con un archivo se espera: no se pierde ninguno.
    ``al_llegar`` recibe TODOS los cuadros, también los que se descartan (lo usa la grabadora).
    """
    nombre = "fuente"

    def __init__(self, cola: int, en_vivo: bool):
        self.q: queue.Queue = queue.Queue(maxsize=cola)
        self.en_vivo = en_vivo
        self.perdidos = 0
        self.fin = False
        self.error = ""
        self.al_llegar: Callable[[np.ndarray], None] | None = None
        self.meta: dict = {}                 # lo que la cámara informa del último cuadro
        self._llegadas: list[float] = []
        self._inicio = time.monotonic()
        self._ultima: float | None = None    # cuándo llegó el último cuadro (monotonic)

    def iniciar(self) -> "Fuente":
        threading.Thread(target=self._bucle, daemon=True).start()
        return self

    def _bucle(self):
        try:
            self._leer()
        except Exception as e:                # se informa en la pantalla y en la terminal
            self.error = str(e)
        finally:
            self.fin = True

    def _poner(self, f: np.ndarray):
        self._llegadas = self._llegadas[-30:] + [time.perf_counter()]
        self._ultima = time.monotonic()
        if self.al_llegar:
            self.al_llegar(f)
        if self.en_vivo:
            try:
                self.q.put_nowait(f)
            except queue.Full:
                self.perdidos += 1
        else:
            self.q.put(f)

    @property
    def sin_imagen_s(self) -> float:
        """Segundos desde el último cuadro (o desde que se abrió, si aún no llegó ninguno).

        Si la cámara se desconecta, ``rpicam-vid`` sigue vivo y reintentando: no hay error, sólo dejan
        de llegar cuadros. Esto es lo que lo delata.
        """
        return time.monotonic() - (self._ultima if self._ultima is not None else self._inicio)

    @property
    def fps(self) -> float:
        if self.sin_imagen_s > 1:            # sin cuadros recientes: la última medida ya no vale
            return 0.0
        t = self._llegadas
        return (len(t) - 1) / (t[-1] - t[0]) if len(t) > 1 and t[-1] > t[0] else 0.0

    @property
    def fps_nominal(self) -> float:
        return 30.0

    def _leer(self):
        raise NotImplementedError

    def cerrar(self):
        pass


class CamaraPi(Fuente):
    """Cámara CSI con ``rpicam-vid``: YUV 4:2:0 sin comprimir por la salida estándar.

    Los datos de cada cuadro (exposición, ganancia, balance de blancos, nitidez) llegan por una
    tubería con nombre y quedan en ``meta``.
    """
    nombre = "camara"

    def __init__(self, ancho: int, alto: int, ajustes: AjustesCamara, cola: int, giro: int = 0):
        """``ancho`` x ``alto``: lo que entrega la cámara (horizontal); ``giro`` se aplica después."""
        self.giro = giro
        if not shutil.which("rpicam-vid"):
            raise SystemExit("No se encontro rpicam-vid: la camara solo se lee en la Raspberry Pi. "
                             "En la PC, pasar un video: python -m fishcounter.vivo video.mp4")
        if ancho % 64:
            raise SystemExit(f"El ancho {ancho} debe ser multiplo de 64 para leer la camara sin relleno")
        super().__init__(cola, en_vivo=True)
        self.ancho, self.alto, self.ajustes = ancho, alto, ajustes
        self._dir = tempfile.mkdtemp(prefix="fishcounter_")
        self._tubo = os.path.join(self._dir, "meta")
        os.mkfifo(self._tubo)
        threading.Thread(target=self._leer_meta, daemon=True).start()
        self.log = tempfile.TemporaryFile()
        self.proc = subprocess.Popen(
            ["rpicam-vid", "-t", "0", "-n", "--width", str(ancho), "--height", str(alto),
             *ajustes.argumentos(), "--codec", "yuv420", "--metadata", self._tubo,
             "--metadata-format", "json", "-o", "-"],
            stdout=subprocess.PIPE, stderr=self.log, bufsize=0)

    @property
    def fps_nominal(self) -> float:
        return float(self.ajustes.fps)

    def _leer_meta(self):
        """Lee el JSON que escribe rpicam-vid: un objeto por cuadro, entre «{» y «}» al inicio de línea."""
        try:
            with open(self._tubo, encoding="utf-8", errors="replace") as f:
                partes: list[str] = []
                for linea in f:
                    if linea.startswith("{"):
                        partes = ["{"]
                    elif linea.startswith("}"):
                        try:
                            self.meta = json.loads("".join(partes) + "}")
                        except ValueError:
                            pass
                        partes = []
                    elif partes:
                        partes.append(linea)
        except OSError:
            pass

    def _leer(self):
        n = self.ancho * self.alto * 3 // 2
        while True:
            buf = bytearray(n)
            vista, leidos = memoryview(buf), 0
            while leidos < n:
                r = self.proc.stdout.readinto(vista[leidos:])
                if not r:
                    self.log.seek(0)
                    txt = self.log.read().decode(errors="replace").strip().splitlines()
                    raise RuntimeError("La camara dejo de enviar imagen. rpicam-vid dijo:\n" + "\n".join(txt[-6:]))
                leidos += r
            yuv = np.frombuffer(buf, np.uint8).reshape(self.alto * 3 // 2, self.ancho)
            self._poner(girar(cv2.cvtColor(yuv, cv2.COLOR_YUV2BGR_I420), self.giro))

    def cerrar(self):
        self.proc.terminate()
        try:
            self.proc.wait(3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        try:                                  # desbloquea el lector de la tubería si rpicam no la abrió
            fd = os.open(self._tubo, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
        except OSError:
            pass
        shutil.rmtree(self._dir, ignore_errors=True)


class Captura(Fuente):
    """Un archivo de video, o una cámara USB por su número (0, 1, ...)."""

    def __init__(self, origen: str, cola: int, tiempo_real: bool = False):
        en_vivo = origen.isdigit()
        super().__init__(cola, en_vivo)
        self.nombre = "camara USB" if en_vivo else "video"
        self.cap = cv2.VideoCapture(int(origen) if en_vivo else origen)
        if not self.cap.isOpened():
            raise SystemExit(f"No se pudo abrir: {origen}")
        self._fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.tiempo_real = tiempo_real and not en_vivo

    @property
    def fps_nominal(self) -> float:
        return self._fps

    def _leer(self):
        t0, k = time.perf_counter(), 0
        while True:
            ok, f = self.cap.read()
            if not ok:
                return
            if self.tiempo_real:              # un video a su velocidad, como si fuera la cámara
                espera = t0 + k / self._fps - time.perf_counter()
                if espera > 0:
                    time.sleep(espera)
                k += 1
            self._poner(f)

    def cerrar(self):
        self.cap.release()
