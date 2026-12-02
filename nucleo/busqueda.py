"""
Búsqueda global (la caja de arriba). Busca sin tildes ni mayúsculas, por parecido en los nombres de máquina
("pc042" encuentra OFICINAPC042) y de persona ("garcia lopez" encuentra a «Ana García López»), IPs por su principio,
la red que contiene una IP, MACs escritas de cualquier forma y las máquinas con una MAC de un fabricante (por su
nombre). Si la búsqueda es una IP registrada, va directa a su ficha. Cada grupo solo sale a quien puede ver su tabla.
"""
import ipaddress
import re
import unicodedata

from django.contrib.auth.decorators import login_required
from django.contrib.postgres.search import TrigramSimilarity
from django.db.models import CharField, F, Func, Q, Value
from django.db.models.functions import Cast, Lower, Replace
from django.shortcuts import redirect, render
from django.utils.text import capfirst

from . import iconos
from .campos import RE_NO_HEX
from .ficha import badge_estado, permiso, url_de
from .models import Proveedor

LIMITE = 25
RE_TROZO_IP = re.compile(r'[0-9a-fA-F.:/]+')


def sin_tildes(texto):
    """'García' -> 'garcia' (como unaccent y lower de PostgreSQL, para comparar por parecido)."""
    return ''.join(c for c in unicodedata.normalize('NFKD', texto) if not unicodedata.combining(c)).lower()


def parecido(campo, q):
    """Lo que se parece el campo a la búsqueda (pg_trgm, de 0 a 1), sin mirar tildes ni mayúsculas."""
    return TrigramSimilarity(Func(Lower(campo), function='unaccent', output_field=CharField()), sin_tildes(q))


def _ip(texto):
    try:
        return ipaddress.ip_address(texto)
    except ValueError:
        return None


@login_required
def buscar(request):
    from aplicaciones.models import Aplicacion, Software
    from certificados.models import Certificado
    from licencias.models import Licencia
    from maquinas.models import MAC, Acceso, CategoriaMaquina, Cluster, Maquina, SistemaOperativo
    from perifericos.models import Periferico, TipoPeriferico
    from personas.models import Contacto, GrupoContactos
    from red.models import VRF, DireccionIP, Rango, Segmento
    from ubicaciones.models import Sede, Ubicacion

    q = request.GET.get('q', '').strip()
    usuario = request.user
    grupos = []

    def anade(modelo, consulta, detalle=lambda o: '', titulo=None):
        if not usuario.has_perm(permiso(modelo, 'view')):
            return
        objetos = list(consulta[:LIMITE + 1])
        if not objetos:
            return
        grupos.append({
            'titulo': titulo or capfirst(modelo._meta.verbose_name_plural),
            'icono': getattr(modelo, 'ICONO', 'ti-point'),
            'filas': [{'texto': str(o), 'url': o.get_absolute_url(), 'detalle': detalle(o), 'icono': iconos.de(o, 'me-1'),
                       'estado': badge_estado(o) if hasattr(o, 'get_estado_display') else ''} for o in objetos[:LIMITE]],
            'mas': len(objetos) > LIMITE,
            'url_lista': url_de(modelo, 'lista'),
        })

    if q:
        ip = _ip(q)
        if ip is not None and usuario.has_perm('red.view_direccionip'):
            exactas = list(DireccionIP.objects.filter(direccion__host_es=str(ip))[:2])
            if len(exactas) == 1:
                return redirect(exactas[0])
        parece_ip = bool(RE_TROZO_IP.fullmatch(q)) and any(c in q for c in '.:')
        hexa = RE_NO_HEX.sub('', q.lower())
        parece_mac = len(hexa) >= 4 and len(hexa) == len(re.sub(r'[\s:.\-]', '', q))

        # direcciones IP: principio de la dirección, DNS, descripción, reserva DHCP
        condicion = (Q(nombre_dns__unaccent__icontains=q) | Q(descripcion__unaccent__icontains=q)
                     | Q(reserva_nombre__unaccent__icontains=q))
        if parece_ip:
            condicion |= Q(texto__startswith=q)
        ips = (DireccionIP.objects.annotate(texto=Func(F('direccion'), function='host', output_field=CharField()))
               .filter(condicion).select_related('maquina'))
        anade(DireccionIP, ips, lambda o: ' · '.join(x for x in (str(o.maquina or ''), o.nombre_dns, o.descripcion) if x))

        # segmentos: los que contienen la IP buscada, o por su principio / descripción
        condicion = Q(descripcion__unaccent__icontains=q)
        if ip is not None:
            condicion |= Q(red__contiene=str(ip))
        elif parece_ip:
            condicion |= Q(texto__startswith=q)
        segmentos = Segmento.objects.annotate(texto=Cast('red', CharField())).filter(condicion).select_related('vrf')
        anade(Segmento, segmentos, lambda o: o.descripcion)

        # máquinas: por nombre (también parecido), número de serie, inventario, IMEI (sin espacios ni guiones), cuentas,
        # su modelo (nombre, part number y fabricante, como «Buscar» de la lista) y el fabricante de alguna de sus MACs
        # (por su nombre en la lista del IEEE: maquinas.filtros)
        from maquinas.filtros import con_mac_del_fabricante
        imei = re.sub(r'[\s.\-]', '', q)
        de_fabricante = con_mac_del_fabricante(q)
        maquinas = (Maquina.objects.annotate(parecido=TrigramSimilarity('nombre', q))
                    .filter(Q(nombre__unaccent__icontains=q) | Q(parecido__gt=0.3) | Q(num_serie__icontains=q)
                            | Q(num_inventario__icontains=q) | Q(usuario_admin__icontains=q)
                            | (Q(imei__contains=imei) | Q(imei_2__contains=imei) if len(imei) >= 4 else Q(pk__in=[]))
                            | Q(descripcion__unaccent__icontains=q)
                            | Q(modelo__nombre__unaccent__icontains=q) | Q(modelo__part_number__icontains=q)
                            | Q(modelo__fabricante__nombre__unaccent__icontains=q)
                            | (de_fabricante if de_fabricante is not None else Q(pk__in=[])))
                    .select_related('categoria', 'cluster', 'ip_principal').order_by('-parecido', 'nombre'))
        anade(Maquina, maquinas, lambda o: ' · '.join(
            x for x in (o.get_tipo_display(), str(o.categoria or ''), str(o.ip_principal.direccion.ip) if o.ip_principal else '') if x))

        # personas: por nombre (también parecido, sin tildes: «garcia» encuentra a «García»), login, código, correo,
        # teléfono, cargo o empresa; las que ya no están también (lo dice su detalle)
        personas = (Contacto.objects.annotate(parecido=parecido('nombre', q))
                    .filter(Q(nombre__unaccent__icontains=q) | Q(parecido__gt=0.3) | Q(login__unaccent__icontains=q)
                            | Q(codigo__icontains=q) | Q(correo__icontains=q) | Q(telefono__icontains=q)
                            | Q(cargo__unaccent__icontains=q) | Q(empresa__nombre__unaccent__icontains=q))
                    .select_related('empresa').order_by('-parecido', 'nombre'))
        anade(Contacto, personas, lambda o: ' · '.join(
            x for x in (o.correo, o.cargo, str(o.empresa or ''), '' if o.activo else 'ya no está') if x))
        anade(GrupoContactos, GrupoContactos.objects.filter(Q(nombre__unaccent__icontains=q)
                                                            | Q(descripcion__unaccent__icontains=q)),
              lambda o: o.descripcion)

        # MACs escritas de cualquier forma (con o sin separadores, por un trozo)
        if parece_mac:
            sin_puntos = Replace(Cast('direccion', CharField()), Value(':'), Value(''))
            macs = MAC.objects.annotate(texto=sin_puntos).filter(texto__contains=hexa).select_related('maquina')
            anade(MAC, macs, lambda o: ' · '.join(x for x in (str(o.maquina or 'Sin máquina'), o.descripcion) if x))
            vistas = (DireccionIP.objects.annotate(texto=Replace(Cast('mac_vista', CharField()), Value(':'), Value('')))
                      .filter(texto__contains=hexa).select_related('maquina'))
            anade(DireccionIP, vistas, lambda o: f'Respondió con la MAC {o.mac_vista.upper()}',
                  titulo='IPs vistas con esa MAC')

        # licencias (producto, contrato, proveedor) y certificados (también por sus otros nombres)
        licencias = (Licencia.objects.filter(Q(producto__unaccent__icontains=q) | Q(contrato__icontains=q)
                                             | Q(proveedor__nombre__unaccent__icontains=q)).select_related('fabricante'))
        anade(Licencia, licencias, lambda o: ' · '.join(x for x in (str(o.fabricante or ''), o.contrato, o.falta()) if x))
        certificados = (Certificado.objects
                        .annotate(sans=Func(F('otros_nombres'), Value(' '), function='array_to_string', output_field=CharField()))
                        .filter(Q(nombre_comun__icontains=q) | Q(sans__icontains=q) | Q(emisor__unaccent__icontains=q)
                                | Q(proveedor__nombre__unaccent__icontains=q) | Certificado.por_serie_o_huella(q)))
        anade(Certificado, certificados, lambda o: ' · '.join(x for x in (o.emisor, o.falta()) if x))

        # aplicaciones (nombre, descripción, URL), el software del catálogo y los accesos a las máquinas (su URL o
        # dirección: «idrac-pve01» encuentra el acceso a la iDRAC)
        aplicaciones = Aplicacion.objects.filter(Q(nombre__unaccent__icontains=q) | Q(descripcion__unaccent__icontains=q)
                                                 | Q(url__icontains=q))
        anade(Aplicacion, aplicaciones, lambda o: o.descripcion)
        software = (Software.objects.filter(Q(nombre__unaccent__icontains=q) | Q(fabricante__nombre__unaccent__icontains=q))
                    .select_related('fabricante'))
        anade(Software, software, lambda o: str(o.fabricante or ''))
        accesos = (Acceso.objects.filter(Q(direccion__icontains=q) | Q(descripcion__unaccent__icontains=q))
                   .select_related('maquina'))
        anade(Acceso, accesos, lambda o: ' · '.join(x for x in (str(o.maquina), o.descripcion) if x))

        # periféricos: por nº de serie, de inventario o modelo
        perifericos = (Periferico.objects.filter(Q(num_serie__icontains=q) | Q(num_inventario__icontains=q)
                                                 | Q(modelo__nombre__unaccent__icontains=q))
                       .select_related('tipo', 'modelo__fabricante', 'responsable'))
        anade(Periferico, perifericos, lambda o: str(o.responsable or 'Sin responsable'))

        # líneas móviles: por su número (también por sus cifras: con espacios, guiones, sin el «+» o con «00»), su
        # ICCID y su extensión corta; de detalle, quién la usa y en qué equipo está
        from prestamos.lineas import condicion_cifras
        from prestamos.models import LineaMovil
        lineas = (LineaMovil.objects.filter(Q(numero__icontains=q) | Q(iccid__icontains=q) | Q(extension__icontains=q)
                                            | condicion_cifras(q))
                  .select_related('persona', 'dispositivo'))
        anade(LineaMovil, lineas, lambda o: ' · '.join(str(x) for x in (o.persona, o.dispositivo) if x))

        # proveedores: por nombre, nº de cliente o su teléfono o correo de soporte
        proveedores = Proveedor.objects.filter(Q(nombre__unaccent__icontains=q) | Q(num_cliente__icontains=q)
                                               | Q(soporte__icontains=q))
        anade(Proveedor, proveedores, lambda o: ' · '.join(x for x in (o.tipos(), o.soporte) if x))

        anade(Rango, Rango.objects.filter(descripcion__unaccent__icontains=q), lambda o: o.descripcion)
        from .ajustes import usa_vrf
        # sin «Usa VRF» no hay VRF (sus páginas dan 404)
        for modelo in ((VRF,) if usa_vrf() else ()) + (Cluster, CategoriaMaquina, SistemaOperativo, TipoPeriferico, Sede,
                                                         Ubicacion):
            # una ubicación sale con su ruta («Edificio B / Planta 1») y, al lado, su sede
            anade(modelo, modelo.objects.filter(nombre__unaccent__icontains=q).select_related(*modelo.RELACIONADOS),
                  (lambda o: o.sede.nombre) if modelo is Ubicacion else (lambda o: ''))

    return render(request, 'nucleo/buscar.html', {
        'titulo': f'Buscar «{q}»' if q else 'Buscar', 'q': q, 'busqueda': q, 'grupos': grupos,
        'total': sum(len(g['filas']) for g in grupos),
    })
