"""
Orden en que se revisan e importan las hojas de un Excel de varias hojas (reglas.orden()): por capas, de lo que no
depende de nada a lo que nombra todo lo demás, para que cada fila encuentre en una hoja anterior del mismo fichero lo
que nombra:

  categorías de máquina y tipos de periférico → campos personalizados (nombran categorías y tipos) → los demás
  catálogos (fabricantes, modelos, sistemas operativos, etiquetas, proveedores, tipos de ubicación, roles, VRF: sus
  columnas de campos personalizados ya se conocen) → sedes → ubicaciones → grupos de personas → personas →
  clústeres → segmentos → máquinas (las de la sección de servidores, con los hipervisores, delante) → periféricos →
  rangos de IPs → direcciones IP → aplicaciones → licencias → certificados → software → despliegues → asignaciones
  de licencias → software instalado → puertos abiertos (nombran IPs y aplicaciones) → MACs → accesos → puertos →
  tabla de MACs de switch → enlaces → resultado de escaneo.

Los segmentos van delante de las máquinas: una IP sin máscara de la hoja de una máquina toma la de su segmento al
crearse (red.DireccionIP.clean), y el segmento puede venir en el mismo fichero; un segmento no nombra ninguna máquina.

Cada capa lleva las claves de sus plantillas (también las de tablas que aún no tienen plantilla,
DE_MAS_ADELANTE: una clave que no existe no cuenta) o un app.Modelo (todas las plantillas de esa tabla, en el orden
del menú: las de máquinas, una por categoría, con las de la sección de servidores delante). Una plantilla que no está
en ninguna capa (una tabla nueva) va al principio si su tabla no apunta a la de ninguna otra plantilla y, si apunta,
al final. Un enlace opcional a una persona o a un grupo (un responsable) no mueve ninguna hoja: lo que nombra algo
que crea una hoja de después (el responsable de una sede que es una persona de la hoja de personas) es, en la página
de importar, un error de su fila; importa_global (y sobrescribir) lo pone al acabar todas las hojas
(automaticas.ReglaFormulario.al_acabar), así que lo exportado vuelve entero.

En la importación global en la web, lo de antes de las máquinas (la primera parte, partes()) se guarda hoja a hoja
al revisarla, y desde las máquinas se revisa todo antes de guardar (proceso.Analisis._revisa_global).
"""
from django.apps import apps

CAPAS = (
    # lo que nombran los campos personalizados (uno solo para una categoría de máquina o, cuando tenga plantilla,
    # para un tipo de periférico), delante de ellos
    ('Categorías y tipos', ('categorias-de-maquina', 'tipos-de-periferico')),
    ('Campos personalizados', ('campos-personalizados',)),
    # los demás catálogos, detrás de los campos personalizados (así sus columnas ya se conocen al leerlos); las
    # etiquetas, delante de lo que las lleva (los proveedores)
    ('Catálogos', ('fabricantes', 'modelos-de-equipo', 'modelos', 'sistemas-operativos', 'etiquetas', 'proveedores',
                   'tipos-de-ubicacion', 'roles', 'roles-de-contacto', 'vrf')),
    ('Sedes', ('sedes',)),
    ('Ubicaciones', ('ubicaciones',)),
    ('Grupos de personas', ('grupos-de-personas',)),
    ('Personas', ('personas',)),
    ('Clústeres', ('clusteres',)),
    ('Segmentos', ('segmentos',)),
    ('Máquinas', ('maquinas.Maquina',)),
    ('Periféricos', ('perifericos.Periferico',)),
    ('Rangos de IPs', ('rangos-de-ips',)),
    ('Direcciones IP', ('direcciones-ip',)),
    ('Aplicaciones', ('aplicaciones',)),
    ('Licencias', ('licencias',)),
    ('Certificados', ('certificados',)),
    ('Software', ('software',)),
    ('Despliegues', ('despliegues',)),
    ('Asignaciones de licencias', ('asignaciones-de-licencias',)),
    ('Software instalado', ('software-instalado',)),
    ('Puertos abiertos', ('puertos-abiertos',)),
    ('MACs', ('macs',)),
    ('Accesos', ('accesos',)),
    ('Puertos', ('puertos',)),
    ('Tabla de MACs de switch', ('tabla-de-macs',)),
    ('Enlaces', ('enlaces',)),
    ('Resultado de escaneo', ('resultado-de-escaneo',)),
)

# las claves de CAPAS de las plantillas que aún no existen: las de tablas sin plantilla todavía (los tipos de
# periférico, los modelos, los sistemas operativos y los roles del catálogo). Las demás tienen que ser de una
# plantilla (lo mira tests_global.OrdenDeLasHojas): una que se renombra se cambia aquí
DE_MAS_ADELANTE = {'tipos-de-periferico', 'modelos', 'sistemas-operativos', 'roles'}

# en la importación global en la web (proceso.Analisis._revisa_global), las hojas de las capas de antes de esta (y
# las de fuera de las capas que van delante) se guardan una a una nada más revisarlas: son lo que nombran las demás,
# y así cada una encuentra en el inventario lo que crean las anteriores. Desde esta, se revisan todas antes de guardar
# nada: una tabla con varias hojas (las máquinas, una por categoría; los periféricos) va entera aquí, para que lo que
# crea una hoja lo complete otra
SEGUNDA_PARTE = 'Máquinas'
# hasta esta hoja, lo que dice qué hojas y qué columnas tiene el fichero (las categorías de máquina, cada una con su
# hoja, y los campos personalizados, cada uno con su columna): después de guardarla, el fichero se vuelve a leer
DEFINE_LAS_HOJAS = 'campos-personalizados'


def definen_las_hojas():
    """Las claves de las plantillas de las capas hasta la de DEFINE_LAS_HOJAS (incluida): lo que se guarda antes de
    volver a leer el fichero (proceso.primera_pasada y Analisis._revisa_global)."""
    salida = []
    for _, entradas in CAPAS:
        salida += entradas
        if DEFINE_LAS_HOJAS in entradas:
            return salida
    return salida


def antes_de_los_campos():
    """Las de definen_las_hojas() de delante de los campos personalizados (las categorías de máquina): sus columnas
    de un campo personalizado que crea el mismo fichero aún no se conocen al leerlas la primera vez. Se apartan (no
    bloquean la hoja) y la hoja se vuelve a leer después de los campos personalizados (proceso.junta)."""
    return [c for c in definen_las_hojas() if c != DEFINE_LAS_HOJAS]

# un enlace opcional a ellas (el responsable de una sede, de una aplicación...) no mueve ninguna hoja
PERSONAS_Y_GRUPOS = {'personas.Contacto', 'personas.Persona', 'personas.GrupoContactos', 'personas.Grupo'}


def _servidores_delante(plantillas):
    """Las de máquinas: las de la sección de servidores (con los hipervisores) delante, como en el menú las demás."""
    from maquinas.models import SECCIONES
    return sorted(plantillas, key=lambda p: p.modelo == 'maquinas.Maquina' and p.seccion != SECCIONES['servidor'])


def _apunta(modelo, destinos):
    """Las tablas de destinos (app.Modelo) a las que apunta la tabla modelo, sin ella misma ni los enlaces opcionales a
    una persona o a un grupo."""
    salida = set()
    for f in apps.get_model(modelo)._meta.get_fields():
        destino = getattr(f, 'related_model', None)
        if not (f.concrete and destino and (f.many_to_one or f.many_to_many or f.one_to_one)):
            continue
        etiqueta = destino._meta.label
        if etiqueta == modelo or etiqueta not in destinos:
            continue
        if etiqueta in PERSONAS_Y_GRUPOS and (f.many_to_many or f.null):
            continue
        salida.add(etiqueta)
    return salida


def _topologico(plantillas):
    """Lo que apunta a otra de la lista, detrás de ella (si hay un ciclo, en el orden en que vienen)."""
    pendientes, salida = list(plantillas), []
    modelos = {p.modelo for p in plantillas}
    apunta = {p.modelo: _apunta(p.modelo, modelos) for p in plantillas}
    while pendientes:
        quedan = {p.modelo for p in pendientes}
        p = next((p for p in pendientes if not apunta[p.modelo] & quedan - {p.modelo}), pendientes[0])
        pendientes.remove(p)
        salida.append(p)
    return salida


def partes(lista):
    """(primera, segunda): las plantillas de lista (plantillas.todas(), en el orden del menú) en el orden en que se
    importan sus hojas, partidas donde empieza la capa SEGUNDA_PARTE. Delante de las de CAPAS (capa a capa), las que
    no están en ninguna y no apuntan a la tabla de otra plantilla; detrás, las demás que no están en ninguna."""
    por_clave = {p.clave: p for p in lista}
    puestas, primera, segunda = set(), [], []
    en = primera
    for nombre, entradas in CAPAS:
        if nombre == SEGUNDA_PARTE:
            en = segunda
        for entrada in entradas:
            if '.' in entrada:          # app.Modelo: todas las de esa tabla
                de_aqui = _servidores_delante([p for p in lista if p.modelo == entrada])
            else:
                de_aqui = [por_clave[entrada]] if entrada in por_clave else []
            for p in de_aqui:
                if p.clave not in puestas:
                    puestas.add(p.clave)
                    en.append(p)
    resto = [p for p in lista if p.clave not in puestas]
    modelos = {p.modelo for p in lista}
    delante = [p for p in resto if not _apunta(p.modelo, modelos)]
    detras = [p for p in resto if p not in delante]
    return [*_topologico(delante), *primera], [*segunda, *_topologico(detras)]


def ordena(lista):
    """Las plantillas de lista en el orden en que se importan sus hojas (las dos partes de partes(), seguidas)."""
    primera, segunda = partes(lista)
    return [*primera, *segunda]


def capa(clave):
    """El nombre de la capa de una plantilla (por su clave), o '' si no está en ninguna."""
    from .plantillas import por_clave
    p = por_clave(clave)
    for nombre, entradas in CAPAS:
        if clave in entradas or (p is not None and p.modelo in entradas):
            return nombre
    return ''


def por_capas(plantillas):
    """[(capa, [plantillas])]: las plantillas (ya en el orden de ordena()), juntas las seguidas de la misma capa (las
    que no están en ninguna, con la capa vacía). Lo enseñan la página de importar y el Léeme de la plantilla global."""
    salida = []
    for p in plantillas:
        nombre = capa(p.clave)
        if not salida or salida[-1][0] != nombre:
            salida.append((nombre, []))
        salida[-1][1].append(p)
    return salida
