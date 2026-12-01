#!/bin/bash
# Arranca el conteo en vivo en la pantalla HDMI. Lo llama ~/.profile al iniciar sesión en tty1
# (arranque automático, ver tools/instalar_pi.sh). Se puede ejecutar a mano desde la consola de la Pi.
#
# Códigos de salida de fishcounter.vivo:  0 = SALIR (queda la consola)   3 = APAGAR   otro = error
cd "$(dirname "$0")/.." || exit 1
while true; do
    python3 -m fishcounter.vivo "$@"
    codigo=$?
    [ "$codigo" -eq 0 ] && exit 0
    [ "$codigo" -eq 3 ] && exit 0                  # el sistema ya se está apagando
    echo "El contador se cerro con un error (codigo $codigo). Se reinicia en 5 s; Ctrl+C para cancelar."
    sleep 5 || exit 1
done
