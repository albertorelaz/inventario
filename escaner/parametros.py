"""
Los plazos del escáner, de Ajustes: los días de «IP reciente» (● en la actividad), los de «candidata a liberar» (○, y
cuándo pasa una IP Asignada que no responde a «Candidata a liberar») y los minutos entre pasadas del escáner, con los
umbrales que salen de ellos. Esos umbrales se pensaron para pasadas de 5 minutos y se cuentan en pasadas, así que
siguen valiendo si las pasadas se espacian:

- el escáner «no ha pasado» (página del escáner) a las 3 pasadas sin pasar (15 minutos),
- lo que responde «ahora» (IPs vistas, lo que está en uso en un rango DHCP): las 3 últimas pasadas (15 minutos),
- la General de un segmento dice que el escáner va retrasado a las 4 pasadas (20 minutos),
- más de 4 pasadas sin verse abre otro periodo en el histórico de respuestas (20 minutos),
- dos MACs a la vez durante 2 pasadas (3 respuestas seguidas, 10 minutos) es un conflicto de IP real,
- el escaneo de puertos «toca» con una pasada de margen (5 minutos; media hora como mucho) para no esperar a la hora
  siguiente.

Lo que no depende de cada cuánto pasa (un corte de más de un día, «equipo fijo» tras 24 horas, no repetir un aviso en
7 días...) se queda donde está.

Todo se lee desde aquí: el campo de Ajustes o, si su valor no vale (vacío, cero o negativo), el de siempre. _lee usa
getattr porque también recibe objetos con solo algunos plazos (los de las pruebas, que se los pasan a las funciones).
Se lee una vez por petición (nucleo.ajustes.leidos) y una vez por pasada (la pasada guarda sus Plazos al empezar);
fuera de una petición, cada llamada suelta los vuelve a leer.
"""
from datetime import timedelta

# los de siempre (y los que trae Ajustes)
DIAS_IP_RECIENTE = 7
DIAS_CANDIDATA = 45
MINUTOS_ESCANER = 5
MINUTOS_SNMP = 60
HORAS_APAGADA = 24


def _ajustes():
    """Los Ajustes (Ajustes.actuales(), una vez por petición)."""
    from nucleo.ajustes import leidos
    return leidos()


def _lee(campo, defecto, ajustes=None):
    """Un número entero de Ajustes, de 1 en adelante; el de siempre si no está o no vale."""
    valor = getattr(_ajustes() if ajustes is None else ajustes, campo, defecto)
    return valor if isinstance(valor, int) and not isinstance(valor, bool) and valor >= 1 else defecto


def dias_ip_reciente(ajustes=None):
    """Una IP que ha respondido en estos días está «reciente» (●)."""
    return _lee('dias_ip_reciente', DIAS_IP_RECIENTE, ajustes)


def dias_candidata(ajustes=None):
    """Una IP Asignada que lleva estos días sin responder (con el escáner viendo su segmento) pasa a «Candidata a
    liberar»; con más, su actividad es ○."""
    return _lee('dias_candidata', DIAS_CANDIDATA, ajustes)


def minutos_escaner(ajustes=None):
    """Cada cuántos minutos pasa el escáner."""
    return _lee('minutos_escaner', MINUTOS_ESCANER, ajustes)


def minutos_snmp(ajustes=None):
    """Cada cuántos minutos se leen por SNMP los equipos con perfil de acceso (escaner/snmp/ronda.py)."""
    return _lee('minutos_snmp', MINUTOS_SNMP, ajustes)


def horas_apagada(ajustes=None):
    """Una máquina que lleva estas horas sin verse pasa a Apagada, y vuelve a Activa cuando se la ve (escaner/vivas.py)."""
    return _lee('horas_apagada', HORAS_APAGADA, ajustes)


def dias(n):
    """«1 día», «7 días»."""
    return f'{n} día{"" if n == 1 else "s"}'


def minutos(n):
    """«1 minuto», «15 minutos»."""
    return f'{n} minuto{"" if n == 1 else "s"}'


class Plazos:
    """Los valores de Ajustes y los umbrales que salen de ellos, leídos de una vez (en una pasada del escáner o
    en una página)."""

    def __init__(self, ajustes=None):
        ajustes = _ajustes() if ajustes is None else ajustes
        self.dias_ip_reciente = dias_ip_reciente(ajustes)
        self.dias_candidata = dias_candidata(ajustes)
        self.minutos_escaner = minutos_escaner(ajustes)
        self.horas_apagada = horas_apagada(ajustes)
        self.apagada = timedelta(hours=self.horas_apagada)    # sin verse tanto, una máquina pasa a Apagada
        self.reciente = timedelta(days=self.dias_ip_reciente)
        self.candidata = timedelta(days=self.dias_candidata)
        self.pasada = timedelta(minutes=self.minutos_escaner)
        self.parado = 3 * self.pasada           # el escáner no ha pasado
        self.vivas = 3 * self.pasada            # lo que responde ahora
        self.retrasado = 4 * self.pasada        # la General de un segmento: el escáner va retrasado
        self.hueco = 4 * self.pasada            # más tiempo sin verse = otro periodo en el histórico
        self.simultaneo = 2 * self.pasada       # dos MACs a la vez tanto tiempo = conflicto real
        # el escaneo de puertos toca un poco antes de su hora; se mira cada hora, así que con más de media hora de
        # margen escanearía una hora antes
        self.margen_puertos = min(self.pasada, timedelta(minutes=30))

    # los textos de las páginas («los últimos 15 minutos»)
    @property
    def texto_reciente(self):
        return dias(self.dias_ip_reciente)

    @property
    def texto_candidata(self):
        return dias(self.dias_candidata)

    @property
    def texto_pasada(self):
        return minutos(self.minutos_escaner)

    @property
    def texto_parado(self):
        return minutos(int(self.parado / timedelta(minutes=1)))

    @property
    def texto_retrasado(self):
        return minutos(int(self.retrasado / timedelta(minutes=1)))

    @property
    def texto_simultaneo(self):
        return minutos(int(self.simultaneo / timedelta(minutes=1)))
