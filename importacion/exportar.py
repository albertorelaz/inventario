"""
Exportar una lista (con sus filtros) a CSV o Excel, con las mismas columnas y la misma hoja que su plantilla de
importación: lo exportado se puede retocar y volver a importar (lo que ya está no se toca; lo nuevo se crea).

Cada columna se escribe como la lee la importación: lo que apunta a otra tabla, por su nombre (una persona, por su
clave: importacion.referencias; un grupo de personas, por su ruta; una máquina retirada que se llama como otra en uso,
«Nombre (retirada)»; lo que tiene en_celda(), con él); las opciones,
por su texto; Sí / No; las fechas, dd/mm/aaaa; los campos personalizados, de campos_extra. Delante va el ID de cada
fila («<tabla>-<número>@<instalación>»: al volver a importarla se reconoce aunque cambie lo demás) y detrás, las
columnas que solo salen al exportar (SOLO_EXPORTACION del modelo: [('Título', 'atributo')], con su classmethod opcional
para_exportar(qs) para leerlas sin una consulta por fila), que la importación reconoce y no lee.
"""
import csv
import io
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from functools import cached_property

from django.core.exceptions import FieldDoesNotExist
from django.db import models
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill

from nucleo.campos import VariasOpcionesField
from personas import grupos

from . import referencias
from .excel import OBLIGATORIA, OPCIONAL, TEXTO_OSCURO, _texto
from .plantillas import todas
from .referencias import texto_persona
from .reglas import texto_id
from .valores import clave

SOLO_EXPORTACION = 'E9ECEF'     # cabecera de una columna que solo sale al exportar (gris)
MAX_CELDA = 32767               # lo que cabe en una celda de Excel: openpyxl corta lo de más sin decir nada

# en un CSV, Excel tomaría por una fórmula lo que empieza por uno de estos (también un tabulador o un retorno de carro
# delante del =, como avisa OWASP)
PELIGROSOS = ('=', '+', '-', '@', '\t', '\r')
# columnas que, aunque el modelo tenga un campo con ese nombre, se escriben como las lee su plantilla (el modelo sin
# su fabricante, la persona por su clave, el software sin su versión, la licencia de una asignación sin su contrato, el
# certificado que renueva con su caducidad)
SIEMPRE_ESPECIALES = {'modelo', 'responsable', 'responsable_funcional', 'usada_por', 'software', 'licencia',
                      'contacto', 'sustituye_a',
                      'memoria_mb', 'disco_mb',
                      'macs',
                      'tabla',      # la de un campo personalizado, por su nombre («Máquinas»), no por su clave
                      }


def con_hora(valor):
    """Una fecha con su hora como la lee la importación: dd/mm/aaaa hh:mm, en la hora de aquí. La hora que se
    repite al volver al horario de invierno (dos veces las 02:30) lleva detrás su desfase («25/10/2026 02:30 +01:00»):
    sin él, al importarla se tomaría la primera (importacion.reglas.de_aqui) y la segunda volvería una hora antes."""
    if not timezone.is_aware(valor):
        return valor.strftime('%d/%m/%Y %H:%M')
    local = timezone.localtime(valor)
    desfase = local.utcoffset()
    if local.replace(fold=1 - local.fold).utcoffset() == desfase:
        return local.strftime('%d/%m/%Y %H:%M')
    minutos = int(desfase.total_seconds()) // 60
    signo, minutos = ('+' if minutos >= 0 else '-'), abs(minutos)
    return f'{local:%d/%m/%Y %H:%M} {signo}{minutos // 60:02d}:{minutos % 60:02d}'


# lo que leen de otras tablas las columnas que no son un campo del modelo: (select_related, prefetch_related)
LEEN = {
    'fabricante': (('modelo__fabricante',), ()),
    'ip': (('ip_principal',), ()),
    'macs': ((), ('macs',)),
    'acceso': ((), ('accesos',)),
    'principal': (('maquina',), ()),
    'asignada_a_personas': ((), ('asignaciones__contacto',)),
    'asignada_a_maquinas': ((), ('asignaciones__maquina',)),
    'despliegues': ((), ('despliegues__maquina',)),
    'version': (('software',), ()),
    'licencia_contrato': (('licencia',), ()),
    'vrf': (('ip__vrf',), ()),
    'vrf_ip': (('ip_principal__vrf',), ()),
    'sede': (('ubicacion__sede',), ()),         # en lo que no tiene sede, la de su ubicación (Valores._sede)
}
# lo que se escribe de un objeto relacionado lee a su vez otra tabla (el modelo lleva su fabricante; la ubicación,
# su sede si hay dos con el mismo nombre)
LEEN_SUS = {'maquinas.Modelo': 'fabricante', 'ubicaciones.Ubicacion': 'sede'}


def como_se_escribe_licencia():
    """Cómo escriben una licencia la exportación y la lista desplegable de las plantillas, para que la
    importación la encuentre: por su producto o, si hay otras del mismo producto (también si solo cambian las
    mayúsculas, las tildes o los espacios) y tiene contrato, «Producto · contrato». Devuelve la función que la escribe."""
    from licencias.models import Licencia
    productos = Counter(clave(p) for p in Licencia.objects.values_list('producto', flat=True))
    return lambda l: f'{l} · {l.contrato}' if productos[clave(l.producto)] > 1 and l.contrato else str(l)


def plantilla_de(modelo, request):
    """La plantilla de la página que se exporta: la de su opción del menú, la única de su tabla (la hoja «Máquinas»,
    desde cualquier lista de máquinas) o, si no hay una sola, la que sale de su formulario."""
    from nucleo.ficha import url_de

    from .automaticas import paginas, plantilla_de as automatica
    from .paginas import de_la_pagina
    p = de_la_pagina(modelo, request, ruta=url_de(modelo, 'lista'))
    if p is not None:
        return p
    suyas = [p for p in todas() if p.modelo == modelo._meta.label]
    return suyas[0] if len(suyas) == 1 else automatica(modelo, paginas()[modelo])


def _campo(modelo, campo):
    """El campo del modelo que escribe una columna, o None si la columna no es uno de sus campos (la MAC de una
    máquina) o es lo que apunta al modelo desde otra tabla (las asignaciones de una licencia)."""
    try:
        f = modelo._meta.get_field(campo)
    except FieldDoesNotExist:
        return None
    return None if f.auto_created and not f.concrete else f


def con_lo_que_leen(plantilla, objetos):
    """Los objetos con lo que sus columnas leen de otras tablas ya pedido (una consulta por tabla, no una por fila)."""
    modelo = objetos.model

    def vale(ruta):
        f = _campo(modelo, ruta.split('__')[0]) or next(
            (r for r in modelo._meta.related_objects if r.get_accessor_name() == ruta.split('__')[0]), None)
        return f is not None and f.is_relation

    juntos, aparte = [], []
    for c in plantilla.en_fichero:
        f = _campo(modelo, c.campo)
        if f is not None and f.many_to_many:
            aparte.append(_varios(f))
        elif f is not None and f.is_relation:
            juntos.append(c.campo)
            sus = LEEN_SUS.get(f.related_model._meta.label)
            if sus:
                juntos.append(f'{c.campo}__{sus}')
        elif f is None and c.campo in LEEN:
            juntos += [r for r in LEEN[c.campo][0] if vale(r)]
            aparte += [r for r in LEEN[c.campo][1] if vale(r)]
    return objetos.select_related(*dict.fromkeys(juntos)).prefetch_related(*dict.fromkeys(aparte))


def _varios(f):
    """Lo que se pide de un varios a varios: todo, salvo en el software de una máquina, que va sin el que dio de alta
    la lectura SNMP (está entero en la hoja «Software instalado»; en un servidor son cientos y no cabrían en la
    celda)."""
    if f.related_model._meta.label == 'aplicaciones.Software':
        return models.Prefetch(f.name, queryset=f.related_model.objects.filter(automatico=False))
    return f.name


class Valores:
    """Lo que va en cada celda de una fila exportada (los objetos vienen de con_lo_que_leen: nada consulta por
    celda)."""

    def __init__(self, objetos):
        from nucleo.ajustes import leidos
        from ubicaciones.models import Ubicacion
        self.instalacion = leidos().id_instalacion
        # dos ubicaciones con el mismo nombre (también si solo cambia en mayúsculas, tildes o espacios: la importación
        # las busca así), con su sede
        repetidas = Counter(clave(n) for n in Ubicacion.objects.values_list('nombre', flat=True))
        self.ubicacion = lambda u: f'{u.sede} · {u.nombre}' if repetidas[clave(u.nombre)] > 1 else u.nombre
        # dos licencias del mismo producto (con otro contrato), por los dos: como las busca la importación (la que no
        # tiene contrato, por su producto)
        self.licencia = como_se_escribe_licencia()
        self.objetos = objetos
        self._campos = {}           # (app.Modelo, columna) -> su campo (o None)
        self._opciones = {}         # campo -> {valor: texto}
        self._personalizados = {}   # app.Modelo -> {clave: campo personalizado}

    def de(self, obj, campo):
        if campo == 'id':
            return texto_id(obj, self.instalacion)
        if campo.startswith('extra_'):
            return self.extra(obj, campo[len('extra_'):])
        k = (obj._meta.label, campo)
        if k not in self._campos:
            self._campos[k] = _campo(type(obj), campo)
        f = self._campos[k]
        especial = getattr(self, f'_{campo}', None)
        if especial is not None and (f is None or campo in SIEMPRE_ESPECIALES):
            return especial(obj)
        if f is None:
            return ''
        if f.many_to_many:
            return ', '.join(str(self.texto(x)) for x in getattr(obj, campo).all())
        valor = getattr(obj, campo, None)
        if isinstance(f, VariasOpcionesField):      # sus opciones son las de su campo base: f.choices no las tiene
            return f.texto(valor)
        if f.choices and valor not in (None, ''):
            if f not in self._opciones:
                self._opciones[f] = dict(f.flatchoices)
            return str(self._opciones[f].get(valor, valor))
        if f.is_relation and valor is not None and (f.related_model is type(obj)
                                                    or campo in getattr(obj, 'POR_SU_RUTA', ())):
            # «Dentro de» (una de su misma tabla) y lo que su plantilla lee por su ruta (la ubicación de una persona, de
            # un periférico), como lo lee su plantilla: una ubicación, con su ruta en la sede de la fila («Edificio B /
            # Planta 1») o, si es de otra (lo que entró así con un Excel de inventario, que importa_global carga tal
            # cual, o una persona que se sienta en otra sede), con la suya delante. La sede de la fila es la suya o, en
            # lo que no tiene sede (un periférico), la de la propia ubicación, que va en su columna Sede (_sede)
            if hasattr(valor, 'texto_completo') and valor.sede_id != getattr(obj, 'sede_id', valor.sede_id):
                return valor.texto_completo()
            return str(valor)
        return self.texto(valor)

    def texto(self, valor):
        if valor is None:
            return ''
        if isinstance(valor, bool):
            return 'Sí' if valor else 'No'
        if isinstance(valor, datetime):
            # en la hora local, como se ve en la web
            return con_hora(valor)
        if isinstance(valor, date):
            return valor.strftime('%d/%m/%Y')
        if isinstance(valor, Decimal):
            return int(valor) if valor == valor.to_integral() else valor.normalize()
        if isinstance(valor, (int, float)):
            return valor
        if isinstance(valor, models.Model):
            if hasattr(valor, 'en_celda'):
                # lo que dice él mismo cómo se escribe en una celda (un periférico, por su nº de inventario o de serie:
                # como lo busca su gancho de_celda
                return valor.en_celda()
            # un puerto de red, por su nombre: su equipo va en su propia columna; una persona, por su clave; un grupo
            # de personas, por su ruta
            especial = {'ubicaciones.Ubicacion': self.ubicacion, 'licencias.Licencia': self.licencia,
                        'conexiones.PuertoRed': lambda p: p.puerto, 'personas.Contacto': self.persona,
                        'personas.GrupoContactos': grupos.texto, 'maquinas.Maquina': self.maquina}
            return especial.get(valor._meta.label, str)(valor)
        if isinstance(valor, (list, tuple)):
            return ', '.join(str(x) for x in valor)
        return str(valor)

    def persona(self, p):
        """Una persona, como la busca la importación (importacion.referencias): su clave (lo primero que tenga de
        login, código y correo, que no se repite) o, si no tiene, su nombre. Toda columna que nombra a una persona."""
        return texto_persona(p)

    def maquina(self, m):
        """Una máquina, como la busca la importación (Regla.busca_maquina): su nombre o, si está retirada y otra que no
        lo está se llama igual (sin mirar mayúsculas, tildes ni espacios), «Nombre (retirada)». Toda columna que nombra
        una máquina (salvo «Alojada en», que es de su hoja)."""
        if m is None:
            return ''
        return referencias.con_retirada(m.nombre) if m.pk in self._retiradas_con_otra_en_uso else m.nombre

    @cached_property
    def _retiradas_con_otra_en_uso(self):
        """Los ids de las máquinas retiradas que se llaman como otra que no lo está: dos consultas por exportación, y
        ninguna sin el estado Retirada (referencias.retiradas())."""
        from maquinas.models import Maquina
        retiradas = referencias.retiradas()
        if retiradas is None:
            return frozenset()
        en_uso = {clave(n) for n in Maquina.objects.filter(~retiradas).values_list('nombre', flat=True)}
        return frozenset(pk for pk, nombre in Maquina.objects.filter(retiradas).values_list('pk', 'nombre')
                         if clave(nombre) in en_uso)

    def extra(self, obj, clave):
        from nucleo.peticion import campos_personalizados
        tabla = obj._meta.label
        if tabla not in self._personalizados:
            self._personalizados[tabla] = {c.clave: c for c in campos_personalizados(tabla)}
        valor = (getattr(obj, 'campos_extra', None) or {}).get(clave)
        campo = self._personalizados[tabla].get(clave)
        return (campo.visible(valor) if campo else valor) or ''

    # ------------------------------------------------------------------ columnas que no son un campo del modelo
    def _modelo(self, obj):
        return obj.modelo.nombre if getattr(obj, 'modelo_id', None) else ''

    def _fabricante(self, obj):
        return str(obj.modelo.fabricante) if getattr(obj, 'modelo_id', None) else ''

    def _host(self, obj):
        return obj.host.nombre if getattr(obj, 'host_id', None) else ''

    def _memoria_mb(self, obj):
        """La memoria de una máquina en GB, como la lee su columna (se guarda en MB): exacta y sin ceros de sobra (12,5),
        para que vuelva igual; el separador decimal lo pone Excel (en un CSV, el de Ajustes)."""
        from maquinas.recursos import en_gb
        gb = en_gb(getattr(obj, 'memoria_mb', None))
        return '' if gb is None else gb

    def _disco_mb(self, obj):
        from maquinas.recursos import en_gb
        gb = en_gb(getattr(obj, 'disco_mb', None))
        return '' if gb is None else gb

    def _macs(self, obj):
        """Todas las MACs de una máquina, separadas por comas, en el orden en que se dieron de alta (de las ya leídas:
        order_by() haría una consulta por fila), como las lee su columna."""
        if not hasattr(obj, 'macs'):
            return ''
        return ', '.join(str(m.direccion) for m in sorted(obj.macs.all(), key=lambda m: m.pk))

    def _ip(self, obj):
        return str(obj.ip_principal.direccion) if getattr(obj, 'ip_principal_id', None) else ''

    def _vrf_ip(self, obj):
        """El VRF de la IP principal de una máquina (vacío: la tabla global)."""
        ip = obj.ip_principal if getattr(obj, 'ip_principal_id', None) else None
        return str(ip.vrf) if ip is not None and ip.vrf_id else ''

    def _sede(self, obj):
        """En lo que no guarda su sede (un periférico), la de su ubicación: con ella, su plantilla busca la ubicación
        por su ruta (POR_SU_RUTA)."""
        return str(obj.ubicacion.sede) if getattr(obj, 'ubicacion_id', None) else ''

    def _tabla(self, obj):
        """La tabla de un campo personalizado, por su nombre («Máquinas»), como la ofrece la lista de su plantilla (al
        importar vale también la clave, maquinas.Maquina); la de una tabla que ya no tiene páginas, por su clave."""
        if not hasattr(self, '_nombres_tablas'):
            from nucleo.models import CampoPersonalizado
            self._nombres_tablas = dict(CampoPersonalizado.tablas())
        valor = getattr(obj, 'tabla', '') or ''
        return self._nombres_tablas.get(valor, valor) if obj._meta.label == 'nucleo.CampoPersonalizado' else valor

    def _acceso(self, obj):
        acceso = min(obj.accesos.all(), key=lambda a: a.pk, default=None) if hasattr(obj, 'accesos') else None
        return acceso.direccion if acceso else ''

    def _principal(self, obj):
        return 'Sí' if obj.maquina_id and obj.maquina.ip_principal_id == obj.pk else ''

    def _responsable(self, obj):
        return self.persona(obj.responsable) if getattr(obj, 'responsable_id', None) else ''

    def _responsable_funcional(self, obj):
        return self.persona(obj.responsable_funcional) if getattr(obj, 'responsable_funcional_id', None) else ''

    def _usada_por(self, obj):
        """Los grupos de personas que usan una aplicación, por su ruta («Informática / Sistemas»), como los escriben las
        demás columnas que nombran un grupo (personas.grupos.texto) y como los lee su plantilla."""
        return ', '.join(grupos.texto(g) for g in obj.usada_por.all()) if hasattr(obj, 'usada_por') else ''

    def _asignadas(self, obj, campo):
        """A quién o a qué tiene asignada ahora una licencia, como lo lee su plantilla: solo las vigentes (las
        terminadas van en la hoja de asignaciones), cada persona por su clave (persona()) o cada máquina por su nombre
        (maquina()), una vez cada una (de las ya leídas: filtrar en la base haría una consulta por fila)."""
        if not hasattr(obj, 'asignaciones'):
            return ''
        nombres = (self.persona(a.contacto) if campo == 'contacto' else self.maquina(a.maquina)
                   for a in obj.asignaciones.all() if getattr(a, f'{campo}_id') and a.vigente)
        return ', '.join(dict.fromkeys(nombres))

    def _asignada_a_personas(self, obj):
        return self._asignadas(obj, 'contacto')

    def _asignada_a_maquinas(self, obj):
        return self._asignadas(obj, 'maquina')

    def _software(self, obj):
        """En el software instalado, el nombre del software (su versión va en su columna); en una máquina, el suyo del
        catálogo como se ve en la web («Tomcat 9.0.85»), separado por comas (ya leído: con_lo_que_leen), sin el que
        dio de alta la lectura SNMP (_varios)."""
        valor = getattr(obj, 'software', None)
        if isinstance(valor, models.Model):
            return valor.nombre
        if hasattr(valor, 'all'):
            return ', '.join(str(s) for s in valor.all() if not s.automatico)
        return valor if isinstance(valor, str) else ''

    def _version(self, obj):
        """La versión del software instalado."""
        return obj.software.version if getattr(obj, 'software_id', None) else ''

    def _licencia(self, obj):
        """En una asignación, el producto de su licencia (su contrato va en su columna); en el software, como la
        busca su plantilla."""
        if not getattr(obj, 'licencia_id', None):
            return ''
        return obj.licencia.producto if _es_asignacion(obj) else self.licencia(obj.licencia)

    def _licencia_contrato(self, obj):
        return obj.licencia.contrato if getattr(obj, 'licencia_id', None) else ''

    def _contacto(self, obj):
        """La persona de una asignación (de una licencia o de una máquina), como la busca su plantilla: persona()."""
        return self.persona(obj.contacto) if getattr(obj, 'contacto_id', None) else ''

    def _sustituye_a(self, obj):
        """El certificado que renueva, con su caducidad: las renovaciones de un certificado se llaman igual."""
        return obj.sustituye_a.nombre_y_caducidad if getattr(obj, 'sustituye_a_id', None) else ''

    def _vrf(self, obj):
        """El VRF de su IP, en lo que no lo guarda (un puerto abierto, un equipo descubierto; lo que tiene su propio
        VRF lo escribe de su campo)."""
        ip = obj.ip if getattr(obj, 'ip_id', None) else None
        return str(ip.vrf) if ip is not None and ip.vrf_id else ''

    def _despliegues(self, obj):
        """Dónde está desplegada una aplicación: sus máquinas (maquina()), sin repetir."""
        if not hasattr(obj, 'despliegues'):
            return ''
        return ', '.join(sorted({self.maquina(d.maquina) for d in obj.despliegues.all()}))


def _es_asignacion(obj):
    return obj._meta.label == 'licencias.AsignacionLicencia'


def solo_exportacion(modelo):
    """[(título, atributo)] de las columnas que solo salen al exportar (SOLO_EXPORTACION del modelo)."""
    return list(getattr(modelo, 'SOLO_EXPORTACION', ()) or ())


def cabeceras(plantilla, modelo):
    """[(título, obligatoria, solo exportación)] de las columnas del fichero exportado."""
    return ([(c.titulo, c.obligatoria, False) for c in plantilla.en_fichero]
            + [(titulo, False, True) for titulo, _ in solo_exportacion(modelo)])


def filas(plantilla, objetos):
    for _, valores in _filas(plantilla, objetos):
        yield valores


def _filas(plantilla, objetos):
    """(objeto, [valores de sus columnas]) de cada fila."""
    columnas, solo = plantilla.en_fichero, solo_exportacion(objetos.model)
    if solo and hasattr(objetos.model, 'para_exportar'):
        objetos = objetos.model.para_exportar(objetos)      # lo que leen, para todas las filas a la vez
    objetos = con_lo_que_leen(plantilla, objetos)
    valores = Valores(objetos)
    for obj in objetos:
        yield obj, ([valores.de(obj, c.campo) for c in columnas]
                    + [valores.texto(_lee(obj, atributo)) for _, atributo in solo])


def _lee(obj, atributo):
    valor = getattr(obj, atributo, None)
    return valor() if callable(valor) else valor


def libro(hojas, no_caben=None):
    """El Excel: por cada (plantilla, objetos), una hoja con el nombre de su plantilla (así se puede volver a
    importar), cabeceras como las de la plantilla y una fila por objeto. El texto va siempre como texto (nada se
    convierte en fórmula). no_caben: una lista en la que se apunta cada texto que no cabe en una celda (más de
    MAX_CELDA caracteres, que openpyxl cortaría): (hoja, objeto, columna, largo); lo usa exporta_global."""
    wb = Workbook()
    wb.remove(wb.active)
    for plantilla, objetos in hojas:
        hoja = wb.create_sheet(plantilla.hoja)
        anchos = [c.ancho for c in plantilla.en_fichero]
        titulos = [titulo for titulo, _, _ in cabeceras(plantilla, objetos.model)]
        for n, (titulo, obligatoria, solo) in enumerate(cabeceras(plantilla, objetos.model), start=1):
            celda = _texto(hoja.cell(1, n), titulo + (' *' if obligatoria else ''))
            celda.font = Font(bold=True, color='FFFFFF' if obligatoria else TEXTO_OSCURO)
            celda.fill = PatternFill('solid', fgColor=OBLIGATORIA if obligatoria else SOLO_EXPORTACION if solo
                                     else OPCIONAL)
            if solo:
                celda.comment = Comment('Solo sale al exportar: al importar no se lee.', 'Inventario')
            hoja.column_dimensions[celda.column_letter].width = anchos[n - 1] if n <= len(anchos) else 18
        for fila, (obj, valores) in enumerate(_filas(plantilla, objetos), start=2):
            for n, valor in enumerate(valores, start=1):
                if isinstance(valor, (int, float, Decimal)) and not isinstance(valor, bool):
                    hoja.cell(fila, n).value = valor
                elif valor not in ('', None):
                    if no_caben is not None and len(str(valor)) > MAX_CELDA:
                        no_caben.append((plantilla.hoja, str(obj), titulos[n - 1], len(str(valor))))
                    _texto(hoja.cell(fila, n), valor)
        hoja.freeze_panes = 'A2'
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()


def sin_formula(texto):
    """El texto de una celda de un CSV con un apóstrofo delante si Excel lo tomaría por una fórmula (empieza por
    PELIGROSOS): la importación se lo quita (lectura._sin_apostrofo)."""
    return "'" + texto if texto.startswith(PELIGROSOS) else texto


def a_csv(plantilla, objetos):
    """El CSV («;», UTF-8 con BOM, como lo abre Excel en español). Lo que empieza por = + - @ va con un apóstrofo
    delante para que Excel no lo tome por una fórmula (la importación se lo quita), también en la cabecera (el título
    de un campo personalizado es su nombre). Los decimales, con el separador
    decimal de Ajustes, y los importes del modelo (IMPORTES), como en la ficha: «1.250,50 €» (la
    importación los lee igual)."""
    from nucleo.formato import importe, importes, numero
    salida = io.StringIO(newline='')
    escritor = csv.writer(salida, delimiter=';', lineterminator='\r\n')
    escritor.writerow([sin_formula(titulo + (' *' if obligatoria else ''))
                       for titulo, obligatoria, _ in cabeceras(plantilla, objetos.model)])
    suyos = importes(objetos.model)
    es_importe = ([c.campo in suyos for c in plantilla.en_fichero]
                  + [atributo in suyos for _, atributo in solo_exportacion(objetos.model)])

    def celda(valor, de_importe):
        if isinstance(valor, str):
            return sin_formula(valor)
        if isinstance(valor, (int, float, Decimal)) and not isinstance(valor, bool):
            if de_importe:
                return importe(valor)
            if isinstance(valor, (float, Decimal)):
                return numero(valor)
        return valor

    for valores in filas(plantilla, objetos):
        escritor.writerow([celda(v, de_importe) for v, de_importe in zip(valores, es_importe)])
    return ('﻿' + salida.getvalue()).encode('utf-8')
