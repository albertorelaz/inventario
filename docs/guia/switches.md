# Switches por SNMPv3

Cómo preparar un switch para que la aplicación lo lea por SNMPv3 (solo lectura, con autenticación y cifrado, y solo
desde el servidor del inventario) en los Juniper EX, los HPE Aruba (ArubaOS-Switch y AOS-CX) y los Extreme (EXOS,
Enterasys y VOSS), y qué lee de cada uno. Lo general de la lectura (los perfiles de acceso, **Probar**, la lectura
periódica, lo que se guarda) está en [SNMP](snmp.md).

De cada switch se lee:

- **El equipo**: su nombre, su modelo, su nº de serie y la versión de su sistema.
- **Los puertos**: nombre, descripción, estado y velocidad, si son de acceso (con su VLAN) o troncales (con sus
  VLANs), también los agregados (ae0, lag1, Trk1, Po1). Un puerto con el PVID 0 o 4095 que no va en ninguna VLAN
  sale sin modo, no de acceso ([Lo que guarda](snmp.md#lo-que-guarda-de-cada-equipo-de-red)).
- **La tabla de MACs**: qué MAC se ve en qué puerto y en qué VLAN, la que dice en qué boca está cada equipo.
- **Los vecinos LLDP**: qué switch, firewall o punto de acceso hay al otro lado de cada cable (Enlaces y el mapa).
- **La tabla ARP**, si el switch enruta (hace de puerta de enlace de alguna VLAN).

## Lo que hace falta en cada switch

1. **Un usuario de SNMPv3 de solo lectura**, con autenticación **SHA** y cifrado **AES** (AES de 128 bits). En el
   [perfil de acceso](snmp.md#perfiles-de-acceso) de la aplicación: SNMP v3, ese usuario, autenticación «SHA» y
   cifrado «AES», con sus dos claves (de 8 caracteres o más; mejor, largas y distintas). Si todos los switches llevan
   el mismo usuario y las mismas claves, basta un perfil para todos.
2. **Que solo acepte SNMP desde la IP del servidor del inventario.** Cada sistema lo hace a su manera (abajo).
3. **Una vista de solo lectura**, si el sistema tiene vistas. La aplicación nunca escribe en los equipos (ver [Solo
   lectura](snmp.md#solo-lectura)), pero así el switch tampoco lo dejaría.
4. **LLDP encendido** en todos los puertos (en casi todos lo está de fábrica), para que se vean los cables entre
   switches, firewalls y puntos de acceso.

En los ejemplos, el usuario es `inventario`, el servidor del inventario es `192.0.2.10` y las claves son
`<clave-auth>` y `<clave-cifrado>`: pon las tuyas. Una orden marcada **(sin comprobar)** es la que no hemos podido
comprobar en la documentación del fabricante para todas las versiones: pruébala antes con `?` en la consola del
switch, o en uno que no sea el principal.

Antes de cambiar nada, guarda una copia de la configuración del switch. Las listas de acceso de gestión (las que
limitan quién llega al switch) pueden dejarte fuera si se equivocan: aplícalas con la consola a mano o con un cambio
que se deshaga solo (en Junos, `commit confirmed`).

## Juniper EX (Junos)

Igual en los EX con ELS (EX2300, EX3400, EX4300, EX4600, QFX) y en los de antes (EX2200, EX3300, EX4200). En modo
configuración (`configure`):

```
set snmp v3 usm local-engine user inventario authentication-sha authentication-password "<clave-auth>"
set snmp v3 usm local-engine user inventario privacy-aes128 privacy-password "<clave-cifrado>"
set snmp view vista-inventario oid .1 include
set snmp v3 vacm security-to-group security-model usm security-name inventario group grupo-inventario
set snmp v3 vacm access group grupo-inventario default-context-prefix security-model usm security-level privacy read-view vista-inventario
```

Sin `write-view`, el grupo es de solo lectura. La vista `.1` deja leer todo el árbol; se puede limitar a lo que lee
la aplicación (ver [Lo que lee de cada uno](#lo-que-lee-de-cada-uno)), pero si falta una rama, lo de esa rama sale
vacío sin ningún error.

**Solo desde el servidor del inventario.** En Junos, la lista de clientes de SNMP (`client-list`) es solo para las
comunidades de v2c: para v3 se limita con un filtro en `lo0`, que es lo que protege al propio switch.

```
set policy-options prefix-list servidor-inventario 192.0.2.10/32
set firewall family inet filter proteger-switch term snmp-inventario from source-prefix-list servidor-inventario
set firewall family inet filter proteger-switch term snmp-inventario from protocol udp
set firewall family inet filter proteger-switch term snmp-inventario from destination-port snmp
set firewall family inet filter proteger-switch term snmp-inventario then accept
set firewall family inet filter proteger-switch term snmp-resto from protocol udp
set firewall family inet filter proteger-switch term snmp-resto from destination-port snmp
set firewall family inet filter proteger-switch term snmp-resto then discard
set firewall family inet filter proteger-switch term todo-lo-demas then accept
set interfaces lo0 unit 0 family inet filter input proteger-switch
commit confirmed 5
```

y, si sigues llegando al switch, `commit` antes de 5 minutos (si no, se deshace solo). **Si `lo0` ya tiene un filtro**
(`show configuration interfaces lo0`), no pongas otro: añade los dos primeros términos (`snmp-inventario` y
`snmp-resto`) al que ya tiene, delante de los suyos (`insert ... before`).

**LLDP.** Está encendido de fábrica en los EX. Si no:

```
set protocols lldp interface all
set protocols lldp port-id-subtype interface-name
```

La segunda (desde Junos 12.3) hace que el switch anuncie sus puertos por su nombre (`ge-0/0/1`) y no por su número
interno (`533`): así los vecinos (y los Enlaces de la aplicación) dicen el puerto por el que se le conoce.

## HPE Aruba con ArubaOS-Switch

Los 2530, 2540, 2920, 2930F/M, 3810 y 5400R (y los ProCurve de antes), en modo configuración (`configure`):

```
snmpv3 enable
snmpv3 user inventario auth sha <clave-auth> priv aes <clave-cifrado>
snmpv3 group operatorauth user inventario sec-model ver3
write memory
```

- `snmpv3 enable` puede preguntar si se crea un usuario inicial y si v1/v2c pasan a ser de solo lectura: el usuario
  inicial no hace falta.
- `operatorauth` es el grupo de solo lectura que trae el switch (con autenticación; el cifrado lo pone el usuario).
  ArubaOS-Switch no tiene vistas propias: el grupo de operador ya no deja escribir.
- `snmpv3 only` corta SNMP v1 y v2c. Ponlo cuando el resto de lo que lee el switch por SNMP (otras herramientas) ya
  use v3.

**Solo desde el servidor del inventario.** ArubaOS-Switch lo hace con los gestores autorizados, que limitan **toda**
la gestión del switch (consola por red, web y SNMP), no solo SNMP: en cuanto hay uno, solo esos llegan. Pon antes
los de quien administra el switch, con acceso de administrador, y después el del servidor, de solo lectura:

```
ip authorized-managers 192.0.2.50 255.255.255.255 access manager
ip authorized-managers 192.0.2.10 255.255.255.255 access operator
```

(`192.0.2.50`, el equipo o la red de administración: cámbialo por el tuyo). Si tu versión tiene `access-method`
detrás (`... access operator access-method snmp`) **(sin comprobar)**, el del servidor puede quedarse solo con SNMP.
Si no quieres tocar los gestores autorizados, limita el SNMP en el cortafuegos o en la lista de acceso de la VLAN de
gestión.

**LLDP.** Encendido de fábrica. Si no: `lldp run`, y en los puertos donde esté apagado,
`lldp admin-status <puertos> tx_rx`.

## HPE Aruba con AOS-CX

Los 6000, 6100, 6200, 6300, 6400, 8100, 8320, 8325, 8360... AOS-CX trae SNMP apagado. En modo configuración
(`configure terminal`):

```
snmp-server vrf mgmt
snmpv3 user inventario auth sha auth-pass plaintext <clave-auth> priv aes priv-pass plaintext <clave-cifrado>
snmpv3 user inventario access-level ro
write memory
```

- `snmp-server vrf mgmt` enciende SNMP en la VRF del puerto de gestión. Si el servidor llega al switch por una VLAN
  de datos (una interfaz `vlan` con IP), es `snmp-server vrf default`. Pueden ir las dos.
- `access-level ro` (solo lectura) está desde la 10.09; en las anteriores, esa línea da error y se quita.
- AOS-CX no tiene vistas propias para un usuario de v3: el `access-level ro` es lo que no le deja escribir.

**Solo desde el servidor del inventario.** Con una lista de acceso en el plano de control de la VRF **(sin
comprobar)**. Vale para todo lo que llega al switch por esa VRF, no solo SNMP: por eso acaba dejando pasar lo demás.

```
access-list ip proteger-switch
    10 permit udp 192.0.2.10 any eq 161
    20 deny udp any any eq 161
    30 permit any any any
apply access-list ip proteger-switch control-plane vrf mgmt
```

(y la misma línea `apply` con `vrf default`, si SNMP va también por ella). Si la VRF ya tiene una lista en el plano de
control (`show access-list control-plane`), añade las dos primeras reglas a esa, delante de las suyas.

**LLDP.** Encendido de fábrica (la orden `lldp`, y en cada interfaz `lldp transmit` y `lldp receive`).

## Extreme EXOS

Los Summit y los X440, X450, X460, X620, X670, X690... con ExtremeXOS (Switch Engine en los nuevos):

```
configure snmpv3 add user inventario authentication sha <clave-auth> privacy aes 128 <clave-cifrado>
configure snmpv3 add mib-view vista-inventario subtree 1
configure snmpv3 add group grupo-inventario user inventario sec-model usm
configure snmpv3 add access grupo-inventario sec-model usm sec-level priv read-view vista-inventario
enable snmp access snmpv3
save configuration
```

- Sin `write-view`, el grupo no puede escribir (la de por defecto es ninguna).
- Si una clave lleva caracteres raros, ponla entre comillas.
- En los EXOS de antes de la 15, el cifrado puede ser solo `des`: si `aes 128` da error, actualiza el switch antes
  de bajar a DES **(sin comprobar)**.
- `disable snmp access snmp-v1v2c` corta v1 y v2c, cuando nada más los use.

**Solo desde el servidor del inventario.** Con un perfil de acceso de SNMP: una política (un fichero `.pol` en el
switch, con `edit policy inventario-snmp.pol`) que solo deje la IP del servidor:

```
entry servidor-inventario {
    if {
        source-address 192.0.2.10/32;
    } then {
        permit;
    }
}
```

y después `configure snmp access-profile inventario-snmp readonly`. Lo que no casa con ninguna entrada se rechaza.
En la política de SNMP solo vale la dirección de origen.

**LLDP.**

```
enable lldp ports all
configure lldp ports all advertise system-name
configure lldp ports all advertise port-description
configure lldp ports all advertise management-address
```

## Enterasys y Extreme EOS

Los Enterasys (y los Extreme con EOS) B5, C5, G3, A4, S-Series, K-Series y 7100. Desde el modo `su`:

```
set snmp user inventario authentication sha encryption aes
set snmp view viewname vista-inventario subtree 1
set snmp group grupo-inventario user inventario security-model usm
set snmp access grupo-inventario security-model usm privacy read vista-inventario
```

- `set snmp user` pide las dos claves (la de autenticación y la de cifrado), cada una dos veces, sin que se vean.
  Así está en los S-Series, K-Series y 7100; en los B5, C5 y G3 **(sin comprobar)** mira con `set snmp user ?` si
  lleva `encryption aes` o solo DES.
- Sin `write`, el grupo es de solo lectura. Sin `read`, no puede leer nada: la vista hace falta.

**Solo desde el servidor del inventario.** No hemos encontrado en EOS una forma de limitar SNMPv3 por IP: limítalo
en el cortafuegos o en la lista de acceso de la VLAN de gestión.

**LLDP** **(sin comprobar)**: `set lldp port status both <puertos>` y
`set lldp port tx-tlv port-desc sys-name mgmt-addr <puertos>` (los TLV separados por espacios; los
puertos, por ejemplo, `ge.1.1-48`).

## Extreme VOSS

Los VSP 4000, 7000, 8000 y 9000 y los 5520/7520 con Fabric Engine (VOSS), **(sin comprobar)**, en modo
configuración:

```
snmp-server user inventario group grupo-inventario sha <clave-auth> aes <clave-cifrado>
snmp-server group grupo-inventario "" auth-priv read-view root
snmp-server view root 1
```

La lectura de los VOSS está probada con grabaciones de equipos de verdad (ver abajo), pero no estas órdenes: sigue la
guía de usuario de VOSS de tu versión («SNMP Configuration Using CLI») si no las acepta.

## Comprobarlo

1. En la aplicación, crea el perfil de acceso (SNMP v3, usuario `inventario`, SHA y AES, con sus claves) y pónselo a
   un switch.
2. En la ficha del perfil, **Probar** con ese switch: dice su nombre, su modelo, su nº de serie, su versión y
   cuántos puertos tiene. Si falla, dice por qué ([Si falla](snmp.md#si-falla)).
3. Para verlo todo (las VLANs de cada puerto, la tabla de MACs, los vecinos y la tabla ARP), en el servidor:

```
sudo docker compose exec descubrimiento python manage.py snmp 192.0.2.20 --v3 --usuario inventario --auth SHA --priv AES
```

pide las dos claves sin que se vean (no quedan en el historial de la consola). Con `--json`, cada MAC con su puerto
y su VLAN. La línea «Enruta:» dice si el switch enruta: solo las direcciones de los que enrutan cuentan para la
[puerta de enlace de los segmentos](snmp.md#puerta-de-enlace-y-vlan-de-los-segmentos). En uno solo de nivel 2 tiene
que salir «no» (o «no lo dice»); si sale «sí», mira antes lo que cambiaría con `lee_snmp --simular`.

Si salen el sistema y los puertos pero no las VLANs, las MACs o los vecinos, casi siempre es la vista: el usuario no
puede leer esa rama.

## Lo que lee de cada uno

Solo consultas (GET, GETNEXT y GETBULK), con las MIBs estándar primero; lo del fabricante solo para lo que estas dejan
vacío, con **una sola consulta más** para el equipo (y ninguna si no falta nada). Las ramas que tiene que poder leer el
usuario, si la vista no es el árbol entero (`1`):

| Rama | Para qué |
|---|---|
| `1.3.6.1.2.1.1` (system), `1.3.6.1.2.1.47` (ENTITY-MIB) | Nombre, descripción, modelo, nº de serie y versión |
| `1.3.6.1.2.1.2` y `1.3.6.1.2.1.31` (IF-MIB) | Los puertos |
| `1.3.6.1.2.1.17` (BRIDGE-MIB y Q-BRIDGE-MIB) | Las VLANs de cada puerto y la tabla de MACs |
| `1.3.111.2.802.1.1.4` (IEEE8021-Q-BRIDGE-MIB) | Las VLANs de los AOS-CX que no las dan en Q-BRIDGE-MIB |
| `1.0.8802.1.1.2` (LLDP-MIB) | Los vecinos |
| `1.3.6.1.2.1.4` (IP-MIB) | La tabla ARP, las IPs del propio switch y si enruta (ipForwarding) |
| `1.3.6.1.2.1.25` (HOST-RESOURCES-MIB) | La memoria y, en los Juniper, la versión si no la dice otra |
| `1.3.6.1.4.1.2636` (Juniper), `1.3.6.1.4.1.11` (HP), `1.3.6.1.4.1.1916` (Extreme), `1.3.6.1.4.1.2272` (VOSS y BOSS) | Lo del fabricante (abajo) |

De cada fabricante, lo que no dan las MIBs estándar:

- **Juniper.** Junos no da el chasis en ENTITY-MIB: el nº de serie es el de JUNIPER-MIB (jnxBoxSerialNo); el modelo,
  el de la descripción del equipo (`ex3400-48t` → EX3400-48T) o, si se ha cambiado, el del miembro 0 del Virtual
  Chassis o el de jnxBoxDescr; la versión, la del miembro 0 (`18.4R4`) o la de la descripción. En los EX con ELS, los
  puertos de cada VLAN vienen en texto («3,490,491») y la VLAN de cada MAC sale de JUNIPER-L2ALD-MIB (Q-BRIDGE-MIB
  solo da su base de datos de MACs, un número que no es la VLAN). En los SRX y los EX sin ELS, el vecino que LLDP da
  en una unidad (`ge-0/0/0.0`) va a su puerto (`ge-0/0/0`).
- **ArubaOS-Switch.** Sin ENTITY-MIB (muchos no la dan), el nº de serie y la versión de las MIBs de HP
  (hpHttpMgSerialNumber y hpSwitchOsVersion) y el modelo, su part number, de la descripción (`J9775A`, como lo da
  ENTITY-MIB). Los trunks (Trk1) son puertos, con sus VLANs y sus MACs.
- **AOS-CX.** Lo de ENTITY-MIB; si no dice cuál es el chasis, el de su índice 1 o, en un apilado (VSF), el 101001, y
  el part number y la versión de la descripción (`Aruba JL679A 6100 ... PL.10.10.0002`). Las VLANs, de
  IEEE8021-Q-BRIDGE-MIB si no están en Q-BRIDGE-MIB. Las MACs de los 8325 con la 10.04, de BRIDGE-MIB (sin VLAN).
- **EXOS.** El modelo y la versión que corre, de la descripción (`ExtremeXOS (X460-48p) version 15.6.1.4`); el nº de
  serie, de extremeSystemID. Las VLANs, de Q-BRIDGE-MIB desde la 16 y de EXTREME-VLAN-MIB en las de antes. De un
  apilado (`Stack`) no sale el modelo.
- **VOSS.** El nº de serie y la versión de RAPID-CITY (rcChasSerialNumber, rcSysVersion) y el modelo de la descripción
  (`VSP-8608`). Los puertos de las VLANs y de la tabla de MACs van por su ifIndex (el switch no relaciona sus puertos
  del bridge con sus interfaces). Las MACs que se ven por un MLT vienen con el ifIndex «lógico» del MLT, que no
  siempre es un puerto del switch: si lo es (un agregado), van al MLT, como en los demás agregados (Po1, ae0, Trk1,
  lag1); si no, al primero de sus puertos que esté conectado (el de ifIndex más bajo; si no hay ninguno conectado, el
  primero), y la lectura lo dice en un aviso con los puertos del MLT: al final de `manage.py snmp`
  ([Comprobarlo](#comprobarlo), paso 3) y en la línea del switch de la lectura periódica (`docker compose logs
  lecturas`; detrás de los demás avisos y, con decenas de MLT, solo los que caben: [La lectura
  periódica](snmp.md#la-lectura-periódica)). No es uno de los «Avisos del escáner». El MLT y sus puertos salen de
  RC-MLT-MIB (rcMltIfIndex y rcMltPortMembers), que solo se lee si hay MACs en un ifIndex que no es un puerto; si el
  switch no la da, da un error de SNMP al leerla (con un aviso; el switch no sale con error) o el MLT no dice sus
  puertos en rcMltPortMembers (los de un MLT con LACP pueden estar solo en rcMltConfiguredMembers, que no se lee), esas
  MACs van sin puerto. Probado con la tabla de MACs de grabaciones de VOSS de verdad y una tabla de los MLT inventada:
  no hemos podido probarlo con la de un switch de verdad.

  **Si el MLT va a otro switch** (un uplink, o el que une dos cores), por él se ven las MACs de todo lo que hay detrás
  del otro, y la lectura las deja en el primero de sus puertos, como si esos equipos estuvieran enchufados ahí:
  «Conectada a» de sus máquinas puede salir en ese puerto del VOSS en vez de en el del switch donde están, y las MACs
  que no son de nadie pueden dar avisos de equipo desconocido (U) en él. Dos arreglos:

  - Enciende **LLDP** en los puertos del MLT de los dos switches (y que el otro esté en el inventario: se reconoce por
    su nombre, [SNMP](snmp.md#lo-que-guarda-de-cada-equipo-de-red), paso 2). Desde la siguiente lectura, cada puerto del
    MLT queda en un enlace con el otro switch y cuenta como enlace.
  - O marca en Puertos los puertos del MLT (los del aviso, «sus puertos: «1/1», «1/2»»; todos: si el primero se cae, sus
    MACs van al siguiente) como **Es enlace (a mano)**, que la lectura no toca. «Es enlace» se calcula al mirarlo:
    «Conectada a» cambia en cuanto lo guardas, sin esperar a otra ronda, y desde la siguiente esos puertos ya no dan
    avisos U (los que ya hubiera dado siguen en Avisos del escáner hasta que los revises).

  Lo mejor es hacerlo antes de la primera ronda del VOSS, la que crea sus puertos en Puertos: en cuanto tiene perfil,
  entra en la siguiente ([La lectura periódica](snmp.md#la-lectura-periódica)), y `lee_snmp --simular` solo lee las
  máquinas que ya lo tienen. Así que, antes de ponerle el perfil, mira si sale el aviso del MLT con `manage.py snmp`
  ([Comprobarlo](#comprobarlo), paso 3), que no lo necesita. Si sale y ese MLT va a otro switch, enciende LLDP o crea
  tú en Puertos, en la máquina del VOSS, cada puerto del MLT con el nombre exacto del aviso y marcado
  **Es enlace (a mano)**: la lectura busca los puertos por su nombre, usa esos y no les quita la marca. Después, ponle
  el perfil. Si ya lo tiene, marca los puertos en cuanto la primera ronda los cree y revisa los avisos U que haya dado
  en ellos.
- **BOSS (ERS).** El modelo y la versión de la descripción si no los da ENTITY-MIB; los troncales, de RAPID-CITY.
- **Enterasys.** El modelo y la versión de la descripción (`Enterasys Networks, Inc. B5G124-48P2 Rev 06.81.05.0003`);
  el nº de serie, el de ENTITY-MIB si lo da.

**Con los catálogos.** El fabricante es el de ENTITY-MIB o el del número de empresa de su sysObjectID: Juniper; HP
para ArubaOS-Switch y Aruba para AOS-CX; Extreme Networks para EXOS, VOSS, BOSS y Enterasys (que hoy son de Extreme).
El modelo es el de ese fabricante en tu catálogo con el nombre o el part number leído (J9775A, JL679A, EX4300-48MP,
X460-48p) o, si ese fabricante no lo tiene, el único modelo de cualquier fabricante que lo lleva. Si no casa con
ninguno, se da de alta como el de cualquier equipo ([Lo que no está en el catálogo](snmp.md#lo-que-no-está-en-el-catálogo)):
el modelo leído («HP J9775A») y, si el fabricante no está en el catálogo ni se le parece, también él («HP», «Aruba»),
y la máquina va con ellos aunque tuviera otro puesto a mano. **Antes de la primera ronda**: pon el part number en los
modelos de tus switches (con él casan aunque el fabricante leído sea otro: «HP» puede ser tu «HP Inc.»); pon en los
«Textos que lo identifican» de cada fabricante los nombres con los que salen (HP, HPE, Aruba, Hewlett-Packard;
Juniper; Extreme, Enterasys, Avaya, Nortel), salvo el que ya identifica a otro («HP», si tienes «HP Inc.»), y mira con
`manage.py lee_snmp --simular` lo que cambiaría en cada máquina y lo que se daría de alta, sin guardar nada; sin
`--equipo`, también la puerta de enlace de los segmentos que cambiaría: que ninguna pase a la IP de gestión de un
switch ([Para verlo antes](snmp.md#puerta-de-enlace-y-vlan-de-los-segmentos)). El
sistema operativo casa también con su nombre delante de la versión: «Junos 18.4R4», «ArubaOS-Switch YA.16.11.0014» o
«ArubaOS-Switch 16.11.0014», «AOS-CX 10.10.0002», «EXOS 15.6.1.4», «VOSS 6.2.0.2». Si no casa con ninguno del catálogo,
no se da de alta ninguno (tampoco su rama, «Junos 18.4») y la máquina se queda con el que tiene; para que case uno
escrito de otra forma («Junos OS 18.4R4»), pon lo leído en sus «Textos que lo identifican».

## Lo que todavía no se lee

- **Los EX sin ELS** (EX2200, EX3300, EX4200 con Junos de antes de ELS): no hemos podido probar con un equipo de
  verdad qué dan sus VLANs por Q-BRIDGE-MIB; si sus puertos salen sin modo, sus VLANs están en JUNIPER-VLAN-MIB, que
  todavía no se lee.
- **La tabla de MACs de los EXOS**: ninguna grabación de un EXOS la tenía. Si el switch no la da por BRIDGE-MIB o
  Q-BRIDGE-MIB, sale vacía.
- **Un agregado que une dos switches** (Po1, Trk1, ae0, lag1, o el MLT de un VOSS) no es un enlace por sí solo: LLDP
  anuncia cada cable en su puerto. Las MACs del otro switch que se ven por él pueden dar avisos de equipo desconocido si
  son pocas: marca el agregado (en un MLT que no es un puerto, sus puertos, los que dice el aviso) como **Es enlace (a
  mano)** en Puertos.
