"""
Compara una base antes y después de pasar las migraciones que van detrás de las iniciales (comprueba.sh la deja en la
carpeta que se le da): la foto de la base (antes.json y despues.json, de foto.py) y el Excel de inventario (antes.xlsx y
despues.xlsx, de exporta_global). Dice lo que no cuadra y sale con 1 si hay algo; si no, con 0.

    python docs/conversion/comprueba.py <carpeta>

En la base, fila a fila y columna a columna: lo que sigue en las dos tiene que valer lo mismo, salvo lo que convierte
una migración, que tiene que haberse convertido según su regla (REGLAS: el estado que desaparece pasa a Activa con su
nota, la memoria y el disco a MB, el sistema operativo y el tipo de periférico al catálogo, el usuario de un periférico
a su responsable, las asignaciones de rol Usuario al responsable de su máquina...). Lo que desaparece (una columna o
una tabla) tiene que estar en otro sitio (QUITADAS), y lo nuevo solo puede estar en las tablas que lo esperan. En el
Excel, cada celda de cada hoja de antes tiene que estar en la de después, en su columna de ahora y convertida igual:
las hojas de cada categoría, en la de Máquinas; las de cada tipo de periférico, en la de Periféricos; las asignaciones,
en el responsable o en los comentarios de su máquina. Sin Django: solo lee los ficheros.
"""
import json
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

from openpyxl import load_workbook

MIGRACION = '(migración)'
AQUI = ZoneInfo('Europe/Madrid')       # TIME_ZONE de config/settings.py
ESTADOS_QUE_DESAPARECEN = {'planificada': 'Planificada', 'preparacion': 'En preparación', 'almacen': 'En almacén',
                           'pausada': 'Pausada', 'retirandose': 'Retirándose'}
ESTADOS = {'activa': 'Activa', 'apagada': 'Apagada', 'averiada': 'Averiada', **ESTADOS_QUE_DESAPARECEN}
TIPOS_PERIFERICO = {'monitor': 'Monitor', 'camara': 'Cámara', 'microfono': 'Micrófono', 'otro': 'Otro'}
# la tabla de un campo personalizado, por su nombre (la hoja de antes la escribía por su app.Modelo)
TABLAS = {'perifericos.Periferico': 'Periféricos', 'maquinas.Maquina': 'Máquinas'}
HOJAS_PERIFERICOS = {'Monitores': 'Monitor', 'Cámaras': 'Cámara', 'Micrófonos': 'Micrófono',
                     'Otros periféricos': 'Otro'}
CREDENCIALES = 'tenía marcada la casilla «Credenciales admin OK»'
# lo que perifericos 0007 pasa a campos personalizados: (campo de antes, nombre del campo, tipo de dato, solo para el
# tipo Monitor), como CAMPOS en la migración
CAMPOS_PERIFERICO = (('pulgadas', 'Pulgadas', 'numero', True), ('resolucion', 'Resolución', 'texto', True),
                     ('conexiones', 'Conexiones', 'texto', False))
PERSONALIZADO = ' (personalizado)'
# las tablas que desaparecen (con su historial): sus filas se comprueban en asignaciones()
TABLAS_QUE_SE_VAN = {'personas_asignacion', 'personas_asignacionevent', 'personas_rolcontacto',
                     'personas_rolcontactoevent'}
# las que pueden tener filas nuevas: las de las tablas nuevas, los historiales (los cambios de la mano de
# «Migración»), los catálogos que se llenan con lo que había (sistemas operativos, tipos de periférico, campos
# personalizados de las pulgadas, la resolución y las conexiones, la categoría Móvil) y lo de Django
CON_FILAS_NUEVAS = {'auth_permission', 'django_content_type', 'pghistory_context', 'maquinas_categoriamaquina',
                    'nucleo_campopersonalizado'}


class Informe:
    def __init__(self):
        self.mal = []
        self.bien = defaultdict(int)

    def ok(self, que, cuantos=1):
        self.bien[que] += cuantos

    def falla(self, texto):
        self.mal.append(texto)


def clave(texto):
    """Sin mayúsculas, tildes, espacios repetidos ni a los lados."""
    texto = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode()
    return ' '.join(texto.casefold().split())


def nombres(nombre):
    """Los nombres que prueba perifericos 0007 para el campo, en su orden: el suyo, «Pulgadas (de antes)»..."""
    yield nombre
    yield f'{nombre} (de antes)'
    for n in range(2, 100):
        yield f'{nombre} (de antes {n})'


def numero(valor):
    if valor in (None, ''):
        return None
    try:
        return Decimal(str(valor).replace(',', '.'))
    except InvalidOperation:
        return None


def renombrado(antes, despues):
    """¿despues es antes, sin los espacios de los lados, o con « (n)» detrás (lo que repetía otro)?"""
    if despues == antes or despues == (antes or '').strip():
        return True
    m = re.match(r'^(.*) \(([0-9]+)\)$', despues or '')
    return bool(m) and m.group(1) == (antes or '').strip()


def en_mb(tipo, gb, mb):
    """La memoria o el disco que se queda (maquinas 0011): el del campo de su tipo y, si no lo tiene, el otro."""
    de_gb = gb * 1024 if gb not in (None, 0) else None
    if tipo == 'fisica':
        return de_gb if de_gb is not None else mb
    return mb if mb not in (None, 0) else (de_gb if de_gb is not None else mb)


# ------------------------------------------------------------------------------------------------------------ la base
class Base:
    def __init__(self, antes, despues, informe):
        self.a, self.d, self.inf = antes, despues, informe
        self.so = {int(k): f for k, f in despues['maquinas_sistemaoperativo']['filas'].items()}
        self.tipos = {int(k): f for k, f in despues['perifericos_tipoperiferico']['filas'].items()}
        self.maquinas_d = {int(k): f for k, f in despues['maquinas_maquina']['filas'].items()}
        self.usados = self.campos_usados(despues)
        self.contactos = {int(k): f for k, f in antes['personas_contacto']['filas'].items()}
        self.roles = {int(k): f for k, f in antes['personas_rolcontacto']['filas'].items()}
        self.asignaciones = list(antes['personas_asignacion']['filas'].values())

    def campos_usados(self, despues):
        """{nombre de la regla («Pulgadas»): el campo personalizado en el que la ha puesto perifericos 0007}. El que
        elige la migración: el primero de sus nombres (sin mirar mayúsculas) que, si ya existía, sirve (su tipo de
        dato, y para todos o para el tipo Monitor); si había un «Pulgadas» que no sirve, «Pulgadas (de antes)»."""
        campos = sorted((f for f in despues['nucleo_campopersonalizado']['filas'].values()
                         if f['tabla'] == 'perifericos.Periferico'), key=lambda f: int(f['id']))
        monitor = next((pk for pk, t in self.tipos.items() if clave(t['nombre']) == 'monitor'), None) or next(
            (pk for pk, t in self.tipos.items() if clave(t.get('nombre_plural')) == 'monitores'), None)
        usados = {}
        for _, nombre, tipo_dato, solo_monitor in CAMPOS_PERIFERICO:
            tipo = monitor if solo_monitor else None
            for n in nombres(nombre):
                ya = next((f for f in campos if f['nombre'].casefold() == n.casefold()), None)
                if ya is None:
                    break
                if ya['tipo'] == tipo_dato and ya['tipo_periferico_id'] in (None, tipo):
                    usados[nombre] = ya
                    break
        return usados

    # --- lo que convierte cada regla: (antes, después) de la fila -> None si cuadra, o lo que no cuadra
    def responsable_esperado(self, maquina_id):
        usuario = [a for a in self.asignaciones if a['maquina_id'] == maquina_id
                   and self.roles[a['rol_id']]['nombre'].strip().lower() == 'usuario']
        usuario.sort(key=lambda a: (a['creado'], a['id']))
        for prioridades in (('principal',), ('secundaria', 'terciaria', '')):
            elegida = next((a for a in usuario if (a['prioridad'] or '') in prioridades), None)
            if elegida:
                return elegida['contacto_id'], [a for a in usuario if a is not elegida]
        return None, usuario

    def nombre_so(self, texto, so_id):
        if not (texto or '').strip():
            return None if so_id is None else f'sin texto, pero con sistema {so_id}'
        so = self.so.get(so_id)
        if so is None:
            return f'el texto «{texto}» no tiene sistema operativo'
        textos = [so['nombre'], *(so.get('textos') or '').split('\n')]
        if clave(texto) in {clave(t) for t in textos if t} or texto.strip().startswith(so['nombre'].strip()):
            return None
        return f'el texto «{texto}» pasa a «{so["nombre"]}», que no es él'

    def maquina(self, a, d, evento=False):
        mal = []
        tipo = d['tipo']
        for gb, mb in (('ram_gb', 'memoria_mb'), ('disco_gb', 'disco_mb')):
            esperado = en_mb(tipo, a[gb], a[mb])
            if d[mb] != esperado:
                mal.append(f'{mb} {d[mb]} y no {esperado} (tenía {gb}={a[gb]}, {mb}={a[mb]})')
            elif not evento and a[gb] and a[mb] and a[gb] * 1024 != a[mb] and MIGRACION not in d['comentarios']:
                mal.append(f'{gb} y {mb} distintos sin la nota del otro')
        if numero(a['vcpus']) != numero(d['cpu']):
            mal.append(f'cpu {d["cpu"]} y no vcpus {a["vcpus"]}')
        if (problema := self.nombre_so(a['sistema_operativo'], d['sistema_operativo_id'])):
            mal.append(problema)
        if not evento:
            if a['estado'] in ESTADOS_QUE_DESAPARECEN:
                if d['estado'] != 'activa' or ESTADOS_QUE_DESAPARECEN[a['estado']] not in d['comentarios']:
                    mal.append(f'estado {a["estado"]} -> {d["estado"]} sin su nota')
            elif d['estado'] != a['estado']:
                mal.append(f'estado {a["estado"]} -> {d["estado"]}')
            for linea in (a['software'] or '').splitlines():
                if linea.strip() and linea.strip() not in d['comentarios']:
                    mal.append(f'el software «{linea.strip()}» no está en sus comentarios')
            if a['credenciales_ok'] != (CREDENCIALES in d['comentarios']):
                mal.append(f'credenciales_ok={a["credenciales_ok"]} y la nota no dice lo mismo')
            if not renombrado(a['nombre'], d['nombre']):
                mal.append(f'nombre «{a["nombre"]}» -> «{d["nombre"]}»')
            elif d['nombre'] != a['nombre'].strip() and a['nombre'].strip() not in d['comentarios']:
                mal.append(f'renombrada sin su nombre de antes en los comentarios: «{a["nombre"]}»')
            inv_a, inv_d = (a['num_inventario'] or '').strip(), d['num_inventario'] or ''
            if inv_d != inv_a and not (inv_d == '' and inv_a in d['comentarios']):
                mal.append(f'nº de inventario «{a["num_inventario"]}» -> «{inv_d}» sin su nota')
            if not d['comentarios'].startswith((a['comentarios'] or '').rstrip()):
                mal.append('los comentarios de antes no siguen delante')
            responsable, otras = self.responsable_esperado(a['id'])
            if d['responsable_id'] != responsable:
                mal.append(f'responsable {d["responsable_id"]} y no {responsable}')
            for o in otras:
                persona = self.contactos[o['contacto_id']]
                if (persona['login'] or persona['nombre']) not in d['comentarios']:
                    mal.append(f'la otra persona con el rol Usuario «{persona["login"]}» no está en sus comentarios')
            host = self.maquinas_d.get(d['host_id']) if d['host_id'] else None
            esperado = host['cluster_id'] if host and tipo == 'virtual' else a['cluster_id']
            if d['cluster_id'] != esperado:
                mal.append(f'clúster {d["cluster_id"]} y no {esperado}')
            elif host and tipo == 'virtual' and a['cluster_id'] not in (None, esperado) and \
                    MIGRACION not in d['comentarios']:
                mal.append('cambia de clúster sin su nota')
        else:
            maquina = self.maquinas_d.get(d['pgh_obj_id'])
            if maquina and d['responsable_id'] != maquina['responsable_id']:
                mal.append(f'foto con responsable {d["responsable_id"]} y no el de su máquina')
        return mal

    def periferico(self, a, d, evento=False):
        mal = []
        tipo = self.tipos.get(d['tipo_id'], {}).get('nombre')
        esperado = TIPOS_PERIFERICO.get(a['tipo'], 'Otro')
        if tipo != esperado:
            mal.append(f'tipo «{a["tipo"]}» -> «{tipo}»')
        if a['usuario_id'] != d['responsable_id']:
            mal.append(f'usuario {a["usuario_id"]} -> responsable {d["responsable_id"]}')
        extra = d['campos_extra'] or {}
        extra = json.loads(extra) if isinstance(extra, str) else extra
        for campo, nombre, _, _ in CAMPOS_PERIFERICO:
            valor = a[campo]
            if campo == 'conexiones':
                valor = ', '.join(dict.fromkeys(c.strip() for c in valor or [] if c.strip()))
            elif campo == 'pulgadas':
                valor = '' if valor is None else format(Decimal(valor).normalize(), 'f')
            if not valor:
                continue
            definicion = self.usados.get(nombre)
            guardado = extra.get(definicion['clave']) if definicion else None
            if str(guardado) != valor and valor not in (d['comentarios'] or ''):
                mal.append(f'{campo} «{valor}» no está ni en su campo ({guardado}) ni en los comentarios')
        if not evento:
            if a['tipo'] not in TIPOS_PERIFERICO and a['tipo'] not in d['comentarios']:
                mal.append(f'el tipo «{a["tipo"]}» no está en sus comentarios')
            inv_a, inv_d = (a['num_inventario'] or '').strip(), d['num_inventario'] or ''
            if inv_d != inv_a and not (inv_d == '' and inv_a in d['comentarios']):
                mal.append(f'nº de inventario «{a["num_inventario"]}» -> «{inv_d}» sin su nota')
            if (d['num_serie'] or '') != (a['num_serie'] or '').strip():
                mal.append(f'nº de serie «{a["num_serie"]}» -> «{d["num_serie"]}»')
            if not d['comentarios'].startswith((a['comentarios'] or '').rstrip()):
                mal.append('los comentarios de antes no siguen delante')
            if d['fecha_baja'] != self.fecha_baja(a):
                mal.append(f'fecha de baja {d["fecha_baja"]} y no {self.fecha_baja(a)}')
        return mal

    def fecha_baja(self, a):
        """La de un periférico retirado (perifericos 0006): el día (en la hora de aquí) del primer cambio de su última
        racha seguida en Retirado, según su historial; sin historial que lo diga, ninguna."""
        if a['estado'] != 'retirado':
            return None
        historial = self.a['perifericos_perifericoevent']['filas'].values()
        fotos = sorted((e for e in historial if e['pgh_obj_id'] == a['id']),
                       key=lambda e: (e['pgh_created_at'], e['pgh_id']))
        inicio = None
        for foto in fotos:
            if foto['estado'] == 'retirado':
                inicio = inicio or foto['pgh_created_at']
            else:
                inicio = None
        if inicio is None:
            return None
        return datetime.fromisoformat(inicio).astimezone(AQUI).date().isoformat()

    def catalogo(self, a, d, tabla):
        mal = []
        if not renombrado(a['nombre'], d['nombre']):
            mal.append(f'nombre «{a["nombre"]}» -> «{d["nombre"]}»')
        elif d['nombre'] != a['nombre'] and d['nombre'] != a['nombre'].strip() and \
                a['nombre'].strip() not in (d['comentarios'] or ''):
            mal.append(f'renombrado sin su nombre de antes en los comentarios: «{a["nombre"]}»')
        if not (d['comentarios'] or '').startswith((a['comentarios'] or '').rstrip()):
            mal.append('los comentarios de antes no siguen delante')
        if tabla == 'maquinas_categoriamaquina':
            if a['icono_propio'] and d['icono_propio'] != a['icono_propio']:
                mal.append(f'icono {a["icono_propio"]} -> {d["icono_propio"]}')
            if d['se_presta'] != (d['tipo'] == 'usuario'):
                mal.append(f'se presta {d["se_presta"]} siendo de tipo {d["tipo"]}')
        return mal

    def campo_personalizado(self, a, d, evento=False):
        if a['tipo_periferico'] in (None, ''):
            return [] if d['tipo_periferico_id'] is None else ['tipo de periférico sin tenerlo antes']
        tipo = self.tipos.get(d['tipo_periferico_id'], {}).get('nombre')
        esperado = TIPOS_PERIFERICO.get(a['tipo_periferico'], 'Otro')
        mal = [] if tipo == esperado else [f'tipo de periférico «{a["tipo_periferico"]}» -> «{tipo}»']
        if not evento and a['tipo_periferico'] not in TIPOS_PERIFERICO and \
                a['tipo_periferico'] not in (d['comentarios'] or ''):
            mal.append(f'«{a["tipo_periferico"]}» no está en sus comentarios')
        return mal

    # lo que convierte una regla: tabla -> (función, columnas que puede cambiar)
    def reglas(self):
        maquina = ('nombre', 'num_inventario', 'estado', 'comentarios', 'cluster_id', 'memoria_mb', 'disco_mb',
                   'modificado')
        catalogo = ('nombre', 'comentarios', 'modificado', 'icono_propio')
        return {
            'maquinas_maquina': (self.maquina, maquina),
            'maquinas_maquinaevent': (lambda a, d: self.maquina(a, d, evento=True), ('memoria_mb', 'disco_mb')),
            'perifericos_periferico': (self.periferico, ('num_inventario', 'num_serie', 'comentarios', 'campos_extra',
                                                         'modificado')),
            'perifericos_perifericoevent': (lambda a, d: self.periferico(a, d, evento=True),
                                            ('campos_extra', 'comentarios')),
            'maquinas_fabricante': (lambda a, d: self.catalogo(a, d, 'maquinas_fabricante'), catalogo),
            'maquinas_modelo': (lambda a, d: self.catalogo(a, d, 'maquinas_modelo'), catalogo),
            'maquinas_categoriamaquina': (lambda a, d: self.catalogo(a, d, 'maquinas_categoriamaquina'), catalogo),
            'nucleo_campopersonalizado': (self.campo_personalizado, ('comentarios', 'modificado')),
            'nucleo_campopersonalizadoevent': (lambda a, d: self.campo_personalizado(a, d, evento=True), ()),
        }

    def comprueba(self):
        reglas = self.reglas()
        for tabla in sorted(self.a):
            if tabla in TABLAS_QUE_SE_VAN:
                continue
            if tabla not in self.d:
                self.inf.falla(f'base: la tabla {tabla} ya no está')
                continue
            a, d = self.a[tabla], self.d[tabla]
            funcion, pueden = reglas.get(tabla, (None, ()))
            comunes = [c for c in a['columnas'] if c in d['columnas']]
            for k, fila in a['filas'].items():
                nueva = d['filas'].get(k)
                if nueva is None:
                    self.inf.falla(f'base: {tabla} {k} ya no está')
                    continue
                distintas = [c for c in comunes if fila[c] != nueva[c] and c not in pueden]
                if tabla == 'nucleo_nota' and distintas:
                    distintas = self.nota(fila, nueva, distintas)
                for c in distintas:
                    self.inf.falla(f'base: {tabla} {k}: {c} {fila[c]!r} -> {nueva[c]!r}')
                if funcion:
                    for problema in funcion(fila, nueva):
                        self.inf.falla(f'base: {tabla} {k} ({fila.get("nombre") or fila.get("num_inventario") or ""}):'
                                       f' {problema}')
                self.inf.ok('filas de la base que siguen' + (' (convertidas con su regla)' if funcion else ''))
            nuevas = set(d['filas']) - set(a['filas'])
            if nuevas and not (tabla in CON_FILAS_NUEVAS or tabla.endswith('event')):
                self.inf.falla(f'base: {tabla} tiene {len(nuevas)} filas nuevas')
        self.asignaciones_y_roles()

    def nota(self, a, d, distintas):
        """Una nota de una asignación pasa a su máquina, con «(De la asignación de «login» como «Rol»)» delante."""
        asignacion = next((x for x in self.asignaciones if x['id'] == a['id_objeto']), None)
        if asignacion is None or set(distintas) - {'tipo_objeto_id', 'id_objeto', 'texto'}:
            return distintas
        if d['id_objeto'] == asignacion['maquina_id'] and d['texto'].endswith(a['texto']) and \
                'De la asignación de' in d['texto']:
            self.inf.ok('notas de las asignaciones, en su máquina')
            return []
        return distintas

    def asignaciones_y_roles(self):
        """Cada asignación: la de rol Usuario, en el responsable de su máquina o en sus comentarios; los comentarios de
        las demás, en los de la máquina."""
        for asig in self.asignaciones:
            maquina = self.maquinas_d[asig['maquina_id']]
            rol = self.roles[asig['rol_id']]['nombre']
            persona = self.contactos[asig['contacto_id']]
            if rol.strip().lower() == 'usuario':
                if maquina['responsable_id'] != asig['contacto_id'] and \
                        (persona['login'] or persona['nombre']) not in maquina['comentarios']:
                    self.inf.falla(f'base: la asignación {asig["id"]} ({persona["login"]} como {rol}) no está en '
                                   f'«{maquina["nombre"]}»')
            if (asig['comentarios'] or '').strip() and asig['comentarios'].strip() not in maquina['comentarios']:
                self.inf.falla(f'base: los comentarios de la asignación {asig["id"]} no están en su máquina')
            self.inf.ok('asignaciones (en el responsable o en los comentarios de su máquina)')


# ---------------------------------------------------------------------------------------------------------- el Excel
def hojas(fichero):
    salida = {}
    for hoja in load_workbook(fichero, read_only=True).worksheets:
        filas = list(hoja.iter_rows(values_only=True))
        if not filas:
            continue
        cabeceras = [str(c) if c is not None else '' for c in filas[0]]
        salida[hoja.title] = {str(f[0]): dict(zip(cabeceras, f)) for f in filas[1:] if f and f[0] is not None}
    return salida


def texto(valor):
    if valor is None:
        return ''
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor).strip()


class Excel:
    def __init__(self, antes, despues, informe, usados=None):
        self.a, self.d, self.inf = antes, despues, informe
        # {«Pulgadas»: el nombre del campo personalizado en el que la ha puesto perifericos 0007} (Base.usados)
        self.usados = {nombre: campo['nombre'] for nombre, campo in (usados or {}).items()}
        self.categorias = {f['Categoría *'] for f in antes['Categorías de máquina'].values()}

    def compara(self, hoja, fila, nueva, columnas, especiales):
        """Las celdas de una fila de antes en la de después: {título de antes: título de ahora} (None, la misma)."""
        for titulo, valor in fila.items():
            if titulo in especiales:
                problema = especiales[titulo](valor, nueva, fila)
                if problema:
                    self.inf.falla(f'Excel: {hoja} {fila["ID"]}: {titulo}: {problema}')
                continue
            ahora = columnas.get(titulo, titulo)
            if ahora not in nueva:
                self.inf.falla(f'Excel: {hoja} {fila["ID"]}: la columna «{titulo}» no está en la hoja de ahora')
                continue
            if texto(valor) != texto(nueva[ahora]) and not renombrado(texto(valor), texto(nueva[ahora])):
                self.inf.falla(f'Excel: {hoja} {fila["ID"]}: {titulo}: {valor!r} -> {nueva[ahora]!r}')
        self.inf.ok('filas del Excel que siguen, celda a celda')

    @staticmethod
    def en_comentarios(valor, nueva, _):
        partes = [p.strip() for p in texto(valor).splitlines() if p.strip()]
        faltan = [p for p in partes if p not in texto(nueva.get('Comentarios'))]
        return f'«{", ".join(faltan)}» no está en los comentarios' if faltan else None

    @staticmethod
    def comentarios(valor, nueva, _):
        """Los de antes, delante. Sin las notas «(migración)» que ponía la exportación de antes al apañar lo que no
        podía distinguir (un nombre repetido, un nº de inventario de otro): la migración pone las suyas."""
        def sin_notas(t):
            return '\n\n'.join(p for p in texto(t).split('\n\n') if MIGRACION not in p).strip()
        antes, ahora = sin_notas(valor), texto(nueva.get('Comentarios'))
        if MIGRACION in texto(valor) and MIGRACION not in ahora:
            return 'la nota de antes no tiene una de la migración'
        return None if ahora.startswith(antes) else 'los de antes no siguen delante'

    def maquinas(self):
        especiales = {
            'Estado': lambda v, n, f: None if texto(n['Estado']) == (
                texto(v) if texto(v) in ('Activa', 'Apagada', 'Averiada') else 'Activa') else f'{v} -> {n["Estado"]}',
            'Usuario': lambda v, n, f: None if not texto(v) or texto(n['Responsable']) in texto(v).split(', ') or
            texto(v) in texto(n['Comentarios']) else f'«{v}» no es su responsable ({n["Responsable"]})',
            'RAM (GB)': lambda v, n, f: self.memoria(n, f, 'RAM (GB)', 'Memoria (MB)', 'Memoria (GB)'),
            'Memoria (MB)': lambda v, n, f: None,
            'Disco (GB)': lambda v, n, f: self.memoria(n, f, 'Disco (GB)', 'Disco (MB)', 'Disco (GB)'),
            'Disco (MB)': lambda v, n, f: None,
            'vCPU': lambda v, n, f: None if numero(v) == numero(n['CPU']) else f'{v} -> CPU {n["CPU"]}',
            'Sistema operativo': self.sistema, 'Versión (firmware)': self.sistema,
            'Software': self.en_comentarios,
            'Credenciales admin OK': lambda v, n, f: None if (texto(v) == 'Sí') == (
                CREDENCIALES in texto(n['Comentarios'])) else 'la nota no dice lo mismo',
            'MAC': lambda v, n, f: None if not texto(v) or texto(v).lower() in texto(n['MACs']).lower()
            else f'{v} no está en MACs',
            'IP': lambda v, n, f: None if texto(v) == texto(n['IP principal']) else f'{v} -> {n["IP principal"]}',
            'URL de la aplicación': lambda v, n, f: None if texto(v) in texto(n['Acceso']) else f'{v} no está',
            'URL de gestión': lambda v, n, f: None if texto(v) in texto(n['Acceso']) else f'{v} no está',
            'Nº de inventario': lambda v, n, f: None if texto(v) == texto(n['Nº de inventario']) or (
                not texto(n['Nº de inventario']) and texto(v) in texto(n['Comentarios'])) else
            f'{v} -> {n["Nº de inventario"]}',
            'Clúster': lambda v, n, f: None if texto(v) == texto(n['Clúster']) or (
                'virtual' in texto(n['Física o virtual']).lower() and texto(n['Alojada en'])) else
            f'{v} -> {n["Clúster"]}',
            'Comentarios': self.comentarios,
            'Ubicación': lambda v, n, f: None if texto(v) == texto(n['Ubicación']) or texto(
                n['Ubicación']).endswith(f' / {texto(v)}') else f'{v} -> {n["Ubicación"]}',
        }
        ahora = self.d['Máquinas']
        for hoja, filas in self.a.items():
            if hoja not in self.categorias and hoja != 'Máquinas sin categoría':
                continue
            for k, fila in filas.items():
                nueva = ahora.get(k)
                if nueva is None:
                    self.inf.falla(f'Excel: la máquina {k} de la hoja «{hoja}» no está en «Máquinas»')
                    continue
                categoria = '' if hoja == 'Máquinas sin categoría' else hoja
                if texto(nueva['Categoría']) != categoria and not renombrado(categoria, texto(nueva['Categoría'])):
                    self.inf.falla(f'Excel: máquina {k}: categoría «{nueva["Categoría"]}» y no «{categoria}»')
                self.compara(hoja, fila, nueva, {}, especiales)

    @staticmethod
    def memoria(nueva, fila, gb, mb, ahora):
        tipo = 'virtual' if 'virtual' in texto(fila['Física o virtual']).lower() else 'fisica'
        de_gb, de_mb = numero(fila.get(gb)), numero(fila.get(mb))
        esperado = en_mb(tipo, int(de_gb) if de_gb else None, int(de_mb) if de_mb is not None else None)
        valor = numero(nueva[ahora])
        if esperado is None and valor is None:
            return None
        if valor is None or esperado is None or abs(valor * 1024 - esperado) > 1:
            return f'{gb}={fila.get(gb)}, {mb}={fila.get(mb)} -> {ahora}={nueva[ahora]}'
        return None

    @staticmethod
    def sistema(valor, nueva, _):
        if not texto(valor):
            return None if not texto(nueva['Sistema operativo']) else f'vacío -> {nueva["Sistema operativo"]}'
        ahora = texto(nueva['Sistema operativo'])
        return None if clave(valor) == clave(ahora) or texto(valor).startswith(ahora) else f'{valor} -> {ahora}'

    def perifericos(self):
        especiales = {
            'Usuario': lambda v, n, f: None if texto(v) == texto(n['Responsable']) else f'{v} -> {n["Responsable"]}',
            'Nº de inventario': lambda v, n, f: None if texto(v) == texto(n['Nº de inventario']) or (
                not texto(n['Nº de inventario']) and texto(v) in texto(n['Comentarios'])) else
            f'{v} -> {n["Nº de inventario"]}',
            'Resolución': self.de_monitor(self.usados.get('Resolución', 'Resolución')),
            'Pulgadas': self.de_monitor(self.usados.get('Pulgadas', 'Pulgadas')),
            'Conexiones': self.conexiones(self.usados.get('Conexiones', 'Conexiones')),
            'Comentarios': self.comentarios,
            'Ubicación': lambda v, n, f: None if texto(v) == texto(n['Ubicación']) or texto(
                n['Ubicación']).endswith(f' / {texto(v)}') else f'{v} -> {n["Ubicación"]}',
        }
        ahora = self.d['Periféricos']
        for hoja, tipo in HOJAS_PERIFERICOS.items():
            for k, fila in self.a.get(hoja, {}).items():
                nueva = ahora.get(k)
                if nueva is None:
                    self.inf.falla(f'Excel: el periférico {k} de «{hoja}» no está en «Periféricos»')
                    continue
                if texto(nueva['Tipo *']) != tipo:
                    self.inf.falla(f'Excel: periférico {k}: tipo «{nueva["Tipo *"]}» y no «{tipo}»')
                self.compara(hoja, fila, nueva, self.personalizados(fila, nueva), {
                    **especiales, **self.reutilizados(fila, nueva)})

    def personalizados(self, fila, nueva):
        """{título de antes: título de ahora} de los campos personalizados que antes se llamaban como una columna de
        la hoja (Pulgadas, Resolución, Conexiones): antes, «Pulgadas (personalizado)»; ahora que esa columna es un
        campo personalizado, «Pulgadas»."""
        salida = {}
        for titulo in fila:
            base = titulo[:-len(PERSONALIZADO)] if titulo.endswith(PERSONALIZADO) else None
            if base and titulo not in nueva and base in nueva:
                salida[titulo] = base
        return salida

    def reutilizados(self, fila, nueva):
        """Los campos personalizados que ya había y en los que perifericos 0007 ha puesto lo de antes: vacíos antes,
        ahora pueden traer el valor de la columna de antes (que comprueba de_monitor); con algo, se queda."""
        salida = {}
        for nombre, ahora in self.usados.items():
            titulo = f'{nombre}{PERSONALIZADO}'
            if ahora == nombre and titulo in fila and titulo not in nueva:
                salida[titulo] = (lambda columna: lambda v, n, f: None if not texto(v) or texto(v) == texto(
                    n[columna]) else f'{v} -> {n[columna]!r}')(self.titulo(nueva, ahora))
        return salida

    @staticmethod
    def titulo(nueva, nombre):
        """La columna de ahora de un campo personalizado: su nombre, o con « (personalizado)» si choca con otra."""
        return nombre if nombre in nueva or f'{nombre}{PERSONALIZADO}' not in nueva else f'{nombre}{PERSONALIZADO}'

    def conexiones(self, nombre):
        def comprueba(valor, nueva, fila):
            columna = self.titulo(nueva, nombre)
            if columna not in nueva:
                return None if not texto(valor) else f'{valor} -> sin la columna «{nombre}»'
            antes = [c.strip() for c in texto(valor).split(',') if c.strip()]
            ahora = [c.strip() for c in texto(nueva[columna]).split(',') if c.strip()]
            if antes == ahora or set(antes) == set(ahora) or not antes:
                return None
            return None if texto(valor) in texto(nueva['Comentarios']) else f'{valor} -> {nueva[columna]!r}'
        return comprueba

    def de_monitor(self, nombre):
        def comprueba(valor, nueva, fila):
            if not texto(valor):
                return None
            columna = self.titulo(nueva, nombre)
            ahora = nueva.get(columna)
            if numero(valor) is not None and numero(valor) == numero(ahora):
                return None
            if texto(valor) == texto(ahora) or texto(valor) in texto(nueva['Comentarios']):
                return None
            return f'{valor} -> {ahora!r} (ni en los comentarios)'
        return comprueba

    def asignaciones(self):
        maquinas = {texto(f['Nombre *']): f for f in self.d['Máquinas'].values()}
        for k, fila in self.a.get('Asignaciones', {}).items():
            maquina = maquinas.get(texto(fila['Máquina *']))
            persona = texto(fila['Contacto *']).split(' · ')[0]
            if maquina is None:
                self.inf.falla(f'Excel: asignación {k}: la máquina «{fila["Máquina *"]}» no está')
                continue
            if texto(fila['Rol *']) == 'Usuario' and persona != texto(maquina['Responsable']) and \
                    persona not in texto(maquina['Comentarios']):
                self.inf.falla(f'Excel: asignación {k}: «{persona}» no es el responsable de «{fila["Máquina *"]}» '
                               'ni está en sus comentarios')
            if texto(fila['Comentarios']) and texto(fila['Comentarios']) not in texto(maquina['Comentarios']):
                self.inf.falla(f'Excel: asignación {k}: sus comentarios no están en su máquina')
            self.inf.ok('asignaciones del Excel (en el responsable o en los comentarios)')

    def demas(self):
        """Las hojas que siguen con su nombre: celda a celda (las columnas de antes; las nuevas, aparte)."""
        especiales = {'Comentarios': self.comentarios,
                      # la ubicación, por su ruta en su sede («CPD / Rack 1»)
                      'Ubicación': lambda v, n, f: None if texto(v) == texto(n['Ubicación']) or texto(
                          n['Ubicación']).endswith(f' / {texto(v)}') else f'{v} -> {n["Ubicación"]}'}
        cambian = {'Categorías de máquina': {'Icono': lambda v, n, f: None if not texto(v) or texto(v) == texto(
            n['Icono']) else f'{v} -> {n["Icono"]}'},
            'Campos personalizados': {
                # el tipo de periférico, del catálogo; la tabla, por su nombre
                'Solo para el tipo de periférico': lambda v, n, f: None if TIPOS_PERIFERICO.get(
                    texto(v), texto(v) or '') == texto(n['Solo para el tipo de periférico']) else
                f'{v} -> {n["Solo para el tipo de periférico"]}',
                'Tabla *': lambda v, n, f: None if texto(v) == texto(n['Tabla *']) or TABLAS.get(texto(v)) == texto(
                    n['Tabla *']) else f'{v} -> {n["Tabla *"]}'}}
        for hoja, filas in self.a.items():
            if hoja in self.categorias or hoja in ('Máquinas sin categoría', 'Asignaciones', 'Roles de contacto') or \
                    hoja in HOJAS_PERIFERICOS:
                continue
            if hoja not in self.d:
                self.inf.falla(f'Excel: la hoja «{hoja}» ya no está')
                continue
            for k, fila in filas.items():
                nueva = self.d[hoja].get(k)
                if nueva is None:
                    self.inf.falla(f'Excel: {hoja} {k} ya no está')
                    continue
                self.compara(hoja, fila, nueva, {}, {**especiales, **cambian.get(hoja, {})})

    def comprueba(self):
        self.maquinas()
        self.perifericos()
        self.asignaciones()
        self.demas()


def main(carpeta):
    carpeta = Path(carpeta)
    informe = Informe()
    with open(carpeta / 'antes.json', encoding='utf-8') as a, open(carpeta / 'despues.json', encoding='utf-8') as d:
        base = Base(json.load(a), json.load(d), informe)
    base.comprueba()
    Excel(hojas(carpeta / 'antes.xlsx'), hojas(carpeta / 'despues.xlsx'), informe, base.usados).comprueba()
    for que, n in sorted(informe.bien.items()):
        print(f'  {n:6d}  {que}')
    if informe.mal:
        print(f'\nNo cuadra ({len(informe.mal)}):')
        for linea in informe.mal:
            print(f'  - {linea}')
        return 1
    print('\nTodo cuadra: cada valor sigue o se ha convertido según su regla, en la base y en el Excel de inventario.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
