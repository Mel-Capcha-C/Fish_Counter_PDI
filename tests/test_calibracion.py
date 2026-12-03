"""Herramientas de calibración y validación, con videos sintéticos (no necesitan el dataset)."""
from __future__ import annotations

import csv
import io
import math
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fishcounter import calibrar, validar  # noqa: E402
from fishcounter.core import perfil as pf  # noqa: E402

ANCHO, ALTO = 62, 17                        # semiejes de los peces, en píxeles de la imagen


def pez(f, p, x, y, escala=1.0):
    cv2.ellipse(f, (int(x / p.fx + p.roi_x0), int(y / p.fy + p.roi_y0)), (int(ANCHO * escala), int(ALTO * escala)),
                0, 0, 360, (50, 50, 50), -1)


def video_aislados(ruta, n=300, ruido=20.0, semilla=0):
    """Peces que pasan de uno en uno por dos carriles, moviéndose como dice el perfil de lubina (+ ruido)."""
    p, rng = pf.cargar("lubina"), np.random.default_rng(semilla)
    pos = {}
    for carril, (y0, y1) in enumerate(((150, 230), (480, 560))):
        for k0 in range(2 * carril, n, 4):                 # en cada carril, un pez a la vez
            x, y, e = rng.uniform(80, 500), rng.uniform(y0, y1), rng.uniform(.85, 1.15)   # tallas distintas
            for k in range(k0, k0 + 3):
                if x < 1200:
                    pos.setdefault(k, []).append((x, y, e))
                x, y = x + p.salto(x, y) + rng.normal(0, ruido), y + p.my + rng.normal(0, 4)
    w = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"MJPG"), 30, (1280, 720))
    for k in range(n):
        f = np.full((720, 1280, 3), 220, np.uint8)
        for x, y, e in pos.get(k, []):
            pez(f, p, x, y, e)
        w.write(f)
    w.release()


def video_grupos(ruta, n=240, ruido=20.0, semilla=1, espejo=False):
    """Varios peces a la vez y cerca unos de otros (en vertical): casi ninguno queda «aislado»."""
    p, rng = pf.cargar("lubina"), np.random.default_rng(semilla)
    pos = {}
    for k0 in range(0, n, 2):
        for _ in range(3):                                  # 3 peces nuevos cada 2 cuadros
            x, y, e = rng.uniform(60, 400), rng.uniform(90, 630), rng.uniform(.85, 1.15)
            for k in range(k0, k0 + 3):
                if x < 1200:
                    pos.setdefault(k, []).append((x, y, e))
                x, y = x + p.salto(x, y) + rng.normal(0, ruido), y + p.my + rng.normal(0, 4)
    w = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"MJPG"), 30, (1280, 720))
    for k in range(n):
        f = np.full((720, 1280, 3), 220, np.uint8)
        for x, y, e in pos.get(k, []):
            pez(f, p, x, y, e)
        w.write(cv2.flip(f, 1) if espejo else f)
    w.release()


def video_cuatro(ruta, n=40):
    """4 peces, cada uno visible en 3 cuadros (igual que en test_interfaz): cuenta 4 con lubina."""
    p = pf.cargar("lubina")
    pos = {}
    for k0, y in ((5, 200), (9, 400), (13, 300), (20, 550)):
        x = 120.0
        for k in range(k0, k0 + 5):
            if x < 1230:
                pos.setdefault(k, []).append((x, y))
            x, y = x + p.salto(x, y), y + p.my
    w = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"MJPG"), 30, (1280, 720))
    for k in range(n):
        f = np.full((720, 1280, 3), 220, np.uint8)
        for x, y in pos.get(k, []):
            pez(f, p, x, y)
        w.write(f)
    w.release()


def xlsx(ruta, filas):
    """Un .xlsx mínimo (textos compartidos y números), como los que guarda Excel."""
    textos = sorted({c for f in filas for c in f if isinstance(c, str)})
    def celda(r, c, v):
        ref = f"{chr(65 + c)}{r + 1}"
        if isinstance(v, str):
            return f'<c r="{ref}" t="s"><v>{textos.index(v)}</v></c>'
        return f'<c r="{ref}"><v>{v}</v></c>'
    hoja = ("<?xml version='1.0'?><worksheet xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'>"
            "<sheetData>" + "".join(f'<row r="{r + 1}">' + "".join(celda(r, c, v) for c, v in enumerate(f)) + "</row>"
                                    for r, f in enumerate(filas)) + "</sheetData></worksheet>")
    comp = ("<?xml version='1.0'?><sst xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'>"
            + "".join(f"<si><t>{t}</t></si>" for t in textos) + "</sst>")
    with zipfile.ZipFile(ruta, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", hoja)
        z.writestr("xl/sharedStrings.xml", comp)


class Calibrar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.d = Path(cls.dir.name)
        cls.perfiles = cls.d / "perfiles"
        shutil.copytree(pf.CARPETA, cls.perfiles)
        video_aislados(cls.d / "aislados.avi")
        video_grupos(cls.d / "grupos.avi")

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def correr(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            codigo = calibrar.main([*map(str, args), "--perfiles", str(self.perfiles)])
        return codigo, out.getvalue()

    def comprobar(self, id_, texto):
        """El perfil nuevo tiene el movimiento y la talla con que se generaron los videos."""
        p, q = pf.cargar("lubina", self.perfiles), pf.cargar(id_, self.perfiles)
        self.assertEqual(q.estado, "parcial")
        for x in (150, 350, 500):                          # el salto medido es el que se usó para generar
            self.assertAlmostEqual(q.salto(x, 360), p.salto(x, 360), delta=.08 * p.salto(x, 360))
        self.assertTrue(10 < q.sx < 50, q.sx)               # ruido de 20 px + error de la detección
        ancho = 2 * ANCHO * p.fx                           # ancho del pez en coordenadas del tracking
        self.assertAlmostEqual(math.exp(q.pob_w), ancho, delta=.15 * ancho)
        for k in ("umbral", "area_min", "razon", "cima_min", "roi_x0"):   # lo demás no cambia
            self.assertEqual(q.valores[k], p.valores[k])
        self.assertIn("pares", q.nota)
        self.assertIn("límite del perfil", texto)         # peces rígidos: cambio de forma 0 → mínimo
        self.assertEqual(q.slw, pf.POR_CLAVE["slw"].minimo)
        return q

    def test_aislados_con_los_dos_metodos(self):
        codigo, texto = self.correr(self.d / "aislados.avi", "--pez", "lubina", "--nuevo", "prueba_ais",
                                    "--metodo", "aislados")
        self.assertEqual(codigo, 0, texto)
        self.comprobar("prueba_ais", texto)
        codigo, texto = self.correr(self.d / "aislados.avi", "--pez", "lubina", "--nuevo", "prueba_auto")
        self.assertEqual(codigo, 0, texto)
        q = self.comprobar("prueba_auto", texto)
        self.assertIn("hacia la derecha", texto)
        self.assertAlmostEqual(q.vistas_por_pez, 2.6, delta=.5)  # 2 o 3 vistas por pez

    def test_grupos_solo_con_el_automatico(self):
        codigo, texto = self.correr(self.d / "grupos.avi", "--pez", "lubina", "--ver", "--metodo", "aislados")
        self.assertEqual(codigo, 2)                        # casi no hay peces aislados
        codigo, texto = self.correr(self.d / "grupos.avi", "--pez", "lubina", "--nuevo", "prueba_grupos")
        self.assertEqual(codigo, 0, texto)
        self.comprobar("prueba_grupos", texto)

    def test_direccion_incorrecta(self):
        espejo = self.d / "espejo.avi"
        video_grupos(espejo, n=120, espejo=True)           # los peces van de derecha a izquierda
        codigo, texto = self.correr(espejo, "--pez", "lubina", "--nuevo", "no_debe_existir")
        self.assertEqual(codigo, 2)
        self.assertIn("hacia la izquierda", texto)
        self.assertFalse((self.perfiles / "pez_no_debe_existir.json").exists())

    def test_salto_que_se_vuelve_negativo_se_reemplaza(self):
        """Si los peces sólo pasaron por una parte del canal, la parábola puede dar saltos negativos fuera."""
        from fishcounter.core.autocalibracion import MOVIMIENTO, _salto_seguro
        p = pf.cargar("lubina", self.perfiles)
        malos = dict({k: p.valores[k] for k in MOVIMIENTO}, c0=200.0, c4=-750.0)
        pares = [(np.array([100.0, 300, 230, 340]), np.array([100.0 + s, 300, 230 + s, 340])) for s in (180, 190, 200, 210)]
        v, avisos = _salto_seguro(malos, pares, p)
        self.assertEqual((v["c1"], v["c2"], v["c3"], v["c4"]), (0.0, 0.0, 0.0, 0.0))
        self.assertAlmostEqual(v["c0"], 195, delta=1)
        self.assertIn("salto constante", avisos[0])
        buenos = {k: p.valores[k] for k in MOVIMIENTO}           # el de lubina pasa sin cambios
        self.assertEqual(_salto_seguro(buenos, pares, p), (buenos, []))

    def test_ver_no_guarda_y_pocos_datos_no_guarda(self):
        codigo, texto = self.correr(self.d / "aislados.avi", "--pez", "lubina", "--ver")
        self.assertEqual(codigo, 0, texto)
        self.assertNotIn("Perfil nuevo", texto)
        corto = self.d / "corto.avi"
        video_aislados(corto, n=40)
        for metodo, frase in (("aislados", "DE UNO EN UNO"), ("auto", "Grabe más tiempo")):
            codigo, texto = self.correr(corto, "--pez", "lubina", "--nuevo", "no_debe_existir", "--metodo", metodo)
            self.assertEqual(codigo, 2, texto)
            self.assertIn(frase, texto)
        self.assertFalse((self.perfiles / "pez_no_debe_existir.json").exists())

    def test_no_sobrescribe(self):
        codigo, _ = self.correr(self.d / "aislados.avi", "--pez", "lubina", "--nuevo", "lubina")
        self.assertEqual(codigo, 3)


class AprenderEnVivo(unittest.TestCase):
    """«Aprender los peces» de la Pi: recibe las cajas cuadro a cuadro, como el hilo del conteo."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.d = Path(cls.dir.name)
        cls.perfiles = cls.d / "perfiles"
        shutil.copytree(pf.CARPETA, cls.perfiles)
        video_grupos(cls.d / "grupos.avi")
        cls.cajas, _ = calibrar.detecciones(cls.d / "grupos.avi", pf.cargar("lubina"))

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_aprende_guarda_y_no_toca_el_original(self):
        from fishcounter.vivo.aprender import Aprendizaje
        p = pf.cargar("lubina", self.perfiles)
        ap = Aprendizaje(p)
        for k in sorted(self.cajas):
            ap.agregar(np.c_[self.cajas[k], np.ones((len(self.cajas[k]), 2))], perdidos=0)
        ap.calcular()
        ap.esperar()
        self.assertEqual(ap.estado, "listo", ap.error)
        self.assertEqual(ap.filas[0], ("Hacia dónde van los peces", "correcto  ✓"))     # para el cliente
        self.assertEqual(ap.detalle[0][0], "Dirección")                                 # para el técnico
        q = ap.guardar(self.perfiles)
        self.assertEqual((q.id, q.estado), ("lubina_auto", "parcial"))
        for x in (150, 350, 500):
            self.assertAlmostEqual(q.salto(x, 360), p.salto(x, 360), delta=.08 * p.salto(x, 360))
        self.assertEqual(pf.cargar("lubina", self.perfiles).valores, p.valores)       # el original no cambia
        self.assertEqual(Aprendizaje(q).p.id, "lubina_auto")
        ap2 = Aprendizaje(q)                                    # desde un perfil automático: otro número
        ap2.estado, ap2.valores, ap2.resumen = "listo", dict(ap.valores), "x"
        self.assertEqual(ap2.guardar(self.perfiles).id, "lubina_auto2")

    def test_cuadros_perdidos_cortan_la_secuencia(self):
        from fishcounter.vivo.aprender import Aprendizaje
        ap = Aprendizaje(pf.cargar("lubina", self.perfiles))
        caja = np.array([[10.0, 10, 50, 30, 1, 1]])
        for perdidos in (0, 0, 2, 2):                           # entre el 2.º y el 3.º se perdieron 2
            ap.agregar(caja, perdidos)
        self.assertEqual(sorted(ap.cajas), [0, 1, 4, 5])

    def test_pocos_datos_da_error_y_se_puede_seguir(self):
        from fishcounter.vivo.aprender import Aprendizaje
        ap = Aprendizaje(pf.cargar("lubina", self.perfiles))
        for k in sorted(self.cajas)[:20]:
            ap.agregar(np.c_[self.cajas[k], np.ones((len(self.cajas[k]), 2))], 0)
        ap.calcular()
        ap.esperar()
        self.assertEqual(ap.estado, "error")
        self.assertEqual(ap.titulo_error, "Faltan peces")
        self.assertIn("Seguir aprendiendo", ap.error)
        self.assertNotIn("pares", ap.error)                                         # sin términos técnicos
        self.assertTrue(0 <= ap.avance < 1)
        ap.seguir()
        self.assertEqual(ap.estado, "recolectando")
        self.assertRaises(RuntimeError, ap.guardar, self.perfiles)


class Validar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.d = Path(cls.dir.name)
        (cls.d / "videos").mkdir()
        video_cuatro(cls.d / "videos" / "grabacion_10-00-01.avi")
        video_cuatro(cls.d / "videos" / "grabacion_10-00-02.avi", n=4)      # sin peces

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def correr(self, tabla):
        salida = self.d / "res.csv"
        with redirect_stdout(io.StringIO()) as out:
            codigo = validar.main([str(tabla), "--pez", "lubina", "--salida", str(salida)])
        self.assertEqual(codigo, 0, out.getvalue())
        with open(salida, encoding="utf-8") as fh:
            return list(csv.DictReader(fh)), out.getvalue()

    def test_csv(self):
        t = self.d / "conteos.csv"
        t.write_text("Video;Conteo real;Notas\n10-00-01;4;\n10-00-02;1;\n10-00-03;2;no existe\n10-00;3;\nx;-;\n",
                     encoding="utf-8")
        filas, texto = self.correr(t)
        self.assertEqual([(f["video"], f["a_mano"], f["lubina"]) for f in filas],
                         [("10-00-01", "4", "4"), ("10-00-02", "1", "0")])
        self.assertIn("no se encontró", texto)                  # 10-00-03
        self.assertIn("2 videos coinciden", texto)              # 10-00 es ambiguo
        self.assertIn("4 contados de 5 reales", texto)

    def test_xlsx(self):
        t = self.d / "conteos.xlsx"
        xlsx(t, [["Video", "Count", "Conteo Real"], ["10-00-01", 7, 4], ["10-00-02", 0, 0]])
        filas, _ = self.correr(t)
        self.assertEqual([(f["a_mano"], f["lubina"]) for f in filas], [("4", "4"), ("0", "0")])


if __name__ == "__main__":
    unittest.main()
