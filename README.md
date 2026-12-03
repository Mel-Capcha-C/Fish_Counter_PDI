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

Pantallas, de lo que usa el cliente a lo que usa el técnico:

| Pantalla | Qué muestra | Botones (tecla) |
|---|---|---|
| **Inicio** | Sin video: «Listo para contar» / «Falta calibrar» / «Sin imagen», perfil, fecha de la última calibración y último conteo | **Comenzar conteo** (`i`), **Calibrar** (`k`), Perfiles de pez (`p`), Configuración avanzada (`v`, pide PIN), Apagar |
| **Revisando el canal** | 2,5 s antes de contar, con el fondo guardado | Cancelar |
| **Antes de contar** | Sólo si hay un **objeto quieto** (marcado en rojo) o la **luz cambió** más de un 15 % | Ya lo arreglé: revisar otra vez (`e`), Contar igual, Calibrar, Cancelar |
| **Contando** | Video, conteo («desde las 10:15 · lleva 0:12:34») y, debajo, sólo perfil, grabación y espacio libre | Grabar video (`g`), **Poner en cero** (`n`, pide confirmar), Detener conteo (`t`, pide confirmar: «Sí, detener» / «Seguir contando») |
| **Calibrar** | Tutorial de 4 pasos | Continuar (Enter), Cancelar (Esc) |
| **Configuración avanzada** | Para el técnico; se entra con un **PIN** (teclado numérico en pantalla) | Ajustes de cámara y perfil (`c`), Zona analizada (`r`), Volver a estimar el fondo (`f`), Salir del programa (`q`) |

- **PIN de la configuración avanzada**: de fábrica `2468` (`ajustes.PIN_FABRICA`). Se cambia en
  `~/.config/fishcounter/vivo.json` (`"pin": "1357"`; sólo cifras; `""` = sin PIN). Se pide cada vez
  que se entra desde el inicio. Evita que el cliente cambie la cámara o pulse «Salir del programa»
  sin querer (sin escritorio, la pantalla queda negra hasta que el técnico vuelva a abrirlo).
- Los avisos con dos opciones propias (p. ej. «Calibrar ahora» / «Contar igual») tienen además
  **«Volver»**, que no hace nada: en la pantalla táctil no hay tecla Esc.

- **Comenzar conteo**: si el equipo **nunca se calibró** (o se calibró con otro perfil), primero
  sugiere «Calibrar ahora» o «Contar igual». Con el fondo guardado no hace falta vaciar el canal: se
  revisa 2,5 s si hay algo **quieto** en todos los cuadros (un pez que pasa no cuenta) o si cambió la
  luz. «Contar igual» con la luz cambiada estima un fondo nuevo en ese momento (canal vacío). Sin fondo
  guardado, también se estima al comenzar.
- **Calibrar** (tutorial): 1) **Luz y cámara**: luz encendida, agua corriendo y nada que tape la
  cámara; una revisión automática del brillo dice «Imagen correcta», «Muy oscura» (no deja continuar:
  sin luz el fondo no sirve; con la cámara en automático también cuenta la exposición al límite) o
  «Demasiado clara en partes» (reflejos; deja continuar). Durante este paso la cámara mide **siempre
  en automático** (exposición, ganancia y balance), aunque tuviera valores fijos de una calibración
  anterior: así, volver a calibrar se adapta a la luz de hoy. Al continuar se fijan y se guardan
  esos valores; si se cancela el tutorial **antes de terminar el paso 3**, vuelven los de antes. El **enfoque no está en el tutorial**: la cámara mira hacia abajo y el cliente no
  alcanza el lente; lo hace el técnico al instalar (ver «Calibración antes de una prueba real»). 2) **Fondo**: canal vacío, unos segundos sin tocar nada; se
  guarda en `~/fishcounter_datos/calibracion/fondo.npy` y se usa en cada conteo. 3) **Zona
  analizada**: se propone la detectada con el fondo («Es correcta» o «Ajustar a mano»). Al terminar
  este paso el **equipo queda calibrado** (luz, fondo y zona guardados): si en el paso 4 no se logra
  aprender los peces (p. ej. hoy pasan pocos) y se cancela, no se pierde nada y «Comenzar conteo»
  ofrece sólo «Aprender ahora». 4) **Aprender
  los peces**: primero se explica con calma qué hacer, y el tiempo empieza al pulsar **«Comenzar a
  aprender»**; luego 1-2 minutos de peces pasando como siempre (solos o en grupo); «Calcular» mide la
  dirección, el avance por cuadro, el tamaño y las vistas por pez (calibración automática, como
  `python -m fishcounter.calibrar`) y los muestra junto a los de antes. «Guardar y usar» guarda lo
  aprendido (ver «Perfiles de pez» abajo) y anota la calibración del equipo en `vivo.json`. Si faltan
  datos lo dice y se puede seguir aprendiendo.
- **Perfiles de pez en la Pi** (`fishcounter/vivo/perfiles.py`):
  - **De fábrica** (trucha, lubina, carpín, juguete): en `perfiles/` del código, sólo lectura. Al
    actualizar el programa se reemplazan sin tocar nada del cliente.
  - **Del cliente**: en `~/fishcounter_datos/perfiles/`. «Aprender los peces» con un perfil de fábrica
    crea uno del cliente con el mismo nombre (código fijo `p001`, `p002`...); con uno del cliente, lo
    **actualiza** y guarda la versión anterior en `perfiles/versiones/`. Ya no se crean `<pez>_auto`.
  - **Equipo y pez por separado**: la calibración del equipo (luz, fondo y zona) es una sola; cada
    perfil guarda cuándo aprendió los peces (`aprendido`). Al elegir otro perfil que no los conoce,
    «Comenzar conteo» ofrece **«Aprender ahora»**, que va directo al paso 4 con el fondo guardado.
  - La **zona analizada** es del equipo: se guarda en `~/fishcounter_datos/perfiles/canal_pi5.json`
    (copia del canal de fábrica) y vale para todos los peces.
  - Pantalla **«Perfiles de pez»** (botón en el inicio, tecla `p`): lista con los del equipo primero
    (y el que está «EN USO») y, debajo, resaltado, **«Crear nuevo perfil de pez»**: pide el nombre
    (p. ej. «Trucha 4-7 cm» y «Trucha 7-10 cm») y recién al guardarlo crea el perfil, a partir de la
    trucha de fábrica y «sin aprender» («Cancelar» no crea nada).
    Con el elegido: **Usar este perfil**, **Aprender los peces** (lo pone en uso y va al paso 4; si el
    equipo no está calibrado, al tutorial completo), **Crear una copia** (igual, con lo aprendido,
    llamada «<nombre> copia»), **Cambiar el nombre** y **Eliminar** (con confirmación; se mueve a
    `perfiles/eliminados/`, el técnico puede recuperarlo). Los de fábrica y el que está en uso no se
    eliminan.
  - Las **versiones anteriores** de cada perfil (una por cada «Aprender los peces») se guardan en
    `perfiles/versiones/` pero no aparecen en la pantalla (para el cliente no era intuitivo): el técnico
    puede recuperar una a mano o con `Almacen.volver_a_version`.
  - **Cambiar el nombre** (sólo los del equipo; también se pide al crear uno): teclado en pantalla
    (letras, ñ, vocales con tilde, números y guion; la primera letra va sola en mayúscula) y nombres
    **sugeridos por talla** («Trucha 4-7 cm», «Trucha 7-10 cm») que todavía no se usen. Máximo 32
    letras y sin repetir otro nombre. Con un teclado físico (o el navegador) también se escribe: Enter
    guarda, Esc cancela. Cambiar el nombre no crea una versión, y volver a una versión no lo deshace.
- **Zona analizada (ROI)**: cuatro márgenes, con − y + o tocando la imagen (se mueve el borde más
  cercano). Se guarda en el canal del equipo (en los datos). El botón **«Detección automática»** busca los bordes del
  canal (paredes, rieles, líneas oscuras) en el fondo y pone ahí los márgenes; no se guarda hasta
  «Aplicar» (en el tutorial, sirve para volver a la zona propuesta). La opción **«Actualizar sola»**
  (sólo en la configuración avanzada, «no» de fábrica) la detecta y aplica **sin preguntar** cada vez
  que se estima un fondo fuera del tutorial (p. ej. «Contar igual» con otra luz); en «no», la zona sólo
  cambia al confirmarla en «Calibrar» o a mano. Ajustarla a mano la pone en «no».
- **Textos para el cliente**: en «Contando» y en el tutorial no hay términos técnicos (tiempo por
  cuadro, cola, confirmados/recuperados, pares, brillo en números, carpeta). Las tarjetas técnicas
  (cámara, proceso, datos) quedan en la configuración avanzada, los ajustes y la zona. «Aprender los
  peces» dice «Faltan peces» con una barra de cuánto lleva, y al terminar «Hacia dónde van los peces:
  correcto», «Tamaño… aprendido», «Velocidad… aprendida»; los números quedan en la nota del perfil.
  En la HDMI de la Pi (táctil) no se muestra la línea de teclas.
- **Durante la calibración** no se muestran las tarjetas técnicas (cámara, proceso, datos) ni el aviso
  «sin calibrar»: la imagen usa ese alto y debajo sólo aparecen los avisos graves (sin imagen, cuadros
  perdidos, disco lleno). La barra dice «calibrando…».
- **Ajustes de cámara y perfil**: exposición, ganancia, balance de blancos, cuadros/s, **sentido de los
  peces** y pez. «Fijar los valores actuales» congela lo que eligió el modo automático. Se guardan en
  `~/.config/fishcounter/vivo.json`. Si después de calibrar cambia la luz (exposición, ganancia,
  balance), los cuadros/s o el sentido, el equipo vuelve a «sin calibrar»: el fondo guardado y el
  movimiento aprendido ya no valen.
- **La geometría es del equipo, no del pez**: con la cámara, cualquier perfil de pez se carga sobre el
  canal de la instalación (`pi5`, 720x1280): el tamaño, la zona analizada y el giro de 90° no cambian al
  elegir otra especie. (Antes, `trucha`, `lubina` y `carassius` traían el canal del dataset, 1280x720:
  la imagen no se giraba y la zona no se podía cambiar.)
- `--comenzar` cuenta desde el arranque, sin inicio ni revisión (lo hace también `--salir-al-terminar`).
- **Datos** en `~/fishcounter_datos/sesiones/AAAA-MM-DD_HH-MM-SS/`: `conteo.csv` (una fila por cada
  cambio del conteo), `sesion.json` (resumen y conteo final) y las grabaciones.
- **Grabar video**: la imagen de la cámara sin dibujos, en MJPEG (calidad 95, ~4-5 GB por hora a
  1280x720 y 30 fps), con un `.json` de los ajustes de cámara. Es para construir el dataset de truchas.
- **Arranque al encender**: una vez, `sudo bash ~/Fish_Counter_opt/tools/instalar_pi.sh` y
  `sudo reboot`. Inicia sesión sola en la consola y abre el contador; «Salir del programa» deja la
  consola y «Apagar» apaga la Pi. Desde la PC:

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
Para el cliente, el botón «Calibrar» del inicio reúne lo esencial (luz, exposición, fondo, zona y
aprender los peces); lo de abajo es la versión detallada para el técnico.

### Nivel 1: cámara y canal

1. **Retroiluminación**: el fondo del canal debe verse blanco y parejo, sin manchas brillantes ni
   sombras. El método busca peces oscuros sobre fondo claro.
2. **Cámara perpendicular** al canal, con el canal llenando la imagen. Ajustar la **zona analizada
   (ROI)** (tecla `r`) para que paredes, rieles y líneas oscuras queden fuera.
3. **Dirección de los peces**: el modelo de movimiento espera que crucen **de izquierda a derecha**.
   En la instalación real los peces **suben** en la cámara: por eso el canal `pi5` es vertical
   (720x1280) y la imagen se **gira 90° a la derecha** antes de contar, siempre (no es un ajuste).
   **La pantalla muestra la imagen sin girar** (horizontal, como la ve la cámara: los peces suben);
   el giro es sólo para el conteo. La zona analizada, las cajas y los toques se traducen solos, y los
   márgenes se llaman como se ven (el «izquierdo» de la pantalla es `roi_y0` del perfil). Las
   grabaciones se siguen guardando giradas (720x1280).
   Si en la instalación los peces **bajan**, poner «Sentido de los peces» en «bajan»: la cámara da
   vuelta la imagen 180° antes del giro. Con un canal horizontal las opciones son «a la derecha» y
   «a la izquierda».
4. **Enfoque (al instalar, lo hace el técnico)**: en Configuración avanzada → «Ajustes de cámara y
   perfil», poner en el agua algo con detalle (una hoja impresa con texto, una red) y girar el anillo
   del lente hasta el máximo de la barra de nitidez (verde). Con el canal vacío la barra no sirve: se
   compara con lo más nítido visto y sale llena aunque esté borroso. Después **fijar el anillo** (su
   tornillo o cinta): la distancia al canal no cambia, así que no hay que volver a enfocar.

### Nivel 2: imagen

5. **Exposición corta**, entre 1000 y 4000 µs, para que un pez nadando no salga movido. (En modo
   automático, en una habitación, eligió 33 000 µs: demasiado.)
6. **Ganancia**: subirla hasta que el canal vacío se vea claro sin quemarse. El algoritmo lleva el
   fondo al nivel 200 y considera pez lo que quede por debajo de 146.
7. **Fijar todo**: «FIJAR LOS VALORES ACTUALES» y luego «APLICAR». El aviso naranja de valores
   automáticos debe desaparecer.
8. **Cuadros por segundo**: en FCDataZJU cada pez aparecía en unos 3 cuadros al cruzar. Si los peces
   son más rápidos, subir a 40-60 cuadros/s.
9. **Fondo**: el paso 2 de «Calibrar», o «Volver a estimar el fondo» en la configuración avanzada,
   sólo con el canal **vacío y con el agua corriendo**.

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
    «Guardar como nuevo pez…» y copiar ese JSON a `~/fishcounter_datos/perfiles/` de la Pi (perfiles
    del cliente; `~/Fish_Counter_opt/perfiles/` es la carpeta de fábrica).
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
