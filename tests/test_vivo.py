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
            for a in ("grabar", "sesion", "fondo", "camara", "salir", "apagar"):
                self.assertEqual(pa.clic(*self._centro(pa, a)), a)
                x, y = self._centro(pa, a)
                self.assertTrue(0 <= x < w and 0 <= y < h)
            self.assertEqual(pa.clic(5, h // 2), "")                       # sobre la imagen
            self.assertEqual(pa.tecla("g"), "grabar")
            pa.vista = "camara"
            pa.dibujar(self.e)
            for a in ("exp-", "exp+", "gan+", "bal+", "fps+", "vol+", "per+", "aplicar", "cancelar"):
                self.assertEqual(pa.clic(*self._centro(pa, a)), a)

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
