"""
La puerta de enlace y la VLAN de los segmentos, leídas por SNMP: puertas_de_enlace() se lanza al acabar una
ronda entera de la lectura periódica (escaner/snmp/ronda.py), con las direcciones de todos los equipos leídos
(lectura.Lectura.direcciones: la IP, el prefijo y la interfaz de cada una).

- Solo los segmentos de la tabla global, IPv4 y que no agrupan a otros (los contenedores). Los de una VRF no se tocan
  (C3): sus direcciones se repiten en otras VRF y el equipo no dice de cuál es cada una.
- Solo cuentan los equipos leídos que enrutan (lectura.Lectura.enruta: su ipForwarding de IP-MIB; por la API de un
  cortafuegos, sí): la IP de gestión de un switch que no enruta no es la puerta de enlace de su segmento, aunque sea la
  única leída en él. Los que dicen que no enrutan no cuentan; los que no lo dicen, tampoco, y el resultado lo dice (sus
  segmentos se quedan como estén).
- Las candidatas de un segmento son las direcciones de esos equipos que caen dentro con su mismo prefijo (una
  10.0.10.1/24 en el 10.0.10.0/24; una /32 de gestión, no).
- Con una sola IP candidata (aunque la tengan varios equipos), esa es su puerta de enlace y, si se sabe, su VLAN: la
  del nombre de su interfaz (Vlan10, Vlanif30, irb.20...) o, si es un puerto de acceso, su VLAN de acceso. Son datos
  [auto]: lo escrito a mano se pisa, con historial firmado «SNMP» y el motivo «Leída en «<router>» (antes ...)».
- Con varias (dos routers con HSRP o VRRP, cada uno con su IP), no se cambia nada: el resultado lo dice, para el
  resumen de la ronda.
- Un equipo de red de la ronda que no se ha podido leer (sin_leer) puede ser el otro router de un segmento, y el que
  sí se ha leído parecería el único: no cambian los segmentos de los que puede ser el router (pueden_ser_su_router),
  los que tienen dentro una de sus IPs del inventario (red.DireccionIP de su máquina) o de las direcciones de su
  última lectura buena (escaner.LecturaSNMP.direcciones), o tienen una de ellas de puerta de enlace. Los demás
  segmentos, sí. El resultado dice cuáles no y por qué equipo. Solo se dicen los segmentos en los que algo cambiaría.
  Uno cuya última lectura buena dijo que no enruta (escaner.LecturaSNMP.enruta) no es el router de nadie: no frena
  nada. Si no lo dijo (o es de antes de guardarlo), frena como los demás.
  Lo que no se ha cambiado por cada equipo (Resultado.por_maquina: el segmento, lo leído que no se ha puesto, lo
  que tiene y por qué) lo guarda la ronda en su LecturaSNMP (puertas_sin_cambiar), para Lecturas SNMP y su ficha.
- LecturaSNMP.direcciones empieza sin guardar (None) en las lecturas que ya había (la migración que la añade no tiene
  de dónde sacarlas): de un equipo con una lectura buena de antes, pero ninguna después, no se saben. Cada lectura
  buena las guarda, aunque no tenga ninguna ([]: un switch solo de nivel 2 no es el router de nadie, y cuenta como
  los demás, con sus IPs del inventario). Si falla y su última lectura buena es de hace menos de
  PLAZO_SIN_DIRECCIONES (recien_leidos: justo después de actualizar, con un router parado un rato),
  además de frenar los segmentos de sus IPs del inventario no deja cambiar por otra ninguna puerta de enlace ya
  puesta: con HSRP o VRRP, la IP virtual escrita a mano pasaría a la IP propia del otro router (y, con los dos leídos,
  ya no se cambiaría: dos candidatas). Las vacías sí se ponen. Pasado ese plazo sin leerse bien, cuenta como los
  demás: uno que no vuelve a responder no frena para siempre las puertas de enlace de todos los segmentos.
- De un equipo sin leer del que solo se saben sus IPs del inventario (nunca se ha leído bien, o hace más del plazo)
  se frenan solo los segmentos de esas IPs, y el resultado lo dice: si comparte otro con otro router, hay que
  registrar su IP en ese segmento (o se sabrá al leerlo bien una vez).
- De un equipo sin leer del que no se sabe ninguna dirección (ni en el inventario ni de una lectura buena: uno
  nuevo que nunca se ha leído, sin su IP registrada) no se sabe de qué segmentos puede ser el router: no frena
  ninguno, y el resultado lo dice. Es lo que se elige perder: si fuera el otro router de un segmento con HSRP o VRRP,
  el leído pasaría por el único hasta que se registre su IP o se lea una vez; si frenara todos, un solo equipo nuevo
  con el perfil mal (o apagado) dejaría sin poner las puertas de enlace de todos los segmentos, ronda tras ronda.
- Sin guardar (guardar=False, la ronda simulada: lee_snmp --simular), lo mismo sin tocar nada: el resultado dice,
  segmento a segmento, lo que cambiaría (Resultado.simulado), y qué equipos cuentan.
"""
import ipaddress
from dataclasses import dataclass, field
from datetime import timedelta

import pghistory
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

AUTOR = 'SNMP'          # como conexiones/snmp.py
# un equipo sin leer con una lectura buena de hace menos que esto, pero sin sus direcciones guardadas (recien_leidos),
# no deja cambiar por otra ninguna puerta de enlace ya puesta
PLAZO_SIN_DIRECCIONES = timedelta(days=7)
# por qué no se ha cambiado un segmento por un equipo sin leer (Resultado.por_maquina): puede ser su router
# (saltados) o aún no se saben sus direcciones y su puerta de enlace cambiaría por otra (sin_reemplazar)
PUEDE_SER_SU_ROUTER, SIN_SUS_DIRECCIONES = 'puede_ser_su_router', 'sin_sus_direcciones'


def _y(cosas):
    """«a, b y c»."""
    cosas = list(cosas)
    return f'{", ".join(cosas[:-1])} y {cosas[-1]}' if len(cosas) > 1 else ''.join(cosas)


def _nombres(maquinas):
    return [f'«{n}»' for n in sorted({str(m) for m in maquinas})]


@dataclass
class Resultado:
    """Lo que ha hecho puertas_de_enlace()."""
    cambiados: list = field(default_factory=list)       # [(Segmento, motivo)]
    varias: list = field(default_factory=list)          # [(Segmento, [IPs candidatas])]: no se ha cambiado
    errores: list = field(default_factory=list)         # [(Segmento, por qué no se ha podido guardar)]
    sin_leer: list = field(default_factory=list)        # los equipos de red sin leer en la ronda
    # [(Segmento, [máquinas de sin_leer que pueden ser su router])]: algo cambiaría con lo leído y no se ha cambiado
    saltados: list = field(default_factory=list)
    # [(Segmento, [máquinas de recien_leidos])]: su puerta de enlace cambiaría por otra y no se ha cambiado
    sin_reemplazar: list = field(default_factory=list)
    recien_leidos: list = field(default_factory=list)   # de sin_leer, leídos bien hace poco sin guardar sus direcciones
    solo_inventario: list = field(default_factory=list)     # de sin_leer, solo con sus IPs del inventario
    sin_direcciones: list = field(default_factory=list)     # de sin_leer, sin ninguna dirección conocida: no frenan
    # {pk del segmento: (la puerta de enlace leída, su VLAN o None)} de los de saltados y sin_reemplazar: lo que se
    # habría puesto
    leidas: dict = field(default_factory=dict)
    # de los leídos con alguna dirección con su prefijo: los que enrutan (cuentan), los que dicen que no y los que no lo
    # dicen (no cuentan)
    enrutan: list = field(default_factory=list)
    no_enrutan: list = field(default_factory=list)
    sin_saber_si_enrutan: list = field(default_factory=list)
    # de sin_leer, los que en su última lectura buena no enrutaban: no frenan nada
    no_enrutan_sin_leer: list = field(default_factory=list)
    simulado: bool = False      # sin guardar: cambiados es lo que cambiaría

    @staticmethod
    def _por_equipos(pares):
        """{(nombres de las máquinas): [segmentos]} de [(Segmento, [máquinas])], por orden."""
        por_equipos = {}
        for s, maquinas in pares:
            por_equipos.setdefault(tuple(_nombres(maquinas)), []).append(s)
        return sorted(por_equipos.items())

    def lineas(self):
        """El resumen para la ronda, una frase por línea. Simulado, primero lo que cambiaría, segmento a segmento, y al
        final qué equipos cuentan."""
        partes = []
        if self.simulado:
            n = len(self.cambiados)
            partes.append('Puertas de enlace (simulado, no se guarda nada): ' + (
                f'cambiaría la puerta de enlace o la VLAN de {n} segmento{"s" if n != 1 else ""}.' if n else
                'no cambiaría la puerta de enlace ni la VLAN de ningún segmento.'))
            for s, motivo in self.cambiados:
                partes.append(f'{s}: pasaría a {_antes(s)}. {motivo}')
        for nombres, segmentos in self._por_equipos(self.saltados):
            varios = len(nombres) > 1
            partes.append(f'No se cambia la puerta de enlace de {_y(str(s) for s in segmentos)}: no se '
                          f'{"han" if varios else "ha"} podido leer {_y(nombres)}, que '
                          f'{"pueden" if varios else "puede"} ser su router.')
        for nombres, segmentos in self._por_equipos(self.sin_reemplazar):
            varios = len(nombres) > 1
            partes.append(f'No se cambia por otra la puerta de enlace de {_y(str(s) for s in segmentos)}: no se '
                          f'{"han" if varios else "ha"} podido leer {_y(nombres)}, que '
                          f'{"pueden" if varios else "puede"} ser su router, y no se saben aún sus direcciones.')
        if self.recien_leidos:
            nombres = _nombres(self.recien_leidos)
            varios = len(nombres) > 1
            dias = PLAZO_SIN_DIRECCIONES.days
            partes.append(f'De {_y(nombres)} no se saben aún sus direcciones (su última lectura buena no las '
                          f'guardó): hasta que se {"lean" if varios else "lea"} bien una vez, o pasen {dias} días '
                          f'desde esa lectura, no se cambia por otra ninguna puerta de enlace ya puesta; las vacías '
                          f'sí se ponen.')
        if self.solo_inventario:
            nombres = _nombres(self.solo_inventario)
            varios = len(nombres) > 1
            partes.append(f'De {_y(nombres)} (sin leer) solo se saben sus IPs del inventario: solo se dejan sin '
                          f'cambiar los segmentos de esas IPs. Si {"comparten" if varios else "comparte"} otro con '
                          f'otro router (HSRP o VRRP), registra en su máquina su IP en ese segmento.')
        if self.sin_direcciones:
            nombres = _nombres(self.sin_direcciones)
            varios = len(nombres) > 1
            partes.append(f'No se {"han" if varios else "ha"} podido leer {_y(nombres)} y no se sabe ninguna de sus '
                          f'direcciones (ni en el inventario ni de una lectura buena): no se sabe de qué segmentos '
                          f'{"pueden" if varios else "puede"} ser el router y no se deja sin cambiar ninguno.')
        if self.cambiados and not self.simulado:
            partes.append(f'Puerta de enlace o VLAN leída en {len(self.cambiados)} segmento'
                          f'{"s" if len(self.cambiados) != 1 else ""}.')
        for s, ips in self.varias:
            partes.append(f'{s}: {len(ips)} routers candidatos ({", ".join(ips)}), no se cambia su puerta de enlace.')
        for s, error in self.errores:
            partes.append(f'{s}: no se {"podría" if self.simulado else "ha podido"} guardar su puerta de enlace '
                          f'({error}).')
        if self.sin_saber_si_enrutan:
            nombres = _nombres(self.sin_saber_si_enrutan)
            varios = len(nombres) > 1
            partes.append(f'No se sabe si {"enrutan" if varios else "enruta"} {_y(nombres)} (no '
                          f'{"lo dicen" if varios else "lo dice"} por SNMP: ipForwarding de IP-MIB): sus direcciones '
                          f'no cuentan para las puertas de enlace.')
        if self.simulado:
            partes.append(self._cuentan())
        return partes

    def _cuentan(self):
        """Simulado: qué equipos cuentan para las puertas de enlace (los que enrutan, por su nombre) y cuántos no."""
        if self.enrutan:
            nombres = _nombres(self.enrutan)
            texto = f'Cuentan las direcciones de {_y(nombres)}, que {"enrutan" if len(nombres) > 1 else "enruta"}'
        else:
            texto = 'Ningún equipo leído con direcciones dice que enruta: no cuenta ninguno'
        if self.no_enrutan:
            n = len(self.no_enrutan)
            texto += f'; no cuentan las de {n} equipo{"s" if n != 1 else ""} que no {"enrutan" if n != 1 else "enruta"}'
        return f'{texto}.'

    def texto(self):
        """El resumen para la ronda ('' si no hay nada que decir)."""
        return ' '.join(self.lineas())

    def por_maquina(self):
        """{pk de la máquina: [lo que no se ha cambiado por ella]}, de saltados y sin_reemplazar, para su LecturaSNMP
        (puertas_sin_cambiar): por cada segmento, su pk y su red, la puerta de enlace y la VLAN leídas que no se han
        puesto, lo que tiene, por qué (PUEDE_SER_SU_ROUTER o SIN_SUS_DIRECCIONES) y las otras máquinas que también lo
        han frenado."""
        salida = {}
        for porque, pares in ((PUEDE_SER_SU_ROUTER, self.saltados), (SIN_SUS_DIRECCIONES, self.sin_reemplazar)):
            for s, maquinas in pares:
                puerta, vlan = self.leidas.get(s.pk, (None, None))
                for m in maquinas:
                    salida.setdefault(m.pk, []).append({
                        'segmento': s.pk, 'red': str(s.red), 'leida': str(puerta.ip) if puerta else '', 'vlan': vlan,
                        'tiene': _antes(s), 'porque': porque,
                        'con': [n for n in _nombres(maquinas) if n != f'«{m}»']})
        return salida


def _vlan(direccion, lectura):
    """La VLAN de la interfaz de esa dirección: por su nombre o, si es un puerto de acceso, su VLAN de acceso."""
    from escaner.snmp.lectura import vlan_de_la_interfaz
    interfaz = lectura.interfaces.get(direccion.interfaz) if direccion.interfaz is not None else None
    if interfaz is None:
        return None
    vlan = vlan_de_la_interfaz(interfaz.nombre)
    if vlan is None and interfaz.modo == 'acceso':
        vlan = interfaz.vlan_acceso
    return vlan if isinstance(vlan, int) and not isinstance(vlan, bool) and 1 <= vlan <= 4094 else None


def _candidatas(lecturas):
    """[(IPv4Interface, la máquina, su VLAN o None)] de las direcciones de los equipos leídos que dicen su prefijo."""
    salida = []
    for maquina, lectura in lecturas:
        for d in getattr(lectura, 'direcciones', None) or ():
            if d.prefijo is None:
                continue
            try:
                ip = ipaddress.IPv4Interface(f'{d.ip}/{d.prefijo}')
            except ValueError:
                continue
            salida.append((ip, maquina, _vlan(d, lectura)))
    return salida


def _ipv4(texto):
    try:
        ip = ipaddress.ip_interface(str(texto).strip()).ip
    except ValueError:
        return None
    return ip if ip.version == 4 else None


def _lo_que_se_sabe(maquinas):
    """(direcciones_conocidas(maquinas), {pk: (su última lectura buena, si guardó sus direcciones, si enrutaba)} de
    las que tienen LecturaSNMP), con una consulta de cada. Guardadas, aunque sean ninguna ([]); sin guardar, None. Si
    enrutaba: True, False o None (no lo dijo, o es de antes de guardarlo)."""
    from escaner.models import LecturaSNMP
    from maquinas.models import Maquina

    from .models import DireccionIP

    pks = [m.pk for m in maquinas]
    salida, lecturas = {pk: set() for pk in pks}, {}
    if not pks:
        return salida, lecturas
    textos = list(DireccionIP.objects.filter(maquina_id__in=pks).values_list('maquina_id', 'direccion'))
    textos += (Maquina.objects.filter(pk__in=pks, ip_principal__isnull=False)
               .values_list('pk', 'ip_principal__direccion'))
    for pk, lista, buena, enruta in (LecturaSNMP.objects.filter(maquina_id__in=pks)
                                     .values_list('maquina_id', 'direcciones', 'ultima_buena', 'enruta')):
        guardadas = isinstance(lista, list)
        textos += [(pk, t) for t in (lista if guardadas else ())]
        lecturas[pk] = (buena, guardadas, enruta)
    for pk, texto in textos:
        if (ip := _ipv4(texto)) is not None:
            salida[pk].add(ip)
    return salida, lecturas


def direcciones_conocidas(maquinas):
    """{pk de cada máquina: {IPv4Address}}: sus IPs del inventario (las DireccionIP de la máquina y su IP principal, de
    cualquier VRF: el equipo no dice de cuál es cada dirección) y las direcciones de su última lectura buena
    (escaner.LecturaSNMP.direcciones, que una lectura con error no cambia)."""
    return _lo_que_se_sabe(maquinas)[0]


def segmentos_de(textos):
    """{texto: Segmento} de direcciones guardadas como texto (LecturaSNMP.direcciones: «10.0.10.1/24», o la IP sola):
    el segmento más pequeño de la tabla global en el que cae cada una (el equipo no dice de qué VRF es cada una), con
    una consulta para todas. Las que no caen en ninguno (o no se entienden) no salen."""
    from .models import Segmento

    ips = {}
    for texto in textos:
        try:
            ips[texto] = ipaddress.ip_interface(str(texto).strip()).ip
        except ValueError:
            continue
    if not ips:
        return {}
    por_red = {}        # {(versión, prefijo): {número de la red: segmento}}
    for s in Segmento.objects.filter(vrf__isnull=True, red__contiene_alguna=sorted(set(ips.values()), key=str)):
        por_red.setdefault((s.red.version, s.red.prefixlen), {})[int(s.red.network_address)] = s
    salida = {}
    for texto, ip in ips.items():
        n, bits = int(ip), ip.max_prefixlen
        # del prefijo más largo al más corto: el primero en el que cae es el más pequeño
        for version, largo in sorted(por_red, key=lambda k: -k[1]):
            if version == ip.version and (s := por_red[version, largo].get(n >> (bits - largo) << (bits - largo))):
                salida[texto] = s
                break
    return salida


def pueden_ser_su_router(segmento, maquinas, conocidas):
    """De esas máquinas (sin leer), las que pueden ser el router del segmento: con una dirección conocida
    (direcciones_conocidas) dentro de él, o que es su puerta de enlace."""
    puerta = segmento.puerta_enlace.ip if segmento.puerta_enlace else None
    return [m for m in maquinas if any(ip in segmento.red or ip == puerta for ip in conocidas.get(m.pk, ()))]


def _antes(segmento):
    puerta = str(segmento.puerta_enlace.ip) if segmento.puerta_enlace else 'sin puerta de enlace'
    return f'{puerta}, VLAN {segmento.vlan}' if segmento.vlan else f'{puerta}, sin VLAN'


def _con_prefijo(lectura):
    """Si la lectura tiene alguna dirección con su prefijo (las que pueden ser la puerta de enlace de un segmento)."""
    return any(d.prefijo is not None for d in getattr(lectura, 'direcciones', None) or ())


def puertas_de_enlace(lecturas, ahora=None, sin_leer=(), guardar=True):
    """lecturas = [(máquina, lectura.Lectura)] de los equipos leídos en la ronda. Pone la puerta de enlace y la VLAN de
    cada segmento con una sola candidata de los que enrutan (ver arriba). ahora: cuándo se leyó (lo que guarda el
    historial es cuándo se guarda). sin_leer = los equipos de red de la ronda que no se han podido leer: no cambian los
    segmentos de los que pueden ser el otro router (HSRP o VRRP: el que sí se ha leído parecería el único), por sus
    direcciones conocidas; de uno leído bien hace poco sin sus direcciones guardadas, tampoco ninguna puerta de enlace
    ya puesta por otra; de uno sin ninguna, ninguno; de uno que en su última lectura buena no enrutaba, ninguno (ver
    arriba). guardar=False: no guarda nada, dice lo que cambiaría (Resultado.simulado). Devuelve un Resultado."""
    from .models import Segmento
    from .ocupacion import marca_contenedores

    r = Resultado(sin_leer=list(sin_leer), simulado=not guardar)
    conocidas, de_su_lectura = _lo_que_se_sabe(r.sin_leer)
    desde = (ahora or timezone.now()) - PLAZO_SIN_DIRECCIONES
    # los que pueden ser el otro router de un segmento: no el que, en su última lectura buena, no enrutaba
    r.no_enrutan_sin_leer = [m for m in r.sin_leer if de_su_lectura.get(m.pk, (None, False, None))[2] is False]
    pueden_frenar = [m for m in r.sin_leer if m not in r.no_enrutan_sin_leer]
    for m in pueden_frenar:
        buena, guardadas, _ = de_su_lectura.get(m.pk, (None, False, None))
        if guardadas:
            continue
        if buena is not None and buena >= desde:
            r.recien_leidos.append(m)
        elif conocidas[m.pk]:
            r.solo_inventario.append(m)
        else:
            # sin ninguna dirección conocida no frena nada: mejor que frenar todos los segmentos (ver arriba)
            r.sin_direcciones.append(m)
    # solo cuentan los que enrutan (ver arriba); de los demás con alguna dirección que podría contar, se dice
    cuentan = []
    for maquina, lectura in lecturas:
        enruta = getattr(lectura, 'enruta', None)
        if enruta is True:
            cuentan.append((maquina, lectura))
        if _con_prefijo(lectura):
            (r.enrutan if enruta is True else r.no_enrutan if enruta is False else r.sin_saber_si_enrutan).append(
                maquina)
    candidatas = _candidatas(cuentan)
    if not candidatas:
        return r
    segmentos = [s for s in marca_contenedores(list(Segmento.objects.filter(vrf__isnull=True)))
                 if isinstance(s.red, ipaddress.IPv4Network) and not s.es_contenedor]
    por_segmento = {}
    for ip, maquina, vlan in candidatas:
        if ip.network.prefixlen >= 31:
            continue            # una /31 o /32 de gestión no es la puerta de enlace de nadie
        for s in segmentos:
            if ip.network == s.red and ip.ip not in (s.red.network_address, s.red.broadcast_address):
                por_segmento.setdefault(s.pk, (s, []))[1].append((ip, maquina, vlan))
    for s, lista in sorted(por_segmento.values(), key=lambda x: x[0].red):
        ips = sorted({ip.ip for ip, _, _ in lista})
        if len(ips) > 1:
            r.varias.append((s, [str(ip) for ip in ips]))
            continue
        ip, maquina, _ = lista[0]
        vlans = {v for _, _, v in lista if v is not None}
        vlan = vlans.pop() if len(vlans) == 1 else None
        puerta = ipaddress.ip_interface(f'{ip.ip}/{s.red.prefixlen}')
        nueva_puerta = s.puerta_enlace != puerta
        nueva_vlan = vlan is not None and s.vlan != vlan
        if not (nueva_puerta or nueva_vlan):
            continue
        # solo lo que cambiaría: un segmento que ya está como lo leído no sale
        if frenan := pueden_ser_su_router(s, pueden_frenar, conocidas):
            r.saltados.append((s, frenan))
            r.leidas[s.pk] = (puerta, vlan)
            continue
        if nueva_puerta and s.puerta_enlace and r.recien_leidos:
            r.sin_reemplazar.append((s, list(r.recien_leidos)))
            r.leidas[s.pk] = (puerta, vlan)
            continue
        routers = ', '.join(f'«{m}»' for m in sorted({str(m) for _, m, _ in lista}))
        motivo = f'Leída en {routers} (antes {_antes(s)}).'
        s.puerta_enlace = puerta
        if nueva_vlan:
            s.vlan = vlan
        try:
            if not guardar:
                s.full_clean()          # lo que no se podría guardar, también simulando: sin tocar la base
            else:
                with transaction.atomic(), pghistory.context(usuario=AUTOR, motivo=motivo[:500]):
                    s.full_clean()
                    s.save()
        except ValidationError as e:
            r.errores.append((s, '; '.join(e.messages)))
            continue
        r.cambiados.append((s, motivo))
    return r
