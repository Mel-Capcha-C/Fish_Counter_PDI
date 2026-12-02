"""Dibujo de la pantalla completa y sus botones (ratón, pantalla táctil o teclado).

    +-------------------------------------------------------------+
    | barra: nombre · perfil · REC · hora                         |
    +----------------------------------------+--------------------+
    |                                        |  PECES             |
    |  imagen de la cámara con detecciones   |  123               |
    |                                        |  botones           |
    +----------------------------------------+  (o los ajustes    |
    |  cámara · proceso · datos · avisos     |   de la cámara)    |
    +----------------------------------------+--------------------+

Mismos colores que la interfaz de la PC (``gui/tema.py``). El texto usa FreeType con DejaVu Sans si
OpenCV lo trae (Raspberry Pi OS); si no (opencv-python de la PC), las letras simples de OpenCV, sin
tildes.
"""
from __future__ import annotations

import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np


def _bgr(h: str) -> tuple:
    h = h.lstrip("#")
    return int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16)


# Tema de la PC (gui/tema.py), en BGR
FONDO, PANEL, BORDE, TEXTO, TENUE, ACENTO = (_bgr(c) for c in ("#16191d", "#1f242a", "#343c45", "#e6e9ec",
                                                                "#9aa5b1", "#56b4e9"))
VERDE, NARANJA, ROJO, AZUL = (_bgr(c) for c in ("#22b58a", "#e69f00", "#e0703a", "#3aa0e0"))
PRINCIPAL, AVISO, BARRA_PROG = _bgr("#15496b"), _bgr("#4a2a16"), _bgr("#1d6fa5")
PELIGRO = _bgr("#5a2a1c")
COLOR_ESTADO = {"calibrado": VERDE, "parcial": NARANJA}          # el resto, ROJO (como en la PC)

# Teclas: misma acción que el botón
TECLAS = {"g": "grabar", "n": "sesion", "f": "fondo", "c": "camara", "r": "roi", "p": "aprender", "q": "salir",
          "a": "aplicar", "x": "fijar", "d": "detectar", "\x1b": "cancelar"}

_FUENTES = [Path("/usr/share/fonts/truetype/dejavu"), Path("C:/Windows/Fonts")]
_ARCHIVOS = {False: ("DejaVuSans.ttf", "segoeui.ttf"), True: ("DejaVuSans-Bold.ttf", "segoeuib.ttf")}


class Letras:
    """Texto con FreeType si se puede; si no, Hershey sin tildes. ``y`` es el centro vertical.

    Con FreeType cada texto se dibuja una vez en una máscara y luego sólo se pega (FreeType tarda
    0,2 ms por texto en la Pi y casi todos los textos se repiten en cada redibujo).
    """
    LIMITE = 600

    def __init__(self):
        self._mascaras: dict = {}
        self._anchos: dict = {}
        self.ft: dict = {}
        if hasattr(cv2, "freetype"):
            for negrita, nombres in _ARCHIVOS.items():
                ruta = next((d / n for n in nombres for d in _FUENTES if (d / n).exists()), None)
                if ruta:
                    try:
                        f = cv2.freetype.createFreeType2()
                        f.loadFontData(str(ruta), 0)
                        self.ft[negrita] = f
                    except cv2.error:
                        pass
        self.freetype = len(self.ft) == 2

    @staticmethod
    def _simple(s: str) -> str:
        s = s.replace("µ", "u").replace("°", "").replace("·", "-").replace("●", "").replace("×", "x")
        return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()

    def ancho(self, s: str, px: float, negrita=False) -> int:
        if not self.freetype:
            return cv2.getTextSize(self._simple(s), cv2.FONT_HERSHEY_SIMPLEX, px / 30,
                                   self._grosor(px, negrita))[0][0]
        k = (s, int(px), negrita)
        if k not in self._anchos:
            if len(self._anchos) > self.LIMITE:
                self._anchos.clear()
            self._anchos[k] = self.ft[negrita].getTextSize(s, int(px), -1)[0][0]
        return self._anchos[k]

    def _mascara(self, s: str, px: int, negrita: bool):
        """(alfa float32 HxWx1, dx, dy) del texto; dx, dy desde el origen de FreeType."""
        k = (s, px, negrita)
        r = self._mascaras.get(k)
        if r is None:
            if len(self._mascaras) > self.LIMITE:
                self._mascaras.clear()
            pad = px // 2 + 2
            w = self.ancho(s, px, negrita)
            lienzo = np.zeros((int(px * 1.6) + 2 * pad, w + 2 * pad), np.uint8)
            self.ft[negrita].putText(lienzo, s, (pad, pad), px, 255, -1, cv2.LINE_AA, False)
            x, y, ww, hh = cv2.boundingRect(lienzo)
            if not ww:
                r = (None, 0, 0)
            else:
                r = ((lienzo[y:y + hh, x:x + ww].astype(np.float32) / 255)[:, :, None], x - pad, y - pad)
            self._mascaras[k] = r
        return r

    def _pegar(self, im, s, x, y, px, color, negrita):
        a, dx, dy = self._mascara(s, px, negrita)
        if a is None:
            return
        x0, y0 = int(x) + dx, int(y) + dy
        h, w = a.shape[:2]
        H, W = im.shape[:2]
        cx0, cy0, cx1, cy1 = max(x0, 0), max(y0, 0), min(x0 + w, W), min(y0 + h, H)
        if cx0 >= cx1 or cy0 >= cy1:
            return
        a = a[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
        zona = im[cy0:cy1, cx0:cx1]
        zona[:] = (zona * (1 - a) + np.array(color, np.float32) * a).astype(np.uint8)

    @staticmethod
    def _grosor(px, negrita):
        return max(1, round(px / 22)) + (1 if negrita else 0)

    def poner(self, im, s: str, x, y, px: float, color, negrita=False, alinear="izq"):
        if alinear != "izq":
            w = self.ancho(s, px, negrita)
            x -= w // 2 if alinear == "centro" else w
        if self.freetype:
            self._pegar(im, s, x, y - .56 * px, int(px), color, negrita)
        else:
            cv2.putText(im, self._simple(s), (int(x), int(y + .35 * px)), cv2.FONT_HERSHEY_SIMPLEX, px / 30, color,
                        self._grosor(px, negrita), cv2.LINE_AA)


@dataclass
class Boton:
    accion: str
    x: int
    y: int
    w: int
    h: int
    texto: str
    estilo: str = "normal"                    # normal | principal | peligro | grabando | tenue

    def contiene(self, x: int, y: int) -> bool:
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h


@dataclass
class Estado:
    """Todo lo que se muestra en un momento dado (lo llena la aplicación)."""
    cuadro: np.ndarray | None = None
    dets: np.ndarray | None = None            # (n, 6) en coordenadas reducidas del ROI
    perfil: object = None
    total: int = 0
    confirmados: int = 0
    recuperados: int = 0
    pendientes: int = 0
    estimando_fondo: float | None = None      # progreso 0-1 mientras se estima el fondo
    sesion_inicio: datetime | None = None
    sesion_s: float = 0.0
    fuente: str = ""
    fps: float = 0.0
    fps_nominal: float = 0.0
    ms: float | None = None
    pantalla_fps: float | None = None         # veces por segundo que de verdad se redibuja
    cola: int = 0
    perdidos: int = 0
    meta: dict = field(default_factory=dict)
    ajustes: object = None                    # AjustesCamara en uso
    borrador: object = None                   # AjustesCamara en edición (vista de ajustes)
    perfil_borrador: str = ""
    grabando: bool = False
    grabacion_s: float = 0.0
    grabacion_mb: float = 0.0
    grabacion_perdidos: int = 0
    memoria_mb: float | None = None
    temperatura: float | None = None
    disco_gb: float | None = None
    carpeta: str = ""
    nitidez: float | None = None
    nitidez_max: float | None = None
    avisos: list = field(default_factory=list)          # [(texto, color)]
    mensaje: tuple | None = None                        # (texto, color) temporal
    teclado: bool = True
    roi_borrador: dict | None = None          # márgenes en edición (vista de la ROI)
    roi_paso: int = 10
    roi_auto: bool = True                     # detectar la ROI al estimar el fondo (borrador)
    roi_detectada: dict | None = None         # la última detección automática
    hay_fondo: bool = False                   # ya hay fondo con el que detectar la ROI
    sin_imagen: bool = False                  # la cámara dejó de enviar cuadros: la imagen está congelada
    aprender: dict | None = None              # «Aprender los peces»: estado, segundos, cuadros, resultado


def tamano(mb: float) -> str:
    return f"{mb:.0f} MB" if mb < 1000 else f"{mb / 1000:.2f} GB"


def _hms(s: float) -> str:
    s = int(s)
    return f"{s // 3600:d}:{s // 60 % 60:02d}:{s % 60:02d}"


class Pantalla:
    def __init__(self, ancho: int = 1920, alto: int = 1080):
        self.W, self.H = ancho, alto
        self.s = alto / 1080                  # todo se diseña para 1080 líneas y se escala
        self.barra = round(64 * self.s)
        self.vw = round(ancho * 2 / 3) // 2 * 2
        self.vh = min(round(self.vw * 9 / 16), alto - self.barra - round(150 * self.s))
        self.vista = "principal"              # principal | camara | roi
        self._imagen: tuple | None = None     # (escala, ancho, alto) de la imagen de la cámara dibujada
        self.dialogo: tuple | None = None     # (texto, accion_si, texto_si)
        self.botones: list[Boton] = []
        self.letras = Letras()
        self._base: np.ndarray | None = None
        self._lienzo: np.ndarray | None = None
        self._claves: dict = {}               # por zona: lo que mostraba la última vez que se dibujó
        self._botones: dict = {}
        self._t_estado = 0.0

    # ------------------------------------------------------------------ entrada
    def clic(self, x: int, y: int) -> str:
        for b in reversed(self.botones):      # el diálogo se dibuja al final: tiene prioridad
            if b.contiene(x, y) and b.estilo != "tenue":
                return b.accion
        if self.vista == "roi" and not self.dialogo and self._imagen:
            esc, w, h, xi = self._imagen      # un toque en la imagen: mover el borde de la ROI más cercano
            if xi <= x < xi + round(w * esc) and self.barra <= y < self.barra + round(h * esc):
                return f"roi_en:{round((x - xi) / esc)},{round((y - self.barra) / esc)}"
        return ""

    def tecla(self, k: str) -> str:
        if self.dialogo:                      # s / Enter: sí;  n / Esc: no
            if k in ("s", "S", "\r", "\n"):
                return self.dialogo[1]
            return "cancelar" if k in ("n", "N", "\x1b") else ""
        return TECLAS.get(k.lower(), "") if k else ""

    def preguntar(self, texto: str, accion_si: str, texto_si: str):
        self.dialogo = (texto, accion_si, texto_si)

    # ------------------------------------------------------------------ dibujo básico
    def _p(self, v) -> int:
        return round(v * self.s)

    def _t(self, im, s, x, y, px=22, color=TEXTO, negrita=False, alinear="izq"):
        self.letras.poner(im, s, x, y, px * self.s, color, negrita, alinear)

    def _caja(self, im, x, y, w, h, relleno=PANEL, borde=BORDE, r=8):
        """Rectángulo con esquinas redondeadas, como las tarjetas de la PC."""
        x, y, w, h = int(x), int(y), int(w), int(h)
        r = max(1, min(self._p(r), w // 2, h // 2))
        if relleno is not None:
            cv2.rectangle(im, (x + r, y), (x + w - r, y + h), relleno, -1)
            cv2.rectangle(im, (x, y + r), (x + w, y + h - r), relleno, -1)
            for cx, cy in ((x + r, y + r), (x + w - r, y + r), (x + r, y + h - r), (x + w - r, y + h - r)):
                cv2.circle(im, (cx, cy), r, relleno, -1, cv2.LINE_AA)
        if borde is not None:
            g = max(1, self._p(1.5))
            for a, b in (((x + r, y), (x + w - r, y)), ((x + r, y + h), (x + w - r, y + h)),
                         ((x, y + r), (x, y + h - r)), ((x + w, y + r), (x + w, y + h - r))):
                cv2.line(im, a, b, borde, g, cv2.LINE_AA)
            for (cx, cy), ang in (((x + r, y + r), 180), ((x + w - r, y + r), 270),
                                  ((x + w - r, y + h - r), 0), ((x + r, y + h - r), 90)):
                cv2.ellipse(im, (cx, cy), (r, r), ang, 0, 90, borde, g, cv2.LINE_AA)

    def _boton(self, im, accion, x, y, w, h, texto, estilo="normal", px=22):
        b = Boton(accion, int(x), int(y), int(w), int(h), texto, estilo)
        self.botones.append(b)
        relleno, borde, color = {"principal": (PRINCIPAL, ACENTO, TEXTO), "peligro": (PELIGRO, ROJO, TEXTO),
                                 "grabando": (ROJO, ROJO, TEXTO), "tenue": (FONDO, BORDE, BORDE)
                                 }.get(estilo, (PANEL, BORDE, TEXTO))
        self._caja(im, b.x, b.y, b.w, b.h, relleno, borde, 6)
        negrita = estilo in ("principal", "peligro", "grabando")
        self._t(im, texto, b.x + b.w // 2, b.y + b.h // 2, px, color, negrita, "centro")

    def _barra_progreso(self, im, x, y, w, h, frac, color=BARRA_PROG):
        self._caja(im, x, y, w, h, FONDO, BORDE, 6)
        if frac > 0:
            self._caja(im, x + 2, y + 2, max(self._p(10), int((w - 4) * min(frac, 1))), h - 4, color, None, 5)

    def _fila(self, im, x, y, w, nombre, valor, color=TEXTO):
        """«nombre ........ valor» dentro de una tarjeta."""
        self._t(im, nombre, x, y, 19, TENUE)
        self._t(im, valor, x + w, y, 19, color, False, "der")

    # ------------------------------------------------------------------ pantalla
    def dibujar(self, e: Estado) -> np.ndarray:
        """La imagen se redibuja por zonas: el video siempre; la barra, el estado y el panel sólo
        cuando cambia lo que muestran (dibujar todo cuesta ~25 ms en la Pi y compite con el conteo)."""
        if self._base is None:
            self._base = np.full((self.H, self.W, 3), FONDO, np.uint8)
            self._lienzo = self._base.copy()
        im = self._lienzo
        ahora = time.monotonic()
        B, vw, vh, W, H = self.barra, self.vw, self.vh, self.W, self.H
        p = e.perfil
        fijo_estado = (tuple(e.avisos), e.mensaje, e.grabando)
        if fijo_estado != self._claves.get("estado_fijo") or ahora - self._t_estado >= .5:
            self._claves["estado_fijo"], self._t_estado = fijo_estado, ahora
            clave_estado = ahora
        else:
            clave_estado = self._claves.get("estado")
        if self.vista == "camara":
            b, mt = e.borrador, e.meta or {}
            clave_panel = ("camara", repr(vars(b)), e.perfil_borrador, mt.get("ExposureTime"),
                           round(mt.get("AnalogueGain") or 0, 1), int(ahora * 4) if e.nitidez is not None else 0)
        elif self.vista == "roi":
            clave_panel = ("roi", repr(e.roi_borrador), e.roi_paso, e.roi_auto, repr(e.roi_detectada), e.hay_fondo,
                           e.teclado)
        elif self.vista == "aprender":
            ap = e.aprender or {}
            clave_panel = ("aprender", ap.get("estado"), int(ap.get("segundos", 0)), ap.get("cuadros", 0) // 15,
                           ap.get("detecciones", 0) // 20, repr(ap.get("filas")), ap.get("error"), e.teclado)
        else:
            clave_panel = ("principal", e.total, e.confirmados, e.recuperados, e.pendientes, e.grabando,
                           int(e.grabacion_s), e.teclado)
        zonas = (("barra", (0, 0, W, B), (datetime.now().strftime("%H:%M:%S"), getattr(p, "nombre", None),
                                          getattr(p, "estado", None), e.grabando, int(e.grabacion_s * 2)),
                  self._barra),
                 ("estado", (0, B + vh, vw, H), clave_estado, self._estado),
                 ("panel", (vw, B, W, H), clave_panel,
                  {"camara": self._ajustes, "roi": self._panel_roi, "aprender": self._panel_aprender
                   }.get(self.vista, self._principal)))
        for nombre, (x0, y0, x1, y1), clave, dibujo in zonas:
            if clave != self._claves.get(nombre):
                im[y0:y1, x0:x1] = self._base[y0:y1, x0:x1]
                self.botones = []
                self._en_zona(im, (x0, y0, x1, y1), dibujo, e)
                self._claves[nombre], self._botones[nombre] = clave, self.botones
        self._en_zona(im, (0, B, vw, B + vh), self._video, e)
        self.botones = [b for n in ("barra", "estado", "panel") for b in self._botones.get(n, [])]
        if self.dialogo:                      # sobre una copia oscurecida: lo de debajo no cambia
            out = (im * .35).astype(np.uint8)
            self.botones = []                 # mientras hay diálogo, sólo valen sus botones
            self._dialogo(out)
            return out
        return im

    BORDE_ZONA = 12                           # px alrededor de una zona que se protegen al dibujarla

    def _en_zona(self, im, rect, dibujo, e):
        """Dibuja una zona sin tocar nada fuera de ella.

        Las líneas suavizadas y las cajas pegadas al borde de la imagen se salen 1-3 px; como cada zona se
        redibuja a su propio ritmo, esos píxeles quedaban parpadeando en la zona vecina. Se guarda el
        marco de alrededor y se repone después de dibujar.
        """
        x0, y0, x1, y1 = rect
        m = self.BORDE_ZONA
        a, b, c, d = max(x0 - m, 0), max(y0 - m, 0), min(x1 + m, self.W), min(y1 + m, self.H)
        marco = im[b:d, a:c].copy()
        dibujo(im, e)
        dentro = im[y0:y1, x0:x1].copy()
        im[b:d, a:c] = marco
        im[y0:y1, x0:x1] = dentro

    def _ajustar(self, s: str, px: float, ancho: int) -> str:
        """Recorta un texto con «…» para que no pase de ``ancho`` píxeles."""
        if self.letras.ancho(s, px * self.s) <= ancho:
            return s
        while s and self.letras.ancho(s + "…", px * self.s) > ancho:
            s = s[:-1]
        return s.rstrip() + "…"

    def _barra(self, im, e: Estado):
        B, m = self.barra, self._p(24)
        cv2.rectangle(im, (0, 0), (self.W, B), PANEL, -1)
        cv2.line(im, (0, B - 1), (self.W, B - 1), BORDE, max(1, self._p(1)))
        cy = B // 2
        cv2.circle(im, (m + self._p(9), cy), self._p(9), ACENTO, -1, cv2.LINE_AA)
        self._t(im, "Contador de peces", m + self._p(30), cy, 26, TEXTO, True)
        if e.perfil is not None:
            color = COLOR_ESTADO.get(e.perfil.estado, ROJO)
            estado = {"calibrado": "calibrado", "parcial": "calibrado en parte"}.get(e.perfil.estado, "sin calibrar")
            texto = f"{e.perfil.nombre}  ·  {estado}"
            w = self.letras.ancho(texto, 20 * self.s) + self._p(56)
            x = (self.W - w) // 2
            self._caja(im, x, cy - self._p(19), w, self._p(38), FONDO, BORDE, 19)
            cv2.circle(im, (x + self._p(22), cy), self._p(7), color, -1, cv2.LINE_AA)
            self._t(im, texto, x + self._p(38), cy, 20, TEXTO)
        x = self.W - m
        self._t(im, datetime.now().strftime("%H:%M:%S"), x, cy, 26, TEXTO, True, "der")
        if e.grabando:
            texto = f"REC  {_hms(e.grabacion_s)}"
            w = self.letras.ancho(texto, 20 * self.s, True) + self._p(50)
            x -= self.letras.ancho("00:00:00", 26 * self.s, True) + w + self._p(20)
            self._caja(im, x, cy - self._p(18), w, self._p(36), PELIGRO, ROJO, 18)
            if int(e.grabacion_s * 2) % 2 == 0:
                cv2.circle(im, (x + self._p(20), cy), self._p(7), ROJO, -1, cv2.LINE_AA)
            self._t(im, texto, x + self._p(34), cy, 20, TEXTO, True)

    def _video(self, im, e: Estado):
        x0, y0, vw, vh = 0, self.barra, self.vw, self.vh
        if e.cuadro is None:
            cv2.rectangle(im, (x0, y0), (x0 + vw, y0 + vh), (0, 0, 0), -1)
            self._t(im, "Esperando la imagen…", vw // 2, y0 + vh // 2, 30, TENUE, False, "centro")
            return
        f = e.cuadro
        # Cabe entera: una imagen horizontal (1280x720) ocupa toda la zona, como antes; una vertical
        # (720x1280, con la cámara girada) queda centrada con franjas negras a los lados
        esc = min(vw / f.shape[1], vh / f.shape[0])
        wi, h = round(f.shape[1] * esc), round(f.shape[0] * esc)
        x0 = (vw - wi) // 2
        if wi < vw or h < vh:
            im[y0:y0 + vh, :vw] = 0
        # INTER_LINEAR: 4 veces más rápido que INTER_AREA en la Pi (pantalla de 1280x720, imagen a 853x480)
        vista = f if (f.shape[1], f.shape[0]) == (wi, h) else cv2.resize(f, (wi, h), interpolation=cv2.INTER_LINEAR)
        im[y0:y0 + h, x0:x0 + wi] = vista
        p = e.perfil
        self._imagen = (esc, f.shape[1], f.shape[0], x0)

        def pt(x, y):
            return int(round(x * esc)) + x0, int(round(y * esc)) + y0

        if self.vista == "roi" and e.roi_borrador:
            # ROI en edición: fuera de ella, la imagen se oscurece; su borde, en naranja
            r = e.roi_borrador
            (a, b), (c, d) = pt(r["roi_x0"], r["roi_y0"]), pt(f.shape[1] - r["roi_der"], f.shape[0] - r["roi_inf"])
            zona = im[y0:y0 + h, x0:x0 + wi]
            dentro = zona[b - y0:d - y0, a - x0:c - x0].copy()
            zona[:] = (zona * .35).astype(np.uint8)
            zona[b - y0:d - y0, a - x0:c - x0] = dentro
            cv2.rectangle(im, (a, b), (c - 1, d - 1), NARANJA, max(2, self._p(3)), cv2.LINE_AA)
        if p is not None:
            cv2.rectangle(im, pt(p.roi_x0, p.roi_y0), pt(f.shape[1] - 1 - p.roi_der, f.shape[0] - 1 - p.roi_inf), ACENTO, 1, cv2.LINE_AA)
            if e.dets is not None:
                for d in e.dets:              # detecciones en coordenadas reducidas del ROI
                    cv2.rectangle(im, pt(d[0] / p.fx + p.roi_x0, d[1] / p.fy + p.roi_y0),
                                  pt(d[2] / p.fx + p.roi_x0, d[3] / p.fy + p.roi_y0), VERDE,
                                  max(1, self._p(2)), cv2.LINE_AA)
        if e.sin_imagen:
            # La imagen se quedó en el último cuadro: se oscurece y se dice, para que no parezca en vivo
            zona = im[y0:y0 + h, x0:x0 + wi]
            zona[:] = (zona * .35).astype(np.uint8)
            w, hh = self._p(820), self._p(130)
            x, y = (vw - w) // 2, y0 + (h - hh) // 2
            self._caja(im, x, y, w, hh, PELIGRO, ROJO, 8)
            self._t(im, "Sin imagen de la cámara", x + w // 2, y + self._p(44), 30, TEXTO, True, "centro")
            self._t(im, "Esta imagen está congelada. Apague, revise el cable y encienda.", x + w // 2,
                    y + self._p(90), 20, TEXTO, False, "centro")
        if e.estimando_fondo is not None:
            w, hh = self._p(760), self._p(130)
            x, y = (vw - w) // 2, y0 + self._p(24)
            zona = im[y:y + hh, x:x + w]
            zona[:] = (zona * .3 + np.array(PANEL) * .7).astype(np.uint8)
            self._caja(im, x, y, w, hh, None, NARANJA, 8)
            self._t(im, "Estimando el fondo", x + w // 2, y + self._p(34), 26, NARANJA, True, "centro")
            self._t(im, "El canal debe estar vacío y con el agua corriendo", x + w // 2, y + self._p(68), 20,
                    TEXTO, False, "centro")
            self._barra_progreso(im, x + self._p(30), y + self._p(92), w - self._p(60), self._p(18),
                                 e.estimando_fondo, NARANJA)

    def _estado(self, im, e: Estado):
        y0, m = self.barra + self.vh, self._p(16)
        avisos = ([e.mensaje] if e.mensaje else []) + list(e.avisos)
        n_av = min(len(avisos), 2)
        alto_av, sep = self._p(40), self._p(8)
        alto_tarjeta = self.H - y0 - 2 * m - n_av * (alto_av + sep)
        col = (self.vw - 4 * m) // 3
        m_ = e.meta or {}
        a = e.ajustes
        cam = [("Imagen", "SIN IMAGEN" if e.sin_imagen else f"{e.fps:.1f} / {e.fps_nominal:g} fps",
                ROJO if e.sin_imagen else
                NARANJA if e.fuente == "camara" and e.fps_nominal and e.fps < .9 * e.fps_nominal else TEXTO)]
        if a is not None and e.fuente == "camara":
            exp, gan = m_.get("ExposureTime"), m_.get("AnalogueGain")
            cam.append(("Exposición", f"{a.exposicion_us} µs" if a.exposicion_us else
                        (f"auto · {exp} µs" if exp else "auto"), TEXTO if a.exposicion_us else NARANJA))
            cam.append(("Ganancia", f"{a.ganancia:g}" if a.ganancia else (f"auto · {gan:.2f}" if gan else "auto"),
                        TEXTO if a.ganancia else NARANJA))
            cam.append(("Balance de blancos", "fijo" if a.balance else "auto", TEXTO if a.balance else NARANJA))
        else:
            cam.append(("Fuente", e.fuente, TEXTO))
        temp_color = ROJO if (e.temperatura or 0) >= 80 else NARANJA if (e.temperatura or 0) >= 70 else TEXTO
        proc = [("Tiempo por cuadro", f"{e.ms:.1f} ms" if e.ms is not None else "—", TEXTO),
                ("Pantalla", f"{e.pantalla_fps:.0f} fps" if e.pantalla_fps else "—", TEXTO),
                ("Cola · perdidos", f"{e.cola} · {e.perdidos}",
                 ROJO if e.perdidos else NARANJA if e.cola > 10 else TEXTO)]
        if e.temperatura is not None:
            proc.append(("Temperatura", f"{e.temperatura:.0f} °C", temp_color))
        elif e.memoria_mb is not None:
            proc.append(("Memoria", f"{e.memoria_mb:.0f} MB", TEXTO))
        datos = []                            # 4 filas como máximo
        if e.sesion_inicio:
            datos.append(("Sesión", f"{e.sesion_inicio:%H:%M}  ({_hms(e.sesion_s)})", TEXTO))
        if e.grabando:
            datos.append(("Grabando", tamano(e.grabacion_mb) + (f" · {e.grabacion_perdidos} perdidos"
                                                                  if e.grabacion_perdidos else ""),
                          ROJO if e.grabacion_perdidos else TEXTO))
        elif e.memoria_mb is not None and e.temperatura is not None:
            datos.append(("Memoria", f"{e.memoria_mb:.0f} MB", TEXTO))
        if e.disco_gb is not None:
            datos.append(("Disco libre", f"{e.disco_gb:.0f} GB", ROJO if e.disco_gb < 5 else TEXTO))
        if e.carpeta:
            datos.append(("Carpeta", Path(e.carpeta).name, TENUE))
        for i, (titulo, filas) in enumerate((("CÁMARA", cam), ("PROCESO", proc), ("DATOS", datos))):
            x = m + i * (col + m)
            y = y0 + m
            self._caja(im, x, y, col, alto_tarjeta)
            self._t(im, titulo, x + self._p(18), y + self._p(26), 16, ACENTO, True)
            paso = min(self._p(34), (alto_tarjeta - self._p(56)) // max(1, len(filas)))
            for j, (n, v, c) in enumerate(filas[:max(1, (alto_tarjeta - self._p(40)) // max(paso, 1))]):
                self._fila(im, x + self._p(18), y + self._p(64) + j * paso, col - self._p(36), n, v, c)
        y = self.H - m - n_av * (alto_av + sep) + sep
        for t, color in avisos[:2]:
            self._caja(im, m, y, self.vw - 2 * m, alto_av, AVISO if color != VERDE else _bgr("#173a2f"), color, 6)
            t = ("⚠  " if self.letras.freetype and color != VERDE else "") + t
            self._t(im, self._ajustar(t, 19, self.vw - 2 * m - self._p(32)), m + self._p(16), y + alto_av // 2, 19, TEXTO)
            y += alto_av + sep

    def _principal(self, im, e: Estado):
        m, x0 = self._p(16), self.vw
        W = self.W - x0
        x, w = x0 + m, W - 2 * m
        y = self.barra + m
        # Tarjeta del conteo
        alto = self._p(372)
        self._caja(im, x, y, w, alto)
        cx = x + w // 2
        self._t(im, "PECES CONTADOS", cx, y + self._p(36), 18, TENUE, True, "centro")
        n = str(e.total)
        px = 190 if len(n) <= 3 else 150 if len(n) <= 4 else 118
        self._t(im, n, cx, y + self._p(160), px, VERDE, True, "centro")
        cw = (w - 4 * m) // 3
        for i, (nombre, v, c) in enumerate((("Confirmados", e.confirmados, TEXTO), ("Recuperados", e.recuperados, AZUL),
                                            ("Por decidir", e.pendientes, TENUE))):
            xx = x + m + i * (cw + m)
            yy = y + self._p(270)
            self._caja(im, xx, yy, cw, self._p(84), FONDO, BORDE, 6)
            self._t(im, str(v), xx + cw // 2, yy + self._p(32), 30, c, True, "centro")
            self._t(im, nombre, xx + cw // 2, yy + self._p(64), 16, TENUE, False, "centro")
        # Botones
        bh, paso = self._p(64), self._p(77)
        by = y + alto + self._p(20)
        if e.grabando:
            self._boton(im, "grabar", x, by, w, bh, f"■  Detener grabación   {_hms(e.grabacion_s)}", "grabando", 24)
        else:
            self._boton(im, "grabar", x, by, w, bh, "●  Grabar video", "principal", 24)
        self._boton(im, "sesion", x, by + paso, w, bh, "Nueva sesión  (conteo a cero)")
        self._boton(im, "fondo", x, by + 2 * paso, w, bh, "Volver a estimar el fondo")
        self._boton(im, "camara", x, by + 3 * paso, w, bh, "Ajustes de cámara y perfil")
        self._boton(im, "roi", x, by + 4 * paso, w, bh, "Zona analizada (ROI)")
        self._boton(im, "aprender", x, by + 5 * paso, w, bh, "Aprender los peces (calibrar)")
        mitad = (w - m) // 2
        self._boton(im, "salir", x, by + 6 * paso, mitad, bh, "Salir")
        self._boton(im, "apagar", x + w - mitad, by + 6 * paso, mitad, bh, "Apagar", "peligro")
        if e.teclado:
            self._t(im, "Teclas:  g grabar · n sesión · f fondo · c cámara · r ROI · p peces · q salir", cx,
                    self.H - self._p(20), 16, TENUE, False, "centro")

    def _lineas(self, s: str, px: float, ancho: int) -> list[str]:
        """Parte un texto en líneas que caben en ``ancho`` píxeles."""
        lineas, actual = [], ""
        for palabra in s.split():
            prueba = f"{actual} {palabra}".strip()
            if actual and self.letras.ancho(prueba, px * self.s) > ancho:
                lineas.append(actual)
                actual = palabra
            else:
                actual = prueba
        return lineas + ([actual] if actual else [])

    def _panel_aprender(self, im, e: Estado):
        from .aprender import MINIMO_S, SUGERIDO_S
        m, x0 = self._p(16), self.vw
        W = self.W - x0
        x, w = x0 + m, W - 2 * m
        y = self.barra + m
        ap = e.aprender or {}
        estado = ap.get("estado", "recolectando")
        seg = ap.get("segundos", 0.0)
        # Qué hacer
        alto = self._p(196)
        self._caja(im, x, y, w, alto)
        self._t(im, "APRENDER LOS PECES", x + self._p(20), y + self._p(34), 18, ACENTO, True)
        for j, linea in enumerate(("1.  Deje pasar peces como siempre, solos o en grupo.",
                                   "2.  Espere 1 a 2 minutos. El conteo sigue normal.",
                                   "3.  Pulse «Calcular» y revise el resultado.")):
            self._t(im, linea, x + self._p(20), y + self._p(78 + 38 * j), 19, TEXTO)
        # Avance
        y2 = y + alto + m
        alto2 = self._p(150)
        self._caja(im, x, y2, w, alto2)
        self._t(im, "AVANCE", x + self._p(20), y2 + self._p(32), 16, ACENTO, True)
        self._t(im, f"{_hms(seg)[2:]}  de  {_hms(SUGERIDO_S)[2:]} sugeridos", x + w - self._p(20), y2 + self._p(32),
                18, TEXTO, False, "der")
        self._barra_progreso(im, x + self._p(20), y2 + self._p(52), w - self._p(40), self._p(22),
                             min(seg / SUGERIDO_S, 1.0), VERDE if seg >= SUGERIDO_S else BARRA_PROG)
        self._fila(im, x + self._p(20), y2 + self._p(100), w - self._p(40), "Cuadros", f"{ap.get('cuadros', 0)}")
        self._fila(im, x + self._p(20), y2 + self._p(130), w - self._p(40), "Peces detectados",
                   f"{ap.get('detecciones', 0)}")
        # Resultado
        y3 = y2 + alto2 + m
        alto3 = self.H - self._p(130) - y3
        self._caja(im, x, y3, w, alto3)
        self._t(im, "RESULTADO", x + self._p(20), y3 + self._p(32), 16, ACENTO, True)
        if estado == "recolectando":
            self._t(im, "Pulse «Calcular» cuando hayan pasado suficientes peces.", x + self._p(20),
                    y3 + self._p(72), 18, TENUE)
        elif estado == "calculando":
            self._t(im, "Calculando…  (unos segundos)", x + self._p(20), y3 + self._p(72), 20, NARANJA, True)
        elif estado == "error":
            for j, linea in enumerate(self._lineas(ap.get("error", ""), 18, w - self._p(40))[:5]):
                self._t(im, linea, x + self._p(20), y3 + self._p(72 + 30 * j), 18, ROJO)
        else:
            for j, (n, v) in enumerate(ap.get("filas", [])):
                self._fila(im, x + self._p(20), y3 + self._p(70 + 32 * j), w - self._p(40), n, v,
                           VERDE if j == 0 else TEXTO)
            ya = y3 + self._p(70 + 32 * len(ap.get("filas", [])) + 8)
            lineas = [l for a in ap.get("avisos", []) for l in self._lineas("⚠ " + a, 16, w - self._p(40))]
            for j, linea in enumerate(lineas[:6]):
                self._t(im, linea, x + self._p(20), ya + self._p(26 * j), 16, NARANJA)
            self._t(im, "Se guarda como un perfil NUEVO; el actual no cambia.", x + w // 2,
                    y3 + alto3 - self._p(22), 16, TENUE, False, "centro")
        # Botones
        mitad, by, bh = (w - m) // 2, self.H - self._p(104), self._p(76)
        if estado == "listo":
            self._boton(im, "guardar", x, by, mitad, bh, "Guardar y usar", "principal", 24)
            self._boton(im, "cancelar", x + w - mitad, by, mitad, bh, "Descartar", px=24)
        elif estado == "error":
            self._boton(im, "seguir", x, by, mitad, bh, "Seguir aprendiendo", "principal", 22)
            self._boton(im, "cancelar", x + w - mitad, by, mitad, bh, "Cancelar", px=24)
        else:
            listo = estado == "recolectando" and seg >= MINIMO_S and ap.get("cuadros", 0) > 0
            self._boton(im, "calcular", x, by, mitad, bh, "Calcular", "principal" if listo else "tenue", 24)
            self._boton(im, "cancelar", x + w - mitad, by, mitad, bh, "Cancelar", px=24)

    def _ajustes(self, im, e: Estado):
        from .ajustes import NOMBRE_GIRO, AjustesCamara
        m, x0 = self._p(16), self.vw
        W = self.W - x0
        x, w = x0 + m, W - 2 * m
        y = self.barra + m
        a: AjustesCamara = e.borrador
        cx = x + w // 2
        filas = [
            ("Exposición", f"{a.exposicion_us} µs" if a.exposicion_us else "auto", "exp", bool(a.exposicion_us)),
            ("Ganancia", f"{a.ganancia:g}" if a.ganancia else "auto", "gan", bool(a.ganancia)),
            ("Balance de blancos", "fijo" if a.balance else "auto", "bal", bool(a.balance)),
            ("Cuadros por segundo", f"{a.fps}", "fps", True),
            ("Voltear imagen", a.volteo, "vol", True),
            ("Girar imagen", NOMBRE_GIRO.get(a.giro, "no"), "gir", True),
            ("Perfil de pez", e.perfil_borrador, "per", True),
        ]
        alto_fila = self._p(66)
        alto = self._p(70) + len(filas) * alto_fila
        self._caja(im, x, y, w, alto)
        self._t(im, "AJUSTES DE CÁMARA Y PERFIL", x + self._p(20), y + self._p(34), 18, ACENTO, True)
        bw, bh = self._p(62), self._p(48)
        for i, (nombre, valor, clave, fijo) in enumerate(filas):
            yy = y + self._p(64) + i * alto_fila
            cy = yy + bh // 2
            self._t(im, nombre, x + self._p(20), cy, 20, TENUE)
            vx, vw_ = x + self._p(250), self._p(170)
            self._caja(im, vx, yy, vw_, bh, FONDO, BORDE, 6)
            self._t(im, valor, vx + vw_ // 2, cy, 20, TEXTO if fijo else NARANJA, True, "centro")
            self._boton(im, f"{clave}-", x + w - 2 * bw - self._p(30), yy, bw, bh, "−", px=30)
            self._boton(im, f"{clave}+", x + w - bw - self._p(18), yy, bw, bh, "+", px=30)
        # Fijar los valores automáticos
        yb = y + alto + m
        mt = e.meta or {}
        exp, gan = mt.get("ExposureTime"), mt.get("AnalogueGain")
        txt = "Fijar los valores actuales" + (f"   ({exp} µs · ×{gan:.1f})" if exp and gan else "")
        self._boton(im, "fijar", x, yb, w, self._p(64), txt, "normal" if mt else "tenue", 21)
        # Enfoque
        yn = yb + self._p(64) + m
        self._caja(im, x, yn, w, self._p(118))
        self._t(im, "ENFOQUE", x + self._p(20), yn + self._p(30), 16, ACENTO, True)
        if e.nitidez is not None:
            frac = e.nitidez / e.nitidez_max if e.nitidez_max else 0
            self._t(im, f"nitidez {e.nitidez:.0f}  ·  máxima {e.nitidez_max:.0f}", x + w - self._p(20),
                    yn + self._p(30), 18, TEXTO, False, "der")
            self._barra_progreso(im, x + self._p(20), yn + self._p(50), w - self._p(40), self._p(22), frac,
                                 VERDE if frac > .97 else BARRA_PROG)
            self._t(im, "Gire el anillo del lente hasta llenar la barra", x + self._p(20), yn + self._p(96), 17, TENUE)
        self._t(im, "Al aplicar se reinicia la cámara y se vuelve a estimar el fondo", cx,
                self.H - self._p(118), 17, NARANJA, False, "centro")
        mitad = (w - m) // 2
        self._boton(im, "aplicar", x, self.H - self._p(96), mitad, self._p(76), "Aplicar", "principal", 24)
        self._boton(im, "cancelar", x + w - mitad, self.H - self._p(96), mitad, self._p(76), "Cancelar", px=24)

    def _panel_roi(self, im, e: Estado):
        m, x0 = self._p(16), self.vw
        W = self.W - x0
        x, w = x0 + m, W - 2 * m
        y = self.barra + m
        r, p = e.roi_borrador or {}, e.perfil
        filas = [
            ("Margen izquierdo", f"{r.get('roi_x0', 0)} px", "rx0"),
            ("Margen superior", f"{r.get('roi_y0', 0)} px", "ry0"),
            ("Margen derecho", f"{r.get('roi_der', 0)} px", "rde"),
            ("Margen inferior", f"{r.get('roi_inf', 0)} px", "rin"),
            ("Paso", f"{e.roi_paso} px", "paso"),
            ("Detección automática", "sí" if e.roi_auto else "no", "auto"),
        ]
        alto_fila = self._p(66)
        alto = self._p(70) + len(filas) * alto_fila
        self._caja(im, x, y, w, alto)
        self._t(im, "ZONA ANALIZADA (ROI)", x + self._p(20), y + self._p(34), 18, ACENTO, True)
        if p is not None and r:
            zw, zh = p.ancho - r["roi_x0"] - r["roi_der"], p.alto - r["roi_y0"] - r["roi_inf"]
            self._t(im, f"{zw} × {zh} px", x + w - self._p(20), y + self._p(34), 18, TEXTO, False, "der")
        bw, bh = self._p(62), self._p(48)
        for i, (nombre, valor, clave) in enumerate(filas):
            yy = y + self._p(64) + i * alto_fila
            cy = yy + bh // 2
            self._t(im, nombre, x + self._p(20), cy, 20, TENUE)
            vx, vw_ = x + self._p(250), self._p(170)
            self._caja(im, vx, yy, vw_, bh, FONDO, BORDE, 6)
            self._t(im, valor, vx + vw_ // 2, cy, 20, TEXTO, True, "centro")
            self._boton(im, f"{clave}-", x + w - 2 * bw - self._p(30), yy, bw, bh, "−", px=30)
            self._boton(im, f"{clave}+", x + w - bw - self._p(18), yy, bw, bh, "+", px=30)
        # Detección con el fondo actual
        yb = y + alto + m
        self._boton(im, "detectar", x, yb, w, self._p(64), "Detectar ahora con el fondo",
                    "normal" if e.hay_fondo else "tenue", 21)
        d = e.roi_detectada
        txt = (f"Detectada: izq. {d['roi_x0']} · sup. {d['roi_y0']} · der. {d['roi_der']} · inf. {d['roi_inf']}"
               if d else "Detectada: —" if e.hay_fondo else "Esperando el fondo (canal vacío)…")
        self._t(im, txt, cx := x + w // 2, yb + self._p(90), 18, TEXTO if d else TENUE, False, "centro")
        # Ayuda
        yn = yb + self._p(126)
        self._caja(im, x, yn, w, self._p(104))
        self._t(im, "Toque la imagen para mover el borde más cercano.", x + self._p(20), yn + self._p(32), 18, TEXTO)
        self._t(im, "Fuera de la zona naranja no se analiza nada.", x + self._p(20), yn + self._p(70), 18, TENUE)
        self._t(im, "Al aplicar se guarda en el perfil; el conteo sigue sin estimar el fondo", cx,
                self.H - self._p(118), 17, NARANJA, False, "centro")
        mitad = (w - m) // 2
        self._boton(im, "aplicar", x, self.H - self._p(96), mitad, self._p(76), "Aplicar", "principal", 24)
        self._boton(im, "cancelar", x + w - mitad, self.H - self._p(96), mitad, self._p(76), "Cancelar", px=24)

    def _dialogo(self, im):
        texto, accion, si = self.dialogo
        w, h = self._p(820), self._p(300)
        x, y = (self.W - w) // 2, (self.H - h) // 2
        self._caja(im, x, y, w, h, PANEL, ACENTO, 12)
        lineas = texto.split("\n")
        for j, linea in enumerate(lineas):
            self._t(im, linea, x + w // 2, y + self._p(70 + 44 * j), 30 if j == 0 else 22,
                    TEXTO if j == 0 else TENUE, j == 0, "centro")
        bw, bh = self._p(330), self._p(76)
        self._boton(im, accion, x + self._p(60), y + h - bh - self._p(36), bw, bh, si, "peligro", 24)
        self._boton(im, "cancelar", x + w - bw - self._p(60), y + h - bh - self._p(36), bw, bh, "Cancelar", px=24)
