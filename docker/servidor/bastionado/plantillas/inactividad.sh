# shellcheck shell=sh
# Una sesión de shell sin usar 15 minutos se cierra sola (lo pone aplica_bastionado.sh). Solo cuenta el tiempo en el
# indicador: una orden larga (una copia, una actualización) no se corta.
TMOUT=900
readonly TMOUT
export TMOUT
