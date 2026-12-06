"""
El Excel de las plantillas (con openpyxl):
- una hoja por plantilla: cabeceras (las obligatorias en azul oscuro y con *), una ayuda en cada cabecera y en cada
  celda, listas desplegables y el formato de cada celda: fecha, número o texto (en las de texto, Excel no convierte
  lo que se escribe: 004512 no pierde los ceros, un nº de serie largo no pierde cifras y una MAC no se vuelve número);
- la hoja «Léeme», con las instrucciones y todas las columnas de cada hoja; en la plantilla global (todas las hojas,
  en el orden en que se importan), también la importación global: todo o nada, el orden de las hojas por capas y lo
  que el propio fichero crea para las hojas de después (categorías de máquina y campos personalizados);
- la hoja oculta «Listas», con los valores de las listas desplegables: los fijos (estados, tipos...) y los que hay
  en el inventario (ubicaciones, clústeres, fabricantes...), así que la plantilla siempre está al día.
Los valores del inventario se escriben siempre como texto: un nombre que empiece por "=" no se convierte en fórmula.
"""
import io
from collections import Counter

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from nucleo.descargas import para_excel

FILAS = 1000                    # filas preparadas (listas desplegables, formato de celda)
NUMEROS = ('Número', 'Número entero', 'Número con decimales', 'Número con un decimal')
OBLIGATORIA = '206BC4'          # cabecera de columna obligatoria (azul de Tabler)
OPCIONAL = 'DCE7F7'             # cabecera de columna opcional
TEXTO_OSCURO = '1E293B'
COLORES = {'Máquinas usuarios': '206BC4', 'Servidores': 'AE3EC9', 'Almacenamiento': '0CA678', 'Comunicaciones': 'F76707',
           'Seguridad': 'D63939', 'Impresoras': '667382', 'Periféricos': '17A2B8', 'Personas': '2FB344',
           'Aplicaciones': '4263EB', 'Licencias': 'F59F00', 'Certificados': '74B816', 'IPs': '1E293B'}


def ubicaciones():
    """Las ubicaciones para la lista de la columna Ubicación (máquinas y periféricos), por su ruta («Edificio B /
    Planta 1»); si la misma ruta está en otra sede (sin mirar mayúsculas ni tildes), con la suya delante («Sede central
    · Edificio B / Planta 1»): como las busca ubicaciones.rutas. Sin las retiradas ni las de una sede retirada: la
    plantilla es para lo nuevo (como el formulario)."""
    from ubicaciones.models import Ubicacion

    from .valores import clave
    todas = list(Ubicacion.objects.filter(~Ubicacion.RETIRADOS).select_related('sede').order_by('sede__nombre', 'ruta',
                                                                                                'nombre'))
    repetidas = {r for r, veces in Counter(clave(str(u)) for u in todas).items() if veces > 1}
    return [u.texto_completo() if clave(str(u)) in repetidas else str(u) for u in todas]


def listas(plantillas=()):
    """Valores de cada lista desplegable: las fijas y las de las plantillas automáticas (opciones de un campo u
    objetos de una tabla)."""
    from aplicaciones.models import Criticidad, EstadoAplicacion
    from certificados.models import Certificado, Renovacion, TipoCertificado
    from licencias.models import Licencia, TipoLicencia
    from maquinas.models import Cluster, EstadoMaquina, Fabricante, Maquina
    from perifericos.models import EstadoPeriferico
    from personas.models import GrupoContactos
    from red.models import VRF, EstadoIP

    from nucleo.ajustes import usa_vrf

    from .automaticas import MAX_LISTA, valores_de_lista
    from .exportar import como_se_escribe_licencia
    from .valores import clave
    # cada lista automática, una vez aunque la lleven muchas plantillas (la de un campo personalizado, todas las de
    # su tabla); solo las de las columnas que lleva el fichero (sin «Usa VRF», ninguna de VRF)
    automaticas = dict.fromkeys(c.lista for p in plantillas for c in p.en_fichero if ':' in c.lista)
    vrf = usa_vrf()
    licencia = como_se_escribe_licencia()
    return {
        # como las escribe la exportación: «Producto · contrato» si hay otras del mismo producto
        'licencia': list(dict.fromkeys(licencia(l) for l in Licencia.objects.all()[:MAX_LISTA])),
        # los productos, una vez (el contrato va en su columna: las asignaciones)
        'producto_licencia': list({clave(p): p for p in Licencia.objects.values_list('producto', flat=True)
                                   .order_by('producto')[:MAX_LISTA]}.values()),
        # «Sustituye a», como lo escribe la exportación
        'certificado': [c.nombre_y_caducidad for c in Certificado.objects.order_by('nombre_comun', '-caducidad')
                        .only('nombre_comun', 'caducidad')[:MAX_LISTA]],
        'si_no': ['Sí', 'No'],
        'tipo_maquina': ['Física', 'Virtual'],
        'estado_maquina': list(EstadoMaquina.labels),
        'estado_periferico': list(EstadoPeriferico.labels),
        'estado_aplicacion': list(EstadoAplicacion.labels),
        'criticidad': list(Criticidad.labels),
        'tipo_licencia': list(TipoLicencia.labels),
        'tipo_certificado': list(TipoCertificado.labels),
        'renovacion': list(Renovacion.labels),
        # "Conflicto de IP" lo pone y lo quita el escáner
        'estado_ip': [e.label for e in EstadoIP if e != EstadoIP.CONFLICTO],
        'ubicacion': ubicaciones(),
        'cluster': list(Cluster.objects.values_list('nombre', flat=True)),
        # donde se puede alojar una virtual: las físicas sin retirar de una categoría de tipo Servidor
        'host': list(Maquina.objects.filter(tipo='fisica', categoria__tipo='servidor').exclude(Maquina.RETIRADOS)
                     .values_list('nombre', flat=True)),
        'fabricante': list(Fabricante.objects.values_list('nombre', flat=True)),
        # los grupos de personas, por su ruta («Informática / Sistemas»)
        'departamento': [str(g) for g in GrupoContactos.objects.only('nombre', 'ruta')],
        **({'vrf': list(VRF.objects.values_list('nombre', flat=True))} if vrf else {}),
        **{lista: valores_de_lista(lista) for lista in automaticas},
    }


def _texto(celda, valor):
    """Escribe siempre texto (sin esto, openpyxl guarda como fórmula lo que empieza por "="), sin lo que no cabe en un
    Excel (nucleo.descargas.para_excel: con ello, openpyxl no escribiría la celda)."""
    celda.value = para_excel(str(valor))
    celda.data_type = 's'
    return celda


def _corta(texto, largo):
    return texto if len(texto) <= largo else texto[:largo - 1] + '…'


def _explicacion(c):
    partes = [c.ayuda.strip()] if c.ayuda.strip() else []
    partes.append(f'Formato: {c.formato}.')
    if c.ejemplo:
        partes.append(f'Ejemplo: {c.ejemplo}')
    if c.obligatoria:
        partes.append('Obligatoria.')
    return partes


def _escribe_listas(hoja, valores):
    """Una columna por lista. Devuelve {lista: rango} (sin las listas vacías, que no llevan desplegable)."""
    rangos = {}
    for n, (nombre, lista) in enumerate(sorted(valores.items()), start=1):
        letra = get_column_letter(n)
        _texto(hoja.cell(1, n), nombre).font = Font(bold=True)
        for fila, valor in enumerate(lista, start=2):
            _texto(hoja.cell(fila, n), valor)
        if lista:
            rangos[nombre] = f'Listas!${letra}$2:${letra}${len(lista) + 1}'
    hoja.sheet_state = 'hidden'
    return rangos


def _validacion(c, rangos):
    """Lista desplegable (si la columna tiene) y el mensaje de ayuda que sale al pinchar en la celda."""
    if c.lista in rangos:
        dv = DataValidation(type='list', formula1=rangos[c.lista], allow_blank=True, showErrorMessage=True)
        if c.abierta:
            dv.errorStyle, dv.errorTitle, dv.error = 'warning', 'No está en la lista', 'Si sigues, se creará al importar.'
        else:
            dv.errorStyle, dv.errorTitle, dv.error = 'stop', 'Valor no válido', 'Elige uno de la lista.'
    else:
        dv = DataValidation(allow_blank=True)      # cualquier valor: solo el mensaje de ayuda
    dv.showInputMessage = True
    dv.promptTitle = _corta(c.titulo, 32)
    dv.prompt = _corta(' '.join(_explicacion(c)), 255)
    return dv


def _hoja(hoja, p, rangos):
    columnas = p.en_fichero
    for n, c in enumerate(columnas, start=1):
        letra = get_column_letter(n)
        celda = _texto(hoja.cell(1, n), c.titulo + (' *' if c.obligatoria else ''))
        celda.font = Font(bold=True, color='FFFFFF' if c.obligatoria else TEXTO_OSCURO)
        celda.fill = PatternFill('solid', fgColor=OBLIGATORIA if c.obligatoria else OPCIONAL)
        celda.alignment = Alignment(wrap_text=True, vertical='center')
        celda.comment = Comment('\n'.join(_explicacion(c)), 'Inventario', width=320, height=150)
        hoja.column_dimensions[letra].width = c.ancho
        dv = _validacion(c, rangos)
        hoja.add_data_validation(dv)
        dv.add(f'{letra}2:{letra}{FILAS + 1}')
        if c.formato.startswith('Fecha'):
            for fila in range(2, FILAS + 2):
                hoja.cell(fila, n).number_format = 'DD/MM/YYYY'
        elif c.formato not in NUMEROS:
            # texto: en toda la columna (Excel lo aplica a lo que se escriba en ella), sin dar formato a cada celda
            hoja.column_dimensions[letra].number_format = '@'
    hoja.row_dimensions[1].height = 32
    hoja.freeze_panes = 'A2'
    hoja.auto_filter.ref = f'A1:{get_column_letter(len(columnas))}1'
    hoja.sheet_properties.tabColor = COLORES.get(p.seccion, TEXTO_OSCURO)


INSTRUCCIONES = (
    'Rellena una fila por cada cosa (una máquina, un monitor, una licencia...) en su hoja (las máquinas, todas en la '
    'hoja «Máquinas», con su categoría en una columna). '
    'Las hojas que no uses se pueden dejar vacías o borrar.',
    'Las columnas con * (cabecera azul oscuro) son obligatorias; las demás se pueden dejar vacías.',
    'Las columnas con lista desplegable solo admiten esos valores, salvo Fabricante (y Proveedor): si escribes otro, '
    'se avisa y se crea al importar. «Alojada en» tiene que ser una máquina física que ya esté en el inventario o en '
    'otra hoja del mismo fichero.',
    'Al pinchar en una celda (o al pasar el ratón por la cabecera) sale qué va en ella, el formato y un ejemplo.',
    'Súbelo en Administración → Importar CSV o Excel. Antes de guardar nada, la aplicación enseña qué filas son nuevas, '
    'cuáles ya están en el inventario, cuáles cambian y cuáles tienen errores, y por qué.',
    'Al subirlo eliges el modo. «Solo altas» (sin marcar la casilla): solo se añade lo nuevo y lo que ya está no se '
    'toca. «Altas y cambios»: además, lo que ya está se cambia con lo que diga cada celda, y la revisión enseña cada '
    'cambio («Campo: antes → después») antes de importar.',
)
REGLAS = (
    'No cambies el nombre de las hojas: así sabe la aplicación qué es cada fila. El orden de las columnas da igual, '
    'y también las mayúsculas y las tildes de las cabeceras.',
    'Una cabecera que no es de la plantilla no se lee y su hoja no se importa hasta que la marques «Ignorar» en la '
    'revisión (o la corrijas). El nombre del campo de una columna (por ejemplo, memoria_mb) se lee como su título.',
    'La columna ID la pone la exportación: con ella se reconoce cada fila aunque cambie lo demás (así se renombra en '
    '«Altas y cambios»). En lo nuevo, déjala vacía; no la copies a otra fila, a otra hoja ni a otra instalación.',
    'Fechas: dd/mm/aaaa. Sí / No: vacía es No. Listas de nombres o de logins: separados por comas. Números con '
    'decimales: en una celda de número, como los escriba Excel; en texto, con el separador decimal de Ajustes (la '
    'coma, si no se ha cambiado: 1.250,50).',
    'Las personas, por su login, su nº de empleado o código o su correo; las que no tienen login, también por su '
    'nombre.',
    'Los grupos de personas (departamentos), por su ruta («Informática / Sistemas») o solo por su nombre, que no se '
    'repite. Para cambiar uno de sitio, cambia su «Dentro de» en lo exportado (con su ID) e impórtalo en «Altas y '
    'cambios».',
    'Las máquinas, por su nombre, entre las que no están retiradas; una retirada que se llama como otra en uso, '
    '«Nombre (retirada)», que es como sale al exportar.',
    'Importar no borra filas del inventario, salvo «Sobrescribir» (solo un administrador, con el Excel entero, una '
    'copia cifrada de antes y una confirmación escrita). En «Solo altas», lo que ya existe no se cambia: solo se añade '
    'lo nuevo. Cada alta y cada cambio quedan en el registro de cambios con tu usuario y el nombre del fichero.',
    'En «Altas y cambios», una celda vacía deja el dato como está, también en las columnas obligatorias. Para vaciar '
    'un dato, escribe (borrar); en una columna obligatoria, (borrar) es un error. Lo que identifica la fila (el '
    'nombre, el nº de serie...) escrito con otras mayúsculas se guarda como viene.',
    'Si a una hoja le falta una columna obligatoria, solo dan error sus filas nuevas: las que ya están se pueden '
    'cambiar sin ella (en «Altas y cambios»).',
    'Listas de nombres (etiquetas...): en «Altas y cambios», la celda es la lista entera y (borrar) los quita todos. '
    'La MAC de una máquina solo añade: se suma a las que ya tiene y nunca quita ninguna.',
    'Lo que crea una hoja de este fichero, una fila de una hoja de después que sea lo mismo lo completa (también en '
    '«Solo altas»): pone lo que aquella dejó vacío. Si dice otra cosa, es un error.',
    'Desde el botón Importar de una lista filtrada (las MACs de una máquina), lo que fija la lista va en todas las '
    'filas de su hoja, también en las que ya están; una celda que diga otra cosa es un error.',
    'Nunca pongas contraseñas ni claves: solo dónde están guardadas.',
)
# la plantilla global (todas las hojas): la importación global, todo o nada; las hojas, por capas (orden.py)
GLOBAL = (
    'Un Excel con más de una hoja de plantilla (como este, aunque alguna esté vacía) es una importación global y es '
    'todo o nada: se revisan todas las hojas juntas y, si alguna fila tiene errores, no se importa nada hasta que lo '
    'corrijas; al importar, si algo falla al guardarse, se deshace todo. Un CSV o un Excel de una sola hoja no: sus '
    'filas con errores no se importan y las demás sí.',
    'Las hojas se importan en el orden de este libro (abajo, «Orden de las hojas»): el de las dependencias, de lo que '
    'no nombra nada a lo que nombra lo demás. Da igual el orden de las pestañas del fichero que subas: la aplicación '
    'las ordena sola.',
    'Una fila puede nombrar lo que crea una hoja anterior del mismo fichero (la sede de una ubicación nueva, el '
    'departamento de una persona nueva, el hipervisor de una máquina virtual). Lo que crea una hoja de después no se '
    'encuentra: es un error de su fila.',
    'Salvo el responsable de una sede, de una ubicación o de un grupo de personas: puede ser una persona de la hoja '
    '«Personas» del mismo fichero, que va detrás. Se pone al acabar de importar (también con importa_global). En un '
    'CSV o en un Excel de una sola hoja, la persona tiene que estar ya en el inventario.',
    'Las categorías de máquina y los campos personalizados que crea el propio fichero valen en las hojas de después: '
    'para una categoría nueva, añade una hoja con su nombre y las columnas de las de su tipo; para un campo '
    'personalizado nuevo, una columna con su nombre en la hoja de su tabla.',
    'Si el fichero trae VRFs (filas en la hoja «VRF») y «Usa VRF» está sin marcar en Ajustes, la revisión lo avisa y '
    'lee sus columnas como si estuviera marcado y, al importar, se marca.',
    'Si la instalación ya tiene datos, en la revisión se elige qué hacer con lo que ya está: «Fusionar» (añade lo '
    'nuevo y cambia lo que ya está con los valores del Excel, como «Altas y cambios»; lo que no viene en el Excel no '
    'se toca) o «Sobrescribir» (solo un administrador: borra todo el inventario y lo carga del Excel en un solo paso, '
    'con una copia cifrada de antes y una confirmación escrita; se quedan las cuentas, los Ajustes y el historial).',
)


def _leeme(hoja, plantillas):
    anchos = {'A': 28, 'B': 12, 'C': 26, 'D': 72, 'E': 30}
    for letra, ancho in anchos.items():
        hoja.column_dimensions[letra].width = ancho
    arriba = Alignment(wrap_text=True, vertical='top')
    fila = 1
    _texto(hoja.cell(fila, 1), 'Plantillas para cargar datos en el inventario').font = Font(bold=True, size=16)
    fila += 2
    apartados = [('Cómo se usan', INSTRUCCIONES), ('Reglas', REGLAS)]
    if len(plantillas) > 1:
        from .orden import por_capas
        apartados += [('Importación global: todo o nada', GLOBAL),
                      ('Orden de las hojas', [f'{capa or "Otras"}: ' + ', '.join(p.hoja for p in ps)
                                              for capa, ps in por_capas(plantillas)])]
    for titulo, lineas in apartados:
        _texto(hoja.cell(fila, 1), titulo).font = Font(bold=True, size=12)
        fila += 1
        for n, linea in enumerate(lineas, start=1):
            numerada = titulo in ('Cómo se usan', 'Orden de las hojas')
            _texto(hoja.cell(fila, 1), f'{n}.' if numerada else '•').alignment = Alignment(horizontal='right')
            celda = _texto(hoja.cell(fila, 2), linea)
            hoja.merge_cells(start_row=fila, start_column=2, end_row=fila, end_column=5)
            celda.alignment = arriba
            hoja.row_dimensions[fila].height = 30
            fila += 1
        fila += 1

    for p in plantillas:
        celda = _texto(hoja.cell(fila, 1), f'Hoja «{p.hoja}» · {p.seccion}')
        celda.font = Font(bold=True, size=12, color=COLORES.get(p.seccion, TEXTO_OSCURO))
        fila += 1
        texto = p.descripcion + (f' Se pone sola: {p.pone_sola}.' if p.pone_sola else '')
        _texto(hoja.cell(fila, 1), texto).alignment = Alignment(wrap_text=False)
        fila += 1
        for n, cabecera in enumerate(('Columna', 'Obligatoria', 'Formato', 'Qué es', 'Ejemplo'), start=1):
            celda = _texto(hoja.cell(fila, n), cabecera)
            celda.font = Font(bold=True, color=TEXTO_OSCURO)
            celda.fill = PatternFill('solid', fgColor=OPCIONAL)
        fila += 1
        for c in p.en_fichero:
            for n, valor in enumerate((c.titulo, 'Sí' if c.obligatoria else '', c.formato, c.ayuda, c.ejemplo), start=1):
                _texto(hoja.cell(fila, n), valor).alignment = arriba
            if c.obligatoria:
                hoja.cell(fila, 1).font = Font(bold=True)
            fila += 1
        fila += 1


def libro(plantillas):
    """El Excel (bytes) con esas plantillas: Léeme, una hoja por plantilla y la hoja oculta de listas."""
    wb = Workbook()
    wb.properties.title = 'Plantillas para cargar datos en el inventario'
    wb.properties.creator = 'Inventario'
    leeme = wb.active
    leeme.title = 'Léeme'
    rangos = _escribe_listas(wb.create_sheet('Listas'), listas(plantillas))
    for p in plantillas:
        _hoja(wb.create_sheet(p.hoja), p, rangos)
    _leeme(leeme, plantillas)
    wb.move_sheet('Listas', offset=len(wb.sheetnames) - 1 - wb.sheetnames.index('Listas'))   # la última
    # con una sola plantilla, se abre por su hoja; con todas, por las instrucciones. Solo una pestaña marcada:
    # si se quedaran dos, Excel las abriría agrupadas y lo que se escribe en una iría también a la otra.
    wb.active = 1 if len(plantillas) == 1 else 0
    for hoja in wb.worksheets:
        hoja.sheet_view.tabSelected = hoja is wb.active
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()


def nombre_fichero(plantillas, extension='xlsx'):
    return f'plantilla_{plantillas[0].clave}.{extension}' if len(plantillas) == 1 else f'plantillas_inventario.{extension}'


def csv(p):
    """La plantilla en CSV: solo la fila de cabeceras (las obligatorias con *), separada por «;» y en UTF-8 con BOM,
    como la abre y la guarda Excel en español. Las explicaciones de cada columna están en la plantilla Excel."""
    import csv as modulo_csv

    from .exportar import sin_formula        # el título de un campo personalizado es su nombre: sin fórmulas
    salida = io.StringIO(newline='')
    modulo_csv.writer(salida, delimiter=';', lineterminator='\r\n').writerow(
        [sin_formula(c.titulo + (' *' if c.obligatoria else '')) for c in p.en_fichero])
    return ('\ufeff' + salida.getvalue()).encode('utf-8')


def _valor(celda, valor):
    """Una celda de la fila original: fechas y números tal cual; el texto, siempre como texto."""
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        celda.value = valor
    elif hasattr(valor, 'strftime'):
        celda.value = valor
        celda.number_format = 'DD/MM/YYYY'
    elif valor is not None:
        _texto(celda, valor)


def errores(analisis):
    """Excel con las filas que no se pueden importar, tal cual estaban y con una columna «Errores» que dice por qué:
    se corrigen y se vuelve a subir (la columna «Errores» no se lee)."""
    wb = Workbook()
    wb.remove(wb.active)
    for h in analisis.hojas:
        malas = [f for f in h.filas if f.estado == 'error']
        if not malas:
            continue
        hoja = wb.create_sheet(h.titulo)
        cabeceras = list(h.hoja.cabeceras) + ['Errores']
        for n, cabecera in enumerate(cabeceras, start=1):
            celda = _texto(hoja.cell(1, n), cabecera)
            celda.font = Font(bold=True, color='FFFFFF' if cabecera == 'Errores' else TEXTO_OSCURO)
            celda.fill = PatternFill('solid', fgColor='D63939' if cabecera == 'Errores' else OPCIONAL)
            hoja.column_dimensions[get_column_letter(n)].width = 60 if cabecera == 'Errores' else 18
        for fila, f in enumerate(malas, start=2):
            for n, valor in enumerate(f.valores[:len(cabeceras) - 1], start=1):
                _valor(hoja.cell(fila, n), valor)
            celda = _texto(hoja.cell(fila, len(cabeceras)), ' · '.join(f.errores))
            celda.alignment = Alignment(wrap_text=True, vertical='top')
        hoja.freeze_panes = 'A2'
    if not wb.worksheets:
        _texto(wb.create_sheet('Sin errores').cell(1, 1), 'No hay filas con errores.')
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()
