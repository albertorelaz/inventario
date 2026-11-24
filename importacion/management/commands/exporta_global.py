"""
Todo el inventario en un Excel, para llevarlo a una instalación nueva con importa_global: las hojas y las columnas de
la plantilla global («Todas las plantillas», en el orden en que se importan), cada una con todas sus filas (como las
exporta su lista). El historial, las notas y lo que tiene página pero no plantilla (NO_SE_IMPORTA: los perfiles de
acceso, cuyas claves no salen de la instalación) no van; de estos, dice cuántos había («No van»).

Antes, en una transacción que se deshace al acabar (la base no cambia), se apaña lo que la importación no podría
distinguir y se dice qué: lo que solo cambia en mayúsculas, tildes o espacios lleva « (2)» detrás (también la función
de dos despliegues de la misma aplicación en la misma máquina y el mismo entorno, y el certificado que se llama igual y
caduca el mismo día que el que renueva otro), y lo que lleva comas donde las plantillas separan nombres (o, en una
ubicación o un grupo de personas, la « / » de los niveles de su ruta; en una sede, el « · » que la separa de la ruta),
« - » en vez del separador; un login o un nº de serie o de inventario repetidos se quedan en la fila más antigua (un
correo repetido, no: cada persona se reconoce por lo primero que tenga de login, código y correo, y dos pueden
compartir el correo); una IP principal que no es de su máquina no va. Lo de antes queda en sus comentarios, con una
nota que acaba en «(migración)». Lo primero, los caracteres de control que no caben en un Excel (el salto
de línea manual de Word, pegado en unos comentarios) se quitan: ese salto, como uno de verdad. Y lo que está dentro de
otra fila de su tabla (una ubicación, un departamento, una máquina virtual, la renovación de un certificado) va
después de ella.

Cada hoja lleva delante la columna ID (importa_global no la mira: es para una instalación vacía) y, si hay VRFs, su
hoja y sus columnas aunque «Usa VRF» esté sin marcar: si no, se perderían.
"""
import re
from dataclasses import replace
from pathlib import Path

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Case, CharField, F, Q, TextField, When
from django.utils.text import capfirst

from importacion import exportar
from importacion.automaticas import paginas
from importacion.orden import ordena
from importacion.plantillas import todas
from importacion.valores import clave
from maquinas.models import Maquina
from nucleo.ajustes import usa_vrf
from nucleo.descargas import NO_CABEN_EN_EXCEL, para_excel
from nucleo.models import Ajustes
from personas.models import GrupoContactos
from red.models import VRF
from ubicaciones.models import Ubicacion

# columnas que resumen lo que tiene su propia hoja (MACs, Direcciones IP, Asignaciones, Accesos, Despliegues,
# Asignaciones de licencias): van vacías, porque al importar crearían antes lo suyo con menos datos (la IP sin su
# nombre DNS, el despliegue sin su función...) y su fila de la otra hoja saldría «Ya está» o repetida
EN_SU_HOJA = {'maquinas.Maquina': {'mac', 'ip', 'usuario', 'acceso'}, 'aplicaciones.Aplicacion': {'despliegues'},
              'licencias.Licencia': {'asignada_a_personas', 'asignada_a_maquinas'}}
# lo que la importación compara sin mayúsculas, tildes ni espacios de más (valores.clave) para saber qué fila es y a
# qué apunta otra: (app.Modelo, campo, los campos dentro de los que no se puede repetir)
REPETIDOS = [('maquinas.Fabricante', 'nombre', ()), ('maquinas.Modelo', 'nombre', ('fabricante',)),
             ('maquinas.CategoriaMaquina', 'nombre', ()), ('maquinas.Cluster', 'nombre', ()),
             ('ubicaciones.TipoUbicacion', 'nombre', ()), ('nucleo.Etiqueta', 'nombre', ()),
             ('nucleo.Proveedor', 'nombre', ()), ('ubicaciones.Sede', 'nombre', ()),
             ('ubicaciones.Ubicacion', 'nombre', ('sede',)), ('personas.GrupoContactos', 'nombre', ()),
             ('personas.RolContacto', 'nombre', ()), ('red.VRF', 'nombre', ()),
             ('aplicaciones.Aplicacion', 'nombre', ()), ('aplicaciones.Software', 'nombre', ('version',)),
             ('aplicaciones.Despliegue', 'funcion', ('aplicacion', 'maquina', 'entorno')),
             ('licencias.Licencia', 'producto', ('contrato',)),
             ('certificados.Certificado', 'nombre_comun', ('caducidad', 'num_serie')),
             ('nucleo.CampoPersonalizado', 'nombre', ('tabla', 'categoria', 'tipo_periferico')),
             ('maquinas.Maquina', 'nombre', ()), ('maquinas.Maquina', 'num_serie', ()),
             ('maquinas.Maquina', 'num_inventario', ()), ('perifericos.Periferico', 'num_serie', ()),
             ('perifericos.Periferico', 'num_inventario', ()), ('personas.Contacto', 'login', ()),
             ('personas.Contacto', 'nombre', ('login',))]   # sin login, por él
# lo que no se renombra (un login no admite espacios): se lo queda la fila más antigua y a las demás se les quita
QUITA = {('maquinas.Maquina', 'num_serie'), ('maquinas.Maquina', 'num_inventario'),
         ('perifericos.Periferico', 'num_serie'), ('perifericos.Periferico', 'num_inventario'),
         ('personas.Contacto', 'login')}
# los que se escriben en listas separadas por comas (Departamento, Depende de, Instalado en): sin separadores; los
# grupos de personas, tampoco con la «/» que separa los niveles de su ruta («Informática / Sistemas»), la que lleva un
# espacio a algún lado (personas.models.BARRA_DE_NIVEL); las ubicaciones, sin esa «/», y las sedes, sin el «·» entre
# espacios que separa la sede de la ruta («Sede central · Planta 1»): como los lee ubicaciones.rutas
SEPARADORES = re.compile(r'\s*[,;\r\n]+\s*')
EN_LISTAS = {'personas.GrupoContactos': re.compile(r'\s*[,;\r\n]+\s*|\s+/\s*|\s*/\s+'),
             'ubicaciones.Ubicacion': re.compile(r'\s+/\s*|\s*/\s+'), 'ubicaciones.Sede': re.compile(r'\s+·\s+'),
             'aplicaciones.Aplicacion': SEPARADORES, 'maquinas.Maquina': SEPARADORES}


def _nota(obj, nota):
    return f'{obj.comentarios.rstrip()}\n\n{nota}' if obj.comentarios.strip() else nota


def _sin_caracteres_de_control(escribe):
    """Los textos con caracteres de control que no caben en un Excel (nucleo.descargas.NO_CABEN_EN_EXCEL: el salto de
    línea manual de Word, pegado en unos comentarios...), sin ellos: el salto de línea de Word y el de página, como un
    salto de línea (en un texto de una línea, como un espacio); los demás, fuera. También en los campos personalizados.
    Antes de lo repetido: lo que queda igual que otro después de quitarlos lleva « (2)»."""
    patron = NO_CABEN_EN_EXCEL.pattern.replace('\x00', '\x01')        # un texto de PostgreSQL no lleva \x00
    for etiqueta in sorted({p.modelo for p in todas()}):
        modelo = apps.get_model(etiqueta)
        campos = {f.name for f in modelo._meta.concrete_fields}
        textos = [f for f in modelo._meta.concrete_fields if isinstance(f, (CharField, TextField)) and not f.primary_key]
        con_extra = 'campos_extra' in campos
        if not textos and not con_extra:
            continue
        donde = Q(pk__in=[])
        for f in textos:
            donde |= Q(**{f'{f.name}__regex': patron})
        if con_extra:
            donde |= ~Q(campos_extra={})
        for o in modelo._default_manager.filter(donde).order_by('pk'):
            cambios, cuales = {}, []
            for f in textos:
                antes = getattr(o, f.attname) or ''
                if NO_CABEN_EN_EXCEL.search(antes):
                    cambios[f.attname] = para_excel(antes, ' ' if isinstance(f, CharField) else '\n')
                    cuales.append(str(f.verbose_name))
            extra = getattr(o, 'campos_extra', None) or {}
            if any(isinstance(v, str) and NO_CABEN_EN_EXCEL.search(v) for v in extra.values()):
                cambios['campos_extra'] = {k: para_excel(v) if isinstance(v, str) else v for k, v in extra.items()}
                cuales.append('sus campos personalizados')
            if not cambios:
                continue
            que = ', '.join(cuales)
            if 'comentarios' in campos:
                o.comentarios = cambios.get('comentarios', o.comentarios)
                cambios['comentarios'] = _nota(o, f'Tenía caracteres de control, que no caben en un Excel, en {que}: los '
                                                  'saltos de línea de Word, como saltos de línea; los demás, quitados '
                                                  '(migración).')
            modelo._default_manager.filter(pk=o.pk).update(**cambios)
            escribe(f'{modelo._meta.verbose_name.capitalize()} «{para_excel(str(o), " ")}»: sin los caracteres de '
                    f'control de {que} (no caben en un Excel)')


def _apana(escribe):
    """Cambia en la base (en la transacción que se deshará) lo que la importación no podría distinguir."""
    _sin_caracteres_de_control(escribe)
    for etiqueta, campo, ambito in REPETIDOS:
        modelo, quita = apps.get_model(etiqueta), (etiqueta, campo) in QUITA
        f = modelo._meta.get_field(campo)
        usados, cambian = {}, []
        for o in modelo._default_manager.order_by('pk'):
            valor = getattr(o, campo) or ''
            de = tuple(clave(x) if isinstance(x, str) else x
                       for x in (getattr(o, modelo._meta.get_field(a).attname) for a in ambito))
            separa = not quita and etiqueta in EN_LISTAS and EN_LISTAS[etiqueta].search(valor)
            if valor.strip() and ((de, clave(valor)) in usados or separa):
                cambian.append((o, de, separa))
            elif valor.strip():
                usados[de, clave(valor)] = o
        for o, de, separa in cambian:
            antes = getattr(o, campo)
            if quita:
                otro = usados[de, clave(antes)]
                nuevo, nota = (None if f.null else ''), f'Tenía {f.verbose_name} «{antes}», el de «{otro}» (migración).'
                escribe(f'{modelo._meta.verbose_name.capitalize()} «{o}»: sin {f.verbose_name} «{antes}» '
                        f'(es el de «{otro}»)')
            else:
                base = EN_LISTAS[etiqueta].sub(' - ', antes).strip(' -') if separa else antes.strip()
                nuevo, n = base[:f.max_length], 2
                while (de, clave(nuevo)) in usados:
                    nuevo, n = f'{base[:f.max_length - len(f" ({n})")]} ({n})', n + 1
                usados[de, clave(nuevo)] = o
                nota = f'Se llamaba «{antes}» (migración).'
                escribe(f'{modelo._meta.verbose_name.capitalize()} «{antes}» → «{nuevo}»')
            modelo._default_manager.filter(pk=o.pk).update(**{campo: nuevo, 'comentarios': _nota(o, nota)})
    # las ubicaciones y los grupos de personas renombrados, y lo que tienen dentro, con su ruta al día (como al
    # guardarlos)
    Ubicacion.rehace_rutas()
    GrupoContactos.rehace_rutas()
    _anteriores(escribe)
    # una IP principal que no es de su máquina (en la web tiene que ser una de las suyas): no hay dónde escribirla
    for m in Maquina.objects.filter(ip_principal__isnull=False).exclude(ip_principal__maquina=F('pk')):
        Maquina.objects.filter(pk=m.pk).update(ip_principal=None, comentarios=_nota(
            m, f'Su IP principal era {m.ip_principal.direccion.ip}, que no es suya (migración).'))
        escribe(f'Máquina «{m}»: sin IP principal ({m.ip_principal.direccion.ip} no es suya)')
    # un despliegue repetido ya no puede estar: la base no deja repetir su aplicación, máquina, entorno y función (sin
    # mayúsculas) y lo que solo cambia en tildes o espacios lleva « (2)» arriba (REPETIDOS)


def _anteriores(escribe):
    """«Sustituye a» escribe el certificado que renueva por su nombre y su caducidad: si otro se llama igual y
    caduca el mismo día (solo cambia el nº de serie), no se sabría cuál es. Entonces el más nuevo de los dos lleva
    « (2)» detrás del nombre, como lo repetido (_apana)."""
    from certificados.models import Certificado
    anteriores = set(Certificado.objects.exclude(sustituye_a=None).values_list('sustituye_a', flat=True))
    grupos = {}
    for c in Certificado.objects.order_by('pk'):
        grupos.setdefault((clave(c.nombre_comun), c.caducidad), []).append(c)
    largo = Certificado._meta.get_field('nombre_comun').max_length
    for (_, caducidad), mismos in list(grupos.items()):
        if len(mismos) < 2 or not anteriores & {c.pk for c in mismos}:
            continue
        for c in mismos[1:]:
            nuevo, n = c.nombre_comun, 2
            while (clave(nuevo), caducidad) in grupos:
                nuevo, n = f'{c.nombre_comun[:largo - len(f" ({n})")]} ({n})', n + 1
            grupos[clave(nuevo), caducidad] = [c]
            Certificado.objects.filter(pk=c.pk).update(nombre_comun=nuevo, comentarios=_nota(
                c, f'Se llamaba «{c.nombre_comun}» (migración).'))
            escribe(f'Certificado «{c.nombre_comun}» → «{nuevo}» (otro se llama igual y caduca el mismo día)')


def _padres_primero(objetos):
    """Lo que está dentro de otra fila de su tabla (una ubicación, un departamento, una máquina virtual), después de
    ella: al importar, cada fila encuentra ya creada la de fuera."""
    modelo = objetos.model
    dentro = next((f.attname for f in modelo._meta.concrete_fields if f.is_relation and f.related_model is modelo),
                  None)
    padres = dict(objetos.values_list('pk', dentro)) if dentro else {}
    if not any(padres.values()):
        return objetos.order_by('pk')

    def nivel(pk):
        n = 0
        while padres.get(pk) is not None and n <= len(padres):
            pk, n = padres[pk], n + 1
        return n
    orden = sorted(padres, key=lambda pk: (nivel(pk), pk))
    return objetos.order_by(Case(*(When(pk=pk, then=n) for n, pk in enumerate(orden)), default=len(orden)))


class Command(BaseCommand):
    help = 'Exporta todo el inventario a un Excel con una hoja por plantilla (para importa_global).'

    def add_arguments(self, parser):
        parser.add_argument('fichero', help='El Excel (.xlsx) que se crea.')

    def handle(self, fichero, **opciones):
        apanado = []
        con_vrf = False
        with transaction.atomic():
            _apana(apanado.append)
            if VRF.objects.exists() and not usa_vrf():
                # sin «Usa VRF», las plantillas no llevan VRF: en la transacción que se deshace, como si lo usara
                Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(usa_vrf=True)
                con_vrf = True
            hojas = []
            for p in ordena(todas()):
                # lo que pone sola la plantilla (la categoría de las máquinas, el tipo de los periféricos) es su filtro
                filtro = {'categoria__nombre' if campo == 'categoria' else campo: valor
                          for campo, valor in p.fijos.items()}
                if p.modelo == 'maquinas.Maquina' and not p.fijos:             # la hoja de las que no tienen
                    filtro = {'categoria': None}
                vacias = EN_SU_HOJA.get(p.modelo, ())
                p = replace(p, columnas=tuple(replace(c, campo='') if c.campo in vacias else c for c in p.columnas))
                hojas.append((p, _padres_primero(apps.get_model(p.modelo)._default_manager.filter(**filtro))))
            # que no se quede nada fuera (lo de una categoría o un tipo que no tuviera hoja)
            fuera = {p.modelo: apps.get_model(p.modelo)._default_manager.count() for p, _ in hojas}
            for p, objetos in hojas:
                fuera[p.modelo] -= objetos.count()
            if any(fuera.values()):
                raise CommandError('No se exportaría todo: ' + ', '.join(
                    f'{n} de {apps.get_model(m)._meta.verbose_name_plural}' for m, n in fuera.items() if n))
            # ni dos hojas que se llamen igual (openpyxl cambiaría el nombre de la segunda y no se importaría)
            nombres = {}
            for p, _ in hojas:
                nombres.setdefault(clave(p.hoja), []).append(p.hoja)
            if repetidas := [' y '.join(f'«{h}»' for h in mismas) for mismas in nombres.values() if len(mismas) > 1]:
                raise CommandError('Dos hojas se llamarían igual: ' + ', '.join(repetidas) + '. No se ha exportado '
                                   'nada.')
            # ni lo que no cabe en una celda (openpyxl lo cortaría sin decir nada)
            no_caben = []
            contenido = exportar.libro(hojas, no_caben)
            if no_caben:
                raise CommandError(
                    f'No cabe{"n" if len(no_caben) > 1 else ""} en una celda de Excel (como mucho, '
                    f'{exportar.MAX_CELDA} caracteres): '
                    + '; '.join(f'hoja «{h}», «{o}», {c} ({n} caracteres)' for h, o, c, n in no_caben[:20])
                    + (f' y {len(no_caben) - 20} más' if len(no_caben) > 20 else '')
                    + '. Acórtalo en la aplicación (o pásalo a una nota, que no va en el Excel) y vuelve a exportar. '
                      'No se ha exportado nada.')
            Path(fichero).write_bytes(contenido)
            cuantas = [f'{p.hoja}: {objetos.count()}' for p, objetos in hojas]
            # lo que tiene página pero no plantilla (los perfiles de acceso: sus claves no salen de la instalación)
            no_van = [f'{capfirst(m._meta.verbose_name_plural)}: {n} (no se importan: en la nueva se crean a mano)'
                      for m in paginas() if getattr(m, 'NO_SE_IMPORTA', False) and (n := m._default_manager.count())]
            transaction.set_rollback(True)
        if apanado:
            self.stdout.write(f'Apañado para que se pueda importar ({len(apanado)}; en la base no cambia nada):')
            for linea in apanado:
                self.stdout.write(f'  {linea}')
        if con_vrf:
            self.stdout.write('Hay VRFs y «Usa VRF» está sin marcar: van su hoja y sus columnas (importa_global lo '
                              'marca en la instalación nueva).')
        for linea in cuantas:
            self.stdout.write(linea)
        if no_van:
            self.stdout.write('No van:')
            for linea in no_van:
                self.stdout.write(f'  {linea}')
