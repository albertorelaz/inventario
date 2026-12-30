"""
Pruebas de seguridad de las páginas, con los grupos que prepara `prepara_grupos`:
- cada página de cada modelo (lista, exportar, ficha, historial, alta, edición y borrado) pide entrar y el permiso que
  le toca: «Solo lectura» ve todo el inventario y no cambia nada; «Uso diario» cambia lo suyo; Ajustes y Campos
  personalizados son solo de administración; una cuenta sin grupo no ve nada, tampoco en Inicio ni en la búsqueda;
- ninguna dirección de la aplicación se queda sin clasificar aquí: una página nueva tiene que decir quién la ve;
- los formularios piden el token CSRF y «volver» / «next» no llevan a otra web;
- las cabeceras de seguridad.
"""
import io

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from conexiones.models import Enlace, MacVista
from licencias.models import AsignacionLicencia
from descubrimiento.models import EquipoDescubierto, WebEncontrada
from maquinas.models import Acceso, Fabricante, Maquina
from prestamos.models import LineaMovil, Prestamo
from red.models import PuertoAbierto

from .ficha import permiso, url_de
from .management.commands.prepara_grupos import INVENTARIO
from .models import Ajustes, CampoPersonalizado, MaquinaFueraDeNagios, PuertoFueraDeNagios
from .pruebas import PruebaWeb
from .rutas import PAGINAS

SOLO_ADMINISTRACION = {'nucleo.campopersonalizado'}
# lo que «Uso diario» hace con lo que no es de INVENTARIO: los equipos descubiertos y las apps encontradas los revisa,
# sin añadirlos ni borrarlos
REVISA = {'descubrimiento.equipodescubierto': {'change'}, 'descubrimiento.webencontrada': {'change'},
          # y añade fabricantes y modelos (los que crean de pasada la hoja de máquinas y «Dar de alta»)
          'maquinas.fabricante': {'add'}, 'maquinas.modelo': {'add'}}
# lo que se puede abrir sin entrar
PUBLICAS = {'login', 'primer_acceso', 'logout', 'nucleo:logo',
            # el código del doble factor, tras la contraseña (sin ella, manda a entrar: accesos/tests_doble_factor.py)
            'segundo_factor',
            # lo que piden las sondas: sin sesión, con el token de cada una (sin él o con uno que no vale, 401 sin
            # nada más: sondas/tests_api.py)
            'sondas:api_configuracion', 'sondas:api_informe'}
# las únicas sin la comprobación CSRF: las de las sondas, que no usan la sesión ni las cookies (su token va en la
# cabecera Authorization, que un navegador no manda solo desde otra web: no hay nada que falsificar)
SIN_CSRF = {'sondas:api_configuracion', 'sondas:api_informe'}
# las demás direcciones que no son de rutas(): quién las ve (todas piden entrar)
#   'todos': cualquiera que haya entrado (lo que enseñan va filtrado por sus permisos)
#   'inventario': lo de ver el inventario (las IPs para el escáner, las máquinas para Virtualización, las aplicaciones
#   para su mapa); aquí solo se comprueba que una cuenta sin grupo no entra y los dos grupos sí (el permiso
#   concreto de cada una lo prueban sus propios tests)   'importar': quien puede dar de alta alguna tabla que se
#   importa («Uso diario» sí; «Solo lectura» no)   'post': solo POST, con su permiso
#   'revisa': «Uso diario» sí, «Solo lectura» no (revisar los equipos descubiertos y las apps encontradas; lo demás,
#   en sus tests)
OTRAS = {
    'inicio': 'todos', 'buscar': 'todos', 'nucleo:registro': 'todos', 'nucleo:registro_exportar': 'todos',
    'nucleo:registro_notas': 'todos', 'password_change': 'todos',
    'password_change_done': 'todos',
    'escaner:escaner': 'inventario', 'escaner:conflictos': 'inventario', 'escaner:segmento_avisos': 'inventario',
    'escaner:segmento_conflictos': 'inventario', 'escaner:segmento_cambios': 'inventario',
    'escaner:ip_historico': 'inventario', 'escaner:ip_avisos': 'inventario', 'red:segmento_ocupacion': 'inventario',
    'escaner:historico_exportar': 'inventario', 'escaner:segmento_historico_exportar': 'inventario',
    'escaner:ip_historico_exportar': 'inventario', 'escaner:avisos_exportar': 'inventario',
    'escaner:segmento_avisos_exportar': 'inventario', 'escaner:ip_avisos_exportar': 'inventario',
    'escaner:conflictos_revisados_exportar': 'inventario', 'escaner:ips_en_conflicto_exportar': 'inventario',
    'escaner:cobertura_exportar': 'inventario',
    # Servicios expuestos: los puertos abiertos con riesgo, quien ve los puertos abiertos (escaner/tests_identificacion.py)
    'red:servicios_expuestos': 'inventario',
    # las pestañas con la lista de otra tabla (nucleo.vistas.PestanaLista): ver la ficha y ver esa tabla
    'red:segmento_ips': 'inventario', 'red:direccionip_puertos': 'inventario', 'maquinas:maquina_ips': 'inventario',
    'maquinas:maquina_macs': 'inventario', 'maquinas:maquina_puertos': 'inventario',
    'escaner:lecturas_snmp': 'inventario', 'escaner:lecturas_snmp_exportar': 'inventario',
    'maquinas:virtualizacion': 'inventario', 'aplicaciones:mapa': 'inventario',
    'conexiones:diagrama': 'inventario', 'conexiones:mapa': 'inventario', 'conexiones:mapa_datos': 'inventario',
    'conexiones:mapa_buscar': 'inventario',
    # Enlaces sugeridos: la página y lo que crea, descarta o vuelve a sacar (conexiones/tests_sugerencias.py)
    'conexiones:sugerencias': 'inventario', 'conexiones:sugerencias_crear': 'post',
    'conexiones:sugerencias_descartar': 'post', 'conexiones:sugerencias_recuperar': 'post',
    'ubicaciones:ubicacion_dentro_de': 'inventario',
    'maquinas:categoriamaquina_se_presta': 'inventario',
    'maquinas:acceso_ips': 'inventario',
    # el .rdp del botón «Conectar»: ver la máquina, o ver los accesos (maquinas/tests_conectar.py)
    'maquinas:maquina_rdp': 'inventario', 'maquinas:acceso_rdp': 'inventario',
    'maquinas:maquina_categorias': 'inventario',
    'importacion:inicio': 'importar', 'importacion:plantillas': 'importar', 'importacion:plantilla': 'importar',
    'importacion:plantilla_csv': 'importar', 'importacion:revision': 'importar', 'importacion:errores': 'importar',
    'importacion:lista': 'importar', 'importacion:exportar': 'importar',
    'importacion:subir': 'post', 'importacion:importar': 'post', 'importacion:descartar': 'post',
    'importacion:ignorar': 'post', 'importacion:modo': 'post',
    'importacion:progreso': 'importar', 'importacion:revision_descargar': 'importar',
    'importacion:revisar': 'post', 'importacion:parar': 'post',
    'importacion:resultado_descargar': 'importar',
    # el software de una auditoría: «Uso diario» sí (apunta y quita software instalado); dar de alta en el catálogo lo
    # que no está, aparte (importacion/tests_auditoria.py)
    'importacion:auditoria': 'importar', 'importacion:auditoria_revision': 'importar',
    'importacion:auditoria_descargar': 'importar', 'importacion:auditoria_importar': 'post',
    'escaner:aviso_revisar': 'post', 'escaner:avisos_revisar': 'post', 'escaner:conflicto_revisar': 'post',
    # confirmar adónde se leen las credenciales de una máquina (descubrimiento/tests_destino.py)
    'escaner:confirmar_destino': 'post',
    'nucleo:nota_nueva': 'post', 'nucleo:ocultar_primeros_pasos': 'post', 'nucleo:ajustes': 'admin',
    # Ajustes → Dominio: la página, «Probar conexión» y el permiso de las cuentas del dominio (nucleo/tests_ldap.py)
    'nucleo:dominio': 'admin', 'nucleo:dominio_probar': 'post', 'nucleo:dominio_cuentas': 'post',
    # Ajustes → Exportar a Nagios: la página y el .zip (nucleo/tests_nagios_web.py)
    'nucleo:nagios': 'admin', 'nucleo:nagios_descargar': 'post',
    # «Elegir qué va a Nagios»: la ventana y lo que guarda (nucleo/tests_nagios_elegir.py)
    'nucleo:nagios_elegir': 'admin', 'nucleo:nagios_elegir_equipos': 'post', 'nucleo:nagios_elegir_todas': 'post',
    'nucleo:nagios_elegir_comprobaciones': 'post', 'nucleo:nagios_elegir_webs': 'post',
    'nucleo:nagios_elegir_puertos': 'admin', 'nucleo:nagios_elegir_guardar_puertos': 'post',
    # «Columnas» de una lista: quien puede ver esa lista, solo para su cuenta (nucleo/tests_columnas.py)
    'nucleo:columnas': 'post',
    'nucleo:descargar_configuracion': 'admin', 'nucleo:cargar_configuracion': 'post', 'nucleo:comprobacion': 'admin',
    'licencias:asignacionlicencia_liberar': 'post',
    'licencias:liberar_sus_licencias': 'post',
    'prestamos:prestamo_devolver': 'post',
    'descubrimiento:equipodescubierto_alta': 'revisa', 'descubrimiento:equipodescubierto_asociar': 'revisa',
    'descubrimiento:equipodescubierto_ignorar': 'revisa', 'descubrimiento:equipodescubierto_pendiente': 'post',
    # dar de alta una app encontrada (con su aplicación y su despliegue), descartarla y volver a mostrarla
    # (descubrimiento/tests_encontradas.py)
    'descubrimiento:webencontrada_alta': 'revisa', 'descubrimiento:webencontrada_descartar': 'post',
    'descubrimiento:webencontrada_mostrar': 'post', 'descubrimiento:webencontrada_gestion': 'post',
    'descubrimiento:webencontrada_descartar_varias': 'post',
    # la lectura por Redfish de una gestión remota: su perfil, su destino y «Leer ahora» (la administración), y lo que
    # propone para su máquina (quien cambia máquinas) (descubrimiento/tests_redfish.py)
    'descubrimiento:webencontrada_redfish': 'post', 'descubrimiento:webencontrada_redfish_varias': 'post',
    'descubrimiento:webencontrada_redfish_propuesta': 'post',
    'descubrimiento:perfilacceso_probar': 'admin', 'descubrimiento:perfilacceso_clave_api': 'admin',
    'perifericos:ubicaciones_de_la_sede': 'inventario',
    'perifericos:marcar_verificados': 'post',
    # el doble factor de cada uno: la página y lo que se cambia con un código (accesos/tests_doble_factor.py)
    'doble_factor': 'todos', 'doble_factor_activar': 'post', 'doble_factor_codigos': 'post',
    'doble_factor_quitar': 'post',
    # Administración → Sondas: solo la administración (sondas/tests_vistas.py)
    'sondas:lista': 'admin', 'sondas:alta': 'admin', 'sondas:ficha': 'admin', 'sondas:editar': 'admin',
    'sondas:borrar': 'admin', 'sondas:token': 'post', 'sondas:revocar': 'post',
}
VISTAS = ('lista', 'exportar', None, 'historial', 'historial_exportar', 'notas_exportar', 'nuevo', 'editar', 'borrar')
ACCION = {'lista': 'view', 'exportar': 'view', None: 'view', 'historial': 'view', 'historial_exportar': 'view',
          'notas_exportar': 'view', 'nuevo': 'add', 'editar': 'change', 'borrar': 'delete'}


def direcciones(patrones=None, ns=None):
    """(nombre con su espacio de nombres, patrón) de todas las direcciones con nombre, salvo las del admin de Django."""
    for p in get_resolver().url_patterns if patrones is None else patrones:
        if isinstance(p, URLResolver):
            if p.namespace != 'admin':
                yield from direcciones(p.url_patterns, (f'{ns}:{p.namespace}' if ns else p.namespace) or ns)
        elif isinstance(p, URLPattern) and p.name:
            yield (f'{ns}:{p.name}' if ns else p.name), p


class ConGrupos(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        # un objeto de cada tabla con páginas (los datos de ejemplo no traen de estas)
        Acceso.objects.create(maquina=d.pc, tipo='web', direccion='https://oficinapc042.example.org')
        PuertoAbierto.objects.create(ip=d.ip_pc, puerto=22, servicio='ssh')
        CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Extensión')
        MacVista.objects.create(switch=d.esxi, mac=d.mac_vm.direccion, vlan=10)
        Enlace.objects.create(equipo_a=d.esxi, puerto_a=d.puerto_esxi, equipo_b=d.pc, medio='cobre')
        cls.descubierto = EquipoDescubierto.objects.create(mac='00:00:5e:00:53:01', ip=d.ip_revisar,
                                                           fuente='escaner')
        cls.web = WebEncontrada.objects.create(
            puerto=PuertoAbierto.objects.create(ip=d.ip_pc, puerto=8080, servicio='http'), esquema='http', codigo=200,
            url='http://10.20.0.171:8080/', titulo='Panel')
        Prestamo.objects.create(maquina=d.pc, persona=d.lucia)
        LineaMovil.objects.create(numero='+447700900123', persona=d.lucia, dispositivo=d.pc)
        call_command('prepara_grupos', stdout=io.StringIO())
        # cuentas locales, con su contraseña (sin ella, serían cuentas del dominio: nucleo.acceso.entra_con_ldap)
        usuarios = get_user_model().objects
        cls.lectura = usuarios.create_user('lectura', '', 'una-clave-de-prueba-larga')
        cls.lectura.groups.add(Group.objects.get(name='Solo lectura'))
        cls.diario = usuarios.create_user('diario', '', 'una-clave-de-prueba-larga')
        cls.diario.groups.add(Group.objects.get(name='Uso diario'))
        cls.nadie = usuarios.create_user('nadie', '', 'una-clave-de-prueba-larga')

    def como(self, usuario):
        self.client.logout()
        if usuario is not None:
            self.client.force_login(usuario)


class PermisosDeCadaPagina(ConGrupos):
    def puede(self, usuario, etiqueta, accion):
        """Lo que dice el reparto de permisos (la cabecera de prepara_grupos), escrito aquí a mano."""
        if usuario is self.nadie:
            return False
        ver = accion == 'view' and etiqueta not in SOLO_ADMINISTRACION
        return ver or (usuario is self.diario and (etiqueta in INVENTARIO or accion in REVISA.get(etiqueta, ())))

    def test_paginas_de_cada_modelo(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})   # sin «Usa VRF», las de VRF dan 404
        get_resolver().url_patterns                     # registra las páginas
        for modelo in PAGINAS:
            obj = modelo.objects.order_by('pk').first()
            self.assertIsNotNone(obj, f'Falta un {modelo.__name__} en los datos de la prueba')
            etiqueta = modelo._meta.label_lower
            for vista in VISTAS:
                url = url_de(modelo, vista, *([] if vista in ('lista', 'exportar', 'nuevo') else [obj.pk]))
                if url is None:
                    continue                # sin esa página (puertos abiertos y equipos descubiertos: sin alta a mano)
                with self.subTest(url=url):
                    self.como(None)
                    r = self.client.get(url)
                    self.assertEqual(r.status_code, 302)
                    self.assertTrue(r['Location'].startswith(reverse('login')))
                    for usuario in (self.nadie, self.lectura, self.diario):
                        self.como(usuario)
                        puede = self.puede(usuario, etiqueta, ACCION[vista])
                        if puede and vista == 'exportar':
                            continue            # que exporte bien lo prueban las de importacion
                        self.assertEqual(self.client.get(url).status_code, 200 if puede else 403, f'{usuario}: {url}')
                    if ACCION[vista] != 'view':
                        # y lo que no puede no lo hace por POST
                        self.como(self.lectura)
                        self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.assertTrue(Fabricante.objects.exists() and Maquina.objects.exists())     # nada se borró

    def test_ninguna_direccion_sin_clasificar(self):
        de_modelos = {f'{m._meta.app_label}:{m._meta.model_name}' + (f'_{v}' if v else '') for m in PAGINAS
                      for v in VISTAS}
        sin_clasificar = [n for n, _ in direcciones() if n not in de_modelos | PUBLICAS | set(OTRAS)]
        self.assertEqual(sin_clasificar, [], 'Página nueva: di en OTRAS quién la ve (y que lo compruebe)')

    def test_todas_piden_entrar(self):
        self.como(None)
        for nombre, patron in direcciones():
            if nombre in PUBLICAS:
                continue
            url = reverse(nombre, kwargs={k: 'vdi' if k == 'clave' else 1 for k in patron.pattern.converters})
            with self.subTest(url=url):
                for r in (self.client.get(url), self.client.post(url, {})):
                    if r.status_code != 405:                    # solo POST, o solo GET
                        self.assertIn(r.status_code, (302, 403), url)
                        if r.status_code == 302:
                            self.assertTrue(r['Location'].startswith(reverse('login')), url)

    def test_las_demas_paginas(self):
        d = self.d
        rdp = Acceso.objects.create(maquina=d.vm, tipo='rdp', direccion='srv-web')
        args = {'escaner:segmento_avisos': [d.segmento.pk], 'escaner:segmento_conflictos': [d.segmento.pk],
                'escaner:segmento_cambios': [d.segmento.pk], 'escaner:ip_historico': [d.ip_pc.pk],
                'escaner:ip_avisos': [d.ip_pc.pk], 'red:segmento_ocupacion': [d.segmento.pk],
                'red:segmento_ips': [d.segmento.pk], 'red:direccionip_puertos': [d.ip_pc.pk],
                'maquinas:maquina_ips': [d.pc.pk], 'maquinas:maquina_macs': [d.pc.pk],
                'maquinas:maquina_puertos': [d.pc.pk], 'nucleo:nagios_elegir_puertos': [d.pc.pk],
                'maquinas:maquina_rdp': [d.vm.pk], 'maquinas:acceso_rdp': [rdp.pk],
                'escaner:segmento_historico_exportar': [d.segmento.pk], 'escaner:ip_historico_exportar': [d.ip_pc.pk],
                'escaner:segmento_avisos_exportar': [d.segmento.pk], 'escaner:ip_avisos_exportar': [d.ip_pc.pk],
                'importacion:plantilla': ['maquinas'], 'importacion:plantilla_csv': ['maquinas'],
                'importacion:revision': [1],
                'importacion:errores': [1],
                'importacion:progreso': [1], 'importacion:revision_descargar': [1],
                'importacion:resultado_descargar': [1],
                'importacion:auditoria_revision': [1], 'importacion:auditoria_descargar': [1],
                'descubrimiento:perfilacceso_probar': [d.perfil.pk],
                'descubrimiento:perfilacceso_clave_api': [d.perfil.pk],
                **{f'descubrimiento:equipodescubierto_{a}': [self.descubierto.pk]
                   for a in ('alta', 'asociar', 'ignorar')},
                'descubrimiento:webencontrada_alta': [self.web.pk],
                'sondas:ficha': [1], 'sondas:editar': [1], 'sondas:borrar': [1]}
        for nombre, quien in OTRAS.items():
            if quien == 'post':
                continue
            url = reverse(nombre, args=args.get(nombre, []))
            for usuario in (self.nadie, self.lectura, self.diario):
                with self.subTest(url=url, usuario=usuario.username):
                    self.como(usuario)
                    puede = (quien == 'todos' or (quien == 'inventario' and usuario is not self.nadie)
                             or (quien in ('importar', 'revisa') and usuario is self.diario))
                    esperado = 200 if puede else 403
                    if puede and nombre in ('importacion:revision', 'importacion:errores',
                                            'importacion:progreso', 'importacion:revision_descargar',
                                            'importacion:resultado_descargar', 'importacion:auditoria_revision',
                                            'importacion:auditoria_descargar'):
                        esperado = 404              # entra, pero esa importación no es suya (no hay ninguna)
                    self.assertEqual(self.client.get(url).status_code, esperado)

    def test_lo_que_va_por_post(self):
        d = self.d
        self.como(self.lectura)
        # (dirección, datos, lo que responde a un GET)
        for url, datos, get in ((reverse('escaner:aviso_revisar', args=[d.aviso.pk]), {}, 405),
                                (reverse('escaner:avisos_revisar'), {}, 405),
                                (reverse('escaner:conflicto_revisar'), {'ip': '10.20.0.200'}, 405),
                                (reverse('nucleo:nota_nueva'), {'tipo_objeto': 1, 'id_objeto': d.pc.pk, 'texto': 'x'}, 403),
                                (reverse('nucleo:ocultar_primeros_pasos'), {}, 405),
                                (reverse('nucleo:cargar_configuracion'), {}, 405),
                                (reverse('nucleo:dominio_probar'), {}, 405),
                                (reverse('nucleo:dominio_cuentas'), {'usuario': 'ana.gil', 'edicion': 'si'}, 405),
                                (reverse('nucleo:nagios_descargar'), {}, 405),
                                (reverse('nucleo:nagios_elegir_equipos'), {'en_pagina': d.pc.pk}, 405),
                                (reverse('nucleo:nagios_elegir_todas'), {'que': 'desmarcar', 'confirmado': 'si'}, 405),
                                (reverse('nucleo:nagios_elegir_comprobaciones'), {}, 405),
                                (reverse('nucleo:nagios_elegir_webs'), {}, 405),
                                (reverse('nucleo:nagios_elegir_guardar_puertos', args=[d.pc.pk]),
                                 {'puerto_en_pagina': 'tcp/22'}, 405),
                                (reverse('importacion:subir'), {}, 403),
                                (reverse('importacion:ignorar', args=[1]), {'hoja': 'VDI'}, 403),
                                (reverse('importacion:modo', args=[1]), {'modo': 'sobrescribir'}, 403),
                                (reverse('importacion:revisar', args=[1]), {}, 403),
                                (reverse('importacion:parar', args=[1]), {}, 403),
                                (reverse('importacion:auditoria_importar', args=[1]), {'huella': 'x'}, 403),
                                (reverse('licencias:asignacionlicencia_liberar',
                                         args=[AsignacionLicencia.objects.order_by('pk').first().pk]), {}, 403),
                                (reverse('licencias:liberar_sus_licencias', args=[d.lucia.pk]), {}, 403),
                                (reverse('descubrimiento:equipodescubierto_pendiente', args=[self.descubierto.pk]), {},
                                 403),
                                (reverse('descubrimiento:webencontrada_descartar', args=[self.web.pk]), {}, 403),
                                (reverse('descubrimiento:webencontrada_mostrar', args=[self.web.pk]), {}, 403),
                                (reverse('descubrimiento:webencontrada_gestion', args=[self.web.pk]),
                                 {'accion': 'confirmar', 'maquina': d.pc.pk}, 403),
                                (reverse('descubrimiento:webencontrada_descartar_varias'),
                                 {'filtros': '', 'confirmado': 'si'}, 403),
                                (reverse('descubrimiento:webencontrada_redfish', args=[self.web.pk]),
                                 {'accion': 'quitar'}, 403),
                                (reverse('descubrimiento:webencontrada_redfish_varias'),
                                 {'filtros': '', 'confirmado': 'si'}, 403),
                                (reverse('descubrimiento:webencontrada_redfish_propuesta', args=[self.web.pk]),
                                 {'accion': 'aceptar', 'campo': 'num_serie', 'valor': 'X'}, 403),
                                (reverse('perifericos:marcar_verificados'), {'filtros': '', 'confirmado': 'si'}, 405),
                                (reverse('conexiones:sugerencias_crear'), {'una': f'{d.pc.pk}-{d.pc.pk}-0'}, 405),
                                (reverse('conexiones:sugerencias_descartar'), {'una': f'{d.pc.pk}-{d.pc.pk}-0'}, 405),
                                (reverse('conexiones:sugerencias_recuperar'), {}, 405),
                                (reverse('sondas:token', args=[1]), {}, 405),
                                (reverse('sondas:revocar', args=[1]), {}, 405)):
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url, datos).status_code, 403)
                self.assertEqual(self.client.get(url).status_code, get)
        d.aviso.refresh_from_db()
        self.assertIsNone(d.aviso.revisado)
        self.web.refresh_from_db()
        self.assertEqual((self.web.estado, self.web.revisada_por, self.web.maquina_gestionada), ('nueva', None, None))
        self.assertFalse(MaquinaFueraDeNagios.objects.exists())
        self.assertFalse(PuertoFueraDeNagios.objects.exists())

    def test_ajustes_y_campos_personalizados_solo_de_administracion(self):
        campo = CampoPersonalizado.objects.get(tabla='maquinas.Maquina')     # (los de Periféricos: perifericos.pantalla)
        urls = [reverse('nucleo:ajustes'), url_de(CampoPersonalizado, 'lista'), url_de(CampoPersonalizado, 'exportar'),
                campo.get_absolute_url(), url_de(CampoPersonalizado, 'historial', campo.pk)]
        for usuario in (self.lectura, self.diario):
            self.como(usuario)
            for url in urls:
                with self.subTest(usuario=usuario.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)
        # ni en la tarjeta «Relacionado» de su categoría
        self.como(self.lectura)
        textos = [r['texto'] for r in self.abre(self.d.categorias['Servidor'].get_absolute_url()).context['relacionados']]
        self.assertFalse(any('personalizados' in t.lower() for t in textos), textos)
        self.como(self.admin)
        for url in urls:
            self.abre(url)


class GruposSinLoQueYaNoExiste(PruebaWeb):
    def test_los_permisos_de_una_tabla_quitada_no_se_dan(self):
        """Lo de una tabla que quitó una migración se queda en la base hasta remove_stale_contenttypes: prepara_grupos
        no lo da, y cuenta lo mismo que en una instalación nueva."""
        from django.contrib.contenttypes.models import ContentType
        call_command('prepara_grupos', stdout=io.StringIO())
        antes = {g.name: set(g.permissions.values_list('pk', flat=True)) for g in Group.objects.all()}
        vieja = ContentType.objects.create(app_label='maquinas', model='rolquitado')
        Permission.objects.create(content_type=vieja, codename='view_rolquitado', name='Can view rol quitado')
        salida = io.StringIO()
        call_command('prepara_grupos', stdout=salida)
        self.assertEqual({g.name: set(g.permissions.values_list('pk', flat=True)) for g in Group.objects.all()}, antes)
        self.assertIn(f'"Solo lectura" ({len(antes["Solo lectura"])} permisos)', salida.getvalue())


class SinPermisosNoSeVe(ConGrupos):
    def test_inicio(self):
        d = self.d
        self.como(self.lectura)
        html = self.abre('/').content.decode()
        for trozo in (d.segmento.descripcion, 'Direcciones IP por estado', 'Equipos físicos', 'Licencias por renovar'):
            self.assertIn(trozo, html)
        self.assertNotIn('empty-title', html)
        self.como(self.nadie)
        html = self.abre('/').content.decode()
        for trozo in (d.segmento.descripcion, '10.20.0.0/23', 'Direcciones IP por estado', 'Equipos físicos',
                      'Pendientes', 'Licencias por renovar', 'Últimos cambios en IPs'):
            self.assertNotIn(trozo, html)
        # pero no le sale la página en blanco: se le dice por qué y qué hacer
        self.assertIn('Esta cuenta todavía no tiene permisos', html)
        self.assertIn('«Solo lectura»', html)
        # con solo las máquinas, solo sus tarjetas y su línea de Pendientes (sale aunque sea 0)
        solo_maquinas = get_user_model().objects.create_user('maquinas', '', None)
        solo_maquinas.user_permissions.add(Permission.objects.get(codename='view_maquina'))
        self.como(solo_maquinas)
        html = self.abre('/').content.decode()
        self.assertIn('Equipos físicos', html)
        self.assertNotIn(d.segmento.descripcion, html)
        self.assertIn('Pendientes', html)
        self.assertIn('Garantías de máquinas que caducan pronto', html)
        self.assertNotIn('Licencias por renovar', html)
        self.assertNotIn('empty-title', html)
        # con permisos, pero de nada que resuma Inicio: lo suyo está en el menú
        solo_aplicaciones = get_user_model().objects.create_user('aplicaciones', '', None)
        solo_aplicaciones.user_permissions.add(Permission.objects.get(codename='view_aplicacion'))
        self.como(solo_aplicaciones)
        html = self.abre('/').content.decode()
        self.assertIn('Aquí no hay nada que esta cuenta pueda ver', html)
        self.assertNotIn('Esta cuenta todavía no tiene permisos', html)

    def test_busqueda(self):
        solo_maquinas = get_user_model().objects.create_user('maquinas', '', None)
        solo_maquinas.user_permissions.add(Permission.objects.get(codename='view_maquina'))
        self.como(solo_maquinas)
        r = self.abre(reverse('buscar') + '?q=oficinapc042')
        self.assertEqual([g['titulo'] for g in r.context['grupos']], ['Máquinas'])
        # una IP exacta va a su ficha solo si se pueden ver las IPs
        self.assertEqual(self.client.get(reverse('buscar') + '?q=10.20.0.145').status_code, 200)
        self.como(self.nadie)
        for q in ('oficinapc042', '10.20.0.145', '02:aa:bb:cc:dd:01', 'web.example.org', 'Pruebas'):
            with self.subTest(q=q):
                self.assertEqual(self.abre(reverse('buscar') + f'?q={q}').context['grupos'], [])
        self.como(self.lectura)
        self.assertRedirects(self.client.get(reverse('buscar') + '?q=10.20.0.145'), self.d.ip_vm.get_absolute_url())

    def test_registro_de_cambios(self):
        self.como(self.nadie)
        r = self.abre(reverse('nucleo:registro') + '?dias=3650')
        self.assertEqual((r.context['filas'], r.context['tipos']), ([], []))


class Formularios(ConGrupos):
    def test_piden_el_token_csrf(self):
        d = self.d
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.admin)
        for url, datos in ((url_de(Fabricante, 'nuevo'), {'nombre': 'Sin token'}),
                           (url_de(Fabricante, 'borrar', d.dell.pk), {}),
                           (reverse('nucleo:nota_nueva'), {'tipo_objeto': 1, 'id_objeto': d.pc.pk, 'texto': 'x'}),
                           (reverse('nucleo:ajustes'), {'nombre': 'Sin token'}),
                           (reverse('escaner:aviso_revisar', args=[d.aviso.pk]), {}),
                           (reverse('nucleo:ocultar_primeros_pasos'), {}),
                           (reverse('nucleo:nagios_elegir_equipos'), {'en_pagina': d.pc.pk}),
                           (reverse('nucleo:nagios_elegir_todas'), {'que': 'desmarcar', 'confirmado': 'si'}),
                           (reverse('nucleo:nagios_elegir_comprobaciones'), {}),
                           (reverse('nucleo:nagios_elegir_webs'), {}),
                           (reverse('nucleo:nagios_elegir_guardar_puertos', args=[d.pc.pk]),
                            {'puerto_en_pagina': 'tcp/22'}),
                           (reverse('importacion:subir'), {}), (reverse('logout'), {})):
            with self.subTest(url=url):
                self.assertEqual(cliente.post(url, datos).status_code, 403)
        self.assertFalse(Fabricante.objects.filter(nombre='Sin token').exists())
        self.assertTrue(Fabricante.objects.filter(pk=d.dell.pk).exists())
        self.assertFalse(MaquinaFueraDeNagios.objects.exists())
        self.assertFalse(PuertoFueraDeNagios.objects.exists())
        self.assertTrue(Ajustes.actuales().nagios_puertos)
        # ninguna vista se salta la comprobación (salvo las de las sondas, sin sesión: SIN_CSRF)
        for nombre, patron in direcciones():
            self.assertEqual(getattr(patron.callback, 'csrf_exempt', False), nombre in SIN_CSRF, nombre)

    def test_volver_y_next_no_llevan_a_otra_web(self):
        d = self.d
        malos = ('https://otra-web.example.com/', '//otra-web.example.com/', '/\\otra-web.example.com/',
                 'javascript:alert(1)', 'https:otra-web.example.com')
        for n, destino in enumerate(malos):
            with self.subTest(destino=destino):
                # al borrar
                fabricante = Fabricante.objects.create(nombre=f'Borrable {n}')
                r = self.client.post(url_de(Fabricante, 'borrar', fabricante.pk), {'volver': destino})
                self.assertRedirects(r, url_de(Fabricante, 'lista'))
                # y «Cancelar» tampoco (el campo oculto lo lleva tal cual, pero se vuelve a comprobar al enviarlo)
                html = self.abre(url_de(Fabricante, 'borrar', d.dell.pk) + '?volver=' + destino).content.decode()
                self.assertIn(f'<a href="{d.dell.get_absolute_url()}" class="btn">Cancelar</a>', html)
                # al marcar un aviso como revisado
                r = self.client.post(reverse('escaner:aviso_revisar', args=[d.aviso.pk]), {'next': destino})
                self.assertRedirects(r, reverse('escaner:escaner'))
        # al entrar
        get_user_model().objects.create_user('pepa', '', 'una-clave-de-prueba-larga')
        self.client.logout()
        for destino in malos:
            with self.subTest(entrar=destino):
                r = self.client.post(reverse('login') + f'?next={destino}',
                                     {'username': 'pepa', 'password': 'una-clave-de-prueba-larga', 'next': destino})
                self.assertRedirects(r, '/', fetch_redirect_response=False)
                self.client.logout()


class Cabeceras(PruebaWeb):
    def test_cabeceras_de_seguridad(self):
        r = self.abre('/')
        self.assertEqual(r['X-Frame-Options'], 'DENY')
        self.assertEqual(r['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(r['Referrer-Policy'], 'same-origin')
        self.assertEqual(r['Cross-Origin-Opener-Policy'], 'same-origin')

    def test_un_caracter_nulo_en_la_direccion(self):
        """Un %00 en un parámetro: 400, también para «Solo lectura» (PostgreSQL no admite textos con él: los filtros
        que lo llevaban hasta la base daban un 500). Sin él, la página como siempre."""
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        for url in (reverse('nucleo:registro_exportar') + '?autor=%00&formato=csv',
                    reverse('nucleo:registro') + '?autor=a%00b', reverse('escaner:avisos_exportar') + '?tipo=%00',
                    reverse('maquinas:maquina_lista') + '?categoria_nombre=%00', reverse('buscar') + '?q%00=x'):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 400)
        self.assertEqual(self.client.get(reverse('nucleo:registro_exportar') + '?autor=&formato=csv').status_code, 200)

    def test_un_caracter_nulo_en_lo_enviado(self):
        """También en lo que se envía (POST), que una página guarda sin pasar por un formulario: las cabeceras que se
        marcan «ignorar» en la revisión de una importación y las MACs de un conflicto revisado daban un 500. Sin él,
        como siempre."""
        from escaner.models import ConflictoRevisado
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        for url, datos in ((reverse('importacion:ignorar', args=[1]), {'hoja': 'Puertos\x00', 'ignorar': ['x\x00']}),
                           (reverse('escaner:conflicto_revisar'), {'ip': '192.0.2.5', 'macs': 'a\x00b'}),
                           (reverse('escaner:conflicto_revisar'), {'ip': '192.0.2.5', 'ma\x00cs': 'ab'})):
            with self.subTest(url=url, datos=datos):
                self.assertEqual(self.client.post(url, datos).status_code, 400)
        self.assertFalse(ConflictoRevisado.objects.exists())
        r = self.client.post(reverse('escaner:conflicto_revisar'), {'ip': '192.0.2.5', 'macs': '02:00:00:00:00:01'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(ConflictoRevisado.objects.filter(ip='192.0.2.5').exists())

    def test_cookie_de_sesion(self):
        from django.conf import settings
        self.client.logout()
        get_user_model().objects.create_user('pepa', '', 'una-clave-de-prueba-larga')
        r = self.client.post(reverse('login'), {'username': 'pepa', 'password': 'una-clave-de-prueba-larga'})
        cookie = r.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(cookie['httponly'])                    # el JavaScript de la página no la lee
        self.assertEqual(cookie['samesite'], 'Lax')
