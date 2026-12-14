"""
Ajustes → Exportar a Nagios → «Elegir qué va a Nagios»: la ventana, con tres pestañas.

- Equipos: las máquinas que no están retiradas, con filtros y de 50 en 50; cada una con su casilla y un enlace a sus
  puertos. Las que no pueden ir salen en gris, con el porqué. «Quitar todas las de este filtro» y «Poner todas las de
  este filtro» van en el servidor (con miles de máquinas también), después de una confirmación que dice cuántas son.
- Los puertos de una máquina, en su página (los que irían a Nagios, cada uno con su casilla, de 200 en 200, y los
  quitados que el escáner ya no ve, para volver a ponerlos).
- Comprobaciones: los puertos, SNMP, la caducidad de los certificados y las URL de las aplicaciones (los campos
  nagios_* de Ajustes).
- Webs y certificados: la URL de cada aplicación y cada certificado de servidor, uno a uno.

Lo que se elige se guarda (solo lo quitado: eleccion.py) y vale para todas las descargas. Todo cambio va por POST con
el token CSRF y con los PERMISOS de la exportación; cada id que llega se comprueba (lo que no es un número, un 400; lo
que ya no se puede elegir, no se toca). Cada vez que se guarda, una línea en el registro de la aplicación (logger
«nucleo.auditoria»): quién, desde qué IP y cuántos, sin nombres. Ningún formulario manda más de unos 400 campos (los
de una página), lejos del tope de Django (DATA_UPLOAD_MAX_NUMBER_FIELDS, 1000): por eso los puertos van en la página
de cada máquina y no en la lista. Las cuentas («La próxima descarga» y la página de Nagios) cuentan lo mismo que el
LEEME.txt: lo quitado que, si no, iría.
"""
import logging
import re
from collections import defaultdict

import django_filters as df
import pghistory
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.db.models.functions import Lower
from django.http import HttpResponseBadRequest, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from aplicaciones.models import Aplicacion
from certificados.models import Certificado
from maquinas.filtros import MaquinaFiltro
from maquinas.models import EstadoMaquina, Maquina
from nucleo.acceso import ip_cliente
from nucleo.models import (Ajustes, CertificadoFueraDeNagios, MaquinaFueraDeNagios, PuertoFueraDeNagios,
                           UrlFueraDeNagios)

from . import PERMISOS
from .eleccion import COMPROBACIONES, PUEDEN_IR, clave_de_puerto, por_que_no, puertos_de, url_visible
from .inventario import clase_de, url_que_va
from .tablas import PUERTOS_TCP, PUERTOS_UDP

registro = logging.getLogger('nucleo.auditoria')
TITULO = 'Elegir qué va a Nagios'
MOTIVO = 'Elegir qué va a Nagios'
PESTANAS = (('equipos', 'Equipos'), ('comprobaciones', 'Comprobaciones'), ('webs', 'Webs y certificados'))
POR_PAGINA = 50
# los puertos de una máquina, en su página: dos campos por puerto, unos 400 como mucho
POR_PAGINA_PUERTOS = 200
# un id tal y como llega del formulario: solo cifras, como mucho 9 (como nucleo.filtros.un_id)
RE_ID = re.compile(r'[0-9]{1,9}')
# un puerto de la máquina de la página: «protocolo/número»
RE_PUERTO = re.compile(r'(tcp|udp)/([0-9]{1,5})')


class Invalido(Exception):
    """Ha llegado algo que no es un id (o un puerto) bien escrito: la página no lo manda así."""


def _ids(datos, nombre):
    valores = datos.getlist(nombre)
    if any(not RE_ID.fullmatch(v) for v in valores):
        raise Invalido(nombre)
    return {int(v) for v in valores}


def _puertos(datos, nombre):
    salida = set()
    for v in datos.getlist(nombre):
        partes = RE_PUERTO.fullmatch(v)
        if not partes or not 1 <= int(partes[2]) <= 65535:
            raise Invalido(nombre)
        salida.add((partes[1], int(partes[2])))
    return salida


def _apunta(request, donde, **cuantos):
    """La línea del registro de la aplicación: quién, desde dónde y cuántos (sin nombres)."""
    detalle = ' '.join(f'{k}={v}' for k, v in cuantos.items())
    registro.info('Elegir qué va a Nagios (%s): usuario=%r ip=%s %s', donde, request.user.get_username(),
                  ip_cliente(request), detalle)


def _fuera():
    return Exists(MaquinaFueraDeNagios.objects.filter(maquina=OuterRef('pk')))


def _van():
    """Las máquinas que van: las que pueden ir y no están quitadas."""
    return Maquina.objects.filter(PUEDEN_IR).exclude(pk__in=MaquinaFueraDeNagios.objects.values('maquina'))


def maquinas():
    """Las de la pestaña Equipos: las que no están retiradas (las retiradas no van nunca ni se enseñan), con «fuera»
    (quitada en la ventana) y «puede» (puede ir: PUEDEN_IR)."""
    return (Maquina.objects.exclude(Maquina.RETIRADOS)
            .annotate(fuera=_fuera(), puede=Q(PUEDEN_IR))
            .select_related('categoria', 'ip_principal'))


# el filtro «A Nagios» de la pestaña Equipos
VA = (('si', 'Van'), ('no', 'Quitadas'), ('nunca', 'No pueden ir'))
# los estados que salen (las retiradas no)
ESTADOS = [(v, t) for v, t in EstadoMaquina.choices if v != EstadoMaquina.RETIRADA]
# los filtros de la lista de máquinas que se quedan en la pestaña (y «A Nagios»)
FILTROS = ('q', 'va', 'tipo_categoria', 'categoria', 'sede', 'criticidad', 'estado')


class EleccionFiltro(MaquinaFiltro):
    """Los de la lista de máquinas que sirven aquí (Buscar, como en ella: también por IP y MAC) y «A Nagios»."""
    va = df.ChoiceFilter(label='A Nagios', choices=VA, empty_label='Todas', method='filtra_va')
    estado = df.ChoiceFilter(label='Estado', choices=ESTADOS, empty_label='Todos')

    class Meta:
        model = Maquina
        fields = list(FILTROS)

    def _modelos_y_sistemas(self):
        # aquí no hay Fabricante, Modelo ni Sistema operativo: solo FILTROS (los demás de la lista, fuera)
        for nombre in list(self.filters):
            if nombre not in FILTROS:
                del self.filters[nombre]

    def filtra_va(self, queryset, nombre, valores):
        condiciones = {'si': Q(PUEDEN_IR) & Q(fuera=False), 'no': Q(PUEDEN_IR) & Q(fuera=True), 'nunca': ~Q(PUEDEN_IR)}
        condicion = Q()
        for v in valores:
            condicion |= condiciones[v]
        return queryset.filter(condicion)


def _sin_pagina(datos):
    """Los filtros de la pestaña Equipos que están puestos (sin la página, la pestaña ni los vacíos)."""
    filtros = QueryDict(mutable=True)
    for nombre in FILTROS:
        puestos = [v for v in datos.getlist(nombre) if v]
        if puestos:
            filtros.setlist(nombre, puestos)
    return filtros


def _paginas(request, consulta, parametro, por_pagina=POR_PAGINA):
    pagina = Paginator(consulta, por_pagina).get_page(request.GET.get(parametro))
    otros = request.GET.copy()
    otros.pop(parametro, None)
    return pagina, otros.urlencode()


def _de_quitadas():
    """¿Es un certificado de máquinas quitadas? (instalado en alguna quitada y en ninguna que va): no va, como ellas."""
    en = Certificado.maquinas.through.objects.filter(certificado=OuterRef('pk'))
    quitadas = MaquinaFueraDeNagios.objects.filter(maquina__in=Maquina.objects.filter(PUEDEN_IR)).values('maquina')
    return Q(Exists(en.filter(maquina__in=quitadas))) & ~Q(Exists(en.filter(maquina__in=_van())))


def _puertos_quitados():
    """Cuántos puertos quitados irían: de las máquinas que van y que se siguen viendo (puertos_de; el DNS, uno). Los
    de las máquinas quitadas y los que el escáner ya no ve no cuentan (la exportación tampoco los cuenta)."""
    filas = list(PuertoFueraDeNagios.objects.filter(maquina__in=_van()).values_list('maquina_id', 'protocolo', 'puerto'))
    if not filas:
        return 0
    maquinas = Maquina.objects.filter(pk__in={pk for pk, _, _ in filas}).select_related('categoria', 'ip_principal')
    vistos = {(pk, p['protocolo'], p['puerto'])
              for pk, lista in puertos_de(maquinas, lambda m: clase_de(m, ())).items() for p in lista}
    return len({(pk, *clave_de_puerto(protocolo, puerto)) for pk, protocolo, puerto in filas} & vistos)


def cuentas():
    """Lo que va y lo que no, de cada cosa, como lo cuenta el LEEME.txt (lo quitado que, si no, iría): las máquinas
    (van, quitadas y que no pueden ir), los puertos quitados, las URL que se vigilan (http o https: las demás no van
    nunca) y los certificados de servidor (sin los de máquinas quitadas, que no van con ellas). Unas pocas consultas,
    con miles de cada cosa."""
    m = Maquina.objects.exclude(Maquina.RETIRADOS).annotate(fuera=_fuera()).aggregate(
        van=Count('pk', filter=Q(PUEDEN_IR) & Q(fuera=False)), quitadas=Count('pk', filter=Q(PUEDEN_IR) & Q(fuera=True)),
        nunca=Count('pk', filter=~Q(PUEDEN_IR)))
    u = {'van': 0, 'quitadas': 0}
    for url, fuera in (Aplicacion.objects.exclude(estado='retirada').exclude(url='')
                       .annotate(fuera=Exists(UrlFueraDeNagios.objects.filter(aplicacion=OuterRef('pk'))))
                       .order_by().values_list('url', 'fuera')):
        if url_que_va(url):
            u['quitadas' if fuera else 'van'] += 1
    c = (Certificado.objects.filter(retirado=False, tipo='servidor')
         .annotate(fuera=Exists(CertificadoFueraDeNagios.objects.filter(certificado=OuterRef('pk'))),
                   de_quitadas=_de_quitadas())
         .aggregate(van=Count('pk', filter=Q(fuera=False, de_quitadas=False)),
                    quitadas=Count('pk', filter=Q(fuera=True, de_quitadas=False))))
    return {'maquinas': m, 'urls': u, 'certificados': c, 'puertos': _puertos_quitados()}


def _comprobaciones(ajustes):
    return [{'campo': campo, 'texto': texto, 'va': getattr(ajustes, campo),
             'ayuda': Ajustes._meta.get_field(campo).help_text} for campo, texto in COMPROBACIONES]


def _equipos(request, contexto):
    filtro = EleccionFiltro(request.GET, queryset=maquinas(), request=request)
    consulta = (filtro.qs if filtro.is_valid() else Maquina.objects.none()).order_by(Lower('nombre'), 'pk')
    pagina, otros = _paginas(request, consulta, 'page')
    filas = list(pagina.object_list)
    pueden = [m for m in filas if m.puede]
    puertos = puertos_de(pueden, lambda m: clase_de(m, ()))
    sin = defaultdict(set)
    for pk, protocolo, puerto in (PuertoFueraDeNagios.objects.filter(maquina__in=[m.pk for m in pueden])
                                  .values_list('maquina_id', 'protocolo', 'puerto')):
        sin[pk].add(clave_de_puerto(protocolo, puerto))
    for m in filas:
        m.porque = '' if m.puede else por_que_no(m)
        # sus puertos, en su página: aquí, cuántos van y cuántos no (y los quitados que ya no se ven)
        vistos = {(p['protocolo'], p['puerto']) for p in puertos.get(m.pk, [])}
        m.puertos = len(vistos)
        m.puertos_fuera = len(vistos & sin[m.pk])
        m.ya_no_se_ven = len(sin[m.pk] - vistos)
    filtros = _sin_pagina(request.GET)
    contexto.update(filter=filtro, pagina=pagina, filas=filas, otros=otros, filtros=filtros.urlencode(),
                    hay_filtros=bool(filtros), hay_elegibles=bool(pueden))


def _webs(request, contexto):
    q = (request.GET.get('qw') or '').strip()[:200]
    apps = (Aplicacion.objects.exclude(estado='retirada').exclude(url='')
            .annotate(fuera=Exists(UrlFueraDeNagios.objects.filter(aplicacion=OuterRef('pk'))))
            .only('pk', 'nombre', 'url', 'estado').order_by(Lower('nombre'), 'pk'))
    certs = (Certificado.objects.filter(retirado=False, tipo='servidor')
             .annotate(fuera=Exists(CertificadoFueraDeNagios.objects.filter(certificado=OuterRef('pk'))),
                       de_quitadas=_de_quitadas())
             .only('pk', 'nombre_comun', 'caducidad').order_by(Lower('nombre_comun'), 'caducidad', 'pk'))
    if q:
        apps = apps.filter(Q(nombre__icontains=q) | Q(url__icontains=q))
        certs = certs.filter(nombre_comun__icontains=q)
    pagina_urls, otros_urls = _paginas(request, apps, 'pagina_url')
    pagina_certs, otros_certs = _paginas(request, certs, 'pagina_cert')
    for a in pagina_urls.object_list:
        a.visible = url_visible(a.url)
        # una que no es http ni https (o no se entiende) no va nunca: en gris, sin casilla
        a.se_vigila = url_que_va(a.url)
    contexto.update(qw=q, pagina_urls=pagina_urls, otros_urls=otros_urls, pagina_certs=pagina_certs,
                    otros_certs=otros_certs)


@require_GET
@login_required
@permission_required(PERMISOS, raise_exception=True)
def elegir(request):
    pestana = request.GET.get('pestana')
    pestana = pestana if pestana in dict(PESTANAS) else 'equipos'
    ajustes = Ajustes.actuales()
    base = reverse('nucleo:nagios_elegir')
    contexto = {
        'titulo': TITULO, 'menu_clave': 'ajustes', 'pestana': pestana,
        'pestanas': [{'clave': c, 'texto': t, 'url': f'{base}?pestana={c}', 'activa': c == pestana} for c, t in PESTANAS],
        'cuentas': cuentas(), 'comprobaciones': _comprobaciones(ajustes),
        'volver': request.get_full_path(),
    }
    if pestana == 'equipos':
        _equipos(request, contexto)
    elif pestana == 'webs':
        _webs(request, contexto)
    return render(request, 'nucleo/nagios_elegir.html', contexto)


def _a_la_ventana(volver, pestana):
    """volver, si es una página de esta ventana (la misma pestaña, con sus filtros y su página); si no, la pestaña."""
    base = reverse('nucleo:nagios_elegir')
    if (volver or '').startswith(f'{base}?') and '//' not in volver and '\\' not in volver and volver.isprintable():
        return volver
    return f'{base}?pestana={pestana}'


def _volver(request, pestana):
    """A la página de donde se envió: solo una de esta ventana."""
    return _a_la_ventana(request.POST.get('volver', ''), pestana)


def _guarda(modelo, campo, en_pagina, van, validos):
    """Quita los de la página que no van y vuelve a poner los que van, de los válidos: (quitados, puestos)."""
    en_pagina = en_pagina & validos
    van = van & en_pagina
    no_van = en_pagina - van
    ya = set(modelo.objects.filter(**{f'{campo}__in': en_pagina}).values_list(campo, flat=True))
    nuevos = no_van - ya
    modelo.objects.bulk_create([modelo(**{campo: pk}) for pk in sorted(nuevos)], ignore_conflicts=True)
    puestos, _ = modelo.objects.filter(**{f'{campo}__in': van & ya}).delete()
    return len(nuevos), puestos


@require_POST
@login_required
@permission_required(PERMISOS, raise_exception=True)
def guardar_equipos(request):
    """Las máquinas de una página de la pestaña Equipos (en_pagina; las marcadas, en va). Solo las que pueden ir. Sus
    puertos, en su página (guardar_puertos)."""
    try:
        en_pagina, van = _ids(request.POST, 'en_pagina'), _ids(request.POST, 'va')
    except Invalido:
        return HttpResponseBadRequest('Lo enviado no es de esta página.')
    validos = set(Maquina.objects.filter(PUEDEN_IR, pk__in=en_pagina).values_list('pk', flat=True))
    with transaction.atomic(), pghistory.context(motivo=MOTIVO):
        quitadas, puestas = _guarda(MaquinaFueraDeNagios, 'maquina_id', en_pagina, van, validos)
    _apunta(request, 'equipos', maquinas=len(validos), quitadas=quitadas, puestas=puestas)
    _avisa(request, len(en_pagina - validos), 'máquina')
    messages.success(request, 'Guardado: vale para todas las descargas.')
    return redirect(_volver(request, 'equipos'))


def _puertos_de_la_maquina(m):
    """Los puertos de una máquina que se pueden elegir: los que irían (puertos_de), con «va», y los quitados que el
    escáner ya no ve (sin «visto»), para poder volver a ponerlos. Por protocolo y número."""
    lista = puertos_de([m], lambda m: clase_de(m, ()))[m.pk]
    sin = {clave_de_puerto(protocolo, puerto)
           for protocolo, puerto in PuertoFueraDeNagios.objects.filter(maquina=m).values_list('protocolo', 'puerto')}
    for p in lista:
        p['va'], p['visto'] = (p['protocolo'], p['puerto']) not in sin, True
    vistos = {(p['protocolo'], p['puerto']) for p in lista}
    for protocolo, puerto in sin - vistos:
        if puerto == 53:
            nombre, etiqueta = 'DNS', '53/tcp y udp'
        else:
            nombre = (PUERTOS_UDP if protocolo == 'udp' else PUERTOS_TCP).get(puerto, (protocolo.upper(),))[0]
            etiqueta = f'{puerto}/{protocolo}'
        lista.append({'protocolo': protocolo, 'puerto': puerto, 'etiqueta': etiqueta, 'nombre': nombre,
                      'clave': f'{protocolo}/{puerto}', 'apps': [], 'va': False, 'visto': False})
    return sorted(lista, key=lambda p: (p['protocolo'], p['puerto']))


@require_GET
@login_required
@permission_required(PERMISOS, raise_exception=True)
def puertos(request, pk):
    """La página de los puertos de una máquina (de la pestaña Equipos): cada uno con su casilla."""
    m = get_object_or_404(maquinas(), pk=pk)
    volver = _a_la_ventana(request.GET.get('volver'), 'equipos')
    contexto = {'titulo': f'Puertos de {m.nombre}', 'menu_clave': 'ajustes', 'm': m, 'volver': volver,
                'porque': '' if m.puede else por_que_no(m), 'van_los_puertos': Ajustes.actuales().nagios_puertos}
    if m.puede:
        lista = _puertos_de_la_maquina(m)
        pagina, otros = _paginas(request, lista, 'pagina_puerto', POR_PAGINA_PUERTOS)
        contexto.update(pagina=pagina, otros=otros, van=sum(1 for p in lista if p['va']),
                        no_van=sum(1 for p in lista if not p['va'] and p['visto']),
                        ya_no_se_ven=sum(1 for p in lista if not p['visto']))
    return render(request, 'nucleo/nagios_elegir_puertos.html', contexto)


@require_POST
@login_required
@permission_required(PERMISOS, raise_exception=True)
def guardar_puertos(request, pk):
    """Los puertos de una página de la máquina (puerto_en_pagina; los marcados, en puerto_va: «protocolo/número»). Solo
    los que se pueden elegir. El DNS (53) es uno solo: quitarlo guarda una fila; ponerlo borra las de TCP y UDP."""
    try:
        en_pagina, van = _puertos(request.POST, 'puerto_en_pagina'), _puertos(request.POST, 'puerto_va')
    except Invalido:
        return HttpResponseBadRequest('Lo enviado no es de esta página.')
    volver = _volver(request, 'equipos')
    m = Maquina.objects.filter(PUEDEN_IR, pk=pk).select_related('categoria', 'ip_principal').first()
    if m is None:
        messages.warning(request, 'Esa máquina ya no se puede elegir: no se ha tocado.')
        return redirect(volver)
    validos = {(p['protocolo'], p['puerto']) for p in _puertos_de_la_maquina(m)}
    ignorados = len(en_pagina - validos)
    en_pagina &= validos
    van &= en_pagina
    ya = set(PuertoFueraDeNagios.objects.filter(maquina=m).values_list('protocolo', 'puerto'))
    nuevos, vuelven = [], set()
    for protocolo, puerto in sorted(en_pagina):
        filas = {('tcp', 53), ('udp', 53)} if puerto == 53 else {(protocolo, puerto)}
        if (protocolo, puerto) in van:
            vuelven |= filas & ya
        elif not filas & ya:
            nuevos.append((protocolo, puerto))
    with transaction.atomic(), pghistory.context(motivo=MOTIVO):
        PuertoFueraDeNagios.objects.bulk_create(
            [PuertoFueraDeNagios(maquina=m, protocolo=protocolo, puerto=puerto) for protocolo, puerto in nuevos],
            ignore_conflicts=True)
        condicion = Q(pk__in=[])
        for protocolo, puerto in vuelven:
            condicion |= Q(protocolo=protocolo, puerto=puerto)
        puestos = PuertoFueraDeNagios.objects.filter(condicion, maquina=m).delete()[0] if vuelven else 0
    _apunta(request, 'puertos', puertos=len(en_pagina), quitados=len(nuevos), puestos=puestos)
    _avisa(request, ignorados, 'puerto')
    messages.success(request, 'Guardado: vale para todas las descargas.')
    return redirect(volver)


def _avisa(request, ignorados, que):
    if ignorados:
        messages.warning(request, f'{ignorados} {que}{"s" if ignorados != 1 else ""} ya no se '
                                  f'{"puede" if ignorados == 1 else "pueden"} elegir: no se han tocado.')


@require_POST
@login_required
@permission_required(PERMISOS, raise_exception=True)
def todas(request):
    """«Quitar todas» o «Poner todas» (que=desmarcar o marcar) las máquinas que se ven en la pestaña Equipos con sus
    filtros (en todas sus páginas; llegan en «filtros»), después de una confirmación que dice cuántas son. Solo las que
    pueden ir."""
    que = request.POST.get('que')
    if que not in ('marcar', 'desmarcar'):
        return HttpResponseBadRequest('¿Quitar o poner?')
    filtros = _sin_pagina(QueryDict(request.POST.get('filtros', '')))
    filtro = EleccionFiltro(filtros, queryset=maquinas(), request=request)
    consulta = (filtro.qs if filtro.is_valid() else Maquina.objects.none()).filter(PUEDEN_IR)
    base = reverse('nucleo:nagios_elegir')
    volver = f'{base}?pestana=equipos&{filtros.urlencode()}' if filtros else f'{base}?pestana=equipos'
    if que == 'desmarcar':
        cambian = consulta.filter(fuera=False)
    else:
        cambian = consulta.filter(fuera=True)
    if request.POST.get('confirmado') != 'si':
        return render(request, 'nucleo/nagios_elegir_todas.html', {
            'titulo': TITULO, 'menu_clave': 'ajustes', 'n': cambian.count(), 'que': que,
            'filtros': filtros.urlencode(), 'volver': volver})
    with transaction.atomic(), pghistory.context(motivo=MOTIVO):
        if que == 'desmarcar':
            pks = list(cambian.values_list('pk', flat=True))
            MaquinaFueraDeNagios.objects.bulk_create([MaquinaFueraDeNagios(maquina_id=pk) for pk in pks],
                                                     ignore_conflicts=True, batch_size=1000)
            n = len(pks)
        else:
            n = MaquinaFueraDeNagios.objects.filter(maquina__in=consulta.values('pk')).delete()[0]
    _apunta(request, 'todas', que=que, maquinas=n)
    if que == 'desmarcar':
        messages.success(request, f'{n} máquina{"s" if n != 1 else ""} quitada{"s" if n != 1 else ""} de Nagios.')
    else:
        messages.success(request, f'{n} máquina{"s" if n != 1 else ""} vuelve{"n" if n != 1 else ""} a Nagios.')
    return redirect(volver)


@require_POST
@login_required
@permission_required(PERMISOS, raise_exception=True)
def guardar_comprobaciones(request):
    """Las comprobaciones que van (las casillas marcadas): los campos nagios_* de los Ajustes."""
    ajustes = Ajustes.actuales()
    cambian = []
    for campo, _ in COMPROBACIONES:
        va = request.POST.get(campo) == 'si'
        if getattr(ajustes, campo) != va:
            setattr(ajustes, campo, va)
            cambian.append(campo)
    if cambian:
        with pghistory.context(motivo=MOTIVO):
            ajustes.save(update_fields=cambian)
    _apunta(request, 'comprobaciones', cambian=len(cambian),
            no_van=sum(1 for campo, _ in COMPROBACIONES if not getattr(ajustes, campo)))
    messages.success(request, 'Guardado: vale para todas las descargas.')
    return redirect(_volver(request, 'comprobaciones'))


@require_POST
@login_required
@permission_required(PERMISOS, raise_exception=True)
def guardar_webs(request):
    """Las URL de las aplicaciones (url_en_pagina y url_va: las pk de las aplicaciones) y los certificados (cert_en_pagina
    y cert_va) de una página de la pestaña Webs y certificados."""
    try:
        urls_en_pagina, urls_van = _ids(request.POST, 'url_en_pagina'), _ids(request.POST, 'url_va')
        certs_en_pagina, certs_van = _ids(request.POST, 'cert_en_pagina'), _ids(request.POST, 'cert_va')
    except Invalido:
        return HttpResponseBadRequest('Lo enviado no es de esta página.')
    # solo las URL que se vigilan (las demás no van nunca) y los certificados de servidor sin retirar
    apps = {pk for pk, url in Aplicacion.objects.exclude(estado='retirada').exclude(url='')
            .filter(pk__in=urls_en_pagina).values_list('pk', 'url') if url_que_va(url)}
    certs = set(Certificado.objects.filter(retirado=False, tipo='servidor', pk__in=certs_en_pagina)
                .values_list('pk', flat=True))
    with transaction.atomic(), pghistory.context(motivo=MOTIVO):
        urls_quitadas, urls_puestas = _guarda(UrlFueraDeNagios, 'aplicacion_id', urls_en_pagina, urls_van, apps)
        certs_quitados, certs_puestos = _guarda(CertificadoFueraDeNagios, 'certificado_id', certs_en_pagina,
                                                certs_van, certs)
    _apunta(request, 'webs', urls=len(apps), urls_quitadas=urls_quitadas, urls_puestas=urls_puestas,
            certificados=len(certs), certificados_quitados=certs_quitados, certificados_puestos=certs_puestos)
    _avisa(request, len(urls_en_pagina - apps), 'URL')
    _avisa(request, len(certs_en_pagina - certs), 'certificado')
    messages.success(request, 'Guardado: vale para todas las descargas.')
    return redirect(_volver(request, 'webs'))
