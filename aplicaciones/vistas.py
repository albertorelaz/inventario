from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Prefetch
from django.shortcuts import render

from nucleo.vistas import Ficha, Lista

from . import grafo


class AplicacionFicha(Ficha):
    """La ficha de la aplicación con su diagrama: lo que necesita, lo que la necesita y dónde está desplegada."""

    def precarga(self):
        from .models import Despliegue
        # tarjeta "Dónde está desplegada": la IP principal de cada máquina, el software sobre el que corre y si
        # responde su puerto, todo en la misma consulta
        return (Prefetch('despliegues', Despliegue.objects.con_responde().select_related('maquina__ip_principal',
                                                                                        'sobre')),
                'certificados')

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['grafo'] = grafo.de_aplicacion(self.object)
        # el aviso «srv-web01:443 no responde», solo con No
        ctx['no_responden'] = [d for d in self.object.despliegues.all() if d.no_responde()]
        if self.pestana == 'general' and self.request.user.has_perm('certificados.view_certificado'):
            # sus certificados: los de «Lo usan» y el de su URL, aunque nadie lo haya marcado, que avisa si
            # caduca pronto (en azul si se renueva solo) o si ya caducó
            de_la_url = self.object.certificado_de_su_url()
            suyos = list(self.object.certificados.all())
            ctx['certificado_url'] = de_la_url
            ctx['certificados'] = sorted(suyos + ([de_la_url] if de_la_url and de_la_url not in suyos else []),
                                         key=lambda c: (c.retirado, c.caducidad, c.nombre_comun))
        return ctx


class DespliegueLista(Lista):
    """La lista de despliegues, con su «¿Responde?» calculado en la misma consulta (se puede ordenar por él)."""

    def get_queryset(self):
        return super().get_queryset().con_responde()


class SoftwareFicha(Ficha):
    """La ficha del software con las máquinas donde está instalado («¿dónde tenemos Tomcat 8?»): las primeras
    INSTALACIONES_EN_LA_FICHA por su nombre, cuántas son y el enlace a todas (un paquete de la lectura SNMP puede estar
    en cientos de servidores). Solo a quien ve el software instalado y las máquinas, como en sus listas: a los demás
    (un grupo hecho a mano que solo ve el catálogo), la tarjeta no sale."""
    INSTALACIONES_EN_LA_FICHA = 20

    def precarga(self):
        return ('etiquetas',)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        u = self.request.user
        ctx['ve_instalaciones'] = (u.has_perm('aplicaciones.view_softwareinstalado')
                                   and u.has_perm('maquinas.view_maquina'))
        if not ctx['ve_instalaciones']:
            ctx.update(instalaciones=[], n_instalaciones=0)
            return ctx
        instalaciones = self.object.instalaciones
        ctx['instalaciones'] = list(instalaciones.select_related('maquina')
                                    .order_by('maquina__nombre')[:self.INSTALACIONES_EN_LA_FICHA])
        ctx['n_instalaciones'] = instalaciones.count()
        return ctx


@login_required
@permission_required('aplicaciones.view_aplicacion', raise_exception=True)
def mapa(request):
    """Todas las aplicaciones con sus dependencias en un solo dibujo, y las que no dependen de nada, aparte."""
    return render(request, 'aplicaciones/mapa.html',
                  {'titulo': 'Mapa de dependencias', 'menu_clave': 'aplicaciones.mapa', **grafo.mapa()})
