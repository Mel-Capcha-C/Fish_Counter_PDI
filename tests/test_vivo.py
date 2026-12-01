"""Conteo en vivo: lo que se puede probar sin cámara ni pantalla."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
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
        a = aj.AjustesCamara(exposicion_us=2000, ganancia=2.0, balance=[3.2, 1.4], fps=60, volteo="ambos")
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
            im = pa.dibujar(self.e)
            self.assertEqual(im.shape, (h, w, 3))
            for a in ("grabar", "sesion", "fondo", "camara", "roi", "salir", "apagar"):
                self.assertEqual(pa.clic(*self._centro(pa, a)), a)
                x, y = self._centro(pa, a)
                self.assertTrue(0 <= x < w and 0 <= y < h)
            self.assertEqual(pa.clic(5, h // 2), "")                       # sobre la imagen
            self.assertEqual(pa.tecla("g"), "grabar")
            pa.vista = "camara"
            pa.dibujar(self.e)
            for a in ("exp-", "exp+", "gan+", "bal+", "fps+", "vol+", "per+", "aplicar", "cancelar"):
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
        debajo = self._centro(pa, "camara")
        pa.preguntar("Apagar?", "apagar_si", "SI")
        pa.dibujar(self.e)
        self.assertEqual(pa.clic(*self._centro(pa, "apagar_si")), "apagar_si")
        self.assertNotEqual(pa.clic(*debajo), "camara")
        self.assertEqual(pa.tecla("s"), "apagar_si")
        self.assertEqual(pa.tecla("\x1b"), "cancelar")
        self.assertEqual(pa.tecla("g"), "")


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

    def test_el_giro_sigue_al_perfil(self):
        vertical, horizontal = pf.cargar("juguete"), pf.cargar("lubina")
        self.assertEqual((vertical.ancho, vertical.alto), (720, 1280))
        self.assertEqual(aj.giro_efectivo(vertical, 90), (90, ""))
        self.assertEqual(aj.giro_efectivo(vertical, 270), (270, ""))
        self.assertEqual(aj.giro_efectivo(vertical, 0)[0], 90)           # un perfil vertical siempre gira
        self.assertEqual(aj.giro_efectivo(horizontal, 90)[0], 0)         # FCDataZJU nunca
        self.assertEqual(aj.captura(vertical, 90), (1280, 720))          # la cámara siempre en horizontal
        self.assertEqual(aj.captura(horizontal, 0), (1280, 720))

    def test_pantalla_vertical(self):
        p = pf.cargar("juguete")
        f = np.full((1280, 720, 3), 200, np.uint8)
        e = Estado(cuadro=f, perfil=p, fuente="camara", ajustes=aj.AjustesCamara(),
                   roi_borrador={k: getattr(p, k) for k in pf.ROI})
        pa = Pantalla(1366, 768)
        pa.vista = "roi"
        im = pa.dibujar(e)
        esc, w, h, xi = pa._imagen
        self.assertEqual(round(h * esc), pa.vh)                       # cabe entera en alto
        self.assertGreater(xi, 0)                                      # centrada, con franjas a los lados
        self.assertEqual(int(im[pa.barra + 10, 5].max()), 0)
        a = pa.clic(xi + round(360 * esc), pa.barra + round(640 * esc))
        x, y = (int(v) for v in a[7:].split(","))
        self.assertLessEqual(max(abs(x - 360), abs(y - 640)), 3)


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
        im = Pantalla(1366, 768).dibujar(e)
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
