# Contexto del proyecto para Claude

Contador de peces (objetivo final: **truchas**) para un canal retroiluminado, con procesamiento digital
de imágenes clásico. Instalación, estructura, técnicas y benchmarks: ver `README.md` y `CHANGELOG.md`.
Este archivo guarda lo que NO está en el código: reglas, decisiones, estado y próximos pasos.

## Cómo trabajar con el usuario

- Estudiante de procesamiento digital de imágenes. Escribe en español o inglés: responder en el idioma
  de su último mensaje. El código, los comentarios y la documentación del repositorio van en español.
- Prefiere explicaciones simples, para no especialistas, con tablas cuando ayudan.
- Cuando pide explicar un resultado, explicarlo con lo que ya se sabe; no lanzar análisis o simulaciones
  nuevas sin que lo pida.
- Commits sólo cuando lo pide. Nunca `push --force`. El push lo hace el usuario en su propia terminal
  (el acceso SSH a GitHub puede no estar disponible para Claude).
- No escribir contraseñas por el usuario: para la Raspberry Pi se usa una llave SSH que él instala.
- Si no entiende una explicación técnica, usar una analogía cotidiana (p. ej. «un trabajador que cuenta
  y otro que pinta la pantalla») en lugar de repetir los términos.
- Ve la pantalla HDMI de la Pi con una capturadora de video. **Antes de lanzar el contador en la Pi,
  comprobar si ya hay uno corriendo** (`pgrep -fa fishcounter.vivo`): dos copias dibujan a la vez en la
  misma pantalla y sólo una puede usar la cámara. No cerrar la copia del usuario.

## Reglas del proyecto

1. **Sin inteligencia artificial**: nada de CNN, YOLO ni aprendizaje profundo. Sólo técnicas clásicas
   (umbralización, morfología, distancia, tracking, etc.). Se evaluó una CNN + tracking y se descartó
   ("Solución A" = sin CNN).
2. **Una optimización debe dar resultados idénticos**: mismas detecciones, identidades y conteos que
   `algoritmo-v1`, comprobado en los 52 videos. Si un conteo de `Regresion` (`tests/test_nucleo.py`)
   cambia, es un cambio de algoritmo y debe justificarse en `CHANGELOG.md` (versión MAYOR).
3. **El algoritmo está congelado** hasta tener un dataset de truchas: sin recalibrar ni cambiar lógica
   sólo para mejorar FCDataZJU (sus 52 videos ya se usaron para desarrollar; sería sobreajuste).
4. El núcleo (`fishcounter/core/`) no depende de Qt, para que corra en la Raspberry Pi.
5. No subir a GitHub el dataset, PDFs, Excel, CSV ni imágenes (licencias; ver `.gitignore`).

## Historia (por qué el código es así)

- `trout_counter/` + `main.py`: primer prototipo (flujo de área, pensado para Raspberry Pi Zero 2 W).
  Falló en FCDataZJU y se descartó. Su separación con `cv2.watershed` tiene un defecto conocido (asigna
  sólo ~22 % del área); se documentó y NO se corrigió.
- `conteo_v3/`: rediseño desde cero sobre el dataset. Investigación y evaluación con etiquetas, incluido un
  flujo de costo mínimo para el tracking que no mejoró y se dejó como experimento.
- La recuperación de trayectorias ocluidas ("T15", `core/oclusiones.py`) se mantuvo, ya corregida
  (vistas cortadas por el borde, predicción AR(1) a 2 pasos).
- `fishcounter/` 1.0.0: núcleo + interfaz PySide6, idéntico a `conteo_v3`. 1.1.0: benchmark.
  1.2.0: optimización (la mitad de tiempo, resultados idénticos). 1.3.0: conteo en vivo en la Pi
  (`fishcounter/vivo/`), que reemplaza un `vivo.py` mínimo hecho en otra sesión (copia en
  `~/vivo_anterior.py` de la Pi). El usuario preguntó si volver a él: no, sólo parecía más fluido
  porque enviaba una imagen 3 veces más chica a 15 fps; se logra lo mismo con la pantalla a 1280x720.

## Versiones y ramas

| Referencia | Qué es |
|---|---|
| `algoritmo-v1` (= `v1.1.0`) | Algoritmo original. **Punto de retorno; no se mueve** |
| `v1.2.0` | Optimizado: cimas por niveles relevantes, reparto por píxeles pendientes, estáticos bajo demanda, campo plano por bloques |
| `v1.3.0` = `main` | + conteo en vivo en la Raspberry Pi y guía de calibración en el README (el algoritmo es el de 1.2.0) |
| rama `optimizacion` | Ya fusionada en `main` |

Publicar una versión: pruebas en verde, `__version__` en `fishcounter/__init__.py`, `CHANGELOG.md`,
`git tag -a vX.Y.Z`.

## Entorno

- PC (Windows): Python 3.13, entorno `fcounter/` (no está en git; recrearlo con `requirements.txt`).
- Dataset FCDataZJU (no está en git) en `21601548/FCDataZJU/` con `MicropterusSalmoides/` (lubina, 26
  videos) y `CarassiusAuratus/` (carpín, 26 videos). Sin él, las pruebas de regresión se omiten.
- Pruebas: `fcounter\Scripts\python -m unittest tests.test_nucleo tests.test_optimizacion tests.test_interfaz tests.test_vivo`
  (41 pruebas; `test_pipeline.py` es del prototipo viejo). En consola sin pantalla usar
  `QT_QPA_PLATFORM=offscreen`. El aviso "moov atom not found" de una prueba es esperado.
- Interfaz: `fcounter\Scripts\python -m fishcounter [video]`.
- Raspberry Pi 5 (8 GB, ventilador): `fish@192.168.18.20`, Python 3.13.5, OpenCV 4.10 del sistema.
  `~/Fish_Counter_PDI` tiene el código original y los videos m4, m8, m21, m26; `~/Fish_Counter_opt` el
  optimizado (con enlace a esos videos). La llave SSH es propia de cada PC: desde otra PC hay que crear
  e instalar una nueva. El código se copia a la Pi con scp (no hay git allí).
- Benchmark: `python3 -m fishcounter.bench video.mp4 --fps 30 --hilos 4 --json salida.json`.
- Conteo en vivo (`fishcounter/vivo/`, 1.3.0). Cómo probarlo y calibrar: README («Conteo en vivo» y
  «Calibración antes de una prueba real»).
  - Hardware: cámara HQ IMX477 por CSI (`dtoverlay=imx477,cam0`), monitor HDMI (admite 1920x1080 y
    1280x720), Pi OS Lite (Debian 13, sin escritorio). `fish` no tiene sudo sin contraseña: los
    comandos con sudo (`tools/instalar_pi.sh`, cambiar la resolución) los corre el usuario con `ssh -t`.
  - La ventana es de OpenCV con Qt «linuxfb» (dibuja directo en la HDMI). Desde SSH no toma el teclado
    («Failed to open tty»); para probar a distancia: `--salida ambas` y `http://192.168.18.20:8000`
    (mismos botones; se pueden pulsar con `curl -X POST "http://localhost:8000/tecla?k=q"` y luego `k=s`).
  - Hilos: cámara → cola → hilo del conteo (en orden, sin saltar cuadros) → «instantánea» → hilo
    principal (dibujo y botones). Las acciones toman el mismo cerrojo que el conteo de un cuadro.
    `tests/test_vivo.py` exige el mismo conteo que el `Contador` directo; m4 = 198 y m21 = 973 (PC) /
    974 (Pi) con y sin hilos.
  - Texto con `cv2.freetype` (DejaVu Sans) si existe (OpenCV de la Pi); si no (opencv-python de la PC),
    Hershey sin tildes. Cada texto se renderiza una vez y se pega; la pantalla se redibuja por zonas.
    Costos en la Pi: dibujar 2-3 ms, enviar a la HDMI ~9,5 ms a 1920x1080 (a 1280x720, estimado ~4 ms).
  - Al cerrar (Salir, Ctrl+C, SIGHUP o SIGTERM) guarda la sesión y pone la pantalla en negro: sin
    escritorio, la última imagen quedaría en la HDMI.
  - Estado al 30/11/2026: `tools/instalar_pi.sh` (arranque automático) y el cambio a 1280x720 **no se
    habían ejecutado**; no se probó con ratón, teclado o pantalla táctil conectados a la Pi.
- La Pi 5 se calentó hasta 84-88 °C y se limitó a 1,5-1,6 GHz (`vcgencmd get_throttled` = 0xe0006) el
  30/11/2026; no se detecta ventilador por software. Revisar la refrigeración antes de medir tiempos.
- Artículo (IEEE conference) en Overleaf: clon git en `683b27dcf5a1ecfae7438051/` (repositorio aparte,
  ignorado por este; el push lo hace el usuario con su token). Papers de referencia en `Paper/`
  (`Review`, `State of Art`; `Descartado` no se usa; los PDF no se suben). La Introducción y sus 11
  referencias están escritas; al citar, los apellidos correctos son Yuan (archivo «Hang»), Abe («Koji»),
  Maeda («Vinicius») y Albuquerque. Falta un dato con fuente sobre la producción de truchas en el Perú.

## Resultados que importan

- Error medio de conteo en FCDataZJU: 0,7–1,3 % según el grupo (no es validación independiente).
- m4 cuenta 198 de 200: peces que nunca se separan de un grupo durante todo su paso.
- m8 cuenta 495 en la PC y 494 en la Pi (decodificación y versión de OpenCV distintas; igual antes y
  después de optimizar).
- Pi 5, 1.2.0: 9,4 ms por cuadro de media (antes 19,4), p95 28,5, máx. 108. Cuadros con 10 o más peces:
  28–35 ms. Con una cola pequeña aguanta 30–40 fps; 60 fps necesita ~60 cuadros de cola en videos
  densos; 90 fps no.
- Descartado al optimizar: analizar manchas en paralelo (~3 %), campo plano con 4 hilos (la memoria de la
  Pi es el límite).

## Límites conocidos

- Sólo 1280x720 (el conteo se bloquea con otra resolución; además `core/tracking.py` y
  `core/calibracion.py` tienen constantes para 1280x720).
- El modelo de movimiento supone peces que cruzan **de izquierda a derecha** en ~3 cuadros (FCDataZJU).
  Con otro canal hay que recalibrarlo (`core/calibracion.py`, ≥150 pares y 40 ternas de peces aislados).
- Con un video, el fondo se estima con todo el video; en vivo, con los primeros segundos (canal vacío),
  por eso el conteo en vivo puede diferir un poco del de `fishcounter.cli`.
- No se ha medido la captura de cámara; los fps reales de FCDataZJU no se confirmaron (30 en el archivo,
  posiblemente 10).
- El perfil de trucha (`perfiles/pez_trucha.json`) no está calibrado; el de carpín está calibrado sólo en parte.
- La memoria crece lentamente en ejecuciones largas (trayectorias antiguas no se liberan).

## Próximos pasos (en este orden)

1. **Refrigeración de la Pi** (lo hace el usuario) y, si el video sigue lento, pantalla a 1280x720
   (comando en el README).
2. **Prueba con cámara en vivo en la Pi 5** con el canal real retroiluminado, siguiendo los niveles 1 y 2
   de la guía de calibración del README, con ratón/teclado o pantalla táctil conectados.
3. **Comandos que faltan para calibrar** (ofrecidos, no hechos): uno que aprenda el modelo de
   movimiento de las grabaciones y escriba un perfil nuevo, y otro que compare los conteos con los
   conteos a mano y calcule el error.
4. **Dataset de truchas y calibración** (nivel 3 de la guía): grabar con los ajustes definitivos,
   contar a mano cada lote, separar videos sólo para prueba.
5. Pendiente en vivo: fondo actualizado en el tiempo; liberar trayectorias viejas (la memoria crece en
   sesiones largas: usar «Nueva sesión»).
6. **Artículo**: siguientes secciones (Metodología, Resultados) cuando haya resultados con truchas.
7. **Interfaz v2** de la PC: lista de eventos, gráfico, diagnóstico, exportar y asistente de
   recalibración.
