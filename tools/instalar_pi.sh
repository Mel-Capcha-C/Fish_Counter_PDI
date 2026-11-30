#!/bin/bash
# Prepara la Raspberry Pi para que el contador arranque solo al encenderla. Una sola vez:
#
#     sudo bash ~/Fish_Counter_opt/tools/instalar_pi.sh
#     sudo reboot
#
# 1. Inicio de sesión automático en la consola (tty1), sin escritorio.
# 2. Sin apagado de pantalla por inactividad (consoleblank=0).
# 3. En ~/.profile del usuario: al entrar en tty1 (no por SSH) se ejecuta tools/arrancar_vivo.sh.
# Para deshacerlo: borrar el bloque «fishcounter» de ~/.profile y, en raspi-config,
# System Options > Boot / Auto Login > Console (con contraseña).
set -e
if [ "$(id -u)" -ne 0 ]; then
    echo "Ejecutar con sudo: sudo bash $0"; exit 1
fi
USUARIO="${SUDO_USER:-fish}"
CASA="$(getent passwd "$USUARIO" | cut -d: -f6)"
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"

echo "1/3 Inicio automatico en la consola para $USUARIO"
raspi-config nonint do_boot_behaviour B2

echo "2/3 Pantalla siempre encendida"
CMD=/boot/firmware/cmdline.txt
if ! grep -q "consoleblank=" "$CMD"; then
    cp "$CMD" "$CMD.bak"
    sed -i '1 s/$/ consoleblank=0/' "$CMD"
fi

echo "3/3 Arranque del contador en ~/.profile"
PERFIL="$CASA/.profile"
sed -i '/# >>> fishcounter >>>/,/# <<< fishcounter <<</d' "$PERFIL"
cat >> "$PERFIL" <<EOF
# >>> fishcounter >>>
# Conteo en vivo al encender (sólo en la pantalla de la Pi, no por SSH). Ver $RAIZ/tools/instalar_pi.sh
if [ "\$(tty)" = "/dev/tty1" ] && [ -z "\$SSH_CONNECTION" ]; then
    $RAIZ/tools/arrancar_vivo.sh
fi
# <<< fishcounter <<<
EOF
chown "$USUARIO:$USUARIO" "$PERFIL"
chmod +x "$RAIZ/tools/arrancar_vivo.sh"
echo "Listo. Reiniciar con: sudo reboot"
