"""
La guía de uso (docs/guia/) tiene que seguir diciendo lo que hace el código. Estas pruebas fallan si se rompe un
enlace o una captura, o si cambia algo que la guía cuenta con sus mismas palabras (los estados de las IPs, los avisos,
los grupos de permisos, las órdenes de manage.py...): entonces hay que poner al día la guía.
"""
import io
import re
import struct
import unittest
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command, get_commands
from django.test import SimpleTestCase, TestCase

RAIZ = Path(settings.BASE_DIR)
GUIA = RAIZ / 'docs' / 'guia'
ENLACE = re.compile(r'!?\[[^\]]*\]\(([^)\s]+)\)')
MAX_CAPTURA = 250 * 1024
MAX_CAPTURAS = 12


def texto(nombre):
    return (GUIA / nombre).read_text(encoding='utf-8')


def sin_codigo(md):
    """El Markdown sin los bloques de código (sus # no son títulos)."""
    return re.sub(r'^```.*?^```', '', md, flags=re.M | re.S)


def anclas(md):
    """Las anclas que GitHub da a los títulos: minúsculas, sin signos y con guiones; las repetidas, con -1, -2..."""
    vistas, salida = {}, set()
    for titulo in re.findall(r'^#{1,6}\s+(.+?)\s*$', sin_codigo(md), flags=re.M):
        titulo = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', titulo).replace('`', '').replace('*', '')
        base = re.sub(r'[^\w\- ]', '', titulo.lower()).replace(' ', '-')
        n = vistas.get(base, 0)
        vistas[base] = n + 1
        salida.add(base if n == 0 else f'{base}-{n}')
    return salida


def tamano_png(ruta):
    """(ancho, alto) de un PNG, leído de su cabecera."""
    with open(ruta, 'rb') as f:
        cabecera = f.read(24)
    assert cabecera[:8] == b'\x89PNG\r\n\x1a\n', f'{ruta.name} no es un PNG'
    return struct.unpack('>II', cabecera[16:24])


class EnlacesYCapturas(SimpleTestCase):
    def paginas(self):
        return sorted(GUIA.glob('*.md'))

    def test_el_readme_enlaza_la_guia(self):
        self.assertIn('(docs/guia/README.md)', (RAIZ / 'README.md').read_text(encoding='utf-8'))

    def test_el_indice_enlaza_todas_las_paginas(self):
        indice = texto('README.md')
        for pagina in self.paginas():
            if pagina.name != 'README.md':
                self.assertIn(f']({pagina.name})', indice, pagina.name)

    def test_los_enlaces_llevan_a_algo_que_existe(self):
        for pagina in self.paginas():
            for destino in ENLACE.findall(sin_codigo(pagina.read_text(encoding='utf-8'))):
                if destino.startswith(('http://', 'https://', 'mailto:')):
                    continue
                fichero, _, ancla = destino.partition('#')
                ruta = (pagina.parent / fichero).resolve() if fichero else pagina
                with self.subTest(pagina=pagina.name, destino=destino):
                    self.assertTrue(ruta.exists(), f'{pagina.name}: no existe {fichero}')
                    if ancla:
                        self.assertIn(ancla, anclas(ruta.read_text(encoding='utf-8')),
                                      f'{pagina.name}: {ruta.name} no tiene el título #{ancla}')

    def test_las_capturas(self):
        capturas = sorted((GUIA / 'img').glob('*.png'))
        self.assertTrue(capturas)
        self.assertLessEqual(len(capturas), MAX_CAPTURAS)
        todo = ''.join(p.read_text(encoding='utf-8') for p in self.paginas())
        for ruta in capturas:
            with self.subTest(captura=ruta.name):
                self.assertIn(f'(img/{ruta.name})', todo, 'ninguna página la usa')
                self.assertLess(ruta.stat().st_size, MAX_CAPTURA)
                self.assertEqual(tamano_png(ruta)[0], 1280)

    def test_las_ordenes_de_manage_py_existen(self):
        ordenes = get_commands()
        for pagina in self.paginas():
            for orden in re.findall(r'manage\.py (\w+)', pagina.read_text(encoding='utf-8')):
                with self.subTest(pagina=pagina.name, orden=orden):
                    self.assertIn(orden, ordenes)


class LoQueCuentaLaGuia(SimpleTestCase):
    """Lo que la guía dice con las mismas palabras que la aplicación."""

    def test_los_estados_de_una_ip(self):
        from red.models import EstadoIP
        escaner = texto('escaner.md')
        for estado in [*EstadoIP.labels, 'Libre']:
            self.assertIn(f'| **{estado}** |', escaner, estado)

    def test_los_avisos(self):
        from escaner.models import Aviso
        escaner = texto('escaner.md')
        for clave, nombre in Aviso.Tipo.choices:
            self.assertIn(f'**{clave} · {nombre}**', escaner)

    def test_los_riesgos_de_los_servicios(self):
        from escaner.servicios import RIESGOS
        escaner = texto('escaner.md')
        for titulo, _ in RIESGOS.values():
            self.assertIn(titulo, escaner)

    def test_las_frecuencias_del_escaneo_de_puertos(self):
        from nucleo.models import Ajustes
        ajustes = texto('ajustes.md')
        for _, nombre in Ajustes._meta.get_field('frecuencia_puertos').choices:
            self.assertIn(nombre, ajustes)
        for _, nombre in Ajustes._meta.get_field('frecuencia_amplio').choices:
            self.assertIn(nombre, ajustes)

    def test_los_puertos_comunes_son_unos_260(self):
        from escaner.puertos import PUERTOS_COMUNES

        from .ajustes import AjustesFormulario
        self.assertIn('unos 260', texto('ajustes.md'))
        self.assertIn('unos 260', texto('escaner.md'))
        self.assertTrue(250 <= len(PUERTOS_COMUNES) < 275, len(PUERTOS_COMUNES))
        # y lo mismo dice la ayuda de la página de Ajustes (la que sale en la captura)
        self.assertIn('unos 260', AjustesFormulario.base_fields['puertos_escaner'].help_text)

    def test_donde_esta_cada_cosa(self):
        """La tabla del índice: todas las secciones del menú, y «por renovar» solo donde hay esa opción."""
        from .menu import MENU
        indice = texto('README.md').split('## Dónde está cada cosa', 1)[1]
        filas = re.findall(r'^\| ([^|]+) \| ([^|]+) \|$', indice, flags=re.M)[1:]      # sin la de cabeceras
        secciones = {titulo: opciones for titulo, _, opciones in MENU if titulo}
        en_la_tabla = [s.strip() for columna, _ in filas for s in columna.split(',')]
        self.assertEqual(sorted(en_la_tabla), sorted(secciones))
        for columna, que_hay in filas:
            if 'por renovar' not in que_hay.lower():
                continue
            for seccion in (s.strip() for s in columna.split(',')):
                with self.subTest(seccion):
                    opciones = secciones[seccion]
                    self.assertIsInstance(opciones, list)       # no una de las que salen de las categorías
                    self.assertIn('Por renovar', [o[0] for o in opciones])

    def test_la_copia_se_restaura_en_una_base_vacia(self):
        # pg_restore --clean sobre la base que hay solo borra lo que está en la copia: las tablas que añadió una
        # actualización posterior impiden borrar las de antes y la copia no se carga
        copia = (RAIZ / 'docker' / 'servidor' / 'copia_bd.sh').read_text(encoding='utf-8')
        for nombre, contenido in (('copias.md', texto('copias.md')), ('copia_bd.sh', copia)):
            ordenes = [linea for linea in contenido.splitlines() if 'docker compose' in linea]
            with self.subTest(nombre):
                self.assertTrue(any('dropdb' in o and '--force' in o for o in ordenes))
                self.assertTrue(any('createdb' in o for o in ordenes))
                restaurar = [o for o in ordenes if 'pg_restore' in o]
                self.assertTrue(restaurar)
                self.assertFalse([o for o in restaurar if '--clean' in o])

    def test_los_tipos_de_campo_personalizado(self):
        from nucleo.models import TipoDato
        campos = texto('campos-personalizados.md')
        for nombre in TipoDato.labels:
            self.assertIn(nombre, campos)

    def test_los_limites_de_la_importacion(self):
        from importacion import lectura
        from importacion.models import Importacion
        importar = texto('importar-y-exportar.md')
        self.assertIn(f'Como mucho, {lectura.MAX_FILAS:_} filas'.replace('_', '.'), importar)
        self.assertIn('`INVENTARIO_MAX_FILAS_IMPORTACION`', importar)
        self.assertIn(f'Hasta {lectura.FILAS_AL_MOMENTO} filas', importar)
        self.assertIn(f'{lectura.en_mb(lectura.MAX_BYTES)} MB', importar)
        self.assertIn(f'a los {Importacion.DIAS_SIN_IMPORTAR} días', importar)

    def test_el_software_instalado(self):
        """ajustes.md: los dos ajustes del software con el nombre que sale en la página, su valor por defecto y sus
        límites; snmp.md: el tope de programas por lectura, los motivos del historial y las anclas a las que llevan
        Ajustes, la limpieza diaria y la guía de Máquinas."""
        from django.core.validators import MaxValueValidator, MinValueValidator
        from django.utils.text import capfirst

        from escaner.snmp import software
        from nucleo.models import Ajustes
        ajustes = texto('ajustes.md')
        for campo in ('dias_software_sin_ver', 'software_que_no_se_apunta'):
            with self.subTest(campo):
                self.assertIn(f'**{capfirst(Ajustes._meta.get_field(campo).verbose_name)}**', ajustes)
        dias = Ajustes._meta.get_field('dias_software_sin_ver')
        minimo, maximo = ([v.limit_value for v in dias.validators if isinstance(v, tipo)][0]
                          for tipo in (MinValueValidator, MaxValueValidator))
        self.assertEqual(dias.default, software.DIAS_SIN_VER)
        self.assertIn(f'Por defecto, {dias.default}; de {minimo} a {maximo}', ajustes)
        snmp = re.sub(r'\s+', ' ', texto('snmp.md'))
        self.assertIn(f'Como mucho, {software.TOPE_SOFTWARE:_} programas por lectura'.replace('_', '.'), snmp)
        for motivo in ('Leído por SNMP en «srv-ejemplo»: no estaba en el catálogo',
                       f'El SNMP no lo ve en «srv-ejemplo» desde hace más de {dias.default} días',
                       'Ya no está instalado en ninguna máquina (lo dio de alta la lectura SNMP o una auditoría)'):
            with self.subTest(motivo):
                self.assertIn(motivo, snmp)
        self.assertIn('Alta automática', snmp)
        self.assertTrue({'el-software-instalado-de-los-servidores', 'cómo-se-reconoce', 'cómo-se-parte-lo-leído',
                         'qué-se-apunta', 'qué-se-quita', 'el-catálogo-de-software'} <= anclas(texto('snmp.md')))
        self.assertIn('software-instalado', anclas(ajustes))

    def test_la_carpeta_del_servidor_se_copia_igual_al_instalar_y_al_actualizar(self):
        # el README dice cómo se crea /srv/inventario la primera vez (con el certificado de prueba) y la guía, cómo se
        # pone al día: la misma orden de git archive
        readme = (RAIZ / 'README.md').read_text(encoding='utf-8')
        instalar_readme = readme.split('## Instalar en un servidor (Docker)', 1)[1].split('\n## ', 1)[0]
        actualizar = texto('instalar.md').split('## Actualizar', 1)[1]
        orden = next(linea.strip() for linea in actualizar.splitlines() if linea.strip().startswith('git archive'))
        self.assertIn('/srv/inventario --strip-components=2', orden)
        lineas = [linea.strip() for linea in instalar_readme.splitlines()]
        self.assertIn('sudo mkdir -p /srv/inventario', lineas)
        self.assertIn(orden, lineas)
        self.assertLess(lineas.index('sudo mkdir -p /srv/inventario'), lineas.index(orden))
        self.assertLess(lineas.index(orden), next(i for i, linea in enumerate(lineas) if linea.startswith('1. `.env`')))
        self.assertIn('-keyout certs/inventario.key -out certs/inventario.crt', instalar_readme)

    def test_sin_internet_la_carpeta_antes_de_comprobar_las_imagenes(self):
        # en el servidor sin internet (también la primera vez), la carpeta y sus ficheros (comprueba_imagen.sh entre
        # ellos) van antes de comprobar las imágenes con ese script; el README lo dice igual
        bloques = re.findall(r'^```\n(.*?)^```', texto('huella-de-las-imagenes.md').split(
            '## Llevar las imágenes con docker save y docker load', 1)[1].split('\n## ', 1)[0], flags=re.M | re.S)
        servidor = [linea.strip() for linea in next(b for b in bloques if 'docker load' in b).splitlines()]
        comprueba = next(i for i, linea in enumerate(servidor) if 'comprueba_imagen.sh' in linea)
        mkdir = servidor.index('mkdir -p /srv/inventario')
        tar = next(i for i, linea in enumerate(servidor) if linea.startswith('tar -xzf servidor-'))
        copia = next(i for i, linea in enumerate(servidor) if linea.startswith('cp imagenes.sha256 /srv/inventario/'))
        self.assertLess(mkdir, tar)
        self.assertLess(tar, comprueba)
        self.assertLess(mkdir, copia)
        self.assertLess(copia, comprueba)
        # el .tar.gz se abre con las mismas opciones que el git archive del README y de «Actualizar»
        opciones = '-C /srv/inventario --strip-components=2 --no-same-owner --no-same-permissions'
        self.assertIn(opciones, servidor[tar])
        readme = (RAIZ / 'README.md').read_text(encoding='utf-8')
        instalar_readme = readme.split('## Instalar en un servidor (Docker)', 1)[1].split('\n## ', 1)[0]
        self.assertIn(f'sudo tar -xzf servidor-<versión>.tar.gz {opciones}', instalar_readme)

    def test_la_copia_diaria(self):
        copia = (RAIZ / 'docker' / 'servidor' / 'copia_bd.sh').read_text(encoding='utf-8')
        temporizador = (RAIZ / 'docker' / 'servidor' / 'inventario-copia.timer').read_text(encoding='utf-8')
        guia = texto('copias.md')
        self.assertIn('/root/backups/inventario_diarias', copia)
        self.assertIn('/root/backups/inventario_diarias', guia)
        self.assertIn('-mtime +30', copia)
        self.assertIn('Guarda 30 días', guia)
        self.assertIn('02:30', temporizador)
        self.assertIn('02:30', guia)

    def test_conectar_con_la_maquina(self):
        """maquinas.md: los puertos que mira el botón «Conectar», y que el .rdp no lleva la contraseña."""
        from maquinas import conectar
        guia = texto('maquinas.md')
        seccion = guia[guia.index('## Conectar con la máquina'):guia.index('## Los estados')]
        for puerto in conectar.PUERTOS_QUE_CUENTAN:
            self.assertRegex(seccion, rf'\b{puerto}\b')
        self.assertIn('La contraseña nunca va en el botón', seccion)
        self.assertEqual(conectar.fichero_rdp(conectar.Destino('192.0.2.10', None, 'admin')),
                         b'full address:s:192.0.2.10\r\nusername:s:admin\r\n')

    def test_entrar_con_el_dominio(self):
        """ldap.md: la cuenta de búsqueda de solo lectura, cada campo de Ajustes → Dominio con el nombre que sale en la
        página, «Probar conexión», los botones del permiso, el aviso de la página de entrar y los textos de Django en
        español para pasar una cuenta local al dominio."""
        from django.utils import translation
        from django.utils.text import capfirst

        from nucleo.ajustes_dominio import DominioFormulario
        guia = re.sub(r'\s+', ' ', texto('ldap.md').replace('*', ''))
        self.assertIn('sin permisos de escritura en el directorio', guia)
        self.assertIn('Ajustes → Dominio', guia)
        for nombre, campo in DominioFormulario.base_fields.items():
            with self.subTest(nombre):
                self.assertIn(f'«{capfirst(campo.label)}»', guia)
        pagina = (RAIZ / 'nucleo' / 'templates' / 'nucleo' / 'dominio.html').read_text(encoding='utf-8')
        for boton in ('Probar conexión', 'Cuentas del dominio', 'Dar edición', 'Dejar en solo lectura',
                      'Dar de alta una cuenta antes de que entre', 'Usuario del dominio para buscar'):
            with self.subTest(boton):
                self.assertIn(boton, pagina)
                self.assertIn(boton, guia)
        entrar = (RAIZ / 'nucleo' / 'templates' / 'registration' / 'login.html').read_text(encoding='utf-8')
        self.assertIn('No se ha podido consultar el directorio', entrar)
        self.assertIn('No se ha podido consultar el directorio', guia)
        self.assertNotIn('INVENTARIO_LDAP', guia)
        with translation.override('es'):
            for texto_django in ('Reset password', 'Password-based authentication', 'Disabled'):
                with self.subTest(texto_django):
                    self.assertIn(str(translation.gettext(texto_django)), guia)

    def test_exportar_a_nagios(self):
        """nagios.md: todos los grupos que salen en la configuración (el de cada clase de equipo, los fijos y el
        principio de los que llevan el nombre de una sede, una aplicación...) y los botones con su texto."""
        from nucleo.nagios import tablas
        guia = texto('nagios.md')
        fijos = (tablas.GRUPO_DE_RED, tablas.GRUPO_VIRTUALES, tablas.GRUPO_WEBS, tablas.GRUPO_PUERTOS,
                 tablas.GRUPO_URLS, tablas.GRUPO_CERTIFICADOS, tablas.GRUPO_SNMP)
        prefijos = (tablas.GRUPO_SEDE, tablas.GRUPO_SO, tablas.GRUPO_CRITICIDAD, tablas.GRUPO_VRF,
                    tablas.GRUPO_APLICACION)
        for grupo in (*(c.grupo for c in tablas.CLASES.values()), *(nombre for nombre, _ in fijos), *prefijos):
            with self.subTest(grupo):
                self.assertRegex(guia, rf'(?<![\w-]){re.escape(grupo)}(?![\w])')
        plantillas = RAIZ / 'nucleo' / 'templates' / 'nucleo'
        botones = {'Exportar a Nagios': 'ajustes.html', 'Descargar la configuración de Nagios': 'nagios.html'}
        for boton, pagina in botones.items():
            with self.subTest(boton):
                self.assertIn(boton, (plantillas / pagina).read_text(encoding='utf-8'))
                self.assertIn(f'**{boton}**', guia)


class LoQueCuentaLaGuiaConLaBase(TestCase):
    def test_los_primeros_pasos(self):
        from nucleo.primeros_pasos import pasos
        guia = texto('primeros-pasos.md')
        for paso in pasos():
            self.assertIn(f'| {paso["titulo"]} |', guia)

    def test_las_categorias_de_la_instalacion(self):
        from maquinas.models import CategoriaMaquina
        guia = texto('categorias-y-menu.md')
        for nombre in CategoriaMaquina.objects.values_list('nombre', flat=True):
            self.assertIn(nombre, guia)

    def test_los_grupos(self):
        """La tabla de permisos-y-cuentas.md: qué puede cambiar cada grupo."""
        call_command('prepara_grupos', stdout=io.StringIO())
        lectura = Group.objects.get(name='Solo lectura')
        diario = Group.objects.get(name='Uso diario')
        self.assertFalse(lectura.permissions.exclude(codename__startswith='view_').exists())

        def puede(modelo, accion='change'):
            app, nombre = modelo.split('.')
            return diario.permissions.filter(content_type__app_label=app, content_type__model=nombre,
                                             codename=f'{accion}_{nombre}').exists()

        for modelo in ('maquinas.maquina', 'maquinas.mac', 'red.direccionip', 'personas.contacto',
                       'personas.grupocontactos', 'aplicaciones.aplicacion', 'aplicaciones.despliegue',
                       'licencias.licencia', 'licencias.asignacionlicencia', 'certificados.certificado',
                       'perifericos.periferico', 'escaner.aviso', 'conexiones.puertored', 'conexiones.enlace',
                       'prestamos.prestamo',
                       'prestamos.lineamovil'):
            self.assertTrue(puede(modelo), modelo)
        self.assertTrue(puede('nucleo.nota', 'add'))
        self.assertTrue(puede('escaner.conflictorevisado', 'add'))
        # los equipos descubiertos y las apps encontradas los revisa, sin añadirlos ni borrarlos
        for modelo in ('descubrimiento.equipodescubierto', 'descubrimiento.webencontrada'):
            self.assertTrue(puede(modelo), modelo)
            self.assertFalse(puede(modelo, 'add'), modelo)
            self.assertFalse(puede(modelo, 'delete'), modelo)
        for modelo in ('maquinas.acceso', 'red.puertoabierto', 'red.segmento', 'red.rango', 'red.vrf',
                       'maquinas.categoriamaquina', 'maquinas.fabricante', 'maquinas.modelo', 'maquinas.cluster',
                       'ubicaciones.sede', 'ubicaciones.ubicacion', 'nucleo.etiqueta',
                       'nucleo.campopersonalizado', 'nucleo.ajustes', 'conexiones.macvista',
                       'descubrimiento.perfilacceso'):
            self.assertFalse(puede(modelo), modelo)
        self.assertFalse(diario.permissions.filter(content_type__app_label='auth').exists())
        self.assertTrue(Permission.objects.filter(codename='change_ajustes').exists())
        # el software de una auditoría: lo importa (importacion.permisos.PERMISOS_AUDITORIA), pero no da de alta en el
        # catálogo de software lo que no está
        from importacion.permisos import PERMISOS_AUDITORIA
        for permiso in PERMISOS_AUDITORIA:
            app, codename = permiso.split('.')
            self.assertTrue(diario.permissions.filter(content_type__app_label=app, codename=codename).exists(), permiso)
        self.assertFalse(puede('aplicaciones.software', 'add'))
        self.assertIn('Importar el [software de una auditoría]', texto('permisos-y-cuentas.md'))


# la imagen de Docker no lleva docs/ ni docker/ (.dockerignore): ahí no hay guía que comprobar
for _nombre, _clase in list(globals().items()):
    if isinstance(_clase, type) and issubclass(_clase, SimpleTestCase) and _clase.__module__ == __name__:
        globals()[_nombre] = unittest.skipUnless(GUIA.is_dir(), 'sin docs/guia')(_clase)
