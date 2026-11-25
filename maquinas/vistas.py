from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import render
from django.urls import reverse

from escaner.fichas import avisos_de_maquina
from nucleo.vistas import ConAvisos, Editar, Ficha, Lista, Nuevo, PestanaLista

from . import virtualizacion as virt
from . import filtros, tablas
from .models import MAC, SECCIONES, CategoriaMaquina

TITULOS = {'fisica': 'Equipos físicos', 'virtual': 'Máquinas virtuales'}


class MaquinaLista(Lista):
    """Una sola tabla de máquinas, con las columnas que tienen sentido para físicas o virtuales."""
    def get_table_kwargs(self):
        tipo = self.request.GET.get('tipo')
        if tipo == 'fisica':
            return {'exclude': ('tipo', 'host', 'vcpus', 'memoria_mb', 'usuario_admin')}
        if tipo == 'virtual':
            return {'exclude': ('tipo', 'ubicacion', 'modelo')}
        return {'exclude': ('vcpus', 'memoria_mb', 'usuario_admin', 'modelo', 'sistema_operativo')}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        titulo = TITULOS.get(self.request.GET.get('tipo'), ctx['titulo'])
        nombre = self.request.GET.get('categoria_nombre')
        categoria = CategoriaMaquina.objects.filter(nombre__iexact=nombre).first() if nombre else None
        if categoria is not None:
            titulo = categoria.nombre + (f' ({titulo.lower()})' if self.request.GET.get('tipo') else '')
            # «Añadir» desde la lista de una categoría: la máquina nueva ya lleva su categoría
            if ctx.get('url_nuevo'):
                ctx['url_nuevo'] += ('&' if '?' in ctx['url_nuevo'] else '?') + urlencode({'categoria': categoria.pk})
        ctx['titulo'] = titulo
        return ctx


class ConSeccion(ConAvisos):
    """El alta y la edición de una máquina: la sección de las categorías que se ofrecen (MaquinaFormulario) sale de
    ?seccion=usuario|servidor|dispositivo o, en el alta, de la categoría con la que se abre (el «Añadir» de la lista de
    una categoría lleva ?categoria=<id>); ?todas=1, todas. Y al guardar, el aviso si el tipo no casa con la categoría."""

    def seccion(self):
        g = self.request.GET
        if g.get('todas'):
            return None
        if g.get('seccion') in SECCIONES:
            return g['seccion']
        if self.accion == 'add' and str(g.get('categoria', '')).isdigit():
            categoria = CategoriaMaquina.objects.filter(pk=g['categoria']).first()
            return categoria.tipo if categoria else None
        return None

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['seccion'] = self.seccion()
        if kwargs['seccion']:
            todas = self.request.GET.copy()
            todas.pop('seccion', None)
            todas['todas'] = '1'
            kwargs['url_todas'] = f'{self.request.path}?{todas.urlencode()}'
        return kwargs


class MaquinaNuevo(ConSeccion, Nuevo):
    pass


class MaquinaEditar(ConSeccion, Editar):
    pass


class ClusterFicha(Ficha):
    """La ficha del clúster con su diagrama: sus hosts y las virtuales de cada uno."""
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if self.request.user.has_perm('maquinas.view_maquina'):
            dg = virt.de_cluster(self.object)
            ctx.update({'virtualizacion': dg, 'leyenda': virt.leyenda(dg['maquinas']),
                        'hay_avisos': bool(dg['n_avisos'])})
        return ctx


@login_required
@permission_required('maquinas.view_maquina', raise_exception=True)
def virtualizacion(request):
    """Todos los clústeres con sus hosts y virtuales, los hosts sin clúster y las virtuales sin host ni clúster."""
    return render(request, 'maquinas/virtualizacion.html', {
        'titulo': 'Virtualización', 'menu_clave': 'maquinas.virtualizacion', **virt.todo(),
        'url_virtuales': reverse('maquinas:maquina_lista') + '?tipo=virtual',
        'puede_ver_clusteres': request.user.has_perm('maquinas.view_cluster'),
    })


class MaquinaFicha(Ficha):
    def get_context_data(self, **kwargs):
        from urllib.parse import quote

        from aplicaciones.models import sin_soporte_en
        from personas.models import ROL_USUARIO, RolContacto
        ctx = super().get_context_data(**kwargs)
        m = self.object
        volver = quote(m.get_absolute_url())
        asignaciones = list(m.asignaciones.select_related('contacto', 'rol').order_by('rol__nombre', 'contacto__nombre'))
        logins = {a.contacto.login for a in asignaciones}
        tipo = m.tipo_categoria
        rol_usuario = RolContacto.objects.filter(nombre=ROL_USUARIO).first()
        despliegues = list(m.despliegues.con_responde().select_related('aplicacion'))     # ¿Responde?
        ctx.update({
            # tarjetas "IPs" y "MACs"
            'ips': list(m.ips.select_related('vrf')),
            'macs': list(m.macs.all()),
            'url_nueva_ip': reverse('red:direccionip_nuevo') + f'?maquina={m.pk}&volver={volver}',
            'url_nueva_mac': reverse('maquinas:mac_nuevo') + f'?maquina={m.pk}&volver={volver}',
            'alojadas': list(m.alojadas.select_related('ip_principal', 'categoria')[:200]),
            'n_alojadas': m.alojadas.count(),
            # tarjeta "Usuario": la persona asignada y las cuentas de la máquina
            'tarjeta_usuario': bool(asignaciones or m.usuario_admin or tipo == 'usuario'),
            'asignaciones': asignaciones,
            'url_asignar': reverse('personas:asignacion_nuevo') + f'?maquina={m.pk}&volver={volver}'
                           + (f'&rol={rol_usuario.pk}' if rol_usuario else ''),
            'volver': volver,
            # tarjeta "Aplicaciones desplegadas aquí"
            'tarjeta_aplicaciones': bool(despliegues or tipo == 'servidor'),
            'despliegues': despliegues,
            'url_desplegar': reverse('aplicaciones:despliegue_nuevo') + f'?maquina={m.pk}&volver={volver}',
            # aviso del software instalado sin soporte, para quien ve el catálogo de software
            'sin_soporte': sin_soporte_en(m) if self.request.user.has_perm('aplicaciones.view_software') else [],
            # tarjeta "Accesos": cómo se entra a gestionarla (web, SSH, iDRAC...)
            'accesos': list(m.accesos.select_related('ip')),
            'url_nuevo_acceso': reverse('maquinas:acceso_nuevo') + f'?maquina={m.pk}&volver={volver}',
        })
        ctx.update(avisos_de_maquina(m, self.request.user))     # tarjeta "Avisos del escáner"
        # «Conectada a: switch, puerto», por dónde se ven sus MACs (conexiones/conectada.py)
        if self.request.user.has_perm('conexiones.view_macvista'):
            from conexiones.conectada import conectada_a
            ctx['conectada'] = conectada_a(m)
        return ctx


# las pestañas «IPs», «MACs» y «Puertos abiertos» de la máquina: su lista dentro de la ficha (nucleo.vistas.PestanaLista);
# /red/ips/?maquina=<id> y las demás siguen valiendo
class MaquinaIPs(PestanaLista):
    pestana = 'ips'
    filtro = 'maquina'

    @property
    def lista(self):
        from red.filtros import DireccionIPFiltro
        from red.models import DireccionIP
        from red.tablas import DireccionIPTabla
        return DireccionIP, DireccionIPTabla, DireccionIPFiltro


class MaquinaMACs(PestanaLista):
    pestana = 'macs'
    filtro = 'maquina'
    lista = (MAC, tablas.MACTabla, filtros.MACFiltro)


class MaquinaPuertos(PestanaLista):
    pestana = 'puertos'
    filtro = 'maquina'

    @property
    def lista(self):
        from red.filtros import PuertoAbiertoFiltro
        from red.models import PuertoAbierto
        from red.tablas import PuertoAbiertoTabla
        return PuertoAbierto, PuertoAbiertoTabla, PuertoAbiertoFiltro
