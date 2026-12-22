"""
La lectura SNMP periódica (manage.py lee_snmp, que el contenedor lecturas lanza cada «Minutos entre consultas SNMP» de
Ajustes: manage.py lecturas_snmp): una ronda lee todos los equipos que se leen por SNMP o por la API de un cortafuegos
y guarda lo leído.

- Qué se lee (que_leer()): las máquinas con un perfil de acceso de SNMP o de la API de un cortafuegos, sin «Excluir
  del descubrimiento» y no retiradas (Maquina.perfil_de_acceso y Maquina.RETIRADOS).
- Los cortafuegos de un perfil de API (escaner/api_panos.py) van en la misma ronda, con el mismo candado, a la vez que
  los demás (cada uno en un hilo: su cliente no es asíncrono): su sistema, sus interfaces, sus direcciones y su tabla
  ARP, que se guardan como los de un router leído por SNMP (aplica.aplica_lectura con aplica.API: su tabla ARP, a la
  cola con la fuente «API: tabla ARP», con sus propias direcciones fuera, y en las MACs vistas de sus puertos).
- Dónde: en su IP principal o, si no tiene, por su nombre (descubrimiento/probar.donde), y solo si es el destino que
  dejó quien puede cambiar los perfiles (probar.comprueba_destino: si lo ha cambiado otro, no se le manda nada hasta
  que se confirme en Lecturas SNMP); un cortafuegos de la API con el perfil sin la huella de su certificado, solo en
  su IP principal de la red de dentro (probar.donde_api: si no, no se le manda nada). Con las credenciales del
  perfil: si no se pueden leer (falta la clave de cifrado del servidor, o se guardaron con otra), el equipo se queda
  con ese error y no se le manda nada.
- Cómo: los equipos se leen a la vez (CONCURRENTES como mucho), y cada uno tiene LIMITE segundos para acabar (los de
  la API, en su hilo, con su propio plazo un poco antes, PLAZO_API: su hilo acaba, no se queda colgado). A los
  equipos de red (los que snmp.aplica.es_para_apuntar da por buenos) se les leen la tabla de MACs, los vecinos, la
  tabla ARP y sus direcciones; a los demás, solo el sistema y el software instalado.
- Después, lo leído de cada equipo se guarda de uno en uno (snmp.aplica.aplica_lectura, fuera de cualquier
  pghistory.context: cada paso firma lo suyo): si uno falla, se queda con su error y los demás siguen. También los
  datos [auto] de la propia máquina (sistema operativo, modelo, nº de serie y memoria), con los catálogos leídos una
  vez por ronda.
- Cada equipo deja su LecturaSNMP: la última lectura, el error o, si fue bien, la última buena, cuánto se leyó (del
  software, cuántos programas se han apuntado en la máquina y, si leyó entera su tabla, cuándo: software_leido;
  snmp/software.py) y sus propias direcciones.
- Los errores de configuración (sin perfil, un destino sin confirmar, un perfil con un tipo que no se puede usar o al
  que le falta algo, claves del perfil que no se pueden descifrar, un cortafuegos con el perfil sin huella fuera de su
  IP principal de la red de dentro, credenciales de SNMP v3 o clave de API que el equipo no acepta, un certificado del
  cortafuegos que no es el de la huella del perfil o no se puede comprobar: que_corregir) no se arreglan solos en la
  ronda siguiente:
  Equipo.configuracion, con lo que hay que corregir (Equipo.corregir). La orden los da como avisos, y su LecturaSNMP
  los guarda así (configuracion y corregir): «Aviso de configuración» en Lecturas SNMP, en la ficha de la máquina y en
  la del perfil, distinto de los errores.
- Al acabar una ronda entera (sin un equipo suelto), se ponen la puerta de enlace y la VLAN de los segmentos con las
  direcciones de los equipos leídos que enrutan, también de los que no se ha podido guardar lo leído
  (red/snmp.puertas_de_enlace: con un equipo suelto no se sabría si hay otro router en el mismo segmento; por lo mismo,
  un equipo de red que no se ha podido leer deja sin cambiar los segmentos de los que puede ser el router, por sus IPs
  del inventario y las direcciones de su última lectura buena, salvo si esa lectura dijo que no enruta; lo que no se
  ha cambiado por cada uno se guarda en su LecturaSNMP, puertas_sin_cambiar, y lo de la ronda anterior se quita), y se
  borran las LecturaSNMP de las máquinas que ya no se leen: la página «Lecturas SNMP» no enseña estados viejos.
  Simulando, solo se dice lo que cambiaría, segmento a segmento (self.puertas, sin guardar nada).
- Al final de cada ronda que guarda (también la de un equipo suelto), se quitan del catálogo los programas que dio de
  alta la lectura y ya no están en ninguna máquina (software.quita_huerfanos), con el candado de la ronda. Simulando,
  cuántos se darían de alta y cuántos se quitarían (software.huerfanos_previstos).
- Al final de cada ronda (también la de un equipo suelto), el Visto por última vez de las máquinas y su paso entre
  Activa y Apagada (escaner/vivas.al_dia).
- simular: lee y no guarda nada. De cada equipo leído dice lo que cambiaría en su máquina (sistema operativo, modelo,
  nº de serie y memoria, con lo de antes y lo de después) y lo que se daría de alta en los catálogos
  (aplica.simula_sistema, en una transacción que se deshace; en los servidores, también su software:
  software.planifica); de una ronda entera, también la puerta de enlace y la VLAN que cambiarían en cada segmento
  (red/snmp.puertas_de_enlace sin guardar): para verlo antes de la primera ronda.

La aplicación solo lee los equipos (cliente.py: GET, GETNEXT y GETBULK; api_panos.py: tres órdenes «show»).
"""
import asyncio
import re
import time
from dataclasses import dataclass, replace

from django.utils import timezone

from .. import api_panos
from . import aplica, cliente
from .aplica import Catalogos, aplica_lectura, es_para_apuntar
from .lectura import AVISO_MLT

CONCURRENTES = 8            # equipos que se leen a la vez
# pg_advisory_lock de sesión: una lectura que guarda cada vez (manage.py lee_snmp; la periódica o una lanzada a mano).
# Los demás candados de la base, en nucleo/management/commands/limpieza_diaria.py
CANDADO = 7203104
LIMITE = 300                # segundos que tiene cada equipo para acabar de leerse
# el plazo de un cortafuegos de la API (api_panos.Acceso.plazo): el hilo en el que se lee acaba antes del LIMITE, con
# las esperas y los reintentos que tenga su perfil
PLAZO_API = LIMITE - 10
# los caracteres de control (un salto de línea, el ESC de una secuencia de escape...) y los separadores de línea de
# Unicode: en la línea de un equipo van escritos como en Python («\n», «\x1b»). Lo que dice el equipo (el nombre de
# un puerto en un aviso, el texto de un error) no parte la línea en varias, que en docker compose logs y en el syslog
# parecerían escritas por la aplicación, ni manda secuencias de escape a la terminal
CONTROL = re.compile(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]')
# los avisos de la lectura en la línea de un equipo: como mucho, estos bytes (los demás, contados). Un VOSS da uno por
# cada MLT con MACs en cada ronda, y con unas decenas la línea pasaba de los 8096 bytes que el rsyslog del servidor
# manda al syslog interno (rsyslog-bastionado.conf): se cortaba a medio aviso, sin lo guardado
TOPE_AVISOS = 3000


def una_linea(texto):
    """El texto en una sola línea: sus caracteres de control (CONTROL), escritos como en Python. Para la línea de cada
    equipo de lee_snmp (Equipo.texto) y para lo que da el equipo en manage.py snmp."""
    return CONTROL.sub(lambda m: m.group().encode('unicode_escape').decode('ascii'), str(texto))


def leibles(maquinas):
    """De esas máquinas, las que el descubrimiento puede leer: sin «Excluir del descubrimiento» y no retiradas."""
    from maquinas.models import Maquina
    return maquinas.filter(excluir_descubrimiento=False).exclude(Maquina.RETIRADOS)


def que_leer():
    """Las máquinas que se leen: con un perfil de acceso de SNMP o de la API de un cortafuegos, sin «Excluir del
    descubrimiento» y no retiradas."""
    from descubrimiento.models import SE_LEEN
    from maquinas.models import Maquina
    return (leibles(Maquina.objects.filter(perfil_de_acceso__tipo__in=list(SE_LEEN)))
            .select_related('perfil_de_acceso', 'ip_principal', 'categoria').order_by('nombre'))


def perfil_de(maquina):
    """El perfil de acceso de la máquina."""
    return maquina.perfil_de_acceso


@dataclass
class Equipo:
    """Un equipo de la ronda: lo que se lee, cómo fue y lo que se guardó."""
    maquina: object
    perfil: object
    donde: str = ''
    de_red: bool = False
    credenciales: object = None     # cliente.Credenciales o, por la API, api_panos.Acceso
    metodo: str = 'snmp'            # 'snmp' o 'api' (escaner.models.MetodoLectura)
    lectura: object = None          # lectura.Lectura, si se ha leído
    error: str = ''
    configuracion: bool = False     # el error es de su configuración, no de la red: un aviso (de_configuracion)
    corregir: str = ''              # en un aviso de configuración, lo que hay que corregir (que_corregir)
    segundos: float = 0
    resumen: object = None          # aplica.Resumen, si se ha guardado
    prevision: str = ''             # simulando: lo que cambiaría en su máquina y en los catálogos (aplica.simula_sistema)
    plan: object = None             # simulando: lo que se haría con su software (software.Plan)

    @property
    def partes(self):
        """Lo que se le lee: a uno de red, sus tablas; a los demás, el sistema y el software."""
        if self.de_red:
            return {'macs': True, 'vecinos': True, 'arp': True, 'direcciones': True, 'software': False}
        return {'macs': False, 'vecinos': False, 'arp': False, 'direcciones': False, 'software': True}

    def numeros(self):
        """Cuánto se ha leído: {campo de LecturaSNMP: n}. Del software, los programas apuntados en la máquina."""
        lec = self.lectura
        return {'puertos': len(lec.puertos()), 'macs': len(lec.macs), 'vecinos': len(lec.vecinos),
                'arp': len(lec.arp), 'software': self.resumen.programas if self.resumen is not None else 0}

    def texto(self):
        """La línea de la orden: una sola, sin caracteres de control (CONTROL)."""
        return una_linea(self._linea())

    def _linea(self):
        if self.error:
            corregir = f' Qué corregir: {self.corregir}.' if self.configuracion and self.corregir else ''
            return f'{self.maquina.nombre} ({self.donde}): {self.error}{corregir}'
        n, lec, r = self.numeros(), self.lectura, self.resumen
        if self.metodo == 'api':
            partes = [f'{self.maquina.nombre} ({self.donde}), {self.segundos:.1f} s, por la API: {n["puertos"]} '
                      f'puertos, {len(lec.direcciones)} direcciones propias y {n["arp"]} entradas ARP leídas.']
            partes += [r.texto()] if r is not None else []
        else:
            partes = [f'{self.maquina.nombre} ({self.donde}), {self.segundos:.1f} s: {n["puertos"]} puertos, '
                      f'{n["macs"]} MACs, {n["vecinos"]} vecinos, {n["arp"]} entradas ARP y {len(lec.software)} '
                      f'programas leídos.']
            if r is not None and r.de_red:
                partes.append(r.texto())
            elif r is not None and r.software is not None and r.software.texto():
                partes.append(r.software.texto())
            if r is not None and not r.de_red and r.datos:
                partes.append(r.texto_datos())
        # lo que la lectura ha tenido que decir (lo que no se ha podido leer: una VLAN, una parte con un valor raro;
        # las MACs de un MLT de un VOSS en uno de sus puertos...), detrás de lo guardado: en la línea de la lectura
        # periódica, como por la API
        partes += self._avisos(lec.avisos)
        return ' '.join(partes + ([self.prevision] if self.prevision else []))

    @staticmethod
    def _avisos(avisos):
        """Los avisos de la lectura que caben en TOPE_AVISOS bytes (como van en la línea: una_linea), con los de los
        MLT al final (son del día a día de un VOSS, no algo que no se ha podido leer); de los que no caben, cuántos son
        (todos, al final de manage.py snmp)."""
        lista = sorted(avisos, key=lambda a: str(a).startswith(AVISO_MLT))
        salida, usados = [], 0
        for i, aviso in enumerate(lista):
            frase = _frase(aviso)
            usados += len(una_linea(frase).encode()) + 1
            if usados > TOPE_AVISOS:
                resto = len(lista) - i
                salida.append(f'Y {resto} aviso{"s" if resto != 1 else ""} más (todos, al final de manage.py snmp).')
                break
            salida.append(frase)
        return salida


def _frase(texto):
    texto = str(texto).strip()
    texto = f'{texto[:1].upper()}{texto[1:]}'
    return texto if texto.endswith(('.', '?', '!')) else f'{texto}.'


# lo que hay que corregir en un aviso de configuración (Lecturas SNMP, la ficha de la máquina y la del perfil)
SIN_PERFIL = 'ponle a la máquina un perfil de acceso'
CLAVE_DEL_SERVIDOR = 'pon la clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO, en el .env)'
CLAVES_DEL_PERFIL = 'vuelve a escribir las claves del perfil (Editar)'
PERFIL = 'revisa el perfil de acceso (Editar)'
# su IP principal o su nombre han cambiado sin que lo confirme quien puede cambiar los perfiles
# (probar.comprueba_destino)
CONFIRMAR_DESTINO = ('comprueba que el equipo de ese destino es el suyo y confírmalo (Lecturas SNMP, «Destinos por '
                     'confirmar»; solo quien puede cambiar los perfiles de acceso)')
# un cortafuegos de la API con el perfil sin huella, fuera de su IP principal de la red de dentro (probar.donde_api)
DONDE_API = ('ponle su IP principal (la de su gestión, en la red de dentro) o copia en el perfil la huella de su '
             'certificado, la de su consola (Editar)')
CORREGIR_API = {
    api_panos.CLAVE_NO_VALE: 'obtén otra clave de API para el perfil o escríbela otra vez',
    api_panos.CUENTA_NO_VALE: 'revisa el usuario y la contraseña del perfil en el cortafuegos',
}
# los del certificado, con la comprobación antes de tocar el perfil: se actúa con lo que dice la negrita, y una huella
# que no es la del cortafuegos puede ser de alguien que se hace pasar por él
CORREGIR_CERTIFICADO = {
    api_panos.CERTIFICADO_OTRO: ('compara la huella que presenta con la de su consola y, solo si es la suya, '
                                 'cámbiala o añádela en el perfil (Editar)'),
    api_panos.CERTIFICADO_SIN_COMPROBAR: ('compara la huella que presenta con la de su consola y, solo si es la suya, '
                                          'cópiala en el perfil (Editar)'),
}


def que_corregir(error):
    """Lo que hay que corregir si el error al leer un equipo es de su configuración y no de la red ('' si no lo es):
    unas credenciales de SNMP v3 que no acepta (cliente.CORREGIR), una clave de API o una cuenta que el cortafuegos
    rechaza, o un certificado del cortafuegos que no es el de la huella del perfil o no se puede comprobar. Hasta que se
    corrija, cada ronda da lo mismo. Los de prepara() lo son todos (y ella dice qué corregir)."""
    texto = str(error)
    return (cliente.CORREGIR.get(texto) or CORREGIR_API.get(texto)
            or CORREGIR_CERTIFICADO.get(getattr(error, 'certificado', ''), ''))


def de_configuracion(error):
    """Si el error al leer un equipo es de su configuración y no de la red (que_corregir)."""
    return bool(que_corregir(error))


def prepara(maquina):
    """El Equipo de una máquina, con sus credenciales (o, por la API, su acceso) o con el error que impide leerla: de su
    configuración (Equipo.configuracion), que la ronda siguiente dará igual hasta que se corrija."""
    from descubrimiento import cifrado
    from descubrimiento.probar import DestinoNoValido, comprueba_destino, donde, donde_api

    perfil = perfil_de(maquina)
    if perfil is not None and perfil.es_api:
        # un cortafuegos leído por su API: siempre es un equipo de red (su tabla ARP es a lo que se va)
        equipo = Equipo(maquina, perfil, donde=donde(maquina), de_red=True, metodo='api')
    else:
        equipo = Equipo(maquina, perfil, donde=donde(maquina), de_red=es_para_apuntar(maquina))
    equipo.configuracion = True     # hasta tener sus credenciales: lo que falle aquí es de la configuración
    if perfil is None:
        equipo.error, equipo.corregir = 'No tiene perfil de acceso.', SIN_PERFIL
        return equipo
    try:
        comprueba_destino(maquina)      # el que dejó quien puede cambiar los perfiles: si no, nada
    except DestinoNoValido as e:
        equipo.error, equipo.corregir = _frase(e), CONFIRMAR_DESTINO
        return equipo
    if equipo.metodo == 'api':
        try:
            equipo.donde = donde_api(maquina, perfil)       # sin huella, solo en su IP principal de la red de dentro
        except DestinoNoValido as e:
            equipo.error, equipo.corregir = _frase(e), DONDE_API
            return equipo
    try:
        credenciales = perfil.acceso_api() if equipo.metodo == 'api' else perfil.credenciales()
    except (cifrado.SinClave, cifrado.NoSeDescifra):
        equipo.error = (cifrado.problema() or perfil.aviso_claves()
                        or 'No se pueden leer las claves del perfil: hay que volver a escribirlas.')
        equipo.corregir = CLAVE_DEL_SERVIDOR if cifrado.problema() else CLAVES_DEL_PERFIL
        return equipo
    except (cliente.ErrorSNMP, api_panos.ErrorAPI) as e:
        equipo.error, equipo.corregir = _frase(e), PERFIL
        return equipo
    try:
        credenciales.comprueba()
    except (cliente.ErrorSNMP, api_panos.ErrorAPI) as e:
        equipo.error, equipo.corregir = f'El perfil «{perfil}» no vale para leer: {_frase(e)}', PERFIL
        return equipo
    equipo.configuracion = False
    if equipo.metodo == 'api':
        credenciales = replace(credenciales, plazo=float(min(PLAZO_API, LIMITE)))
    equipo.credenciales = credenciales
    return equipo


def direcciones_propias(lectura):
    """Las direcciones del propio equipo de una lectura, para LecturaSNMP.direcciones: «10.0.10.1/24», o la IP sola
    si no dice su prefijo."""
    return [f'{d.ip}/{d.prefijo}' if d.prefijo is not None else str(d.ip)
            for d in getattr(lectura, 'direcciones', None) or ()]


class Ronda:
    """Una ronda de lectura. lector(host, credenciales, **partes) es una corrutina que devuelve una lectura.Lectura
    (la de verdad, cliente.lee_equipo; en las pruebas, una que devuelve lo que se quiera). lector_api(host, acceso),
    lo mismo para los cortafuegos de la API, pero no asíncrono: va en un hilo (la de verdad, api_panos.lee_equipo)."""

    def __init__(self, lector=None, simular=False, lector_api=None):
        self.lector = lector or cliente.lee_equipo
        self.lector_api = lector_api or api_panos.lee_equipo
        self.simular = simular
        self.puertas = None         # red.snmp.Resultado, tras una ronda entera (simulando, lo que cambiaría)
        self.vivas = None           # escaner.vivas.Resultado, tras guardar
        self._reglas = None         # con qué se apunta el software (software.Reglas), una vez por ronda si hace falta
        self._altas = 0             # lo dado de alta en el catálogo de software en la ronda
        self.catalogo = None        # software.ResultadoCatalogo, al acabar (simulando, lo que se haría)
        self._catalogos = None      # los de fabricantes, modelos y sistemas operativos (aplica.Catalogos), por ronda

    # ------------------------------------------------------------------ leer
    async def _lee(self, equipo, semaforo):
        async with semaforo:
            empieza = time.monotonic()
            try:
                if equipo.metodo == 'api':
                    lee = asyncio.to_thread(self.lector_api, equipo.donde, equipo.credenciales)
                else:
                    lee = self.lector(equipo.donde, equipo.credenciales, **equipo.partes)
                equipo.lectura = await asyncio.wait_for(lee, LIMITE)
            except (cliente.ErrorSNMP, api_panos.ErrorAPI) as e:
                equipo.error = _frase(e)
                equipo.corregir = que_corregir(e)
                equipo.configuracion = bool(equipo.corregir)
            except (asyncio.TimeoutError, TimeoutError):
                equipo.error = f'No ha acabado de leerse en {LIMITE} s: se deja para la ronda siguiente.'
            except OSError as e:            # la red del servidor no llega (sin ruta, sin red...)
                equipo.error = f'No se llega desde el servidor ({e.strerror or e.__class__.__name__}).'
            except Exception as e:  # noqa: BLE001  uno que falla no para los demás (sin el detalle: puede llevar claves)
                equipo.error = f'Ha fallado la lectura ({e.__class__.__name__}).'
            equipo.segundos = round(time.monotonic() - empieza, 1)

    async def _lee_todos(self, equipos):
        semaforo = asyncio.Semaphore(CONCURRENTES)
        await asyncio.gather(*(self._lee(e, semaforo) for e in equipos))

    # ------------------------------------------------------------------ guardar
    def _guarda(self, equipo, ahora):
        from ..models import LecturaSNMP
        if not equipo.error:
            try:
                if equipo.lectura.software and not equipo.de_red and self._reglas is None:
                    from .software import Reglas
                    self._reglas = Reglas.actuales()
                if equipo.metodo == 'api':
                    equipo.resumen = aplica_lectura(equipo.maquina, equipo.lectura, ahora, catalogos=self._catalogos,
                                                    origen=aplica.API, de_red=True)
                else:
                    equipo.resumen = aplica_lectura(equipo.maquina, equipo.lectura, ahora, reglas=self._reglas,
                                                    catalogos=self._catalogos)
                    if equipo.resumen.software is not None:
                        self._altas += equipo.resumen.software.altas
            except Exception as e:  # noqa: BLE001  uno que falla no para los demás
                equipo.error = f'Se ha leído, pero no se ha podido guardar lo leído ({e.__class__.__name__}: {e}).'
        aviso = bool(equipo.error) and equipo.configuracion      # un aviso de configuración, no un error de la red
        datos = {'perfil': equipo.perfil, 'ultima': ahora, 'error': equipo.error, 'segundos': equipo.segundos,
                 'metodo': equipo.metodo, 'configuracion': aviso, 'corregir': equipo.corregir if aviso else ''}
        if not equipo.error:
            # con un error se quedan las de la última buena (y si enruta): para la puerta de enlace de los segmentos
            datos.update(ultima_buena=ahora, direcciones=direcciones_propias(equipo.lectura),
                         enruta=equipo.lectura.enruta, **equipo.numeros())
            # solo con su tabla de software leída entera (si no, se queda la de la última que la leyó)
            if equipo.resumen.software is not None and equipo.resumen.software.buena:
                datos['software_leido'] = ahora
        LecturaSNMP.objects.update_or_create(maquina=equipo.maquina, defaults=datos)

    def _guarda_sin_cambiar(self, maquinas):
        """Tras una ronda entera, deja en la LecturaSNMP de cada equipo de red sin leer los segmentos cuya puerta de
        enlace no ha cambiado por él (red/snmp.Resultado.por_maquina), para la página Lecturas SNMP y su ficha; a los
        demás, se les quita lo de la ronda anterior. Una consulta por cada uno que frena y una para el resto."""
        from ..models import LecturaSNMP
        por_maquina = self.puertas.por_maquina()
        (LecturaSNMP.objects.filter(maquina__in=[m.pk for m in maquinas]).exclude(maquina__in=list(por_maquina))
         .exclude(puertas_sin_cambiar=[]).update(puertas_sin_cambiar=[]))
        for pk, segmentos in por_maquina.items():
            LecturaSNMP.objects.filter(maquina_id=pk).update(puertas_sin_cambiar=segmentos)

    def _simula(self, equipo, ahora):
        """Simulando: lo que cambiaría en su máquina y lo que se daría de alta en los catálogos (equipo.prevision) y,
        en un servidor, lo que se haría con su software (equipo.plan, sin guardar nada: software.planifica)."""
        if equipo.error or equipo.lectura is None:
            return
        try:
            equipo.prevision = aplica.simula_sistema(
                equipo.maquina, equipo.lectura.sistema, de_red=equipo.de_red,
                origen=aplica.API if equipo.metodo == 'api' else aplica.SNMP, catalogos=self._catalogos)
        except Exception as e:  # noqa: BLE001  uno que falla no para los demás
            equipo.prevision = f'No se ha podido simular lo que cambiaría ({e.__class__.__name__}: {e}).'
        if equipo.metodo != 'snmp' or equipo.de_red or not equipo.lectura.software:
            return
        from .software import Reglas, planifica
        try:
            if self._reglas is None:
                self._reglas = Reglas.actuales()
            equipo.plan = planifica(equipo.maquina, equipo.lectura.software, ahora, self._reglas)
            texto = equipo.plan.prevision()
        except Exception as e:  # noqa: BLE001  uno que falla no para los demás
            texto = f'No se ha podido simular el software ({e.__class__.__name__}: {e}).'
        equipo.prevision = ' '.join(t for t in (equipo.prevision, texto) if t)

    @staticmethod
    def _puertas(equipos, ahora, guardar=True):
        """Las puertas de enlace de los segmentos con lo leído en la ronda entera (red/snmp.puertas_de_enlace; sin
        guardar, lo que cambiaría): un red.snmp.Resultado."""
        from red.snmp import puertas_de_enlace
        # con un equipo de red sin leer no se sabe si es el otro router de un segmento (HSRP o VRRP): esta ronda no
        # cambian los segmentos de los que puede serlo (los de sus IPs; red/snmp.py). Uno leído que no se ha podido
        # guardar sí se ha leído: sus direcciones cuentan como las de los demás (si enruta)
        return puertas_de_enlace(
            [(e.maquina, e.lectura) for e in equipos if e.lectura is not None], ahora,
            sin_leer=[e.maquina for e in equipos if e.de_red and e.error and e.lectura is None], guardar=guardar)

    # ------------------------------------------------------------------ la ronda
    def ejecuta(self, ahora=None, maquinas=None):
        """Lee y guarda las máquinas (las de que_leer(), si no se dicen). Devuelve [Equipo], por nombre. Con las de
        que_leer() enteras, al acabar pone las puertas de enlace (self.puertas) y borra las LecturaSNMP de las que ya
        no se leen; siempre, quita del catálogo el software que se ha quedado sin máquina (self.catalogo). Simulando,
        no guarda nada: con las de que_leer() enteras, self.puertas dice lo que cambiaría, y self.catalogo, lo que se
        haría en el catálogo de software."""
        from ..models import LecturaSNMP
        ahora = ahora or timezone.now()
        entera = maquinas is None
        maquinas = list(que_leer() if entera else maquinas)
        equipos = [prepara(m) for m in maquinas]
        por_leer = [e for e in equipos if not e.error]
        if por_leer:
            asyncio.run(self._lee_todos(por_leer))
        self._catalogos = Catalogos()
        from .software import huerfanos_previstos, quita_huerfanos
        if self.simular:
            for equipo in equipos:
                self._simula(equipo, ahora)
            if entera:
                self.puertas = self._puertas(equipos, ahora, guardar=False)
            self.catalogo = huerfanos_previstos([e.plan for e in equipos if e.plan is not None])
            return equipos
        for equipo in equipos:
            self._guarda(equipo, ahora)
        if entera:
            self.puertas = self._puertas(equipos, ahora)
            self._guarda_sin_cambiar(maquinas)
            LecturaSNMP.objects.exclude(maquina__in=[m.pk for m in maquinas]).delete()
        # con todo lo de las máquinas ya guardado (y el candado de la ronda): lo del catálogo que ya no está en ninguna
        self.catalogo = quita_huerfanos(self._altas)
        # con las lecturas buenas ya guardadas: Visto por última vez y Apagada automática de las máquinas
        from ..vivas import al_dia
        self.vivas = al_dia(ahora)
        return equipos

