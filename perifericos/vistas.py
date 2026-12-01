import pghistory
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.http import Http404, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from nucleo.peticion import campos_personalizados, tipos_de_periferico
from nucleo.templatetags.inventario import campo
from nucleo.vistas import Ficha, Lista

from .filtros import PerifericoFiltro
from .formularios import PerifericoFormulario
from .models import Periferico, TipoPeriferico


def del_tipo(texto):
    """El tipo del catálogo que se llama así o tiene ese plural, sin tildes ni mayúsculas («monitor», «Cámaras»): el
    de las direcciones de antes del catálogo (?tipo=monitor). None si no hay ninguno."""
    texto = texto.strip()
    if not texto:
        return None
    return (TipoPeriferico.objects.filter(nombre__unaccent__iexact=texto).first()
            or TipoPeriferico.objects.filter(nombre_plural__unaccent__iexact=texto).first())


# los filtros que se llamaban de otra forma (el responsable era el usuario): los marcadores de antes siguen valiendo
FILTROS_DE_ANTES = {'usuario': 'responsable', 'sin_usuario': 'sin_responsable'}


class PerifericoLista(Lista):
    """Una sola tabla de periféricos; el título dice qué tipo se está viendo (el plural de su tipo del catálogo). Con
    un tipo elegido, las columnas de los campos personalizados de los demás tipos no salen. Lleva el botón «Marcar
    verificados» (lo que se ve, con sus filtros)."""
    template_name = 'perifericos/periferico_lista.html'

    def get(self, request, *args, **kwargs):
        # un marcador o un enlace de antes del catálogo (?tipo=monitor) lleva al tipo que se llama así, con los demás
        # filtros como estaban; si ya no hay ninguno, a la lista sin ese filtro. Y los de antes con su nombre de hoy
        tipo = request.GET.get('tipo', '')
        de_antes = [f for f in FILTROS_DE_ANTES if f in request.GET]
        if (tipo and not tipo.isdigit()) or de_antes:
            filtros = request.GET.copy()
            if tipo and not tipo.isdigit():
                encontrado = del_tipo(tipo)
                if encontrado is not None:
                    filtros['tipo'] = encontrado.pk
                else:
                    del filtros['tipo']
            for antes in de_antes:
                filtros.setlist(FILTROS_DE_ANTES[antes], filtros.pop(antes))
            return redirect(f'{request.path}?{filtros.urlencode()}' if filtros else request.path)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        tipo = self.request.GET.get('tipo', '')
        suyo = next((t for t in tipos_de_periferico() if str(t.pk) == tipo), None) if tipo.isdigit() else None
        if suyo is not None:
            ctx['titulo'] = suyo.plural()
        ctx['puede_verificar'] = self.request.user.has_perm('perifericos.change_periferico')
        ctx['filtros_actuales'] = sin_paginar(self.request.GET).urlencode()
        return ctx

    def get_table(self, **kwargs):
        tabla = super().get_table(**kwargs)
        tipo = self.request.GET.get('tipo', '')
        if tipo.isdigit():
            for c in campos_personalizados(Periferico._meta.label):
                if c.en_lista and c.tipo_periferico_id and c.tipo_periferico_id != int(tipo):
                    tabla.columns.hide(c.nombre_campo)
        return tabla


def sin_paginar(filtros):
    """Los filtros de una lista sin la página, el orden ni las filas por página (no cambian lo que se ve)."""
    filtros = filtros.copy()
    for quitar in ('page', 'sort', 'per_page'):
        filtros.pop(quitar, None)
    return filtros


class PerifericoFicha(Ficha):
    """La de siempre, con los datos en el orden del formulario (la fecha de baja, al final) y el botón «Verificado
    hoy»."""
    ORDEN = ('tipo', 'modelo', 'num_inventario', 'num_serie', 'estado', 'responsable', 'departamento', 'conectado_a',
             'ubicacion', 'proveedor', 'fecha_compra', 'fin_garantia', 'ultima_verificacion', 'fecha_baja')

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if 'campos' in ctx:
            posicion = {c: n for n, c in enumerate(self.ORDEN)}
            # los demás (etiquetas, campos personalizados) siguen detrás, como venían (sorted es estable)
            ctx['campos'] = sorted(ctx['campos'], key=lambda c: posicion.get(c.get('campo'), len(self.ORDEN)))
        ctx['puede_verificar'] = self.request.user.has_perm('perifericos.change_periferico')
        return ctx


@login_required
@permission_required('perifericos.view_periferico', raise_exception=True)
def ubicaciones_de_la_sede(request):
    """El desplegable «Ubicación» del formulario de un periférico con solo las de la sede elegida, por su ruta:
    lo pide htmx al cambiar la sede (?sede=), con lo que estaba elegido (?ubicacion=) y, al editar, el periférico
    (?periferico=, para que su ubicación de ahora se siga ofreciendo aunque esté retirada). Sin sede, todas, «Sede ·
    ruta»."""
    pk = request.GET.get('periferico', '')
    periferico = (Periferico.objects.filter(pk=pk).first() if pk.isdigit() else None) or Periferico()
    formulario = PerifericoFormulario(instance=periferico, initial={
        'sede': request.GET.get('sede') or None, 'ubicacion': request.GET.get('ubicacion') or None})
    return HttpResponse(campo(formulario['ubicacion']))


@require_POST
@login_required
@permission_required('perifericos.change_periferico', raise_exception=True)
def marcar_verificados(request):
    """«Marcar verificados»: la fecha de hoy en la Última verificación de todos los periféricos que se ven en la lista
    con sus filtros (en todas sus páginas; llegan en «filtros»), después de una confirmación que dice cuántos son; o
    de uno solo (?periferico=, el «Verificado hoy» de su ficha). Queda en el historial con el motivo «Marcar
    verificados»."""
    pk = request.POST.get('periferico', '')
    if pk:
        if not pk.isdigit():
            raise Http404('No existe ese periférico.')
        periferico = get_object_or_404(Periferico, pk=pk)
        consulta, volver, confirmado = Periferico.objects.filter(pk=periferico.pk), periferico.get_absolute_url(), True
    else:
        filtros = sin_paginar(QueryDict(request.POST.get('filtros', '')))
        filtro = PerifericoFiltro(filtros, queryset=Periferico.objects.all(), request=request)
        consulta = filtro.qs if filtro.is_valid() else Periferico.objects.none()
        lista = reverse('perifericos:periferico_lista')
        volver = f'{lista}?{filtros.urlencode()}' if filtros else lista
        confirmado = request.POST.get('confirmado') == 'si'
        if not confirmado:
            return render(request, 'perifericos/marcar_verificados.html', {
                'n': consulta.count(), 'filtros': filtros.urlencode(), 'volver': volver,
                'titulo': 'Marcar verificados', 'menu_clave': 'perifericos.periferico'})
    hoy, ahora = timezone.localdate(), timezone.now()
    with pghistory.context(motivo='Marcar verificados'):
        # de una vez (el historial apunta cada fila: lo hace la base de datos) y con su «modificado» al día
        n = Periferico.objects.filter(pk__in=consulta.values('pk')).update(ultima_verificacion=hoy, modificado=ahora)
    messages.success(request, f'{n} periférico{"s" if n != 1 else ""} verificado{"s" if n != 1 else ""} hoy.')
    return redirect(volver)
