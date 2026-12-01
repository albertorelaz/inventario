from django.urls import path

from nucleo.rutas import rutas

from . import filtros, formularios, tablas, vistas
from .models import MAC, Acceso, CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo, SistemaOperativo

app_name = 'maquinas'

urlpatterns = [
    *rutas(MAC, tablas.MACTabla, filtros.MACFiltro, formularios.MACFormulario),
    *rutas(Acceso, tablas.AccesoTabla, filtros.AccesoFiltro, formularios.AccesoFormulario),
    # el desplegable IP del formulario de un acceso, con las de la máquina elegida (lo pide htmx al cambiarla)
    path('accesos/ips/', vistas.ips_del_acceso, name='acceso_ips'),
    *rutas(Cluster, tablas.ClusterTabla, filtros.ClusterFiltro, formularios.ClusterFormulario,
           ficha=vistas.ClusterFicha),
    path('virtualizacion/', vistas.virtualizacion, name='virtualizacion'),
    *rutas(CategoriaMaquina, tablas.CategoriaMaquinaTabla, filtros.CategoriaMaquinaFiltro,
           formularios.CategoriaMaquinaFormulario),
    # el «Se presta» del formulario de una categoría, con la de su tipo (lo pide htmx al cambiarlo)
    path('categorias/se-presta/', vistas.se_presta, name='categoriamaquina_se_presta'),
    *rutas(Fabricante, tablas.FabricanteTabla, filtros.FabricanteFiltro, formularios.FabricanteFormulario),
    *rutas(Modelo, tablas.ModeloTabla, filtros.ModeloFiltro, formularios.ModeloFormulario),
    *rutas(SistemaOperativo, tablas.SistemaOperativoTabla, filtros.SistemaOperativoFiltro,
           formularios.SistemaOperativoFormulario),
    # el desplegable Categoría del formulario de una máquina, con las del tipo elegido (lo pide htmx al cambiarlo)
    path('categorias-del-tipo/', vistas.categorias_del_tipo, name='maquina_categorias'),
    # las máquinas van en la raíz (/maquinas/, /maquinas/12/)
    *rutas(Maquina, tablas.MaquinaTabla, filtros.MaquinaFiltro, formularios.MaquinaFormulario,
           ficha=vistas.MaquinaFicha, lista=vistas.MaquinaLista, nuevo=vistas.MaquinaNuevo,
           editar=vistas.MaquinaEditar,
           extra=[('ips/', vistas.MaquinaIPs, 'ips'), ('macs/', vistas.MaquinaMACs, 'macs'),
                  ('puertos/', vistas.MaquinaPuertos, 'puertos')]),
]
