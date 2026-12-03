"""Dibujo de la pantalla completa y sus botones (ratón, pantalla táctil o teclado).

Vistas: «inicio» (sin video: estado del equipo, Comenzar conteo, Calibrar, Configuración avanzada) y
«revisando» (los 2-3 s antes de contar) ocupan toda la pantalla bajo la barra. Las demás («contando»,
«calibrar», «aviso_canal», «avanzada», «camara», «roi») muestran la cámara:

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

# Teclas: misma acción que el botón (sólo vale la de un botón de la vista actual)
TECLAS = {"i": "comenzar", "k": "calibrar", "v": "avanzada", "t": "detener", "g": "grabar", "n": "sesion",
          "f": "fondo", "c": "camara", "r": "roi", "q": "salir", "a": "aplicar", "x": "fijar", "d": "detectar",
          "e": "revisar", "p": "perfiles", "\r": "continuar", "\x1b": "cancelar"}
PASOS = ("Luz", "Fondo", "Zona", "Peces")                 # pasos del tutorial «Calibrar»
VISTAS_COMPLETAS = ("inicio", "revisando", "perfiles", "renombrar", "pin")
# Teclado en pantalla («Renombrar»): filas de letras; abajo, Mayús, Espacio, Borrar y Limpiar
FILAS_TECLADO = ("1234567890-", "qwertyuiop", "asdfghjklñ", "zxcvbnmáéíóú")
FILAS_PERFILES = 6                                         # perfiles por página en «Perfiles de pez»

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
    giro: int = 0                             # giro aplicado al cuadro para contar; la pantalla lo deshace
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
    roi_auto: bool = False                    # detectar la ROI al estimar el fondo (borrador)
    roi_tutorial: bool = False                # la ROI se edita desde el tutorial «Calibrar»
    roi_detectada: dict | None = None         # la última detección automática
    hay_fondo: bool = False                   # ya hay fondo con el que detectar la ROI
    sin_imagen: bool = False                  # la cámara dejó de enviar cuadros: la imagen está congelada
    aprender: dict | None = None              # «Aprender los peces»: estado, segundos, cuadros, resultado
    calibrado: bool = False                   # listo para contar: equipo calibrado y perfil aprendido
    calibracion_fecha: str = ""               # «dd/mm/aaaa HH:MM» de la calibración del equipo ("" = no vale)
    equipo_calibrado: bool = False            # luz, fondo y zona calibrados (aunque el perfil no esté aprendido)
    aprendido_fecha: str = ""                 # cuándo aprendió los peces el perfil en uso ("" = nunca)
    perfil_borrador_nombre: str = ""          # nombre del perfil elegido en los ajustes
    perfiles: list = field(default_factory=list)  # «Perfiles de pez»: {id, nombre, fabrica, aprendido, en_uso}
    perfil_sel: str = ""                      # el perfil seleccionado en esa pantalla
    perfil_pag: int = 0                       # página de la lista
    nombre_borrador: str = ""                 # «Renombrar»: lo escrito
    mayus: bool = False                       # la próxima letra va en mayúscula
    nombre_nuevo: bool = False                # se pone nombre a un perfil recién creado
    sugerencias: list = field(default_factory=list)   # nombres sugeridos (por talla)
    pin_largo: int = 0                        # cifras del PIN escritas (se muestran como puntos)
    ultima: tuple | None = None               # (fecha, total) del último conteo terminado
    revision: float | None = None             # progreso 0-1 de la revisión del canal antes de contar
    objetos: list = field(default_factory=list)  # objetos quietos encontrados (cuadro completo)
    luz: float | None = None                  # cambio relativo de la luz, si se avisa
    paso: int | None = None                   # paso del tutorial «Calibrar» (0-3)
    solo_fondo: bool = False                  # el tutorial sólo para volver a estimar el fondo
    solo_pez: bool = False                    # sólo «Aprender los peces» (el equipo ya estaba calibrado)
    camara_auto: bool = False                 # la exposición todavía es automática (se fija en el paso 1)
    brillo: dict | None = None                # paso 1: {estado, texto, nivel} (revision.evaluar_brillo)


# La pantalla muestra la cámara SIN GIRAR. Con el canal vertical, el conteo usa la imagen girada 90° a la
# derecha (720x1280: los peces van de izquierda a derecha), pero el cliente la ve como la ve la cámara
# (1280x720: los peces suben), que es como está instalado el canal. La ROI, las cajas y los objetos
# vienen en coordenadas de la imagen girada y se traducen al dibujarlos; los toques, al revés.
NOMBRES_MARGEN = ("Margen izquierdo", "Margen superior", "Margen derecho", "Margen inferior")
BOTON_ROI = {"roi_x0": "rx0", "roi_y0": "ry0", "roi_der": "rde", "roi_inf": "rin"}


def margenes_vista(giro: int) -> tuple[str, str, str, str]:
    """Claves del perfil de los márgenes izquierdo, superior, derecho e inferior de lo que se VE.

    Girar 90° a la derecha lleva lo de arriba a la derecha; al deshacerlo, el margen superior de la
    imagen girada queda a la izquierda: izq. = ``roi_y0``, sup. = ``roi_der``, der. = ``roi_inf`` e
    inf. = ``roi_x0``.
    """
    if giro == 90:
        return "roi_y0", "roi_der", "roi_inf", "roi_x0"
    return "roi_x0", "roi_y0", "roi_der", "roi_inf"


def tamano(mb: float) -> str:
    return f"{mb:.0f} MB" if mb < 1000 else f"{mb / 1000:.2f} GB"


def _hms(s: float) -> str:
    s = int(s)
    return f"{s // 3600:d}:{s // 60 % 60:02d}:{s % 60:02d}"


class Pantalla:
    ALTO_AVISOS = 120                         # bajo la imagen en el tutorial: hasta 2 avisos (en px a 1080)

    def __init__(self, ancho: int = 1920, alto: int = 1080):
        self.W, self.H = ancho, alto
        self.s = alto / 1080                  # todo se diseña para 1080 líneas y se escala
        self.barra = round(64 * self.s)
        self.vw = round(ancho * 2 / 3) // 2 * 2
        self.vh = min(round(self.vw * 9 / 16), alto - self.barra - round(150 * self.s))
        self.vh_tutorial = alto - self.barra - round(self.ALTO_AVISOS * self.s)   # sin las tarjetas técnicas
        self._vh_uso = self.vh
        self._tutorial = False
        self.vista = "inicio"
        self._imagen: tuple | None = None     # (escala, ancho, alto, x, giro, ancho girado) de la imagen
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
            esc, w, h, xi, giro, wg = self._imagen   # un toque en la imagen: mover el borde de la ROI más cercano
            if xi <= x < xi + round(w * esc) and self.barra <= y < self.barra + round(h * esc):
                xv, yv = (x - xi) / esc, (y - self.barra) / esc
                if giro:                      # de la imagen vista a la girada (la del conteo)
                    xv, yv = wg - yv, xv
                return f"roi_en:{round(xv)},{round(yv)}"
        return ""

    def tecla(self, k: str) -> str:
        if self.dialogo:                      # s / Enter: sí;  n: la otra opción;  Esc: cancelar
            if k in ("s", "S", "\r", "\n"):
                return self.dialogo[1]
            return self.dialogo[3] if k in ("n", "N") else "cancelar" if k == "\x1b" else ""
        if self.vista == "pin" and k:         # el teclado escribe el PIN
            return {"\x1b": "cancelar", "\r": "entrar_pin", "\n": "entrar_pin", "\b": "borrar", "\x7f": "borrar"
                    }.get(k, f"d:{k}" if k.isdigit() and len(k) == 1 else "")
        if self.vista == "renombrar" and k:   # el teclado escribe el nombre
            if k == "\x1b":
                return "cancelar"
            if k in ("\r", "\n"):
                return "guardar_nombre"
            if k in ("\b", "\x7f"):
                return "borrar"
            if k == " ":
                return "espacio"
            return f"k:{k}" if len(k) == 1 and k.isprintable() else ""
        a = TECLAS.get(k.lower(), "") if k else ""
        return a if a in ("cancelar", "continuar") or any(b.accion == a and b.estilo != "tenue"
                                                          for b in self.botones) else ""

    def preguntar(self, texto: str, accion_si: str, texto_si: str, accion_no: str = "cancelar",
                  texto_no: str = "Cancelar"):
        self.dialogo = (texto, accion_si, texto_si, accion_no, texto_no)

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
                                 "crear": (_bgr("#173a2f"), VERDE, TEXTO),
                                 "grabando": (ROJO, ROJO, TEXTO), "tenue": (FONDO, BORDE, BORDE)
                                 }.get(estilo, (PANEL, BORDE, TEXTO))
        self._caja(im, b.x, b.y, b.w, b.h, relleno, borde, 6)
        negrita = estilo in ("principal", "peligro", "grabando", "crear")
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
        # En el tutorial no se muestran las tarjetas técnicas (cámara, proceso, datos): sólo los avisos
        # graves, y la imagen gana ese alto (ayuda a enfocar y a ajustar la zona con la imagen vertical)
        self._tutorial = tutorial = self.vista == "calibrar" or (self.vista == "roi" and e.roi_tutorial)
        self._vh_uso = self.vh_tutorial if tutorial else self.vh
        B, vw, vh, W, H = self.barra, self.vw, self._vh_uso, self.W, self.H
        p = e.perfil
        fijo_estado = (tuple(e.avisos), e.mensaje, e.grabando)
        if fijo_estado != self._claves.get("estado_fijo") or ahora - self._t_estado >= .5:
            self._claves["estado_fijo"], self._t_estado = fijo_estado, ahora
            clave_estado = ahora
        else:
            clave_estado = self._claves.get("estado")
        completa = self.vista in VISTAS_COMPLETAS
        disposicion = (completa, tutorial)
        if self._claves.get("disposicion") != disposicion:   # otra distribución de las zonas: todo de nuevo
            im[:] = self._base
            self._claves, self._botones = {"disposicion": disposicion}, {}
        ap = e.aprender or {}
        if self.vista == "camara":
            b, mt = e.borrador, e.meta or {}
            clave_panel = ("camara", repr(vars(b)), e.perfil_borrador, e.perfil_borrador_nombre, mt.get("ExposureTime"),
                           round(mt.get("AnalogueGain") or 0, 1), int(ahora * 4) if e.nitidez is not None else 0)
        elif self.vista == "roi":
            clave_panel = ("roi", e.giro, repr(e.roi_borrador), e.roi_paso, e.roi_auto, repr(e.roi_detectada), e.hay_fondo,
                           e.roi_tutorial, e.teclado)
        elif self.vista == "calibrar":
            br = e.brillo or {}
            clave_panel = ("calibrar", e.paso, e.solo_fondo, e.solo_pez, e.camara_auto, e.fuente,
                           None if e.estimando_fondo is None else int(e.estimando_fondo * 20),
                           br.get("estado"), (br.get("nivel") or 0) // 8, repr(e.roi_borrador), repr(e.roi_detectada),
                           ap.get("estado"), int(ap.get("segundos", 0)), ap.get("cuadros", 0) // 15,
                           ap.get("detecciones", 0) // 20, repr(ap.get("filas")), ap.get("error"), e.teclado)
        elif self.vista == "aviso_canal":
            clave_panel = ("aviso", repr(e.objetos), e.luz, e.teclado)
        elif self.vista == "avanzada":
            clave_panel = ("avanzada", e.teclado)
        else:
            clave_panel = ("contando", e.total, e.grabando, int(e.grabacion_s), e.sesion_inicio, int(e.sesion_s),
                           e.estimando_fondo is not None, e.teclado)
        barra = ("barra", (0, 0, W, B), (datetime.now().strftime("%H:%M:%S"), getattr(p, "nombre", None),
                                         getattr(p, "estado", None), e.calibrado, tutorial, e.grabando,
                                         int(e.grabacion_s * 2)), self._barra)
        if completa:
            clave_inicio = (self.vista, getattr(p, "nombre", None), e.calibrado, e.calibracion_fecha, e.ultima,
                            e.equipo_calibrado, e.aprendido_fecha, repr(e.perfiles), e.perfil_sel, e.perfil_pag,
                            e.nombre_borrador, e.mayus, e.nombre_nuevo, tuple(e.sugerencias), e.pin_largo,
                            e.mensaje, tuple(e.avisos), e.sin_imagen,
                            None if e.revision is None else int(e.revision * 25), e.teclado)
            zonas = (barra, ("inicio", (0, B, W, H), clave_inicio, self._inicio))
        else:
            zonas = (barra, ("estado", (0, B + vh, vw, H), clave_estado,
                             self._avisos_tutorial if tutorial else self._estado),
                     ("panel", (vw, B, W, H), clave_panel,
                      {"camara": self._ajustes, "roi": self._panel_roi, "calibrar": self._panel_calibrar,
                       "aviso_canal": self._panel_aviso, "avanzada": self._panel_avanzada
                       }.get(self.vista, self._principal)))
        for nombre, (x0, y0, x1, y1), clave, dibujo in zonas:
            if clave != self._claves.get(nombre):
                im[y0:y1, x0:x1] = self._base[y0:y1, x0:x1]
                self.botones = []
                self._en_zona(im, (x0, y0, x1, y1), dibujo, e)
                self._claves[nombre], self._botones[nombre] = clave, self.botones
        if not completa:
            self._en_zona(im, (0, B, vw, B + vh), self._video, e)
        self.botones = [b for z in zonas for b in self._botones.get(z[0], [])]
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
            # Para el cliente importa si ESTE equipo se calibró (tutorial «Calibrar»), no el estado técnico
            # del perfil (que tras calibrar en vivo es «parcial» hasta validarlo con un lote contado a mano)
            color = ACENTO if self._tutorial else VERDE if e.calibrado else NARANJA
            estado = "calibrando…" if self._tutorial else "calibrado" if e.calibrado else "sin calibrar"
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
        x0, y0, vw, vh = 0, self.barra, self.vw, self._vh_uso
        if e.cuadro is None:
            cv2.rectangle(im, (x0, y0), (x0 + vw, y0 + vh), (0, 0, 0), -1)
            self._t(im, "Esperando la imagen…", vw // 2, y0 + vh // 2, 30, TENUE, False, "centro")
            return
        f = e.cuadro
        Wg, Hg = f.shape[1], f.shape[0]       # la imagen del conteo (girada, si hay giro)
        giro = 90 if e.giro == 90 else 0
        ancho, alto = (Hg, Wg) if giro else (Wg, Hg)   # la que se ve (la de la cámara)
        # Cabe entera: una imagen horizontal (1280x720) ocupa toda la zona; una vertical queda centrada
        # con franjas negras a los lados
        esc = min(vw / ancho, vh / alto)
        wi, h = round(ancho * esc), round(alto * esc)
        x0 = (vw - wi) // 2
        if wi < vw or h < vh:
            # Lo que la imagen no cubre lleva el color de la interfaz, no negro: en el tutorial la zona es
            # más alta y una imagen horizontal deja libre una franja debajo, que parecía un recuadro vacío
            im[y0:y0 + vh, :vw] = FONDO
        # INTER_LINEAR: 4 veces más rápido que INTER_AREA en la Pi (pantalla de 1280x720, imagen a 853x480).
        # Con giro: primero se achica y después se gira de vuelta (girar la imagen chica cuesta menos)
        tam = (h, wi) if giro else (wi, h)
        vista = f if (Wg, Hg) == tam else cv2.resize(f, tam, interpolation=cv2.INTER_LINEAR)
        if giro:
            vista = cv2.rotate(vista, cv2.ROTATE_90_COUNTERCLOCKWISE)
        im[y0:y0 + h, x0:x0 + wi] = vista
        p = e.perfil
        self._imagen = (esc, ancho, alto, x0, giro, Wg)

        def pt(x, y):
            """Punto de la imagen del conteo → píxel de la pantalla."""
            if giro:                          # deshacer «90° a la derecha»: (x, y) → (y, ancho - x)
                x, y = y, Wg - x
            return int(round(x * esc)) + x0, int(round(y * esc)) + y0

        def caja(x1, y1, x2, y2):
            """Rectángulo de la imagen del conteo → esquinas (arriba-izq., abajo-der.) en la pantalla."""
            (a, b), (c, d) = pt(x1, y1), pt(x2, y2)
            return (min(a, c), min(b, d)), (max(a, c), max(b, d))

        if (self.vista == "roi" or (self.vista == "calibrar" and e.paso == 2)) and e.roi_borrador:
            # ROI en edición: fuera de ella, la imagen se oscurece; su borde, en naranja
            r = e.roi_borrador
            (a, b), (c, d) = caja(r["roi_x0"], r["roi_y0"], Wg - r["roi_der"], Hg - r["roi_inf"])
            zona = im[y0:y0 + h, x0:x0 + wi]
            dentro = zona[b - y0:d - y0, a - x0:c - x0].copy()
            zona[:] = (zona * .35).astype(np.uint8)
            zona[b - y0:d - y0, a - x0:c - x0] = dentro
            cv2.rectangle(im, (a, b), (c - 1, d - 1), NARANJA, max(2, self._p(3)), cv2.LINE_AA)
        if p is not None:
            cv2.rectangle(im, *caja(p.roi_x0, p.roi_y0, Wg - 1 - p.roi_der, Hg - 1 - p.roi_inf), ACENTO, 1,
                          cv2.LINE_AA)
            if e.dets is not None:
                for d in e.dets:              # detecciones en coordenadas reducidas del ROI
                    cv2.rectangle(im, *caja(d[0] / p.fx + p.roi_x0, d[1] / p.fy + p.roi_y0,
                                            d[2] / p.fx + p.roi_x0, d[3] / p.fy + p.roi_y0), VERDE,
                                  max(1, self._p(2)), cv2.LINE_AA)
        if self.vista == "aviso_canal":
            g = max(3, self._p(4))
            for (a, b, c, d) in e.objetos:    # objetos quietos: marcados en rojo
                cv2.rectangle(im, *caja(a - 6, b - 6, c + 6, d + 6), ROJO, g, cv2.LINE_AA)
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
            self._t(im, "Preparando…", x + w // 2, y + self._p(34), 26, NARANJA, True, "centro")
            self._t(im, "El canal debe estar vacío y con el agua corriendo", x + w // 2, y + self._p(68), 20,
                    TEXTO, False, "centro")
            self._barra_progreso(im, x + self._p(30), y + self._p(92), w - self._p(60), self._p(18),
                                 e.estimando_fondo, NARANJA)

    def _avisos_tutorial(self, im, e: Estado):
        """Bajo la imagen, en el tutorial: el mensaje del momento y sólo los avisos graves (rojos: sin
        imagen, error de la cámara, cuadros perdidos, disco lleno). «Sin calibrar» o «exposición
        automática» no se muestran: es justo lo que se está arreglando."""
        m = self._p(16)
        avisos = ([e.mensaje] if e.mensaje else []) + [a for a in e.avisos if a[1] == ROJO]
        alto_av, sep = self._p(40), self._p(8)
        y = self.barra + self._vh_uso + m
        for t, color in avisos[:2]:
            self._caja(im, m, y, self.vw - 2 * m, alto_av, AVISO if color != VERDE else _bgr("#173a2f"), color, 6)
            t = ("⚠  " if self.letras.freetype and color != VERDE else "") + t
            self._t(im, self._ajustar(t, 19, self.vw - 2 * m - self._p(32)), m + self._p(16), y + alto_av // 2, 19, TEXTO)
            y += alto_av + sep

    def _estado(self, im, e: Estado):
        y0, m = self.barra + self._vh_uso, self._p(16)
        avisos = ([e.mensaje] if e.mensaje else []) + list(e.avisos)
        n_av = min(len(avisos), 2)
        alto_av, sep = self._p(40), self._p(8)
        alto_tarjeta = self.H - y0 - 2 * m - n_av * (alto_av + sep)
        if self.vista == "contando":
            self._tarjeta_conteo(im, e, m, y0 + m, self.vw - 2 * m, alto_tarjeta)
            self._avisos_abajo(im, avisos, n_av, alto_av, sep)
            return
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
        # (Fuera de «Contando»: en la configuración avanzada, los ajustes y la zona, para el técnico)
        proc = [("Pantalla", f"{e.pantalla_fps:.0f} fps" if e.pantalla_fps else "—", TEXTO)]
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
        self._avisos_abajo(im, avisos, n_av, alto_av, sep)

    def _tarjeta_conteo(self, im, e: Estado, x, y, w, h):
        """Bajo el video mientras se cuenta: perfil, grabación y disco, sin datos técnicos."""
        self._caja(im, x, y, w, h)
        filas = [("Perfil de pez", getattr(e.perfil, "nombre", "—"), TEXTO)]
        if e.grabando:
            filas.append(("Grabando video", f"{_hms(e.grabacion_s)}  ·  {tamano(e.grabacion_mb)}", ROJO))
        if e.disco_gb is not None:
            filas.append(("Espacio libre", f"{e.disco_gb:.0f} GB", ROJO if e.disco_gb < 5 else TEXTO))
        tx, tw = x + self._p(24), w - self._p(48)
        paso = min(self._p(40), (h - self._p(24)) // max(1, len(filas)))
        for j, (n, v, c) in enumerate(filas):
            yy = y + self._p(32) + j * paso
            self._t(im, n, tx, yy, 20, TENUE)
            self._t(im, self._ajustar(v, 20, tw // 2), tx + tw, yy, 20, c, False, "der")

    def _avisos_abajo(self, im, avisos, n_av, alto_av, sep):
        m = self._p(16)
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
        if e.sesion_inicio:
            self._t(im, f"desde las {e.sesion_inicio:%H:%M}  ·  lleva {_hms(e.sesion_s)}", cx, y + self._p(300), 22,
                    TEXTO, False, "centro")
        if e.estimando_fondo is not None:
            self._t(im, "Preparando: deje el canal vacío unos segundos", cx, y + self._p(338), 18, NARANJA, False,
                    "centro")
        # Botones: sólo lo que se usa mientras se cuenta
        bh, paso = self._p(84), self._p(100)
        by = y + alto + self._p(24)
        if e.grabando:
            self._boton(im, "grabar", x, by, w, bh, f"■  Detener grabación   {_hms(e.grabacion_s)}", "grabando", 26)
        else:
            self._boton(im, "grabar", x, by, w, bh, "●  Grabar video", "normal", 26)
        self._boton(im, "sesion", x, by + paso, w, bh, "Poner en cero", px=26)
        self._boton(im, "detener", x, by + 2 * paso, w, bh, "■  Detener conteo", "peligro", 26)
        if e.teclado:
            self._t(im, "Teclas:  g grabar · n poner en cero · t detener", cx, self.H - self._p(20), 16, TENUE, False,
                    "centro")

    # ------------------------------------------------------------------ inicio (sin video)
    def _inicio(self, im, e: Estado):
        m = self._p(16)
        cw = min(self.W - 2 * m, self._p(1180))
        x, cx = (self.W - cw) // 2, self.W // 2
        y = self.barra + self._p(36)
        if self.vista == "revisando":
            return self._revisando(im, e, x, y, cw)
        if self.vista == "perfiles":
            return self._perfiles(im, e)
        if self.vista == "renombrar":
            return self._renombrar(im, e)
        if self.vista == "pin":
            return self._pin(im, e)
        # Estado del equipo
        if e.sin_imagen:
            titulo, color = "Sin imagen de la cámara", ROJO
        elif e.calibrado:
            titulo, color = "Listo para contar", VERDE
        elif e.equipo_calibrado:
            titulo, color = "Falta aprender los peces", NARANJA
        else:
            titulo, color = "Falta calibrar", NARANJA
        alto = self._p(250)
        self._caja(im, x, y, cw, alto)
        cv2.circle(im, (x + self._p(46), y + self._p(56)), self._p(14), color, -1, cv2.LINE_AA)
        self._t(im, titulo, x + self._p(76), y + self._p(56), 40, color, True)
        f = e.ultima
        pez = getattr(e.perfil, "nombre", "—")
        filas = [("Perfil de pez", f"{pez}  ·  " + (f"aprendido el {e.aprendido_fecha[:10]}" if e.aprendido_fecha
                                                   else "sin aprender"), TEXTO if e.aprendido_fecha else NARANJA),
                 ("Calibración del equipo", e.calibracion_fecha or "nunca: pulse «Calibrar» antes de contar",
                  TEXTO if e.calibracion_fecha else NARANJA),
                 ("Último conteo", f"{f[1]} peces  ·  {f[0]:%d/%m %H:%M}" if f else "—", TEXTO)]
        for j, (n, v, c) in enumerate(filas):
            yy = y + self._p(124 + 40 * j)
            self._t(im, n, x + self._p(46), yy, 22, TENUE)
            self._t(im, v, x + cw - self._p(36), yy, 22, c, False, "der")
        # Los dos botones grandes
        yb = y + alto + self._p(30)
        bh, mitad = self._p(170), (cw - 2 * m) // 2
        self._boton(im, "comenzar", x, yb, mitad, bh, "▶  Comenzar conteo", "principal", 36)
        self._boton(im, "calibrar", x + cw - mitad, yb, mitad, bh, "Calibrar", "normal", 36)
        # Los tres pequeños
        yp = yb + bh + self._p(24)
        ph, tercio = self._p(76), (cw - 2 * m) // 3
        self._boton(im, "perfiles", x, yp, tercio, ph, "Perfiles de pez", px=22)
        self._boton(im, "avanzada", x + tercio + m, yp, tercio, ph, "Configuración avanzada", px=22)
        self._boton(im, "apagar", x + cw - tercio, yp, tercio, ph, "Apagar", "peligro", 22)
        # Mensaje o aviso
        avisos = ([e.mensaje] if e.mensaje else []) + [a for a in e.avisos if a[1] == ROJO]
        ya = yp + ph + self._p(30)
        for t, c in avisos[:2]:
            if ya + self._p(48) > self.H - self._p(40):
                break
            self._caja(im, x, ya, cw, self._p(48), AVISO if c != VERDE else _bgr("#173a2f"), c, 6)
            self._t(im, self._ajustar(t, 20, cw - self._p(40)), x + self._p(20), ya + self._p(24), 20, TEXTO)
            ya += self._p(58)
        if e.teclado:
            self._t(im, "Teclas:  i comenzar · k calibrar · p perfiles · v configuración avanzada", cx,
                    self.H - self._p(20), 16, TENUE, False, "centro")

    # ------------------------------------------------------------------ perfiles de pez
    def _perfiles(self, im, e: Estado):
        """Lista de perfiles (izquierda) y lo que se puede hacer con el elegido (derecha)."""
        m = self._p(16)
        cw = min(self.W - 2 * m, self._p(1600))
        x = (self.W - cw) // 2
        y = self.barra + self._p(24)
        self._t(im, "Perfiles de pez", x, y + self._p(24), 34, TEXTO, True)
        self._t(im, "Cada perfil guarda cómo son los peces que se cuentan (tamaño y velocidad). La luz y la zona"
                " del canal se calibran una vez y valen para todos.", x, y + self._p(70), 19, TENUE)
        y += self._p(110)
        lw = round(cw * .58)
        fh, sep = self._p(86), self._p(10)
        L = e.perfiles
        paginas = max(1, -(-len(L) // FILAS_PERFILES))
        pag = min(max(e.perfil_pag, 0), paginas - 1)
        filas = L[pag * FILAS_PERFILES:(pag + 1) * FILAS_PERFILES]
        # «Crear nuevo perfil de pez»: debajo de la lista, resaltado
        self._boton(im, "crear", x, y + len(filas) * (fh + sep), lw, self._p(76), "+  Crear nuevo perfil de pez",
                    "crear", 24)
        for j, d in enumerate(filas):
            yy = y + j * (fh + sep)
            sel = d["id"] == e.perfil_sel
            self._boton(im, f"sel:{d['id']}", x, yy, lw, fh, "", "principal" if sel else "normal")
            self._t(im, self._ajustar(d["nombre"], 24, lw - self._p(200)), x + self._p(24), yy + self._p(30),
                    24, TEXTO, True)
            tipo = "De fábrica" if d["fabrica"] else "Creado aquí"
            estado = (f"aprendido el {d['aprendido']}" if d["aprendido"] else
                      "valores de fábrica" if d["fabrica"] else "sin aprender")
            self._t(im, f"{tipo}  ·  ", x + self._p(24), yy + self._p(62), 18, TENUE)
            self._t(im, estado, x + self._p(24) + self.letras.ancho(f"{tipo}  ·  ", 18 * self.s), yy + self._p(62),
                    18, VERDE if d["aprendido"] else TENUE if d["fabrica"] else NARANJA)
            if d["en_uso"]:
                cw_ = self._p(120)
                cx_ = x + lw - cw_ - self._p(20)
                self._caja(im, cx_, yy + (fh - self._p(36)) // 2, cw_, self._p(36), _bgr("#173a2f"), VERDE, 18)
                self._t(im, "EN USO", cx_ + cw_ // 2, yy + fh // 2, 16, VERDE, True, "centro")
        if paginas > 1:
            yb = y + FILAS_PERFILES * (fh + sep) + self._p(92)
            bw = self._p(200)
            self._boton(im, "pag-", x, yb, bw, self._p(56), "Anterior", "normal" if pag > 0 else "tenue", 20)
            self._boton(im, "pag+", x + lw - bw, yb, bw, self._p(56), "Siguiente",
                        "normal" if pag < paginas - 1 else "tenue", 20)
            self._t(im, f"página {pag + 1} de {paginas}", x + lw // 2, yb + self._p(28), 18, TENUE, False, "centro")
        # Lo que se puede hacer con el elegido
        d = next((d for d in L if d["id"] == e.perfil_sel), None)
        rx, rw = x + lw + self._p(24), cw - lw - self._p(24)
        alto = self.H - y - self._p(140)
        self._caja(im, rx, y, rw, alto)
        if d is not None:
            tx, tw = rx + self._p(24), rw - self._p(48)
            yy = y + self._p(40)
            for linea in self._lineas(d["nombre"], 26, tw, True)[:2]:
                self._t(im, linea, tx, yy, 26, TEXTO, True)
                yy += self._p(36)
            yy = self._texto(im, ("De fábrica: no se cambia ni se elimina. Al aprender los peces se guarda una "
                                  "copia suya con lo aprendido.") if d["fabrica"] else
                             (f"Creado aquí. Aprendió los peces el {d['aprendido']}." if d["aprendido"]
                              else "Creado aquí. Todavía no aprendió los peces."), tx, yy + self._p(4), tw, 18,
                             TENUE, 28)
            botones = [
                ("usar", "En uso" if d["en_uso"] else "Usar este perfil", "tenue" if d["en_uso"] else "principal"),
                ("aprender", "Aprender los peces", "normal"),
                ("copiar", "Crear una copia", "normal"),
                ("renombrar", "Cambiar el nombre", "tenue" if d["fabrica"] else "normal"),
                ("eliminar", "Eliminar", "tenue" if d["fabrica"] or d["en_uso"] else "peligro"),
            ]
            bh, gap = self._p(64), self._p(12)
            yb = y + alto - len(botones) * bh - (len(botones) - 1) * gap - self._p(24)
            for i, (acc, txt, estilo) in enumerate(botones):
                self._boton(im, acc, tx, yb + i * (bh + gap), tw, bh, txt, estilo, 21)
            motivo = ("Los de fábrica no se renombran ni se eliminan" if d["fabrica"] else
                      "Está en uso: elija otro antes de eliminarlo" if d["en_uso"] else "")
            if motivo:
                self._t(im, motivo, tx + tw // 2, yb - self._p(22), 16, TENUE, False, "centro")
        bw = self._p(360)
        self._boton(im, "cancelar", x + cw - bw, self.H - self._p(104), bw, self._p(76), "Volver al inicio",
                    "normal", 24)
        self._mensaje_abajo(im, e, x, cw - bw - m)

    def _mensaje_abajo(self, im, e: Estado, x, w):
        """El último aviso (verde si salió bien), abajo a la izquierda."""
        if e.mensaje:
            t, c = e.mensaje
            bien = tuple(c) == tuple(VERDE)
            self._caja(im, x, self.H - self._p(98), w, self._p(64), _bgr("#173a2f") if bien else AVISO, c, 6)
            self._t(im, self._ajustar(t, 19, w - self._p(40)), x + self._p(20), self.H - self._p(66), 19, TEXTO)

    # ------------------------------------------------------------------ PIN de la configuración avanzada
    def _pin(self, im, e: Estado):
        cx = self.W // 2
        y = self.barra + self._p(60)
        self._t(im, "Configuración avanzada", cx, y + self._p(24), 34, TEXTO, True, "centro")
        self._t(im, "Es para el técnico. Para contar no hace falta entrar aquí.", cx, y + self._p(72), 20, TENUE,
                False, "centro")
        # Los puntos del PIN
        y += self._p(110)
        fw, fh = self._p(420), self._p(80)
        self._caja(im, cx - fw // 2, y, fw, fh, FONDO, ACENTO, 8)
        if e.pin_largo:
            sep = self._p(40)
            x0 = cx - (e.pin_largo - 1) * sep // 2
            for i in range(e.pin_largo):
                cv2.circle(im, (x0 + i * sep, y + fh // 2), self._p(10), TEXTO, -1, cv2.LINE_AA)
        else:
            self._t(im, "Escriba el PIN", cx, y + fh // 2, 24, BORDE, False, "centro")
        # Teclado numérico
        y += fh + self._p(30)
        kw, kh, g = self._p(132), self._p(96), self._p(12)
        x0 = cx - (3 * kw + 2 * g) // 2
        filas = (("1", "2", "3"), ("4", "5", "6"), ("7", "8", "9"), ("borrar", "0", "entrar_pin"))
        for f, fila in enumerate(filas):
            for c, t in enumerate(fila):
                xx, yy = x0 + c * (kw + g), y + f * (kh + g)
                if t == "borrar":
                    self._boton(im, "borrar", xx, yy, kw, kh, "Borrar", "normal", 22)
                elif t == "entrar_pin":
                    self._boton(im, "entrar_pin", xx, yy, kw, kh, "Entrar", "principal" if e.pin_largo else "tenue",
                                22)
                else:
                    self._boton(im, f"d:{t}", xx, yy, kw, kh, t, "normal", 34)
        m = self._p(16)
        cw = min(self.W - 2 * m, self._p(1600))
        x = (self.W - cw) // 2
        bw = self._p(360)
        self._boton(im, "cancelar", x + cw - bw, self.H - self._p(104), bw, self._p(76), "Volver al inicio",
                    "normal", 24)
        self._mensaje_abajo(im, e, x, cw - bw - m)

    # ------------------------------------------------------------------ renombrar (teclado en pantalla)
    def _renombrar(self, im, e: Estado):
        m = self._p(16)
        cw = min(self.W - 2 * m, self._p(1600))
        x = (self.W - cw) // 2
        y = self.barra + self._p(24)
        self._t(im, "Nombre del perfil nuevo" if e.nombre_nuevo else "Cambiar el nombre", x, y + self._p(24), 34,
                TEXTO, True)
        self._t(im, ("Parte de la trucha de fábrica y queda sin aprender. " if e.nombre_nuevo else "") +
                "Use un nombre que diga para qué peces es, por ejemplo la talla. Se puede cambiar después.",
                x, y + self._p(70), 19, TENUE)
        # El nombre escrito, con el cursor
        y += self._p(104)
        ch = self._p(84)
        self._caja(im, x, y, cw, ch, FONDO, ACENTO, 8)
        n = e.nombre_borrador
        if n:
            self._t(im, n, x + self._p(28), y + ch // 2, 34, TEXTO, True)
        else:
            self._t(im, "(escriba el nombre)", x + self._p(44), y + ch // 2, 30, BORDE)   # a la derecha del cursor
        xc = x + self._p(28) + (self.letras.ancho(n, 34 * self.s, True) if n else 0) + self._p(4)
        cv2.line(im, (xc, y + self._p(18)), (xc, y + ch - self._p(18)), ACENTO, max(2, self._p(3)))
        from .perfiles import LARGO_NOMBRE
        self._t(im, f"{len(n)}/{LARGO_NOMBRE}", x + cw - self._p(24), y + ch // 2, 18, TENUE, False, "der")
        # Nombres sugeridos
        y += ch + self._p(20)
        sh = self._p(60)
        if e.sugerencias:
            self._t(im, "Sugerencias:", x, y + sh // 2, 20, TENUE)
            sx = x + self._p(160)
            for i, sug in enumerate(e.sugerencias):
                sw = self.letras.ancho(sug, 21 * self.s) + self._p(56)
                self._boton(im, f"sug:{i}", sx, y, sw, sh, sug, "normal", 21)
                sx += sw + self._p(14)
        # Teclado
        y += sh + self._p(24)
        gap = self._p(10)
        kw = (cw - 11 * gap) // 12
        kh = self._p(84)
        for f, fila in enumerate(FILAS_TECLADO):
            fx = x + (cw - (len(fila) * kw + (len(fila) - 1) * gap)) // 2
            for j, c in enumerate(fila):
                self._boton(im, f"k:{c}", fx + j * (kw + gap), y + f * (kh + gap), kw, kh,
                            c.upper() if e.mayus else c, "normal", 30)
        yf = y + len(FILAS_TECLADO) * (kh + gap)
        anchos = (("mayus", "Mayús", 2, "principal" if e.mayus else "normal"), ("espacio", "Espacio", 6, "normal"),
                  ("borrar", "Borrar", 2, "normal"), ("limpiar", "Limpiar", 2, "normal"))
        fx = x
        for acc, txt, u, estilo in anchos:
            w = u * kw + (u - 1) * gap
            self._boton(im, acc, fx, yf, w, kh, txt, estilo, 24)
            fx += w + gap
        # Guardar y cancelar
        bw, bh = self._p(300), self._p(76)
        self._boton(im, "guardar_nombre", x + cw - 2 * bw - m, self.H - self._p(104), bw, bh, "Guardar",
                    "principal" if n.strip() else "tenue", 24)
        self._boton(im, "cancelar", x + cw - bw, self.H - self._p(104), bw, bh,
                    "Cancelar", "normal", 24)
        self._mensaje_abajo(im, e, x, cw - 2 * bw - 2 * m)
        if e.teclado:
            self._t(im, "También se puede escribir con un teclado: Enter guarda, Esc cancela.", x,
                    self.H - self._p(14), 15, TENUE)

    def _revisando(self, im, e: Estado, x, y, cw):
        alto = self._p(330)
        y += self._p(120)
        self._caja(im, x, y, cw, alto)
        cx = x + cw // 2
        self._t(im, "Revisando el canal…", cx, y + self._p(70), 40, ACENTO, True, "centro")
        self._t(im, "Se busca algún objeto quieto en el canal y si cambió la luz.", cx, y + self._p(130), 22,
                TEXTO, False, "centro")
        self._t(im, "Los peces pueden pasar normalmente.", cx, y + self._p(168), 22, TENUE, False, "centro")
        self._barra_progreso(im, x + self._p(60), y + self._p(210), cw - self._p(120), self._p(28),
                             e.revision or 0.0)
        bw = self._p(320)
        self._boton(im, "cancelar", cx - bw // 2, y + alto + self._p(40), bw, self._p(76), "Cancelar", px=24)

    # ------------------------------------------------------------------ antes de contar: algo raro
    def _texto(self, im, s, x, y, w, px=19, color=TEXTO, interlinea=30, negrita=False) -> int:
        """Párrafo partido en líneas; devuelve la y de debajo."""
        for linea in self._lineas(s, px, w, negrita):
            self._t(im, linea, x, y, px, color, negrita)
            y += self._p(interlinea)
        return y

    def _panel_aviso(self, im, e: Estado):
        m, x0 = self._p(16), self.vw
        x, w = x0 + m, self.W - x0 - 2 * m
        y = self.barra + m
        alto = self.H - self._p(360) - y
        self._caja(im, x, y, w, alto)
        self._t(im, "ANTES DE CONTAR", x + self._p(20), y + self._p(34), 18, ACENTO, True)
        yy, tw = y + self._p(84), w - self._p(40)
        if e.objetos:
            self._t(im, "Hay un objeto en el canal", x + self._p(20), yy, 28, ROJO, True)
            yy = self._texto(im, "Está marcado en rojo en la imagen. Retírelo: un objeto quieto puede tapar a los "
                                 "peces que pasen por encima.", x + self._p(20), yy + self._p(48), tw) + self._p(20)
        if e.luz is not None:
            self._t(im, "La iluminación cambió", x + self._p(20), yy, 28, NARANJA, True)
            sentido = "más clara" if e.luz > 0 else "más oscura"
            self._texto(im, f"La imagen está un {abs(e.luz) * 100:.0f} % {sentido} que en la calibración. Revise "
                            "la luz del canal; si el cambio es permanente, vuelva a calibrar.",
                        x + self._p(20), yy + self._p(48), tw)
        bh, paso = self._p(76), self._p(88)
        by = self.H - self._p(16) - 3 * paso
        self._boton(im, "revisar", x, by, w, bh, "Ya lo arreglé: revisar otra vez", "principal", 24)
        mitad = (w - m) // 2
        self._boton(im, "contar_igual", x, by + paso, mitad, bh, "Contar igual", px=24)
        self._boton(im, "calibrar", x + w - mitad, by + paso, mitad, bh, "Calibrar", px=24)
        self._boton(im, "cancelar", x, by + 2 * paso, w, bh, "Cancelar", px=24)

    # ------------------------------------------------------------------ configuración avanzada
    def _panel_avanzada(self, im, e: Estado):
        m, x0 = self._p(16), self.vw
        x, w = x0 + m, self.W - x0 - 2 * m
        y = self.barra + m
        self._caja(im, x, y, w, self._p(130))
        self._t(im, "CONFIGURACIÓN AVANZADA", x + self._p(20), y + self._p(34), 18, ACENTO, True)
        self._texto(im, "Para el técnico. Para contar no hace falta cambiar nada aquí.", x + self._p(20),
                    y + self._p(76), w - self._p(40), 19, TENUE)
        bh, paso = self._p(76), self._p(90)
        by = y + self._p(130) + self._p(24)
        for i, (a, t) in enumerate((("camara", "Ajustes de cámara y perfil"), ("roi", "Zona analizada (ROI)"),
                                    ("fondo", "Volver a estimar el fondo"), ("salir", "Salir del programa"))):
            self._boton(im, a, x, by + i * paso, w, bh, t, px=23)
        self._boton(im, "cancelar", x, self.H - self._p(96), w, self._p(76), "Volver al inicio", "principal", 24)
        if e.teclado:
            self._t(im, "Teclas:  c cámara · r ROI · f fondo · q salir · Esc volver", x + w // 2,
                    self.H - self._p(110), 16, TENUE, False, "centro")

    # ------------------------------------------------------------------ tutorial «Calibrar»
    def _pasos(self, im, x, y, w, actual: int):
        """Los 4 pasos como pastillas: hechos en verde, el actual resaltado."""
        n, sep = len(PASOS), self._p(10)
        pw = (w - (n - 1) * sep) // n
        for i, nombre in enumerate(PASOS):
            xx = x + i * (pw + sep)
            hecho, ahora = i < actual, i == actual
            self._caja(im, xx, y, pw, self._p(44), PRINCIPAL if ahora else FONDO,
                       ACENTO if ahora else VERDE if hecho else BORDE, 22)
            self._t(im, f"{'✓' if hecho and self.letras.freetype else i + 1}  {nombre}", xx + pw // 2,
                    y + self._p(22), 18, VERDE if hecho else TEXTO if ahora else TENUE, ahora, "centro")

    def _panel_calibrar(self, im, e: Estado):
        m, x0 = self._p(16), self.vw
        x, w = x0 + m, self.W - x0 - 2 * m
        y = self.barra + m
        if e.paso == 3:
            return self._panel_aprender(im, e, "APRENDER LOS PECES" if e.solo_pez else
                                        "PASO 4 DE 4 · APRENDER LOS PECES")
        tx, tw = x + self._p(20), w - self._p(40)
        alto = self.H - self._p(300) - y
        self._caja(im, x, y, w, alto)
        if e.solo_fondo:
            titulo = "VOLVER A ESTIMAR EL FONDO"
            yy = y + self._p(80)
        else:
            titulo = f"CALIBRAR · PASO {e.paso + 1} DE 4"
            self._pasos(im, x + self._p(16), y + self._p(52), w - self._p(32), e.paso)
            yy = y + self._p(136)
        self._t(im, titulo, tx, y + self._p(30), 18, ACENTO, True)
        if e.paso == 0:
            # El enfoque NO está aquí: la cámara mira hacia abajo y no se alcanza el lente; se enfoca al
            # instalar (Configuración avanzada → Ajustes de cámara). Aquí, lo que el cliente sí arregla: la luz
            self._t(im, "Luz y cámara", tx, yy, 28, TEXTO, True)
            yy += self._p(48)
            for s in ("1.  Encienda la luz del canal y deje correr el agua.",
                      "2.  Revise que nada tape la cámara ni el canal.",
                      "3.  Cuando abajo diga «Imagen correcta», pulse «Continuar»."
                      + ("  La exposición se fija sola con la luz actual." if e.camara_auto else "")):
                yy = self._texto(im, s, tx, yy, tw) + self._p(6)
            b = e.brillo or {}
            est = b.get("estado")
            color = {"ok": VERDE, "clara": NARANJA}.get(est, ROJO)
            yy += self._p(14)
            marca = ("✓  " if est == "ok" else "⚠  ") if self.letras.freetype else ""
            mensaje = marca + b.get("texto", "Revisando…")
            n = len(self._lineas(mensaje, 19, tw - self._p(24), True))
            self._caja(im, tx - self._p(4), yy, tw + self._p(8), self._p(76 + 28 * n), FONDO, color, 8)
            self._t(im, "REVISIÓN DE LA IMAGEN", tx + self._p(12), yy + self._p(24), 15, ACENTO, True)
            self._texto(im, mensaje, tx + self._p(12), yy + self._p(60), tw - self._p(24), 19, color, 28, True)
        elif e.paso == 1:
            self._t(im, "Fondo del canal vacío", tx, yy, 28, TEXTO, True)
            yy += self._p(48)
            for s in ("1.  Retire todos los peces y objetos del canal.",
                      "2.  Deje el agua corriendo y la luz encendida, como al contar.",
                      "3.  Pulse «Continuar» y no toque nada durante unos segundos."):
                yy = self._texto(im, s, tx, yy, tw) + self._p(6)
            if e.estimando_fondo is not None:
                yy += self._p(14)
                self._t(im, "Mirando el canal vacío… no toque nada", tx, yy, 20, NARANJA, True)
                self._barra_progreso(im, tx, yy + self._p(22), tw, self._p(22), e.estimando_fondo, NARANJA)
            elif not e.solo_fondo:
                self._texto(im, "Se guarda y se usa en cada conteo: no hará falta vaciar el canal al comenzar.",
                            tx, yy + self._p(14), tw, 17, TENUE, 26)
        elif e.paso == 2:
            self._t(im, "Zona analizada", tx, yy, 28, TEXTO, True)
            yy += self._p(48)
            for s in ("El recuadro naranja es la parte del canal que se analiza; fuera de él no se cuenta nada.",
                      "¿Cubre sólo el canal, sin paredes ni bordes oscuros?",
                      "•  Sí: pulse «Es correcta».",
                      "•  No: pulse «Ajustar a mano» y mueva los bordes tocando la imagen o con − y +."):
                yy = self._texto(im, s, tx, yy, tw) + self._p(6)
            d = e.roi_detectada
            self._t(im, "Encontrada automáticamente" if d else
                    "No se encontraron los bordes del canal: se muestra la zona anterior", tx, yy + self._p(14), 17,
                    VERDE if d else NARANJA)
        # Botones
        bh, paso = self._p(76), self._p(88)
        mitad = (w - m) // 2
        by = self.H - self._p(16) - 2 * paso
        if e.paso == 2:
            self._boton(im, "ajustar_roi", x, by, w, bh, "Ajustar a mano", px=24)
            self._boton(im, "continuar", x, by + paso, mitad, bh, "Es correcta", "principal", 24)
        else:
            estimando = e.paso == 1 and e.estimando_fondo is not None
            sin_luz = e.paso == 0 and (e.brillo or {}).get("estado") in ("oscura", "sin_imagen", None)
            self._boton(im, "continuar", x, by + paso, mitad, bh, "Continuar",
                        "tenue" if estimando or sin_luz else "principal", 24)
        self._boton(im, "cancelar", x + w - mitad, by + paso, mitad, bh, "Cancelar", px=24)

    def _lineas(self, s: str, px: float, ancho: int, negrita: bool = False) -> list[str]:
        """Parte un texto en líneas que caben en ``ancho`` píxeles."""
        lineas, actual = [], ""
        for palabra in s.split():
            prueba = f"{actual} {palabra}".strip()
            if actual and self.letras.ancho(prueba, px * self.s, negrita) > ancho:
                lineas.append(actual)
                actual = palabra
            else:
                actual = prueba
        return lineas + ([actual] if actual else [])

    def _panel_aprender(self, im, e: Estado, titulo: str = "APRENDER LOS PECES"):
        from .aprender import MINIMO_S, SUGERIDO_S
        m, x0 = self._p(16), self.vw
        W = self.W - x0
        x, w = x0 + m, W - 2 * m
        y = self.barra + m
        ap = e.aprender or {}
        estado = ap.get("estado", "recolectando")
        seg = ap.get("segundos", 0.0)
        tx, tw = x + self._p(20), w - self._p(40)
        mitad, by, bh = (w - m) // 2, self.H - self._p(104), self._p(76)
        if estado == "esperando":
            # Antes de empezar: todo el panel para explicar, con calma (el tiempo todavía no corre)
            self._caja(im, x, y, w, by - self._p(16) - y)
            self._t(im, titulo, tx, y + self._p(34), 18, ACENTO, True)
            yy = self._texto(im, "Que el contador conozca a sus peces", tx, y + self._p(80), tw, 26, TEXTO, 36, True)
            yy = self._texto(im, "Durante 1 a 2 minutos el contador mira a sus peces mientras pasan, para aprender "
                                 "cuánto miden y qué tan rápido nadan. No hace falta contarlos a mano.",
                             tx, yy + self._p(8), tw, 19, TEXTO, 28)
            self._t(im, "Cómo hacerlo", tx, yy + self._p(22), 19, ACENTO, True)
            yy += self._p(56)
            for i, s in enumerate(("Tenga los peces listos para soltarlos al canal.",
                                   "Pulse «Comenzar a aprender». Desde ese momento corre el tiempo.",
                                   "Suelte los peces como lo hace siempre: solos o en grupo, a su ritmo.",
                                   f"Cuando la barra se llene ({SUGERIDO_S // 60} min {SUGERIDO_S % 60} s), "
                                   "pulse «Calcular».",
                                   "Revise el resultado y pulse «Guardar y usar». ¡Listo!")):
                self._t(im, f"{i + 1}.", tx, yy, 19, ACENTO, True)
                yy = self._texto(im, s, tx + self._p(30), yy, tw - self._p(30), 19, TEXTO, 28) + self._p(8)
            self._texto(im, "Mientras más peces pasen, mejor aprende. El equipo ya quedó calibrado: si hoy pasan "
                        "pocos peces, puede cancelar y aprenderlos otro día.",
                        tx, yy + self._p(10), tw, 17, TENUE, 26)
            self._boton(im, "empezar", x, by, mitad, bh, "▶  Comenzar a aprender", "principal", 21)
            self._boton(im, "cancelar", x + w - mitad, by, mitad, bh, "Cancelar", px=24)
            return
        # Qué hacer ahora
        alto = self._p(196)
        self._caja(im, x, y, w, alto)
        self._t(im, titulo, tx, y + self._p(34), 18, ACENTO, True)
        encabezado, texto, color = {
            "recolectando": ("Aprendiendo…", "Suelte los peces como siempre. Cuando la barra se llene, pulse "
                                             "«Calcular».", VERDE),
            "calculando": ("Calculando…", "Espere unos segundos.", NARANJA),
            "listo": ("¡Terminado!", "Revise el resultado de abajo y pulse «Guardar y usar» para terminar la "
                                     "calibración.", VERDE),
            "error": (ap.get("titulo_error") or "No se pudo terminar", "Lea el mensaje de abajo.", ROJO),
        }.get(estado, ("", "", TEXTO))
        self._t(im, encabezado, tx, y + self._p(80), 26, color, True)
        self._texto(im, texto, tx, y + self._p(122), tw, 19, TEXTO, 28)
        # Avance
        y2 = y + alto + m
        alto2 = self._p(150)
        self._caja(im, x, y2, w, alto2)
        self._t(im, "AVANCE", x + self._p(20), y2 + self._p(32), 16, ACENTO, True)
        self._t(im, f"{_hms(seg)[2:]}  de  {_hms(SUGERIDO_S)[2:]} sugeridos", x + w - self._p(20), y2 + self._p(32),
                18, TEXTO, False, "der")
        self._barra_progreso(im, x + self._p(20), y2 + self._p(52), w - self._p(40), self._p(22),
                             min(seg / SUGERIDO_S, 1.0), VERDE if seg >= SUGERIDO_S else BARRA_PROG)
        if estado == "recolectando" and seg >= 20 and not ap.get("detecciones", 0):
            self._t(im, "Todavía no se ve ningún pez: suelte peces al canal.", tx, y2 + self._p(115), 18,
                    NARANJA, True)
        elif estado == "error" and ap.get("avance") is not None:
            self._t(im, "De los peces necesarios lleva:", tx, y2 + self._p(100), 18, TENUE)
            self._barra_progreso(im, tx, y2 + self._p(116), tw, self._p(18), ap["avance"], NARANJA)
        elif estado == "recolectando":
            self._texto(im, "Siga soltando peces mientras corre el tiempo.", tx, y2 + self._p(100), tw, 18, TENUE)
        # Resultado
        y3 = y2 + alto2 + m
        alto3 = self.H - self._p(130) - y3
        self._caja(im, x, y3, w, alto3)
        self._t(im, "RESULTADO", x + self._p(20), y3 + self._p(32), 16, ACENTO, True)
        if estado == "recolectando":
            self._texto(im, "Aparece aquí después de pulsar «Calcular»." if seg >= MINIMO_S else
                        f"«Calcular» se activa a los {MINIMO_S} segundos.", tx, y3 + self._p(72), tw, 18, TENUE)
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
            self._t(im, "Se guarda en el perfil; lo anterior queda de respaldo.", x + w // 2,
                    y3 + alto3 - self._p(22), 16, TENUE, False, "centro")
        # Botones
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
        from .ajustes import AjustesCamara, nombre_sentido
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
            ("Sentido de los peces", nombre_sentido(e.perfil, a.invertido), "sen", True),
            ("Perfil de pez", self._ajustar(e.perfil_borrador_nombre or e.perfil_borrador, 20, self._p(160)),
             "per", True),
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
        self._t(im, "Si cambia la luz, los cuadros/s o el sentido, hay que calibrar otra vez", cx,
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
        # Los márgenes, como se ven en la pantalla (con el giro, cada uno es otra clave del perfil)
        claves = margenes_vista(e.giro)
        filas = [(n, f"{r.get(k, 0)} px", BOTON_ROI[k]) for n, k in zip(NOMBRES_MARGEN, claves)]
        filas.append(("Paso", f"{e.roi_paso} px", "paso"))
        if not e.roi_tutorial:
            # Sólo para el técnico: en el tutorial la zona se detecta siempre y se confirma a la vista
            filas.append(("Actualizar sola", "sí" if e.roi_auto else "no", "auto"))
        alto_fila = self._p(66)
        alto = self._p(70) + len(filas) * alto_fila
        self._caja(im, x, y, w, alto)
        self._t(im, "ZONA ANALIZADA (ROI)", x + self._p(20), y + self._p(34), 18, ACENTO, True)
        if p is not None and r:
            zw, zh = p.ancho - r["roi_x0"] - r["roi_der"], p.alto - r["roi_y0"] - r["roi_inf"]
            if e.giro == 90:
                zw, zh = zh, zw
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
        self._boton(im, "detectar", x, yb, w, self._p(64), "Detección automática",
                    "normal" if e.hay_fondo else "tenue", 21)
        d = e.roi_detectada
        txt = ("Detectada: " + " · ".join(f"{n} {d[k]}" for n, k in zip(("izq.", "sup.", "der.", "inf."), claves))
               if d else "Detectada: —" if e.hay_fondo else "Esperando el fondo (canal vacío)…")
        self._t(im, txt, cx := x + w // 2, yb + self._p(90), 18, TEXTO if d else TENUE, False, "centro")
        # Ayuda
        yn = yb + self._p(126)
        self._caja(im, x, yn, w, self._p(104))
        self._t(im, "Toque la imagen para mover el borde más cercano.", x + self._p(20), yn + self._p(32), 18, TEXTO)
        self._t(im, "Fuera de la zona naranja no se analiza nada.", x + self._p(20), yn + self._p(70), 18, TENUE)
        self._t(im, "Al aplicar se guarda y se vuelve al tutorial" if e.roi_tutorial else
                "Al aplicar se guarda en el perfil, sin volver a estimar el fondo", cx,
                self.H - self._p(118), 17, NARANJA, False, "centro")
        mitad = (w - m) // 2
        self._boton(im, "aplicar", x, self.H - self._p(96), mitad, self._p(76), "Aplicar", "principal", 24)
        self._boton(im, "cancelar", x + w - mitad, self.H - self._p(96), mitad, self._p(76), "Cancelar", px=24)

    def _dialogo(self, im):
        texto, accion, si, accion_no, no = self.dialogo
        lineas = texto.split("\n")
        w, h = self._p(860), self._p(220 + 44 * len(lineas))
        x, y = (self.W - w) // 2, (self.H - h) // 2
        self._caja(im, x, y, w, h, PANEL, ACENTO, 12)
        for j, linea in enumerate(lineas):
            self._t(im, linea, x + w // 2, y + self._p(70 + 44 * j), 30 if j == 0 else 22,
                    TEXTO if j == 0 else TENUE, j == 0, "centro")
        bh = self._p(76)
        yb = y + h - bh - self._p(36)
        estilo = "peligro" if accion in ("salir_si", "apagar_si", "sesion_si", "detener_si") else "principal"
        if accion_no == "cancelar":
            bw = self._p(350)
            self._boton(im, accion, x + self._p(60), yb, bw, bh, si, estilo, 24)
            self._boton(im, accion_no, x + w - bw - self._p(60), yb, bw, bh, no, px=24)
        else:                                 # dos opciones distintas: además, «Volver» (no hacer nada)
            m, g = self._p(40), self._p(20)
            bw = (w - 2 * m - 2 * g) // 3
            self._boton(im, accion, x + m, yb, bw, bh, si, estilo, 22)
            self._boton(im, accion_no, x + m + bw + g, yb, bw, bh, no, px=22)
            self._boton(im, "cancelar", x + m + 2 * (bw + g), yb, bw, bh, "Volver", px=22)
