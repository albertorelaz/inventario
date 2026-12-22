"""
Pruebas de exportar e importar todo de una vez (manage.py exporta_global e importa_global) y de que un Excel de
varias hojas, en la web, es todo o nada.
"""
import io
import json
from ipaddress import ip_interface, ip_network
import tempfile
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock, skipUnless

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from pghistory.models import Event

from aplicaciones.models import Aplicacion, Despliegue, Software, SoftwareInstalado
from certificados.models import Certificado
from conexiones.models import Enlace, MacVista, PuertoRed
from descubrimiento.apuntar import apunta
from descubrimiento.models import EquipoDescubierto, PerfilAcceso
from licencias.models import AsignacionLicencia, Licencia
from maquinas.models import MAC, CategoriaMaquina, Cluster, Fabricante, Maquina, SistemaOperativo
from nucleo.models import Ajustes, CampoPersonalizado, Etiqueta, Proveedor
from nucleo.pruebas import ConsultasFijas, PruebaWeb, red
from perifericos.models import Periferico, TipoPeriferico
from personas.models import Contacto, GrupoContactos
from red.models import VRF, DireccionIP, PuertoAbierto, Rango, Segmento
from ubicaciones.models import Sede, Ubicacion

from . import exportar, valores
from . import tests as pruebas       # por el módulo: con la clase Importar aquí, se volverían a pasar sus pruebas
from .management.commands.exporta_global import _apana
from .models import Importacion
from .plantillas import todas
from .automaticas import ReglaFormulario
from .reglas import ReglaLicencia, ReglaMaquina, fecha_y_hora
from .tests_no_retiradas import RETIRADA, REUSADAS, REUSADO, en_su_maquina

APPS = ('nucleo', 'ubicaciones', 'maquinas', 'red', 'personas', 'aplicaciones', 'licencias', 'certificados',
        'perifericos', 'escaner', 'conexiones', 'descubrimiento',
        'prestamos',
        )
# ni el historial; los perfiles de acceso no se importan (sus claves no salen de la instalación), ni lo elegido para
# Nagios (es de la instalación, como los Ajustes)
NO_VAN = {'escaner', 'nucleo.Ajustes', 'nucleo.Nota', 'descubrimiento.PerfilAcceso', 'nucleo.MaquinaFueraDeNagios',
          'nucleo.PuertoFueraDeNagios', 'nucleo.UrlFueraDeNagios', 'nucleo.CertificadoFueraDeNagios'}


# la de los perfiles de acceso y su comunidad (nunca la del entorno)
CLAVE_CIFRADO = 'clave-del-servidor-para-el-excel-global-1'
COMUNIDAD = 'comunidad-que-no-sale-1'


def tablas(todas=False):
    """Las del inventario, con las de varios a varios y sin las del historial; sin todas, solo las que se importan."""
    return [m for m in apps.get_models(include_auto_created=True) if m._meta.app_label in APPS
            and not issubclass(m, Event) and (todas or not {m._meta.app_label, m._meta.label} & NO_VAN)]


def cuenta():
    return {m._meta.label: m._default_manager.count() for m in tablas()}


# lo que a propósito no vuelve igual (la guía, «Lo que no vuelve igual»): cuándo se creó y cambió cada fila, cómo se
# dio de alta un certificado y lo que ven el escáner y el SNMP (también de dónde llegó cada MAC vista y
# cada enlace). La última vez que se vio una MAC va en su Fecha, y la última respuesta de una IP y la última vez que la
# lectura SNMP vio un programa, en su columna, en la hora de aquí y sin los segundos: se comparan al minuto (AL_MINUTO;
# conexiones/tests_plantillas.py, test_ida_y_vuelta_la_fecha_al_minuto, red/tests_importar_ips.py, UltimaRespuesta, y
# test_lo_que_apunto_la_lectura_snmp). Tampoco los espacios a los lados de un texto (se quitan al leer la celda, como
# en la web) ni lo vacío o repetido en una lista (conexiones, otros nombres): se comparan sin ellos (_valor)
NO_SE_COMPARA = {'creado', 'modificado', 'red.DireccionIP.visto_por', 'red.DireccionIP.mac_vista',
                 'red.PuertoAbierto.primera', 'red.PuertoAbierto.ultima', 'certificados.Certificado.origen',
                 'conexiones.PuertoRed.visto_por_ultima_vez', 'conexiones.MacVista.primera_vez',
                 'conexiones.MacVista.origen', 'conexiones.Enlace.origen', 'conexiones.Enlace.ultima_vez',
                 'maquinas.Maquina.visto_por_ultima_vez',
                 }
# cuándo se vio y se revisó un equipo descubierto también va en la hora de aquí y sin los segundos (lo mira, además,
# test_los_equipos_descubiertos_vuelven)
AL_MINUTO = {'conexiones.MacVista.ultima_vez', 'red.DireccionIP.ultima_respuesta',
             'aplicaciones.SoftwareInstalado.ultima_vez',
             'descubrimiento.EquipoDescubierto.primera_vez', 'descubrimiento.EquipoDescubierto.ultima_vez',
             'descubrimiento.EquipoDescubierto.revisado'}


def _texto(obj):
    """Lo que apunta a otra fila, por cómo se ve (con su sede o su VRF, si tiene: un «CPD» de cada sede)."""
    partes = [obj._meta.label, str(obj), *(str(getattr(obj, c)) for c in ('sede', 'vrf') if hasattr(obj, f'{c}_id'))]
    return ' '.join(' · '.join(partes).split())


def _valor(valor):
    if isinstance(valor, str):
        return valor.strip()
    if isinstance(valor, list) and all(isinstance(x, int) for x in valor):     # las VLANs de un puerto
        return valor
    if isinstance(valor, list):
        return valores.nombres('\n'.join(valor))
    return valor


def volcado():
    """Las filas de cada tabla que va en el Excel, por sus valores y sin ids (lo que apunta a otra fila, _texto; las de
    varios a varios, en su fila): {app.Modelo: [fila en JSON]}, ordenadas."""
    salida = {}
    for m in tablas():
        if m._meta.auto_created:
            continue
        campos = [f for f in m._meta.concrete_fields
                  if not f.primary_key and not {f.name, f'{m._meta.label}.{f.name}'} & NO_SE_COMPARA]
        varios = [f.name for f in m._meta.many_to_many]
        filas = []
        al_minuto = {f.name for f in campos if f'{m._meta.label}.{f.name}' in AL_MINUTO}
        for o in m._default_manager.prefetch_related(*varios):
            fila = {f.name: (_texto(getattr(o, f.name)) if getattr(o, f.attname) is not None else None) if f.is_relation
                    else _valor(getattr(o, f.name)) for f in campos}
            fila.update({n: fila[n].replace(second=0, microsecond=0) for n in al_minuto if fila[n] is not None})
            fila.update({n: sorted(_texto(x) for x in getattr(o, n).all()) for n in varios})
            filas.append(json.dumps(fila, sort_keys=True, default=str, ensure_ascii=False))
        salida[m._meta.label] = sorted(filas)
    return salida


def diferencias(antes, despues, ejemplos=3):
    """Lo que cambia de un volcado a otro, tabla a tabla: cada fila sin pareja igual, con la más parecida del otro, y
    qué campos cambian (unos ejemplos de cada uno). [] si son iguales."""
    lineas = []
    for tabla in sorted(set(antes) | set(despues)):
        a, b = Counter(antes.get(tabla, [])), Counter(despues.get(tabla, []))
        solo_a, solo_b = [json.loads(x) for x in (a - b).elements()], [json.loads(x) for x in (b - a).elements()]
        if not solo_a and not solo_b:
            continue
        lineas.append(f'{tabla}: {sum(a.values())} filas antes, {sum(b.values())} después')
        campos = Counter()
        for x in solo_a:
            y = min(solo_b, key=lambda y: sum(x.get(k) != y.get(k) for k in x), default=None)
            if y is None:
                lineas.append(f'  solo antes: {x}')
                continue
            solo_b.remove(y)
            for k in x:
                if x[k] != y.get(k):
                    campos[k] += 1
                    if campos[k] <= ejemplos:
                        lineas.append(f'  {k}: {x[k]!r} → {y.get(k)!r}')
        lineas += [f'  solo después: {y}' for y in solo_b[:ejemplos]]
        if campos:
            lineas.append(f'  campos que cambian (filas): {dict(campos)}')
    return lineas


def columna(hoja, titulo):
    """El número de la columna de una hoja por su cabecera (con su «*» o sin él): la primera es el ID."""
    return next(c.column for c in hoja[1] if c.value in (titulo, f'{titulo} *'))


def esperado():
    """El volcado de lo que debe llegar: el de la base con lo que apaña exporta_global (que lo deshace)."""
    with transaction.atomic():
        _apana(lambda linea: None)
        salida = volcado()
        transaction.set_rollback(True)
    return salida


class IdaYVuelta(TestCase):
    """Los datos de ejemplo, con lo que la web deja escribir y la importación no dejaba,
    exportados con exporta_global, en la base vaciada (como recién instalada): todo vuelve igual, campo a campo."""

    @classmethod
    def setUpTestData(cls):
        instalacion = {m: list(m._default_manager.values_list('pk', flat=True)) for m in tablas(todas=True)}
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        # una categoría y unos campos personalizados que la instalación nueva no tiene; uno, obligatorio después de
        # dar de alta las máquinas (no lo tienen)
        kiosco = CategoriaMaquina.objects.create(nombre='Kiosco', tipo='dispositivo')
        CampoPersonalizado.objects.create(tabla='maquinas.Maquina', categoria=kiosco, nombre='Pantalla táctil',
                                          tipo='si_no')
        CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Contrato')
        Maquina.objects.create(nombre='KIOSCO-01', categoria=kiosco, campos_extra={'pantalla_tactil': True,
                                                                                    'contrato': 'C-1'})
        # y de los catálogos, con sus valores: el de las categorías (su hoja va delante de la de los campos
        # personalizados: se lee otra vez después) en la nueva y en una de las que trae la instalación, y el de los
        # fabricantes (su hoja va detrás)
        CampoPersonalizado.objects.create(tabla='maquinas.CategoriaMaquina', nombre='Responsable de compras')
        CategoriaMaquina.objects.filter(nombre__in=['Kiosco', 'Sobremesa']).update(
            campos_extra={'responsable_de_compras': 'Compras TI'})
        CampoPersonalizado.objects.create(tabla='maquinas.Fabricante', nombre='Cuenta de cliente')
        Fabricante.objects.filter(pk=Fabricante.objects.order_by('pk').first().pk).update(
            campos_extra={'cuenta_de_cliente': 'CL-0042'})
        CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Extensión', obligatorio=True)
        CampoPersonalizado.objects.create(tabla='ubicaciones.Sede', nombre='Código postal', obligatorio=True)
        # lo que la importación no distinguiría (lo apaña exporta_global): dos máquinas que solo cambian en tildes, en
        # dos hojas, y un fabricante que solo cambia en tildes (en mayúsculas, la base ya no lo deja: maquinas 0005,
        # 0006, 0009 y 0010; el nº de serie de un equipo físico tampoco se repite: 0019)
        Maquina.objects.create(nombre='PC-REPE', categoria=categoria['Sobremesa'], num_serie='S-REPE')
        Maquina.objects.create(nombre='pc-repé', categoria=categoria['Portátil'], num_serie='S-REPE-2')
        Fabricante.objects.create(nombre=Fabricante.objects.first().nombre.translate(str.maketrans('aeiou', 'áéíóú')))
        # una máquina sin categoría, con sede y sin ubicación, y lo que no tenía columna
        Maquina.objects.create(nombre='SIN-CATEGORIA-01', sede=Sede.objects.first(), criticidad='alta',
                               fecha_compra=date(2025, 1, 15), fin_garantia=date(2028, 1, 15),
                               excluir_descubrimiento=True)
        # lo de dentro, dado de alta antes que lo de fuera: una virtual y su hipervisor, una ubicación y un departamento
        vm = Maquina.objects.create(nombre='vm-antes', tipo='virtual', categoria=categoria['Servidor'])
        vm.host = Maquina.objects.create(nombre='host-despues', categoria=categoria['Hipervisor'])
        vm.save()
        # y virtuales cuyo host va en una hoja de después: uno sin categoría y uno de una categoría que no es de
        # servidores
        nodo = CategoriaMaquina.objects.create(nombre='Nodo de virtualización', tipo='dispositivo')
        for host in (Maquina.objects.create(nombre='HOST-SIN-CATEGORIA'),
                     Maquina.objects.create(nombre='NODO-01', categoria=nodo)):
            Maquina.objects.create(nombre=f'VM-EN-{host.nombre}', tipo='virtual', categoria=categoria['Servidor'],
                                   host=host)
        primera = Ubicacion.objects.order_by('pk').first()
        primera.padre = Ubicacion.objects.create(sede=primera.sede, nombre='Sala nueva')
        primera.save()                  # con su ruta, y la de lo que tiene dentro
        # los responsables de una sede y de una ubicación (personas de la hoja de las personas, que va después:
        # importa_global los pone al acabar) y un «Rack 1» en dos sitios de la misma sede (la web lo deja; la Ubicación
        # de las máquinas aún va por su nombre)
        responsable = Contacto.objects.exclude(login=None).order_by('-pk').first()
        Sede.objects.filter(pk=primera.sede_id).update(responsable=responsable)
        Ubicacion.objects.filter(pk=primera.pk).update(responsable=responsable)
        rack = Ubicacion.objects.create(sede=primera.sede, nombre='Rack 1',
                                        padre=Ubicacion.objects.get(sede=primera.sede, nombre='Planta 1'))
        Maquina.objects.create(nombre='EN-OTRO-RACK-1', categoria=categoria['Servidor'], ubicacion=rack)
        GrupoContactos.objects.filter(pk=GrupoContactos.objects.order_by('pk').first().pk).update(
            padre=GrupoContactos.objects.create(nombre='Grupo nuevo'))
        # grupos de personas uno dentro de otro, con su responsable y sus etiquetas, y una persona en el de más abajo
        # (se exporta por su ruta); y uno con « / » en su nombre (la separa de los niveles de una ruta: lo apaña
        # exporta_global), con otro dentro y una persona en él
        informatica = GrupoContactos.objects.order_by('pk').first()
        sistemas = GrupoContactos.objects.create(nombre='Sistemas', padre=informatica, descripcion='Servidores y red',
                                                 responsable=Contacto.objects.exclude(login=None).order_by('pk').last())
        sistemas.etiquetas.set([Etiqueta.objects.order_by('pk').first(), Etiqueta.objects.create(nombre='Departamental')])
        micro = GrupoContactos.objects.create(nombre='Microinformática', padre=sistemas)
        raro = GrupoContactos.objects.create(nombre='Calidad y auditoría')
        GrupoContactos.objects.filter(pk=raro.pk).update(nombre='Calidad / Auditoría')
        interna = GrupoContactos.objects.create(nombre='Auditoría interna', padre=raro)
        Contacto.objects.create(nombre='Persona de Microinformática', login='persona.micro').grupos.set([micro, interna])
        # una sede retirada con lo suyo (una ubicación que solo cambia en mayúsculas y espacios de una de otra sede,
        # con una máquina y un periférico), una persona sin login que usa un periférico sin modelo y tres licencias
        # del mismo producto, una sin contrato, asignadas
        retirada = Sede.objects.create(nombre='Sede retirada', estado='retirada')
        Cluster.objects.create(nombre='Clúster retirado', plataforma='vmware', sede=retirada)
        Maquina.objects.create(nombre='EN-RETIRADA', categoria=categoria['Sobremesa'],
                               ubicacion=Ubicacion.objects.create(sede=retirada, nombre='Sala retirada'))
        Ubicacion.objects.get_or_create(sede=primera.sede, nombre='Almacén')
        almacen = Ubicacion.objects.create(sede=retirada, nombre='almacén ')
        Maquina.objects.create(nombre='EN-ALMACEN-RETIRADO', categoria=categoria['Sobremesa'], sede=retirada,
                               ubicacion=almacen)
        Periferico.objects.create(tipo=TipoPeriferico.objects.get(nombre='Monitor'), num_serie='MON-ALMACEN',
                                  ubicacion=almacen)
        Periferico.objects.filter(modelo=None).update(responsable=Contacto.objects.create(nombre='Persona sin login'))
        Contacto.objects.create(nombre='Persona sin login', correo='otra@example.org')     # otra (la apaña)
        licencia = Licencia.objects.exclude(contrato='').first()
        otra = Licencia.objects.create(producto=licencia.producto, contrato='OTRO-2026')
        sin_contrato = Licencia.objects.create(producto=licencia.producto)
        for l in (otra, sin_contrato):
            AsignacionLicencia.objects.create(licencia=l, maquina=vm)
            Software.objects.create(nombre=f'Programa con la licencia {l.contrato}'.strip(), licencia=l)
        # el software instalado: dos versiones del mismo software en dos máquinas, una con su fabricante, su fin de
        # soporte y sus etiquetas, y una instalada desde una fecha
        base_16 = Software.objects.create(nombre='Sistema base', version='16', fabricante=Fabricante.objects.first(),
                                          fin_soporte=date(2027, 6, 30))
        base_16.etiquetas.set(Etiqueta.objects.order_by('pk')[:2])
        base_17 = Software.objects.create(nombre='Sistema base', version='17')
        SoftwareInstalado.objects.create(maquina=vm, software=base_16, desde=date(2024, 3, 1))
        SoftwareInstalado.objects.create(maquina=vm.host, software=base_16, comentarios='Hasta la migración')
        SoftwareInstalado.objects.create(maquina=vm.host, software=base_17, desde=date(2026, 9, 15))
        # y lo que apuntó la lectura SNMP: un programa que dio de alta ella, en la virtual con la última vez que lo vio
        # (con segundos: vuelve al minuto, en la hora de aquí)
        cls.visto = timezone.make_aware(datetime(2026, 11, 30, 10, 15, 42))
        SoftwareInstalado.objects.create(
            maquina=vm, software=Software.objects.create(nombre='paquete-de-ejemplo', version='1.2-3', automatico=True),
            origen='automatico', desde=date(2026, 11, 2), ultima_vez=cls.visto)
        # y las que ya terminaron: otro periodo de la misma licencia en la misma máquina, una de una persona
        # sin login y una que acaba más adelante (sigue vigente)
        AsignacionLicencia.objects.create(licencia=otra, maquina=vm, desde=date(2024, 1, 1), hasta=date(2024, 12, 31),
                                          notas='El año pasado')
        sin_login = Contacto.objects.filter(nombre='Persona sin login').order_by('pk').first()
        AsignacionLicencia.objects.create(licencia=sin_contrato, contacto=sin_login, desde=date(2025, 1, 1),
                                          hasta=date(2025, 6, 30))
        AsignacionLicencia.objects.create(licencia=licencia, maquina=vm, hasta=date.today() + timedelta(days=30))
        # y la que empieza cuando acaba esa (las dos, vigentes) y una liberada antes de empezar (Hasta = Desde): cada
        # una se reconoce por su Desde
        AsignacionLicencia.objects.create(licencia=licencia, maquina=vm, desde=date.today() + timedelta(days=30))
        AsignacionLicencia.objects.create(licencia=sin_contrato, contacto=sin_login, desde=date.today() + timedelta(days=10),
                                          hasta=date.today() + timedelta(days=10))
        # puertos abiertos: uno cerrado, con su servicio, su descripción, su aplicación y sus comentarios, otro
        # confirmado, y la misma dirección en dos VRF (la columna VRF de su hoja): entran tal cual
        suelta = DireccionIP.objects.filter(vrf=None, maquina=None).order_by('pk').first()
        en_vrf = DireccionIP.objects.create(direccion=suelta.direccion, estado='reservada',
                                            vrf=VRF.objects.create(nombre='Gestión de pruebas'))
        PuertoAbierto.objects.create(ip=suelta, puerto=8080, servicio='http-alt', estado='cerrado',
                                     descripcion='Consola antigua', comentarios='Se cerró al cambiar de servidor',
                                     aplicacion=Aplicacion.objects.order_by('pk').first())
        PuertoAbierto.objects.create(ip=suelta, puerto=161, protocolo='udp', estado='confirmado')
        PuertoAbierto.objects.create(ip=en_vrf, puerto=8080, servicio='https-alt')
        # el servidor DHCP de un rango (el de los puestos lo pone datos_de_ejemplo; este, una virtual de la hoja
        # Servidor: los rangos van después de las máquinas) y «En el menú» escrito al revés de lo automático, en
        # un contenedor y en uno de dentro: entran tal cual
        Rango.objects.filter(descripcion='DHCP de la oficina norte').update(servidor_dhcp=vm)
        Segmento.objects.create(red=red('10.30.0.0/16'), descripcion='Contenedor en el menú', en_menu=True)
        Segmento.objects.create(red=red('10.30.1.0/24'), descripcion='Fuera del menú', en_menu=False)
        # y lo que un Excel de inventario puede traer aunque la web no lo deje escribir: entra igual
        Segmento.objects.filter(pk=Segmento.objects.first().pk).update(vlan=0)
        Certificado.objects.filter(pk=Certificado.objects.first().pk).update(inicio=date(2027, 1, 1),
                                                                              caducidad=date(2026, 1, 1))
        Contacto.objects.filter(pk=Contacto.objects.exclude(login=None).first().pk).update(login='Con Espacio')
        DireccionIP.objects.filter(pk=DireccionIP.objects.first().pk).update(estado='conflicto')
        Etiqueta.objects.filter(pk=Etiqueta.objects.first().pk).update(color='abc')
        # VRFs, con «Usa VRF» sin marcar: van su hoja y sus columnas
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': False})
        gestion = VRF.objects.create(nombre='Red de gestión', rd='65000:9')
        Segmento.objects.create(red=ip_network('10.10.0.0/24'), vrf=gestion, descripcion='La misma red, en su VRF')
        Rango.objects.create(inicio=ip_interface('10.10.0.200/24'), fin=ip_interface('10.10.0.220/24'), vrf=gestion,
                             uso='reservado')
        DireccionIP.objects.create(direccion=ip_interface('10.10.0.5/24'), vrf=gestion, estado='reservada')
        # una sede con « · » y una ubicación con « / » en su nombre (separan la sede y los niveles de una ruta), con
        # algo dentro (las apaña exporta_global)
        rara = Sede.objects.create(nombre='Almacén · Polígono')
        Ubicacion.objects.create(sede=rara, nombre='Estantería', padre=Ubicacion.objects.create(sede=rara,
                                                                                               nombre='Nave 2 / Ala B'))
        # y una dentro de una ubicación de otra sede
        Ubicacion.objects.create(sede=rara, nombre='Hueco', padre=rack)
        # la «/» con un espacio a un solo lado también separa los niveles (ubicaciones.rutas.limpia): una con algo
        # dentro, donde se sienta una persona de otra sede (se escribe «Sede · ruta»)
        ala_c = Ubicacion.objects.create(sede=rara, nombre='Nave 3 /Ala C')
        Contacto.objects.create(nombre='Persona en el almacén', sede=primera.sede,
                                ubicacion=Ubicacion.objects.create(sede=rara, nombre='Puesto 1', padre=ala_c))
        # una externa con su empresa, su código, su sede y una ubicación de otra sede (las hojas de las sedes y las
        # ubicaciones van antes que la de las personas), y dos que ya no están, una sin fecha de baja (no se inventa)
        externa = Contacto.objects.create(nombre='Técnica Externa', codigo='PRV-12', tipo='externa',
                                          correo='tecnica@example.net',
                                          empresa=Proveedor.objects.create(nombre='Externa Ejemplo S.L.'), sede=rara,
                                          ubicacion=rack, fecha_alta=date(2025, 3, 1))
        # otra de la misma empresa, con su login y el mismo código y correo (cada una vuelve como la que es), y una
        # persona con su cuenta en el inventario (no va en el Excel: se vuelve a enlazar sola por el login)
        Contacto.objects.create(nombre='Otra Externa', login='otra.externa', codigo='PRV-12', tipo='externa',
                                correo='tecnica@example.net', empresa=externa.empresa)
        get_user_model().objects.create_user('cuenta.ejemplo', '', None)
        Contacto.objects.create(nombre='Con Cuenta', login='cuenta.ejemplo')
        Contacto.objects.create(nombre='Persona en su sede', sede=rara, ubicacion=Ubicacion.objects.get(nombre='Hueco'))
        se_fueron = Contacto.objects.exclude(login=None).order_by('pk')[:2]
        Contacto.objects.filter(pk=se_fueron[0].pk).update(activo=False, fecha_baja=date(2025, 6, 30))
        Contacto.objects.filter(pk=se_fueron[1].pk).update(activo=False)
        # las aplicaciones y sus despliegues: el proveedor del catálogo, el responsable funcional, el alojamiento, los
        # departamentos que la usan y despliegues en otro entorno, con su función escrita a mano (o sin ella) y el
        # software sobre el que corre; y un puerto fuera de 1-65535, que la web no deja escribir
        intranet = Aplicacion.objects.get(nombre='Intranet')
        Aplicacion.objects.filter(pk=intranet.pk).update(
            proveedor=Proveedor.objects.get(nombre='Proveedor de ejemplo'), alojamiento='nube',
            responsable_funcional=Contacto.objects.exclude(login=None).order_by('-pk').first())
        intranet.usada_por.set(GrupoContactos.objects.order_by('pk')[:2])
        web = Despliegue.objects.filter(aplicacion=intranet).order_by('pk').first()
        Despliegue.objects.create(aplicacion=intranet, maquina=web.maquina, entorno='pruebas', funcion='Caché',
                                  sobre=Software.objects.order_by('pk').first(), puerto=6379, notas='Réplica')
        Despliegue.objects.create(aplicacion=intranet, maquina=web.maquina, entorno='formacion')
        # y otro en pruebas cuya función solo cambia en la tilde (la base lo deja: la importación no los distinguiría
        # y lleva « (2)», exporta_global)
        Despliegue.objects.create(aplicacion=intranet, maquina=web.maquina, entorno='pruebas', funcion='Cache')
        Despliegue.objects.filter(pk=web.pk).update(puerto=70000)
        # las licencias: el proveedor del catálogo (uno que no usa nadie más), el nº de circuito de una línea como
        # referencia y lo de cada pago
        Licencia.objects.create(producto='Línea de datos de la sede', tipo='soporte', contrato='CIRC-0001',
                                proveedor=Proveedor.objects.get(nombre='Telefonía de Ejemplo'),
                                importe_anual=Decimal('1250.50'))
        # y una que se paga cada mes, se renueva sola, es de un departamento (uno de dentro de otro) y es para una
        # aplicación
        Licencia.objects.create(producto='Suite ofimática E3', contrato='EJ-2026-090', periodicidad='mensual',
                                importe_anual=Decimal('12.50'), se_renueva_sola=True,
                                caducidad=date.today() + timedelta(days=20), para_la_aplicacion=intranet,
                                departamento=GrupoContactos.objects.order_by('pk').first())
        # un certificado con el proveedor del catálogo, el nº de serie y la huella (normalizados al guardar), de
        # renovación automática, con su importe anual; leído por el escáner (vuelve «A mano»: lo da de alta quien
        # importa)
        Certificado.objects.create(nombre_comun='tienda.example.org', caducidad=date.today() + timedelta(days=30),
                                   num_serie='0a:1b:2c:3d:4e:5f', huella=' '.join(['ab'] * 32), renovacion='automatica',
                                   proveedor=Proveedor.objects.get(nombre='Proveedor de ejemplo'), origen='escaner',
                                   importe_anual=Decimal('99.90'), contrato='PED-2026-0042')
        # «Sustituye a»: una renovación (el anterior, retirado al guardarla, va antes en su hoja); dos que se
        # llaman igual y caducan el mismo día con otro nº de serie (van tal cual) y otros dos así, uno renovado: el
        # otro lleva « (2)» (exporta_global), porque «Sustituye a» no los distinguiría
        anterior = Certificado.objects.create(nombre_comun='renovado.example.org', caducidad=date(2026, 3, 1))
        Certificado.objects.create(nombre_comun='renovado.example.org', caducidad=date(2027, 3, 1), sustituye_a=anterior)
        for serie in ('01', '02'):
            Certificado.objects.create(nombre_comun='doble.example.org', caducidad=date(2027, 6, 1), num_serie=serie)
        gemelo = Certificado.objects.create(nombre_comun='gemelo.example.org', caducidad=date(2027, 6, 1),
                                            num_serie='01')
        Certificado.objects.create(nombre_comun='gemelo.example.org', caducidad=date(2027, 6, 1), num_serie='02')
        Certificado.objects.create(nombre_comun='gemelo.example.org', caducidad=date(2028, 6, 1), sustituye_a=gemelo)
        # puertos de red: uno de acceso, un troncal con rangos de VLANs marcado a mano como enlace y visto por el
        # SNMP (esa fecha no va), el mismo nombre en otra máquina y uno en una máquina sin categoría, con un campo
        # personalizado
        sw, planta = Maquina.objects.get(nombre='sw-core'), Maquina.objects.get(nombre='sw-planta1')
        PuertoRed.objects.create(maquina=sw, puerto='Gi1/0/2', descripcion='Puesto 12', estado='conectado',
                                 velocidad=1000, modo='acceso', vlan_acceso=10)
        PuertoRed.objects.create(maquina=sw, puerto='Gi1/0/48', estado='conectado', velocidad=10000, modo='troncal',
                                 vlans_permitidas=[1, 2, 3, 10, 4094], es_enlace_manual=True,
                                 visto_por_ultima_vez=timezone.now(), comentarios='Hacia la planta 1')
        PuertoRed.objects.create(maquina=planta, puerto='gi1/0/48', estado='deshabilitado')
        CampoPersonalizado.objects.create(tabla='conexiones.PuertoRed', nombre='Roseta')
        eth0 = PuertoRed.objects.create(maquina=Maquina.objects.get(nombre='HOST-SIN-CATEGORIA'), puerto='eth0',
                                        campos_extra={'roseta': 'R-07'})
        # MACs vistas (con y sin puerto y VLAN; una, de una máquina del inventario) y enlaces (entre dos switches con
        # sus puertos, sin puertos, con una máquina que exporta_global renombra y con el puerto de una máquina sin
        # categoría): de dónde llegaron y cuándo se vieron solo se exportan (salvo la Fecha de una MAC vista)
        acceso = PuertoRed.objects.get(maquina=sw, puerto='Gi1/0/2')
        troncal, de_planta = sw.puertos_red.get(puerto='Gi1/0/48'), planta.puertos_red.get(puerto='gi1/0/48')
        pc = MAC.objects.filter(maquina__categoria__nombre='Sobremesa').first()
        MacVista.objects.create(switch=sw, puerto=acceso, mac=pc.direccion, vlan=10, origen='snmp',
                                comentarios='Puesto 12')
        MacVista.objects.create(switch=sw, mac=pc.direccion)
        MacVista.objects.create(switch=planta, puerto=de_planta, mac='02:00:00:00:77:01', vlan=4094, origen='plantilla')
        Enlace.objects.create(equipo_a=sw, puerto_a=troncal, equipo_b=planta, puerto_b=de_planta, medio='fibra',
                              origen='lldp', ultima_vez=timezone.now())
        Enlace.objects.create(equipo_a=Maquina.objects.get(nombre='fw01'), equipo_b=sw, medio='cobre',
                              comentarios='El cortafuegos no anuncia LLDP')
        Enlace.objects.create(equipo_a=sw, puerto_a=acceso, equipo_b=Maquina.objects.get(nombre='pc-repé'))
        Enlace.objects.create(equipo_a=eth0.maquina, puerto_a=eth0, equipo_b=planta, medio='cobre')
        # perfiles de acceso con su comunidad y sus claves: no van (con ellos, importa_global fallaba entero)
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE_CIFRADO):
            v2c = PerfilAcceso(nombre='Planta v2c', tipo='snmp_v2c')
            v2c.pon('comunidad', COMUNIDAD)
            v3 = PerfilAcceso(nombre='Planta v3', tipo='snmp_v3', usuario='lector', autenticacion='SHA')
            v3.pon('clave_autenticacion', COMUNIDAD)
            v2c.save()
            v3.save()
            # el de un clúster: de la API de su hipervisor (Cluster.clean)
            pve = PerfilAcceso(nombre='Proxmox de planta', tipo='proxmox', servidor='pve1.example.org', puerto=8006,
                               espera=10, reintentos=1, usuario='inventario@pve!lectura')
            pve.pon('clave_api', COMUNIDAD)
            pve.save()
        # equipos descubiertos con lo que pusieron el descubrimiento y la revisión (de dónde salió cada máquina):
        # uno asociado a su máquina (que ya tiene su MAC: apunta() no lo dejaría entrar), visto por un switch, con su
        # IP, un campo personalizado y quién lo revisó; uno ignorado con su motivo; y uno solo por su IP que volvió a
        # pendiente (revisado, sin máquina)
        revisora = get_user_model().objects.create_user('revisora.ejemplo', '', None)
        cls.cuando = cuando = timezone.make_aware(datetime(2026, 10, 5, 9, 30))
        CampoPersonalizado.objects.create(tabla='descubrimiento.EquipoDescubierto', nombre='Toma')
        asociado = apunta(fuente='snmp_macs', mac='00:00:5e:00:53:01', ip='10.10.30.150', visto_por=vm.host,
                          ahora=cuando - timedelta(days=30), nombre='descubierto-1', fabricante_detectado='Acme',
                          num_serie='SERIE-D1').equipo
        MAC.objects.create(direccion='00:00:5e:00:53:01', maquina=vm)
        EquipoDescubierto.objects.filter(pk=asociado.pk).update(
            estado='asociado', maquina=vm, revisado_por=revisora, revisado=cuando, comentarios='La segunda tarjeta',
            campos_extra={'toma': 'T-12'})
        ignorado = apunta(fuente='escaner', mac='00:00:5e:00:53:02', ahora=cuando).equipo
        EquipoDescubierto.objects.filter(pk=ignorado.pk).update(estado='ignorado', motivo='Es de una visita',
                                                                revisado_por=revisora, revisado=cuando)
        solo_ip = apunta(fuente='resultado', ip='10.10.30.151', ahora=cuando + timedelta(minutes=5)).equipo
        EquipoDescubierto.objects.filter(pk=solo_ip.pk).update(revisado=cuando)
        # lo pegado de Word (su salto de línea manual, \x0b) y otro carácter de control, que no caben en un Excel (con
        # ellos, exporta_global fallaba): los quita, con una nota (_sin_caracteres_de_control)
        Maquina.objects.create(nombre='PEGADO\x0bDE-WORD', categoria=categoria['Sobremesa'],
                               comentarios='Línea pegada de Word\x0bsegunda línea\x01', campos_extra={'contrato': 'C\x0b2'})
        # un proveedor con sus etiquetas (la hoja de las etiquetas va antes: detrás, no se importaba nada)
        Proveedor.objects.get(nombre='Proveedor de ejemplo').etiquetas.set(Etiqueta.objects.order_by('pk')[:2])
        # una IP «Candidata a liberar» con su última respuesta (con segundos: vuelve al minuto, en la hora de aquí) y
        # una que nunca ha respondido
        cls.callada = timezone.make_aware(datetime(2026, 8, 20, 18, 47, 31))
        DireccionIP.objects.create(direccion=ip_interface('10.10.30.98/24'), estado='candidata',
                                   ultima_respuesta=cls.callada, descripcion='Sin responder desde agosto')
        DireccionIP.objects.create(direccion=ip_interface('10.10.30.97/24'), estado='candidata',
                                   descripcion='Nunca ha respondido')
        # c-pre: préstamos (de una máquina de usuario y de un periférico por su nº de inventario; en curso, vencido y
        # devuelto; a una persona sin login y con correo; de un periférico sin nº de inventario, por su serie; uno
        # entregado por una cuenta de aquí, que se queda al vaciar) y líneas móviles (una viva con dispositivo, persona,
        # un operador nuevo, su coste y una etiqueta; una de baja con el mismo número; una eSIM sin ICCID; una con un
        # campo personalizado). Con cosas que no tienen ya un préstamo sin devolver de los datos de ejemplo
        from prestamos.lineas import con_digito_de_control
        from prestamos.models import LineaMovil, Prestamo
        hoy = timezone.localdate()
        entrega = get_user_model().objects.create_user('entrega.ejemplo', '', None)
        sobremesa = Maquina.objects.filter(categoria=categoria['Sobremesa'], nombre__startswith='PC-0',
                                           prestamos=None).order_by('-nombre').first()
        monitor = Periferico.objects.filter(num_inventario__startswith='MON-', prestamos=None).order_by('pk').first()
        Prestamo.objects.create(maquina=sobremesa, persona=Contacto.objects.exclude(login=None).order_by('pk').last(),
                                desde=hoy - timedelta(days=90), devolucion_prevista=hoy - timedelta(days=80),
                                devuelto_el=hoy - timedelta(days=75), notas='El primer préstamo')
        Prestamo.objects.create(maquina=sobremesa, persona=Contacto.objects.exclude(login=None).order_by('pk').last(),
                                desde=hoy - timedelta(days=20), devolucion_prevista=hoy - timedelta(days=2),
                                entregado_por=entrega, comentarios='Vencido')
        Prestamo.objects.create(periferico=monitor, persona=Contacto.objects.get(correo='otra@example.org'),
                                desde=hoy - timedelta(days=1), devolucion_prevista=hoy + timedelta(days=10))
        Prestamo.objects.create(periferico=Periferico.objects.get(num_serie='MON-ALMACEN'), persona=responsable,
                                desde=date(2026, 1, 10), devuelto_el=date(2026, 2, 1))
        operador = Proveedor.objects.create(nombre='Móviles Nuevos S.L.', tipo=['operador'])
        viva = LineaMovil.objects.create(numero='+447700900201', iccid=con_digito_de_control('894477000000020100'),
                                         operador=operador, dispositivo=Maquina.objects.get(nombre='sw-planta1'),
                                         persona=responsable, coste_mensual=Decimal('12.50'), tarifa='Voz y datos',
                                         fin_permanencia=hoy + timedelta(days=200), extension='7201')
        viva.etiquetas.set([Etiqueta.objects.order_by('pk').first()])
        LineaMovil.objects.create(numero='+447700900201', estado='baja', fecha_baja=date(2025, 12, 31),
                                  iccid=con_digito_de_control('894477000000020000'), operador=operador)
        LineaMovil.objects.create(numero='+447700900202', tipo_sim='esim', estado='suspendida')
        CampoPersonalizado.objects.create(tabla='prestamos.LineaMovil', nombre='Centro de coste')
        LineaMovil.objects.create(numero='+447700900203', campos_extra={'centro_de_coste': 'CC-12'})
        # dos de baja con el mismo número y sin fecha de baja (dadas de alta ya de baja) y dos dadas de baja el mismo día
        for tarifa, baja in (('Primera', None), ('Segunda', None), ('Tercera', date(2025, 6, 30)),
                             ('Cuarta', date(2025, 6, 30))):
            LineaMovil.objects.create(numero='+447700900204', estado='baja', fecha_baja=baja, tarifa=tarifa)
        # b-maq: el catálogo de fabricantes con sus textos, su web de soporte y su URL de garantía (inventado), y
        # el de sistemas operativos (con su nombre real, y un firmware del fabricante inventado)
        acme = Fabricante.objects.create(nombre='Acme', textos='Acme Corp, ACME Networks',
                                         web_soporte='https://soporte.example.org',
                                         url_garantia='https://garantia.example.org/consulta?serie={serie}')
        SistemaOperativo.objects.create(nombre='Debian 12', familia='linux', version='12', fin_soporte=date(2028, 6, 30),
                                        textos='Debian GNU/Linux 12, debian12', comentarios='El de los servidores web')
        SistemaOperativo.objects.create(nombre='Firmware Acme 4.2', familia='firmware', fabricante=acme, version='4.2')
        # b-maq: una categoría de nombre largo, con lo que no cabe en el de una hoja de Excel, que no se presta aunque
        # sea de usuario (con una máquina en su hoja), y la de los servidores, que sí se presta
        ventanilla = CategoriaMaquina.objects.create(
            nombre='Puestos de atención al público / ventanilla [planta baja, edificio principal]', tipo='usuario',
            se_presta=False, icono_propio='ti-building-store')
        Maquina.objects.create(nombre='VENTANILLA-01', categoria=ventanilla)
        CategoriaMaquina.objects.filter(nombre='Servidor').update(se_presta=True)
        # b-maq: una retirada con su fecha de baja y otra sin ella, una averiada, y una que el escáner vio (lo que vio
        # solo se exporta: no vuelve)
        Maquina.objects.create(nombre='PC-RETIRADO-01', categoria=CategoriaMaquina.objects.get(nombre='Portátil'),
                               estado='retirada', fecha_baja=date(2026, 3, 31), comentarios='Se rompió la pantalla')
        Maquina.objects.create(nombre='PC-RETIRADO-02', estado='retirada')
        Maquina.objects.create(nombre='SW-AVERIADO', categoria=CategoriaMaquina.objects.get(nombre='Switch'),
                               estado='averiada', visto_por_ultima_vez=timezone.now())
        # b-maq: el nombre de una retirada se puede volver a usar: dos retiradas y una que no, que se
        # llaman igual (las retiradas llevan « (2)» mientras lo que nombra una máquina en otras hojas no las distinga:
        # exporta_global), y un nº de inventario de una máquina que tiene también un periférico más antiguo (se lo
        # queda el periférico)
        for estado, comentarios in (('retirada', 'El primero'), ('retirada', 'El segundo'), ('activa', 'El de ahora')):
            Maquina.objects.create(nombre='PC-REUSADO' if estado == 'activa' else 'pc-reusado',
                                   categoria=CategoriaMaquina.objects.get(nombre='Sobremesa'), estado=estado,
                                   comentarios=comentarios)
        Periferico.objects.filter(num_serie='MON-ALMACEN').update(num_inventario='INV-COMPARTIDO')
        Maquina.objects.create(nombre='PC-INVENTARIO-COMPARTIDO', num_inventario='inv-compartido')
        # b-maq: la CPU, la memoria y el disco en una sola forma (en MB; en el Excel, en GB con decimales), también en
        # una física y con un valor que no es un número redondo de GB (vuelve exacto)
        Maquina.objects.create(nombre='VM-RECURSOS', tipo='virtual', cpu=Decimal('2.5'), memoria_mb=12800,
                               disco_mb=1000)
        Maquina.objects.create(nombre='NAS-RECURSOS', cpu=Decimal('16'), memoria_mb=64 * 1024,
                               disco_mb=2_048_000_000)
        # b-maq: el sistema operativo de la máquina, del catálogo (la hoja «Sistemas operativos» va antes), y uno con
        # una coma en su nombre que ya no tiene ninguna (su máquina lo cambió): sigue en el catálogo
        firmware = SistemaOperativo.objects.get(nombre='Firmware Acme 4.2')
        Maquina.objects.create(nombre='SW-FIRMWARE', categoria=CategoriaMaquina.objects.get(nombre='Switch'),
                               sistema_operativo=firmware)
        con_coma = SistemaOperativo.objects.create(nombre='Windows 10 Pro, 64 bits', familia='windows')
        cambia = Maquina.objects.create(nombre='PC-CAMBIA-DE-SISTEMA', sistema_operativo=con_coma)
        cambia.sistema_operativo = SistemaOperativo.objects.get(nombre='Debian 12')
        cambia.save()
        # b-maq: el responsable (una persona, por su login) y el departamento (un grupo de dentro de otros, por su ruta)
        Maquina.objects.create(nombre='PC-CON-RESPONSABLE', categoria=CategoriaMaquina.objects.get(nombre='Sobremesa'),
                               responsable=Contacto.objects.get(login='persona.micro'),
                               departamento=GrupoContactos.objects.get(nombre='Microinformática'))
        Maquina.objects.create(nombre='IMP-DEL-DEPARTAMENTO', departamento=GrupoContactos.objects.get(nombre='Sistemas'))
        # b-maq: un móvil con su proveedor, sus dos IMEI (inventados, con su dígito de control) y su entrada en el
        # gestor de contraseñas, que llegó del descubrimiento (el Origen del alta vuelve con importa_global)
        Maquina.objects.create(nombre='MOVIL-01', categoria=CategoriaMaquina.objects.get(nombre='Móvil'),
                               proveedor=Proveedor.objects.get(nombre='Proveedor de ejemplo'),
                               imei='350000000000014', imei_2='350000000000022',
                               entrada_gestor='Móviles / MOVIL-01', fecha_compra=date(2026, 1, 15),
                               fin_garantia=date(2028, 1, 15), origen_alta='descubrimiento')
        # b-maq: el software de la máquina es el del catálogo (Maquina.software, a través de su software instalado):
        # viaja en la hoja «Software instalado», con su origen y desde cuándo (en la hoja «Máquinas», vacío)
        movil = Maquina.objects.get(nombre='MOVIL-01')
        SoftwareInstalado.objects.create(maquina=movil, software=base_17, origen='automatico', desde=date(2026, 2, 1))
        movil.software.add(Software.objects.create(nombre='Lector de PDF', version='24.1'))
        # b-maq: el perfil de acceso de una máquina y el de un clúster, y las etiquetas de un clúster. Los perfiles
        # no van en el Excel: este se queda en la base vaciada, como el que se crea a mano en la nueva antes de importar
        # (se vuelven a enlazar por su nombre). Y una virtual alojada, en el clúster de su anfitrión
        instalacion[PerfilAcceso].extend([v2c.pk, pve.pk])
        con_perfil = Cluster.objects.create(nombre='Clúster con perfil', plataforma='proxmox', perfil_de_acceso=pve)
        con_perfil.etiquetas.set([Etiqueta.objects.create(nombre='Renovar en 2027', color='d63939')])
        hipervisor = Maquina.objects.create(nombre='PVE-CON-PERFIL', categoria=CategoriaMaquina.objects.get(
            nombre='Hipervisor'), cluster=con_perfil, perfil_de_acceso=v2c)
        Maquina.objects.create(nombre='VM-DEL-PVE', tipo='virtual', host=hipervisor)
        # b-maq: una máquina con dos MACs (viajan en la hoja MACs; en la de máquinas, vacía), su IP principal en un
        # VRF (en la hoja Direcciones IP, con Principal) y un campo personalizado de su categoría
        funda = CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Nº de la funda',
                                                  categoria=CategoriaMaquina.objects.get(nombre='Portátil'))
        dos_macs = Maquina.objects.create(nombre='PORTATIL-DOS-MACS', categoria=funda.categoria,
                                          campos_extra={funda.clave: 'F-0042'})
        for direccion, descripcion in (('02:00:00:13:00:01', 'Cable'), ('02:00:00:13:00:02', 'Wifi')):
            MAC.objects.create(direccion=direccion, maquina=dos_macs, descripcion=descripcion)
        dos_macs.ip_principal = DireccionIP.objects.create(direccion=ip_interface('10.10.0.40/24'), vrf=gestion,
                                                           maquina=dos_macs)
        dos_macs.save()
        # b-per
        # un tipo de periférico que la instalación nueva no trae (los cuatro suyos se quedan), con su plural, su
        # icono y su orden, fuera del menú y que no se presta; aún sin periféricos
        docking = TipoPeriferico.objects.create(nombre='Docking', nombre_plural='Dockings',
                                                icono_propio='ti-plug-connected', orden=9, en_menu=False,
                                                se_presta=False)
        # «Solo para el tipo de periférico», uno del catálogo (por su nombre en la hoja de los campos): uno de los
        # monitores, con su valor en uno, y otro de ese tipo nuevo
        marco = CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Marco',
                                                  tipo_periferico=TipoPeriferico.objects.get(nombre='Monitor'))
        Periferico.objects.filter(num_inventario='MON-0001').update(campos_extra={marco.clave: 'Negro'})
        puertos = CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Puertos USB-C',
                                                    tipo='numero', tipo_periferico=docking)
        # la hoja de todos los periféricos (una sola): uno de ese tipo nuevo, con su campo, en una ubicación por su
        # ruta; un monitor con el valor de un campo de otro tipo (entra tal cual); el nº de serie de uno sin nº de
        # inventario, también en otro que lo tiene (dado de alta después: cada uno vuelve con lo suyo), y dos sin nº de
        # inventario con el mismo nº de serie (se lo queda el más antiguo, exporta_global)
        Periferico.objects.create(tipo=docking, num_inventario='DOC-0001', campos_extra={puertos.clave: '3'},
                                  ubicacion=rack, comentarios='En el rack de la planta 1')
        Periferico.objects.create(tipo=TipoPeriferico.objects.get(nombre='Monitor'), num_serie='MON-AJENO',
                                  campos_extra={puertos.clave: '2'})
        for inventario in ('', 'INV-COMPARTIDA'):
            Periferico.objects.create(tipo=docking, num_inventario=inventario, num_serie='SER-COMPARTIDA')
        for _ in range(2):
            Periferico.objects.create(tipo=TipoPeriferico.objects.get(nombre='Otro'), num_serie='SER-DOBLE')
        # quién lo tiene: uno retirado con su fecha de baja y otro con su departamento (un grupo de dentro de otro),
        # conectado a una máquina creada aquí (no a una de los datos de ejemplo, que pueden cambiar de nombre), con un
        # proveedor que solo usa él y su última verificación
        # (la «Persona sin login» sigue de responsable del que no tiene modelo)
        Periferico.objects.create(tipo=TipoPeriferico.objects.get(nombre='Otro'), num_inventario='RET-0001',
                                  estado='retirado', fecha_baja=date(2026, 3, 2), comentarios='Se rompió el soporte')
        aula = Maquina.objects.create(nombre='PC-AULA-01', categoria=categoria['Sobremesa'])
        Periferico.objects.create(tipo=TipoPeriferico.objects.get(nombre='Monitor'), num_inventario='MON-AULA-01',
                                  departamento=sistemas, ultima_verificacion=date(2026, 6, 15),
                                  conectado_a=aula,
                                  proveedor=Proveedor.objects.create(nombre='Pantallas Ejemplo S.L.'),
                                  fecha_compra=date(2026, 1, 20), fin_garantia=date(2029, 1, 20))
        # b-ref: las personas, por su clave (lo primero que tengan de login, código y correo): una sin login cuyo correo
        # tiene también otra con login y otra con solo un código que tiene también otra con login, en una licencia, sus
        # asignaciones (una terminada), una aplicación y un certificado. Vuelven las mismas, no las que tienen login
        por_correo = Contacto.objects.create(nombre='Sin login, por su correo', correo='compartido@example.org')
        Contacto.objects.create(nombre='Con login y el mismo correo', login='con.correo',
                                correo='compartido@example.org')
        por_codigo = Contacto.objects.create(nombre='Sin login, por su código', codigo='COD-77')
        Contacto.objects.create(nombre='Con login y el mismo código', login='con.codigo', codigo='COD-77')
        de_las_claves = Licencia.objects.create(producto='Licencia de las claves', responsable=por_correo)
        AsignacionLicencia.objects.create(licencia=de_las_claves, contacto=por_codigo)
        AsignacionLicencia.objects.create(licencia=de_las_claves, contacto=por_correo, desde=date(2025, 1, 1),
                                          hasta=date(2025, 6, 30))
        Aplicacion.objects.create(nombre='Aplicación de las claves', responsable=por_codigo,
                                  responsable_funcional=por_correo)
        Certificado.objects.create(nombre_comun='claves.example.org', caducidad=date(2027, 1, 1),
                                   responsable=por_codigo)
        # b-ref: el responsable de una sede, de una ubicación y de un grupo (plantillas automáticas), por su
        # clave, y ese grupo, dentro de otro, en «Usada por» y en el Departamento de una licencia (por su ruta)
        Sede.objects.create(nombre='Sede de las claves', responsable=por_correo)
        Ubicacion.objects.create(sede=Sede.objects.order_by('pk').first(), nombre='Sala de las claves',
                                 responsable=por_codigo)
        de_las_claves.departamento = GrupoContactos.objects.create(
            nombre='Grupo de las claves', padre=GrupoContactos.objects.order_by('pk').first(), responsable=por_codigo)
        de_las_claves.save()
        Aplicacion.objects.get(nombre='Aplicación de las claves').usada_por.set([de_las_claves.departamento])
        # b-ref: una máquina retirada y otra en uso que se llaman igual (se reutiliza el hostname), cada una
        # con su software instalado; solo con el estado Retirada (con el parche de las pruebas, las averiadas de los
        # datos de ejemplo contarían como retiradas)
        if hasattr(Maquina, 'RETIRADOS'):
            for num_serie, (nombre, retirada, software) in REUSADAS.items():
                reusada = Maquina.objects.create(nombre=nombre, categoria=categoria['Sobremesa'], num_serie=num_serie,
                                                 **({'estado': RETIRADA} if retirada else {}))
                for nombre_software, version in software:
                    SoftwareInstalado.objects.create(maquina=reusada, software=Software.objects.create(
                        nombre=nombre_software, version=version))
        # b-ref: otra sede, otra ubicación (en ella) y otro grupo cuyo responsable es la persona con solo un
        # correo que tiene también otra con login: la hoja Personas va detrás, y se pone al acabar (segunda pasada)
        de_la_segunda = Sede.objects.create(nombre='Sede de la segunda pasada', responsable=por_correo)
        Ubicacion.objects.create(sede=de_la_segunda, nombre='Sala de la segunda pasada', responsable=por_correo)
        GrupoContactos.objects.create(nombre='Grupo de la segunda pasada', responsable=por_correo)
        cls.esperado = esperado()
        carpeta = tempfile.TemporaryDirectory()
        cls.addClassCleanup(carpeta.cleanup)
        cls.fichero = str(Path(carpeta.name) / 'todo.xlsx')
        cls.exportado = io.StringIO()
        call_command('exporta_global', cls.fichero, stdout=cls.exportado)
        # vacía: borra lo que no venía con la instalación (las restricciones se comprueban al acabar)
        with connection.cursor() as cursor:
            cursor.execute('SET CONSTRAINTS ALL DEFERRED')
            for m, pks in instalacion.items():
                cursor.execute(f'DELETE FROM {m._meta.db_table} WHERE NOT ({m._meta.pk.column} = ANY(%s))', [pks])
        cls.vacia = cuenta()

    def importa(self, fichero=None, **opciones):
        salida = io.StringIO()
        call_command('importa_global', fichero or self.fichero, stdout=salida, stderr=io.StringIO(), **opciones)
        return salida.getvalue()

    def test_vuelve_todo(self):
        self.assertEqual(self.vacia['maquinas.Maquina'], 0)
        self.assertIn('Máquina «pc-repé» → «pc-repé (2)»', self.exportado.getvalue())
        # cada hoja con su columna ID delante (importa_global no la mira: aquí sus filas ya no están) y, con VRFs,
        # su hoja y sus columnas aunque «Usa VRF» esté sin marcar
        libro = load_workbook(self.fichero, read_only=True)
        self.assertEqual({next(h.iter_rows(max_row=1, values_only=True))[0] for h in libro.worksheets}, {'ID'})
        self.assertIn('VRF', libro.sheetnames)
        self.assertIn('VRF', next(libro['Segmentos'].iter_rows(max_row=1, values_only=True)))
        libro.close()
        self.assertIn('Hay VRFs y «Usa VRF» está sin marcar', self.exportado.getvalue())
        self.assertFalse(Ajustes.actuales().usa_vrf)
        # sin los topes de la web: de filas por hoja ni de objetos que se miran para encontrar uno por su nombre
        with mock.patch('importacion.automaticas.MAX_INDICE', 1), mock.patch('importacion.lectura.MAX_FILAS_LEIDAS', 3):
            self.assertIn('Máquinas: ', self.importa())
        self.assertEqual(diferencias(self.esperado, volcado()), [])
        self.assertEqual(Maquina.objects.get(nombre='KIOSCO-01').campos_extra, {'pantalla_tactil': True, 'contrato': 'C-1'})
        # lo pegado de Word: el salto, como un salto de línea (en el nombre, un espacio), y lo demás, fuera, con su nota
        self.assertIn('Máquina «PEGADO DE-WORD»: sin los caracteres de control de comentarios, nombre, sus campos '
                      'personalizados (no caben en un Excel)', self.exportado.getvalue())
        pegado = Maquina.objects.get(nombre='PEGADO DE-WORD')
        self.assertEqual(pegado.campos_extra, {'contrato': 'C\n2'})
        self.assertEqual(pegado.comentarios, 'Línea pegada de Word\nsegunda línea\n\nTenía caracteres de control, que '
                                             'no caben en un Excel, en comentarios, nombre, sus campos personalizados: '
                                             'los saltos de línea de Word, como saltos de línea; los demás, quitados '
                                             '(migración).')
        # el software instalado, con sus dos versiones del mismo software (desde se compara en el volcado)
        self.assertEqual(sorted(SoftwareInstalado.objects.exclude(software__nombre=REUSADO)
                                .values_list('software__version', 'maquina__nombre')),
                         [('1.2-3', 'vm-antes'), ('16', 'host-despues'), ('16', 'vm-antes'), ('17', 'MOVIL-01'),
                          ('17', 'host-despues'), ('24.1', 'MOVIL-01')])
        self.assertEqual(Maquina.objects.get(nombre='vm-antes').host.nombre, 'host-despues')
        self.assertTrue(Ajustes.actuales().usa_vrf)                 # trae VRFs: la nueva los usa
        # las ubicaciones, con su ruta y su responsable; el «Rack 1» de otro sitio de su sede, apañado al exportar
        # mientras la Ubicación de las máquinas aún va por su nombre (exporta_global._de_las_ubicaciones)
        if getattr(Maquina, 'POR_SU_RUTA', ()):
            rack = 'Rack 1'
            self.assertNotIn('Ubicación «Rack 1» →', self.exportado.getvalue())
        else:
            rack = 'Rack 1 (2)'
            self.assertIn('Ubicación «Rack 1» → «Rack 1 (2)»', self.exportado.getvalue())
        self.assertEqual(Maquina.objects.get(nombre='EN-OTRO-RACK-1').ubicacion.ruta, f'Planta 1 / {rack}')
        # las que llevan los separadores de las rutas en su nombre, con « - » (y lo de dentro, con su ruta)
        for antes, despues in (('Sede «Almacén · Polígono»', '«Almacén - Polígono»'),
                               ('Ubicación «Nave 2 / Ala B»', '«Nave 2 - Ala B»'),
                               ('Ubicación «Nave 3 /Ala C»', '«Nave 3 - Ala C»')):
            self.assertIn(f'{antes} → {despues}', self.exportado.getvalue())
        self.assertEqual(Ubicacion.objects.get(nombre='Estantería').ruta, 'Nave 2 - Ala B / Estantería')
        self.assertEqual(Contacto.objects.get(nombre='Persona en el almacén').ubicacion.texto_completo(),
                         'Almacén - Polígono · Nave 3 - Ala C / Puesto 1')
        self.assertEqual(Ubicacion.objects.get(nombre='Hueco').padre.texto_completo(),
                         f'Sede central · Planta 1 / {rack}')
        self.assertIsNotNone(Ubicacion.objects.get(ruta='Sala nueva / CPD').responsable)
        # las personas, con lo suyo
        externa = Contacto.objects.get(codigo='PRV-12', login=None)
        self.assertEqual((externa.tipo, externa.empresa.nombre, externa.sede.nombre, externa.ubicacion.texto_completo(),
                          externa.fecha_alta), ('externa', 'Externa Ejemplo S.L.', 'Almacén - Polígono',
                                                f'Sede central · Planta 1 / {rack}', date(2025, 3, 1)))
        self.assertEqual(Contacto.objects.get(nombre='Persona en su sede').ubicacion.ruta, f'Planta 1 / {rack} / Hueco')
        self.assertEqual(Contacto.objects.filter(codigo='PRV-12', correo='tecnica@example.net').count(), 2)
        self.assertEqual(Contacto.objects.get(login='cuenta.ejemplo').cuenta.username, 'cuenta.ejemplo')
        self.assertEqual(sorted(Contacto.objects.filter(activo=False).values_list('fecha_baja', flat=True),
                                key=str), [date(2025, 6, 30), None])
        # los grupos de personas, con su ruta, su responsable y sus etiquetas (la hoja de los grupos va antes que la de
        # las personas: su responsable se pone al acabar), y el de la « / », apañado
        micro = GrupoContactos.objects.get(nombre='Microinformática')
        self.assertEqual(micro.ruta, 'Grupo nuevo / Informática / Sistemas / Microinformática')
        self.assertEqual(micro.padre.descripcion, 'Servidores y red')
        self.assertIn('Departamental', [e.nombre for e in micro.padre.etiquetas.all()])
        self.assertIsNotNone(micro.padre.responsable)
        self.assertIn('Grupo de personas «Calidad / Auditoría» → «Calidad - Auditoría»', self.exportado.getvalue())
        self.assertEqual(sorted(str(g) for g in Contacto.objects.get(login='persona.micro').grupos.all()),
                         ['Calidad - Auditoría / Auditoría interna',
                          'Grupo nuevo / Informática / Sistemas / Microinformática'])
        tienda = Certificado.objects.get(nombre_comun='tienda.example.org')
        self.assertEqual((tienda.num_serie, tienda.huella, tienda.origen), ('0A1B2C3D4E5F', 'AB' * 32, 'a_mano'))
        renovacion = Certificado.objects.get(nombre_comun='renovado.example.org', caducidad=date(2027, 3, 1))
        self.assertEqual((renovacion.sustituye_a.caducidad, renovacion.sustituye_a.retirado), (date(2026, 3, 1), True))
        self.assertEqual(Certificado.objects.get(nombre_comun='gemelo.example.org', caducidad=date(2028, 6, 1))
                         .sustituye_a.num_serie, '01')
        exportado = self.exportado.getvalue()
        self.assertIn('Certificado «gemelo.example.org» → «gemelo.example.org (2)» (otro se llama igual y caduca el '
                      'mismo día)', exportado)
        self.assertNotIn('doble.example.org', exportado)
        self.assertIn('Despliegue «Cache» → «Cache (2)»', exportado)
        cache = Despliegue.objects.get(funcion='Cache (2)')
        self.assertEqual((cache.entorno, cache.comentarios), ('pruebas', 'Se llamaba «Cache» (migración).'))
        self.assertEqual(Certificado.objects.filter(nombre_comun='doble.example.org').count(), 2)
        self.assertEqual(sorted(PuertoAbierto.objects.values_list('puerto', 'estado', 'ip__vrf__nombre')),
                         [(161, 'confirmado', None), (8080, 'cerrado', None), (8080, 'nuevo', 'Gestión de pruebas')])
        self.assertEqual(sorted(Rango.objects.exclude(servidor_dhcp=None)
                                .values_list('descripcion', 'servidor_dhcp__nombre')),
                         [('DHCP de la oficina norte', 'vm-antes'), ('DHCP de los puestos', 'fw01')])
        self.assertEqual(sorted(Segmento.objects.filter(red__dentro_de=red('10.30.0.0/16'))
                                .values_list('descripcion', 'en_menu')),
                         [('Contenedor en el menú', True), ('Fuera del menú', False)])
        troncal = PuertoRed.objects.get(maquina__nombre='sw-core', puerto='Gi1/0/48')
        self.assertEqual((troncal.vlans_permitidas, troncal.es_enlace_manual), ([1, 2, 3, 10, 4094], True))
        self.assertEqual(Enlace.objects.get(puerto_a=troncal).puerto_b.maquina.nombre, 'sw-planta1')
        self.assertEqual(Enlace.objects.get(puerto_a__puerto='Gi1/0/2').equipo_b.nombre, 'pc-repé (2)')
        self.assertEqual(sorted(MacVista.objects.values_list('vlan', flat=True), key=str), [10, 4094, None])
        self.assertEqual(PuertoRed.objects.get(puerto='eth0').campos_extra, {'roseta': 'R-07'})
        # lo de conexiones llega por sus plantillas: de dónde llegó, «Plantilla»
        self.assertEqual({*MacVista.objects.values_list('origen', flat=True),
                          *Enlace.objects.values_list('origen', flat=True)}, {'plantilla'})
        with self.assertRaisesMessage(CommandError, 'Esta instalación ya tiene datos ('):       # otra vez, no
            self.importa()

    def test_la_ultima_respuesta_de_las_ips(self):
        """Una IP «Candidata a liberar» llega con desde cuándo no responde: su Última respuesta, en la hora de aquí y
        al minuto; la que nunca ha respondido, sin ella."""
        libro = load_workbook(self.fichero, read_only=True)
        filas = list(libro['Direcciones IP'].iter_rows(values_only=True))
        libro.close()
        en_excel = {fila[filas[0].index('Dirección *')]: fila[filas[0].index('Última respuesta')] for fila in filas[1:]}
        self.assertEqual((en_excel['10.10.30.98/24'], en_excel['10.10.30.97/24']), ('20/08/2026 18:47', None))
        self.importa()
        callada = DireccionIP.objects.get(direccion__host_es='10.10.30.98')
        self.assertEqual((callada.estado, callada.ultima_respuesta), ('candidata', self.callada.replace(second=0)))
        nunca = DireccionIP.objects.get(direccion__host_es='10.10.30.97')
        self.assertEqual((nunca.estado, nunca.ultima_respuesta), ('candidata', None))
        # la de los datos de ejemplo (75 días sin responder), igual
        ejemplo = DireccionIP.objects.get(direccion__host_es='10.10.30.99')
        self.assertEqual(ejemplo.estado, 'candidata')
        self.assertGreater(timezone.now() - ejemplo.ultima_respuesta, timedelta(days=74))

    def test_lo_que_apunto_la_lectura_snmp(self):
        """El programa que dio de alta la lectura SNMP vuelve con su «Alta automática», y su instalación, Automático y
        con la última vez que lo vio, en la hora de aquí y al minuto: la lectura lo sigue reconociendo y lo quita
        cuando deja de verlo. Lo apuntado a mano vuelve «A mano», sin última vez."""
        libro = load_workbook(self.fichero, read_only=True)
        catalogo = list(libro['Software'].iter_rows(values_only=True))
        instalado = list(libro['Software instalado'].iter_rows(values_only=True))
        libro.close()
        alta = {fila[1]: fila[catalogo[0].index('Alta automática')] for fila in catalogo[1:]}
        self.assertEqual((alta['paquete-de-ejemplo'], alta['Lector de PDF']), ('Sí', 'No'))
        columnas = [instalado[0].index(c) for c in ('Máquina *', 'Software *', 'Origen', 'Última vez visto')]
        filas = {tuple(fila[i] for i in columnas[:2]): tuple(fila[i] for i in columnas[2:]) for fila in instalado[1:]}
        self.assertEqual(filas[('vm-antes', 'paquete-de-ejemplo')], ('Automático', '30/11/2026 10:15'))
        self.assertEqual(filas[('MOVIL-01', 'Lector de PDF')], ('A mano', None))
        self.importa()
        paquete = SoftwareInstalado.objects.get(software__nombre='paquete-de-ejemplo')
        self.assertEqual((paquete.software.automatico, paquete.origen, paquete.ultima_vez, paquete.desde),
                         (True, 'automatico', self.visto.replace(second=0), date(2026, 11, 2)))
        lector = SoftwareInstalado.objects.get(software__nombre='Lector de PDF')
        self.assertEqual((lector.software.automatico, lector.origen, lector.ultima_vez), (False, 'a_mano', None))

    def test_los_perfiles_de_acceso_no_van(self):
        self.assertIn('No van:\n', self.exportado.getvalue())
        self.assertIn('\n  Perfiles de acceso: 3 (no se importan: en la nueva se crean a mano)\n',
                      self.exportado.getvalue())
        libro = load_workbook(self.fichero, read_only=True)
        self.assertNotIn('Perfiles de acceso', libro.sheetnames)
        self.assertFalse(any(COMUNIDAD in str(c) for hoja in libro for fila in hoja.iter_rows(values_only=True)
                             for c in fila if c))
        libro.close()
        # los que se crean a mano en la nueva antes de importar (lo dice la guía) no la dan por «con datos»
        PerfilAcceso.objects.create(nombre='Creado en la nueva', tipo='snmp_v3', usuario='lector')
        self.importa()
        # (y los de b-maq, que se quedan en la base vaciada: IdaYVuelta.setUpTestData)
        self.assertEqual(sorted(PerfilAcceso.objects.values_list('nombre', flat=True)), ['Creado en la nueva',
                                                                                        'Planta v2c',
                                                                                        'Proxmox de planta'])

    def test_los_equipos_descubiertos_vuelven(self):
        """La cola va en la hoja de su plantilla (Resultado de escaneo), con lo que pusieron el descubrimiento y la
        revisión, y vuelve tal cual (test_vuelve_todo lo compara campo a campo). Cuándo se vio y se revisó vuelve
        como lo escribe la exportación (al minuto; la hora de aquí, la pone exportar.py)."""
        self.assertIn('\nResultado de escaneo: 7\n', self.exportado.getvalue())     # y los 4 de los datos de ejemplo
        libro = load_workbook(self.fichero, read_only=True)
        filas = list(libro['Resultado de escaneo'].iter_rows(values_only=True))
        libro.close()
        titulos = [str(c).removesuffix(' *') for c in filas[0]]
        def clave(mac, ip):         # su MAC o, sin ella, su IP (los de los datos de ejemplo no tienen todos IP)
            return str(mac or '').lower() or ip
        exportado = {clave(fila[titulos.index('MAC')], fila[titulos.index('IP')]): dict(zip(titulos, fila))
                     for fila in filas[1:]}
        self.importa()
        asociado = EquipoDescubierto.objects.get(mac='00:00:5e:00:53:01')
        self.assertEqual((asociado.estado, asociado.maquina.nombre, asociado.revisado_por.username,
                          asociado.visto_por.nombre, asociado.fuente, str(asociado.ip), asociado.campos_extra),
                         ('asociado', 'vm-antes', 'revisora.ejemplo', 'host-despues', 'snmp_macs', '10.10.30.150',
                          {'toma': 'T-12'}))
        ignorado = EquipoDescubierto.objects.get(mac='00:00:5e:00:53:02')
        self.assertEqual((ignorado.estado, ignorado.motivo, ignorado.ip), ('ignorado', 'Es de una visita', None))
        solo_ip = EquipoDescubierto.objects.get(mac=None)
        self.assertEqual((solo_ip.estado, solo_ip.maquina, str(solo_ip.ip)), ('pendiente', None, '10.10.30.151'))
        for e in (asociado, ignorado, solo_ip):
            de_la_hoja = exportado[clave(e.mac, str(e.ip) if e.ip else None)]
            with self.subTest(str(e)):
                self.assertEqual((e.primera_vez, e.ultima_vez, e.revisado),
                                 tuple(fecha_y_hora(de_la_hoja[t]) for t in ('Primera vez visto', 'Última vez visto',
                                                                              'Revisado el')))
        self.assertEqual(asociado.primera_vez.second, 0)
        self.assertIsNotNone(solo_ip.revisado)

    def test_simular_no_guarda_nada(self):
        with CaptureQueriesContext(connection) as consultas:
            self.assertIn('Simulado: no se ha guardado nada.', self.importa(simular=True))
        self.assertEqual(cuenta(), self.vacia)
        # una cada vez, como en la web: dos a la vez lo crearían todo dos veces
        self.assertIn('pg_advisory_xact_lock', consultas.captured_queries[1]['sql'])

    def cambia(self, cambio):
        """El Excel exportado, con un cambio hecho en él: cambio(libro)."""
        libro = load_workbook(self.fichero)
        cambio(libro)
        malo = self.fichero.replace('todo', 'malo')
        libro.save(malo)
        return malo

    def test_una_fila_mala_y_no_se_guarda_nada(self):
        # el nombre, que es obligatorio
        def sin_nombre(libro):
            hoja = libro['Máquinas']
            nombres = next(hoja.iter_cols(min_col=columna(hoja, 'Nombre'), max_col=columna(hoja, 'Nombre')))
            categorias = next(hoja.iter_cols(min_col=columna(hoja, 'Categoría'), max_col=columna(hoja, 'Categoría')))
            fila = next(c.row for c in categorias if c.value == 'Sobremesa')        # un PC, con su IP y su licencia
            hoja.cell(fila, columna(hoja, 'Nombre'), '')
        malo = self.cambia(sin_nombre)
        errores = io.StringIO()
        # y las que van con ella: su IP, su MAC, su licencia, el monitor de los datos de ejemplo conectado a ella
        # (perifericos/ejemplo.py: el MON-0001, en el PC-0001) y el préstamo de ese monitor (el de c-pre de aquí arriba)
        with self.assertRaisesRegex(CommandError, r'Todo o nada: 6 filas con errores; la \d+ de la hoja «Máquinas»: '
                                                  r'Nombre: falta \(es obligatoria\)\. No se ha guardado nada\.'):
            call_command('importa_global', malo, stdout=io.StringIO(), stderr=errores)
        self.assertRegex(errores.getvalue(), r'Hoja «Máquinas», fila \d+: Nombre: falta \(es obligatoria\)')
        self.assertEqual(cuenta(), self.vacia)

    def test_la_misma_en_dos_hojas_es_un_error(self):
        """Lo que ya ha creado otra fila no «está ya»: serían dos filas en una."""
        def cambio(libro):
            # en una hoja de antes (la de los portátiles), una que ya está en la de hoy
            maquinas, portatil = libro['Máquinas'], libro.create_sheet('Portátil')
            portatil.append(['Nombre *'])
            portatil.append([maquinas.cell(2, columna(maquinas, 'Nombre')).value])
        malo = self.cambia(cambio)
        errores = io.StringIO()
        with self.assertRaisesMessage(CommandError, 'No se ha guardado nada.'):
            call_command('importa_global', malo, stdout=io.StringIO(), stderr=errores)
        self.assertRegex(errores.getvalue(), r'Repetida en el fichero: es la misma que la hoja «(Máquinas|Portátil)», '
                                             r'fila \d+ \(el mismo nombre\)\.')
        self.assertEqual(cuenta(), self.vacia)

    def test_un_host_que_no_esta_es_un_error(self):
        """El host que no se encuentra al revisar la virtual se busca al acabar todas las hojas: si no está, es un
        error de su fila."""
        def cambio(libro):
            hoja = libro['Máquinas']
            alojada = next(c.column for c in hoja[1] if c.value.startswith('Alojada en'))
            nombres = next(hoja.iter_cols(min_col=columna(hoja, 'Nombre'), max_col=columna(hoja, 'Nombre')))
            hoja.cell(next(c.row for c in nombres if c.value == 'VM-EN-NODO-01'), alojada, 'NODO-QUE-NO-ESTA')
        errores = io.StringIO()
        with self.assertRaisesMessage(CommandError, 'No se ha guardado nada.'):
            call_command('importa_global', self.cambia(cambio), stdout=io.StringIO(), stderr=errores)
        self.assertRegex(errores.getvalue(), r'Hoja «Máquinas», fila \d+: Alojada en: no hay ninguna máquina que se '
                                             r'llame «NODO-QUE-NO-ESTA»')
        self.assertEqual(cuenta(), self.vacia)

    def test_lo_que_no_se_lee_se_dice_antes(self):
        malo = self.cambia(lambda libro: libro.create_sheet('Hoja1'))
        with self.assertRaisesMessage(CommandError, 'Todo o nada: hay hojas o columnas que no se leen (1); la hoja '
                                                    '«Hoja1»: no es de ninguna plantilla.'):
            self.importa(malo)
        with (mock.patch('importacion.lectura.MAX_BYTES_GRANDE', 1000), mock.patch.object(Path, 'read_bytes') as lee,
              self.assertRaisesMessage(CommandError, 'El fichero ocupa más de 0 MB.')):
            self.importa()
        lee.assert_not_called()                     # sin leerlo entero

    def test_si_algo_falla_al_crear_se_deshace_todo(self):
        errores = io.StringIO()
        with (mock.patch.object(ReglaLicencia, 'crea', side_effect=ValidationError('No se puede.')),
              self.assertRaisesMessage(CommandError, 'No se ha guardado nada.')):
            call_command('importa_global', self.fichero, stdout=io.StringIO(), stderr=errores)
        self.assertIn('Hoja «Licencias», fila 2: No se puede.', errores.getvalue())
        self.assertEqual(cuenta(), self.vacia)

    def test_una_sola_hoja_de_perifericos(self):
        # b-per: todos los periféricos en la hoja de su plantilla, con su tipo en una columna (no una hoja por tipo)
        libro = load_workbook(self.fichero, read_only=True)
        self.assertIn('Periféricos', libro.sheetnames)
        self.assertFalse({'Monitores', 'Cámaras', 'Micrófonos', 'Otros periféricos'} & set(libro.sheetnames))
        cabecera = next(libro['Periféricos'].iter_rows(max_row=1, values_only=True))
        libro.close()
        self.assertEqual(cabecera[:2], ('ID', 'Tipo *'))
        self.assertIn('Puertos USB-C', cabecera)
        # quién lo tiene, su proveedor y sus fechas (test_vuelve_todo los compara campo a campo)
        for titulo in ('Fecha de baja', 'Responsable', 'Departamento', 'Conectado a', 'Proveedor',
                       'Última verificación'):
            self.assertIn(titulo, cabecera)
        self.assertNotIn('Usuario', cabecera)
        self.assertIn('Periférico «Otro · SER-DOBLE»: sin nº de serie «SER-DOBLE» (es el de «Otro · SER-DOBLE»)',
                      self.exportado.getvalue())

    def test_los_campos_personalizados_por_su_nombre(self):
        # b-per: en su hoja, la Tabla y el tipo de periférico por su nombre (el campo de un tipo, el de la hoja única)
        libro = load_workbook(self.fichero, read_only=True)
        filas = list(libro['Campos personalizados'].iter_rows(values_only=True))
        libro.close()
        cabecera = filas[0]
        por_nombre = {f[cabecera.index('Nombre *')]: f for f in filas[1:]}
        for nombre, tabla, tipo in (('Puertos USB-C', 'Periféricos', 'Docking'), ('Marco', 'Periféricos', 'Monitor'),
                                    ('Contrato', 'Máquinas', None)):
            with self.subTest(nombre):
                self.assertEqual(por_nombre[nombre][cabecera.index('Tabla *')], tabla)
                self.assertEqual(por_nombre[nombre][cabecera.index('Solo para el tipo de periférico')], tipo)

    def test_no_exporta_si_se_quedaria_algo_fuera(self):
        # una hoja que solo lleva parte de su tabla (lo que pone sola la plantilla es su filtro)
        Maquina.objects.create(nombre='FUERA-01')
        sin = [replace(p, fijos={'categoria': 'Sobremesa'}) if p.clave == 'maquinas' else p for p in todas()]
        fuera = Maquina.objects.exclude(categoria__nombre='Sobremesa').count()
        with (mock.patch('importacion.management.commands.exporta_global.todas', return_value=sin),
              self.assertRaisesMessage(CommandError, f'No se exportaría todo: {fuera} de máquinas')):
            call_command('exporta_global', self.fichero.replace('todo', 'otro'), stdout=io.StringIO())

    @skipUnless(hasattr(Maquina, 'RETIRADOS'), 'sin el estado Retirada (lo prueba con el parche tests_no_retiradas)')
    def test_la_retirada_y_la_que_se_llama_igual(self):
        """b-ref: cada una con su software instalado (el volcado de test_vuelve_todo compara por el nombre y
        no las distingue)."""
        self.importa()
        en_su_maquina(self, REUSADAS)

    def test_las_personas_por_su_clave(self):
        """b-ref: cada persona sale por su clave, también la que comparte su correo o su código con otra que tiene
        login (test_vuelve_todo comprueba que vuelven las mismas)."""
        libro = load_workbook(self.fichero, read_only=True)

        def fila(hoja, titulo, valor):
            filas = list(libro[hoja].iter_rows(values_only=True))
            titulos = [str(c).removesuffix(' *') for c in filas[0]]
            return next(dict(zip(titulos, f)) for f in filas[1:] if f[titulos.index(titulo)] == valor)
        licencia = fila('Licencias', 'Producto', 'Licencia de las claves')
        aplicacion = fila('Aplicaciones', 'Nombre', 'Aplicación de las claves')
        certificado = fila('Certificados', 'Nombre (CN)', 'claves.example.org')
        asignaciones = [f for f in libro['Asignaciones de licencias'].iter_rows(values_only=True)
                        if 'Licencia de las claves' in f]
        libro.close()
        self.assertEqual((licencia['Responsable'], aplicacion['Responsable técnico'],
                          aplicacion['Responsable funcional'], certificado['Responsable']),
                         ('compartido@example.org', 'COD-77', 'compartido@example.org', 'COD-77'))
        self.assertEqual(sorted(c for f in asignaciones for c in f if c in ('COD-77', 'compartido@example.org')),
                         ['COD-77', 'compartido@example.org'])

    def test_las_personas_y_los_grupos_de_las_automaticas(self):
        """b-ref: el responsable de una sede, una ubicación y un grupo sale por su clave, y el grupo (uno
        dentro de otro), por su ruta en «Usada por» y en el Departamento (test_vuelve_todo comprueba que vuelven los
        mismos)."""
        libro = load_workbook(self.fichero, read_only=True)

        def fila(hoja, titulo, valor):
            filas = list(libro[hoja].iter_rows(values_only=True))
            titulos = [str(c).removesuffix(' *') for c in filas[0]]
            return next(dict(zip(titulos, f)) for f in filas[1:] if f[titulos.index(titulo)] == valor)
        sede, sala = fila('Sedes', 'Nombre', 'Sede de las claves'), fila('Ubicaciones', 'Nombre', 'Sala de las claves')
        grupo = fila('Grupos de personas', 'Nombre', 'Grupo de las claves')
        licencia = fila('Licencias', 'Producto', 'Licencia de las claves')
        aplicacion = fila('Aplicaciones', 'Nombre', 'Aplicación de las claves')
        libro.close()
        ruta = f'{grupo["Dentro de"]} / Grupo de las claves'       # el de arriba, con la suya
        self.assertEqual((sede['Responsable'], sala['Responsable'], grupo['Responsable']),
                         ('compartido@example.org', 'COD-77', 'COD-77'))
        self.assertEqual((licencia['Departamento'], aplicacion['Usada por']), (ruta, ruta))

    def test_los_responsables_de_la_hoja_personas(self):
        """b-ref: el responsable de una sede, una ubicación y un grupo que es una persona de la hoja Personas
        (que va detrás) sale por su clave, aunque otra con login tenga su mismo correo; test_vuelve_todo comprueba que
        vuelven los mismos, campo a campo (se ponen al acabar: proceso.Analisis._segundas_pasadas)."""
        libro = load_workbook(self.fichero, read_only=True)
        orden = libro.sheetnames
        salida = []
        for hoja in ('Sedes', 'Ubicaciones', 'Grupos de personas'):
            filas = list(libro[hoja].iter_rows(values_only=True))
            titulos = [str(c).removesuffix(' *') for c in filas[0]]
            salida += [f[titulos.index('Responsable')] for f in filas[1:]
                       if f[titulos.index('Nombre')] in ('Sede de la segunda pasada', 'Sala de la segunda pasada',
                                                         'Grupo de la segunda pasada')]
        libro.close()
        self.assertEqual(salida, ['compartido@example.org'] * 3)
        self.assertLess(orden.index('Grupos de personas'), orden.index('Personas'))


class LoQueNoCabeEnUnExcel(TestCase):
    """Lo que exporta_global no podía escribir en un Excel sin perder algo, sin decir nada: dos hojas que se llaman igual
    (openpyxl llamaba a la segunda «Accesos1» y el Excel ya no se importaba) y un texto más largo de lo que cabe en una
    celda (openpyxl lo cortaba)."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.fichero = Path(carpeta.name) / 'todo.xlsx'

    def test_una_categoria_que_se_llama_como_otra_hoja(self):
        """Las máquinas van en una sola hoja, con su categoría en una columna: una categoría que se llama como la hoja de
        otra plantilla (también una automática: «Accesos») no se lleva ninguna. Su hoja de una por categoría (la que se
        sigue leyendo) lleva « (máquinas)» detrás y, si también está, un número; la que se llama así de verdad se queda
        la suya."""
        for nombre in ('Accesos', 'Monitores', 'Monitores (máquinas)', 'fabricantes'):
            Maquina.objects.create(nombre=f'EN-{nombre}', categoria=CategoriaMaquina.objects.create(
                nombre=nombre, tipo='dispositivo'))
        hojas = [valores.clave(p.hoja) for p in todas()]
        self.assertEqual([h for h, n in Counter(hojas).items() if n > 1], [])
        maquinas = next(p for p in todas() if p.clave == 'maquinas')
        de = {h.fijos['categoria']: h.nombre for h in maquinas.antiguas}
        self.assertEqual([de[n] for n in ('Accesos', 'Monitores', 'Monitores (máquinas)', 'fabricantes')],
                         ['Accesos (máquinas)', 'Monitores (máquinas 2)', 'Monitores (máquinas)',
                          'fabricantes (máquinas)'])
        self.assertEqual(de['Sobremesa'], 'Sobremesa')                    # las demás, como siempre
        salida = io.StringIO()
        call_command('exporta_global', str(self.fichero), stdout=salida)
        self.assertIn('\nAccesos: ', salida.getvalue())
        libro = load_workbook(self.fichero, read_only=True)
        self.assertEqual(sorted(h for h in libro.sheetnames if h.endswith('1')), [])
        libro.close()
        # y se vuelve a leer entero: fusionado aquí, ya está todo
        salida = io.StringIO()
        call_command('importa_global', str(self.fichero), fusionar=True, simular=True, stdout=salida,
                     stderr=io.StringIO())
        self.assertIn('Se crearían 0 filas y se cambiarían 0;', salida.getvalue())

    def test_dos_hojas_que_se_llamarian_igual(self):
        lista = todas()
        fabricantes = next(p for p in lista if p.clave == 'fabricantes')
        otra = next(p for p in lista if p.clave == 'proveedores')
        repetida = [replace(p, hoja='FABRICANTES ') if p is otra else p for p in lista]
        with (mock.patch('importacion.management.commands.exporta_global.todas', return_value=repetida),
              self.assertRaisesMessage(CommandError, f'Dos hojas se llamarían igual: «{fabricantes.hoja}» y '
                                                     '«FABRICANTES ». No se ha exportado nada.')):
            call_command('exporta_global', str(self.fichero), stdout=io.StringIO())
        self.assertFalse(self.fichero.exists())

    def test_un_texto_que_no_cabe_en_una_celda(self):
        """Lo dice (dónde y cuánto ocupa) y no exporta nada: cortado, no volvería entero. Lo que cabe justo, sí."""
        Contacto.objects.create(nombre='Con mucho que contar', comentarios='x' * 40000)
        cabe = Contacto.objects.create(nombre='Justo', comentarios='y' * exportar.MAX_CELDA)
        with self.assertRaisesMessage(CommandError, 'No cabe en una celda de Excel (como mucho, 32767 caracteres): '
                                                    'hoja «Personas», «Con mucho que contar», Comentarios (40000 '
                                                    'caracteres). Acórtalo en la aplicación'):
            call_command('exporta_global', str(self.fichero), stdout=io.StringIO())
        self.assertFalse(self.fichero.exists())
        Contacto.objects.exclude(pk=cabe.pk).delete()
        call_command('exporta_global', str(self.fichero), stdout=io.StringIO())
        libro = load_workbook(self.fichero, read_only=True)
        filas = list(libro['Personas'].iter_rows(values_only=True))
        libro.close()
        self.assertEqual(len(filas[1][filas[0].index('Comentarios')]), exportar.MAX_CELDA)


class VariasHojasEnLaWeb(PruebaWeb):
    """Un Excel con filas en más de una hoja es todo o nada (uno de una sola hoja, o un CSV, no: tests.py)."""
    sube, comprueba, huella, filas = (pruebas.Importar.sube, pruebas.Importar.comprueba, pruebas.Importar.huella,
                                      pruebas.Importar.filas)

    def importar(self, importacion):
        r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': self.huella(importacion)},
                             follow=True)
        importacion.refresh_from_db()
        return r

    def test_con_errores_no_se_deja_importar(self):
        importacion, analisis = self.comprueba({'Sedes': [['Nombre *'], ['Sede todo o nada']],
                                                'Ubicaciones': [['Sede *', 'Nombre *'], ['Sede todo o nada', 'Sala'],
                                                                ['Sede que no está', 'Sala']]})
        self.assertEqual((analisis.nuevas, analisis.errores), (2, 1))
        pagina = self.abre(importacion.get_absolute_url())
        self.assertContains(pagina, 'No se puede importar: con varias hojas es todo o nada y hay 1 fila con errores')
        # no se ha importado nada: subir solo las filas corregidas importaría solo esas
        self.assertContains(pagina, 'con errores: corrígelas en tu fichero y súbelo entero otra vez')
        self.assertContains(pagina, 'Descargar las filas con errores (para ver por qué)')
        r = self.importar(importacion)              # aunque se mande (una página antigua)
        self.assertContains(r, 'Todo o nada: 1 fila con errores; la 3 de la hoja «Ubicaciones»')
        self.assertEqual(importacion.estado, Importacion.Estado.COMPROBADA)
        self.assertFalse(Sede.objects.filter(nombre='Sede todo o nada').exists())

    def test_si_algo_falla_al_guardar_se_deshace_todo(self):
        importacion, analisis = self.comprueba({'Personas': [['Nombre *', 'Login'], ['Persona Nueva', 'persona.nueva']],
                                                'Sobremesa': [['Nombre *'], ['PC-TODO-O-NADA']]})
        self.assertEqual((analisis.nuevas, analisis.errores), (2, 0))
        with mock.patch.object(ReglaMaquina, 'crea', side_effect=ValidationError('No se puede.')):
            r = self.importar(importacion)
        self.assertContains(r, 'la 2 de la hoja «Sobremesa»: No se puede. No se ha importado nada.')
        self.assertEqual(importacion.estado, Importacion.Estado.COMPROBADA)
        self.assertFalse(Maquina.objects.filter(nombre='PC-TODO-O-NADA').exists())
        self.assertFalse(Contacto.objects.filter(login='persona.nueva').exists())

    def test_lo_exportado_ya_esta(self):
        """Los despliegues, las asignaciones de licencias y los campos personalizados que ya están salen «Ya está»
        (por su clave natural: c6f8d1d; los despliegues, por la aplicación, la máquina, el entorno y la función);
        cambiados, son nuevos (con su ID, la misma fila: el ID gana a la clave)."""
        CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Contrato')
        hojas = [(p, apps.get_model(p.modelo)._default_manager.all()) for p in todas()
                 if p.clave in ('despliegues', 'asignaciones-de-licencias', 'campos-personalizados')]
        _, analisis = self.comprueba_libro(exportar.libro(hojas))
        todas_ya_estan = (0, sum(q.count() for _, q in hojas), 0)
        self.assertEqual((analisis.nuevas, analisis.existentes, analisis.errores), todas_ya_estan)
        # otro puerto es el mismo despliegue; otra función, otro (con su ID, el mismo: el ID gana a la clave)
        for titulo, valor, sin_id, estado, nuevas in (('Puerto', 8443, False, 'existe', 0),
                                                      ('Puerto', 8443, True, 'existe', 0),
                                                      ('Función', 'Otra función', False, 'existe', 0),
                                                      ('Función', 'Otra función', True, 'nueva', 1)):
            libro = load_workbook(io.BytesIO(exportar.libro(hojas)))
            hoja = libro['Despliegues']
            hoja.cell(2, columna(hoja, titulo), valor)
            if sin_id:
                hoja['A2'] = None
            salida = io.BytesIO()
            libro.save(salida)
            _, analisis = self.comprueba_libro(salida.getvalue())
            self.assertEqual((self.filas(analisis, 'Despliegues')[0].estado, analisis.nuevas), (estado, nuevas),
                             (titulo, sin_id))

    def test_las_ips_despues_de_todas_las_maquinas(self):
        """La IP de una máquina nueva de una categoría que va detrás en el menú (una impresora) la encuentra
        (91e582a)."""
        _, analisis = self.comprueba({'Direcciones IP': [['Dirección *', 'Máquina'], ['10.20.0.99', 'IMP-NUEVA']],
                                      'Impresora': [['Nombre *'], ['IMP-NUEVA']]})
        self.assertEqual([(h.titulo, f.estado) for h in analisis.hojas for f in h.filas],
                         [('Impresora', 'nueva'), ('Direcciones IP', 'nueva')])

    def comprueba_libro(self, contenido):
        r = self.sube(contenido)
        return Importacion.objects.order_by('-pk').first(), self.abre(r['Location']).context['analisis']


# ------------------------------------------------------------------ la importación global en la web
def antes(claves, primera, segunda):
    """¿Va la hoja primera antes que la segunda? (claves de plantilla o app.Modelo: la primera y la última de esa
    tabla). Las que en esta rama no existen se saltan (la integración lo vuelve a pasar con todas)."""
    from .plantillas import por_clave

    def posiciones(c):
        return [n for n, k in enumerate(claves) if k == c or (p := por_clave(k)) is not None and p.modelo == c]
    a, b = posiciones(primera), posiciones(segunda)
    return None if not a or not b else max(a) < min(b)


class OrdenDeLasHojas(TestCase):
    """reglas.orden(), por capas (orden.py): cada hoja va detrás de las de lo que nombra."""

    def comprueba(self, *parejas):
        from .reglas import orden
        claves = orden()
        for primera, segunda in parejas:
            with self.subTest(primera=primera, segunda=segunda):
                self.assertIn(antes(claves, primera, segunda), (True, None), f'{primera} va detrás de {segunda}')

    def test_ideas_13(self):
        grupos = ('grupos-de-personas', 'grupos-de-contactos')
        self.comprueba(*((p, s) for p in ('proveedores', *grupos) for s in ('aplicaciones', 'licencias', 'certificados')),
                       ('aplicaciones', 'licencias'), ('licencias', 'software'), ('software', 'despliegues'),
                       ('fabricantes', 'modelos-de-equipo'), ('fabricantes', 'modelos'))

    def test_decisiones(self):
        self.comprueba(*((p, 'personas') for p in ('sedes', 'ubicaciones', 'grupos-de-personas')),
                       ('personas', 'maquinas.Maquina'), ('maquinas.Maquina', 'direcciones-ip'),
                       ('direcciones-ip', 'puertos-abiertos'), ('direcciones-ip', 'resultado-de-escaneo'))

    def test_cada_clave_de_las_capas_es_de_una_plantilla(self):
        """Una clave que no existe no cuenta en el orden: la de una plantilla renombrada que se quedara en CAPAS (o una
        mal escrita) dejaría su hoja fuera de su capa. Solo valen las de las tablas que aún no han llegado."""
        from .orden import CAPAS, DE_MAS_ADELANTE
        Ajustes.objects.update(usa_vrf=True)                # con él, también la de los VRF
        claves, modelos = {p.clave for p in todas()}, {p.modelo for p in todas()}
        self.assertIn('vrf', claves)
        sin_plantilla = [c for _, entradas in CAPAS for c in entradas
                         if c not in claves and c not in modelos and c not in DE_MAS_ADELANTE]
        self.assertEqual(sin_plantilla, [])
        self.assertEqual(DE_MAS_ADELANTE & claves, set())   # ya llegó: que salga de DE_MAS_ADELANTE

    def test_capas(self):
        """Los campos personalizados, detrás de las categorías y delante de lo demás (también de los demás
        catálogos: así sus columnas ya se conocen al leerlos); las máquinas de servidores, delante de las demás; los
        segmentos, delante de las máquinas (sus IPs sin máscara toman la suya); y lo que nombra máquinas o IPs,
        detrás."""
        from .orden import CAPAS, antes_de_los_campos, definen_las_hojas
        from .plantillas import por_clave
        from .reglas import orden
        claves = orden()
        self.assertEqual(claves[:3], ['categorias-de-maquina', 'tipos-de-periferico', 'campos-personalizados'])
        self.assertEqual(definen_las_hojas(), ['categorias-de-maquina', 'tipos-de-periferico', 'campos-personalizados'])
        self.assertEqual(antes_de_los_campos(), ['categorias-de-maquina', 'tipos-de-periferico'])
        catalogos = [c for c in CAPAS[2][1] if c in claves]
        self.assertEqual(claves[:len(catalogos) + 3],
                         ['categorias-de-maquina', 'tipos-de-periferico', 'campos-personalizados', *catalogos])
        # las máquinas, en una sola hoja (el host va antes que sus virtuales porque así lo escribe exporta_global)
        self.assertEqual([c for c in claves if por_clave(c).modelo == 'maquinas.Maquina'], ['maquinas'])
        # lo que importa es que vayan delante de sus rangos y sus IPs
        self.comprueba(('clusteres', 'maquinas.Maquina'), ('segmentos', 'maquinas.Maquina'),
                       ('segmentos', 'rangos-de-ips'), ('segmentos', 'direcciones-ip'),
                       ('maquinas.Maquina', 'perifericos.Periferico'), ('perifericos.Periferico', 'rangos-de-ips'),
                       ('rangos-de-ips', 'direcciones-ip'), ('software', 'software-instalado'),
                       ('asignaciones-de-licencias', 'software-instalado'), ('puertos-abiertos', 'macs'),
                       ('macs', 'accesos'), ('accesos', 'puertos'), ('puertos', 'tabla-de-macs'),
                       ('tabla-de-macs', 'enlaces'), ('enlaces', 'resultado-de-escaneo'))
        self.comprueba(('maquinas.Maquina', 'lineas-moviles'), ('perifericos.Periferico', 'prestamos'),     # c-pre
                       ('personas', 'prestamos'), ('proveedores', 'lineas-moviles'))
        # las de conexiones existen (una clave que no existe no cuenta en comprueba()), detrás de todas las máquinas
        self.assertEqual([c for c in claves if c in ('puertos', 'tabla-de-macs', 'enlaces')],
                         ['puertos', 'tabla-de-macs', 'enlaces'])
        self.assertLess(claves.index('maquinas'), claves.index('puertos'))

    def test_lo_que_nombra_cada_columna_va_antes(self):
        """Cada columna que nombra otra tabla con plantilla (un enlace o un varios a varios del modelo) la encuentra en
        una hoja de antes: si no, lo exportado no se podría importar (con las etiquetas detrás de los proveedores, un
        proveedor con una etiqueta lo echaba todo atrás). Salvo un enlace opcional a una persona o a un grupo (un
        responsable: importa_global lo pone al acabar, automaticas.ReglaFormulario.al_acabar) y a su propia tabla (una
        ubicación dentro de otra)."""
        from .orden import PERSONAS_Y_GRUPOS, ordena
        from .reglas import campo_del_modelo
        Ajustes.objects.update(usa_vrf=True)                # con él, también las columnas VRF
        lista = ordena(todas())
        primera = {}
        for n, p in enumerate(lista):
            primera.setdefault(p.modelo, n)
        detras = []
        for n, p in enumerate(lista):
            for c in p.columnas:
                f = campo_del_modelo(apps.get_model(p.modelo), c.campo)
                if f is None or not f.is_relation or f.related_model is None:
                    continue
                destino = f.related_model._meta.label
                if (destino == p.modelo or destino not in primera
                        or destino in PERSONAS_Y_GRUPOS and (f.many_to_many or f.null)):
                    continue
                if (p.modelo, c.campo) == ('maquinas.Maquina', 'software'):
                    continue        # se exporta vacía: el software de cada máquina va en la hoja «Software instalado»
                if primera[destino] > n:
                    detras.append(f'{p.hoja} · {c.titulo} → {destino}')
        self.assertEqual(detras, [])
        self.assertLess([p.clave for p in lista].index('etiquetas'), [p.clave for p in lista].index('proveedores'))

    def test_lo_que_no_esta_en_las_capas(self):
        """Una tabla que no está en ninguna capa: al principio si no apunta a la de otra plantilla y, si apunta, al
        final. Un enlace opcional a una persona o a un grupo no cuenta."""
        from . import orden as modulo
        from .reglas import orden
        sin = tuple((nombre, tuple(c for c in entradas if c not in ('etiquetas', 'macs'))) for nombre, entradas in
                    modulo.CAPAS)
        with mock.patch.object(modulo, 'CAPAS', sin):
            claves = orden()
        self.assertEqual(claves[0], 'etiquetas')
        self.assertEqual(claves[-1], 'macs')
        self.assertEqual(modulo._apunta('aplicaciones.Aplicacion', {'personas.Contacto'}), set())     # el responsable
        self.assertEqual(modulo._apunta('maquinas.Maquina', {'personas.Contacto', 'personas.GrupoContactos'}), set())
        self.assertEqual(modulo._apunta('maquinas.Acceso', {'maquinas.Maquina'}), {'maquinas.Maquina'})


class ImportacionGlobalEnLaWeb(PruebaWeb):
    """Un Excel con más de una hoja de plantilla, en la página de importar: todo o nada, en el orden de las capas, y
    con lo de antes de las máquinas ya guardado al revisar lo demás (en la revisión, se deshace)."""
    sube, comprueba, huella, filas = (pruebas.Importar.sube, pruebas.Importar.comprueba, pruebas.Importar.huella,
                                      pruebas.Importar.filas)

    def libro(self, **cambios):
        """Un libro con un poco de todo, de lo que nombran las demás hojas a lo que las nombra, todo nuevo y en
        desorden; cambios: {hoja: filas} que se ponen en vez de las suyas."""
        hojas = {
            'Accesos': [['Máquina *', 'Tipo de acceso *', 'URL o dirección *'],
                        ['PC-GLOBAL-01', 'Web', 'https://pc-global.example.org']],
            # la categoría nueva y su campo vienen en el mismo libro
            'Máquinas': [['Nombre *', 'Categoría', 'Usuario', 'Ubicación', 'IP', 'Etiquetas', 'Contrato global',
                          'Pantalla táctil', 'Clúster'],
                         ['KIOSCO-GLOBAL', 'Kiosco', '', '', '', '', '', 'Sí', ''],
                         ['PC-GLOBAL-01', 'Sobremesa', 'persona.global', 'Sede global · Sala global', '10.77.0.10',
                          'Etiqueta global', 'C-77', '', ''],
                         ['ESXI-GLOBAL', 'Hipervisor', '', '', '', '', '', '', 'Clúster global']],
            'Personas': [['Nombre *', 'Login', 'Grupos', 'Etiquetas'],
                         ['Persona Global', 'persona.global', 'Departamento global', 'Etiqueta global']],
            'Segmentos': [['Red *', 'Sede'], ['10.77.0.0/24', 'Sede global']],
            'Clústeres': [['Nombre *', 'Plataforma *', 'Sede'], ['Clúster global', 'Proxmox VE', 'Sede global']],
            'Grupos de personas': [['Nombre *'], ['Departamento global']],
            'Ubicaciones': [['Sede *', 'Nombre *'], ['Sede global', 'Sala global']],
            'Sedes': [['Nombre *', 'Etiquetas'], ['Sede global', 'Etiqueta global']],
            'Campos personalizados': [['Tabla *', 'Solo para la categoría', 'Nombre *', 'Tipo de dato'],
                                      ['maquinas.Maquina', '', 'Contrato global', 'Texto'],
                                      ['maquinas.Maquina', 'Kiosco', 'Pantalla táctil', 'Sí/no']],
            'Categorías de máquina': [['Categoría *', 'Tipo *'], ['Kiosco', 'Dispositivo']],
            'Etiquetas': [['Nombre *'], ['Etiqueta global']],
        }
        hojas.update(cambios)
        return hojas

    def importar(self, importacion):
        r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': self.huella(importacion)},
                             follow=True)
        importacion.refresh_from_db()
        return r

    def nada_guardado(self):
        self.assertFalse(Etiqueta.objects.filter(nombre='Etiqueta global').exists())
        self.assertFalse(CategoriaMaquina.objects.filter(nombre='Kiosco').exists())
        self.assertFalse(CampoPersonalizado.objects.filter(nombre='Contrato global').exists())
        self.assertFalse(Sede.objects.filter(nombre='Sede global').exists())
        self.assertFalse(Contacto.objects.filter(login='persona.global').exists())
        self.assertFalse(Maquina.objects.filter(nombre__in=['PC-GLOBAL-01', 'KIOSCO-GLOBAL']).exists())

    def test_libro_bueno(self):
        importacion, analisis = self.comprueba(self.libro())
        # en el orden de las capas; la hoja de la categoría nueva y la columna del campo nuevo, reconocidas
        self.assertEqual([h.titulo for h in analisis.hojas],
                         ['Categorías de máquina', 'Campos personalizados', 'Etiquetas', 'Sedes', 'Ubicaciones',
                          'Grupos de personas', 'Personas', 'Clústeres', 'Segmentos', 'Máquinas', 'Accesos'])
        self.assertEqual(analisis.otras, [])
        self.assertEqual([(h.titulo, h.hoja.sobran) for h in analisis.hojas if h.hoja.sobran], [])
        self.assertEqual([(h.titulo, f.numero, f.errores) for h in analisis.hojas for f in h.filas if f.errores], [])
        self.assertEqual((analisis.nuevas, analisis.errores, analisis.todo_o_nada), (14, 0, True))
        self.nada_guardado()                    # la revisión no deja nada
        pagina = self.abre(importacion.get_absolute_url())
        self.assertContains(pagina, 'Importación global: todo o nada')
        self.assertContains(pagina, 'Importar 14 filas nuevas')
        r = self.importar(importacion)
        self.assertContains(r, 'Importado: 14 altas.')
        self.assertEqual(importacion.estado, Importacion.Estado.HECHA)
        pc = Maquina.objects.get(nombre='PC-GLOBAL-01')
        self.assertEqual((pc.ubicacion.nombre, pc.ubicacion.sede.nombre), ('Sala global', 'Sede global'))
        self.assertEqual(pc.campos_extra, {'contrato_global': 'C-77'})
        self.assertEqual([e.nombre for e in pc.etiquetas.all()], ['Etiqueta global'])
        self.assertEqual(str(pc.ip_principal.direccion), '10.77.0.10/24')     # la máscara de su segmento
        self.assertEqual(pc.accesos.get().direccion, 'https://pc-global.example.org')
        self.assertEqual(pc.responsable.login, 'persona.global')
        self.assertEqual(Maquina.objects.get(nombre='ESXI-GLOBAL').cluster.nombre, 'Clúster global')
        kiosco = Maquina.objects.get(nombre='KIOSCO-GLOBAL')
        self.assertEqual((kiosco.categoria.nombre, kiosco.campos_extra), ('Kiosco', {'pantalla_tactil': True}))
        persona = Contacto.objects.get(login='persona.global')
        self.assertEqual(([g.nombre for g in persona.grupos.all()], [e.nombre for e in persona.etiquetas.all()]),
                         (['Departamento global'], ['Etiqueta global']))
        # todo, con el contexto de la importación en el historial: lo que se guarda al revisar la primera parte también
        from nucleo.historial import eventos, modelo_eventos
        for obj in (Etiqueta.objects.get(nombre='Etiqueta global'), CategoriaMaquina.objects.get(nombre='Kiosco'),
                    CampoPersonalizado.objects.get(nombre='Contrato global'), Sede.objects.get(nombre='Sede global'),
                    persona, pc, kiosco, pc.accesos.get()):
            with self.subTest(obj=obj):
                self.assertEqual((eventos(obj)[0]['motivo'], eventos(obj)[0]['quien']),
                                 ('Importación (prueba.xlsx)', 'Admin'))
                alta = modelo_eventos(type(obj)).objects.filter(pgh_obj_id=obj.pk).order_by('pgh_id').first()
                self.assertEqual(alta.pgh_context.metadata['importacion'], importacion.pk)

    def test_un_error_en_la_ultima_hoja_y_no_se_guarda_nada(self):
        importacion, analisis = self.comprueba(self.libro(Accesos=[
            ['Máquina *', 'Tipo de acceso *', 'URL o dirección *'], ['PC-GLOBAL-01', 'Web', 'https://pc.example.org'],
            ['PC-QUE-NO-ESTA', 'Web', 'https://otro.example.org'], ['', 'Web', 'https://tercero.example.org']]))
        self.assertEqual((analisis.nuevas, analisis.errores), (14, 2))
        self.nada_guardado()
        pagina = self.abre(importacion.get_absolute_url())
        self.assertContains(pagina, 'No se puede importar: con varias hojas es todo o nada y hay 2 filas con errores')
        # el resumen de las filas con errores, por hoja, con su enlace
        self.assertContains(pagina, 'Filas con errores, por hoja:')
        self.assertContains(pagina, '<li><a href="#hoja-11">«Accesos»</a>: 2 filas (filas 3, 4)</li>', html=True)
        r = self.importar(importacion)              # aunque se mande (una página antigua)
        self.assertContains(r, 'Todo o nada: 2 filas con errores; la 3 de la hoja «Accesos»')
        self.assertEqual(importacion.estado, Importacion.Estado.COMPROBADA)
        self.nada_guardado()

    def test_si_falla_al_crear_la_ultima_fila_no_queda_nada(self):
        importacion, analisis = self.comprueba(self.libro())
        self.assertEqual(analisis.errores, 0)
        huella = self.huella(importacion)
        original = ReglaFormulario.crea

        def falla_en_los_accesos(regla, datos):
            if regla.p.clave == 'accesos':
                raise ValidationError('No se puede.')
            return original(regla, datos)
        with mock.patch.object(ReglaFormulario, 'crea', falla_en_los_accesos):
            r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella}, follow=True)
        self.assertContains(r, 'la 2 de la hoja «Accesos»: No se puede. No se ha importado nada.')
        importacion.refresh_from_db()
        self.assertEqual(importacion.estado, Importacion.Estado.COMPROBADA)
        self.nada_guardado()

    def test_lo_que_crea_una_hoja_de_despues_es_un_error(self):
        """La máquina virtual de una hoja de antes (la de los servidores) alojada en un equipo nuevo de una hoja que va
        detrás (dos hojas de antes de la misma plantilla van en el orden del fichero): no se encuentra al revisarla, es
        un error de su fila (con la hoja del equipo delante, no; en la misma hoja, tampoco: maquinas/tests_hoja.py)."""
        virtual = [['Nombre *', 'Física o virtual', 'Alojada en'], ['VM-GLOBAL', 'Virtual', 'NODO-GLOBAL']]
        _, analisis = self.comprueba({'Servidor': virtual, 'Switch': [['Nombre *'], ['NODO-GLOBAL']]})
        self.assertEqual([h.titulo for h in analisis.hojas], ['Servidor', 'Switch'])
        fila = self.filas(analisis, 'Servidor')[0]
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any('NODO-GLOBAL' in e for e in fila.errores), fila.errores)
        _, analisis = self.comprueba({'Hipervisor': [['Nombre *'], ['NODO-GLOBAL']], 'Servidor': virtual})
        self.assertEqual([f.estado for h in analisis.hojas for f in h.filas], ['nueva', 'nueva'])

    def test_un_campo_personalizado_del_mismo_libro(self):
        """El campo personalizado que crea la hoja Campos personalizados es una columna de las hojas de después (no
        una cabecera desconocida) y se lee como los demás, también obligatorio; en un Excel de una sola hoja, no."""
        campos = [['Tabla *', 'Nombre *', 'Obligatorio'], ['ubicaciones.Sede', 'Código postal', 'Sí']]
        importacion, analisis = self.comprueba({'Campos personalizados': campos,
                                                'Sedes': [['Nombre *', 'Código postal'], ['Sede con código', '28001'],
                                                          ['Sede sin código', '']]})
        self.assertEqual(self.filas(analisis, 'Sedes')[0].estado, 'nueva')
        self.assertEqual(self.filas(analisis, 'Sedes')[1].errores, ['Código postal: falta (es obligatoria)'])
        self.assertFalse(CampoPersonalizado.objects.filter(nombre='Código postal').exists())
        _, analisis = self.comprueba({'Campos personalizados': campos,
                                      'Sedes': [['Nombre *', 'Código postal'], ['Sede con código', '28001']]})
        importacion = Importacion.objects.order_by('-pk').first()
        self.importar(importacion)
        self.assertEqual(Sede.objects.get(nombre='Sede con código').campos_extra, {'codigo_postal': '28001'})
        # una sola hoja: la columna de un campo que no existe es una cabecera desconocida
        _, analisis = self.comprueba({'Sedes': [['Nombre *', 'Planta'], ['Otra sede', '2']]})
        self.assertEqual((analisis.todo_o_nada, analisis.hojas[0].bloquean), (False, ['Planta']))

    def test_los_campos_personalizados_de_los_catalogos(self):
        """Los campos personalizados de los catálogos que crea el mismo fichero: los de los fabricantes (su hoja va
        detrás de la de los campos personalizados) y los de las categorías de máquina (la suya va delante: se lee una
        vez sin esa columna y otra, después de los campos personalizados, con ella; antes, la columna bloqueaba la
        hoja). Una sola vez cada hoja en la revisión; en «Solo altas», lo que ya estaba no se toca."""
        campos = self.libro()['Campos personalizados'] + [
            ['maquinas.CategoriaMaquina', '', 'Responsable de compras', 'Texto'],
            ['maquinas.Fabricante', '', 'Cuenta de cliente', 'Texto']]
        libro = self.libro(**{
            'Campos personalizados': campos,
            'Categorías de máquina': [['Categoría *', 'Tipo *', 'Responsable de compras'],
                                      ['Kiosco', 'Dispositivo', 'Compras TI'], ['Sobremesa', 'De usuario', 'Otro']],
            'Fabricantes': [['Nombre *', 'Cuenta de cliente'], ['Fabricante global', 'CL-77']]})
        importacion, analisis = self.comprueba(libro)
        self.assertEqual([(h.titulo, f.numero, f.errores) for h in analisis.hojas for f in h.filas if f.errores], [])
        self.assertEqual([h.titulo for h in analisis.hojas][:4],
                         ['Categorías de máquina', 'Campos personalizados', 'Fabricantes', 'Etiquetas'])
        self.assertEqual(len({h.titulo for h in analisis.hojas}), len(analisis.hojas))
        self.assertEqual([f.estado for f in self.filas(analisis, 'Categorías de máquina')], ['nueva', 'existe'])
        self.assertEqual((analisis.nuevas, analisis.completan, analisis.errores), (17, 0, 0))
        self.nada_guardado()
        r = self.importar(importacion)
        self.assertContains(r, 'Importado: 17 altas.')
        self.assertEqual(CategoriaMaquina.objects.get(nombre='Kiosco').campos_extra,
                         {'responsable_de_compras': 'Compras TI'})
        self.assertEqual(CategoriaMaquina.objects.get(nombre='Sobremesa').campos_extra, {})
        self.assertEqual(Fabricante.objects.get(nombre='Fabricante global').campos_extra, {'cuenta_de_cliente': 'CL-77'})
        self.assertEqual(Maquina.objects.get(nombre='KIOSCO-GLOBAL').campos_extra, {'pantalla_tactil': True})
        # una columna de la hoja de las categorías que no es de ningún campo sigue bloqueándola
        _, analisis = self.comprueba(self.libro(**{'Categorías de máquina': [['Categoría *', 'Tipo *', 'Planta'],
                                                                              ['Kiosco', 'Dispositivo', '2']]}))
        categorias = next(h for h in analisis.hojas if h.titulo == 'Categorías de máquina')
        self.assertEqual(categorias.bloquean, ['Planta'])
        self.assertIn('La hoja tiene columnas que no son de la plantilla («Planta»)', categorias.filas[0].errores[0])

    def test_un_csv_o_una_hoja_no_es_todo_o_nada(self):
        _, analisis = self.comprueba({'Sedes': [['Nombre *'], ['Sede buena'], ['']], 'Léeme': [['Nada']]})
        self.assertFalse(analisis.todo_o_nada)
        # con dos hojas de plantilla, aunque una esté vacía, sí
        _, analisis = self.comprueba({'Sedes': [['Nombre *'], ['Sede buena']], 'Ubicaciones': [['Sede *', 'Nombre *']]})
        self.assertTrue(analisis.todo_o_nada)

    def test_la_revision_no_deja_nada_en_la_peticion(self):
        """Lo que la revisión guarda y deshace no se queda en lo leído una vez por petición (nucleo.peticion): el menú
        de la misma página no enseña la categoría nueva."""
        from nucleo.peticion import _almacen, categorias, campos_personalizados

        from . import proceso
        marca = _almacen.set({})
        try:
            categorias()
            analisis = proceso.analiza(pruebas.excel_con(self.libro()), self.admin)
            self.assertEqual(analisis.errores, 0)
            self.assertNotIn('Kiosco', [c.nombre for c in categorias()])
            self.assertNotIn('Contrato global', [c.nombre for c in campos_personalizados()])
        finally:
            _almacen.reset(marca)

    def test_la_pagina_de_importar(self):
        pagina = self.abre(reverse('importacion:inicio'))
        self.assertContains(pagina, '<h3 class="card-title">Importación global</h3>', html=True)
        self.assertContains(pagina, 'Orden en que se importan las hojas')
        orden_hojas = pagina.context['orden_hojas']
        self.assertEqual(orden_hojas[:2], [('Categorías y tipos', ['Categorías de máquina', 'Tipos de periférico']),
                                           ('Campos personalizados', ['Campos personalizados'])])
        self.assertEqual(orden_hojas[2][0], 'Catálogos')
        self.assertEqual([c for c, _ in orden_hojas].index('Máquinas'), [c for c, _ in orden_hojas].index('Segmentos') + 1)
        self.assertEqual(next(h for c, h in orden_hojas if c == 'Máquinas'), ['Máquinas'])


# ------------------------------------------------------------------ la plantilla global, «Usa VRF» y la lista
def texto_de(hoja):
    return '\n'.join(str(c.value) for fila in hoja.iter_rows() for c in fila if c.value)


class PlantillaGlobal(PruebaWeb):
    """«Todas las plantillas» es la plantilla global: todas las hojas en el orden en que se importan (reglas.orden()),
    cada una con su ID delante, la hoja oculta Listas y un Léeme que explica la importación global."""

    def descarga(self, url):
        r = self.abre(url)
        return r, load_workbook(io.BytesIO(r.content))

    def test_todas_las_hojas_en_orden(self):
        from .reglas import orden
        from .plantillas import por_clave
        r, wb = self.descarga(reverse('importacion:plantillas'))
        self.assertEqual(r['Content-Disposition'], 'attachment; filename="plantillas_inventario.xlsx"')
        hojas = [por_clave(c).hoja for c in orden()]
        self.assertEqual(wb.sheetnames, ['Léeme', *hojas, 'Listas'])
        self.assertEqual(hojas[:4], ['Categorías de máquina', 'Tipos de periférico', 'Campos personalizados',
                                     'Fabricantes'])
        self.assertLess(hojas.index('Segmentos'), hojas.index('Máquinas'))
        self.assertLess(hojas.index('Máquinas'), hojas.index('Periféricos'))
        self.assertLess(hojas.index('Direcciones IP'), hojas.index('Puertos abiertos'))
        self.assertNotIn('VRF', hojas)                         # sin «Usa VRF», no
        for nombre in hojas:
            with self.subTest(hoja=nombre):
                self.assertEqual(wb[nombre]['A1'].value, 'ID')
        self.assertEqual(wb['Listas'].sheet_state, 'hidden')
        self.assertIn('Activa', {c.value for fila in wb['Listas'].iter_rows() for c in fila})
        self.assertEqual(wb.active.title, 'Léeme')
        # con «Usa VRF», la de los VRF, entre los catálogos (detrás de los campos personalizados)
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        _, wb = self.descarga(reverse('importacion:plantillas'))
        self.assertLess(wb.sheetnames.index('Campos personalizados'), wb.sheetnames.index('VRF'))
        self.assertLess(wb.sheetnames.index('VRF'), wb.sheetnames.index('Sedes'))

    def test_el_leeme(self):
        _, wb = self.descarga(reverse('importacion:plantillas'))
        self.assertEqual(wb.properties.creator, 'Inventario')          # el nombre del producto
        texto = texto_de(wb['Léeme'])
        for frase in ('«Solo altas»', '«Altas y cambios»', 'La columna ID', '(borrar)', 'El nombre del campo de una',
                      'marques «Ignorar»', 'Importación global: todo o nada', 'es una importación global y es todo o '
                      'nada', 'Lo que crea una hoja de después no se encuentra', 'Las categorías de máquina y los '
                      'campos personalizados que crea el propio fichero', 'Orden de las hojas',
                      'Categorías y tipos: Categorías de máquina, Tipos de periférico',
                      'Campos personalizados: Campos personalizados', 'Catálogos: Fabricantes',
                      'Máquinas: Máquinas', '«Usa VRF»', 'Importar no borra filas del inventario, '
                      'salvo «Sobrescribir»', '«Fusionar» (añade lo nuevo y cambia lo que ya está'):
            with self.subTest(frase=frase):
                self.assertIn(frase, texto)
        # las hojas, en su orden, también en el Léeme
        self.assertLess(texto.index('Hoja «Categorías de máquina»'), texto.index('Hoja «Sedes»'))
        self.assertLess(texto.index('Hoja «Sedes»'), texto.index('Hoja «Direcciones IP»'))
        # la de una sola plantilla no habla de la importación global
        _, wb = self.descarga(reverse('importacion:plantilla', args=['sedes']))
        self.assertNotIn('Importación global', texto_de(wb['Léeme']))
        self.assertNotIn('nunca borra', texto_de(wb['Léeme']))
        self.assertNotIn('Orden de las hojas', texto_de(wb['Léeme']))

    def test_exporta_global_en_el_mismo_orden(self):
        from .reglas import orden
        from .plantillas import por_clave
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})     # hay un VRF: va su hoja
        with tempfile.TemporaryDirectory() as carpeta:
            fichero = str(Path(carpeta) / 'todo.xlsx')
            call_command('exporta_global', fichero, stdout=io.StringIO())
            libro = load_workbook(fichero, read_only=True)
            hojas = libro.sheetnames
            libro.close()
        self.assertEqual(hojas, [por_clave(c).hoja for c in orden()])


class UsaVrfAlImportar(PruebaWeb):
    """Si el libro trae VRFs y «Usa VRF» está sin marcar, la revisión lo avisa (y lee la hoja de los VRF y sus
    columnas como si estuviera marcado, sin dejarlo marcado) y al importar se marca."""
    sube, comprueba, huella, filas = (pruebas.Importar.sube, pruebas.Importar.comprueba, pruebas.Importar.huella,
                                      pruebas.Importar.filas)
    LIBRO = {'Segmentos': [['Red *', 'VRF'], ['10.88.0.0/24', 'Red de invitados']],
             'VRF': [['Nombre *', 'RD'], ['Red de invitados', '65000:7']]}

    def importar(self, importacion):
        r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': self.huella(importacion)},
                             follow=True)
        importacion.refresh_from_db()
        return r

    def test_avisa_y_al_importar_lo_marca(self):
        from nucleo.historial import eventos
        importacion, analisis = self.comprueba(self.LIBRO)
        self.assertTrue(analisis.marca_vrf)
        self.assertEqual([h.titulo for h in analisis.hojas], ['VRF', 'Segmentos'])
        self.assertEqual((analisis.nuevas, analisis.errores, analisis.otras), (2, 0, []))
        self.assertEqual((importacion.entidad, importacion.es_global), (Importacion.VARIAS, True))
        pagina = self.abre(importacion.get_absolute_url())
        self.assertContains(pagina, 'al importar, se marcará')
        # la revisión no deja nada: ni el VRF ni «Usa VRF»
        self.assertFalse(Ajustes.actuales().usa_vrf)
        self.assertFalse(VRF.objects.filter(nombre='Red de invitados').exists())
        self.assertNotContains(self.abre(reverse('red:segmento_lista')), '<th class="orderable"><a href="?sort=vrf">')
        r = self.importar(importacion)
        self.assertContains(r, 'Se ha marcado «Usa VRF» en Ajustes: el fichero traía VRFs.')
        self.assertTrue(Ajustes.actuales().usa_vrf)
        self.assertEqual(Segmento.objects.get(red='10.88.0.0/24').vrf.nombre, 'Red de invitados')
        self.assertTrue(importacion.resultado['usa_vrf'])
        self.assertContains(self.abre(importacion.get_absolute_url()), 'Se ha marcado «Usa VRF» en Ajustes')
        # con el motivo de la importación en el historial de los Ajustes
        self.assertEqual(eventos(Ajustes.actuales())[0]['motivo'], f'Importación ({importacion.fichero})')

    def test_sin_permiso_no_se_lee(self):
        """Quien no puede cambiar los Ajustes ni dar de alta VRF («Uso diario»): la revisión lo dice, la hoja de los
        VRF no es de ninguna plantilla y su columna bloquea las demás hojas."""
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        importacion, analisis = self.comprueba({
            'VRF': self.LIBRO['VRF'], 'Direcciones IP': [['Dirección *', 'VRF'], ['10.20.0.251', 'Red de invitados']]})
        self.assertEqual((analisis.marca_vrf, analisis.vrf_sin_permiso, analisis.otras), (False, True, ['VRF']))
        self.assertEqual(analisis.hojas[0].bloquean, ['VRF'])
        self.assertEqual((importacion.entidad, importacion.es_global), ('direcciones-ip', False))
        self.assertContains(self.abre(importacion.get_absolute_url()), 'no puedes marcarlo')
        self.assertFalse(Ajustes.actuales().usa_vrf)

    def test_cuando_no_hace_falta(self):
        # una hoja de los VRF sin filas no trae VRFs
        _, analisis = self.comprueba({'VRF': [['Nombre *']], 'Sedes': [['Nombre *'], ['Sede con VRF vacía']]})
        self.assertEqual((analisis.marca_vrf, analisis.vrf_sin_permiso, analisis.otras), (False, False, ['VRF']))
        # con «Usa VRF» ya marcado, nada que avisar
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        importacion, analisis = self.comprueba(self.LIBRO)
        self.assertEqual((analisis.marca_vrf, analisis.nuevas), (False, 2))
        self.assertNotContains(self.abre(importacion.get_absolute_url()), 'se marcará')
        self.importar(importacion)
        self.assertNotIn('usa_vrf', importacion.resultado)


class ListaDeImportaciones(PruebaWeb):
    """De qué es cada importación y si fue global, y la página con las que ve cada uno (las suyas; un
    superusuario, todas), con sus filtros y su exportación."""
    sube, comprueba, huella = pruebas.Importar.sube, pruebas.Importar.comprueba, pruebas.Importar.huella

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from django.contrib.auth.models import Group
        call_command('prepara_grupos', stdout=io.StringIO())
        from django.contrib.auth import get_user_model
        cls.diario = get_user_model().objects.create_user('diario', '', None, first_name='Persona de diario')
        cls.diario.groups.add(Group.objects.get(name='Uso diario'))
        cls.suya = Importacion.objects.create(fichero='suya.xlsx', usuario=cls.diario, entidad='maquinas',
                                              modo=Importacion.Modo.CAMBIOS, estado=Importacion.Estado.HECHA,
                                              resultado={'creadas': 3, 'cambiadas': 1, 'errores': 0, 'hojas': [
                                                  {'hoja': 'Sobremesa', 'creadas': [], 'cambiadas': []}]})
        cls.otra = Importacion.objects.create(fichero='del-admin.xlsx', usuario=cls.admin, es_global=True)

    def lista(self, **filtros):
        r = self.abre(reverse('importacion:lista') + ('?' + '&'.join(f'{k}={v}' for k, v in filtros.items())
                                                       if filtros else ''))
        return r, [f.record for f in r.context['table'].rows]

    def test_la_entidad_al_subir_y_al_importar(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        r = self.client.post(reverse('importacion:subir'), {'plantilla': 'sedes', 'fichero': SimpleUploadedFile(
            'sedes.csv', 'Nombre *\r\nSede del CSV\r\n'.encode('utf-8-sig'), content_type='text/csv')})
        csv = Importacion.objects.order_by('-pk').first()
        self.assertEqual((r.status_code, csv.entidad, csv.es_global, csv.entidad_texto), (302, 'sedes', False, 'Sedes'))
        una, _ = self.comprueba({'Sedes': [['Nombre *'], ['Sede de una hoja']], 'Léeme': [['Nada']]})
        self.assertEqual((una.entidad, una.es_global), ('sedes', False))
        dos, _ = self.comprueba({'Sedes': [['Nombre *'], ['Sede de dos hojas']], 'Ubicaciones': [['Sede *', 'Nombre *']]})
        self.assertEqual((dos.entidad, dos.es_global, dos.entidad_texto), ('varias', True, 'Varias'))
        # al importar, con lo que de verdad se ha leído: la hoja de una categoría nueva del mismo fichero
        nueva, _ = self.comprueba({'Categorías de máquina': [['Categoría *', 'Tipo *'], ['Kiosco', 'Dispositivo']],
                                   'Kiosco': [['Nombre *'], ['KIOSCO-LISTA']]})
        self.assertEqual((nueva.entidad, nueva.es_global), ('categorias-de-maquina', False))
        self.client.post(reverse('importacion:importar', args=[nueva.pk]), {'huella': self.huella(nueva)})
        nueva.refresh_from_db()
        self.assertEqual((nueva.estado, nueva.entidad, nueva.es_global), ('hecha', 'categorias-de-maquina', False))
        # una plantilla que ya no existe se ve por su clave
        self.assertEqual(Importacion(entidad='categoria-borrada').entidad_texto, 'categoria-borrada')

    def test_cada_uno_ve_las_suyas(self):
        self.client.force_login(self.diario)
        r, filas = self.lista()
        self.assertEqual(filas, [self.suya])
        self.assertNotIn('usuario', r.context['filter'].filters)        # solo ve las suyas: sin «Subida por»
        self.assertContains(r, 'Los ficheros que has subido para importar')
        self.assertContains(r, '3 altas · 1 cambio')
        self.assertContains(r, 'Máquinas')                                # la entidad, por el nombre de su hoja
        # un superusuario, todas, y puede filtrar por quién
        self.client.force_login(self.admin)
        r, filas = self.lista()
        self.assertEqual(set(filas), {self.suya, self.otra})
        self.assertContains(r, 'de todas las cuentas')
        self.assertEqual(self.lista(usuario=self.diario.pk)[1], [self.suya])
        # y quien no importa nada, ni la lista ni su exportación
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.abre(reverse('importacion:lista'), 403)
        self.abre(reverse('importacion:exportar'), 403)

    def test_filtros(self):
        self.assertEqual(self.lista(estado='hecha')[1], [self.suya])
        self.assertEqual(self.lista(estado='comprobada')[1], [self.otra])
        self.assertEqual(self.lista(modo='cambios')[1], [self.suya])
        self.assertEqual(self.lista(modo='altas')[1], [self.otra])
        self.assertEqual(self.lista(entidad='varias')[1], [self.otra])
        self.assertEqual(self.lista(entidad='maquinas')[1], [self.suya])
        self.assertEqual(self.lista(es_global='true')[1], [self.otra])
        self.assertEqual(self.lista(q='suya')[1], [self.suya])
        # las entidades del desplegable, las que hay (varias, al final)
        r, _ = self.lista()
        self.assertEqual(list(r.context['filter'].form.fields['entidad'].choices),
                         [('maquinas', 'Máquinas'), ('varias', 'Varias')])

    def test_exportar(self):
        from .lista import COLUMNAS
        r = self.abre(reverse('importacion:exportar') + '?formato=xlsx')
        self.assertRegex(r['Content-Disposition'], r'filename="importaciones_\d{8}\.xlsx"')
        hoja = load_workbook(io.BytesIO(r.content))['Importaciones']
        filas = list(hoja.iter_rows(values_only=True))
        self.assertEqual(list(filas[0]), COLUMNAS)
        self.assertEqual(len(filas), 3)
        por_fichero = {f[1]: dict(zip(COLUMNAS, f)) for f in filas[1:]}
        suya = por_fichero['suya.xlsx']
        self.assertEqual((suya['Nº'], suya['Subida por'], suya['Entidad'], suya['Hojas'], suya['Modo'], suya['Estado'],
                          suya['Altas'], suya['Cambios'], suya['Global']),
                         (self.suya.pk, 'Persona de diario', 'Máquinas', 'Sobremesa', 'Altas y cambios', 'Importada',
                          3, 1, 'No'))
        from django.utils import timezone
        self.assertEqual(suya['Subida'], timezone.localtime(self.suya.subida).replace(tzinfo=None, microsecond=0))
        self.assertEqual((por_fichero['del-admin.xlsx']['Global'], por_fichero['del-admin.xlsx']['Altas']), ('Sí', None))
        # con sus filtros, y en CSV
        r = self.abre(reverse('importacion:exportar') + '?formato=csv&estado=hecha')
        lineas = r.content.decode('utf-8-sig').splitlines()
        self.assertEqual(lineas[0], ';'.join(COLUMNAS))
        self.assertEqual(len(lineas), 2)
        self.assertIn(';suya.xlsx;', lineas[1])
        # la página la enlaza con los filtros puestos
        self.assertContains(self.lista(estado='hecha')[0], reverse('importacion:exportar') + '?estado=hecha&amp;formato=csv')

    def test_el_tope_de_la_descarga(self):
        from nucleo import descargas
        with mock.patch.object(descargas, 'TOPE_DESCARGAS', 1):
            lineas = self.abre(reverse('importacion:exportar') + '?formato=csv').content.decode('utf-8-sig').splitlines()
            self.assertEqual((lineas[0], len(lineas)), (descargas.AVISO_TOPE, 3))      # el aviso, las cabeceras y 1
            self.assertIn(';del-admin.xlsx;', lineas[2])                                # la más reciente
            self.assertContains(self.lista()[0], descargas.AVISO_TOPE)
            hoja = load_workbook(io.BytesIO(self.abre(reverse('importacion:exportar')).content))['Importaciones']
            self.assertEqual((hoja['A1'].value, hoja['A2'].value, hoja.max_row), (descargas.AVISO_TOPE, 'Nº', 3))
        self.assertNotContains(self.lista()[0], descargas.AVISO_TOPE)

    def test_desde_importar(self):
        pagina = self.abre(reverse('importacion:inicio'))
        self.assertContains(pagina, f'href="{reverse("importacion:lista")}"', count=2)
        self.assertContains(pagina, 'Plantilla global')
        self.assertContains(pagina, '3 altas · 1 cambio')          # en «Últimas importaciones», su resumen


class LaListaNoCrece(ConsultasFijas):
    """La lista de importaciones y su exportación no hacen una consulta por fila."""

    def test_lista_y_exportacion(self):
        from django.contrib.auth import get_user_model

        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                usuario = get_user_model().objects.create_user(f'persona{i}', '', None)
                Importacion.objects.create(fichero=f'f{i}.xlsx', usuario=usuario, entidad='sedes',
                                           estado=Importacion.Estado.HECHA, resultado={'creadas': i, 'hojas': []})
        self.no_crecen([reverse('importacion:lista'), reverse('importacion:exportar'),
                        reverse('importacion:exportar') + '?formato=csv'], crea)
