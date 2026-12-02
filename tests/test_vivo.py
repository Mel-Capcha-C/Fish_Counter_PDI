"""Conteo en vivo: lo que se puede probar sin cámara ni pantalla."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fishcounter.core import perfil as pf  # noqa: E402
from fishcounter.core.motor import Conteo  # noqa: E402
from fishcounter.vivo import ajustes as aj  # noqa: E402
from fishcounter.vivo.app import main  # noqa: E402
from fishcounter.vivo.grabadora import Grabadora  # noqa: E402
from fishcounter.vivo.pantalla import Estado, Pantalla  # noqa: E402
from fishcounter.vivo.registro import Contador, Sesion  # noqa: E402


def video_sintetico(ruta: str, n: int = 150):
    """Canal claro y vacío 2 s; luego manchas oscuras que suben (sólo para probar el cableado)."""
    w = cv2.VideoWriter(ruta, cv2.VideoWriter_fourcc(*"MJPG"), 30, (1280, 720))
    for k in range(n):
        f = np.full((720, 1280, 3), 205, np.uint8)
        if k >= 60:
            for j in range(3):
                cv2.ellipse(f, (300 + j * 350, 800 - (k - 60) * 6 - j * 60), (60, 16), 90, 0, 360, (70, 70, 70), -1)
        w.write(f)
    w.release()


class Ajustes(unittest.TestCase):
    def test_argumentos(self):
        a = aj.AjustesCamara()
        self.assertEqual(a.argumentos(), ["--framerate", "30"])
        self.assertTrue(a.automatica)
        a = aj.AjustesCamara(exposicion_us=2000, ganancia=2.0, balance=[3.2, 1.4], fps=60, invertido=True)
        self.assertEqual(a.argumentos(), ["--framerate", "60", "--shutter", "2000", "--gain", "2",
                                          "--awbgains", "3.2000,1.4000", "--hflip", "--vflip"])
        self.assertFalse(a.automatica)
        self.assertEqual(a.exposicion_max, 16666)

    def test_siguiente(self):
        self.assertEqual(aj.siguiente(aj.EXPOSICIONES, 0, 1), 100)
        self.assertEqual(aj.siguiente(aj.EXPOSICIONES, 0, -1), 0)
        self.assertEqual(aj.siguiente(aj.EXPOSICIONES, 16000, 1, maximo=16666), 16000)
        self.assertEqual(aj.siguiente(aj.EXPOSICIONES, 1900, 1), 3000)     # desde el más cercano (2000)

    def test_guardar_y_cargar(self):
        with tempfile.TemporaryDirectory() as d:
            r = Path(d) / "c" / "vivo.json"
            self.assertEqual(aj.cargar(r).perfil, "trucha")                # sin archivo: de fábrica
            cfg = aj.Configuracion(perfil="lubina", camara=aj.AjustesCamara(exposicion_us=500, balance=[1, 2]))
            aj.guardar(cfg, r)
            c2 = aj.cargar(r)
            self.assertEqual((c2.perfil, c2.camara.exposicion_us, c2.camara.balance), ("lubina", 500, [1, 2]))
            r.write_text("{dañado", encoding="utf-8")
            self.assertEqual(aj.cargar(r).perfil, "trucha")


class PantallaBotones(unittest.TestCase):
    def setUp(self):
        self.p = pf.cargar("lubina")
        self.e = Estado(cuadro=np.zeros((720, 1280, 3), np.uint8), perfil=self.p, fuente="camara",
                        ajustes=aj.AjustesCamara(), borrador=aj.AjustesCamara(), perfil_borrador="lubina")

    def _centro(self, pa, accion):
        b = next(b for b in pa.botones if b.accion == accion)
        return b.x + b.w // 2, b.y + b.h // 2

    def test_clics_y_teclas(self):
        for w, h in ((1920, 1080), (1280, 720)):
            pa = Pantalla(w, h)
            for vista, acciones, tecla in (("inicio", ("comenzar", "calibrar", "avanzada", "apagar"), ("i", "comenzar")),
                                           ("contando", ("grabar", "sesion", "detener"), ("g", "grabar")),
                                           ("avanzada", ("camara", "roi", "fondo", "salir", "cancelar"), ("f", "fondo"))):
                pa.vista = vista
                im = pa.dibujar(self.e)
                self.assertEqual(im.shape, (h, w, 3))
                self.assertEqual(sorted(b.accion for b in pa.botones), sorted(acciones), vista)
                for a in acciones:
                    self.assertEqual(pa.clic(*self._centro(pa, a)), a)
                    x, y = self._centro(pa, a)
                    self.assertTrue(0 <= x < w and 0 <= y < h)
                self.assertEqual(pa.tecla(tecla[0]), tecla[1])
            self.assertEqual(pa.clic(5, h // 2), "")                       # sobre la imagen
            self.assertEqual(pa.tecla("g"), "")                            # sin botón «grabar» en esta vista
            pa.vista = "camara"
            pa.dibujar(self.e)
            for a in ("exp-", "exp+", "gan+", "bal+", "fps+", "sen+", "sen-", "per+", "aplicar", "cancelar"):
                self.assertEqual(pa.clic(*self._centro(pa, a)), a)
            pa.vista = "roi"
            e = Estado(**{**vars(self.e), "roi_borrador": dict(roi_x0=0, roi_y0=0, roi_der=150, roi_inf=0),
                          "hay_fondo": True})
            pa.dibujar(e)
            for a in ("rx0-", "rx0+", "ry0+", "rde-", "rin+", "paso+", "auto-", "detectar", "aplicar", "cancelar"):
                self.assertEqual(pa.clic(*self._centro(pa, a)), a)
                x, y = self._centro(pa, a)
                self.assertTrue(0 <= x < w and 0 <= y < h)
            # Un toque en la imagen devuelve el punto en píxeles de la cámara
            esc = pa.vw / 1280
            a = pa.clic(round(640 * esc), pa.barra + round(360 * esc))
            self.assertTrue(a.startswith("roi_en:"))
            x, y = (int(v) for v in a[7:].split(","))
            self.assertLessEqual(max(abs(x - 640), abs(y - 360)), 2)      # redondeo de la escala de la pantalla
            self.assertEqual(pa.tecla("d"), "detectar")

    def test_dialogo_tiene_prioridad(self):
        pa = Pantalla()
        pa.dibujar(self.e)
        debajo = self._centro(pa, "avanzada")
        pa.preguntar("Apagar?", "apagar_si", "SI")
        pa.dibujar(self.e)
        self.assertEqual(pa.clic(*self._centro(pa, "apagar_si")), "apagar_si")
        self.assertNotEqual(pa.clic(*debajo), "avanzada")
        self.assertEqual(pa.tecla("s"), "apagar_si")
        self.assertEqual(pa.tecla("\x1b"), "cancelar")
        self.assertEqual(pa.tecla("g"), "")
        # Diálogo con dos opciones propias (sugerencia de calibrar)
        pa.preguntar("Sin calibrar\nlinea 2\nlinea 3", "calibrar", "Calibrar ahora", "contar_igual", "Contar igual")
        pa.dibujar(self.e)
        self.assertEqual(sorted(b.accion for b in pa.botones), ["calibrar", "contar_igual"])
        self.assertEqual(pa.tecla("n"), "contar_igual")
        self.assertTrue(all(b.y + b.h <= 1080 for b in pa.botones))


class PantallaAprender(unittest.TestCase):
    def test_todos_los_estados(self):
        p = pf.cargar("juguete")
        f = np.full((p.alto, p.ancho, 3), 200, np.uint8)
        casos = {
            "esperando": (dict(), ["empezar", "cancelar"], "principal"),
            "recolectando": (dict(segundos=4.0), ["calcular", "cancelar"], "tenue"),
            "calculando": (dict(segundos=40.0), ["calcular", "cancelar"], "tenue"),
            "listo": (dict(filas=[("Dirección", "hacia la derecha  ✓"), ("Avance por cuadro", "102 px")],
                           avisos=["El salto variaba " * 10]), ["guardar", "cancelar"], "principal"),
            "error": (dict(error="Todavía hay pocos peces reconocibles " * 6), ["seguir", "cancelar"], "principal"),
        }
        for tam in ((1920, 1080), (1280, 720)):
            pa = Pantalla(*tam)
            pa.vista = "calibrar"                                      # paso 4 del tutorial
            for estado, (extra, acciones, estilo) in casos.items():
                ap = dict(estado=estado, segundos=0.0, cuadros=300, detecciones=900, filas=[], avisos=[], error="")
                ap.update(extra)
                pa.dibujar(Estado(cuadro=f, perfil=p, fuente="video", aprender=ap, paso=3))
                self.assertEqual([b.accion for b in pa.botones], acciones, estado)
                self.assertEqual(pa.botones[0].estilo, estilo, estado)
                b = pa.botones[0]
                self.assertTrue(0 <= b.x and b.x + b.w <= tam[0] and b.y + b.h <= tam[1])


class PantallaTutorial(unittest.TestCase):
    """Cada pantalla nueva se dibuja en los dos tamaños, con sus botones dentro de la pantalla."""

    def test_vistas(self):
        p = pf.cargar("juguete")
        f = np.full((p.alto, p.ancho, 3), 200, np.uint8)
        roi = {k: getattr(p, k) for k in pf.ROI}
        casos = [
            ("calibrar", dict(paso=0, camara_auto=True, brillo=dict(estado="ok", texto="Imagen correcta", nivel=180)),
             ["continuar", "cancelar"]),
            ("calibrar", dict(paso=0, brillo=dict(estado="oscura", texto="Muy oscura " * 12, nivel=20)),
             ["cancelar"]),                                                   # «Continuar» apagado sin luz
            ("calibrar", dict(paso=1), ["continuar", "cancelar"]),
            ("calibrar", dict(paso=1, estimando_fondo=.4), ["cancelar"]),            # «Continuar» apagado
            ("calibrar", dict(paso=1, solo_fondo=True), ["continuar", "cancelar"]),
            ("calibrar", dict(paso=2, roi_borrador=roi, roi_detectada=roi), ["ajustar_roi", "continuar", "cancelar"]),
            ("aviso_canal", dict(objetos=[(100, 200, 300, 500)], luz=-.3),
             ["revisar", "contar_igual", "calibrar", "cancelar"]),
            ("revisando", dict(revision=.5), ["cancelar"]),
            ("inicio", dict(calibrado=True, calibracion_fecha="01/12/2026 10:00", ultima=(datetime(2026, 12, 1), 37),
                            mensaje=("Conteo terminado: 37 peces", (0, 200, 0))),
             ["comenzar", "calibrar", "avanzada", "apagar"]),
        ]
        for tam in ((1920, 1080), (1280, 720)):
            pa = Pantalla(*tam)
            for vista, extra, acciones in casos:
                pa.vista = vista
                pa.dibujar(Estado(cuadro=f, perfil=p, fuente="camara", ajustes=aj.AjustesCamara(), **extra))
                activos = [b.accion for b in pa.botones if b.estilo != "tenue"]
                self.assertEqual(activos, acciones, (tam, vista, extra))
                for b in pa.botones:
                    self.assertTrue(0 <= b.x and b.x + b.w <= tam[0] and b.y + b.h <= tam[1], (vista, b))

    def test_brillo(self):
        from fishcounter.vivo.revision import evaluar_brillo
        p = pf.cargar("lubina")
        claro = np.full((720, 1280, 3), 200, np.uint8)
        self.assertEqual(evaluar_brillo(claro, p)["estado"], "ok")
        self.assertEqual(evaluar_brillo(claro // 5, p)["estado"], "oscura")
        self.assertEqual(evaluar_brillo(None, p)["estado"], "sin_imagen")
        quemado = claro.copy()
        quemado[200:500, 300:900] = 255                                   # un reflejo grande
        self.assertEqual(evaluar_brillo(quemado, p)["estado"], "clara")
        # En automático, la exposición al límite delata la falta de luz aunque la imagen se vea clara
        self.assertEqual(evaluar_brillo(claro, p, {"ExposureTime": 33000}, 33333)["estado"], "oscura")
        self.assertEqual(evaluar_brillo(claro, p, {"ExposureTime": 4000}, 33333)["estado"], "ok")

    def test_inicio_sin_video(self):
        p = pf.cargar("lubina")
        pa = Pantalla(1280, 720)
        blanco = np.full((720, 1280, 3), 255, np.uint8)
        im = pa.dibujar(Estado(cuadro=blanco, perfil=p, fuente="camara"))
        self.assertFalse((im[pa.barra:, :] == 255).all(2).any())           # la imagen de la cámara no aparece
        pa.vista = "contando"
        im = pa.dibujar(Estado(cuadro=blanco, perfil=p, fuente="camara"))
        self.assertTrue((im[pa.barra + 10, 10:100] == 255).all())          # al contar, sí
        pa.vista = "inicio"
        im = pa.dibujar(Estado(cuadro=blanco, perfil=p, fuente="camara"))
        self.assertFalse((im[pa.barra:, :] == 255).all(2).any())           # al volver se borra entera

    def test_tutorial_sin_tarjetas_ni_aviso_de_calibrar(self):
        """En la calibración: sin tarjetas técnicas, la imagen más alta y sólo los avisos rojos."""
        import fishcounter.vivo.pantalla as mp
        p = pf.cargar("juguete")
        f = np.full((p.alto, p.ancho, 3), 200, np.uint8)
        naranja = [("Equipo sin calibrar: el conteo podría ser erróneo", mp.NARANJA)]
        for tam in ((1920, 1080), (1280, 720)):
            pa = Pantalla(*tam)
            pa.vista = "calibrar"
            fondo_abajo = []
            for avisos in ([], naranja, naranja + [("La cámara no envía imagen", mp.ROJO)]):
                im = pa.dibujar(Estado(cuadro=f, perfil=p, fuente="camara", paso=0, avisos=avisos)).copy()
                fondo_abajo.append(im[pa.barra + pa._vh_uso:, :pa.vw])
            self.assertGreater(pa._vh_uso, pa.vh)                          # la imagen gana el alto
            self.assertTrue((fondo_abajo[0] == fondo_abajo[1]).all())       # «sin calibrar» no se muestra
            self.assertFalse((fondo_abajo[0] == fondo_abajo[2]).all())      # un aviso rojo, sí
            self.assertTrue((fondo_abajo[0] == mp.FONDO).all())             # y nada más (sin tarjetas)
            # Desde la avanzada, la ROI se ve como antes (con las tarjetas)
            pa.vista = "roi"
            pa.dibujar(Estado(cuadro=f, perfil=p, fuente="camara", roi_borrador={k: getattr(p, k) for k in pf.ROI}))
            self.assertEqual(pa._vh_uso, pa.vh)
            pa.dibujar(Estado(cuadro=f, perfil=p, fuente="camara", roi_tutorial=True,
                              roi_borrador={k: getattr(p, k) for k in pf.ROI}))
            self.assertEqual(pa._vh_uso, pa.vh_tutorial)


class ZonasSinFugas(unittest.TestCase):
    """Cada zona se redibuja a su ritmo: lo que una pinta fuera de sí quedaba parpadeando en la vecina."""

    def test_el_video_no_pinta_fuera_de_su_zona(self):
        from datetime import datetime
        from unittest import mock
        import fishcounter.vivo.pantalla as mp
        fijo = datetime(2026, 12, 1, 10, 0, 0)
        reloj = mock.Mock(now=mock.Mock(return_value=fijo))
        for perfil, tam, vista in (("lubina", (1920, 1080), "contando"), ("lubina", (1280, 720), "roi"),
                                   ("juguete", (1920, 1080), "contando"), ("juguete", (1280, 720), "roi"),
                                   ("juguete", (1280, 720), "calibrar"), ("lubina", (1920, 1080), "calibrar")):
            p = pf.cargar(perfil)
            pa = Pantalla(*tam)
            pa.vista = vista
            f = np.full((p.alto, p.ancho, 3), 200, np.uint8)
            roi = {k: getattr(p, k) for k in pf.ROI}
            imgs = []
            for dets in (np.zeros((0, 6)), np.array([[0, 0, 1280, 720, 1, 1], [1100, 600, 1280, 720, 1, 1]], float)):
                e = Estado(cuadro=f, dets=dets, perfil=p, fuente="video", fps=30, fps_nominal=30, roi_borrador=roi,
                           roi_paso=10, paso=2, avisos=[("aviso muy largo " * 20, mp.ROJO)])
                with mock.patch.object(mp.time, "monotonic", return_value=100.0), mock.patch.object(mp, "datetime", reloj):
                    imgs.append(pa.dibujar(e).copy())
            fuera = np.ones(imgs[0].shape[:2], bool)
            fuera[pa.barra:pa.barra + pa._vh_uso, :pa.vw] = False
            cambio = np.any(imgs[0] != imgs[1], 2) & fuera
            self.assertFalse(cambio.any(), f"{perfil} {tam} {vista}: {int(cambio.sum())} píxeles fuera del video")


class Giro(unittest.TestCase):
    def test_un_pez_que_sube_avanza_a_la_derecha(self):
        from fishcounter.vivo.fuentes import girar
        f = np.zeros((720, 1280, 3), np.uint8)
        f[600, 400] = f[100, 400] = 255                               # el pez sube: de y=600 a y=100
        g = girar(f, 90)
        self.assertEqual(g.shape, (1280, 720, 3))
        xs = [int(np.argwhere(g[:, :, 0] == 255)[i][1]) for i in range(2)]
        self.assertEqual(sorted(xs), [119, 619])                       # y=600 -> x=119, y=100 -> x=619
        self.assertIs(girar(f, 0), f)
        self.assertEqual(girar(f, 270).shape, (1280, 720, 3))

    def test_el_giro_sigue_al_canal(self):
        vertical, horizontal = pf.cargar("juguete"), pf.cargar("lubina")
        self.assertEqual((vertical.ancho, vertical.alto), (720, 1280))
        self.assertEqual((aj.giro(vertical), aj.giro(horizontal)), (90, 0))
        self.assertEqual(aj.captura(vertical), (1280, 720))              # la cámara siempre en horizontal
        self.assertEqual(aj.captura(horizontal), (1280, 720))
        self.assertEqual([aj.nombre_sentido(vertical, i) for i in (False, True)], ["suben", "bajan"])
        self.assertEqual(aj.nombre_sentido(horizontal, True), "a la izquierda")

    def test_con_la_camara_el_canal_es_el_del_equipo(self):
        # trucha y lubina son del canal del dataset; en la Pi se cargan sobre el canal de la instalación
        for pez in ("trucha", "lubina", "juguete"):
            p = pf.cargar(pez, canal=aj.CANAL)
            self.assertEqual((p.canal, p.ancho, p.alto, aj.giro(p)), ("pi5", 720, 1280, 90))
            self.assertEqual(p.umbral, pf.cargar(pez).umbral)           # los valores del pez no cambian
        self.assertEqual(pf.cargar("trucha").canal, "fcdatazju")

    def test_ajustes_anteriores(self):
        with tempfile.TemporaryDirectory() as d:
            r = Path(d) / "vivo.json"
            for giro, volteo, invertido in ((0, "no", False), (90, "no", False), (270, "no", True),
                                            (90, "ambos", True), (270, "ambos", False)):
                r.write_text(json.dumps({"perfil": "trucha", "camara": {"fps": 40, "giro": giro, "volteo": volteo}}))
                cam = aj.cargar(r).camara
                self.assertEqual((cam.fps, cam.invertido), (40, invertido))

    def test_pantalla_vertical(self):
        p = pf.cargar("juguete")
        f = np.full((1280, 720, 3), 200, np.uint8)
        e = Estado(cuadro=f, perfil=p, fuente="camara", ajustes=aj.AjustesCamara(),
                   roi_borrador={k: getattr(p, k) for k in pf.ROI})
        pa = Pantalla(1366, 768)
        pa.vista = "roi"
        im = pa.dibujar(e)
        esc, w, h, xi, _, _ = pa._imagen
        self.assertEqual(round(h * esc), pa.vh)                       # cabe entera en alto
        self.assertGreater(xi, 0)                                      # centrada, con franjas a los lados
        self.assertEqual(int(im[pa.barra + 10, 5].max()), 0)
        a = pa.clic(xi + round(360 * esc), pa.barra + round(640 * esc))
        x, y = (int(v) for v in a[7:].split(","))
        self.assertLessEqual(max(abs(x - 360), abs(y - 640)), 3)

    def test_pantalla_sin_girar(self):
        """Con la cámara, el conteo usa la imagen girada (720x1280) y la pantalla la muestra como la ve
        la cámara (1280x720): los peces suben. ROI, cajas y toques se traducen."""
        p = pf.cargar("juguete")
        f = np.full((1280, 720, 3), 200, np.uint8)
        f[100:140, 20:60] = (0, 0, 255)                              # mancha roja arriba a la izquierda
        roi = dict(roi_x0=10, roi_y0=20, roi_der=30, roi_inf=40)
        e = Estado(cuadro=f, perfil=p, fuente="camara", giro=90, ajustes=aj.AjustesCamara(), roi_borrador=roi)
        pa = Pantalla(1920, 1080)
        pa.vista = "roi"
        im = pa.dibujar(e)
        esc, w, h, xi, giro, wg = pa._imagen
        self.assertEqual((w, h, giro, wg), (1280, 720, 90, 720))      # se ve horizontal
        self.assertEqual(round(w * esc), pa.vw)                       # llena el ancho de la zona
        # Girar 90° a la derecha lleva lo de arriba a la derecha; al deshacerlo, (x, y) se ve en (y, 720 - x)
        cx, cy = xi + round(120 * esc), pa.barra + round((720 - 40) * esc)
        b, g, rr = (int(v) for v in im[cy, cx])
        self.assertGreater(rr, 150)
        self.assertLess(b + g, 100)
        # Un toque vuelve a las coordenadas del conteo
        a = pa.clic(cx, cy)
        x, y = (int(v) for v in a[7:].split(","))
        self.assertLessEqual(max(abs(x - 40), abs(y - 120)), 3)
        # Los márgenes se nombran como se ven: izq. = roi_y0, sup. = roi_der, der. = roi_inf, inf. = roi_x0
        from fishcounter.vivo.pantalla import margenes_vista
        self.assertEqual(margenes_vista(90), ("roi_y0", "roi_der", "roi_inf", "roi_x0"))
        self.assertEqual(margenes_vista(0), ("roi_x0", "roi_y0", "roi_der", "roi_inf"))
        izq = next(b for b in pa.botones if b.accion == "ry0+")       # la primera fila (izquierdo) mueve roi_y0
        self.assertLess(izq.y, next(b for b in pa.botones if b.accion == "rde+").y)
        self.assertLess(next(b for b in pa.botones if b.accion == "rin+").y,
                        next(b for b in pa.botones if b.accion == "rx0+").y)
        # El borde naranja de la ROI: el margen izquierdo de lo que se ve es roi_y0 = 20 px
        fila = im[pa.barra + round(360 * esc)]
        naranja = [i for i in range(pa.vw) if tuple(int(v) for v in fila[i]) == tuple(int(v) for v in pa_naranja())]
        self.assertTrue(naranja)
        self.assertLessEqual(abs(naranja[0] - (xi + round(20 * esc))), 4)


def pa_naranja():
    from fishcounter.vivo.pantalla import NARANJA
    return NARANJA


class SinImagen(unittest.TestCase):
    def test_fuente_que_deja_de_enviar(self):
        from fishcounter.vivo.fuentes import Fuente
        f = Fuente(cola=5, en_vivo=True)
        for _ in range(3):
            f._poner(np.zeros((4, 4, 3), np.uint8))
        self.assertLess(f.sin_imagen_s, 1)
        f._llegadas = [0.0, 0.1, 0.2]                                  # 10 fps medidos
        self.assertAlmostEqual(f.fps, 10, places=3)
        f._ultima -= 5                                                 # 5 s sin cuadros
        self.assertGreaterEqual(f.sin_imagen_s, 5)
        self.assertEqual(f.fps, 0.0)                                   # no se queda con la última medida
        g = Fuente(cola=5, en_vivo=True)
        g._inicio -= 3                                                 # nunca llegó ninguno
        self.assertGreaterEqual(g.sin_imagen_s, 3)

    def test_pantalla_avisa(self):
        e = Estado(cuadro=np.full((720, 1280, 3), 200, np.uint8), perfil=pf.cargar("lubina"), fuente="camara",
                   ajustes=aj.AjustesCamara(), sin_imagen=True,
                   avisos=[("La cámara no envía imagen desde hace 5 s", (0, 0, 255))])
        pa = Pantalla(1366, 768)
        pa.vista = "contando"
        im = pa.dibujar(e)
        self.assertLess(float(im[100:500, 50:150].mean()), 100)        # la imagen congelada se oscurece


class ContadorROI(unittest.TestCase):
    def test_fondo_completo_y_cambio_de_roi(self):
        p = pf.cargar("lubina")
        f = np.full((720, 1280, 3), 200, np.uint8)
        f[:, :30] = 20                                                # una pared a la izquierda
        vistos = []
        c = Contador(p, 10, al_estimar=lambda fondo: vistos.append(fondo.shape))
        for _ in range(10):
            self.assertIsNone(c.procesar(f))
        self.assertEqual(vistos, [(720, 1280)])                       # la detección recibe el cuadro completo
        self.assertEqual(c.motor.fondo.shape, (720 - p.roi_y0, 1280 - p.roi_x0))
        self.assertEqual(float(c.motor.fondo[0, 0]), 200.0)          # recorte del fondo completo
        c.procesar(f)
        q = p.con(roi_x0=40, roi_der=100)
        c.cambiar_perfil(q)                                           # sin volver a estimar el fondo
        self.assertIsNotNone(c.motor)
        self.assertEqual(c.motor.fondo.shape, (720 - p.roi_y0, 1280 - 140))
        self.assertIsNotNone(c.procesar(f))


class Registro(unittest.TestCase):
    def test_sesion(self):
        with tempfile.TemporaryDirectory() as d:
            s = Sesion(Path(d), dict(perfil="lubina"))
            s.registrar(10, Conteo(1, 0))
            s.registrar(11, Conteo(1, 0))                                  # sin cambio: sin fila
            s.registrar(12, Conteo(1, 1))
            s.registrar(13, Conteo(1, 0))                                  # un recuperado se descarta
            s.evento("prueba")
            carpeta = s.cerrar(Conteo(2, 0), cuadros=14)
            with open(carpeta / "conteo.csv", encoding="utf-8") as fc:
                filas = list(csv.DictReader(fc))
            self.assertEqual([(f["cuadro"], f["total"], f["cambio"]) for f in filas],
                             [("10", "1", "1"), ("12", "2", "1"), ("13", "1", "-1")])
            j = json.loads((carpeta / "sesion.json").read_text(encoding="utf-8"))
            self.assertEqual((j["conteo_final"]["total"], j["cuadros"], j["perfil"]), (2, 14, "lubina"))
            self.assertEqual(j["eventos"][0]["evento"], "prueba")

    def test_grabadora(self):
        with tempfile.TemporaryDirectory() as d:
            g = Grabadora()
            ruta = g.iniciar(Path(d), 320, 240, 30, dict(perfil="x"))
            for k in range(20):
                g.poner(np.full((240, 320, 3), k * 10, np.uint8))
            info = g.detener()
            self.assertFalse(g.activa)
            self.assertEqual((info["cuadros"], info["perdidos"]), (20, 0))
            c = cv2.VideoCapture(str(ruta))
            n = 0
            while c.read()[0]:
                n += 1
            c.release()
            self.assertEqual(n, 20)
            self.assertTrue(ruta.with_suffix(".json").exists())


class _FuenteFalsa:
    """Lo que la aplicación lee de una fuente, sin hilos: los cuadros se le pasan a mano."""
    q = __import__("queue").Queue()
    fps_nominal, fps, perdidos, meta, fin, en_vivo, nombre, error, sin_imagen_s = 30, 30.0, 0, {}, False, True, "falsa", "", 0.0

    def cerrar(self):
        pass


class Recorrido(unittest.TestCase):
    """El recorrido del cliente: inicio, sugerencia de calibrar, tutorial, revisión del canal, contar."""

    def setUp(self):
        from fishcounter.vivo.app import App, argumentos
        self.d = tempfile.TemporaryDirectory()
        d = self.d.name
        cfg = aj.Configuracion(perfil="lubina", datos=d, roi_auto=False)
        self.app = App(argumentos(["video.avi", "--salida", "ninguna", "--fondo-s", ".2", "--datos", d,
                                   "--config", str(Path(d) / "vivo.json")]), cfg)
        self.app.fuente = _FuenteFalsa()
        self.vacio = np.full((720, 1280, 3), 205, np.uint8)

    def tearDown(self):
        with self.app.cerrojo:
            self.app._cerrar_sesion()
        self.d.cleanup()

    def pasar(self, f, n=1):
        for _ in range(n):
            self.assertTrue(self.app._cuadro(f))
        self.app._avanzar()

    def revisar(self, f):
        """«Comenzar conteo» ya pulsado: 6 cuadros y el tiempo de la revisión cumplido."""
        self.assertEqual(self.app.pantalla.vista, "revisando")
        self.pasar(f, 6)
        self.app.revisor.t0 -= 10
        self.app._avanzar()

    def calibrar(self):
        from unittest import mock
        from fishcounter.vivo.aprender import Aprendizaje
        a = self.app
        a.accion("calibrar")
        self.assertEqual((a.pantalla.vista, a.paso), ("calibrar", 0))
        a.accion("continuar")                                           # sin imagen todavía: no avanza
        self.assertEqual(a.paso, 0)
        self.pasar(np.full((720, 1280, 3), 20, np.uint8))               # luz apagada: tampoco
        self.assertEqual(a._estado().brillo["estado"], "oscura")
        a.accion("continuar")
        self.assertEqual(a.paso, 0)
        self.pasar(self.vacio)                                          # con luz, sí
        self.assertEqual(a._estado().brillo["estado"], "ok")
        a.accion("continuar")                                           # (con un video no hay exposición)
        self.assertEqual(a.paso, 1)
        self.pasar(self.vacio, 3)
        self.assertIsNone(a.contador)                                   # hasta «Continuar» no se estima nada
        a.accion("continuar")
        self.pasar(self.vacio, 6)                                       # fondo del canal vacío
        self.assertEqual(a.paso, 2)
        a.roi_borrador = a._roi_actual()                                # sin tocar los perfiles del repositorio
        a.accion("continuar")
        self.assertEqual(a.paso, 3)
        ap = a.aprendizaje
        # Mientras se leen las instrucciones no se junta nada ni corre el tiempo
        self.assertEqual(ap.estado, "esperando")
        self.pasar(self.vacio, 3)
        self.assertEqual((ap.cuadros, ap.segundos), (0, 0.0))
        a.accion("calcular")                                            # todavía no vale
        self.assertEqual(ap.estado, "esperando")
        a.accion("empezar")                                             # «Comenzar a aprender»
        self.assertEqual(ap.estado, "recolectando")
        self.pasar(self.vacio, 3)
        self.assertEqual(ap.cuadros, 3)
        ap.estado, ap.valores = "listo", {}
        with mock.patch.object(Aprendizaje, "guardar", return_value=pf.cargar("lubina")):
            a.accion("guardar")
        self.assertEqual(a.pantalla.vista, "inicio")
        self.assertTrue(a._calibrado())

    def test_primera_vez_sugiere_calibrar(self):
        a = self.app
        self.assertEqual(a.pantalla.vista, "inicio")
        self.assertFalse(a._calibrado())
        a.accion("comenzar")
        self.assertEqual(a.pantalla.dialogo[1], "calibrar")
        self.assertIsNone(a.contador)                                   # no empezó a contar
        a.accion("contar_igual")                                        # sin fondo guardado: se estima ahora
        self.assertEqual(a.pantalla.vista, "contando")
        self.assertIsNone(a.contador.motor)
        self.pasar(self.vacio, 6)
        self.assertIsNotNone(a.contador.motor)

    def test_cambiar_la_camara_pide_calibrar(self):
        a = self.app
        self.calibrar()
        a.a.fuente = "camara"                                           # (sólo para comparar los ajustes)
        self.assertTrue(a._calibrado())
        for cambio in (dict(fps=60), dict(invertido=True), dict(exposicion_us=500)):
            cam = a.cfg.camara
            a.cfg.camara = aj.AjustesCamara(**{**vars(aj.copiar(cam)), **cambio})
            self.assertFalse(a._calibrado(), cambio)
            a.cfg.camara = cam
        self.assertTrue(a._calibrado())
        a.a.fuente = "video.avi"

    def test_calibrar_y_contar(self):
        a = self.app
        self.calibrar()
        self.assertEqual(json.loads((Path(self.d.name) / "vivo.json").read_text(encoding="utf-8"))
                         ["calibracion"]["perfil"], "lubina")
        a.accion("comenzar")                                            # ya calibrado: sin sugerencia
        self.assertIsNone(a.pantalla.dialogo)
        self.revisar(self.vacio)
        self.assertEqual(a.pantalla.vista, "contando")
        self.assertIsNotNone(a.contador.motor)                          # con el fondo guardado: cuenta ya
        a.accion("sesion")                                              # resetear pide confirmación
        self.assertEqual(a.pantalla.dialogo[1], "sesion_si")
        primera = a.sesion.dir
        a.accion("sesion_si")
        self.assertNotEqual(a.sesion.dir, primera)
        self.assertIsNotNone(a.contador.motor)
        a.accion("detener")
        self.assertEqual(a.pantalla.vista, "inicio")
        self.assertIsNone(a.contador)
        self.assertEqual(a.ultima[1], 0)

    def test_objeto_quieto_y_luz(self):
        a = self.app
        self.calibrar()
        hoja = self.vacio.copy()
        hoja[300:500, 500:560] = 60                                     # algo oscuro que no se mueve
        a.accion("comenzar")
        self.revisar(hoja)
        self.assertEqual(a.pantalla.vista, "aviso_canal")
        e = a._estado()
        self.assertEqual(len(e.objetos), 1)
        x0, y0, x1, y1 = e.objetos[0]
        self.assertTrue(abs(x0 - 500) <= 4 and abs(y1 - 500) <= 4)
        self.assertIsNone(e.luz)
        a.accion("revisar")                                             # «ya lo arreglé»
        self.revisar(self.vacio)
        self.assertEqual(a.pantalla.vista, "contando")
        a.accion("detener")
        # Un pez que pasa no es un objeto quieto
        a.accion("comenzar")
        for k in range(6):
            f = self.vacio.copy()
            f[300:360, 100 + 200 * k:250 + 200 * k] = 60
            self.pasar(f)
        a.revisor.t0 -= 10
        a._avanzar()
        self.assertEqual(a.pantalla.vista, "contando")
        a.accion("detener")
        # Otra luz: se avisa de la luz (no de «objetos») y «Contar igual» estima un fondo nuevo
        a.accion("comenzar")
        self.revisar(np.full((720, 1280, 3), 140, np.uint8))
        e = a._estado()
        self.assertEqual(a.pantalla.vista, "aviso_canal")
        self.assertLess(e.luz, -.15)
        self.assertEqual(e.objetos, [])
        a.accion("contar_igual")
        self.assertEqual(a.pantalla.vista, "contando")
        self.assertIsNone(a.contador.motor)

    def test_avanzada_y_fondo(self):
        a = self.app
        a.accion("avanzada")
        self.assertEqual(a.pantalla.vista, "avanzada")
        a.accion("fondo")
        self.assertEqual((a.pantalla.vista, a.paso, a.solo_fondo), ("calibrar", 1, True))
        a.accion("continuar")
        self.pasar(self.vacio, 6)
        self.assertEqual(a.pantalla.vista, "avanzada")
        self.assertTrue((Path(self.d.name) / "calibracion" / "fondo.npy").exists())
        self.assertFalse(a._calibrado())                                # sólo el fondo no es calibrar
        a.accion("roi")
        self.assertEqual(a.pantalla.vista, "roi")
        self.assertFalse(a._estado().roi_tutorial)                     # el técnico ve «Detección automática»
        a.accion("auto+")
        self.assertTrue(a.roi_auto_borrador)
        a.accion("cancelar")
        self.assertEqual(a.pantalla.vista, "avanzada")
        a.accion("cancelar")
        self.assertEqual(a.pantalla.vista, "inicio")

    def test_roi_desde_el_tutorial(self):
        """Desde el tutorial no se ofrece «Detección automática»: allí la zona se detecta siempre."""
        a = self.app
        self.assertFalse(aj.Configuracion().roi_auto)                  # de fábrica, apagada
        a.accion("calibrar")
        self.pasar(self.vacio)
        a.accion("continuar")
        a.accion("continuar")
        self.pasar(self.vacio, 6)
        self.assertEqual(a.paso, 2)
        propuesta = dict(a.roi_borrador)
        a.accion("ajustar_roi")
        self.assertEqual(a.pantalla.vista, "roi")
        e = a._estado()
        self.assertTrue(e.roi_tutorial)
        a.accion("auto+")                                              # sin efecto desde el tutorial
        self.assertFalse(a.roi_auto_borrador)
        a.accion("rx0+")
        self.assertNotEqual(a.roi_borrador, propuesta)
        a.accion("cancelar")                                           # vuelve la propuesta, sin guardar
        self.assertEqual((a.pantalla.vista, a.paso), ("calibrar", 2))
        self.assertEqual(a.roi_borrador, propuesta)
        pa = Pantalla(1280, 720)
        pa.vista = "roi"
        for tutorial in (True, False):
            pa.dibujar(Estado(**{**vars(e), "roi_tutorial": tutorial}))
            self.assertEqual("auto+" in [b.accion for b in pa.botones], not tutorial)

class ExtremoAExtremo(unittest.TestCase):
    def test_video_sin_pantalla(self):
        with tempfile.TemporaryDirectory() as d:
            v = str(Path(d) / "v.avi")
            video_sintetico(v)
            codigo = main([v, "--pez", "lubina", "--salida", "ninguna", "--salir-al-terminar", "--fondo-s", "1.5",
                           "--datos", d, "--config", str(Path(d) / "vivo.json")])
            self.assertEqual(codigo, 0)
            # La aplicación debe contar exactamente como el Contador con los mismos cuadros
            c, cap = Contador(pf.cargar("lubina"), 45), cv2.VideoCapture(v)
            while True:
                ok, f = cap.read()
                if not ok:
                    break
                c.procesar(f)
            cap.release()
            ref = c.finalizar()
            self.assertGreater(ref.total, 0)
            carpeta = next(Path(d).glob("sesiones/*"))
            j = json.loads((carpeta / "sesion.json").read_text(encoding="utf-8"))
            self.assertEqual(j["conteo_final"]["total"], ref.total)
            self.assertEqual(j["cuadros"], 150 - 45)                        # 45 cuadros para el fondo
            with open(carpeta / "conteo.csv", encoding="utf-8") as fc:
                filas = list(csv.DictReader(fc))
            self.assertEqual(int(filas[-1]["total"]), j["conteo_en_vivo"]["total"])


if __name__ == "__main__":
    unittest.main()
