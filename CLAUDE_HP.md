# Trabajo hecho desde la PC «hp» (2026-11-26 a 2026-12-01)

Este archivo resume lo que se hizo en esta PC después de `a5729dc` (CLAUDE.md, versión 1.2.0), para poder
seguir desde otra PC. Las reglas del proyecto siguen en `CLAUDE.md`; el detalle de cada cambio, en
`CHANGELOG.md` («Sin publicar»).

## En resumen

| Tema | Estado |
|---|---|
| Cámara | ArduCam **IMX477** (12 MP) en la Raspberry Pi 5, funciona |
| Conteo en vivo | `fishcounter/vivo/` (pantalla HDMI táctil, sesiones, grabación) funciona en la Pi |
| ROI | Cuatro márgenes, editable en la pantalla de la Pi y con detección automática |
| Dirección de los peces | En la instalación suben en la cámara: la imagen se **gira 90°** |
| Perfil de pruebas | `juguete` (canal `pi5`, 720x1280), **sin calibrar** |
| Algoritmo | **Sin cambios**: conteos de FCDataZJU iguales (m4 198, m8 495, m21 986) |
| Pruebas | 51 en la PC, 14 (`test_vivo`) en la Pi, todas en verde |

## 1. Raspberry Pi y cámara

### Acceso
- Llave SSH propia de esta PC: `~/.ssh/pi_claude` (instalada en `~fish/.ssh/authorized_keys` de la Pi).
  Desde otra PC hay que crear otra llave e instalarla (como dice `CLAUDE.md`).
- Atajos en `~/.ssh/config` de esta PC: `pi5` (usuario `fish`) y `pi_zero` (usuario `kai`, 192.168.18.18,
  otra placa; no se usó).
- **La IP cambia con la red** (192.168.18.20 → 10.129.228.191 → 10.204.233.191). Al cambiar, se actualizó
  `HostName` y se comprobó que la huella del host era la misma (ED25519 `SHA256:oNdY2+XT…`).
- La red de la Pi **corta las transferencias grandes** («Connection reset by peer»). Lo que funciona:
  archivos uno por uno, y los grandes comprimidos y comprobados antes de reemplazar:
  ```bash
  gzip -9c fishcounter/vivo/app.py | ssh pi5 'cd ~/Fish_Counter_opt && gunzip -c > /tmp/n && mv /tmp/n fishcounter/vivo/app.py'
  ```
  Después de copiar, comparar `md5sum` (quitando `\r`) entre la PC y la Pi.

### Cámara
- **IMX477** conectada al puerto **CAM/DISP 0** a través de un kit de extensión (placa UC-362 + cable HDMI).
- No se detecta sola. En `/boot/firmware/config.txt` (copia del original en `config.txt.bak`):
  ```
  camera_auto_detect=0
  dtoverlay=imx477,cam0
  ```
  Con `dtoverlay=imx477` (sin `cam0`) busca en CAM/DISP 1 y da `failed to read chip id 477, error -121`.
- Modos del sensor (fps máximos): 1332x990 hasta 148; 2028x1080 hasta 92; 2028x1520 hasta 66;
  4056x3040 hasta 17. A **1280x720** se midieron 30, 60, 90 y 120 fps reales (`rpicam-vid --save-pts`).
- El enfoque es manual (anillo del lente); la pantalla de ajustes tiene una barra de nitidez.
- **2026-11-30 17:42: la cámara se desconectó** mientras se manipulaba (kernel: `imx477 … Error writing reg
  0x0136: -121`, miles de veces). `rpicam-vid` no termina ni da error: sólo dejan de llegar cuadros. Se
  arregló apagando y revisando el cable. Desde entonces la interfaz avisa (ver 2.4).

### Carpetas en la Pi
| Ruta | Qué es |
|---|---|
| `~/Fish_Counter_opt` | Código que se ejecuta (igual al repositorio al 2026-11-30 18:30) |
| `~/fishcounter_datos/sesiones/<fecha>/` | Una carpeta por sesión: `conteo.csv`, `sesion.json`, grabaciones `.avi` + `.json` |
| `~/.config/fishcounter/vivo.json` | Ajustes guardados: perfil `juguete`, cámara automática, `roi_auto: false` |
| `~/respaldo_antes_*` | Copias de los archivos antes de cada cambio (roi, roi_manual, aviso, giro) |
| `~/vivo_anterior.py`, `~/cam_test/` | Primera versión de un archivo y fotos/pruebas de la cámara (se pueden borrar) |

El arranque automático (`tools/instalar_pi.sh`) **no está instalado**: el contador se abre a mano en la
consola de la Pi con `cd ~/Fish_Counter_opt && python3 -m fishcounter.vivo`.

**No se pudo revisar la Pi el 2026-12-01** (apagada o en otra red). Si después de las 18:30 del 30 se
cambió la ROI en su pantalla, el archivo bueno es el de la Pi: `scp pi5:Fish_Counter_opt/perfiles/canal_pi5.json perfiles/`.

## 2. Cambios en el código

### 2.1 Conteo en vivo: `fishcounter/vivo/` (versión 1.3.0)
Empezó como un archivo (`fishcounter/vivo.py`, imagen + conteo). El usuario lo convirtió en otra PC en
un paquete (que sólo estaba en la Pi) y aquí se trajo al repositorio; reemplaza a `vivo.py`.

- **Hilos**: cámara (lee y encola), conteo (en orden, sin saltarse cuadros) y principal (dibuja y atiende
  botones; sólo lee una «instantánea» del conteo). Grabadora y servidor web, aparte.
- Pantalla completa en la HDMI sin escritorio (Qt `linuxfb`), botones táctiles y teclas, página web
  opcional (`--salida web|ambas`, puerto 8000).
- Sesiones (CSV con cada cambio del conteo), grabación MJPEG/AVI de la imagen limpia para el dataset,
  ajustes de cámara (exposición, ganancia, balance, fps, volteo, giro, perfil), apagado de la Pi.
- Lee la cámara con `rpicam-vid` (YUV por la salida estándar): no hace falta picamera2 ni Qt para Python.
- El fondo se estima con los **primeros 3 s** (canal vacío); se guarda el fondo del cuadro completo.
- Pruebas: `tests/test_vivo.py` (14).

### 2.2 ROI con cuatro márgenes (esquema de perfiles 2)
- Nuevos parámetros de canal `roi_der` y `roi_inf` (0 = hasta el borde). `Perfil.recorte` da el recorte;
  `fx`/`fy` usan lo que queda. Un canal del esquema 1 se lee con ambos en 0.
- Con márgenes 0 el recorte es idéntico al anterior: **el conteo de FCDataZJU no cambia** (comprobado).
- `perfil.guardar_roi()` guarda la ROI en el canal del pez; **el canal `fcdatazju` no se puede cambiar**.
- Por la regla de versiones, cambiar el formato de perfil es **versión MAYOR** (2.0.0) al publicar. Hoy
  `__version__` dice 1.3.0 y no hay etiqueta nueva.

### 2.3 ROI desde la pantalla y detección automática
- Botón «Zona analizada (ROI)» (tecla `r`): márgenes con − y +, o tocando la imagen (se mueve el borde
  más cercano). Se aplica sin volver a estimar el fondo: el conteo sigue.
- `fishcounter/core/roi.py`: con el fondo del canal vacío, marca píxeles < 25 % del gris bien iluminado
  (percentil 90), descarta columnas/filas con ≥ 30 píxeles oscuros (no cuentan los rieles de lado a lado)
  y elige el mayor rectángulo libre, con 8 px de holgura. En el canal real dio margen derecho 148 (a mano,
  150). Se hace al estimar cada fondo si «Detección automática» está en «sí»; una ROI hecha a mano la
  desactiva.

### 2.4 Aviso «Sin imagen de la cámara»
A los 2 s sin cuadros: la imagen congelada se oscurece, los fps pasan a 0, aparece un aviso rojo y queda
el evento en la sesión.

### 2.5 Giro de 90° (los peces suben en la cámara)
- **El algoritmo sólo sigue peces de izquierda a derecha** (`core/tracking.py`: salto hacia la derecha,
  entrada por la izquierda, salida por la derecha; `oclusiones.py` y `calibracion.py` también).
  Con la cámara instalada los peces suben: sin girar, cada vista parecía un pez nuevo (contó 697 en 11 min).
- Solución sin tocar el algoritmo: girar la imagen 90° a la derecha antes de contar (`fuentes.girar`,
  ~3 ms por cuadro en la Pi). La imagen pasa a **720x1280**.
- El giro sigue al perfil (`ajustes.giro_efectivo`): un perfil vertical siempre gira (90° a la derecha si
  el ajuste dice «no»); uno horizontal nunca. La cámara siempre captura en horizontal (`ajustes.captura`).
- Las grabaciones quedan giradas.

### 2.6 Perfiles nuevos
| Archivo | Qué es |
|---|---|
| `perfiles/canal_pi5.json` | Canal real: **720x1280**, ROI izq. 15 · sup. 81 · der. 31 · inf. 127 (la ajustada a mano en la Pi, girada). El resto copia FCDataZJU |
| `perfiles/pez_juguete.json` | Pruebas con peces de juguete: copia de trucha (= lubina), canal `pi5`, **sin calibrar** |

### 2.7 Otros
- `gui/trabajador.py` y `gui/visor.py`: la interfaz de la PC acepta los márgenes nuevos (aparecen solos en
  el panel de Ajustes).
- `tests/test_nucleo.py`: pruebas de márgenes, esquema 1, `guardar_roi` y `detectar`.
- `tools/crear_perfiles.py`: incluye los márgenes nuevos.

## 3. Grabaciones (para el dataset)
En la PC, en `datos_juguete/` (**no va a git**: está en `.gitignore`). En la Pi, en `~/fishcounter_datos/sesiones/`.

| Sesión | Videos | Tamaño | ¿Girados? | Sirven para |
|---|---|---|---|---|
| `2026-11-30_14-07-54` | 1 (11,5 s) | 1280x720 | no | ver detección (perfil trucha) |
| `2026-11-30_17-11-24` | 3 (37 s) | 1280x720 | no | ver detección |
| `2026-11-30_18-30-30` | 2 (12 s) | 1280x720 | no | ver detección |
| `2026-11-30_18-32-54` | 3 (21 s) | 1280x720 | no | ver detección |
| `2026-11-30_18-34-59` | 3 (48 s) | **720x1280** | **sí** | detección y **calibración del movimiento** |

Ningún video tiene cuadros perdidos. `grabacion_2026-11-30_17-42-17.avi` (en la Pi) está vacío: es el de
la desconexión de la cámara.

## 4. Problemas conocidos y pendientes

1. **El perfil `juguete` no está calibrado.** Sus valores de movimiento vienen de lubinas a 1280x720. Con
   la imagen vertical, la normalización interna a 1280x720 estira x ×1,9 y encoge y ×0,67: hay que volver
   a aprender el movimiento y las tallas con videos girados.
2. **No hay herramienta de calibración del movimiento.** `core/calibracion.py` existe pero ningún botón ni
   script la usa. Además sólo acepta peces que avanzan **al menos 50 px (normalizados) por cuadro** hacia
   la derecha y necesita ≥ 150 pares y ≥ 40 ternas de peces aislados: con juguetes lentos quizá haga falta
   saltar cuadros.
3. **El `.json` de las grabaciones guarda el giro del AJUSTE**, no el aplicado: los videos girados dicen
   `giro: 0` aunque se giraron 90° (el video está bien; la nota no).
4. **Cuadros perdidos sin explicar** en algunas sesiones (409–591 en ~15 min) aunque el proceso tarda
   5–15 ms por cuadro. Puede ser al estimar el fondo; no se investigó.
5. Exposición, ganancia y balance siguen en automático: hay que fijarlos («Fijar los valores actuales»)
   antes de grabar el dataset.
6. Siguen los límites de `CLAUDE.md`: memoria que crece en ejecuciones largas, fps reales de FCDataZJU
   sin confirmar.

## 5. Siguientes pasos sugeridos
1. Fijar exposición/ganancia/balance y grabar más videos **girados** con juguetes aislados y en grupo,
   contando a mano cada uno.
2. Ajustar la detección en la PC (`python -m fishcounter video.avi`, perfil `juguete`): umbral, área
   mínima, estáticos, separación.
3. Escribir la herramienta de calibración del movimiento (con la opción de saltar cuadros).
4. Validar con videos sólo de prueba (`python -m fishcounter.cli video.avi --pez juguete`) y luego en vivo.
5. Al publicar: versión 2.0.0 (formato de perfiles), CHANGELOG y etiqueta.
