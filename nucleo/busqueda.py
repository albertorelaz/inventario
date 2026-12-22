"""
Búsqueda global (la caja de arriba). Cada tabla se busca con lo mismo que «Buscar» de su lista (su FilterSet,
nucleo.rutas.FILTROS: FiltroBase.busqueda, con sus campos y sus reglas): cada palabra en alguno de sus campos, sin
tildes ni mayúsculas, también el texto entero y el texto junto, sin espacios, guiones ni puntos («zentrogate» encuentra
«Zentro Gate»); las IPs por su principio, las MACs escritas de cualquier forma, el fabricante de una MAC (por su
nombre)... De más, por parecido en los nombres de máquina ("pc042" encuentra OFICINAPC042) y de persona ("garcia
lopez" encuentra a «Ana García López»), la red que contiene una IP y las IPs que respondieron con una MAC. Si la
búsqueda es una IP registrada, va directa a su ficha. Cada grupo solo sale a quien puede ver su tabla y es una sola
consulta (las LIMITE primeras filas y una más), crezca lo que crezca la tabla; el de las apps encontradas, también unas
pocas para saber si las que salen ya están en el inventario (como su lista), siempre las mismas y solo si sale alguna.
"""
import ipaddress
import re
import unicodedata

from django.contrib.auth.decorators import login_required
from django.contrib.postgres.search import TrigramSimilarity
from django.db.models import CharField, Func, Q, Value
from django.db.models.functions import Cast, Lower, Replace
from django.shortcuts import redirect, render
from django.utils.text import capfirst

from . import iconos
from .campos import RE_NO_HEX
from .ficha import badge_estado, permiso, url_de
from .filtros import MAX_LARGO_BUSQUEDA
from .models import Proveedor

LIMITE = 25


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


def busca(modelo, q, consulta=None, ademas=None):
    """Lo que encuentra «Buscar» de la lista de `modelo` (su FilterSet) en `consulta` (por defecto, todas sus filas) y,
    con `ademas`, también lo que cumple esa condición (lo que el buscador de arriba busca de más)."""
    from .rutas import FILTROS
    return FILTROS[modelo].busqueda(modelo.objects.all() if consulta is None else consulta, q, ademas)


@login_required
def buscar(request):
    from aplicaciones.models import Aplicacion, Software
    from certificados.models import Certificado
    from conexiones.models import MacVista, PuertoRed
    from descubrimiento.encontradas import insignia, pon_situacion
    from descubrimiento.models import EquipoDescubierto, WebEncontrada
    from licencias.models import Licencia
    from maquinas.models import MAC, Acceso, CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo, SistemaOperativo
    from perifericos.models import Periferico, TipoPeriferico
    from personas.models import Contacto, GrupoContactos
    from prestamos.models import LineaMovil, Prestamo
    from red.models import VRF, DireccionIP, Rango, Segmento
    from ubicaciones.models import Sede, Ubicacion

    # de un texto muy largo, solo su principio (como «Buscar» de las listas)
    q = request.GET.get('q', '').strip()[:MAX_LARGO_BUSQUEDA].strip()
    usuario = request.user
    grupos = []

    def puede(modelo):
        return usuario.has_perm(permiso(modelo, 'view'))

    def grupo(modelo, consulta, detalle=lambda o: '', titulo=None, estado=None, prepara=None):
        objetos = list(consulta[:LIMITE + 1])
        if not objetos:
            return
        if prepara is not None:
            prepara(objetos[:LIMITE])
        estado = estado or (lambda o: badge_estado(o) if hasattr(o, 'get_estado_display') else '')
        grupos.append({
            'titulo': titulo or capfirst(modelo._meta.verbose_name_plural),
            'icono': getattr(modelo, 'ICONO', 'ti-point'),
            'filas': [{'texto': str(o), 'url': o.get_absolute_url(), 'detalle': detalle(o), 'icono': iconos.de(o, 'me-1'),
                       'estado': estado(o)} for o in objetos[:LIMITE]],
            'mas': len(objetos) > LIMITE,
            'url_lista': url_de(modelo, 'lista'),
        })

    def anade(modelo, detalle=lambda o: '', relacionados=None, consulta=None, ademas=None, titulo=None, estado=None,
              prepara=None):
        """El grupo de una tabla: lo que encuentra su lista (busca), con lo que pinta cada fila leído en la misma
        consulta (`relacionados`; por defecto, los RELACIONADOS de la tabla) y, de más, lo de `ademas`. `estado`: lo
        que pinta el estado de cada fila (por defecto, el de su campo estado); `prepara`: lo que hay que calcular antes
        de pintarlas, con las filas que salen."""
        if not puede(modelo):
            return
        if consulta is None:
            consulta = modelo.objects.select_related(*(modelo.RELACIONADOS if relacionados is None else relacionados))
        grupo(modelo, busca(modelo, q, consulta, ademas), detalle, titulo, estado, prepara)

    def juntos(*textos):
        return ' · '.join(str(x) for x in textos if x)

    if q:
        ip = _ip(q)
        if ip is not None and puede(DireccionIP):
            exactas = list(DireccionIP.objects.filter(direccion__host_es=str(ip))[:2])
            if len(exactas) == 1:
                return redirect(exactas[0])
        hexa = RE_NO_HEX.sub('', q.lower())
        parece_mac = len(hexa) >= 4 and len(hexa) == len(re.sub(r'[\s:.\-]', '', q))

        # direcciones IP: lo de su lista (el principio de la dirección, el DNS, la descripción, la reserva DHCP, su
        # máquina, la MAC vista...). Las que respondieron con la MAC buscada salen también en su propio grupo, debajo
        anade(DireccionIP, lambda o: juntos(o.maquina, o.nombre_dns, o.descripcion), ('maquina',))

        # segmentos: lo de su lista (el principio de la red, la descripción, la VLAN) y los que contienen la IP buscada
        anade(Segmento, lambda o: o.descripcion, ('vrf',), ademas=Q(red__contiene=str(ip)) if ip is not None else None)

        # máquinas: lo de su lista (el nombre, los números de serie y de inventario, el IMEI, el modelo, el
        # responsable, dónde está, sus IPs, sus MACs y el fabricante de alguna de ellas...) y, de más, por parecido en
        # el nombre (las que más se parecen, primero)
        anade(Maquina, lambda o: juntos(o.get_tipo_display(), o.categoria,
                                       o.ip_principal.direccion.ip if o.ip_principal else ''),
              consulta=(Maquina.objects.annotate(parecido=TrigramSimilarity('nombre', q))
                        .select_related('categoria', 'cluster', 'ip_principal').order_by('-parecido', 'nombre')),
              ademas=Q(parecido__gt=0.3))

        # personas: lo de su lista (nombre, login, código, correo, teléfono, cargo, empresa, sus grupos...) y por
        # parecido en el nombre, sin tildes («garcia» encuentra a «García»); las que ya no están también (lo dice su
        # detalle)
        anade(Contacto, lambda o: juntos(o.correo, o.cargo, o.empresa, '' if o.activo else 'ya no está'),
              consulta=(Contacto.objects.annotate(parecido=parecido('nombre', q)).select_related('empresa')
                        .order_by('-parecido', 'nombre')),
              ademas=Q(parecido__gt=0.3))
        anade(GrupoContactos, lambda o: o.descripcion, ())

        # MACs (escritas de cualquier forma, por un trozo, por el fabricante, por su máquina o su descripción), dónde
        # se han visto (la tabla de MACs de los switches: por la MAC, el switch, el puerto o la máquina dueña) y las IPs
        # que respondieron con la MAC buscada
        anade(MAC, lambda o: juntos(o.maquina or 'Sin máquina', o.descripcion), ('maquina',))
        anade(MacVista, lambda o: juntos(o.puerto.puerto if o.puerto else '', f'VLAN {o.vlan}' if o.vlan else ''),
              ('switch', 'puerto'))
        if parece_mac and puede(DireccionIP):
            vistas = (DireccionIP.objects.annotate(texto=Replace(Cast('mac_vista', CharField()), Value(':'), Value('')))
                      .filter(texto__contains=hexa).select_related('maquina'))
            grupo(DireccionIP, vistas, lambda o: f'Respondió con la MAC {o.mac_vista.upper()}',
                  titulo='IPs vistas con esa MAC')
        anade(EquipoDescubierto, lambda o: juntos(o.ip, o.mac.upper() if o.mac else '', o.fabricante_detectado,
                                                  o.modelo_detectado), ('ip',))
        # apps encontradas: lo de su lista (el título, la URL y adónde redirige, el nombre con el que se ha leído, el
        # servidor, su IP por el principio, el nombre DNS de la IP y el nombre de la máquina), cada una con su
        # situación, como en la lista (por revisar, ya en el inventario...: pon_situacion, solo de las que salen, con
        # unas pocas consultas más, siempre las mismas). Lo leído de la red va como texto (la plantilla lo escapa); de
        # detalle, la URL si el título va delante, adónde redirige, la máquina y el servidor
        anade(WebEncontrada,
              lambda o: juntos(o.url if o.titulo else '', f'redirige a {o.redirige_a}' if o.redirige_a else '',
                               o.maquina, o.servidor),
              consulta=WebEncontrada.objects.select_related('puerto__ip__maquina'), estado=insignia,
              prepara=pon_situacion)

        # licencias y certificados (también por sus otros nombres, su nº de serie o su huella)
        anade(Licencia, lambda o: juntos(o.fabricante, o.contrato, o.falta()), ('fabricante',))
        anade(Certificado, lambda o: juntos(o.emisor, o.falta()), ())

        # aplicaciones, el software del catálogo, los accesos a las máquinas (su URL o dirección: «idrac-pve01»
        # encuentra el acceso a la iDRAC) y los puertos de red
        anade(Aplicacion, lambda o: o.descripcion, ())
        anade(Software, lambda o: str(o.fabricante or ''), ('fabricante',))
        anade(Acceso, lambda o: juntos(o.maquina, o.descripcion), ('maquina',))
        anade(PuertoRed, lambda o: o.descripcion)

        # periféricos, líneas móviles (por su número también con espacios, sin el «+» o con «00»; de detalle, quién la
        # usa y en qué equipo está) y préstamos
        anade(Periferico, lambda o: str(o.responsable or 'Sin responsable'), ('tipo', 'modelo__fabricante', 'responsable'))
        anade(LineaMovil, lambda o: juntos(o.persona, o.dispositivo), ('persona', 'dispositivo'))
        anade(Prestamo, lambda o: o.periodo())

        anade(Proveedor, lambda o: juntos(o.tipos(), o.soporte), ())
        anade(Rango, lambda o: o.descripcion, ())
        from .ajustes import usa_vrf
        # sin «Usa VRF» no hay VRF (sus páginas dan 404)
        for modelo in ((VRF,) if usa_vrf() else ()) + (Cluster, CategoriaMaquina, Fabricante, Modelo, SistemaOperativo,
                                                         TipoPeriferico, Sede, Ubicacion):
            # una ubicación sale con su ruta («Edificio B / Planta 1») y, al lado, su sede
            anade(modelo, (lambda o: o.sede.nombre) if modelo is Ubicacion else (lambda o: ''))

    return render(request, 'nucleo/buscar.html', {
        'titulo': f'Buscar «{q}»' if q else 'Buscar', 'q': q, 'busqueda': q, 'grupos': grupos,
        'total': sum(len(g['filas']) for g in grupos),
    })
