"""Dónde se muestra la pantalla: la ventana (HDMI de la Pi) y una página web en la red local."""
from __future__ import annotations

import os
import queue
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import cv2
import numpy as np

NOMBRE = "Contador de peces"


class Ventana:
    """Ventana de OpenCV. En la Pi sin escritorio ocupa la pantalla HDMI (Qt «linuxfb»)."""
    teclado = True

    def __init__(self, completa: bool):
        cv2.namedWindow(NOMBRE, cv2.WINDOW_AUTOSIZE | cv2.WINDOW_GUI_NORMAL)
        if completa:
            cv2.setWindowProperty(NOMBRE, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
        self._eventos: list = []
        cv2.setMouseCallback(NOMBRE, self._raton)
        # En la Pi (sin escritorio) se usa la pantalla táctil: no se muestran las teclas
        self.teclado = not os.environ.get("QT_QPA_PLATFORM", "").startswith("linuxfb")

    def _raton(self, ev, x, y, *_):
        if ev == cv2.EVENT_LBUTTONDOWN:       # un toque en la pantalla táctil llega igual
            self._eventos.append(("clic", (x, y)))

    def mostrar(self, im: np.ndarray):
        cv2.imshow(NOMBRE, im)

    def eventos(self) -> list:
        k = cv2.waitKey(1)                    # también atiende el ratón
        ev, self._eventos = self._eventos, []
        if k != -1:
            k &= 0xFF
            ev.append(("tecla", "\x1b" if k == 27 else chr(k)))
        elif cv2.getWindowProperty(NOMBRE, cv2.WND_PROP_VISIBLE) < 1:
            ev.append(("cerrada", None))
        return ev

    def cerrar(self):
        cv2.destroyAllWindows()
        if os.environ.get("QT_QPA_PLATFORM", "").startswith("linuxfb"):
            limpiar_pantalla()


def limpiar_pantalla(fb: str = "/dev/fb0"):
    """Sin escritorio nadie repinta la pantalla: al cerrar quedaría la última imagen. Se pone en negro."""
    try:
        base = Path("/sys/class/graphics") / Path(fb).name
        w, h = (int(v) for v in (base / "virtual_size").read_text().strip().split(","))
        bpp = int((base / "bits_per_pixel").read_text())
        with open(fb, "wb") as f:
            f.write(bytes(w * h * bpp // 8))
    except (OSError, ValueError):
        pass


PAGINA = """<!doctype html><html lang=es><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>Contador de peces</title>
<style>html,body{margin:0;background:#141618;height:100%}body{display:flex;align-items:center;
justify-content:center}img{max-width:100vw;max-height:100vh;cursor:pointer}</style>
<img id=v src="/video" alt="Pantalla del contador de peces">
<script>
const v=document.getElementById('v');
v.addEventListener('click',e=>{const r=v.getBoundingClientRect();
 fetch('/clic?x='+Math.round((e.clientX-r.left)*v.naturalWidth/r.width)+'&y='+
 Math.round((e.clientY-r.top)*v.naturalHeight/r.height),{method:'POST'})});
document.addEventListener('keydown',e=>{const k={Escape:'\\x1b',Enter:'\\r',Backspace:'\\b'}[e.key]||e.key;
 if(k.length===1)fetch('/tecla?k='+encodeURIComponent(k),{method:'POST'})});
</script></html>"""


class Web:
    """La misma pantalla en un navegador (MJPEG). Los clics y las teclas funcionan igual que en la Pi."""
    teclado = True
    ANCHO = 1280                              # ancho de la imagen enviada (menos datos por la red)

    def __init__(self, puerto: int):
        self.jpg: bytes | None = None
        self.cond = threading.Condition()
        self.q: queue.Queue = queue.Queue()
        self.clientes = 0
        self.escala = 1.0
        web = self

        class Pedido(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _responder(self, codigo, tipo="text/plain", cuerpo=b""):
                self.send_response(codigo)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)

            def do_POST(self):
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                try:
                    if u.path == "/clic":
                        web.q.put(("clic", (round(int(q["x"]) * web.escala), round(int(q["y"]) * web.escala))))
                    elif u.path == "/tecla" and len(q.get("k", "")) == 1:
                        web.q.put(("tecla", q["k"]))
                    else:
                        return self._responder(404)
                except (KeyError, ValueError):
                    return self._responder(400)
                self._responder(204)

            def do_GET(self):
                if self.path == "/":
                    return self._responder(200, "text/html; charset=utf-8", PAGINA.encode())
                if self.path != "/video":
                    return self._responder(404)
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=cuadro")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                web.clientes += 1
                try:
                    ultimo = None
                    while True:
                        with web.cond:
                            web.cond.wait_for(lambda: web.jpg is not ultimo, timeout=5)
                            jpg = ultimo = web.jpg
                        if jpg is None:
                            continue
                        self.wfile.write(b"--cuadro\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                         + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    web.clientes -= 1

        self.srv = ThreadingHTTPServer(("", puerto), Pedido)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def mostrar(self, im: np.ndarray):
        if not self.clientes and self.jpg is not None:
            return                            # nadie mirando: no se comprime
        self.escala = im.shape[1] / self.ANCHO
        if self.escala > 1:
            im = cv2.resize(im, (self.ANCHO, round(im.shape[0] / self.escala)), interpolation=cv2.INTER_AREA)
        else:
            self.escala = 1.0
        jpg = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
        with self.cond:
            self.jpg = jpg
            self.cond.notify_all()

    def eventos(self) -> list:
        ev = []
        while True:
            try:
                ev.append(self.q.get_nowait())
            except queue.Empty:
                return ev

    def cerrar(self):
        self.srv.shutdown()


class Ninguna:
    """Sin pantalla (pruebas automáticas)."""
    teclado = False

    def mostrar(self, im):
        pass

    def eventos(self):
        return []

    def cerrar(self):
        pass


def ip_local() -> str:
    """IP de este equipo en la red local (no envía nada: sólo elige la interfaz)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "localhost"
    finally:
        s.close()
