"""
Revisar un equipo descubierto: lo que hacen los botones de su ficha. Solo ellos ponen el estado, el motivo, la máquina
y quién lo revisó y cuándo.

- «Dar de alta»: una máquina nueva con lo detectado (el formulario de alta sale relleno: iniciales_del_alta), con
  el fabricante y el modelo que no existen creados al guardar, con aviso; la MAC y la IP se le añaden; si lo vio un
  hipervisor, se propone virtual, alojada en él; Origen del alta = Descubrimiento. Todo o nada.
- «Asociar» a una máquina que ya existe: la MAC suelta pasa a ella y la IP es suya; la IP pasa a ser la principal
  solo si la máquina no tenía ninguna, y una IP en «Conflicto de IP» se queda así (lo gestiona el escáner), pero
  apuntando que al acabar el conflicto vuelva a «Asignada». Si la MAC o la IP ya son de otra máquina, no se cambia nada
  y se dice por qué.
- «Ignorar» pide el motivo; los ignorados tienen «Volver a pendientes» y también se pueden dar de alta o asociar.
- Dar de alta, asociar o ignorar revisa también sus avisos del escáner sin revisar (Aviso.equipo_descubierto).
- Permisos: todo pide cambiar equipos descubiertos; dar de alta, además, crear máquinas, y asociar, cambiarlas; y
  lo que se hace con la MAC y la IP pide sus permisos (crear o cambiar MACs, cambiar IPs).
"""
import pghistory
from django.db import transaction
from django.utils import timezone

from .models import EquipoDescubierto, EstadoDescubierto

# los que se pueden revisar (dar de alta, asociar): los pendientes y los ignorados
SE_REVISAN = (EstadoDescubierto.PENDIENTE, EstadoDescubierto.IGNORADO)
PERMISO_REVISAR = 'descubrimiento.change_equipodescubierto'
PERMISO_DAR_DE_ALTA = 'maquinas.add_maquina'
PERMISO_ASOCIAR = 'maquinas.change_maquina'


class NoSePuede(Exception):
    """No se ha cambiado nada, y el texto dice por qué."""


def se_revisa(equipo):
    """¿Se puede dar de alta o asociar? Solo un pendiente o un ignorado: uno dado de alta o asociado ya tiene su
    máquina (vuelve solo a pendiente si esa máquina deja de tenerlo)."""
    return equipo.estado in SE_REVISAN


def ya_revisado(equipo):
    """El texto de por qué ya no se puede revisar."""
    return (f'«{equipo}» ya está {equipo.get_estado_display().lower()}: no hay nada que revisar. Si su máquina deja de '
            f'tenerlo, vuelve solo a pendiente.')


def es_hipervisor(maquina):
    """Una máquina física en la que corren virtuales: de la categoría «Hipervisor», de un clúster o con virtuales
    alojadas."""
    if maquina is None or maquina.tipo != 'fisica':
        return False
    if maquina.cluster_id or (maquina.categoria_id and maquina.categoria.nombre.strip().lower() == 'hipervisor'):
        return True
    return maquina.alojadas.exists()


def _mac(equipo):
    from maquinas.models import MAC
    return MAC.objects.filter(direccion=equipo.mac).select_related('maquina').first() if equipo.mac else None


def que_pide(equipo, maquina=None, usuario=None):
    """
    Comprueba que la MAC y la IP del equipo pueden pasar a la máquina (None: la que se va a dar de alta) sin quitárselas
    a otra, y que el usuario puede hacer lo que eso supone. Devuelve la MAC registrada (o None). NoSePuede si no.
    """
    mac = _mac(equipo)
    suya = maquina.pk if maquina is not None else None
    if mac is not None and mac.maquina_id and mac.maquina_id != suya:
        raise NoSePuede(f'La MAC {mac} ya es de «{mac.maquina}»: no se cambia nada. Si es de esa máquina, asócialo a '
                        f'ella.')
    ip = equipo.ip
    if ip is not None and ip.maquina_id and ip.maquina_id != suya:
        raise NoSePuede(f'La IP {ip} ya es de «{ip.maquina}»: no se cambia nada.')
    if usuario is not None:
        faltan = []
        if equipo.mac and mac is None and not usuario.has_perm('maquinas.add_mac'):
            faltan.append('añadir MACs')
        elif mac is not None and mac.maquina_id is None and not usuario.has_perm('maquinas.change_mac'):
            faltan.append('cambiar MACs')
        cambia_la_ip = ip is not None and (suya is None or ip.maquina_id != suya)
        if cambia_la_ip and not usuario.has_perm('red.change_direccionip'):
            faltan.append('cambiar direcciones IP')
        if faltan:
            raise NoSePuede(f'No tienes permiso para {" ni ".join(faltan)}: no se cambia nada.')
    return mac


def lo_que_pasa(equipo, maquina=None, alta=False):
    """Lo que va a pasar con la MAC y la IP al darlo de alta (alta=True) o al asociarlo a una máquina (la elegida, o
    None si todavía no se ha elegido): una lista de textos, para enseñarlo antes en la página."""
    from red.models import EstadoIP
    textos = []
    mac = _mac(equipo)
    if equipo.mac:
        bonita = str(equipo.mac).upper()
        if mac is None:
            textos.append(f'Se le añade la MAC {bonita}.')
        elif mac.maquina_id is None:
            textos.append(f'La MAC {bonita}, que estaba registrada sin máquina, pasa a ser suya.')
        elif maquina is not None and mac.maquina_id == maquina.pk:
            textos.append(f'La MAC {bonita} ya es suya.')
        elif not alta:
            textos.append(f'La MAC {bonita} ya es de «{mac.maquina}»: solo se puede asociar a ella.')
    ip = equipo.ip
    if ip is None:
        return textos
    if maquina is not None and ip.maquina_id == maquina.pk:
        textos.append(f'La IP {ip} ya es suya.')
    elif ip.estado == EstadoIP.CONFLICTO:
        textos.append(f'La IP {ip} pasa a ser suya, pero se queda en «Conflicto de IP» mientras el escáner lo vea; al '
                      f'acabar el conflicto, pasa a Asignada.')
    else:
        textos.append(f'La IP {ip} pasa a ser suya, en Asignada.')
    if alta:
        textos.append(f'La IP {ip} es su IP principal.')
    elif maquina is None:
        textos.append(f'Si la máquina no tiene IP principal, la IP {ip} pasa a serlo; si ya tiene una, se queda la '
                      f'suya.')
    elif maquina.ip_principal_id and maquina.ip_principal_id != ip.pk:
        textos.append(f'Su IP principal sigue siendo {maquina.ip_principal}.')
    elif not maquina.ip_principal_id:
        textos.append(f'No tiene IP principal: la IP {ip} pasa a serlo.')
    return textos


def _lleva(equipo, maquina, mac):
    """La MAC y la IP del equipo pasan a la máquina (ya comprobado con que_pide). Devuelve los avisos."""
    from escaner.models import IPEnConflicto
    from maquinas.models import MAC, Maquina
    from red.models import EstadoIP
    avisos = []
    if equipo.mac:
        mac = mac or MAC(direccion=equipo.mac)
        if mac.maquina_id != maquina.pk:
            nueva = mac.pk is None
            mac.maquina = maquina
            mac.full_clean()
            mac.save()
            avisos.append(f'Se le ha añadido la MAC {mac}.' if nueva else
                          f'La MAC {mac}, que estaba registrada sin máquina, ahora es suya.')
    ip = equipo.ip
    if ip is not None:
        if ip.maquina_id != maquina.pk:
            ip.maquina = maquina
            if ip.estado == EstadoIP.CONFLICTO:
                # se queda en conflicto (lo quita el escáner, que lo sigue viendo) y vuelve a Asignada al acabar;
                # el escáner solo ve la tabla global
                if ip.vrf_id is None:
                    IPEnConflicto.objects.filter(ip=str(ip.direccion.ip)).update(estado_anterior=EstadoIP.ASIGNADA)
                avisos.append(f'La IP {ip} es suya, pero se queda en «Conflicto de IP» mientras el escáner lo vea; al '
                              f'acabar el conflicto, pasa a Asignada.')
            else:
                ip.estado = EstadoIP.ASIGNADA
            ip.full_clean()
            ip.save()
            # una IP sin máquina no es la principal de nadie (por si acaso: la principal es una por IP)
            Maquina.objects.filter(ip_principal=ip).exclude(pk=maquina.pk).update(ip_principal=None)
        if maquina.ip_principal_id is None:
            maquina.ip_principal = ip
            maquina.save(update_fields=['ip_principal', 'modificado'])
            avisos.append(f'La IP {ip} es su IP principal.')
        elif maquina.ip_principal_id != ip.pk:
            avisos.append(f'Su IP principal sigue siendo {maquina.ip_principal}: la IP {ip} es una más.')
    return avisos


def _marca(equipo, estado, usuario, maquina=None, motivo=''):
    """Lo revisado (dado de alta, asociado o ignorado), con sus avisos del escáner sin revisar (el B o el A de su alta
    en Revisar, el U de la tabla de MACs): quedan revisados con él, «<quien> (al revisar el equipo descubierto)».
    Volver a pendientes no los reabre."""
    ahora = timezone.now()
    equipo.estado, equipo.maquina, equipo.motivo = estado, maquina, motivo
    equipo.revisado_por, equipo.revisado = usuario, ahora
    equipo.save()
    quien = (usuario.get_full_name() or usuario.username) if usuario is not None else 'Alguien'
    equipo.avisos.filter(revisado__isnull=True).update(
        revisado=ahora, revisado_por=f'{quien} (al revisar el equipo descubierto)'[:150])


def _bloquea(equipo):
    """Lo vuelve a leer, bloqueado hasta el final de la transacción (que no lo revisen dos a la vez ni lo cambie a la
    vez el descubrimiento)."""
    return EquipoDescubierto.objects.select_for_update(of=('self',)).select_related('ip', 'maquina').get(pk=equipo.pk)


def da_de_alta(equipo, formulario, usuario):
    """La máquina del formulario de alta (formularios.DarDeAltaFormulario, ya validado), con el fabricante y el
    modelo que haya que crear, y la MAC y la IP del equipo. Todo o nada. Devuelve (máquina, avisos). NoSePuede si su
    MAC o su IP ya son de otra máquina, si falta un permiso o si ya está revisado."""
    from importacion.reglas import crea_nuevo
    from maquinas.models import Fabricante, OrigenAlta

    from .probar import PERMISO, confirma_destino
    with transaction.atomic(), pghistory.context(motivo=f'Dado de alta desde el descubrimiento («{equipo}»)'):
        equipo = _bloquea(equipo)
        if not se_revisa(equipo):
            raise NoSePuede(ya_revisado(equipo))
        mac = que_pide(equipo, None, usuario)
        avisos = []
        maquina = formulario.save(commit=False)
        nuevo = formulario.nuevo
        if nuevo is not None:
            habia_fabricante = Fabricante.objects.filter(nombre__iexact=nuevo.fabricante).exists()
            maquina.modelo = crea_nuevo(nuevo)
            if not habia_fabricante:
                avisos.append(f'Se ha creado el fabricante «{maquina.modelo.fabricante}».')
            avisos.append(f'Se ha creado el modelo «{maquina.modelo}».')
        elif formulario.modelo_del_catalogo is not None:
            maquina.modelo = formulario.modelo_del_catalogo
        maquina.origen_alta = OrigenAlta.DESCUBRIMIENTO
        maquina.save()
        formulario.save_m2m()
        avisos += _lleva(equipo, maquina, mac)
        if maquina.perfil_de_acceso_id and usuario.has_perm(PERMISO):
            # su perfil lo ha puesto la administración (a los demás el formulario no los deja), con la IP principal que
            # acaba de recibir: ese es su destino (Maquina.save confirmó el de antes de tenerla), como en la importación
            confirma_destino(maquina)
        _marca(equipo, EstadoDescubierto.DADO_DE_ALTA, usuario, maquina)
    return maquina, avisos + formulario.avisos


def asocia(equipo, maquina, usuario):
    """Lo asocia a una máquina que ya existe. Devuelve los avisos; NoSePuede si su MAC o su IP ya son de otra
    máquina, si falta un permiso o si ya está revisado (y entonces no se cambia nada)."""
    from maquinas.models import Maquina
    with transaction.atomic(), pghistory.context(motivo=f'Asociado desde el descubrimiento («{equipo}»)'):
        equipo = _bloquea(equipo)
        if not se_revisa(equipo):
            raise NoSePuede(ya_revisado(equipo))
        maquina = Maquina.objects.select_for_update(of=('self',)).select_related('ip_principal').get(pk=maquina.pk)
        mac = que_pide(equipo, maquina, usuario)
        avisos = _lleva(equipo, maquina, mac)
        _marca(equipo, EstadoDescubierto.ASOCIADO, usuario, maquina)
    return avisos


def ignora(equipo, motivo, usuario):
    """Lo ignora con su motivo (obligatorio). NoSePuede si no es un pendiente."""
    motivo = ' '.join((motivo or '').split())
    if not motivo:
        raise NoSePuede('Di por qué se ignora: es lo que verá quien lo revise después.')
    with transaction.atomic(), pghistory.context(motivo=f'Ignorado: {motivo}'[:500]):
        equipo = _bloquea(equipo)
        if equipo.estado != EstadoDescubierto.PENDIENTE:
            raise NoSePuede(f'«{equipo}» ya está {equipo.get_estado_display().lower()}: solo se ignora uno pendiente.')
        _marca(equipo, EstadoDescubierto.IGNORADO, usuario,
               motivo=motivo[:EquipoDescubierto._meta.get_field('motivo').max_length])
    return equipo


def vuelve_a_pendientes(equipo, usuario):
    """Un ignorado vuelve a la cola, sin motivo ni revisión (el historial los guarda). NoSePuede si no está
    ignorado."""
    with transaction.atomic(), pghistory.context(motivo='Vuelve a pendientes'):
        equipo = _bloquea(equipo)
        if equipo.estado != EstadoDescubierto.IGNORADO:
            raise NoSePuede(f'«{equipo}» no está ignorado: no hay nada que deshacer.')
        equipo.estado, equipo.motivo, equipo.maquina = EstadoDescubierto.PENDIENTE, '', None
        equipo.revisado_por = equipo.revisado = None
        equipo.save()
    return equipo


def iniciales_del_alta(equipo):
    """Con qué sale relleno el formulario de la máquina nueva: el nombre, el nº de serie (sin los de relleno), el
    sistema operativo del catálogo que casa con lo detectado (si no casa con ninguno, vacío; se elige a mano) y
    el modelo (el del catálogo o, si no está, el fabricante y el modelo para crearlos al guardar); si lo vio un
    hipervisor, virtual y alojada en él."""
    from maquinas.catalogo import sistema_operativo
    from maquinas.models import Modelo

    from .catalogo import calcula, serie_util
    c = calcula([equipo])[equipo.pk]
    datos = {'tipo': 'fisica', 'nombre': equipo.nombre, 'num_serie': serie_util(equipo.num_serie)}
    so = sistema_operativo(equipo.sistema_detectado) if (equipo.sistema_detectado or '').strip() else None
    if so is not None:
        datos['sistema_operativo'] = so.pk
    if es_hipervisor(equipo.visto_por):
        datos.update(tipo='virtual', host=equipo.visto_por.pk, cluster=equipo.visto_por.cluster_id)
    elif equipo.modelo_detectado:
        fabricante = c.fabricante
        modelo = (Modelo.objects.filter(fabricante=fabricante, nombre__iexact=equipo.modelo_detectado).first()
                  if fabricante is not None else None)
        if modelo is not None:
            datos['modelo'] = modelo.pk
        else:
            datos['fabricante_nuevo'] = fabricante.nombre if fabricante is not None else equipo.fabricante_detectado
            datos['modelo_nuevo'] = equipo.modelo_detectado
    return {k: v for k, v in datos.items() if v not in (None, '')}
