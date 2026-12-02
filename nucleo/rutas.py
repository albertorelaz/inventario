from django.urls import path

from .vistas import Borrar, Editar, Exportar, ExportarHistorial, Ficha, Historial, Lista, Nuevo

# cada modelo con páginas -> su formulario de alta: de aquí salen las plantillas de importación automáticas
PAGINAS = {}
# y -> los filtros de su lista: lo que fija una lista filtrada al importar desde ella (sus INICIALES)
FILTROS = {}
# la tabla de cada lista, por su modelo (maquinas.maquina): lo que guarda «Columnas» (nucleo/columnas.py)
TABLAS = {}


def rutas(modelo, tabla, filtro, formulario, ficha=Ficha, lista=Lista, extra=(), nuevo=Nuevo, editar=Editar):
    """
    Las URLs de un modelo: lista, alta, ficha, edición, borrado e historial (con las descargas de su historial y de
    sus notas). Los nombres siguen el patrón '<modelo>_lista', '<modelo>' (ficha), '<modelo>_editar'... dentro del
    espacio de nombres del módulo.
    `extra` = pestañas propias de la ficha: [('ocupacion/', Vista, 'ocupacion')]. `nuevo` y `editar`: las vistas del
    alta y de la edición, si el formulario necesita algo más (el de una persona, quién lo usa).
    """
    nombre = modelo._meta.model_name
    PAGINAS[modelo] = formulario
    FILTROS[modelo] = filtro
    TABLAS[modelo._meta.label_lower] = tabla
    base = f'{modelo.URL}/' if modelo.URL else ''
    urls = [
        path(base, lista.as_view(model=modelo, table_class=tabla, filterset_class=filtro), name=f'{nombre}_lista'),
        path(f'{base}exportar/', Exportar.as_view(model=modelo, filterset_class=filtro), name=f'{nombre}_exportar'),
        path(f'{base}nuevo/', nuevo.as_view(model=modelo, form_class=formulario), name=f'{nombre}_nuevo'),
        path(f'{base}<int:pk>/', ficha.as_view(model=modelo), name=nombre),
        path(f'{base}<int:pk>/editar/', editar.as_view(model=modelo, form_class=formulario), name=f'{nombre}_editar'),
        path(f'{base}<int:pk>/borrar/', Borrar.as_view(model=modelo), name=f'{nombre}_borrar'),
        path(f'{base}<int:pk>/historial/', Historial.as_view(model=modelo), name=f'{nombre}_historial'),
        path(f'{base}<int:pk>/historial/exportar/', ExportarHistorial.as_view(model=modelo),
             name=f'{nombre}_historial_exportar'),
        path(f'{base}<int:pk>/notas/exportar/', ExportarHistorial.as_view(model=modelo, que='notas'),
             name=f'{nombre}_notas_exportar'),
    ]
    for sufijo, vista, sub in extra:
        urls.append(path(f'{base}<int:pk>/{sufijo}', vista.as_view(model=modelo), name=f'{nombre}_{sub}'))
    return urls
