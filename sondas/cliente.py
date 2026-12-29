"""
La sonda habla con el servidor central (sondas/api.py): siempre ella, por HTTPS y con su token. El certificado del
central se comprueba antes de mandar nada (escaner/api_https.py): por su huella SHA-256 (INVENTARIO_SONDA_HUELLA; la
confianza es la huella, como con la clave de un servidor SSH) o, sin ella, con la cadena y el nombre contra la autoridad
de INVENTARIO_SONDA_CA (un fichero PEM: la de la organización). Una de las dos tiene que estar: nunca sin comprobar, ni
solo con las autoridades públicas de la imagen.

Lo que dice cada respuesta: 200/202, bien; 401, el token no vale o la sonda está revocada (NoAutorizada); 429 y 503,
que espere (Espera); lo demás, ErrorCentral con su texto. Los errores no llevan el token ni lo que se manda.
"""
import os
from urllib.parse import urlsplit

from escaner import api_https

from . import esquema

RUTA_CONFIGURACION = '/sondas/api/configuracion/'
RUTA_INFORME = '/sondas/api/informe/'
ESPERA = 60.0               # segundos por intento (un informe grande, por una línea lenta)


class ErrorCentral(Exception):
    """El central no contesta lo que se esperaba (el texto dice qué)."""


class NoAutorizada(ErrorCentral):
    """El token no vale o la sonda está revocada (401)."""


class Espera(ErrorCentral):
    """El central pide que espere (429, 503): segundos, los que dice (o 60)."""

    def __init__(self, texto, segundos=60):
        super().__init__(texto)
        self.segundos = segundos


def version():
    """Lo que dice la sonda de sí misma: el id de su imagen o, sin él, su nombre (los de su .env)."""
    return (os.environ.get('INVENTARIO_IMAGEN_ID', '').strip() or os.environ.get('INVENTARIO_IMAGEN', '').strip()
            or 'sin imagen')[:esquema.LARGO_VERSION]


def destino_de(servidor, huella='', ca=''):
    """El api_https.Destino del central: servidor = «https://nombre» o «https://nombre:puerto» (sin ruta). ValueError
    (en castellano) si no vale."""
    texto = (servidor or '').strip()
    try:
        partes = urlsplit(texto)
        puerto = partes.port or 443
    except ValueError:
        raise ValueError('INVENTARIO_SONDA_SERVIDOR: no es una URL como https://inventario.example.org') from None
    if partes.scheme != 'https' or not partes.hostname or partes.path not in ('', '/') or partes.query \
            or partes.fragment or partes.username or partes.password:
        raise ValueError('INVENTARIO_SONDA_SERVIDOR: tiene que ser https://<nombre o IP del servidor central> (con '
                         'el puerto si no es el 443), sin ruta')
    host = api_https.normaliza_servidor(partes.hostname)
    huella = api_https.normaliza_huella(huella)
    if ca and not os.path.isfile(ca):
        raise ValueError(f'INVENTARIO_SONDA_CA: no está el fichero {ca}')
    return api_https.Destino(host, puerto, huella=huella, espera=ESPERA, reintentos=1, ca=ca,
                             otro_del_perfil='si el central ha cambiado de certificado, pon su huella nueva en '
                                             'INVENTARIO_SONDA_HUELLA')


class Central:
    def __init__(self, servidor, token, huella='', ca=''):
        if not esquema_token(token):
            raise ValueError('INVENTARIO_SONDA_TOKEN: no es un token de sonda (el que enseña «Dar de alta» o «Cambiar '
                             'el token»)')
        self.destino = destino_de(servidor, huella, ca)
        self._token = token

    @classmethod
    def del_entorno(cls):
        """El central de config/.env de la sonda (ValueError, en castellano, si falta algo o no vale)."""
        faltan = [v for v in ('INVENTARIO_SONDA_SERVIDOR', 'INVENTARIO_SONDA_TOKEN')
                  if not os.environ.get(v, '').strip()]
        if not (os.environ.get('INVENTARIO_SONDA_HUELLA', '').strip() or os.environ.get('INVENTARIO_SONDA_CA', '').strip()):
            faltan.append('INVENTARIO_SONDA_HUELLA (o INVENTARIO_SONDA_CA)')
        if faltan:
            raise ValueError(f'falta {", ".join(faltan)}')
        return cls(os.environ.get('INVENTARIO_SONDA_SERVIDOR', ''), os.environ.get('INVENTARIO_SONDA_TOKEN', '').strip(),
                   os.environ.get('INVENTARIO_SONDA_HUELLA', ''), os.environ.get('INVENTARIO_SONDA_CA', '').strip())

    def _cabeceras(self, **mas):
        return {'Authorization': f'Bearer {self._token}', 'X-Inventario-Version': version(),
                'Accept': 'application/json', 'User-Agent': 'inventario-sonda', **mas}

    def _pide(self, metodo, ruta, cuerpo=None, cabeceras=None):
        try:
            with api_https.Sesion(self.destino, maximo=esquema.MAXIMO_JSON) as sesion:
                return sesion.pide(metodo, ruta, cuerpo, cabeceras)
        except api_https.CertificadoNoValido as e:
            if e.otro:
                raise ErrorCentral(f'el certificado del central no es el esperado (presenta {e.huella}). No se le ha '
                                   'mandado nada. Si el central ha cambiado de certificado, pon su huella en '
                                   'INVENTARIO_SONDA_HUELLA; si no, alguien puede estar haciéndose pasar por él') from None
            # con INVENTARIO_SONDA_CA: la cadena o el nombre no valen (sin la pista de api_https, que es la del perfil
            # de un equipo)
            presenta = f' (presenta {e.huella})' if e.huella else ''
            raise ErrorCentral(f'no se puede comprobar el certificado del central con la autoridad de '
                               f'INVENTARIO_SONDA_CA{presenta}: su cadena o su nombre no valen. No se le ha mandado '
                               'nada') from None
        except api_https.ErrorHTTPS as e:
            # sin la pista de api_https (que es para los equipos que lee el servidor): la de la sonda
            texto = str(e).split(': ¿', 1)[0]
            raise ErrorCentral(f'no se puede hablar con el central ({self.destino.host}:{self.destino.puerto}): '
                               f'{texto}. Comprueba INVENTARIO_SONDA_SERVIDOR y que el cortafuegos deja pasar de la '
                               f'sonda al central (TCP {self.destino.puerto})') from None

    @staticmethod
    def _por_estado(estado, cuerpo):
        if estado == 401:
            raise NoAutorizada('el central no acepta el token: no vale o la sonda está revocada (en el central, '
                               'Administración → Sondas)')
        if estado in (429, 503):
            raise Espera(f'el central pide que espere ({estado})')
        texto = ''
        try:
            texto = esquema.lee_json(cuerpo[:4096]).get('error', '')
        except (esquema.EsquemaNoValido, AttributeError):
            pass
        raise ErrorCentral(f'el central contesta {estado}' + (f': {esquema.webs.limpio(texto, 200)}' if texto else ''))

    def configuracion(self):
        """La configuración de la sonda (un dict: sondas/configuracion.py)."""
        estado, cuerpo = self._pide('GET', RUTA_CONFIGURACION, cabeceras=self._cabeceras())
        if estado != 200:
            self._por_estado(estado, cuerpo)
        try:
            if cuerpo[:2] == b'\x1f\x8b':
                cuerpo = esquema.descomprime(cuerpo, comprimido=esquema.MAXIMO_JSON)
            datos = esquema.lee_json(cuerpo)
        except esquema.EsquemaNoValido as e:
            raise ErrorCentral(f'la configuración que manda el central no se entiende ({e})') from None
        if not isinstance(datos, dict) or datos.get('formato') != 1:
            raise ErrorCentral('la configuración que manda el central no es de esta versión de la sonda')
        return datos

    def envia(self, informe):
        """Manda un informe (un dict: sondas/esquema.py). Lo que contesta el central (un dict)."""
        cuerpo = esquema.comprime(informe)
        if len(cuerpo) > esquema.MAXIMO_COMPRIMIDO:
            raise ErrorCentral(f'el informe comprimido ocupa {len(cuerpo)} bytes: pasa del máximo '
                               f'({esquema.MAXIMO_COMPRIMIDO}). No se manda')
        estado, respuesta = self._pide('POST', RUTA_INFORME, cuerpo, self._cabeceras(
            **{'Content-Type': 'application/json', 'Content-Encoding': 'gzip'}))
        if estado != 202:
            self._por_estado(estado, respuesta)
        try:
            return esquema.lee_json(respuesta)
        except esquema.EsquemaNoValido:
            return {}


def esquema_token(token):
    from .tokens import es_uno
    return es_uno(token)
