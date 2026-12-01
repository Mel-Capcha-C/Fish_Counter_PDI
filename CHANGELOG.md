# Cambios

Versionado semántico (`MAYOR.MENOR.PARCHE`). La versión vive en `fishcounter/__init__.py`.
- **MAYOR**: cambia el formato de los perfiles o el conteo de un mismo video.
- **MENOR**: funciones nuevas que no cambian el conteo.
- **PARCHE**: correcciones.

## Sin publicar
### Añadido
- ROI con margen **derecho** (`roi_der`) e **inferior** (`roi_inf`), además del izquierdo y el superior.
  Se recorta con `Perfil.recorte`; `fx`/`fy` usan el ancho y alto que quedan.
- Perfiles `canal_pi5` (canal real con la cámara IMX477; imagen volteada, margen derecho 150 para la línea
  negra) y `pez_juguete` (pruebas con peces de juguete; copia de trucha, sin calibrar).
- `fishcounter.vivo` (traído de la Raspberry Pi, 1.3.0 allí): pantalla completa HDMI con botones táctiles,
  hilos separados para cámara, conteo y dibujo, sesiones con CSV, grabación para el dataset, ajustes de
  cámara, arranque automático (`tools/instalar_pi.sh`). Reemplaza al `fishcounter/vivo.py` de un archivo.
- ROI desde la pantalla de la Pi («Zona analizada (ROI)», tecla `r`): márgenes con − y +, o tocando la
  imagen (se mueve el borde más cercano). Se guarda en el canal del perfil (`perfil.guardar_roi`; el
  canal de FCDataZJU no se cambia) y se aplica sin volver a estimar el fondo: el conteo sigue.
- Detección automática de la ROI (`core/roi.py`) con el fondo del canal vacío: busca desde los bordes
  estructuras oscuras fijas (paredes, líneas, rieles) por umbralización y conteo por filas y columnas.
  Se hace cada vez que se estima el fondo (se puede desactivar); una ROI hecha a mano la desactiva.
  En el canal real da margen derecho 148 (a mano se midió 150).
- Giro de 90° de la imagen de la cámara («Girar imagen» en los ajustes): el algoritmo sigue a los peces de
  izquierda a derecha, y en la instalación real los peces suben en la cámara. Girando 90° a la derecha
  avanzan hacia la derecha, sin cambiar el algoritmo. El giro sigue a la orientación del perfil (un
  perfil vertical siempre gira; FCDataZJU, horizontal, nunca). `canal_pi5` pasa a 720x1280 con la ROI
  girada. Cuesta ~3 ms por cuadro en el hilo de la cámara de la Pi. Las grabaciones quedan giradas.
- Aviso «Sin imagen de la cámara» a los 2 s sin cuadros: la imagen congelada se oscurece, los fps pasan a
  0 y queda en la sesión. Si la cámara se desconecta, `rpicam-vid` sigue vivo y reintentando sin dar
  error; antes la pantalla seguía mostrando la última imagen y los últimos fps (pasó el 2026-11-30 con una
  grabación que quedó vacía).
### Formato de perfiles
- Esquema 2: los canales tienen `roi_der` y `roi_inf`. Un canal del esquema 1 se lee con ambos en 0.
  Por la regla de versiones, cambiar el formato de los perfiles es versión MAYOR al publicar.
### Comprobado
- Con márgenes 0 el recorte es el mismo de antes: los conteos de `Regresion` no cambian (m4 198, m8 495,
  m21 986) y `test_optimizacion` sigue igual.

## 1.2.0 - 2026-11-24
### Rendimiento
- En una Raspberry Pi 5, de 19,4 a 9,4 ms por cuadro de media; el más lento, de 202 a 108 ms.
- Máximos por persistencia: sólo se evalúan los niveles que pueden cambiar el resultado.
- Crecimiento de regiones: por lista de píxeles pendientes.
- Objetos estáticos: la reducción exacta se calcula sólo si una cota barata dice que puede haber alguno.
- Campo plano por bloques en dos hilos; apertura y componentes sólo donde hay píxeles oscuros.
### Comprobado
- Detecciones, identidades y conteo idénticos a `algoritmo-v1` en los 52 videos (PC) y en 4 videos en la
  Raspberry Pi. `tests/test_optimizacion.py` compara cada rutina con su definición simple.

## 1.1.0 - 2026-11-24
### Añadido
- `fishcounter/bench.py`: tiempo por cuadro sin interfaz (PC o Raspberry Pi), con desglose por técnica.
- `benchmarks/algoritmo-v1_pi5_4hilos.json`: medición de referencia en una Raspberry Pi 5.
### Sin cambios
- El algoritmo es idéntico al de 1.0.0. Queda congelado con la etiqueta `algoritmo-v1`, como punto de
  retorno antes de optimizar.

## 1.0.0 - 2026-11-23
### Añadido
- Interfaz PySide6: abrir video, cinco grupos de técnicas con la entrada y la salida de cada una,
  vista ampliada (lado a lado, deslizador, diferencias), zoom compartido, reproducción cuadro a
  cuadro, velocidades e «ir al siguiente caso».
- Conteo confirmado, recuperado y pendiente. El conteo se bloquea si el video no tiene la resolución
  calibrada.
- Perfiles por pez (lubina, carpín, trucha) y panel de ajustes por técnica, generados a partir de una
  única lista de parámetros.
- Núcleo sin dependencias de Qt y conteo por línea de comandos.
### Comprobado
- Detecciones, identidades y conteo idénticos a `conteo_v3` (tracking + recuperación) en los 52 videos
  de FCDataZJU.
