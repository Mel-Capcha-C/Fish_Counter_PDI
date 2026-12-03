"""Conteo en vivo: lo que se puede probar sin cámara ni pantalla."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from unittest import mock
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
from fishcounter.vivo.pantalla import Estado, Pantalla, _hms  # noqa: E402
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
            for vista, acciones, tecla in (("inicio", ("comenzar", "calibrar", "perfiles", "avanzada", "apagar"), ("i", "comenzar")),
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
        self.assertEqual(sorted(b.accion for b in pa.botones), ["calibrar", "cancelar", "contar_igual"])
        self.assertEqual(pa.tecla("n"), "contar_igual")
        self.assertTrue(all(b.x + b.w <= 1920 for b in pa.botones))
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
             ["comenzar", "calibrar", "perfiles", "avanzada", "apagar"]),
            # «Perfiles de pez»: uno de fábrica en uso (no se elimina) y uno del equipo con versión anterior
            ("perfiles", dict(perfiles=[
                dict(id="trucha", nombre="Trucha (Oncorhynchus mykiss)", fabrica=True, aprendido="", en_uso=True),
                dict(id="p001", nombre="Trucha 4-7 cm", fabrica=False, aprendido="02/12/2026", en_uso=False)],
                perfil_sel="p001"),
             ["crear", "sel:trucha", "sel:p001", "usar", "aprender", "copiar", "renombrar", "eliminar", "cancelar"]),
            ("perfiles", dict(perfiles=[
                dict(id="trucha", nombre="Trucha (Oncorhynchus mykiss)", fabrica=True, aprendido="", en_uso=True)],
                perfil_sel="trucha"),
             ["crear", "sel:trucha", "aprender", "copiar", "cancelar"]),
            # «Renombrar»: sugerencias, teclado (4 filas + Mayús, Espacio, Borrar, Limpiar), Guardar y Cancelar
            ("renombrar", dict(nombre_borrador="Trucha", sugerencias=["Trucha 4-7 cm", "Trucha 7-10 cm"]),
             ["sug:0", "sug:1"] + [f"k:{c}" for c in "1234567890-qwertyuiopasdfghjklñzxcvbnmáéíóú"]
             + ["mayus", "espacio", "borrar", "limpiar", "guardar_nombre", "cancelar"]),
            ("pin", dict(pin_largo=0), [f"d:{c}" for c in "123456789"] + ["borrar", "d:0", "cancelar"]),
            ("pin", dict(pin_largo=3), [f"d:{c}" for c in "123456789"] + ["borrar", "d:0", "entrar_pin", "cancelar"]),
            ("renombrar", dict(nombre_borrador=""),                     # sin nombre, «Guardar» apagado
             [f"k:{c}" for c in "1234567890-qwertyuiopasdfghjklñzxcvbnmáéíóú"]
             + ["mayus", "espacio", "borrar", "limpiar", "cancelar"]),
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
        from fishcounter.vivo.pantalla import FONDO
        self.assertEqual(tuple(int(v) for v in im[pa.barra + 10, 5]), FONDO)   # franjas del color de la interfaz
        a = pa.clic(xi + round(360 * esc), pa.barra + round(640 * esc))
        x, y = (int(v) for v in a[7:].split(","))
        self.assertLessEqual(max(abs(x - 360), abs(y - 640)), 3)

    def test_sin_datos_tecnicos_al_contar(self):
        """Al contar, bajo el video sólo lo que entiende el cliente (sin cámara, proceso ni carpeta); las
        tarjetas técnicas quedan para la configuración avanzada, los ajustes y la zona."""
        from datetime import datetime
        e = Estado(cuadro=np.full((720, 1280, 3), 200, np.uint8), perfil=pf.cargar("lubina"), fuente="camara",
                   ajustes=aj.AjustesCamara(), borrador=aj.AjustesCamara(), perfil_borrador="lubina",
                   roi_borrador={k: 0 for k in pf.ROI}, ms=9.5, pantalla_fps=20, total=12, disco_gb=100,
                   sesion_inicio=datetime(2026, 12, 2, 10, 15), sesion_s=754, carpeta="2026-12-02_10-15-00")
        for vista in ("contando", "avanzada", "camara", "roi"):
            pa = Pantalla(1920, 1080)
            pa.vista = vista
            textos = []
            original = pa._t
            pa._t = lambda im, s, *a, _o=original, **k: (textos.append(s), _o(im, s, *a, **k))
            pa.dibujar(e)
            for palabra in ("Tiempo por cuadro", "Cola · perdidos", "Confirmados", "Recuperados", "Por decidir",
                            "Resetear conteo"):
                self.assertNotIn(palabra, textos, vista)
            contando = vista == "contando"
            self.assertEqual("Pantalla" in textos, not contando, vista)        # tarjetas técnicas
            self.assertEqual("Carpeta" in textos, not contando, vista)
            if contando:
                self.assertIn("Poner en cero", textos)
                self.assertIn(f"desde las 10:15  ·  lleva {_hms(754)}", textos)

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


class Perfiles(unittest.TestCase):
    """Perfiles de fábrica (sólo lectura) y del cliente (en sus datos)."""

    def setUp(self):
        from fishcounter.vivo.perfiles import Almacen
        self.d = tempfile.TemporaryDirectory()
        self.al = Almacen(self.d.name, canal=aj.CANAL)
        self.antes = {r.name: r.read_bytes() for r in pf.CARPETA.glob("*.json")}

    def tearDown(self):
        # Los perfiles de fábrica (los del repositorio) nunca se tocan
        self.assertEqual({r.name: r.read_bytes() for r in pf.CARPETA.glob("*.json")}, self.antes)
        self.d.cleanup()

    def test_lista_de_fabrica(self):
        L = self.al.lista()
        self.assertEqual({x["id"] for x in L}, {"trucha", "lubina", "carassius", "juguete"})
        self.assertTrue(all(x["fabrica"] and not x["aprendido"] for x in L))
        p = self.al.cargar("lubina")
        self.assertEqual((p.canal, p.ancho, p.alto, p.aprendido), ("pi5", 720, 1280, ""))

    def test_aprender_crea_y_despues_actualiza(self):
        p = self.al.cargar("trucha")
        q = self.al.guardar_aprendido(p, dict(area_min=200), "nota 1")
        self.assertEqual((q.id, q.nombre, q.estado, q.area_min, q.canal), ("p001", "Trucha", "parcial", 200, "pi5"))
        self.assertTrue(q.aprendido)
        self.assertFalse(self.al.es_fabrica("p001"))
        self.assertEqual(self.al.versiones("p001"), [])
        r = self.al.guardar_aprendido(q, dict(area_min=250), "nota 2")
        self.assertEqual((r.id, r.area_min, r.nota), ("p001", 250, "nota 2"))
        v = self.al.versiones("p001")
        self.assertEqual(len(v), 1)
        self.assertEqual(json.loads(v[0].read_text(encoding="utf8"))["valores"]["area_min"], 200)
        otra = self.al.guardar_aprendido(self.al.cargar("trucha"), {}, "otra")   # otra vez desde fábrica
        self.assertEqual((otra.id, otra.nombre), ("p002", "Trucha 2"))
        self.assertEqual([x["id"] for x in self.al.lista()][:2], ["p001", "p002"])

    def test_nuevo_eliminar_y_version(self):
        n1 = self.al.nuevo("trucha")
        n2 = self.al.nuevo("trucha")
        self.assertEqual([(n1.id, n1.nombre), (n2.id, n2.nombre)], [("p001", "Trucha"), ("p002", "Trucha 2")])
        self.assertEqual((n1.aprendido, n1.estado, n1.umbral), ("", "sin_calibrar", pf.cargar("trucha").umbral))
        self.assertEqual(self.al.nuevo("p002").nombre, "Trucha 3")      # a partir de uno del cliente
        with self.assertRaises(pf.PerfilInvalido):
            self.al.eliminar("trucha")
        self.al.eliminar("p002")
        self.assertFalse(self.al.existe("p002"))
        with self.assertRaises(pf.PerfilInvalido):
            self.al.volver_a_version("p001")                            # sin versiones
        a = self.al.guardar_aprendido(n1, dict(area_min=200), "1")       # en el mismo segundo: no se pisan
        self.al.guardar_aprendido(a, dict(area_min=250), "2")
        self.assertEqual(len(self.al.versiones("p001")), 2)
        self.assertEqual(self.al.volver_a_version("p001").area_min, 200)
        self.assertEqual(self.al.volver_a_version("p001").area_min, 250)  # volver otra vez deshace
        self.assertEqual(len(self.al.versiones("p001")), 2)

    def test_copiar(self):
        c = self.al.copiar("trucha")
        self.assertEqual((c.id, c.nombre, c.umbral, c.aprendido), ("p001", "Trucha copia", pf.cargar("trucha").umbral, ""))
        a = self.al.guardar_aprendido(c, dict(area_min=200), "1")
        c2 = self.al.copiar(a.id)                                       # copia lo aprendido
        self.assertEqual((c2.nombre, c2.area_min, c2.aprendido), ("Trucha copia copia", 200, a.aprendido))
        self.assertEqual(self.al.copiar("trucha").nombre, "Trucha copia 2")
        self.al.renombrar("p001", "x" * 32)
        self.assertEqual(len(self.al.copiar("p001").nombre), 32)       # no pasa del largo máximo

    def test_renombrar(self):
        n = self.al.nuevo("trucha")
        self.assertEqual(self.al.sugerencias("p001"), ["Trucha 4-7 cm", "Trucha 7-10 cm"])
        self.al.renombrar("p001", "  Trucha   4-7 cm ")                 # se limpian los espacios
        self.assertEqual(self.al.cargar("p001").nombre, "Trucha 4-7 cm")
        self.assertEqual(self.al.versiones("p001"), [])                 # renombrar no crea versión
        self.assertEqual(self.al.nuevo("p001").nombre, "Trucha")        # «Trucha 4-7 cm» → base «Trucha»
        self.assertEqual(self.al.sugerencias("p002"), ["Trucha 7-10 cm"])
        for malo, texto in (("", "Escriba"), ("trucha 4-7 CM", "Ya hay"), ("x" * 40, "largo")):
            self.assertIn(texto, self.al.problema_nombre(malo, "p002"))
            with self.assertRaises(pf.PerfilInvalido):
                self.al.renombrar("p002", malo)
        self.assertEqual(self.al.problema_nombre("Trucha 4-7 cm", "p001"), "")   # su propio nombre vale
        with self.assertRaises(pf.PerfilInvalido):
            self.al.renombrar("trucha", "Otra")
        # Volver a la versión anterior no deshace el nombre
        a = self.al.guardar_aprendido(n, dict(area_min=200), "1")
        self.al.renombrar("p001", "Trucha chica")
        self.assertEqual(self.al.volver_a_version("p001").nombre, "Trucha chica")

    def test_la_zona_es_del_equipo(self):
        p = self.al.cargar("trucha")
        roi = dict(roi_x0=11, roi_y0=22, roi_der=33, roi_inf=44)
        q = self.al.guardar_roi(p, roi)
        self.assertEqual({k: getattr(q, k) for k in pf.ROI}, roi)
        self.assertTrue((Path(self.d.name) / "perfiles" / "canal_pi5.json").exists())
        # Vale para cualquier pez (es del canal del equipo), y no toca el canal de fábrica
        self.assertEqual(self.al.cargar("lubina").roi_x0, 11)
        self.assertNotEqual(pf.cargar("juguete").roi_x0, 11)
        # Con un video del dataset, el canal FCDataZJU no se cambia
        from fishcounter.vivo.perfiles import Almacen
        with self.assertRaises(pf.PerfilInvalido):
            Almacen(self.d.name).guardar_roi(pf.cargar("lubina"), roi)

    def test_configuracion_anterior(self):
        r = Path(self.d.name) / "vivo.json"
        r.write_text(json.dumps({"perfil": "trucha", "calibracion": {"perfil": "trucha_auto", "fecha": "2026-12-01T10:00",
                                                                     "camara": {"fps": 30}}}))
        cfg = aj.cargar(r)
        self.assertEqual(cfg.equipo, {"fecha": "2026-12-01T10:00", "camara": {"fps": 30}})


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
        self.assertTrue(a._equipo_calibrado())                          # el equipo ya quedó calibrado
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
        a.accion("guardar")                                             # en los datos (carpeta temporal)
        self.assertEqual(a.pantalla.vista, "inicio")
        self.assertTrue(a._calibrado())

    def test_cancelar_el_paso_4_deja_el_equipo_calibrado(self):
        """Si hoy no se logra aprender los peces, lo hecho en los pasos 1 a 3 no se pierde."""
        a = self.app
        a.accion("calibrar")
        self.pasar(self.vacio)
        a.accion("continuar")
        a.accion("continuar")
        self.pasar(self.vacio, 6)
        a.roi_borrador = a._roi_actual()
        a.accion("continuar")
        self.assertEqual(a.paso, 3)
        a.accion("cancelar")
        self.assertEqual(a.pantalla.vista, "inicio")
        self.assertTrue(a._equipo_calibrado())
        self.assertFalse(a._calibrado())                                # falta el pez
        self.assertTrue((Path(self.d.name) / "calibracion" / "fondo.npy").exists())
        self.assertIsNotNone(aj.cargar(a.a.config).equipo)
        a.accion("comenzar")                                            # ofrece aprender, no recalibrar todo
        self.assertEqual(a.pantalla.dialogo[1], "aprender_pez")

    def test_pin_de_la_configuracion_avanzada(self):
        a, pa = self.app, self.app.pantalla
        a.accion("avanzada")
        self.assertEqual(pa.vista, "pin")
        for k in "1111":
            a.accion(pa.tecla(k))
        a.accion("entrar_pin")
        self.assertEqual(pa.vista, "pin")                               # PIN incorrecto
        self.assertIn("PIN incorrecto", a.mensaje[0])
        self.assertEqual(a.pin_borrador, "")
        for k in aj.PIN_FABRICA + "9":
            a.accion(f"d:{k}")
        a.accion("borrar")
        a.accion(pa.tecla("\r"))                                       # Enter
        self.assertEqual(pa.vista, "avanzada")
        a.accion("cancelar")
        a.accion("avanzada")                                            # se pide cada vez
        self.assertEqual(pa.vista, "pin")
        a.accion(pa.tecla("\x1b"))
        self.assertEqual(pa.vista, "inicio")
        a.cfg.pin = ""                                                  # sin PIN: directo
        a.accion("avanzada")
        self.assertEqual(pa.vista, "avanzada")

    def test_primera_vez_sugiere_calibrar(self):
        a = self.app
        self.assertEqual(a.pantalla.vista, "inicio")
        self.assertFalse(a._calibrado())
        a.accion("comenzar")
        self.assertEqual(a.pantalla.dialogo[1], "calibrar")
        self.assertIsNone(a.contador)                                   # no empezó a contar
        a.accion("cancelar")                                            # «Volver»: nada
        self.assertEqual((a.pantalla.vista, a.pantalla.dialogo, a.contador), ("inicio", None, None))
        a.accion("comenzar")
        a.accion("contar_igual")                                        # sin fondo guardado: se estima ahora
        self.assertEqual(a.pantalla.vista, "contando")
        self.assertIsNone(a.contador.motor)
        self.pasar(self.vacio, 6)
        self.assertIsNotNone(a.contador.motor)

    def test_paso_1_mide_la_luz_en_automatico(self):
        """Con valores fijos de una calibración anterior, el paso 1 vuelve a automático; «Continuar» fija
        los nuevos y cancelar devuelve los de antes."""
        a = self.app
        a.a.fuente = "camara"                                           # (la fuente sigue siendo falsa)
        viejos = aj.AjustesCamara(exposicion_us=33000, ganancia=2.0, balance=[2.9, 1.8], fps=40)
        a.cfg.camara = aj.copiar(viejos)
        with mock.patch.object(a, "_reiniciar_camara") as reiniciar:
            a.accion("calibrar")
            self.assertEqual(a.paso, 0)
            cam = a.cfg.camara
            self.assertEqual((cam.exposicion_us, cam.ganancia, cam.balance, cam.fps), (0, 0.0, None, 40))
            self.assertEqual(reiniciar.call_count, 1)
            a.accion("cancelar")                                        # nada cambia
            self.assertEqual(vars(a.cfg.camara), vars(viejos))
            self.assertEqual(a.pantalla.vista, "inicio")
            a.accion("calibrar")
            a.fuente.meta = {"ExposureTime": 12000, "AnalogueGain": 1.5, "ColourGains": [3.1, 1.6]}
            self.pasar(self.vacio)
            a.accion("continuar")
            self.assertEqual(a.paso, 1)
            cam = a.cfg.camara                                          # los valores de la luz de hoy
            self.assertEqual((cam.exposicion_us, cam.ganancia, cam.balance), (12000, 1.5, [3.1, 1.6]))
            guardada = json.loads((Path(self.d.name) / "vivo.json").read_text(encoding="utf-8"))["camara"]
            self.assertEqual(guardada["exposicion_us"], 12000)
            a.accion("cancelar")                                        # a medias: vuelven los de antes
            self.assertEqual(vars(a.cfg.camara), vars(viejos))
            guardada = json.loads((Path(self.d.name) / "vivo.json").read_text(encoding="utf-8"))["camara"]
            self.assertEqual(guardada["exposicion_us"], 33000)
        a.fuente.meta = {}
        a.a.fuente = "video.avi"

    def test_otro_perfil_solo_aprende_el_pez(self):
        """Con el equipo calibrado, un perfil que no conoce a los peces va directo a «Aprender los peces»
        (paso 4) con el fondo guardado: no se repiten la luz, el fondo ni la zona."""
        a = self.app
        self.calibrar()
        equipo = dict(a.cfg.equipo)
        a.perfil_borrador = "carassius"                                 # otro perfil de fábrica
        a.borrador = aj.copiar(a.cfg.camara)
        a.pantalla.vista, a.volver = "camara", "inicio"
        a.accion("aplicar")
        self.assertEqual(a.p.id, "carassius")
        self.assertTrue(a._equipo_calibrado())
        self.assertFalse(a._calibrado())
        self.assertEqual(a._estado().aprendido_fecha, "")
        a.accion("comenzar")
        self.assertEqual(a.pantalla.dialogo[1], "aprender_pez")
        a.accion("aprender_pez")
        self.assertEqual((a.pantalla.vista, a.paso, a.solo_pez), ("calibrar", 3, True))
        self.assertIsNotNone(a.contador.motor)                          # el fondo guardado: sin estimar
        a.accion("empezar")
        self.pasar(self.vacio, 3)
        a.aprendizaje.estado, a.aprendizaje.valores = "listo", {}
        a.accion("guardar")
        self.assertEqual((a.p.id, a.p.nombre), ("p002", "Carpín"))
        self.assertTrue(a._calibrado())
        self.assertEqual(a.cfg.equipo, equipo)                          # el equipo no se tocó
        # Volver a aprender un perfil del cliente lo ACTUALIZA y guarda la versión anterior
        a.accion("calibrar")
        a._cancelar_calibracion()
        a._calibrar(solo_pez=True)
        a.accion("empezar")
        a.aprendizaje.estado, a.aprendizaje.valores = "listo", {}
        a.accion("guardar")
        self.assertEqual(a.p.id, "p002")
        self.assertEqual(len(a.almacen.versiones("p002")), 1)
        self.assertEqual([x["id"] for x in a.almacen.lista()][:2], ["p001", "p002"])

    def test_pantalla_de_perfiles(self):
        """Desde el inicio: elegir, crear, copiar, usar, aprender y eliminar."""
        a = self.app
        self.calibrar()                                                 # equipo calibrado; p001 = «Lubina negra»
        a.accion("perfiles")
        self.assertEqual((a.pantalla.vista, a.perfil_sel), ("perfiles", "p001"))
        e = a._estado()
        self.assertEqual([(x["id"], x["en_uso"]) for x in e.perfiles][:2], [("p001", True), ("lubina", False)])
        a.accion("eliminar")                                            # el que está en uso no se elimina
        self.assertIsNone(a.pantalla.dialogo)
        a.accion("sel:trucha")
        a.accion("eliminar")                                            # ni uno de fábrica
        self.assertIsNone(a.pantalla.dialogo)
        antes = len(a.almacen.lista())
        a.accion("crear")                                               # pide el nombre...
        self.assertEqual(a.pantalla.vista, "renombrar")
        a.accion("cancelar")                                            # ...y «Cancelar» no crea nada
        self.assertEqual((a.pantalla.vista, len(a.almacen.lista())), ("perfiles", antes))
        a.accion("crear")                                               # a partir de trucha (de fábrica)
        a.accion("guardar_nombre")                                      # con el nombre propuesto
        nuevo = a.perfil_sel
        self.assertEqual(a.almacen.cargar(nuevo).nombre, "Trucha")
        self.assertEqual(a.p.id, "p001")                                # crear no cambia el que está en uso
        self.assertEqual(a.pantalla.vista, "perfiles")
        a.accion("usar")
        self.assertEqual((a.p.id, a.cfg.perfil), (nuevo, nuevo))
        self.assertFalse(a._calibrado())                                # sin aprender
        a.accion("aprender")                                            # directo al paso 4
        self.assertEqual((a.pantalla.vista, a.paso, a.solo_pez), ("calibrar", 3, True))
        a.accion("empezar")
        self.pasar(self.vacio, 2)
        a.aprendizaje.estado, a.aprendizaje.valores = "listo", dict(area_min=200)
        a.accion("guardar")
        self.assertEqual((a.p.id, a.p.area_min), (nuevo, 200))
        a._calibrar(solo_pez=True)                                      # aprende otra vez: 250
        a.accion("empezar")
        a.aprendizaje.estado, a.aprendizaje.valores = "listo", dict(area_min=250)
        a.accion("guardar")
        self.assertEqual(a.p.area_min, 250)
        a.accion("perfiles")
        a.accion("copiar")                                              # copia con lo aprendido, sin usarla
        copia = a.almacen.cargar(a.perfil_sel)
        self.assertEqual((copia.nombre, copia.area_min, bool(copia.aprendido), a.p.id),
                         ("Trucha copia", 250, True, nuevo))
        self.assertEqual(a.pantalla.vista, "perfiles")
        a.accion("sel:p001")                                            # eliminar otro: a la papelera
        a.accion("eliminar")
        a.accion("cancelar")                                            # «Cancelar» en el diálogo: nada
        self.assertTrue(a.almacen.existe("p001"))
        a.accion("eliminar")
        a.accion("eliminar_si")
        self.assertFalse(a.almacen.existe("p001"))
        self.assertEqual(len(list((Path(self.d.name) / "perfiles" / "eliminados").glob("pez_p001_*.json"))), 1)
        self.assertEqual(a.perfil_sel, nuevo)
        a.accion("cancelar")
        self.assertEqual(a.pantalla.vista, "inicio")

    def test_renombrar_con_el_teclado(self):
        """Crear un perfil pide el nombre; teclado en pantalla, sugerencias por talla y teclado físico."""
        a, pa = self.app, self.app.pantalla
        self.calibrar()                                                 # p001 = «Lubina negra», en uso
        a.accion("perfiles")
        a.accion("crear")
        self.assertEqual((pa.vista, a.nombre_borrador, a._estado().nombre_nuevo), ("renombrar", "Trucha", True))
        self.assertEqual(a._estado().sugerencias, ["Trucha 4-7 cm", "Trucha 7-10 cm"])
        a.accion("sug:0")
        a.accion("guardar_nombre")
        nuevo = a.perfil_sel
        self.assertEqual((pa.vista, a.almacen.cargar(nuevo).nombre), ("perfiles", "Trucha 4-7 cm"))
        # Otra vez: la primera letra va sola en mayúscula; teclas físicas también escriben
        a.accion("renombrar")
        self.assertEqual(a._estado().sugerencias, ["Trucha 4-7 cm", "Trucha 7-10 cm"])  # su nombre vale
        a.accion("limpiar")
        for k in ("k:t", "k:r", "k:u"):
            a.accion(k)
        a.accion("espacio")
        a.accion("espacio")                                             # dos espacios seguidos no
        for k in "chica":
            a.accion(pa.tecla(k))
        a.accion(pa.tecla("x"))
        a.accion(pa.tecla("\b"))                                       # retroceso
        self.assertEqual(a.nombre_borrador, "Tru chica")
        a.accion(pa.tecla("\r"))                                       # Enter guarda
        self.assertEqual(a.almacen.cargar(nuevo).nombre, "Tru chica")
        # Un nombre repetido (sin importar mayúsculas) no se guarda y se avisa
        a.accion("sel:p001")
        a.accion("renombrar")
        a.accion("limpiar")
        for c in "tru CHICA":
            a.accion(pa.tecla(c))
        a.accion("guardar_nombre")
        self.assertEqual(pa.vista, "renombrar")
        self.assertIn("Ya hay un perfil", a.mensaje[0])
        a.accion(pa.tecla("\x1b"))                                     # Esc: sin cambios
        self.assertEqual((pa.vista, a.p.nombre), ("perfiles", "Lubina negra"))
        a.accion("sel:trucha")
        a.accion("renombrar")                                           # los de fábrica no
        self.assertEqual(pa.vista, "perfiles")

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
        cfg = json.loads((Path(self.d.name) / "vivo.json").read_text(encoding="utf-8"))
        self.assertTrue(cfg["equipo"]["fecha"])
        # «lubina» es de fábrica: lo aprendido queda en un perfil NUEVO del cliente, en sus datos
        self.assertEqual(cfg["perfil"], "p001")
        self.assertTrue((Path(self.d.name) / "perfiles" / "pez_p001.json").exists())
        self.assertEqual((a.p.id, a.p.nombre), ("p001", "Lubina negra"))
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
        a.accion("detener")                                             # pide confirmación
        self.assertEqual((a.pantalla.dialogo[1], a.pantalla.dialogo[4]), ("detener_si", "Seguir contando"))
        a.accion("cancelar")                                            # «Seguir contando»
        self.assertEqual(a.pantalla.vista, "contando")
        self.assertIsNotNone(a.contador)
        a.accion("detener")
        a.accion("detener_si")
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
        a.accion("detener_si")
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
        a.accion("detener_si")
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
        a.cfg.pin = ""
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
