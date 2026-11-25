from django.urls import path

from nucleo.rutas import rutas

from . import filtros, formularios, tablas, vistas
from .models import MAC, Acceso, CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo

app_name = 'maquinas'

urlpatterns = [
    *rutas(MAC, tablas.MACTabla, filtros.MACFiltro, formularios.MACFormulario),
    *rutas(Acceso, tablas.AccesoTabla, filtros.AccesoFiltro, formularios.AccesoFormulario),
    *rutas(Cluster, tablas.ClusterTabla, filtros.ClusterFiltro, formularios.ClusterFormulario,
           ficha=vistas.ClusterFicha),
    path('virtualizacion/', vistas.virtualizacion, name='virtualizacion'),
    *rutas(CategoriaMaquina, tablas.CategoriaMaquinaTabla, filtros.CategoriaMaquinaFiltro,
           formularios.CategoriaMaquinaFormulario),
    *rutas(Fabricante, tablas.FabricanteTabla, filtros.FabricanteFiltro, formularios.FabricanteFormulario),
    *rutas(Modelo, tablas.ModeloTabla, filtros.ModeloFiltro, formularios.ModeloFormulario),
    # las máquinas van en la raíz (/maquinas/, /maquinas/12/)
    *rutas(Maquina, tablas.MaquinaTabla, filtros.MaquinaFiltro, formularios.MaquinaFormulario,
           ficha=vistas.MaquinaFicha, lista=vistas.MaquinaLista, nuevo=vistas.MaquinaNuevo,
           editar=vistas.MaquinaEditar,
           extra=[('ips/', vistas.MaquinaIPs, 'ips'), ('macs/', vistas.MaquinaMACs, 'macs'),
                  ('puertos/', vistas.MaquinaPuertos, 'puertos')]),
]
