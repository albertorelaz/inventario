"""
Grupos de permisos (se puede repetir sin problema). Los usuarios se crean en Administración → Usuarios y
permisos y se meten en uno de estos grupos. Con el dominio activado (Ajustes → Dominio), quien entra por primera vez
con su cuenta del dominio tiene una nueva en "Solo lectura", y el permiso de edición ("Uso diario") se lo da la
administración en Ajustes → Dominio:

- "Uso diario": ver todo; crear, cambiar y borrar máquinas,
  MACs, IPs, personas y grupos de personas, aplicaciones con sus despliegues, el software instalado en cada máquina,
  licencias con sus asignaciones, certificados, los puertos de red de cada equipo y los enlaces entre equipos; prestar
  máquinas y periféricos a las personas (crear, cambiar, devolver y borrar préstamos); las líneas móviles; revisar
  avisos y conflictos, los equipos descubiertos y las apps encontradas (sin añadirlos ni borrarlos: dar de alta una app
  encontrada crea su aplicación y su despliegue, que sí puede); añadir notas; añadir fabricantes y
  modelos de equipo (los que crean de pasada la hoja de máquinas y «Dar de alta» un equipo descubierto), sin
  cambiarlos ni borrarlos. No puede tocar segmentos, rangos, los demás catálogos (tampoco el del software ni el de
  los sistemas operativos), las MACs vistas en los switches (las rellenan el SNMP y las plantillas), perfiles
  de acceso ni usuarios de la aplicación.
- "Solo lectura": ver todo, sin cambiar nada.
Los dos ven los perfiles de acceso (sus claves no las enseña ninguna página); los crea y cambia la administración.
"Ver todo" es todo el inventario: los Ajustes (con lo que no va a Nagios) y los Campos personalizados son de
administración (como en el menú) y ninguno de los dos grupos los ve; las sondas (sondas/, que no está en APPS),
tampoco. Tampoco lo que ya no existe: los permisos de una tabla que quitó una migración (las asignaciones de personas
a máquinas y sus roles) siguen en la base hasta remove_stale_contenttypes, y no se dan.
"""
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

APPS = ('nucleo', 'ubicaciones', 'maquinas', 'red', 'personas', 'aplicaciones', 'licencias', 'certificados',
        'perifericos', 'escaner', 'conexiones', 'descubrimiento',
        'prestamos')
# modelos de nucleo (y sus tablas de historial) que solo ve la administración: también lo que no va a Nagios, que se
# elige en Ajustes
SOLO_ADMINISTRACION = ('ajustes', 'ajustesevent', 'campopersonalizado', 'campopersonalizadoevent', 'dominio',
                       'dominioevent', 'maquinafueradenagios', 'maquinafueradenagiosevent', 'puertofueradenagios',
                       'puertofueradenagiosevent', 'urlfueradenagios', 'urlfueradenagiosevent',
                       'certificadofueradenagios', 'certificadofueradenagiosevent')
INVENTARIO = ('maquinas.maquina', 'maquinas.mac', 'red.direccionip', 'personas.contacto',
              'personas.grupocontactos', 'aplicaciones.aplicacion', 'aplicaciones.despliegue',
              'aplicaciones.softwareinstalado', 'licencias.licencia', 'licencias.asignacionlicencia',
              'certificados.certificado', 'perifericos.periferico', 'conexiones.puertored', 'conexiones.enlace',
              'prestamos.prestamo',
              'prestamos.lineamovil')
EXTRA = ('escaner.change_aviso', 'escaner.add_conflictorevisado', 'nucleo.add_nota',
         'descubrimiento.change_equipodescubierto', 'descubrimiento.change_webencontrada',
         'maquinas.add_fabricante', 'maquinas.add_modelo')


class Command(BaseCommand):
    help = 'Crea o actualiza los grupos de permisos "Uso diario" y "Solo lectura".'

    def handle(self, **opciones):
        ver = [p for p in (Permission.objects.filter(content_type__app_label__in=APPS, codename__startswith='view_')
                           .exclude(content_type__app_label='nucleo', content_type__model__in=SOLO_ADMINISTRACION)
                           .select_related('content_type'))
               if p.content_type.model_class() is not None]          # sin lo de las tablas que ya no existen
        lectura, _ = Group.objects.get_or_create(name='Solo lectura')
        lectura.permissions.set(ver)

        diario, _ = Group.objects.get_or_create(name='Uso diario')
        permisos = set(ver)
        for etiqueta in INVENTARIO:
            app, modelo = etiqueta.split('.')
            permisos |= set(Permission.objects.filter(content_type__app_label=app, content_type__model=modelo))
        for etiqueta in EXTRA:
            app, codigo = etiqueta.split('.')
            permisos |= set(Permission.objects.filter(content_type__app_label=app, codename=codigo))
        diario.permissions.set(permisos)
        self.stdout.write(f'Grupos: "Solo lectura" ({lectura.permissions.count()} permisos), '
                          f'"Uso diario" ({diario.permissions.count()} permisos)')
