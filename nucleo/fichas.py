"""
Lo que reúne la ficha del proveedor (tarjetas de nucleo/tarjetas.py; plantillas en nucleo/inc/), además de su
tarjeta «Contactos» (ProveedorFicha):

- «Lo que le compramos o nos soporta»: las aplicaciones de las que es proveedor o soporte, sus licencias con su
  situación, su coste anual y el total, sus certificados con su caducidad, y sus máquinas y periféricos. Sin lo
  retirado.
- «Por renovar con este proveedor»: sus licencias y certificados por renovar, como en Inicio: sin los que se renuevan
  solos mientras no caducan, por fecha y los caducados en rojo.

Las líneas móviles de las que es operador salen en «Relacionado». Cada parte solo sale a quien puede ver su tabla.
"""
from django.utils.text import capfirst

from aplicaciones.fichas import criticidad
from aplicaciones.models import Aplicacion
from certificados.models import Certificado
from licencias.models import Licencia

from .ficha import url_de
from .formato import importe
from .tarjetas import TOPE, Tarjeta, parte, puede_ver, sin_retirados


def _coste(licencia):
    coste = licencia.coste_anual_texto()
    return {'detalle': f'{coste} al año'} if coste else {}


def _caducidad(cosa):
    """«caduca 01/03/2027 · faltan 20 días», en rojo si ya ha caducado."""
    if cosa.caducidad is None:
        return {}
    return {'detalle': f'caduca {cosa.caducidad:%d/%m/%Y} · {cosa.falta()}', 'rojo': cosa.estado == 'caducada'}


def _categoria(maquina):
    return {'detalle': str(maquina.categoria)} if maquina.categoria_id else {}


def _lista(modelo, proveedor, filtro='proveedor'):
    lista = url_de(modelo, 'lista')
    return f'{lista}?{filtro}={proveedor.pk}' if lista else None


def _suyos(clave, modelo, proveedor, peticion, fila=None):
    """La parte de las máquinas o los periféricos cuyo Proveedor es este, sin lo retirado, con «Ver las N» a su lista
    con ?proveedor=, o None si no se pueden ver."""
    if not puede_ver(peticion, modelo):
        return None
    return parte(clave, sin_retirados(modelo.objects.filter(proveedor=proveedor)), _lista(modelo, proveedor), fila)


def lo_que_le_compramos(proveedor, peticion):
    """«Lo que le compramos o nos soporta»: lo que apunta a él, sin lo retirado, las TOPE primeras de cada cosa con
    «Ver las N» a su lista filtrada por el proveedor. Debajo de las licencias, el total de su coste anual con la moneda
    y el separador de Ajustes: las de pago único y las que no tienen importe no suman. No sale si no tiene
    nada."""
    from maquinas.models import Maquina
    from perifericos.models import Periferico
    partes = []
    if puede_ver(peticion, Aplicacion):
        partes.append(parte('aplicaciones', sin_retirados(Aplicacion.objects.filter(proveedor=proveedor)),
                            _lista(Aplicacion, proveedor), criticidad))
    if puede_ver(peticion, Licencia):
        licencias = sin_retirados(Licencia.objects.filter(proveedor=proveedor))
        p = parte('licencias', licencias, _lista(Licencia, proveedor), _coste)
        total = licencias.coste_anual_total() if p['n'] else None
        p['total'] = f'Coste anual en total: {importe(total)}' if total is not None else ''
        partes.append(p)
    if puede_ver(peticion, Certificado):
        partes.append(parte('certificados', sin_retirados(Certificado.objects.filter(proveedor=proveedor)),
                            _lista(Certificado, proveedor), _caducidad))
    partes += [_suyos('maquinas', Maquina, proveedor, peticion, _categoria),
               _suyos('perifericos', Periferico, proveedor, peticion)]
    partes = [p for p in partes if p and p['n']]
    return {'partes': partes} if partes else None


def por_renovar(proveedor, peticion):
    """«Por renovar con este proveedor»: sus licencias y certificados por renovar (caducados o que caducan en los días
    de aviso de Ajustes), sin los que se renuevan solos mientras no caducan (como en Inicio: por_renovar()). Los
    TOPE primeros por fecha, con un enlace a cada lista con ?proveedor=&situacion=renovar (donde los que se renuevan
    solos salen con su marca). No sale si no hay ninguno."""
    cosas, enlaces, n = [], [], 0
    for modelo in (Licencia, Certificado):
        if not puede_ver(peticion, modelo):
            continue
        qs = modelo.por_renovar().filter(proveedor=proveedor).order_by('caducidad', 'pk')
        cuantas = qs.count()
        if not cuantas:
            continue
        n += cuantas
        tipo = capfirst(modelo._meta.verbose_name)
        cosas += [{'o': o, 'tipo': tipo, **_caducidad(o)} for o in qs[:TOPE]]
        enlaces.append({'texto': f'Ver en la lista de {modelo._meta.verbose_name_plural}',
                        'url': f'{_lista(modelo, proveedor)}&situacion=renovar'})
    if not n:
        return None
    cosas.sort(key=lambda c: (c['o'].caducidad, c['tipo']))
    return {'filas': cosas[:TOPE], 'n': n, 'mas': max(0, n - TOPE), 'enlaces': enlaces}


TARJETAS = [
    Tarjeta('nucleo.Proveedor', 'nucleo/inc/proveedor_compras.html', lo_que_le_compramos, orden=10),
    Tarjeta('nucleo.Proveedor', 'nucleo/inc/proveedor_por_renovar.html', por_renovar, orden=20),
]
