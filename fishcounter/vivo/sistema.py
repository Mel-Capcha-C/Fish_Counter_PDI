"""Datos del equipo para el panel de estado, y apagado."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def memoria_mb() -> float | None:
    """Memoria del proceso (RSS), en MB. Sólo en Linux."""
    try:
        for linea in Path("/proc/self/status").read_text().splitlines():
            if linea.startswith("VmRSS:"):
                return int(linea.split()[1]) / 1024
    except OSError:
        pass
    return None


def temperatura() -> float | None:
    try:
        return int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
    except (OSError, ValueError):
        return None


def disco_libre_gb(ruta) -> float | None:
    p = Path(ruta)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free / 1e9
    except OSError:
        return None


def tamano_pantalla() -> tuple[int, int] | None:
    """Resolución de la pantalla HDMI (framebuffer), o None si no se puede saber."""
    try:
        w, h = Path("/sys/class/graphics/fb0/virtual_size").read_text().strip().split(",")
        return int(w), int(h)
    except (OSError, ValueError):
        return None


def apagar() -> str:
    """Apaga el equipo. Devuelve '' si se pidió bien, o el error."""
    if not shutil.which("systemctl"):
        return "No se puede apagar este equipo desde aqui"
    r = subprocess.run(["systemctl", "poweroff"], capture_output=True, text=True)
    return "" if r.returncode == 0 else (r.stderr.strip() or "No se pudo apagar")
