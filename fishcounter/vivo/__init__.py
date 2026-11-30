"""Conteo en vivo con la cámara, pensado para la pantalla HDMI de la Raspberry Pi.

    python3 -m fishcounter.vivo                     # cámara de la Raspberry Pi, en la pantalla
    python3 -m fishcounter.vivo --salida ambas      # además, una página web: http://<ip-de-la-pi>:8000
    python -m fishcounter.vivo video.mp4            # un video en lugar de la cámara (para probar en la PC)

Cada cuadro pasa por el mismo Motor que el conteo de videos: el algoritmo no cambia. Sólo usa
OpenCV y la biblioteca estándar (sin Qt para Python ni picamera2).

Módulos: ``ajustes`` (configuración guardada), ``fuentes`` (cámara o video), ``registro`` (conteo
y sesiones), ``grabadora`` (videos para el dataset), ``pantalla`` (dibujo y botones), ``salidas``
(ventana y web), ``sistema`` (memoria, disco, apagar) y ``app`` (el bucle principal).
"""
import os
import sys

# Sin escritorio (Raspberry Pi OS Lite): la ventana de OpenCV (Qt) se dibuja directo en la pantalla
# HDMI y lee el teclado, el ratón y la pantalla táctil por evdev. Debe fijarse antes de importar cv2.
if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    os.environ.setdefault("QT_QPA_PLATFORM", "linuxfb")
