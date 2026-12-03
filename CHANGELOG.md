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
- El giro también en la PC: `LectorVideo(ruta, giro)` gira cada cuadro al leerlo, y la línea de comandos
  (`--giro auto|0|90|270`) y la interfaz de la PC giran solas un video horizontal cuando el perfil es
  vertical (`core.video.giro_para`). La interfaz lo indica junto al nombre del video. Antes la PC contaba
  las grabaciones de la cámara sin girar (los peces subían y el tracking los perdía) o las bloqueaba.
- `python -m fishcounter.calibrar`: aprende de grabaciones (sin etiquetas) el movimiento y la talla de los
  peces (`c0`…`c4`, `sx`, `sx2`, `rho`, `my`, `sy`, `sy2`, `rhoy`, `slw`, `slh`, `pob_*`) con
  `core/calibracion.py`, y escribe un perfil nuevo en estado «parcial». Si faltan peces aislados (150
  pares, 40 ternas) lo dice y no guarda; un valor fuera del rango del perfil se lleva al límite y se avisa.
- Calibración **automática** (`core/autocalibracion.py`, método por defecto de `calibrar`): no hacen falta
  peces aislados. La dirección y la velocidad típicas salen de votar los desplazamientos entre cuadros
  seguidos; con esa predicción cada pez se empareja con el del cuadro siguiente (asignación húngara,
  descartando los casos dudosos) y se ajusta con la misma función `ajustar`, dos vueltas más con la
  predicción ya ajustada. También mide `vistas_por_pez`. Avisa si los peces no van de izquierda a derecha.
  El método anterior queda como `--metodo aislados`. Si los peces sólo recorrieron parte del canal y la
  parábola del salto se vuelve absurda fuera de esa zona (negativa: el tracking fallaba), se usa un salto
  constante. En FCDataZJU cuenta igual que la calibración a mano: lubina −1,21 % calibrada con un solo
  video de 22 s (a mano, −1,27 %); carassius +0,40 % (a mano, +0,41 %).
- En la Pi, «Aprender los peces (calibrar)» (tecla `p`, `vivo/aprender.py`): calibración automática en
  vivo con las detecciones que el conteo ya hace (sin costo extra), cálculo en otro hilo, resultado en
  palabras (dirección, avance, tamaño, vistas por pez; antes y ahora) y «Guardar y usar» como perfil
  nuevo. Los cuadros perdidos cortan la secuencia.
- Interfaz de la Pi pensada para el cliente:
  - **Inicio sin video**: estado del equipo («Listo para contar», «Falta calibrar», «Sin imagen»),
    perfil, última calibración y último conteo; botones «Comenzar conteo», «Calibrar», «Configuración
    avanzada» y «Apagar». Ya no se cuenta desde el arranque (`--comenzar` lo hace, para pruebas).
  - **Contando**: sólo «Grabar video», «Resetear conteo» (antes «Nueva sesión», ahora pide confirmar) y
    «Detener conteo», que vuelve al inicio con el total.
  - **Tutorial «Calibrar»** en 4 pasos: imagen (enfoque; la exposición automática se fija sola), fondo
    del canal vacío, zona analizada (la detectada se propone; «Ajustar a mano») y aprender los peces.
    Al terminar guarda el fondo (`<datos>/calibracion/fondo.npy`), el perfil aprendido y la fecha
    (`calibracion` en `vivo.json`).
  - **Revisión del canal** al comenzar (`vivo/revision.py`, 2,5 s con el fondo guardado): avisa de un
    objeto quieto (oscuro en todos los cuadros; un pez que pasa no) marcado en rojo, o de un cambio de
    luz de más del 15 %. «Contar igual» no bloquea; con otra luz estima un fondo nuevo.
  - La primera vez (equipo sin calibrar para el perfil en uso) «Comenzar conteo» sugiere calibrar.
  - **Configuración avanzada**: ajustes de cámara y perfil, ROI, volver a estimar el fondo, salir.
  - El indicador de la barra dice si el equipo está calibrado (antes, el estado técnico del perfil).
  - ROI: la opción de detectarla sola con cada fondo pasa a llamarse «Actualizar sola», está **en «no»
    de fábrica** y sólo aparece en la configuración avanzada (no en «Ajustar a mano» del tutorial, que
    ya detecta la zona y la muestra para confirmarla): la zona nunca cambia sin que alguien la vea. El
    botón «Detectar ahora con el fondo» pasa a llamarse «Detección automática».
  - «Aprender los peces» (paso 4): primero una pantalla de instrucciones para quien empieza (qué va a
    pasar y cómo hacerlo, en 5 pasos) y el botón **«Comenzar a aprender»**; antes no se junta nada ni
    corre el tiempo (antes empezaba al entrar, mientras se leía). Durante el paso, mensajes según el
    momento («Aprendiendo…», «Todavía no se ve ningún pez», «¡Terminado!»).
  - Paso 1 del tutorial: «Luz y cámara» en lugar de «Imagen». Sin enfoque (la cámara mira hacia abajo y
    el cliente no alcanza el lente; queda en los ajustes de cámara para el técnico, al instalar; la
    barra de nitidez con el canal vacío salía llena aunque estuviera borroso). En su lugar, revisión
    automática del brillo (`revision.evaluar_brillo`): «Imagen correcta», «Muy oscura» (no deja
    continuar; en automático, también con la exposición al límite) o «Demasiado clara en partes».
  - Durante la calibración: sin las tarjetas técnicas (cámara, proceso, datos), la imagen más alta,
    sólo los avisos graves (no «sin calibrar» ni «exposición automática») y «calibrando…» en la barra.
- `python -m fishcounter.validar`: compara el conteo de uno o varios perfiles con conteos a mano de una
  tabla CSV o Excel (sin librerías extra) y da el error por video y total.
- `perfil.guardar_como` acepta estado y nota; `perfil.canal_de`.
- Ajustes de cámara: «Voltear imagen» y «Girar imagen» se reemplazan por **«Sentido de los peces»**
  («suben»/«bajan» con el canal vertical; «a la derecha»/«a la izquierda» con uno horizontal). El giro
  de 90° lo decide el canal y no es un ajuste; «al revés» da vuelta la imagen 180° en la cámara
  (`--hflip --vflip`). Un `vivo.json` anterior se traduce solo (girar 270° = «bajan»).
- La calibración guarda los ajustes de cámara que importan (`AjustesCamara.huella`: exposición,
  ganancia, balance, cuadros/s y sentido); si cambian después, el equipo vuelve a «sin calibrar».
- `perfil.cargar(..., canal=)`, `perfil.guardar_roi(..., canal=)` y `Perfil.canal`.
- **Perfiles de pez en la Pi** (`vivo/perfiles.py`, `Almacen`): los de fábrica quedan en `perfiles/`
  del código (sólo lectura) y los del cliente en `~/fishcounter_datos/perfiles/`, para que actualizar
  el programa no los borre. «Aprender los peces» ya no crea `<pez>_auto`, `_auto2`...: con un perfil de
  fábrica crea uno del cliente (`p001`, mismo nombre); con uno del cliente lo actualiza y guarda la
  versión anterior en `versiones/`. La zona analizada se guarda en una copia del canal en los datos.
- Calibración del **equipo** (luz, fondo, zona: `vivo.json` → `equipo`) separada de la del **pez**
  (`aprendido` en cada perfil). Otro perfil sin aprender: «Comenzar conteo» ofrece «Aprender ahora»,
  directo al paso 4 con el fondo guardado. El inicio dice «Falta aprender los peces» y la fecha en que
  aprendió el perfil. Un `vivo.json` con `calibracion` se lee como calibración del equipo.
- `perfil.armar`, `perfil.valores_de_pez` y `Perfil.aprendido`; `Aprendizaje.nota()`.
- Pantalla **«Perfiles de pez»** en la Pi (inicio → «Perfiles de pez», tecla `p`): «Crear nuevo
  perfil de pez» (resaltado, bajo la lista; parte de la trucha de fábrica), usar, aprender los peces,
  crear una copia («<nombre> copia», con lo aprendido) y eliminar a una papelera
  (`perfiles/eliminados/`), con confirmación. Los de fábrica y el que está en uso no se eliminan.
  `Almacen.nuevo`, `copiar`, `eliminar`, `volver_a_version` (este último sólo para el técnico: no está
  en la pantalla); dos versiones en el mismo segundo ya no se pisan.
- **Cambiar el nombre** de un perfil del equipo con un **teclado en pantalla** (vista `renombrar`),
  con nombres sugeridos por talla («<pez> 4-7 cm», «<pez> 7-10 cm»); al crear un perfil se pide el
  nombre enseguida. `Almacen.renombrar`, `problema_nombre`, `sugerencias`. Volver a una versión ya no
  deshace el nombre. En la página web, Enter y Retroceso también llegan al contador.
- Paso 1 de «Calibrar»: la cámara pasa a automático para medir la luz actual aunque tuviera valores
  fijos (antes, con valores de una calibración anterior, el paso no los volvía a medir y otra luz daba
  una imagen muy oscura o muy clara). «Continuar» fija y guarda los nuevos; cancelar el tutorial
  devuelve los anteriores.
- La pantalla de la Pi muestra la cámara **sin girar** (horizontal: los peces suben, como en el canal);
  el conteo sigue usando la imagen girada 90° (los peces de izquierda a derecha). La imagen se achica y
  después se gira de vuelta; la ROI, las cajas, los objetos quietos y los toques se traducen
  (`pantalla.margenes_vista`), y los márgenes se nombran como se ven. Con la imagen horizontal, el
  video llena el ancho de su zona (antes quedaba angosto, con franjas negras).
  Lo que la imagen no cubre (p. ej. bajo la imagen en el tutorial) lleva el color de la interfaz, no negro.
- Tarjeta «Proceso»: en la configuración avanzada no hay conteo, así que no muestra tiempo por cuadro
  ni cola (salían una raya y ceros). Mientras se estima el fondo dice «estimando fondo».
- **Textos sin términos técnicos** para el cliente (02/12):
  - «Contando»: debajo del video sólo perfil de pez, grabación y espacio libre; se quitaron cámara,
    proceso (tiempo por cuadro, cola, perdidos) y carpeta, y los recuadros «Confirmados / Recuperados /
    Por decidir». El total dice «desde las HH:MM · lleva H:MM:SS». «Resetear conteo» → «Poner en cero».
  - «Aprender los peces»: errores con título («Faltan peces», «Los peces van al revés», «No se pudo
    calcular») y qué hacer; con pocos peces, una barra de cuánto lleva (`DatosInsuficientes` trae ahora
    `pares` y `ternas`). El resultado dice «Hacia dónde van los peces: correcto», «Tamaño de los peces:
    aprendido», «Velocidad al pasar: aprendida»; los números (px, pares, ternas, vistas) pasan a
    `Aprendizaje.detalle` y a la nota del perfil. Se quitaron «Cuadros» y «Peces vistos».
  - Tutorial: sin el número de brillo; «Mirando el canal vacío… no toque nada»; zona «encontrada
    automáticamente». Mensajes de inicio, fin y puesta en cero en lenguaje simple («Conteo terminado:
    N peces (de 10:15 a 10:40). Quedó guardado.»).
  - En la HDMI de la Pi (táctil, `linuxfb`) no se muestra la línea «Teclas: …».
  - El tiempo por cuadro y la cola ya no aparecen en ninguna pantalla: se miden con
    `fishcounter.bench`. Los confirmados/recuperados y los cuadros perdidos siguen en `sesion.json`.
### Corregido
- Recorrido de la interfaz como lo haría un piscicultor (02/12), cinco errores:
  - «Calibrar» era todo o nada: si en el paso 4 no se lograba aprender los peces (pocos peces) y se
    cancelaba, se perdían la luz, el fondo y la zona y el equipo seguía «nunca calibrado». Ahora el
    equipo queda calibrado al terminar el paso 3.
  - «Detener conteo» no pedía confirmación (un toque sin querer terminaba el conteo): ahora pregunta
    «¿Detener el conteo? Van N peces», con «Sí, detener» / «Seguir contando».
  - Los avisos con dos opciones propias («Calibrar ahora» / «Contar igual», «Aprender ahora» / «Contar
    igual») no tenían cómo volver en la pantalla táctil: ahora tienen «Volver».
  - «Crear nuevo perfil de pez» creaba el perfil antes de pedir el nombre, y no había cómo arrepentirse:
    ahora se crea al guardar el nombre; «Cancelar» no crea nada.
  - La configuración avanzada (con «Salir del programa», que deja la pantalla negra) no tenía PIN:
    ahora se entra con un PIN en un teclado numérico (`2468` de fábrica, `"pin"` en `vivo.json`).
- En la Pi, la geometría dependía del perfil de pez: `trucha` (el de fábrica), `lubina` y `carassius`
  traían el canal del dataset (1280x720), así que la imagen no se giraba, «Girar imagen» no hacía nada
  y la zona analizada no se podía cambiar (ni en el tutorial). Con la cámara, todo pez se carga ahora
  sobre el canal de la instalación (`pi5`); con un video, sobre el suyo, como antes.
- El `.json` de las grabaciones y `sesion.json` guardaban el giro pedido y no el aplicado: ahora
  guardan `canal`, `giro_aplicado` y `sentido`.
- Píxeles que parpadeaban en la pantalla de la Pi: las cajas de detección y la ROI pegadas al borde de
  la imagen, y la línea de la barra superior, se salían 1-3 px de su zona; como cada zona se redibuja a
  su ritmo, esos píxeles alternaban entre dos colores. Cada zona se dibuja ahora sin tocar nada fuera de
  ella, y los avisos largos se recortan con «…».
- Dos sesiones empezadas en el mismo segundo (p. ej. resetear dos veces seguidas) usaban la misma
  carpeta y la segunda borraba el `conteo.csv` de la primera; ahora la segunda lleva `_2`.
### Formato de perfiles
- Esquema 2: los canales tienen `roi_der` y `roi_inf`. Un canal del esquema 1 se lee con ambos en 0.
  Por la regla de versiones, cambiar el formato de los perfiles es versión MAYOR al publicar.
### Comprobado
- Con márgenes 0 el recorte es el mismo de antes: los conteos de `Regresion` no cambian (m4 198, m8 495,
  m21 986) y `test_optimizacion` sigue igual.

## 1.3.0 - 2026-11-30
### Añadido
- `fishcounter/vivo/`: conteo en vivo a pantalla completa en la HDMI de la Raspberry Pi (OpenCV con Qt
  «linuxfb», sin escritorio), con botones para ratón o pantalla táctil, teclas y la misma pantalla en
  una página web. Reemplaza el `vivo.py` mínimo que sólo estaba en la Pi.
- Grabación de la cámara para el dataset (MJPEG, sin perder cuadros aunque el conteo se atrase).
- Registro por sesión: `conteo.csv` con cada cambio del conteo y `sesion.json` con el resumen.
- El conteo corre en su propio hilo y la pantalla en el principal: el video no se detiene mientras se
  cuenta un cuadro difícil, y el conteo no espera al dibujo. Mismo conteo que sin hilos.
- Pantalla con los colores de la interfaz de la PC y letras FreeType (DejaVu Sans) con tildes; se
  redibuja por zonas (~2-3 ms por vez en la Pi) y muestra cuántas veces por segundo se redibuja.
- Ajustes de cámara (exposición, ganancia, balance, cuadros/s, volteo), «fijar los valores actuales»
  y ayuda de enfoque; perfil de pez. Se guardan para el siguiente arranque.
- `tools/instalar_pi.sh` y `tools/arrancar_vivo.sh`: arranque automático al encender y botón de apagar.
### Sin cambios
- El algoritmo y el conteo de videos son idénticos a 1.2.0. En vivo, el fondo sale de los primeros
  segundos y no de todo el video, así que el conteo puede diferir del de `fishcounter.cli`.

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
