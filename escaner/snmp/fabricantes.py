"""
Lo que dicen por SNMP algunos fabricantes fuera de las MIBs estándar, para lo que estas dejan vacío en el sistema leído
(lectura.Sistema): el nº de serie, la versión, la memoria y el modelo. Los Fortinet (FortiGate, en modo NAT/ruta y en
modo transparente, y FortiWeb) muchas veces no rellenan ENTITY-MIB, o la dan sin la clase del chasis, y sin esto su
modelo, su nº de serie y su versión salían vacíos. Lo mismo los switches: los Juniper (Junos no da el chasis en
ENTITY-MIB), los HPE/Aruba (ArubaOS-Switch y AOS-CX), los Extreme (EXOS y VOSS, y los BOSS) y los Enterasys.

- FAMILIAS: una por línea de producto, por el principio de su sysObjectID (y, si hace falta, de su descripción), con
  las OIDs escalares que se le leen. Gana la primera que casa: las de una línea (FortiGate, FortiWeb) antes que la del
  fabricante entero (Fortinet).
- completa(): una sola consulta GET más, solo con las OIDs de lo que ha quedado vacío (sin recorrer ninguna tabla del
  fabricante): lo que dan las MIBs estándar siempre gana. Si el equipo no tiene esas OIDs, no cambia nada; si la
  consulta falla, queda un aviso y la lectura sigue. A un equipo de otro fabricante no se le pregunta nada más.
- De los switches, lo que no está en una OID tal cual se saca de su descripción (sysDescr) y de lo leído con esa
  consulta (extrae, ver _juniper(), _aruba_cx()...): el modelo y la versión de «Juniper Networks, Inc. ex3400-48t
  Ethernet Switch, kernel JUNOS 15.1X53-D59.4», de «ExtremeXOS (X460G2-24x-10G4) version 30.7.2.1» o de «HP J9775A
  2530-48G Switch, revision YA.16.11.0014».
- El modelo, si ENTITY-MIB no lo da, del primero que lo diga: la OID de modelo de la familia (Palo Alto); su
  sysObjectID en la tabla de modelos registrados en la MIB del fabricante (FortiGate, FortiWeb); en los FortiWeb, el
  modelo con el que empieza su versión («FortiWeb-400E 7.0.2,build0067,...»); la descripción (sysDescr), si es solo un
  modelo con la forma de los de Fortinet («FortiGate-200F», no «FGT-Madrid-01» ni un nº de serie: CODIGO_DE_MODELO);
  o el principio de su nº de serie (FG200F… es un FortiGate 200F).
- La versión de los Fortinet, limpia: «v7.2.5,build1517,230606 (GA.F)» es «7.2.5 build1517». La de los demás, tal cual.
- La memoria, en KB como hrMemorySize, si HOST-RESOURCES-MIB no la da.
- Para casar con los catálogos (aplica.py): otros_nombres() da los otros nombres del mismo modelo (FortiGate 200F,
  FG-200F, FGT-200F: el modelo del catálogo puede llevar cualquiera, en su nombre o en su part number),
  codigo_del_modelo() su código, para buscarlo como palabra entera en un nombre del catálogo escrito de otra forma
  («61F», «FortiGate 61F (FG-61F)», «Palo Alto PA-3220»: catalogo.del_mismo_codigo), y
  textos_del_sistema(), el sistema operativo con su versión («FortiOS 7.2.5 build1517»). También con lo leído por la
  API de un cortafuegos (escaner/api_panos.py), que no trae sysObjectID: su familia, la de su fabricante
  (familia_del_sistema).
- Para dar de alta en los catálogos lo que no casa con ninguno (catalogo.py), con qué nombre, si lo leído tiene la forma
  de lo que es: version_exacta() («FortiOS 7.4.11», «PAN-OS 10.2.4-h3»: el de un Fortinet o un Palo Alto, en su
  versión exacta, sin el build) o, si la versión no la dice entera, sistema_nuevo() («FortiOS 7.4»: por la rama de su
  versión; el de un switch no se da de alta: CON_VERSION_EXACTA),
  modelo_nuevo() («FortiGate 200F», «PA-3220» o una referencia con letras y cifras; nunca «Unknown», un número, el
  nombre del equipo ni su nº de serie) y fabricante_nuevo() (el de su FAMILIA o el que dice el equipo). Lo del
  catálogo que es esa versión, o esa rama, escrito de otra forma: version_del_nombre() y rama_del_nombre() (también
  con el fabricante o la línea en vez del sistema, «Fortinet 7.4.11», «FortiGate 7.4.11», con «GA», «LTS», «Hotfix
  3» o «b2878»), y lleva_la_version(), si un nombre lleva esa versión con sus números enteros. Una versión entera con
  algo pegado que no se reconoce («10.2.4-h3.1»: version_sin_reconocer()) va con su rama, nunca con otra versión.
- Un código de modelo (CodigoDeModelo.casa) nunca es el de otro producto de Fortinet (FortiAnalyzer, FortiManager,
  FortiAP...: solo los de su línea o sin línea) ni, en Palo Alto, el de una «PA-VM» que lleva un número detrás
  («PA-VM 300» es otra licencia).

Las OIDs, comprobadas en las MIBs de cada fabricante: FORTINET-CORE-MIB (fnSysSerial), FORTINET-FORTIGATE-MIB
(fgSysVersion, fgSysMemCapacity y los modelos de fgModel), FORTINET-FORTIWEB-MIB (fwSysVersion, fwSysMemCapacity y los
modelos de fwModel), PAN-COMMON-MIB (panSysSwVersion, panSysSerialNumber y panChassisType), JUNIPER-MIB (jnxBoxDescr y
jnxBoxSerialNo), JUNIPER-VIRTUALCHASSIS-MIB (jnxVirtualChassisMemberModel y jnxVirtualChassisMemberSWVersion del
miembro 0), SEMI-MIB de HP (hpHttpMgSerialNumber), NETSWITCH-MIB de HP (hpSwitchOsVersion), EXTREME-SYSTEM-MIB
(extremeSystemID) y RAPID-CITY (rcChasSerialNumber y rcSysVersion).
"""
import ipaddress
import re
from dataclasses import dataclass, field
from typing import Callable

from .cliente import ErrorSNMP
from .lectura import entero as _entero
from .lectura import texto

MEMORIA_MAXIMA = 2 ** 40            # KB (1 PB), como lectura.MEMORIA_MAXIMA: más no es la memoria de un equipo

# ---------------------------------------------------------------------------------------------------- OIDs
FN_SERIE = '1.3.6.1.4.1.12356.100.1.1.1.0'          # FORTINET-CORE-MIB::fnSysSerial (todos los Fortinet)
FG_VERSION = '1.3.6.1.4.1.12356.101.4.1.1.0'        # FORTINET-FORTIGATE-MIB::fgSysVersion
FG_MEMORIA = '1.3.6.1.4.1.12356.101.4.1.5.0'        # FORTINET-FORTIGATE-MIB::fgSysMemCapacity, en KB
FWB_VERSION = '1.3.6.1.4.1.12356.107.2.1.2.0'       # FORTINET-FORTIWEB-MIB::fwSysVersion
FWB_MEMORIA = '1.3.6.1.4.1.12356.107.2.1.8.0'       # FORTINET-FORTIWEB-MIB::fwSysMemCapacity, en MB
PAN_VERSION = '1.3.6.1.4.1.25461.2.1.2.1.1.0'       # PAN-COMMON-MIB::panSysSwVersion
PAN_SERIE = '1.3.6.1.4.1.25461.2.1.2.1.3.0'         # PAN-COMMON-MIB::panSysSerialNumber
PAN_MODELO = '1.3.6.1.4.1.25461.2.1.2.2.1.0'        # PAN-COMMON-MIB::panChassisType
JNX_CAJA = '1.3.6.1.4.1.2636.3.1.2.0'               # JUNIPER-MIB::jnxBoxDescr
JNX_SERIE = '1.3.6.1.4.1.2636.3.1.3.0'              # JUNIPER-MIB::jnxBoxSerialNo
JNX_VC_VERSION = '1.3.6.1.4.1.2636.3.40.1.4.1.1.1.5.0'      # ...VIRTUALCHASSIS-MIB::jnxVirtualChassisMemberSWVersion.0
JNX_VC_MODELO = '1.3.6.1.4.1.2636.3.40.1.4.1.1.1.8.0'       # ...VIRTUALCHASSIS-MIB::jnxVirtualChassisMemberModel.0
HR_SOFTWARE_2 = '1.3.6.1.2.1.25.6.3.1.2.2'          # HOST-RESOURCES-MIB::hrSWInstalledName.2 («JUNOS ... [18.4R4]»)
HP_SERIE = '1.3.6.1.4.1.11.2.36.1.1.2.9.0'          # SEMI-MIB::hpHttpMgSerialNumber
HP_VERSION = '1.3.6.1.4.1.11.2.14.11.5.1.1.3.0'     # NETSWITCH-MIB::hpSwitchOsVersion
EXTREME_ID = '1.3.6.1.4.1.1916.1.1.1.16.0'          # EXTREME-SYSTEM-MIB::extremeSystemID («800770-00-06 1828N-40403»)
RC_SERIE = '1.3.6.1.4.1.2272.1.4.2.0'               # RAPID-CITY::rcChasSerialNumber
RC_VERSION = '1.3.6.1.4.1.2272.1.1.7.0'             # RAPID-CITY::rcSysVersion («8.0.5.0 build on Thu May 23...»)
# ENTITY-MIB del chasis de un AOS-CX, por si no dice su clase: el índice 1 o, en un VSF, el 101001 (el miembro 1)
ENT_AOS_CX = {campo: tuple(f'1.3.6.1.2.1.47.1.1.1.1.{columna}.{i}' for i in (1, 101001))
              for campo, columna in (('serie', 11), ('version', 10), ('modelo', 13))}


def _tabla(texto):
    """{número: modelo} de unas líneas «Línea: número código, número código...» (el modelo es «Línea código»)."""
    salida = {}
    for linea in texto.strip().splitlines():
        nombre, _, pares = linea.partition(':')
        for par in pares.split(','):
            if par.strip():
                numero, codigo = par.split()
                salida[int(numero)] = f'{nombre.strip()} {codigo}'
    return salida


# FORTINET-FORTIGATE-MIB, fgModel: el sysObjectID de un FortiGate es 1.3.6.1.4.1.12356.101.1.<número>. Los nombres, los
# del registro sin su prefijo (fgt200F: FortiGate 200F; fwf60F: FortiWiFi 60F; fgr60F: FortiGate Rugged 60F;
# ffw1801F: FortiFirewall 1801F; fgvm01: FortiGate VM01), con -3G4G y -5G como los da su ENTITY-MIB
MODELOS_FORTIGATE = _tabla('''
    FortiGate: 30 VM64, 40 VM64XEN, 45 VM64AWS, 46 VM64FGCAWS, 47 VM64OPC, 60 VM64KVM, 61 VM64FGCKVM, 65 VM64GCP,
    FortiGate: 66 ARM64KVM, 70 VM64HV, 441 40F, 442 41F, 443 40F-3G4G, 444 41F-3G4G, 450 50G, 451 50G-5G, 452 50GD,
    FortiGate: 453 51G-5G, 459 51G, 460 50GP, 461 51GP, 463 50GS, 640 61E, 641 60E, 642 60EPOE, 644 60F, 645 61F,
    FortiGate: 661 60EJ, 663 60EV, 701 70F, 702 71F, 841 80EPOE, 842 80E, 843 81E, 844 81EPOE, 845 80F, 846 81F,
    FortiGate: 847 80FBP, 850 80FPOE, 851 81FPOE, 854 80FDSL, 900 900D, 940 90E, 941 91E, 942 90G, 943 91G, 1000 100F,
    FortiGate: 1001 101F, 1005 140E, 1006 140EP, 1041 100E, 1042 100EF, 1043 101E, 1201 120G, 1202 121G, 2009 200E,
    FortiGate: 2010 201E, 2011 200F, 2012 201F, 2013 200G, 2014 201G, 3006 300D, 3007 300E, 3008 301E, 4004 400D,
    FortiGate: 4007 400E, 4008 401E, 4009 400EBP, 4010 400F, 4011 401F, 5004 500D, 5005 500E, 5006 501E, 6004 600D,
    FortiGate: 6005 600E, 6006 601E, 6007 600F, 6008 601F, 8004 800D, 9001 900G, 9002 901G, 10005 1000D, 10006 1100E,
    FortiGate: 10007 1101E, 10008 1000F, 10009 1001F, 12000 1200D, 15000 1500D, 15001 1500DT, 15002 1801F,
    FortiGate: 15003 1800F, 18000 2200E, 18001 2201E, 20000 2000E, 25000 2500E, 26000 2600F, 26001 2601F, 30000 3000D,
    FortiGate: 30001 3300E, 30002 3301E, 30003 3000F, 30004 3001F, 31000 3100D, 32000 3200D, 32010 3200F, 32011 3201F,
    FortiGate: 34001 3400E, 34011 3401E, 35001 3500F, 35011 3501F, 36001 3600E, 36011 3601E, 37000 3700D, 37001 3700F,
    FortiGate: 37011 3701F, 38001 3800D, 38002 4200F, 38101 3810D, 38150 3815D, 39001 4400F, 39601 3960E, 39801 3980E,
    FortiGate: 42002 4201F, 44001 4401F, 48000 4800F, 48001 4801F, 50015 5001D, 50016 5001E, 50017 5001E1,
    FortiGate: 60001 6000F, 70001 7000E, 71201 7000F, 80001 VMEV, 80002 VMXX, 80003 VMX, 80004 VM00, 80005 VM01,
    FortiGate: 80006 VM02, 80007 VM04, 80008 VM08, 80009 VM16, 80010 VM32, 80011 VM1V, 80012 VM2V, 80013 VM4V,
    FortiGate: 80014 VM8V, 80015 VM16V, 80016 VM32V, 80019 VMULV, 80020 VMUL, 80021 VMSL, 80022 VMSB, 80023 VMEL,
    FortiGate: 80024 VMML, 80030 VMPG, 90007 ARM64AWS, 90008 ARM64XEN, 90019 VM64ALI, 90021 VM64RAXONDEMAND,
    FortiGate: 90022 VM64IBM, 90025 ARM64OCI, 90026 ARM64GCP, 90027 ARM64AZURE, 90081 VM64AZURE,
    FortiWiFi: 445 40F, 446 41F, 447 40F-3G4G, 448 41F-3G4G, 454 50G-5G, 455 50G, 456 51G, 457 50GD, 458 51G-5G,
    FortiWiFi: 462 50GS, 626 60D, 639 60E, 646 60F, 647 61F, 649 61E, 662 60EJ, 664 60EV, 826 80FS, 827 81FS, 848 80F,
    FortiWiFi: 849 81F, 852 81FD, 853 81FP, 944 90G, 945 91G,
    FortiGate Rugged: 643 60F, 648 60F-3G4G, 704 70FB, 705 70FM,
    FortiFirewall: 15004 1801F, 26002 2600F, 30005 3001F, 35012 3501F, 38006 4200F, 39007 4400F, 39804 3980E,
    FortiFirewall: 44002 4401F, 48003 4801F, 80000 VMEV, 80025 VMBB, 90070 VM64, 90071 VM64KVM,
''')

# FORTINET-FORTIWEB-MIB, fwModel: el sysObjectID de un FortiWeb es 1.3.6.1.4.1.12356.107.1.<número>
MODELOS_FORTIWEB = _tabla('''
    FortiWeb: 1004 100D, 1005 100E, 4002 400B, 4003 400C, 4004 400D, 4005 400E, 6004 600D, 6005 600E, 10002 1000B,
    FortiWeb: 10003 1000C, 10004 1000D, 10005 2000E, 10006 1000E, 30003 3000C, 30004 3000CFSX, 30005 3000D,
    FortiWeb: 30006 3000DFSX, 30007 3000E, 30008 3010E, 40003 4000C, 40004 4000D, 40005 4000E, 50001 VM,
    FortiWeb: 50002 XENOPEN, 50003 XENSERVER, 50004 XENAWS, 50005 HYPERV, 50006 KVM, 50007 AZURE, 50008 VMPAYG,
    FortiWeb: 50009 KVMPAYG, 50010 GCP, 50011 VBOX, 50012 DOCKER, 50013 OCI, 50014 ALI, 50015 AZRCLD, 50016 AZROND,
    FortiWeb: 50017 XENAWSOND, 50018 AWSCLD,
''')


# ---------------------------------------------------------------------------------------------------- familias
@dataclass
class Familia:
    nombre: str                     # la línea de producto (FortiGate) o el fabricante (Fortinet)
    fabricante: str                 # el que se pone si no lo dice nadie (y el que decide los nombres del modelo)
    objetos: tuple                  # su sysObjectID es uno de estos o va debajo
    serie: str | tuple = ''         # las OIDs escalares (con su .0) que se le leen si hace falta (de varias, la
    version: str | tuple = ''       # primera que diga algo)
    memoria: str = ''
    kb_por: int = 1                 # la memoria leída por esto es la memoria en KB (1024 si la da en MB)
    modelo: str | tuple = ''        # una OID con el modelo, en texto
    sistema: str = ''               # el nombre del sistema operativo, para casar «FortiOS 7.2.5» con el catálogo
    version_del_sistema: re.Pattern | None = None   # si la hay, solo las versiones que casan son de ese sistema
    registro: str = ''              # el sysObjectID de cada modelo: registro + su número en `modelos`
    modelos: dict = field(default_factory=dict)
    modelo_en_la_version: bool = False      # la versión empieza por el modelo («FortiWeb-400E 7.0.2,build0067»)
    descripcion: re.Pattern | None = None   # si la hay, su sysDescr también tiene que casar (EXOS y VOSS: 1916)
    pide: tuple = ()                # otras OIDs que le hacen falta a `extrae` si falta el modelo o la versión
    # lo que se saca de su descripción y de lo leído: extrae(sistema, leido) -> {'modelo', 'version', 'num_serie'}
    extrae: Callable | None = None

    def es_suya(self, objeto, descripcion=''):
        return (any(objeto == o or objeto.startswith(f'{o}.') for o in self.objetos)
                and (self.descripcion is None or bool(self.descripcion.search(descripcion or ''))))


def _oids(valor):
    """Las OIDs de un campo de la Familia: una o varias."""
    return (valor,) if isinstance(valor, str) else tuple(valor)


def _primero(leido, oids):
    """El primer valor que diga algo de esas OIDs, en texto ('' si ninguno)."""
    return next((_texto(leido.get(o)) for o in _oids(oids) if _texto(leido.get(o))), '')


# ---------------------------------------------------------------------------------------------------- switches
# El modelo y la versión de cada fabricante, de su descripción y de lo leído. sysDescr es lo primero que se cambia en
# un equipo (hay quien le pone su nombre): si no tiene la forma de la del fabricante, no cuenta.
JUNOS_DESCRIPCION = re.compile(r'^Juniper Networks, Inc\. (\S+) .*\bkernel JUNOS ([^, ]+)')
JUNOS_VERSION = re.compile(r'^[0-9]+\.[0-9]+[A-Z][\w.-]*$')       # 18.4R4, 15.1X53-D55.5, 22.2R3-S1.3-EVO
JUNIPER_MODELO = re.compile(r'^(?:node[0-9]+\s+)?Juniper ([A-Za-z]+[0-9]\S*)')       # «Juniper EX3400-48T Switch»
MODELO_SUELTO = re.compile(r'^[A-Za-z]+[0-9][\w+-]*$')                            # «QFX5130-32CD»


def _juniper(sistema, leido):
    """Modelo: el que va entre corchetes («JNP10003 [MX10003]»), el de sysDescr («ex3400-48t»), el del miembro 0 de un
    Virtual Chassis o el de jnxBoxDescr («Juniper EX3400-48T Switch»; no «Juniper Virtual Chassis Switch»), en
    mayúsculas. Versión: la del miembro 0 (también la dan los que van solos), la de sysDescr («kernel JUNOS 18.4R4,»)
    o la de hrSWInstalledName.2 («JUNOS Software Release [12.1X46-D86]»)."""
    caja, descripcion = _texto(leido.get(JNX_CAJA)), sistema.descripcion
    junos = JUNOS_DESCRIPCION.match(descripcion)
    corchetes = re.search(r'\[([^\]]+)\]', f'{caja} {descripcion}')
    de_la_caja, de_la_descripcion = JUNIPER_MODELO.match(caja), JUNIPER_MODELO.match(descripcion)
    modelos = (corchetes[1] if corchetes else '', junos[1] if junos else '', _texto(leido.get(JNX_VC_MODELO)),
               de_la_caja[1] if de_la_caja else caja if MODELO_SUELTO.match(caja) else '',
               de_la_descripcion[1] if de_la_descripcion else '')
    software = re.search(r'\[([^\]]+)\]', _texto(leido.get(HR_SOFTWARE_2)))
    versiones = (_texto(leido.get(JNX_VC_VERSION)), junos[2] if junos else '', software[1] if software else '')
    return {'modelo': next((m for m in modelos if m), '').upper(),
            'version': next((v for v in versiones if JUNOS_VERSION.match(v)), '')}


# «Aruba JL635A 8325 GL.10.04.2000», «HPE ANW JL658A 6300M 24SFP+ 4SFP56 Swch FL.10.16.1006»
AOS_CX_DESCRIPCION = re.compile(r'^(?:Aruba|HPE ANW|HPE Aruba Networking) ([A-Z0-9]+) .*?([A-Za-z]+\.[0-9]+\.[0-9]+\.[0-9]+)$')
AOS_CX_VERSION = re.compile(r'^(?:[A-Z]{2}|Virtual)\.[0-9]+\.[0-9]+\.[0-9]+$')


def _aruba_cx(sistema, leido):
    """El part number («JL635A», como lo da ENTITY-MIB) y la versión («GL.10.04.2000») de sysDescr; la versión
    también sola (los 10.10 dan solo «PL.10.10.0002»)."""
    encaja = AOS_CX_DESCRIPCION.match(sistema.descripcion)
    if encaja:
        return {'modelo': encaja[1], 'version': encaja[2]}
    return {'version': sistema.descripcion if AOS_CX_VERSION.match(sistema.descripcion) else ''}


# «HP J9775A 2530-48G Switch, revision YA.16.11.0014, ROM ...», «HP 1820-8G Switch J9979A, PT.01.14, Linux ...»
HP_NUMERO = re.compile(r'\b(J[0-9]{4}[A-Z]|JL[0-9]{3}[A-Z]|R[0-9][A-Z0-9]{3}[A-Z])\b')
HP_REVISION = re.compile(r'(?:\brevision |, )([A-Z]{1,2}\.[0-9]+\.[0-9]+(?:\.[0-9]+)?)\b')


def _procurve(sistema, leido):
    """El part number (J9775A, como lo da ENTITY-MIB) y la versión (revision YA.16.11.0014) de sysDescr."""
    numero, revision = HP_NUMERO.search(sistema.descripcion), HP_REVISION.search(sistema.descripcion)
    return {'modelo': numero[1] if numero else '', 'version': revision[1] if revision else ''}


# el modelo puede llevar paréntesis dentro: «ExtremeXOS (X480-24x(10G4X)) version 15.3.5.2 ...»
EXOS_DESCRIPCION = re.compile(r'^ExtremeXOS (?:\((.+?)\) )?version (\S+)')


def _exos(sistema, leido):
    """Modelo y versión de «ExtremeXOS (X460G2-24x-10G4) version 30.7.2.1 ...» (la versión que corre: la de
    extremePrimarySoftwareRev es la de la imagen principal) y el nº de serie, lo último de extremeSystemID
    («800770-00-06 1828N-40403»: su part number y su nº de serie). Un «Stack» no es un modelo."""
    encaja = EXOS_DESCRIPCION.match(sistema.descripcion)
    identificador = _texto(leido.get(EXTREME_ID)).split()
    modelo = encaja[1] if encaja and encaja[1] and encaja[1] != 'Stack' else ''
    return {'modelo': modelo, 'version': encaja[2] if encaja else '',
            'num_serie': identificador[-1] if len(identificador) > 1 else ''}


# «VSP-8404C (6.1.2.1)», «7520-48Y-8C-FabricEngine (9.0.4.0)», «VSP-4850GTS-PWR  (5.1.1.0)  HW Base: VSP 4850»
VOSS_DESCRIPCION = re.compile(r'^([A-Za-z0-9][\w+-]*)\s+\(([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+\w*)\)')


def _voss(sistema, leido):
    """Modelo y versión de sysDescr; la versión, mejor de rcSysVersion («8.0.5.0 build on ...»: hasta el espacio)."""
    encaja = VOSS_DESCRIPCION.match(sistema.descripcion)
    rc = _texto(leido.get(RC_VERSION)).split(' ', 1)[0]
    return {'modelo': encaja[1] if encaja else '', 'version': rc or (encaja[2] if encaja else '')}


# «Ethernet Routing Switch 4950GTS-PWR+     HW:02       FW:7.5.0.2   SW:v7.6.1.033 BN:33 (c) Extreme Networks»
BOSS_DESCRIPCION = re.compile(r'^(?:Ethernet Routing Switch|ERS|Virtual Services Platform) (\S+)')


def _boss(sistema, leido):
    """Modelo (4950GTS-PWR+, como ENTITY-MIB) y versión (v7.6.1.033, también) de sysDescr."""
    encaja, version = BOSS_DESCRIPCION.match(sistema.descripcion), re.search(r'\bSW:(\S+)', sistema.descripcion)
    return {'modelo': encaja[1] if encaja else '', 'version': version[1] if version else ''}


ENTERASYS_DESCRIPCION = re.compile(r'^(?:Enterasys|Extreme) Networks,? Inc\.? (\S+) Rev (\S+)')


def _enterasys(sistema, leido):
    """Modelo y versión de «Enterasys Networks, Inc. G3G124-24P Rev 06.03.08.0012» (o «Extreme Networks, Inc.»)."""
    encaja = ENTERASYS_DESCRIPCION.match(sistema.descripcion)
    return {'modelo': encaja[1], 'version': encaja[2]} if encaja else {}


FORTINET, PALO_ALTO = 'Fortinet', 'Palo Alto Networks'
# los que van con el sistema operativo de su versión exacta («FortiOS 7.4.11», version_exacta), no el de su rama, y
# los únicos cuyo sistema operativo se da de alta si no está en el catálogo (version_exacta o, si no la dice entera,
# sistema_nuevo): el de los switches (Junos, EXOS...) solo casa con el catálogo por sus textos (textos_del_sistema)
CON_VERSION_EXACTA = (FORTINET, PALO_ALTO)
JUNIPER, HP, ARUBA, EXTREME = 'Juniper', 'HP', 'Aruba', 'Extreme Networks'
FAMILIAS = (
    # .101: FORTINET-FORTIGATE-MIB; .15: el de algunos FortiGate con un FortiOS de hace años (fnBridge)
    Familia('FortiGate', FORTINET, ('1.3.6.1.4.1.12356.101', '1.3.6.1.4.1.12356.15'), serie=FN_SERIE,
            version=FG_VERSION, memoria=FG_MEMORIA, sistema='FortiOS', registro='1.3.6.1.4.1.12356.101.1.',
            modelos=MODELOS_FORTIGATE),
    Familia('FortiWeb', FORTINET, ('1.3.6.1.4.1.12356.107',), serie=FN_SERIE, version=FWB_VERSION, memoria=FWB_MEMORIA,
            kb_por=1024, sistema='FortiWeb', registro='1.3.6.1.4.1.12356.107.1.', modelos=MODELOS_FORTIWEB,
            modelo_en_la_version=True),
    # los demás Fortinet (FortiSwitch, FortiAnalyzer...): solo el nº de serie, que es de FORTINET-CORE-MIB
    Familia('Fortinet', FORTINET, ('1.3.6.1.4.1.12356',), serie=FN_SERIE),
    Familia('Palo Alto', PALO_ALTO, ('1.3.6.1.4.1.25461',), serie=PAN_SERIE, version=PAN_VERSION, modelo=PAN_MODELO,
            sistema='PAN-OS'),
    # los switches: Junos no da el chasis en ENTITY-MIB, y los demás, no siempre
    Familia('Juniper', JUNIPER, ('1.3.6.1.4.1.2636',), serie=JNX_SERIE, sistema='Junos',
            pide=(JNX_CAJA, JNX_VC_MODELO, JNX_VC_VERSION, HR_SOFTWARE_2), extrae=_juniper),
    Familia('AOS-CX', ARUBA, ('1.3.6.1.4.1.47196',), serie=ENT_AOS_CX['serie'], version=ENT_AOS_CX['version'],
            modelo=ENT_AOS_CX['modelo'], sistema='AOS-CX', extrae=_aruba_cx),
    # hpEtherSwitch (.11) y los ProCurve apilados (.8, «HP Stack»)
    # (con el mismo sysObjectID van los 1820, 1920S e Instant On, que llevan otro sistema: «PT.01.14»)
    Familia('ArubaOS-Switch', HP, ('1.3.6.1.4.1.11.2.3.7.11', '1.3.6.1.4.1.11.2.3.7.8'), serie=HP_SERIE,
            version=HP_VERSION, sistema='ArubaOS-Switch', version_del_sistema=re.compile(r'^[A-Z]{1,2}\.1[0-9]\.'),
            extrae=_procurve),
    Familia('EXOS', EXTREME, ('1.3.6.1.4.1.1916',), descripcion=re.compile(r'^ExtremeXOS\b'), sistema='EXOS',
            pide=(EXTREME_ID,), extrae=_exos),
    # los VOSS: los de Avaya (2272) y los de Extreme (1916, los que no son EXOS)
    Familia('VOSS', EXTREME, ('1.3.6.1.4.1.2272', '1.3.6.1.4.1.1916'), serie=RC_SERIE, sistema='VOSS',
            pide=(RC_VERSION,), extrae=_voss),
    Familia('BOSS', EXTREME, ('1.3.6.1.4.1.45',), sistema='BOSS', extrae=_boss),
    Familia('Enterasys', EXTREME, ('1.3.6.1.4.1.5624',), extrae=_enterasys),
)


def familia_de(objeto, descripcion=''):
    """La Familia de un sysObjectID y su sysDescr (None si no es de ninguna)."""
    objeto = (objeto or '').strip().lstrip('.')
    return next((f for f in FAMILIAS if f.es_suya(objeto, descripcion)), None)


# la del fabricante entero, por su nombre: para lo leído sin sysObjectID (por la API de un cortafuegos)
DEL_FABRICANTE = {f.fabricante.lower(): f for f in FAMILIAS if f.nombre in ('Fortinet', 'Palo Alto')}


def familia_del_sistema(sistema):
    """La Familia de lo leído (lectura.Sistema), para los catálogos: la de su sysObjectID o, si no lo trae (lo leído
    por la API de un cortafuegos, escaner/api_panos.py), la del fabricante entero que dice (Fortinet, Palo Alto
    Networks). None si no es de ninguna."""
    if (sistema.objeto or '').strip():
        return familia_de(sistema.objeto, sistema.descripcion)
    return DEL_FABRICANTE.get(' '.join((sistema.fabricante or '').split()).lower())


# ---------------------------------------------------------------------------------------------------- textos
def _texto(valor):
    """El texto de un valor del equipo (lectura.texto: en UTF-8 o, si no lo es, en cp1252 o Latin-1, sin caracteres de
    control), con los espacios de dentro juntos."""
    return ' '.join(texto(valor).split())


# «v7.2.5,build1517,230606 (GA.F)», «FortiGate-60F v7.4.13,build2933,...», «FortiWeb-400E 7.0.2,build0067,...»
VERSION_FORTINET = re.compile(r'(?:^|[\s-])v?([0-9]+(?:\.[0-9]+)+)\s*,\s*build\s*([0-9]+)', re.IGNORECASE)


def limpia_version(texto, familia=None):
    """La versión de un Fortinet sin la «v», la fecha ni la rama: «v7.2.5,build1517,230606 (GA.F)» → «7.2.5
    build1517». La de otro fabricante, o una que no tiene esa forma, tal cual (sin espacios de más)."""
    texto = _texto(texto)
    if familia is not None and familia.fabricante != FORTINET:
        return texto
    encaja = VERSION_FORTINET.search(texto)
    return f'{encaja[1]} build{encaja[2]}' if encaja else texto


# las líneas de producto de Fortinet: por su nombre y por el código de sus modelos (FGT_60F, FG-200F, FWF_60D...)
LINEAS = {'fortigaterugged': 'FortiGate Rugged', 'fortigate': 'FortiGate', 'fortiwifi': 'FortiWiFi',
          'fortiweb': 'FortiWeb', 'fortifirewall': 'FortiFirewall',
          'fgt': 'FortiGate', 'fg': 'FortiGate', 'fgr': 'FortiGate Rugged', 'fwf': 'FortiWiFi', 'ffw': 'FortiFirewall',
          'fwb': 'FortiWeb'}
CODIGOS = {'FortiGate': ('FG', 'FGT'), 'FortiGate Rugged': ('FGR',), 'FortiWiFi': ('FWF',),
           'FortiFirewall': ('FFW',), 'FortiWeb': ('FWB',)}
MODELO_FORTINET = re.compile(r'^(forti\s*gate\s*rugged|forti\s*gate|forti\s*wifi|forti\s*web|forti\s*firewall|'
                             r'fgt|fgr|fwf|ffw|fwb|fg)[\s_-]*([0-9a-z][0-9a-z_-]*)$', re.IGNORECASE)
# el código de un modelo de verdad, para lo que se escribe a mano en el equipo (sysDescr): unas cifras y unas letras,
# con alguna cifra más y los añadidos de Fortinet («200F», «60EPOE», «5001E1», «60F-3G4G», «50G-5G», «60E-DSLJ»,
# «80F-2R-POE»), o una máquina virtual en mayúsculas («VM64», «VM64-KVM», «ARM64KVM»). No lo son un nombre
# («Madrid-01», «DMZ-1», «VMware»), «01» ni un nº de serie («100FTK19000001», «60D4614037969»)
CODIGO_DE_MODELO = re.compile(r'^(?:(?i:[0-9]{2,4}[a-z]{1,4}[0-9]?(?:-(?:3g4g|5g|poe|dslj|dsl|lte|bp|2r))*)|'
                              r'(?:VM|ARM64)[0-9A-Z]*(?:-[0-9A-Z]+)?)$')
# el principio del nº de serie: la línea y el modelo, con H por cientos y K por miles (FGT5HD: 500D; FG5H1E: 501E;
# FG1K5D: 1500D), o una máquina virtual (FGVM…: FortiGate VM; lo que sigue es su licencia, no un modelo)
SERIE_FORTINET = re.compile(r'^(FGT|FGR|FG|FR|FWF|FFW|FWB|FV)([0-9]H[0-9]?|[0-9]K[0-9]|[0-9]{1,4})([A-Z])')
SERIE_VM = re.compile(r'^(FG|FV)VM')
SERIES = {'FGT': 'FortiGate', 'FG': 'FortiGate', 'FGR': 'FortiGate Rugged', 'FR': 'FortiGate Rugged',
          'FWF': 'FortiWiFi', 'FFW': 'FortiFirewall', 'FWB': 'FortiWeb', 'FV': 'FortiWeb'}


def linea_y_codigo(texto):
    """(línea, código) del modelo de un Fortinet escrito de cualquiera de sus formas: «FortiGate-200F», «FortiGate
    200F», «FGT_200F», «FG-200F», «FortiGateRugged-60F-3G4G»... None si no lo es. El código lleva alguna cifra o es
    de una máquina virtual (VM...): «FortiGate firewall» no es un modelo."""
    encaja = MODELO_FORTINET.match(_texto(texto))
    if not encaja:
        return None
    linea = LINEAS[re.sub(r'\s+', '', encaja[1]).lower()]
    codigo = encaja[2].replace('_', '-')
    if not (re.search(r'[0-9]', codigo) or codigo.lower().startswith('vm')):
        return None
    return linea, codigo


def modelo_fortinet(texto):
    """«FortiGate 200F» de cualquiera de sus formas (linea_y_codigo); '' si no es un modelo de Fortinet."""
    partes = linea_y_codigo(texto)
    return f'{partes[0]} {partes[1]}' if partes else ''


def modelo_de_la_serie(serie):
    """El modelo por el principio del nº de serie de un Fortinet: «FG200FTK…» → «FortiGate 200F», «FGT5HD…» →
    «FortiGate 500D», «FG1K5D…» → «FortiGate 1500D», «FGVM02…» → «FortiGate VM». '' si no se sabe."""
    serie = _texto(serie).upper()
    virtual = SERIE_VM.match(serie)
    if virtual:
        return f'{SERIES[virtual[1]]} VM'
    encaja = SERIE_FORTINET.match(serie)
    if not encaja:
        return ''
    numero = encaja[2]
    if 'H' in numero:
        cientos, _, resto = numero.partition('H')
        numero = str(int(cientos) * 100 + int(resto or 0))
    elif 'K' in numero:
        miles, _, cientos = numero.partition('K')
        numero = str(int(miles) * 1000 + int(cientos) * 100)
    return f'{SERIES[encaja[1]]} {numero}{encaja[3]}'


def _modelo(familia, sistema, leido):
    """El modelo de un equipo que no lo da por ENTITY-MIB: el primero que lo diga (ver arriba). '' si nadie."""
    if familia.modelo and _primero(leido, familia.modelo):
        return _primero(leido, familia.modelo)
    objeto = sistema.objeto.strip().lstrip('.')
    if familia.registro and objeto.startswith(familia.registro):
        numero = objeto[len(familia.registro):]
        if _entero(numero) in familia.modelos:
            return familia.modelos[_entero(numero)]
    if familia.fabricante != FORTINET:
        return ''
    if familia.modelo_en_la_version:
        primero = _primero(leido, familia.version).split(' ', 1)[0]
        if modelo_fortinet(primero):
            return modelo_fortinet(primero)
    # la descripción, solo si es un modelo (si no, sería el nombre o el nº de serie que se le ha escrito al equipo)
    descrito = linea_y_codigo(sistema.descripcion)
    if descrito and CODIGO_DE_MODELO.match(descrito[1]):
        return f'{descrito[0]} {descrito[1]}'
    return modelo_de_la_serie(sistema.num_serie)


# ---------------------------------------------------------------------------------------------------- la lectura
def pedidos(familia, sistema):
    """Las OIDs que hacen falta para lo que está vacío (ninguna si no falta nada)."""
    oids = []
    if not sistema.num_serie:
        oids += _oids(familia.serie)
    if not sistema.version or (not sistema.modelo and familia.modelo_en_la_version):
        oids += _oids(familia.version)
    if not sistema.memoria_kb:
        oids += _oids(familia.memoria)
    if not sistema.modelo:
        oids += _oids(familia.modelo)
    if not (sistema.num_serie and sistema.version and sistema.modelo):
        oids += familia.pide
    return list(dict.fromkeys(o for o in oids if o))


async def completa(fuente, sistema, avisos):
    """Lo que las MIBs estándar han dejado vacío en `sistema` (lectura.Sistema), con lo propio de su fabricante: una
    consulta GET más como mucho, y ninguna si no es de una FAMILIA o no le falta nada. Los fallos, a `avisos`."""
    familia = familia_de(sistema.objeto, sistema.descripcion)
    if familia is None:
        return
    leido = {}
    oids = pedidos(familia, sistema)
    if oids:
        try:
            leido = await fuente.get(*oids)
        except ErrorSNMP as e:
            avisos.append(f'No se han podido leer los datos propios de {familia.nombre} (nº de serie, versión, modelo '
                          f'y memoria): {e}.')
    if not sistema.num_serie and familia.serie:
        sistema.num_serie = _primero(leido, familia.serie)
    if not sistema.version and familia.version:
        sistema.version = limpia_version(_primero(leido, familia.version), familia)
    memoria = _entero(leido.get(familia.memoria), 1, MEMORIA_MAXIMA // familia.kb_por) if familia.memoria else None
    if not sistema.memoria_kb and memoria:
        sistema.memoria_kb = memoria * familia.kb_por
    if not sistema.modelo:
        sistema.modelo = _modelo(familia, sistema, leido)
    if familia.extrae is not None and not (sistema.num_serie and sistema.version and sistema.modelo):
        for campo, valor in familia.extrae(sistema, leido).items():
            if not getattr(sistema, campo) and valor:
                setattr(sistema, campo, _texto(valor))
    sistema.fabricante = sistema.fabricante or familia.fabricante


# ---------------------------------------------------------------------------------------------------- los catálogos
def otros_nombres(sistema):
    """Los otros nombres del modelo leído, para casarlo con el catálogo (aplica.modelo_de): de un Fortinet, «FortiGate
    200F», «FG-200F» y «FGT-200F» para cualquiera de ellos o «FGT_200F». [] si no es de una FAMILIA de Fortinet."""
    familia = familia_del_sistema(sistema)
    if familia is None or familia.fabricante != FORTINET:
        return []
    partes = linea_y_codigo(sistema.modelo)
    if partes is None:
        return []
    linea, codigo = partes
    return [f'{linea} {codigo}', *(f'{c}-{codigo}' for c in CODIGOS[linea])]


def textos_del_sistema(sistema):
    """El sistema operativo con su versión, para casarlo con el catálogo (aplica.sistema_de): «FortiOS 7.2.5 build1517»,
    «PAN-OS 10.2.4» (también lo leído por la API de un Palo Alto), «Junos 18.4R4». La de los HPE/Aruba, también sin la
    letra de su plataforma delante: «AOS-CX GL.10.04.2000» y «AOS-CX 10.04.2000». [] si no es de una FAMILIA con
    sistema o no se sabe su versión."""
    familia = familia_del_sistema(sistema)
    version = limpia_version(sistema.version, familia) if familia is not None else ''
    if (familia is None or not familia.sistema or not version
            or (familia.version_del_sistema is not None and not familia.version_del_sistema.match(version))):
        return []
    sin_plataforma = re.match(r'^(?:[A-Z]{1,2}|Virtual)\.([0-9]+\.[0-9]+.*)$', version)
    return [f'{familia.sistema} {version}', *([f'{familia.sistema} {sin_plataforma[1]}'] if sin_plataforma else [])]


# los añadidos de un modelo de Fortinet: son parte de su código («40F-3G4G», «60E-DSLJ» y «80F-2R» son otros modelos
# que el 40F, el 60E y el 80F)
ANADIDOS_FORTINET = ('3g4g', '5g', 'poe', 'dslj', 'dsl', 'lte', 'bp', '2r')
# las palabras «forti…» que no son una línea de producto: el fabricante, su sistema y sus servicios («FortiGate-200F
# Hardware plus FortiCare and FortiGuard UTP bundle»). Cualquier otra es otro producto de Fortinet (FortiAnalyzer,
# FortiManager, FortiSwitch, FortiAP...): un modelo del catálogo que la lleva no es de la línea leída
FORTI_SIN_LINEA = {'fortinet', 'fortios', 'forticare', 'fortiguard'}
# el principio del código de los otros productos de Fortinet («FAZ-200F» es un FortiAnalyzer, «FMG-400F» un
# FortiManager): FortiAnalyzer, FortiManager, FortiAP, FortiSwitch, FortiMail, FortiADC, FortiAuthenticator, FortiProxy,
# FortiExtender, FortiNAC, FortiSandbox, FortiDDoS, FortiRecorder, FortiCamera, FortiVoice, FortiFone, FortiTester,
# FortiIsolator, FortiSIEM, FortiDeceptor, FortiNDR, FortiWLC y FortiBridge
OTROS_PRODUCTOS_FORTINET = {'faz', 'fmg', 'fap', 'fs', 'fsw', 'fml', 'fad', 'fac', 'fpx', 'fex', 'fnc', 'fsa', 'fdd',
                            'fsr', 'fcm', 'fve', 'fon', 'fts', 'fis', 'fsm', 'fdc', 'fai', 'fwc', 'fbg'}


def _palabras_fortinet(texto):
    """El nombre (o el part number) de un modelo de Fortinet en palabras, sin mayúsculas, tildes ni signos, para
    buscar en él un código: con la línea separada del código («fgt61f» → «fgt 61f», «Forti Gate» → «fortigate»,
    «FortiGate Rugged» → «fortigaterugged») y cada añadido pegado al código («60F-3G4G», «40F 3G/4G», «80F PoE» →
    «60f3g4g», «40f3g4g», «80fpoe»)."""
    from maquinas.catalogo import normaliza_sistema
    t = normaliza_sistema(texto)
    t = re.sub(r'\bforti (gate|wifi|web|firewall)\b', r'forti\1', t)
    t = re.sub(r'\bfortigate rugged\b', 'fortigaterugged', t)
    t = re.sub(r'\b3g 4g\b', '3g4g', t)
    lineas = '|'.join(sorted(LINEAS, key=len, reverse=True))        # «fgt» antes que «fg»
    t = re.sub(r'\b(' + lineas + r')(?=[0-9])', r'\1 ', t)
    return re.sub(r' (' + '|'.join(ANADIDOS_FORTINET) + r')\b', r'\1', t)


def _palabras_palo_alto(texto):
    """Lo mismo para un Palo Alto: «PA3220», «PA-3220» y «PA 3220» son «pa 3220»."""
    from maquinas.catalogo import normaliza_sistema
    return re.sub(r'\bpa(?=[0-9])', 'pa ', normaliza_sistema(texto))


@dataclass(frozen=True)
class CodigoDeModelo:
    """El código del modelo leído («61F» de un FortiGate, «PA-3220»), para buscarlo como palabra entera en los nombres
    del catálogo de su fabricante (catalogo.del_mismo_codigo)."""
    codigo: str                 # en palabras, como las de palabras(): «61f», «60f3g4g», «pa 3220»
    fabricante: str             # FORTINET o PALO_ALTO
    linea: str = ''             # la línea de un Fortinet: el nombre del catálogo no puede decir otra

    def palabras(self, texto):
        return _palabras_fortinet(texto) if self.fabricante == FORTINET else _palabras_palo_alto(texto)

    def casa(self, texto):
        """¿Lleva ese nombre (o part number) del catálogo el código como palabra entera, sin otra línea ni otro
        producto? «61F», «FortiGate-61F», «FGT-61F», «FortiGate 61F (FG-61F)» para el 61F de un FortiGate; no «161F»,
        «60F», «61F-3G4G», «FortiWiFi 61F», «FortiAnalyzer 61F» ni «FAZ-61F». «Palo Alto PA-3220» o «PA-3220
        Firewall» para el PA-3220; no «PA-32200»; «PA-VM» no es «PA-VM-300» (su licencia, que lo leído no dice)."""
        palabras = self.palabras(texto)
        if not palabras or f' {self.codigo} ' not in f' {palabras} ':
            return False
        if self.fabricante == PALO_ALTO:
            # un código sin cifras al final («pa vm») con un número detrás es otro modelo («PA-VM-300»)
            return bool(re.search(r'[0-9]$', self.codigo)) or not re.search(rf'(?:^| ){re.escape(self.codigo)} [0-9]',
                                                                          palabras)
        return all(self._de_su_linea(p) for p in palabras.split())

    def _de_su_linea(self, palabra):
        """¿Puede ir esa palabra en el nombre de un modelo de la línea leída? No otra línea (FortiWiFi, FWF), otro
        producto de Fortinet («FortiAnalyzer», o cualquier «forti…» que no es una línea ni FORTI_SIN_LINEA) ni el
        principio del código de otro (OTROS_PRODUCTOS_FORTINET: FAZ, FMG...). Una palabra cualquiera
        («Cortafuegos», «sede»), sí."""
        if palabra in LINEAS:
            return LINEAS[palabra] == self.linea
        return not ((palabra.startswith('forti') and palabra not in FORTI_SIN_LINEA)
                    or palabra in OTROS_PRODUCTOS_FORTINET)


def codigo_del_modelo(sistema):
    """El CodigoDeModelo de lo leído, si es de un Fortinet de los que se sabe su línea y su código (linea_y_codigo, con
    un código como los de sus modelos: CODIGO_DE_MODELO) o de un Palo Alto («PA-3220», «PA-VM»); None si no (de los
    demás no se sabe qué parte del modelo es su código)."""
    familia = familia_del_sistema(sistema)
    texto = _texto(sistema.modelo)
    if familia is None or not texto:
        return None
    if familia.fabricante == FORTINET:
        partes = linea_y_codigo(texto)
        if partes is None or not CODIGO_DE_MODELO.match(partes[1].upper()):
            return None
        return CodigoDeModelo(_palabras_fortinet(partes[1]), FORTINET, partes[0])
    if familia.fabricante == PALO_ALTO and MODELO_PALO_ALTO.match(texto):
        return CodigoDeModelo(_palabras_palo_alto(texto), PALO_ALTO)
    return None


# ---------------------------------------------------------------------------------------------------- las altas
# lo que no es el nombre de un modelo ni de un fabricante (sin mayúsculas, espacios ni signos): los de relleno del nº de
# serie (descubrimiento.catalogo.RELLENO) y estos
NO_ES_UN_NOMBRE = {'generic', 'generico', 'na', 'nd', 'model', 'modelo', 'vendor', 'manufacturer', 'fabricante',
                   'systemproductname', 'systemmanufacturer', 'chassis', 'chasis', 'tbd', 'test'}
# las palabras de una pieza, un número de versión o una descripción, no de un modelo («Chassis 1», «Stack 2», «Linux 5»),
# también con su número pegado («Chassis1», «Switch1»: el nombre de un miembro de una pila)
NO_SON_DE_UN_MODELO = {'chassis', 'chasis', 'stack', 'slot', 'module', 'modulo', 'unit', 'unidad', 'system', 'sistema',
                       'linux', 'windows', 'version', 'release', 'rev', 'revision', 'build', 'software', 'firmware',
                       'hardware', 'board', 'cpu', 'port', 'puerto', 'fan', 'power', 'supply', 'psu', 'backplane',
                       'unknown', 'default', 'generic', 'none', 'null', 'switch', 'fabric', 'member', 'node', 'nodo'}
# una revisión del hardware o una versión, no un modelo («V01», «Ver 2», «HW3»; «R740» sí es un modelo)
REVISION = re.compile(r'^(?:v|r|rev|ver|version|hw)[\s._-]*[0-9]{1,2}[a-z]?$', re.I)
# una arquitectura (sin mayúsculas ni signos: «X86-64», «x86_64»), no un modelo
ARQUITECTURAS = {'x86', 'x8664', 'x64', 'amd64', 'i386', 'i686', 'arm', 'arm64', 'aarch64', 'armv7', 'armv7l', 'armhf',
                 'ppc64', 'ppc64le', 's390x', 'mips', 'mips64', 'riscv64'}
# el de un fabricante sin reglas propias (el de ENTITY-MIB): una referencia de una o dos palabras con letras y cifras,
# sin puntos ni espacios de más («WS-C2960X-48FPD-L», «EX4300-48P», «PowerEdge R740»), de 3 a 40 letras
FORMA_DE_MODELO = re.compile(r'^(?=.*[0-9])(?=.*[a-z])[0-9a-z][0-9a-z_+/()-]*(?: [0-9a-z][0-9a-z_+/()-]*)?$', re.I)
LARGO_DE_MODELO = (3, 40)
MODELO_PALO_ALTO = re.compile(r'^PA-(?:[0-9]{3,4}[A-Z]{0,2}|VM)$', re.I)        # PA-220, PA-3220, PA-440R, PA-VM
# los que da el número de empresa del agente SNMP y no del equipo (net-snmp, en cualquier Linux)
SOLO_EL_AGENTE = {'netsnmp'}
# la rama de una versión: la mayor y la menor («7.4» de «7.4.11 build2878», «11.1» de «11.1.3-h1»), con la mayor de 1 a
# 99 y la menor hasta 99 (no las de relleno: «0.0.0», «255.255.255»)
RAMA = re.compile(r'^v?([0-9]{1,3})\.([0-9]{1,3})(?![0-9])')
MAYOR, MENOR = range(1, 100), range(100)
# la versión exacta: la mayor, la menor y la de mantenimiento («7.4.11» de «7.4.11 build2878»), con el hotfix de PAN-OS
# («10.2.4-h3», que es otra versión que la 10.2.4: se publica y se instala aparte); sin el build (en Fortinet, cada
# versión tiene el suyo) ni lo que vaya detrás de un espacio, una coma o un paréntesis. Con otra cosa pegada no se
# sabe qué versión es («7.4.11.2», «10.2.4-h3.1», «11.1.0-b1»): ninguna, ni la de sin el hotfix
VERSION_EXACTA = re.compile(r'^v?([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,4})(?:-?h([0-9]{1,3})(?![0-9]))?(?=$|[\s,(])', re.I)
# el principio de una versión entera, para saber si lo que lleva detrás es lo que no se reconoce
VERSION_ENTERA = re.compile(r'^v?[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,4}')
MANTENIMIENTO = range(1000)
# los otros nombres con los que el catálogo puede llamar al sistema de una FAMILIA (version_del_nombre y
# rama_del_nombre): la línea de los equipos que lo llevan («FortiGate 7.4.11» es FortiOS) y, solo en el sistema
# principal de su fabricante, el fabricante solo («Fortinet 7.4.11», «Palo Alto Networks 10.2.4-h3»: así casaba antes,
# por «fabricante versión»). «Fortinet 7.4.11» no es un FortiWeb, que tiene su propio nombre
OTROS_NOMBRES_DEL_SISTEMA = {'FortiOS': ('FortiGate', 'Fortinet'), 'PAN-OS': ('Palo Alto Networks', 'Palo Alto')}
# lo que puede ir detrás de una versión en un nombre del catálogo, ya sin mayúsculas ni signos: el build, con su fecha
# («build2878», «b2878», «build 2878 250101»: el de «v7.4.11,build2878,250101») y la etiqueta de la versión o de la
# rama («GA», «(GA.M)», «Mature», «Feature», «LTS»)
BUILD = r'(?: (?:build ?|b)[0-9]{1,6}(?: [0-9]{6})?)?'
ETIQUETAS = r'(?: (?:ga|m|f|mature|feature|lts))*'


def _clave(texto):
    return re.sub(r'[^a-z0-9]', '', _texto(texto).lower())


def _es_relleno(texto):
    from descubrimiento.catalogo import RELLENO
    clave = _clave(texto)
    return not clave or clave in RELLENO or clave in NO_ES_UN_NOMBRE or len(set(clave)) == 1


def _es_del_equipo(texto, sistema):
    """¿Es el nombre del equipo (entero o el corto: fw-sede.example.org = fw-sede) o su nº de serie?"""
    nombre = _texto(sistema.nombre)
    return _clave(texto) in {_clave(nombre), _clave(nombre.split('.')[0]), _clave(sistema.num_serie)} - {''}


def sistema_nuevo(sistema):
    """(nombre, versión) del sistema operativo leído, para darlo de alta en el catálogo si no casa con ninguno
    (catalogo.py): el de su FAMILIA con la rama de su versión, la mayor y la menor, la que tiene su fin de soporte
    («FortiOS 7.4» de «7.4.11 build2878», «PAN-OS 11.1» de «11.1.3-h1»). None si no es de una FAMILIA con sistema (de
    los demás solo se sabe sysDescr, un texto libre) ni de CON_VERSION_EXACTA (el sistema de un switch, «Junos
    18.4R4», solo casa con el catálogo por sus textos: no se da de alta ninguno), o si su versión no empieza por la
    mayor y la menor, o no son las de una versión de verdad (MAYOR y MENOR: no «0.0.0» ni «255.255.255»)."""
    familia = familia_del_sistema(sistema)
    if familia is None or not familia.sistema or familia.fabricante not in CON_VERSION_EXACTA:
        return None
    encaja = RAMA.match(limpia_version(sistema.version, familia))
    if not encaja or int(encaja[1]) not in MAYOR or int(encaja[2]) not in MENOR:
        return None
    rama = f'{int(encaja[1])}.{int(encaja[2])}'
    return f'{familia.sistema} {rama}', rama


def _version(mayor, menor, mantenimiento, hotfix):
    """'7.4.11', '10.2.4-h3': sin ceros delante («7.04.011» es «7.4.11»), con la h del hotfix en minúscula."""
    return f'{int(mayor)}.{int(menor)}.{int(mantenimiento)}' + (f'-h{int(hotfix)}' if hotfix else '')


def version_exacta(sistema):
    """(nombre, versión, rama) del sistema operativo leído en su versión exacta, para casarlo con el catálogo o darlo de
    alta en él (catalogo.Altas.sistema): («FortiOS 7.4.11», '7.4.11', '7.4') de «7.4.11 build2878» o de «v7.4.11,
    build2878,250101 (GA.M)» (el build no cuenta: en Fortinet cada versión tiene el suyo); («PAN-OS 10.2.4-h3»,
    '10.2.4-h3', '10.2') con su hotfix, que es otra versión que la 10.2.4. None si no es de una FAMILIA con sistema (de
    los demás solo se sabe sysDescr, un texto libre) o si su versión no empieza por la mayor, la menor y la de
    mantenimiento de una de verdad (MAYOR, MENOR y MANTENIMIENTO: no «0.0.0» ni «255.255.255»), o lleva pegado algo que
    no se reconoce («10.2.4-h3.1», «11.1.0-b1»: VERSION_EXACTA); entonces vale la rama (sistema_nuevo), si se sabe.
    Solo los de CON_VERSION_EXACTA: los switches (Junos, AOS-CX, EXOS...) casan como los demás."""
    familia = familia_del_sistema(sistema)
    if familia is None or not familia.sistema or familia.fabricante not in CON_VERSION_EXACTA:
        return None
    encaja = VERSION_EXACTA.match(limpia_version(sistema.version, familia))
    if (not encaja or int(encaja[1]) not in MAYOR or int(encaja[2]) not in MENOR
            or int(encaja[3]) not in MANTENIMIENTO):
        return None
    version = _version(*encaja.groups())
    return f'{familia.sistema} {version}', version, f'{int(encaja[1])}.{int(encaja[2])}'


def version_sin_reconocer(sistema):
    """¿Es de una FAMILIA con sistema y su versión empieza por una entera, pero con algo pegado que no se reconoce
    («10.2.4-h3.1», «11.1.0-b1», «7.4.11.2»: version_exacta no la da)? Entonces se sabe su rama, no su versión: la
    máquina va con su rama (aplica.sistema_de), nunca con otra versión por la que empiece lo leído (la 10.2.4 de
    «10.2.4-h3.1»)."""
    familia = familia_del_sistema(sistema)
    if (familia is None or not familia.sistema or familia.fabricante not in CON_VERSION_EXACTA
            or version_exacta(sistema) is not None or sistema_nuevo(sistema) is None):
        return False
    return bool(VERSION_ENTERA.match(limpia_version(sistema.version, familia)))


def _letras(nombre):
    """Un nombre escrito como sea, ya sin mayúsculas, tildes ni signos (maquinas.catalogo.normaliza_sistema): sus
    letras, con o sin espacios entre ellas («forti os», «pan os», «panos», «palo alto networks»)."""
    return ' ?'.join(map(re.escape, _clave(nombre)))


def _del_sistema(sistema, otros=True):
    """El principio de la expresión que busca un sistema («FortiOS», «PAN-OS») escrito como sea: su nombre o, con
    otros, uno de OTROS_NOMBRES_DEL_SISTEMA («FortiGate», «Fortinet»), como palabra (con lo que quiera delante:
    «fortinet fortios», «palo alto pan os»; no «myfortios»), y la «v» de la versión si la lleva. '' si no tiene
    letras."""
    nombres = [sistema, *(OTROS_NOMBRES_DEL_SISTEMA.get(sistema, ()) if otros else ())]
    letras = sorted((_letras(n) for n in nombres if _clave(n)), key=len, reverse=True)
    return r'(?:^| )(?:' + '|'.join(letras) + r') ?v? ?' if letras else ''


def version_del_nombre(texto, sistema, otros=True):
    """La versión exacta ('7.4.11', '10.2.4-h3', como version_exacta) que dice el nombre (o un texto) de un sistema
    operativo del catálogo, si es de ese sistema («FortiOS», «PAN-OS»), escrito como sea: «FortiOS 7.4.11», «FortiOS
    v7.4.11», «FortiOS 7.4.11 build2878», «FortiOS 7.4.11 b2878», «Fortinet FortiOS 7.4.11», «FortiOS 7.4.11 GA»,
    «FortiOS v7.4.11 build2878 (GA.M)», «FortiOS 7.4.11 Mature», «PANOS 10.2.4», «PAN-OS 10.2.4-h3», «PAN-OS 10.2.4 h3»,
    «PAN-OS 10.2.4 Hotfix 3»; con otros, también con uno de OTROS_NOMBRES_DEL_SISTEMA («FortiGate 7.4.11», «Fortinet
    7.4.11», «Palo Alto Networks 10.2.4-h3»). None si no es de ese sistema, no acaba en una versión exacta o dice algo
    más («FortiOS 7.4», la rama; «FortiOS 7.4.11 antiguo»). Las versiones se comparan enteras: «FortiOS 7.4.1» es la
    7.4.1, nunca la 7.4.12, y «PAN-OS 10.2.4» no es la 10.2.4-h3. Para enlazar la máquina con la de su versión
    (catalogo.de_la_version)."""
    from maquinas.catalogo import normaliza_sistema
    principio = _del_sistema(sistema, otros)
    if not principio:
        return None
    encaja = re.search(principio + r'([0-9]{1,3}) ([0-9]{1,3}) ([0-9]{1,4})(?:(?: ?h ?| hotfix ?)([0-9]{1,3})(?: hotfix)?)?'
                       + BUILD + ETIQUETAS + '$', normaliza_sistema(texto))
    return _version(*encaja.groups()) if encaja else None


def lleva_la_version(texto, version):
    """¿Lleva ese texto esa versión exacta ('7.4.11', '10.2.4-h3') con sus números enteros, diga lo que diga alrededor
    («Cortafuegos 7.4.11 (sede)»)? No si es otra: «7.4.1» no es la 7.4.12 ni «10.2.4» la 10.2.4-h3 (ni al revés), y
    «7.4.11.2» tampoco. Para quedarse con el sistema operativo que ya tiene la máquina (catalogo.Altas)."""
    from maquinas.catalogo import normaliza_sistema
    partes = re.fullmatch(r'([0-9]+)\.([0-9]+)\.([0-9]+)(?:-h([0-9]+))?', version or '')
    if partes is None:
        return False
    numeros = ' '.join(rf'0*{int(n)}' for n in partes.groups()[:3])
    hotfix = rf'(?: ?h ?| hotfix ?)0*{int(partes[4])}' if partes[4] else ''
    return bool(re.search(rf'(?:^| )v?{numeros}{hotfix}(?! ?[0-9])(?! ?h ?[0-9]| hotfix)', normaliza_sistema(texto)))


def rama_del_nombre(texto, sistema, otros=True):
    """La rama («7.2») que dice el nombre (o un texto) de un sistema operativo del catálogo, si es de ese sistema
    («FortiOS», «PAN-OS»), escrito como sea: «FortiOS 7.2», «FortiOS v7.2», «FortiOS 7.2.x», «Forti OS 7.2»,
    «FortiOS7.2», «Fortinet FortiOS 7.2», «PANOS 10.2», «Palo Alto PAN-OS 10.2», con una etiqueta detrás («FortiOS 7.0
    LTS», «FortiOS 7.4 Mature», «FortiOS 7.4 (rama)») y, con otros, con uno de OTROS_NOMBRES_DEL_SISTEMA («FortiGate
    7.2», «Fortinet 7.2»). None si no es de ese sistema, no acaba en su rama o dice algo más («FortiOS 7.2.5», una
    versión exacta, no es la rama). Para no dar de alta otro igual y, en los de versión exacta, para su fin de soporte
    (catalogo.Altas.sistema)."""
    from maquinas.catalogo import normaliza_sistema
    principio = _del_sistema(sistema, otros)
    if not principio:
        return None
    # sin mayúsculas, tildes ni signos: los puntos separan («fortios v7 2 x»)
    encaja = re.search(principio + r'([0-9]{1,2}) ([0-9]{1,2})(?: x)?' + ETIQUETAS + r'(?: rama)?$',
                       normaliza_sistema(texto))
    return f'{int(encaja[1])}.{int(encaja[2])}' if encaja else None


def modelo_nuevo(sistema):
    """El nombre con el que se da de alta en el catálogo el modelo leído que no casa con ninguno (catalogo.py), o '' si
    lo leído no tiene la forma de un modelo:
    - de un Fortinet, su línea y su código como los escribe Fortinet («FGT_200F» y «FG-200F» son «FortiGate 200F»), con
      un código como los de sus modelos (CODIGO_DE_MODELO: no «FortiGate-Madrid01»);
    - de un Palo Alto, «PA-3220» o «PA-VM»;
    - de los demás (y lo de un Fortinet o un Palo Alto que no es de su línea, como un FortiSwitch), una referencia de
      una o dos palabras con letras y cifras, sin puntos (FORMA_DE_MODELO) ni palabras de una pieza («Chassis 1»,
      «Slot1», «Member 2»), ni una revisión («V01», «Ver 2») ni una arquitectura («X86-64»);
    y nunca uno de relleno («Unknown», «Default string»), solo cifras, el nombre del equipo ni su nº de serie."""
    texto = _texto(sistema.modelo)
    if not texto or _es_relleno(texto) or _es_del_equipo(texto, sistema):
        return ''
    familia = familia_del_sistema(sistema)
    if familia is not None and familia.fabricante == FORTINET:
        partes = linea_y_codigo(texto)
        if partes is not None:
            codigo = partes[1].upper()
            return f'{partes[0]} {codigo}' if CODIGO_DE_MODELO.match(codigo) else ''
    if familia is not None and familia.fabricante == PALO_ALTO and MODELO_PALO_ALTO.match(texto):
        return texto.upper()
    if not LARGO_DE_MODELO[0] <= len(texto) <= LARGO_DE_MODELO[1] or not FORMA_DE_MODELO.match(texto):
        return ''
    if REVISION.match(texto) or _clave(texto) in ARQUITECTURAS:
        return ''
    # cada palabra, también sin su número pegado («Chassis1» es «Chassis»)
    if any(p.lower() in NO_SON_DE_UN_MODELO or re.sub(r'[0-9]+$', '', p.lower()) in NO_SON_DE_UN_MODELO
           for p in re.split(r'[\s_+/()-]+', texto)):
        return ''
    return texto


def fabricante_nuevo(sistema):
    """El nombre con el que se da de alta en el catálogo el fabricante de lo leído, si no casa con ninguno: el de su
    FAMILIA (Fortinet, Palo Alto Networks) o el que dice el equipo (ENTITY-MIB o su número de empresa); '' si es de
    relleno, no tiene letras, es una IP, el nombre del equipo o solo una forma jurídica («Inc.», «S.L.»: no se sabría
    cuál es), o es el del agente SNMP y no el del equipo (Net-SNMP)."""
    from maquinas.catalogo import normaliza
    familia = familia_del_sistema(sistema)
    if familia is not None:
        return familia.fabricante
    texto = _texto(sistema.fabricante)[:100].strip()
    if (len(_clave(texto)) < 2 or not re.search(r'[a-z]', texto, re.I) or _es_relleno(texto) or not normaliza(texto)
            or _clave(texto) in SOLO_EL_AGENTE or _es_del_equipo(texto, sistema)):
        return ''
    try:
        ipaddress.ip_address(texto)
    except ValueError:
        return texto
    return ''
