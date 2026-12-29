"""
Ajustes de Django del inventario.

Lo propio de cada instalación (clave secreta, nombres del servidor, base de datos) viene de variables de entorno
INVENTARIO_*: en el servidor, del .env de /srv/inventario, que Docker pasa a los contenedores. Lo que cambia el
administrador desde la aplicación (nombre de la organización, logo...) está en la base de datos: nucleo.Ajustes.
"""
import os
import secrets
from pathlib import Path

from django.contrib.messages import constants as mensajes

BASE_DIR = Path(__file__).resolve().parent.parent


def _lista(nombre, defecto):
    return [x.strip() for x in os.environ.get(nombre, defecto).split(',') if x.strip()]


DEBUG = os.environ.get('INVENTARIO_DEBUG', '0') == '1'
# Dónde corre: «servidor» (lo de siempre: la web, las tareas y el descubrimiento, con su base de datos) o «sonda», la
# máquina pequeña que lee la red de un segmento lejano y se lo manda al servidor central (docker/sonda,
# manage.py sonda, docs/guia/sondas.md). La sonda no tiene base de datos ni nada que guardar: solo la red y el token
# con el que habla con el central
INVENTARIO_MODO = os.environ.get('INVENTARIO_MODO', '').strip() or 'servidor'
if INVENTARIO_MODO not in ('servidor', 'sonda'):
    raise RuntimeError(f'INVENTARIO_MODO es «servidor» (o vacío) o «sonda»: «{INVENTARIO_MODO}» no vale')
SONDA = INVENTARIO_MODO == 'sonda'
SECRET_KEY = os.environ.get('INVENTARIO_SECRET_KEY', '')
# «aleatoria»: una al azar en cada arranque, para un proceso que no firma nada que vea un usuario (el descubrimiento,
# docker/servidor/compose.yaml): así no tiene la de la web, la que firma las sesiones
if SECRET_KEY == 'aleatoria':
    SECRET_KEY = secrets.token_urlsafe(50)
if not SECRET_KEY:
    if not DEBUG:
        raise RuntimeError('Falta INVENTARIO_SECRET_KEY (va en el .env de /srv/inventario)')
    # en desarrollo, sin .env: una al azar en cada arranque (ninguna clave escrita en el código; solo se pierden las
    # sesiones al reiniciar)
    SECRET_KEY = secrets.token_urlsafe(50)

# la IP y el nombre del servidor van en el .env del servidor, no en el repositorio
ALLOWED_HOSTS = _lista('INVENTARIO_HOSTS', 'localhost,127.0.0.1')
CSRF_TRUSTED_ORIGINS = _lista('INVENTARIO_ORIGENES', '')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.postgres',
    'django_tables2',
    'django_filters',
    'pgtrigger',
    'pghistory',
    'nucleo',
    # registro de accesos y bloqueo de quien prueba contraseñas
    'accesos',
    'ubicaciones',
    'maquinas',
    'red',
    'personas',
    'aplicaciones',
    'licencias',
    'certificados',
    'perifericos',
    'prestamos',
    'escaner',
    'conexiones',
    'descubrimiento',
    'importacion',
    # las sondas de los segmentos lejanos: su alta, su API y sus informes (sondas/)
    'sondas',
]

MIDDLEWARE = [
    # las cabeceras del proxy (IP del navegador, HTTPS) solo si la petición viene de él (nucleo/proxy.py)
    'nucleo.proxy.SoloDelProxy',
    'django.middleware.security.SecurityMiddleware',
    # de dónde puede cargar cosas el navegador (nucleo/cabeceras.py)
    'nucleo.cabeceras.PoliticaDeContenido',
    # una dirección con un carácter nulo (%00): 400 (nucleo/nulos.py)
    'nucleo.nulos.SinNulos',
    # los estáticos los sirve la propia aplicación (el proxy no los sirve)
    'whitenoise.middleware.WhiteNoiseMiddleware',
    # lo que cada página lee varias veces (menú, Ajustes, categorías...), una sola vez por petición
    'nucleo.peticion.PorPeticion',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    # a las TOPE horas de entrar, otra vez a entrar aunque se siga usando (accesos/sesion.py)
    'accesos.sesion.TopeDeSesion',
    # con el doble factor obligatorio y sin activarlo, solo se puede ir a activarlo (accesos/vistas.py)
    'accesos.vistas.ObligaDobleFactor',
    # lo que ve quien ha entrado no se queda en la caché del navegador (nucleo/cabeceras.py)
    'nucleo.cabeceras.SinCacheConSesion',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # apunta en el historial quién hizo cada cambio y desde qué página
    'pghistory.middleware.HistoryMiddleware',
]

ROOT_URLCONF = 'config.urls'
WSGI_APPLICATION = 'config.wsgi.application'

TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [],
    'APP_DIRS': True,
    'OPTIONS': {
        'context_processors': [
            'django.template.context_processors.request',
            'django.contrib.auth.context_processors.auth',
            'django.contrib.messages.context_processors.messages',
            'nucleo.menu.contexto',
            'nucleo.ajustes.contexto',
        ],
    },
}]

# En Docker, el servidor y la contraseña vienen del .env; sin servidor, el socket local de PostgreSQL
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ.get('INVENTARIO_BD', 'inventario'),
        'USER': os.environ.get('INVENTARIO_BD_USUARIO', 'inventario'),
        'PASSWORD': os.environ.get('INVENTARIO_BD_CLAVE', ''),
        'HOST': os.environ.get('INVENTARIO_BD_SERVIDOR', ''),
        'PORT': os.environ.get('INVENTARIO_BD_PUERTO', ''),
        'CONN_MAX_AGE': 60,
        'CONN_HEALTH_CHECKS': True,
        # sin el compilador JIT de PostgreSQL: con una búsqueda de varias palabras el plan pasa de su umbral de coste y
        # compilarla tarda más (un segundo) que hacerla; en consultas como las de esta aplicación no compensa nunca
        'OPTIONS': {'options': '-c jit=off'},
    }
}
if SONDA:
    # la sonda no tiene base: lo que lee de la red se lo manda al central (sondas/lectura.py). Sin ella, cualquier
    # consulta falla en el acto, sin buscar un servidor
    DATABASES = {'default': {'ENGINE': 'django.db.backends.dummy'}}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 10}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
# la de Django, sin probar la contraseña de quien está bloqueado por intentos fallidos (accesos/bloqueo.py): 5 seguidos
# desde una IP, o 20 desde cualquiera, contra un mismo usuario en 15 minutos lo bloquean esos 15 minutos
AUTHENTICATION_BACKENDS = ['accesos.backend.ConBloqueo']
INVENTARIO_ENTRADA_INTENTOS = 5
INVENTARIO_ENTRADA_INTENTOS_USUARIO = 20
INVENTARIO_ENTRADA_MINUTOS = 15
# quién es el proxy (nucleo/proxy.py): solo de él valen X-Forwarded-For y X-Forwarded-Proto. «proxy» es su nombre en
# docker/servidor/compose.yaml; fuera de Docker no se resuelve y no hay proxy
INVENTARIO_PROXIES = _lista('INVENTARIO_PROXIES', 'proxy')
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
]
# IPs desde las que se puede crear la primera cuenta por la web (solo mientras no exista ninguna); sin ellas, nadie
INVENTARIO_PRIMER_ACCESO = _lista('INVENTARIO_PRIMER_ACCESO', '')
# La entrada con las cuentas del dominio (LDAP o Directorio Activo; docs/guia/ldap.md): se activa y se configura en
# Ajustes → Dominio (nucleo.Dominio), sin tocar el .env; desactivada, EntradaDominio no hace nada ni carga python-ldap.
# Va detrás de las cuentas locales, para que entren aunque el directorio no responda. Los permisos salen siempre de
# ConBloqueo (el ModelBackend de Django), sin hablar con el directorio, y quien está bloqueado (accesos/bloqueo.py) no
# llega a probar con él
AUTHENTICATION_BACKENDS.append('nucleo.entrada_dominio.EntradaDominio')
# la copia cifrada que hace la aplicación antes de sobrescribir el inventario con un Excel (importacion/copia.py): el
# fichero de la clave pública de las copias y la carpeta donde la deja. Sin ellos no se puede sobrescribir
INVENTARIO_COPIAS_CLAVE_PUBLICA = os.environ.get('INVENTARIO_COPIAS_CLAVE_PUBLICA', '')
INVENTARIO_COPIAS_CARPETA = os.environ.get('INVENTARIO_COPIAS_CARPETA', '')
# el máximo de filas con datos de una importación desde la página (también la del Excel entero, que se revisa e
# importa en segundo plano: importacion/lectura.py); importa_global (manage.py) no tiene máximo
_maximo = os.environ.get('INVENTARIO_MAX_FILAS_IMPORTACION', '').strip() or '50000'
if not (_maximo.isascii() and _maximo.isdigit()) or int(_maximo) < 1:
    raise RuntimeError('INVENTARIO_MAX_FILAS_IMPORTACION tiene que ser un número entero de filas, 1 o más y sin '
                       f'puntos: «{_maximo}» no vale (va en el .env de /srv/inventario)')
INVENTARIO_MAX_FILAS_IMPORTACION = int(_maximo)
# Cifra las comunidades y claves SNMP de los perfiles de acceso (descubrimiento/cifrado.py). Sin ella no se pueden
# guardar perfiles, y la aplicación lo dice; la pone actualizar.sh si falta. La copia de la base no la lleva: si se
# pierde, hay que volver a escribir esas credenciales (el resto del inventario no se pierde)
INVENTARIO_CLAVE_CIFRADO = os.environ.get('INVENTARIO_CLAVE_CIFRADO', '')
# la lista de fabricantes de las MACs (nucleo/fabricantes.py): la que trae arp-scan, en la imagen (sin internet)
INVENTARIO_OUI = os.environ.get('INVENTARIO_OUI', '/usr/share/arp-scan/ieee-oui.txt')

LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'inicio'
LOGOUT_REDIRECT_URL = 'login'

LANGUAGE_CODE = 'es-es'
TIME_ZONE = os.environ.get('INVENTARIO_TIME_ZONE', 'Europe/Madrid')
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = os.environ.get('INVENTARIO_ESTATICOS', str(BASE_DIR.parent / 'estaticos'))
# Tabler, sus iconos, htmx y Cytoscape.js se guardan fuera del código (los baja el Dockerfile, comprobando su huella)
STATICFILES_DIRS = [('vendor', os.environ.get('INVENTARIO_VENDOR', str(BASE_DIR.parent / 'vendor')))]
# los estáticos no se dan a otras webs (WhiteNoise pone «Access-Control-Allow-Origin: *» si no se le dice)
WHITENOISE_ALLOW_ALL_ORIGINS = False
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage'},
}

# Nombres propios: el navegador no separa las cookies por puerto y así no chocan con otra web del mismo servidor; dos
# instalaciones en el mismo servidor (otro puerto) llevan prefijos distintos
_PREFIJO = os.environ.get('INVENTARIO_COOKIE_PREFIJO', 'inventario')
SESSION_COOKIE_NAME = f'{_PREFIJO}_sesion'
CSRF_COOKIE_NAME = f'{_PREFIJO}_csrf'
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_HTTPONLY = True       # htmx toma la clave de la plantilla (hx-headers), no de la cookie
# la sesión caduca tras INVENTARIO_MINUTOS_SESION sin usarse (se renueva con cada petición) y al cerrar el navegador;
# aunque se use sin parar, a las INVENTARIO_HORAS_SESION de entrar hay que volver a entrar (accesos/sesion.py)
SESSION_COOKIE_AGE = 60 * int(os.environ.get('INVENTARIO_MINUTOS_SESION', '') or 60)
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
INVENTARIO_HORAS_SESION = 12
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_SSL_REDIRECT = not DEBUG      # el proxy solo sirve HTTPS; si algo llegara por HTTP, se manda a HTTPS
# HSTS (el navegador ya solo vuelve por HTTPS, sin pasar por el puerto 80): solo con un certificado en el que confíen
# los navegadores, el de la CA de la organización (docs/guia/instalar.md). Con uno autofirmado no sirve de nada (el
# navegador no hace caso de HSTS si el certificado da error) y por eso va apagado si no se dice. Se activa poco a poco
# con INVENTARIO_HSTS_SEGUNDOS: primero 3600 y, comprobado, 31536000. Mientras está apagado, check --deploy no lo
# cuenta como aviso (security.W004)
SECURE_HSTS_SECONDS = int(os.environ.get('INVENTARIO_HSTS_SEGUNDOS', '') or 0)
SILENCED_SYSTEM_CHECKS = [] if SECURE_HSTS_SECONDS else ['security.W004']
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

MESSAGE_TAGS = {mensajes.ERROR: 'danger'}
DJANGO_TABLES2_TEMPLATE = 'django_tables2/bootstrap5-responsive.html'
# los desplegables vacíos de los filtros de las listas dicen «Todos» (como los de sí/no), no «---------»
FILTERS_EMPTY_CHOICE_LABEL = 'Todos'

# Por la consola del contenedor (Docker la guarda: docker compose logs web), con la hora, el nivel y de dónde sale.
# «nucleo.acceso» (las entradas y salidas, accesos/senales.py) y «nucleo.auditoria» (lo que hay que poder auditar, como
# cada «Probar» de un perfil) van con los de nucleo
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {'con_hora': {'format': '%(asctime)s %(levelname)s %(name)s: %(message)s'}},
    'handlers': {'consola': {'class': 'logging.StreamHandler', 'formatter': 'con_hora'}},
    'root': {'handlers': ['consola'], 'level': 'WARNING'},
    'loggers': {app: {'handlers': ['consola'], 'level': 'INFO', 'propagate': False}
                for app in ('nucleo', 'escaner', 'importacion', 'sondas')},
}
