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
VOLTEOS = ["no", "horizontal", "vertical", "ambos"]
PASOS_ROI = [1, 5, 10, 25, 50]          # píxeles por toque de los botones - y + de la ROI
GIROS = [0, 90, 270]
NOMBRE_GIRO = {0: "no", 90: "90° derecha", 270: "90° izquierda"}


def giro_efectivo(p, giro: int) -> tuple[int, str]:
    """(giro que se aplica, aviso) según la orientación del perfil.

    Un perfil VERTICAL (más alto que ancho) necesita la imagen girada: si el ajuste no gira, se usa 90°.
    Un perfil horizontal (p. ej. FCDataZJU) no admite giro: se ignora. Así la imagen siempre tiene el
    tamaño del perfil y el conteo nunca se bloquea por esto.
    """
    vertical = p.alto > p.ancho
    if vertical and giro not in (90, 270):
        return 90, f"El perfil «{p.id}» es vertical ({p.ancho}x{p.alto}): la imagen se gira 90° a la derecha"
    if not vertical and giro:
        return 0, f"El perfil «{p.id}» es horizontal ({p.ancho}x{p.alto}): no se gira la imagen"
    return giro, ""


def captura(p, giro: int) -> tuple[int, int]:
    """Tamaño que se pide a la cámara (siempre horizontal) para que, ya girada, mida lo que el perfil."""
    return (p.alto, p.ancho) if giro in (90, 270) else (p.ancho, p.alto)


@dataclass
class AjustesCamara:
    exposicion_us: int = 0              # 0 = automática
    ganancia: float = 0.0               # 0 = automática
    balance: list | None = None         # [rojo, azul] fijos; None = automático
    fps: int = 30
    volteo: str = "no"
    giro: int = 0                       # 0, 90 (a la derecha) o 270 (a la izquierda); lo hace el programa

    def argumentos(self) -> list[str]:
        """Opciones de ``rpicam-vid`` para estos ajustes."""
        a = ["--framerate", f"{self.fps:g}"]
        if self.exposicion_us:
            a += ["--shutter", str(int(self.exposicion_us))]
        if self.ganancia:
            a += ["--gain", f"{self.ganancia:g}"]
        if self.balance:
            a += ["--awbgains", f"{self.balance[0]:.4f},{self.balance[1]:.4f}"]
        if self.volteo in ("horizontal", "ambos"):
            a.append("--hflip")
        if self.volteo in ("vertical", "ambos"):
            a.append("--vflip")
        return a

    @property
    def exposicion_max(self) -> int:
        """La exposición no puede durar más que un cuadro."""
        return int(1e6 / self.fps)

    @property
    def automatica(self) -> bool:
        return not (self.exposicion_us and self.ganancia and self.balance)


@dataclass
class Configuracion:
    perfil: str = "trucha"
    camara: AjustesCamara = field(default_factory=AjustesCamara)
    datos: str = str(Path.home() / "fishcounter_datos")
    roi_auto: bool = True               # detectar la ROI cada vez que se estima el fondo


def cargar(ruta: Path = RUTA) -> Configuracion:
    """La configuración guardada; si no hay o está dañada, la de fábrica."""
    try:
        d = json.loads(Path(ruta).read_text(encoding="utf-8"))
        cam = {k: v for k, v in d.get("camara", {}).items() if k in AjustesCamara.__dataclass_fields__}
        cfg = Configuracion(**{k: v for k, v in d.items() if k in ("perfil", "datos", "roi_auto")})
        cfg.camara = AjustesCamara(**cam)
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
