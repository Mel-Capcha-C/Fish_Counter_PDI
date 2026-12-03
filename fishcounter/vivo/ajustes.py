"""Configuración del conteo en vivo, guardada entre usos en ~/.config/fishcounter/vivo.json."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

RUTA = Path.home() / ".config" / "fishcounter" / "vivo.json"

# Valores que se recorren con los botones - y +. El primero (0) es «automático».
EXPOSICIONES = [0, 100, 200, 300, 500, 750, 1000, 1500, 2000, 3000, 4000, 6000, 8000, 12000, 16000, 25000, 33000]
GANANCIAS = [0, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0, 16.0]
CUADROS_S = [30, 40, 50, 60]
PASOS_ROI = [1, 5, 10, 25, 50]          # píxeles por toque de los botones - y + de la ROI
CANAL = "pi5"                           # canal (geometría y ROI) de la instalación con la cámara

# Orientación de la imagen. El algoritmo sólo sigue peces que cruzan de IZQUIERDA A DERECHA. La cámara
# siempre captura en horizontal; lo que decide la orientación es el CANAL de la instalación:
#   - canal vertical (pi5, 720x1280): los peces cruzan la cámara a lo alto; la imagen se gira 90° a la
#     derecha, así lo que SUBE pasa a ir hacia la derecha;
#   - canal horizontal (FCDataZJU, 1280x720): los peces cruzan a lo ancho; no se gira.
# El único ajuste es el SENTIDO: si los peces van al revés (bajan, o de derecha a izquierda), la cámara
# gira la imagen 180° (``--hflip --vflip``, sin costo para el procesador) antes del giro de 90°.


def vertical(p) -> bool:
    return p.alto > p.ancho


def giro(p) -> int:
    """Giro que se aplica a cada cuadro: 90 (a la derecha) con un canal vertical; 0 con uno horizontal."""
    return 90 if vertical(p) else 0


def captura(p) -> tuple[int, int]:
    """Tamaño que se pide a la cámara (siempre horizontal) para que, ya girada, mida lo que el perfil."""
    return (p.alto, p.ancho) if giro(p) else (p.ancho, p.alto)


def nombre_sentido(p, invertido: bool) -> str:
    """Cómo se ven pasar los peces en la cámara (sin girar), en palabras del cliente."""
    if vertical(p):
        return "bajan" if invertido else "suben"
    return "a la izquierda" if invertido else "a la derecha"


@dataclass
class AjustesCamara:
    exposicion_us: int = 0              # 0 = automática
    ganancia: float = 0.0               # 0 = automática
    balance: list | None = None         # [rojo, azul] fijos; None = automático
    fps: int = 30
    invertido: bool = False             # los peces van al revés: la cámara gira la imagen 180°

    def argumentos(self) -> list[str]:
        """Opciones de ``rpicam-vid`` para estos ajustes."""
        a = ["--framerate", f"{self.fps:g}"]
        if self.exposicion_us:
            a += ["--shutter", str(int(self.exposicion_us))]
        if self.ganancia:
            a += ["--gain", f"{self.ganancia:g}"]
        if self.balance:
            a += ["--awbgains", f"{self.balance[0]:.4f},{self.balance[1]:.4f}"]
        if self.invertido:
            a += ["--hflip", "--vflip"]
        return a

    @property
    def exposicion_max(self) -> int:
        """La exposición no puede durar más que un cuadro."""
        return int(1e6 / self.fps)

    @property
    def automatica(self) -> bool:
        return not (self.exposicion_us and self.ganancia and self.balance)

    def huella(self) -> dict:
        """Lo que no puede cambiar después de calibrar: la luz (fondo guardado), los cuadros por segundo
        (movimiento aprendido) y el sentido (fondo y zona quedarían dados vuelta)."""
        return dict(exposicion_us=self.exposicion_us, ganancia=self.ganancia,
                    balance=list(self.balance) if self.balance else None, fps=self.fps, invertido=self.invertido)


def _camara(d: dict) -> AjustesCamara:
    """Ajustes guardados; los de versiones anteriores (``volteo`` y ``giro`` por separado) se traducen."""
    cam = {k: v for k, v in d.items() if k in AjustesCamara.__dataclass_fields__}
    if "invertido" not in d and ("volteo" in d or "giro" in d):
        # girar 270° = girar 90° y dar vuelta 180°; «ambos» = dar vuelta 180°
        cam["invertido"] = (d.get("giro") == 270) != (d.get("volteo") == "ambos")
    return AjustesCamara(**cam)


PIN_FABRICA = "2468"                          # PIN de fábrica de la configuración avanzada


@dataclass
class Configuracion:
    perfil: str = "trucha"
    camara: AjustesCamara = field(default_factory=AjustesCamara)
    datos: str = str(Path.home() / "fishcounter_datos")
    # Detectar y aplicar la ROI SIN PREGUNTAR cada vez que se estima un fondo fuera del tutorial (p. ej.
    # «Contar igual» con otra luz). Apagado: la zona sólo cambia cuando alguien la confirma en «Calibrar»
    # (allí se detecta siempre) o la ajusta en la configuración avanzada.
    roi_auto: bool = False
    # Calibración del EQUIPO (luz, fondo y zona; la del pez va en su perfil, «aprendido»):
    # {fecha, camara=huella}; None = nunca
    equipo: dict | None = None
    # PIN de la configuración avanzada (para que el cliente no entre sin querer); "" = sin PIN
    pin: str = PIN_FABRICA


def cargar(ruta: Path = RUTA) -> Configuracion:
    """La configuración guardada; si no hay o está dañada, la de fábrica."""
    try:
        d = json.loads(Path(ruta).read_text(encoding="utf-8"))
        cfg = Configuracion(**{k: v for k, v in d.items() if k in ("perfil", "datos", "roi_auto", "equipo")})
        if isinstance(d.get("pin"), str) and d["pin"].isdigit() or d.get("pin") == "":
            cfg.pin = d["pin"]
        if cfg.equipo is None and d.get("calibracion"):   # versión anterior: una sola calibración
            c = d["calibracion"]
            cfg.equipo = {k: c[k] for k in ("fecha", "camara") if k in c}
        cfg.camara = _camara(d.get("camara", {}))
        return cfg
    except (OSError, ValueError, TypeError):
        return Configuracion()


def guardar(cfg: Configuracion, ruta: Path = RUTA) -> None:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ruta)


def copiar(a: AjustesCamara) -> AjustesCamara:
    return replace(a, balance=list(a.balance) if a.balance else None)


def siguiente(lista: list, actual, paso: int, maximo=None):
    """El valor de ``lista`` a ``paso`` posiciones del actual (o del más cercano), sin salirse."""
    validos = [v for v in lista if maximo is None or v <= maximo]
    i = min(range(len(validos)), key=lambda j: abs(validos[j] - actual))
    return validos[max(0, min(len(validos) - 1, i + paso))]
