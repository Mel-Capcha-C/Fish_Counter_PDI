# Contador de peces

Cuenta peces que pasan por un canal retroiluminado, con **procesamiento digital de imágenes clásico
(sin inteligencia artificial)**, y muestra en una interfaz la salida de cada técnica.

## Instalar y abrir

Python 3.13 en Windows:

```bash
py -3.13 -m venv fcounter
fcounter\Scripts\python -m pip install -r requirements.txt
fcounter\Scripts\python -m fishcounter
```

Sin interfaz:

```bash
fcounter\Scripts\python -m fishcounter.cli video.mp4 --pez lubina
```

En vivo con la cámara de la Raspberry Pi (pantalla HDMI táctil, sesiones y grabación; sólo usa OpenCV):

```bash
python3 -m fishcounter.vivo                  # pantalla completa en la HDMI de la Pi
python3 -m fishcounter.vivo --salida ambas   # además, desde otro equipo: http://<ip-de-la-pi>:8000
fcounter\Scripts\python -m fishcounter.vivo video.mp4 --pez lubina   # en la PC, con un video
```

El fondo se estima con los primeros 3 s (`--fondo-s`): al arrancar, el canal debe estar vacío.
Teclas: `g` grabar, `n` nueva sesión, `f` fondo, `c` cámara y perfil, `r` ROI, `q` salir.
Sesiones y grabaciones en `~/fishcounter_datos/sesiones/`. Arranque automático: `tools/instalar_pi.sh`.
Estado de la instalación real (cámara, giro de 90°, perfil `juguete`): ver `CLAUDE_HP.md`.

Pruebas (las que usan el dataset se omiten si no está):

```bash
fcounter\Scripts\python -m unittest tests.test_nucleo tests.test_optimizacion tests.test_interfaz tests.test_vivo tests.test_calibracion
```

## Estructura

| Carpeta | Contenido |
|---|---|
| `fishcounter/core/` | Algoritmo y vistas. **No depende de Qt** (se puede usar en una Raspberry Pi) |
| `fishcounter/gui/` | Interfaz PySide6 |
| `perfiles/` | Parámetros por canal (`canal_*.json`) y por pez (`pez_*.json`) |
| `tests/` | Pruebas |
| `conteo_v3/` | Investigación: algoritmo de referencia, evaluación con etiquetas, flujo de costo mínimo |
| `tools/crear_perfiles.py` | Genera los perfiles base |
| `trout_counter/`, `main.py`, `config.toml` | **Primer prototipo, descartado.** Su separación usa `cv2.watershed` con un defecto conocido |

## Técnicas

| Grupo | Técnicas |
|---|---|
| Preprocesamiento | ROI y luminancia, campo plano (fondo por mediana temporal), suavizado gaussiano |
| Segmentación | Umbralización global, apertura morfológica, componentes conexos, supresión de objetos estáticos |
| Separación | Solidez, relleno de huecos, distancia multiumbral, persistencia topológica, crecimiento de regiones |
| Tracking | Predicción AR(1), asignación húngara por verosimilitud, gestión de trayectorias |
| Oclusiones y conteo | Confirmación (2 o más vistas), recuperación de trayectorias ocluidas, conteo |

## Cómo actualizarlo

- **Nuevo parámetro**: una entrada en `PARAMETROS` (`core/perfil.py`) y su valor en los JSON. El panel de
  Ajustes y la validación lo toman solos.
- **Nueva técnica**: su cálculo en `core/`, su vista en `core/vistas.py` y una línea en `GRUPOS`. Las
  pestañas se crean a partir de ese registro.
- **Nuevo pez**: desde Ajustes, «Guardar como nuevo pez», o un `perfiles/pez_<id>.json`.
- **Cambio de formato de perfil**: subir `VERSION_ESQUEMA` y añadir el paso en `_migrar`.
- **Publicar versión**: pruebas en verde, `__version__`, `CHANGELOG.md` y etiqueta `git tag vX.Y.Z`.
  Si un conteo de `Regresion` (en `tests/test_nucleo.py`) cambia, debe explicarse en el CHANGELOG.

## Conteo en vivo (Raspberry Pi)

Cámara CSI (probado con la HQ Camera IMX477) y una pantalla HDMI, sin escritorio. Sólo usa OpenCV del
sistema y `rpicam-vid`:

### Cómo probarlo

`<ip-de-la-pi>` cambia según la red a la que esté conectada la Pi (se ve con `hostname -I` en su
consola).

**1. En la Pi, con su pantalla y un teclado o ratón** (el uso real). Iniciar sesión en la consola de la
Pi y escribir:

```bash
cd ~/Fish_Counter_opt && python3 -m fishcounter.vivo
```

**2. Desde la PC, por el navegador** (sin teclado en la Pi). En PowerShell:

```powershell
ssh -t fish@<ip-de-la-pi> "cd ~/Fish_Counter_opt && python3 -m fishcounter.vivo --salida ambas"
```

y abrir `http://<ip-de-la-pi>:8000`. Los botones y las teclas funcionan igual; también se ve en la
pantalla de la Pi. Se cierra con «SALIR» o con `Ctrl+C` en PowerShell (`-t` hace que `Ctrl+C` llegue a la Pi).

**3. En la PC, con un video del dataset** (sin Pi ni cámara):

```powershell
.\fcounter\Scripts\python -m fishcounter.vivo 21601548\FCDataZJU\MicropterusSalmoides\1000\videos\m21.mp4 --pez lubina --tiempo-real --no-completa --pantalla 1600x900
```

Para cerrarlo: botón «SALIR», o `q` y luego `s`. Al cerrar, la pantalla de la Pi queda en negro.

### Qué hace

- **Al arrancar el canal debe estar vacío**: el fondo se estima con los primeros 3 s.
- **Botones** (ratón, pantalla táctil o la página web) y **teclas**: `g` grabar, `n` nueva sesión,
  `f` fondo, `c` cámara, `r` zona analizada (ROI), `p` aprender los peces, `q` salir.
- **Zona analizada (ROI)**: cuatro márgenes, con − y + o tocando la imagen (se mueve el borde más
  cercano). También se detecta sola con el fondo del canal vacío. Se guarda en el canal del perfil.
- **Aprender los peces (calibrar)**: se dejan pasar peces como siempre (solos o en grupo) 1-2
  minutos mientras el conteo sigue; «Calcular» mide la dirección, el avance por cuadro, el tamaño y
  las vistas por pez (calibración automática, como `python -m fishcounter.calibrar`) y los muestra
  junto a los valores de antes. «Guardar y usar» crea un perfil nuevo (`<pez>_auto`, estado
  «parcial») y empieza una sesión con él; el perfil de antes no cambia. Si faltan datos lo dice y
  se puede seguir aprendiendo.
- **Ajustes de cámara y perfil**: exposición, ganancia, balance de blancos, cuadros/s, volteo, giro de
  90° y pez.
  «Fijar los valores actuales» congela lo que eligió el modo automático: **hay que fijarlos antes de
  contar**, porque si la exposición cambia, el fondo deja de valer. Una barra de nitidez ayuda a
  enfocar. Se guardan en `~/.config/fishcounter/vivo.json`.
- **Datos** en `~/fishcounter_datos/sesiones/AAAA-MM-DD_HH-MM-SS/`: `conteo.csv` (una fila por cada
  cambio del conteo), `sesion.json` (resumen y conteo final) y las grabaciones.
- **Grabar video**: la imagen de la cámara sin dibujos, en MJPEG (calidad 95, ~4-5 GB por hora a
  1280x720 y 30 fps), con un `.json` de los ajustes de cámara. Es para construir el dataset de truchas.
- **Arranque al encender**: una vez, `sudo bash ~/Fish_Counter_opt/tools/instalar_pi.sh` y
  `sudo reboot`. Inicia sesión sola en la consola y abre el contador; «Salir» deja la consola y
  «Apagar» apaga la Pi. Desde la PC:

  ```powershell
  ssh -t fish@<ip-de-la-pi> "sudo bash ~/Fish_Counter_opt/tools/instalar_pi.sh && sudo reboot"
  ```

- **Pantalla a 1280x720** (como la cámara): la interfaz se adapta sola al tamaño de la pantalla, y
  enviar la imagen a la HDMI cuesta menos que a 1920x1080. Se fija en el arranque de la Pi:

  ```powershell
  ssh -t fish@<ip-de-la-pi> "grep -q video=HDMI /boot/firmware/cmdline.txt || (sudo cp /boot/firmware/cmdline.txt /boot/firmware/cmdline.txt.bak && sudo sed -i 's/rootwait/rootwait video=HDMI-A-1:1280x720@60/' /boot/firmware/cmdline.txt) && sudo reboot"
  ```

  Para volver a 1920x1080: `sudo cp /boot/firmware/cmdline.txt.bak /boot/firmware/cmdline.txt` y
  `sudo reboot`.

## Calibración antes de una prueba real

Hay tres niveles. Los dos primeros se hacen con la interfaz de la Pi; el tercero necesita grabaciones.

### Nivel 1: cámara y canal

1. **Retroiluminación**: el fondo del canal debe verse blanco y parejo, sin manchas brillantes ni
   sombras. El método busca peces oscuros sobre fondo claro.
2. **Cámara perpendicular** al canal, con el canal llenando la imagen. Ajustar la **zona analizada
   (ROI)** (tecla `r`) para que paredes, rieles y líneas oscuras queden fuera.
3. **Dirección de los peces**: el modelo de movimiento espera que crucen **de izquierda a derecha**.
   En la instalación real los peces **suben** en la cámara: por eso el canal `pi5` es vertical
   (720x1280) y la imagen se **gira 90°** antes de contar (automático con un perfil vertical). Si
   avanzan al revés, usar «Voltear imagen».
4. **Enfoque**: en «AJUSTES DE CAMARA Y PERFIL», girar el anillo del lente hasta llenar la barra de
   nitidez (verde), con algo con detalle dentro del agua.

### Nivel 2: imagen

5. **Exposición corta**, entre 1000 y 4000 µs, para que un pez nadando no salga movido. (En modo
   automático, en una habitación, eligió 33 000 µs: demasiado.)
6. **Ganancia**: subirla hasta que el canal vacío se vea claro sin quemarse. El algoritmo lleva el
   fondo al nivel 200 y considera pez lo que quede por debajo de 146.
7. **Fijar todo**: «FIJAR LOS VALORES ACTUALES» y luego «APLICAR». El aviso naranja de valores
   automáticos debe desaparecer.
8. **Cuadros por segundo**: en FCDataZJU cada pez aparecía en unos 3 cuadros al cruzar. Si los peces
   son más rápidos, subir a 40-60 cuadros/s.
9. **Fondo**: arrancar, o pulsar «VOLVER A ESTIMAR EL FONDO», sólo con el canal **vacío y con el
   agua corriendo**.

### Nivel 3: grabaciones, perfil y validación

10. **Grabar videos** con «GRABAR VIDEO», con los ajustes definitivos, truchas reales, varias tallas y
    densidades. **Contar a mano cada lote** antes de soltarlo y anotar el total junto al nombre del
    video. Separar algunos videos **sólo para la prueba final** (no usarlos para calibrar).
11. **Revisar la segmentación en la PC**: copiar una grabación de la Pi y abrirla en la interfaz
    completa para ver la salida de cada técnica:

    ```powershell
    scp fish@<ip-de-la-pi>:fishcounter_datos/sesiones/<sesion>/<grabacion>.avi .
    .\fcounter\Scripts\python -m fishcounter <grabacion>.avi
    ```

    En el panel de ajustes revisar **umbral**, **área mínima** y **márgenes de la ROI**; guardar con
    «Guardar como nuevo pez…» y copiar ese JSON a `~/Fish_Counter_opt/perfiles/` de la Pi.
12. **Calibrar el movimiento y la talla**: los perfiles `trucha` y `juguete` todavía son copias del de
    lubina, incluidas las velocidades y tallas (`c0`…`c4`, `sx`, `pob_w`…). Con 1-2 minutos de video
    de peces pasando **normalmente** (en grupo o solos; una carpeta entera o varios archivos; los
    horizontales se giran solos):

    ```powershell
    .\fcounter\Scripts\python -m fishcounter.calibrar carpeta_de_videos --pez juguete --ver
    .\fcounter\Scripts\python -m fishcounter.calibrar carpeta_de_videos --pez juguete --nuevo juguete_cal --nombre "Juguete calibrado"
    ```

    Método automático (por defecto): mide la **dirección y la velocidad** típicas votando los
    desplazamientos entre cuadros, empareja cada pez con el del cuadro siguiente usando esa predicción
    y ajusta cuánto avanzan, cuánto se desvían, cuánto cambian de forma, su talla y cuántas veces se ve
    cada pez. Avisa si los peces no van de izquierda a derecha. `--metodo aislados` usa sólo peces
    solos (hacen falta ≥150 pares y ≥40 ternas, con los peces pasando de uno en uno). `--ver` sólo
    muestra el resultado. Escribe un perfil **nuevo** (estado «parcial»); el de partida no cambia, y la
    segmentación y la separación se copian tal cual.
13. **Validar** con videos que **no** se usaron para calibrar. La tabla (CSV o Excel) tiene una columna
    «Video» (nombre o parte única del nombre, p. ej. `17-21-02`) y otra con el conteo a mano (la que
    diga «real» o «mano», o `--columna`):

    ```powershell
    .\fcounter\Scripts\python -m fishcounter.validar "datos_juguete\Resumen Conteo.xlsx" --pez juguete juguete_cal
    ```

    Muestra cada video con el conteo a mano y el de cada perfil (y la diferencia), y un resumen: total,
    error total en %, error medio por video y videos exactos. `--salida res.csv` lo guarda. Sólo
    entonces marcar el perfil como `"estado": "calibrado"`.

Antes de medir tiempos o hacer una prueba larga, **revisar la refrigeración de la Pi**: a 84-86 °C
baja la frecuencia del procesador y puede perder cuadros.

## Medir el tiempo por cuadro

```bash
python3 -m fishcounter.bench video.mp4 --fps 30 --json salida.json
```

Referencia del algoritmo v1 en una Raspberry Pi 5 (OpenCV 4.10, 4 hilos), en `benchmarks/`:

| Video | Media | Mediana | p95 | Máximo | Conteo |
|---|---|---|---|---|---|
| m4 | 13,5 ms | 11,4 | 23,8 | 60 | 198 |
| m8 | 19,4 ms | 12,2 | 48,6 | 118 | 494 |
| m21 | 21,1 ms | 15,1 | 51,4 | 110 | 986 |
| m26 | 21,9 ms | 14,3 | 54,9 | 201 | 985 |

Versión 1.2.0 (optimizada), con los mismos conteos:

| Video | Media | Mediana | p95 | Máximo | Conteo |
|---|---|---|---|---|---|
| m4 | 4,8 ms | 3,4 | 12,0 | 28 | 198 |
| m8 | 9,3 ms | 5,3 | 26,5 | 78 | 494 |
| m21 | 11,2 ms | 7,7 | 32,4 | 82 | 986 |
| m26 | 10,9 ms | 6,7 | 31,6 | 108 | 985 |

## Volver al algoritmo original

La etiqueta `algoritmo-v1` no se mueve. Para probarlo sin perder el trabajo actual:

```bash
git worktree add ../algoritmo-v1 algoritmo-v1
```

Para continuar a partir de él: `git switch -c vuelta-a-v1 algoritmo-v1`. Una optimización sólo se acepta si
los conteos de `Regresion` (`tests/test_nucleo.py`) no cambian, o si el cambio se justifica en el CHANGELOG.

## Resultados y límites

Sobre el dataset FCDataZJU (26 videos de lubina y 26 de carpín), error medio del conteo de 0,7 a 1,3 %
según el grupo de videos. Hay que leerlo con cautela:

- **Los 52 videos ya se usaron para desarrollar**: no es una validación independiente.
- El total de cada video se infirió del nombre de su carpeta.
- Los perfiles dependen de esa cámara, canal y velocidad. **El perfil de trucha es provisional.**
- Parte del error se compensa (peces de más y de menos).

El dataset no se incluye: <https://figshare.com/articles/dataset/FCDataZJU/21601548>
