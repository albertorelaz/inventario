# SNMP

La aplicación lee por SNMP los switches, los routers y los servidores que tienen un perfil de acceso, cada «Minutos
entre consultas SNMP» de los [Ajustes](ajustes.md#escáner) (60 si no se cambia), y lo leído pasa al inventario como
dice [Lo que guarda de cada equipo de red](#lo-que-guarda-de-cada-equipo-de-red). Cómo va cada equipo se ve en
**Lecturas SNMP** ([La lectura periódica](#la-lectura-periódica)). `manage.py snmp` sirve para comprobar qué se lee de
un equipo, sin guardar nada.

La aplicación solo lee (GET, GETNEXT y GETBULK): nunca escribe nada en los equipos (ver [Solo
lectura](#solo-lectura)). Cómo preparar los switches de Juniper, HPE Aruba y Extreme para leerlos por SNMPv3, y qué se
lee de cada uno, está en [Switches por SNMPv3](switches.md).

## Perfiles de acceso

En **Descubrimiento → Perfiles de acceso** se guarda cómo entra la aplicación a leer los equipos: SNMP v2c con su
comunidad, o SNMP v3 con su usuario, su autenticación y su cifrado; el puerto (161), la espera por intento (de 1 a 60
segundos) y los reintentos (hasta 10). Varios equipos comparten un perfil. Los ven los dos grupos; solo la
administración los crea, los cambia, los borra y los prueba.

- **La comunidad y las claves solo se escriben.** Se guardan cifradas y no se vuelven a enseñar: ni en la ficha, ni
  en la lista, ni en el historial (que dice cuándo se escribió cada una, sin su valor), ni en lo exportado. Al
  editar, dejarlas vacías deja las que había.
- **Se cifran con la clave del servidor**, `INVENTARIO_CLAVE_CIFRADO`, en el `.env`. Sin ella no se pueden guardar
  perfiles, y la lista y el formulario lo dicen. La copia de la base no lleva esa clave: guarda una copia del `.env`
  fuera del servidor. Si se pierde o cambia, lo guardado ya no se puede leer: la ficha de cada perfil lo dice y hay
  que volver a escribir sus claves (el resto del inventario no se pierde).
- **Lo que deja de usarse se borra.** Al pasar un perfil a SNMP v3 se borra su comunidad; a v2c, su usuario y lo de
  v3; y la clave de una autenticación o un cifrado que se pone en «Ninguno», también.
- Los cortafuegos que no dan su tabla ARP por SNMP se leen por su API, con el tipo «API XML del cortafuegos
  (PAN-OS)»: ver [La API de los cortafuegos](cortafuegos.md). En esos perfiles (y en los de Proxmox VE y vCenter:
  [Proxmox VE y vCenter](hipervisores.md#en-el-inventario)), al añadir una huella del certificado o al quitarlas todas,
  la clave guardada no se queda sin volver a escribirla.
- Los clústeres de Proxmox VE y de vCenter se leen por su API, con los tipos «API de Proxmox VE» y «API de vCenter»
  (el perfil va en el clúster, no en las máquinas): ver [Proxmox VE y vCenter](hipervisores.md).
- No se importan (las claves no van en un Excel) ni van en el Excel de todo el inventario (exporta_global): en otra
  instalación se crean a mano. Se exportan sin la comunidad ni las claves.
- Las máquinas y los clústeres llevan el suyo por su nombre (la columna «Perfil de acceso»). Al importar, uno que no
  existe es un error de la celda en una hoja suelta («créalo antes»); en el Excel entero (con importa_global, al
  sobrescribir o fusionar, o con varias hojas en la web) es un aviso y la celda se queda vacía, para que el libro de
  una instalación se pueda cargar en otra con los perfiles aún sin crear. Si se crean antes en la nueva, con el mismo
  nombre, se vuelven a enlazar solos. Un clúster solo lleva uno de Proxmox VE o de vCenter, y una máquina, uno que no
  sea de esos: otro (un Excel de antes, con un clúster con uno de SNMP) cuenta igual que uno que no existe. Al
  actualizar la aplicación, a un clúster que llevaba uno de SNMP o del cortafuegos se le quita (sale en su historial,
  firmado «Migración»): no servía para nada y no dejaba guardar ni el clúster ni el perfil.

### Quién decide adónde van las claves

Con el perfil de una máquina, la lectura le manda la comunidad o las claves (en claro con v2c), así que solo la
administración (quien puede cambiar los perfiles de acceso) decide a qué equipo van:

- **El perfil de una máquina o de un clúster solo lo pone, lo cambia o lo quita la administración.** A los demás (como
  «Uso diario») el campo les sale sin poder tocarlo en el formulario (lo que manden no cuenta), y al importar, una
  fila que lo pone, lo cambia o lo vacía es un error («No tienes permiso para poner o cambiar el perfil de acceso»).
  Una fila que dice el que ya tiene, como lo exportado, no cambia nada y no da error.
- **El destino queda confirmado.** Al ponerle el perfil, el sitio en el que se lee en ese momento (su IP principal o,
  si no tiene, su nombre) queda como su **destino confirmado**; lo mismo al darla de alta con su perfil y su IP
  principal en una importación o desde un equipo descubierto («Dar de alta»), y cuando la administración le cambia el
  perfil (en su formulario o con una importación) o la IP principal o el nombre en su formulario, si el de antes
  estaba confirmado: uno que cambió otro sigue por confirmar aunque se le cambie el perfil (se confirma aparte,
  mirándolo). Las que ya tenían perfil al actualizar se quedan con el de ese momento.
- **Si su destino cambia sin la administración, no se le manda nada.** La IP principal y el nombre los cambia también
  quien edita las máquinas o las IPs (también la dirección de su IP principal, en la ficha de la IP), el escáner o una
  importación. Hasta que alguien de la administración lo confirme, la lectura periódica no le manda las claves (sale
  como **Aviso de configuración**: «Ha cambiado adónde se lee: ahora sería 192.0.2.60 (antes, 192.0.2.50)… No se le
  ha mandado nada.»), **Probar** tampoco, y la [exportación a Nagios](nagios.md) la deja sin su servicio SNMP.
- **Confirmarlo**: arriba en **Lecturas SNMP**, **Destinos por confirmar** dice cada uno, con el confirmado y el de
  ahora. Compruébalo (que ese equipo es el suyo) y pulsa **Confirmar** (solo la administración; los demás lo ven sin
  el botón). Si ha vuelto a cambiar desde que abriste la página, no confirma nada y lo dice. Queda en el historial de
  la máquina («Destino confirmado») y en el registro de la aplicación, con quién lo confirmó. Si el destino nuevo no es
  el suyo, corrígelo en su ficha (o quítale el perfil) en vez de confirmarlo.
- **Un clúster no tiene nada que confirmar.** Se lee por la API de su hipervisor en el **servidor de su perfil**
  (vCenter o un nodo de Proxmox VE), con el puerto y la huella del certificado del perfil: nada del clúster ni de sus
  máquinas (su nombre, sus hosts, sus IPs), que cambian también otros, dice adónde va el secreto. Y el perfil solo lo
  edita la administración: con otro servidor (u otro tipo), con una huella del certificado nueva o sin ninguna, el
  secreto o la contraseña se vuelven a escribir. Además, al conectar y antes de mandar nada, se mira la IP a la que
  lleva de verdad el servidor del perfil (si es un nombre, la decide el DNS): si es la del propio servidor del
  inventario o una que no es de un equipo (de enlace local, de multidifusión, reservada...), no se le manda nada, y
  una IP pública solo con la huella del certificado en el perfil. Así que quien no puede cambiar los perfiles no lleva
  el secreto a otro sitio ni por el clúster ni por el perfil ([Proxmox VE y vCenter](hipervisores.md#en-el-inventario)).
  Un perfil de hipervisor no se pone en una máquina: la leería en su IP principal o su nombre.
- **Lo guardado no va a otro certificado sin volver a escribirlo.** En un perfil de una API (la del cortafuegos, la de
  Proxmox VE o la de vCenter), al añadir una huella del certificado o al quitarlas todas: el secreto de Proxmox VE o
  la contraseña de vCenter hay que volver a escribirlos (el formulario lo pide), y la clave de API del cortafuegos, si
  no se escribe otra vez en el mismo **Editar**, se borra, con un aviso (se vuelve a obtener con **Obtener la clave de
  API**: [La API de los cortafuegos](cortafuegos.md#en-el-inventario)). Quitar una huella de varias, o cambiar el
  puerto, no lo pide.

### Probar un perfil

En la ficha de un perfil, **Probar** (solo la administración) lee un equipo con él y enseña su nombre, su
descripción, su fabricante, su modelo, su nº de serie, su versión, su memoria (si la dice) y cuántos puertos tiene; de
un Fortinet, también lo que no da por ENTITY-MIB ([Los Fortinet](#los-fortinet-y-otros-fabricantes)). No guarda nada
ni escribe en el equipo: sirve para saber si el perfil vale para ese equipo antes de usarlo. Se elige una de las
máquinas que se leen con ese perfil (el «Perfil de acceso» de su ficha: nadie manda las claves a un equipo cualquiera),
y se lee en su IP principal o, si no tiene, por su nombre, solo si es su destino confirmado ([Quién decide adónde van
las claves](#quién-decide-adónde-van-las-claves)); se le mandan la comunidad o las claves del perfil (por eso solo lo
puede hacer la administración).

- Se lee con una espera corta propia (3 segundos y 1 reintento), aunque la del perfil sea más larga: la página se
  corta a los 60 segundos, y así el «no responde» llega siempre antes.
- Un perfil que todavía no tiene ninguna máquina no tiene nada que probar: lo dice. El perfil de una máquina se pone en
  su formulario (Administración) o en la columna «Perfil de acceso» de la hoja «Máquinas»; la ficha del
  perfil dice en «Relacionado» cuántas máquinas y clústeres lo usan.
- Si falla, dice por qué, como abajo en [Si falla](#si-falla): no responde, la clave no es esa, el equipo no conoce ese
  usuario... Si falta la clave de cifrado del servidor, o las claves del perfil no se pueden leer con ella, lo dice y no
  manda nada.

## Probar un switch o un router

Para verlo todo (la tabla de MACs, los vecinos y la tabla ARP, además del sistema y los puertos), sin perfil: en el
servidor, en `/srv/inventario`, desde el contenedor del descubrimiento (que usa la red del servidor):

```
sudo docker compose exec descubrimiento python manage.py snmp 192.0.2.1
```

Con SNMP v2c pide la comunidad. Con SNMP v3:

```
sudo docker compose exec descubrimiento python manage.py snmp 192.0.2.1 --v3 --usuario lector --auth SHA --priv AES
```

y pide las claves de autenticación y de cifrado. La comunidad y las claves se escriben sin que se vean, así no quedan
en el historial de la consola.

| Opción | Para qué |
|---|---|
| `--v3` | SNMP v3. Sin ella, v2c con comunidad |
| `--usuario` | El usuario de SNMP v3 (obligatorio con `--v3`) |
| `--auth` | Autenticación de v3: MD5, SHA, SHA224, SHA256, SHA384 o SHA512 |
| `--priv` | Cifrado de v3: DES, 3DES, AES, AES192 o AES256 |
| `--puerto` | Si no es el 161 |
| `--sin-macs` | Sin la tabla de MACs, que en equipos grandes tarda |
| `--software` | También el software instalado, comparado con el catálogo y con su máquina del inventario (sin guardar nada) |
| `--maquina NOMBRE` | Con `--software`: la máquina del inventario con la que se compara (sin ella, la que tiene esa IP principal o ese nombre) |
| `--json` | Todo lo leído, en JSON |

El equipo tiene que dejar consultar por SNMP desde la IP del servidor (UDP, puerto 161).

## Qué enseña

- **El sistema**: nombre, descripción, fabricante, modelo, nº de serie, versión, ubicación, cuánto tiempo lleva
  encendido y, si lo dice (HOST-RESOURCES-MIB, sobre todo los servidores), su memoria. De los Fortinet, los Palo
  Alto y los switches de Juniper, HPE Aruba y Extreme, lo que no dan por ENTITY-MIB, de sus propias MIBs ([Los
  Fortinet](#los-fortinet-y-otros-fabricantes)).
- **Los puertos**: su nombre, estado y velocidad, si son de acceso (con su VLAN) o troncales (con sus VLANs), cuántas
  MACs se ven en cada uno y su descripción.
- **La tabla de MACs**: cuántas hay.
- **Los vecinos** que anuncian por LLDP y CDP los equipos de al lado: en qué puerto está cada uno, con su nombre, su
  puerto y su IP. De dónde sale cada cable.
- **La tabla ARP** de un router o un switch de capa 3: cuántas entradas tiene.
- **Las direcciones del equipo**: sus propias IPs con su prefijo (192.0.2.1/24) y la interfaz en la que está cada
  una, por ejemplo la interfaz de VLAN de un switch de capa 3 (Vlan20). Solo IPv4, sin la de loopback (127.0.0.1).
  Salen de la tabla de direcciones de siempre (ipAddrTable) o, si el equipo no la tiene, de la nueva de IP-MIB
  (ipAddressTable), y en esa sin las de difusión. Si el equipo no dice el prefijo de una, sale sin él.
- **El software instalado**, solo con `--software`: cuántos programas da la tabla de software de HOST-RESOURCES-MIB
  (hrSWInstalledTable), sin el sistema operativo ni los controladores. La dan sobre todo los servidores con un agente
  SNMP (Linux con net-snmp, Windows con su servicio SNMP); los switches casi nunca. Y, comparado con el inventario sin
  guardar nada, lo que se daría de alta en el catálogo (con el texto leído, si se parte), lo que casa con uno escrito a
  mano, lo que ya está en el catálogo tal cual y lo que no se apunta por Ajustes y, en su máquina, cuántos se
  apuntarían y se pondrían al día y lo que se quitaría, con el porqué ([El software instalado de los
  servidores](#el-software-instalado-de-los-servidores)).

Con `--json` sale todo lo leído, también cada MAC con su puerto y su VLAN, cada entrada ARP con su IP y su MAC (qué
IP tiene cada equipo, también en las redes que el escáner no ve por ARP), cada dirección del equipo con su prefijo y
el número de su interfaz, y, con `--software`, el nombre de cada programa. Si un equipo no tiene alguna de esas
tablas, esa parte sale vacía. Si no se ha podido leer la tabla de MACs de alguna VLAN, sale un aviso al final.

Para leer todo eso solo hacen falta consultas (GET, GETNEXT y GETBULK): el equipo no cambia, y la vista de SNMP de solo
lectura que se le dé al servidor basta.

### Un valor que no se entiende

Hay equipos que dan algún valor que no es lo que dice su MIB: la velocidad o un número de puerto como texto, una MAC
corta, un número negativo o imposible (un puerto de 100 Tb/s, una memoria de varios PB), un nombre o una descripción
que no está en UTF-8 (en Latin-1, por ejemplo «Almacén» escrito por un equipo antiguo), un mapa de VLANs que no es un
mapa. Un valor así **nunca tira la lectura del equipo**:

- Se salta ese valor, o esa fila de su tabla, y lo demás se lee. Nunca se queda un valor equivocado: lo que no se
  entiende sale vacío. Un puerto con una velocidad imposible sale sin velocidad (como uno desconectado); una MAC que no
  tiene 6 bytes, sin MAC; una fila de la tabla de MACs con el puerto o la MAC rotos, fuera; una VLAN que no está entre
  1 y 4094, sin VLAN.
- Lo que no se puede saltar sin cambiar lo que dicen los demás no se salta: los puertos de una VLAN (con o sin
  etiqueta) que no son un mapa, si un puerto etiqueta (los Extreme VOSS y BOSS) o si es troncal (los Cisco), o el
  número de una VLAN con puertos (los EXOS), cuando no se entienden. Saltándolos, un troncal parecería de acceso, o uno
  de acceso troncal: las VLANs de ese equipo salen vacías, con el aviso de abajo.
- Un número que llega como texto de cifras («1000000000») vale como el número. Un texto que no es UTF-8 se lee como
  lo escriben los equipos de Windows o en Latin-1, sin los caracteres de control; si solo algún byte no lo es (una «º»
  escrita en Latin-1 en una descripción en UTF-8), solo ese byte: las tildes de lo demás no cambian. Si el equipo corta
  el texto por bytes a medias de una letra (la descripción de un puerto, ifAlias, tiene como mucho 64), esa media letra
  no sale. Una interfaz con el número 0 (los números de interfaz empiezan en el 1, pero algún equipo numera así un
  puerto de verdad) se lee como las demás.
- La velocidad sale de ifHighSpeed y, si no la da o da algo que no puede ser, de ifSpeed. El ifSpeed 4294967295 quiere
  decir «más de lo que cabe»: no se toma como velocidad.
- Si aun así algo que da el equipo hace fallar una parte entera (la tabla de MACs, los vecinos, la tabla ARP, sus
  direcciones, sus VLANs), esa parte sale vacía con un aviso, «No se ha podido leer la tabla ARP: el equipo da un valor
  que no se entiende», y las demás se leen y se guardan. Las VLANs, ni a medias: si fallan, ningún puerto cambia de
  modo ni de VLANs. El aviso sale al final de `manage.py snmp` y en la línea del equipo de `manage.py lee_snmp`; en
  Probar, solo el de sus direcciones o sus VLANs (no lee la tabla de MACs, los vecinos ni la tabla ARP), y en
  Lecturas SNMP, ninguno: da ese equipo como Bien.

Un error de SNMP (el equipo no responde, rechaza las credenciales, da un error como genErr, un OID que no avanza o corta
una tabla) sí es de todo el equipo, salvo en las dos tablas que solo afinan lo leído: `ifStackTable` (el puerto de
debajo de las entradas ARP de una VLAN: [La tabla ARP en sus puertos](#lo-que-guarda-de-cada-equipo-de-red)) y
`rcMltTable` (el puerto de las MACs de un MLT de un VOSS o un BOSS: [Switches](switches.md)). Si el equipo falla solo en
una de ellas, lo leído se guarda como si no la diera (esas entradas ARP, sin el puerto de debajo; esas MACs, sin
puerto), con un aviso al final de `manage.py snmp` y en la línea del equipo de `manage.py lee_snmp`
(`docker compose logs lecturas`): «No se ha podido leer ifStackTable (el equipo responde con error genErr (posición 1)):
las entradas ARP de las VLANs van sin el puerto de debajo.» o, si no ha respondido a tiempo a esa tabla, «… (el equipo
responde, pero no a tiempo a esa tabla): …». No sale en Probar, que no lee la tabla de MACs ni la ARP, ni en Lecturas
SNMP, que da ese equipo como Bien. Así, un router que solo falla ahí no sale con error en Lecturas SNMP ni deja sin
cambiar la puerta de enlace de sus segmentos.

Lo mismo con lo que da la API de un cortafuegos ([La API de los cortafuegos](cortafuegos.md)): una velocidad, una
etiqueta de VLAN o un total que no son números no tiran la lectura.

## Los Fortinet y otros fabricantes

Muchos Fortinet (los FortiGate, en modo NAT/ruta o transparente, y los FortiWeb) no dan ENTITY-MIB, o la dan a medias
(sin decir cuál es el chasis), y su modelo, su nº de serie y su versión salían vacíos. Lo que ENTITY-MIB y
HOST-RESOURCES-MIB dejan vacío se le pide al equipo en las MIBs de Fortinet, con **una sola consulta más** (un GET de
unos pocos valores, sin recorrer ninguna tabla). Lo que dan las MIBs estándar, si lo dan, siempre gana.

| Dato | FortiGate | FortiWeb |
|---|---|---|
| Nº de serie | fnSysSerial (FORTINET-CORE-MIB, `1.3.6.1.4.1.12356.100.1.1.1.0`), el de todos los Fortinet | El mismo |
| Versión | fgSysVersion (`1.3.6.1.4.1.12356.101.4.1.1.0`) | fwSysVersion (`1.3.6.1.4.1.12356.107.2.1.2.0`) |
| Memoria | fgSysMemCapacity (`1.3.6.1.4.1.12356.101.4.1.5.0`, en KB) | fwSysMemCapacity (`1.3.6.1.4.1.12356.107.2.1.8.0`, en MB) |

**La versión**, limpia: `v7.2.5,build1517,230606 (GA.F)` es `7.2.5 build1517` (sin la fecha ni la rama). La que da
ENTITY-MIB (muchos FortiGate físicos) se enseña tal cual, `FortiGate-60F v7.4.13,build2933,260929 (GA.M)`; para el
catálogo cuenta también limpia, con «FortiOS» delante y sin el build: la máquina va con «FortiOS 7.4.13», su versión
exacta ([Lo que no está en el catálogo](#lo-que-no-está-en-el-catálogo)).

**El modelo**, si ENTITY-MIB no lo da, del primero que lo diga:

1. Su sysObjectID, en la tabla de los modelos que registran las MIBs de Fortinet (FORTINET-FORTIGATE-MIB y
   FORTINET-FORTIWEB-MIB): `1.3.6.1.4.1.12356.101.1.2011` es un FortiGate 200F. Están los FortiGate, FortiWiFi,
   FortiGate Rugged, FortiFirewall y FortiWeb que registran; un modelo que ya no sale en ellas (un FortiGate 60D, por
   ejemplo) se saca de lo que sigue, casi siempre de su nº de serie.
2. En los FortiWeb, el modelo con el que empieza su versión (`FortiWeb-400E 7.0.2,build0067,...`).
3. La descripción del equipo (sysDescr), si es solo un modelo con la forma de los de Fortinet (`FortiGate-200F`,
   `FGT_60F_3G4G`). Casi siempre es un texto que se le escribe en el equipo (su nombre, `FGT-Madrid-01`, o un nº de
   serie), y entonces no cuenta.
4. El principio del nº de serie: FG200F… es un FortiGate 200F; FGT60F…, un FortiGate 60F; FWF60F…, un FortiWiFi 60F;
   FV400E…, un FortiWeb 400E (con H por cientos y K por miles: FGT5HD… es un 500D y FG1K5D…, un 1500D).

**Con los catálogos**, como los demás ([Los datos de la máquina](#los-datos-de-la-máquina)): el fabricante es Fortinet
(por el número de empresa de su sysObjectID), y el modelo casa con el del catálogo de Fortinet que se llame, o tenga de
part number, cualquiera de sus nombres: «FortiGate 200F», «FG-200F», «FGT-200F» o el «FGT_200F» de ENTITY-MIB; si
no, con el único de Fortinet que lleve su código como palabra entera («200F», «FortiGate-200F (FG-200F)»: ver [Lo que
no está en el catálogo](#lo-que-no-está-en-el-catálogo)). El
sistema operativo es el de su **versión exacta**, sin el build: `7.2.5 build1517` va con el «FortiOS 7.2.5» del
catálogo (escrito como sea: «FortiOS v7.2.5», «FortiOS 7.2.5 build1517», «Fortinet 7.2.5»...), nunca con el «FortiOS
7.2» de su rama. Si
no están, se dan de alta («Fortinet», «FortiOS 7.2.5», «FortiGate 200F»: [Lo que no está en el
catálogo](#lo-que-no-está-en-el-catálogo)). La memoria de un FortiGate sale en **Probar** y en `manage.py snmp`, pero
no cambia su máquina: es un equipo de red. Su tabla ARP sí la da por SNMP, casi toda vista por sus VLANs, que no son
puertos: cada entrada va al puerto que el FortiGate dice que tiene debajo esa VLAN (punto 6 de [Lo que guarda de cada
equipo de red](#lo-que-guarda-de-cada-equipo-de-red)).

De los demás Fortinet (FortiSwitch, FortiAP...) se lee su nº de serie (fnSysSerial). De los Palo Alto, que ya los dan
por ENTITY-MIB, solo si no: panSysSerialNumber, panSysSwVersion (tal cual, `10.2.4-h4`) y panChassisType
(PAN-COMMON-MIB), y «PAN-OS» delante de la versión para el catálogo, con su hotfix («PAN-OS 10.2.4-h4»). Su tabla
ARP no la publican por SNMP: para ella está la lectura por su API ([La API de los cortafuegos](cortafuegos.md)), aparte
de esta; lo que lee de su sistema casa con los catálogos igual (sin sysObjectID, por su fabricante).

De los switches de Juniper (Junos no da el chasis en ENTITY-MIB), HPE Aruba (ArubaOS-Switch y AOS-CX) y Extreme
(EXOS, VOSS, BOSS y Enterasys), lo mismo: lo que no da ENTITY-MIB, de la MIB del fabricante y de la descripción del
equipo, con una consulta más como mucho; y sus VLANs y su tabla de MACs, aunque no las den como Q-BRIDGE-MIB manda.
Qué se lee de cada uno y cómo prepararlos para SNMPv3: [Switches por SNMPv3](switches.md).

## Lo que guarda de cada equipo de red

Lo leído de un equipo solo se guarda si es un equipo de red (por su categoría: las de Comunicaciones y seguridad, como
switch, router, firewall o punto de acceso, y las que llevan su icono) o si ya tiene puertos apuntados. De un servidor no se apuntan puertos, MACs vistas ni vecinos. Todo lo que
cambia sale en el historial firmado por «SNMP», con el motivo de cada cambio. Va en este orden:

1. **Los puertos.** Cada interfaz que es un puerto de verdad (no las de VLAN ni la CPU) es su puerto en
   [Conexiones → Puertos](categorias-y-menu.md): el apuntado con ese nombre (sin mirar mayúsculas, y con el nombre
   corto de Cisco: GigabitEthernet1/0/1 = Gi1/0/1) o, si no está, uno nuevo. El nombre va con un espacio entre
   palabras y, si no cabe (hay equipos con nombres de más de 100 caracteres), cortado; sus MACs, su vecino y lo de su
   tabla ARP van a ese mismo puerto. El SNMP pone sus datos [auto]:
   - la **descripción**, la configurada en el equipo (ifAlias);
   - el **estado**: Conectado, Desconectado o Deshabilitado;
   - la **velocidad**, en Mb/s (vacía si el equipo da 0, por ejemplo en uno desconectado);
   - el **modo** y las **VLANs**: de acceso, con su VLAN; troncal, con sus VLANs permitidas. Si el equipo no dice
     sus VLANs, se quedan las que había. Una VLAN que no está entre 1 y 4094 no es una VLAN: un puerto con el PVID
     0 o 4095 (lo dan algunos equipos en los puertos que no van en ninguna VLAN, o en los de VLAN dinámica que aún no
     la tienen) no es «de acceso»; su modo no se sabe, salvo que otra cosa lo diga (si va con etiqueta en alguna
     VLAN, es troncal; si va sin ella en una, es de acceso en esa). Un puerto que se quedó «de acceso» sin VLAN por
     una lectura de antes que tomaba ese PVID por una VLAN vuelve a no tener modo; uno con su VLAN (a mano o de
     plantilla) se queda como está. En Puertos, el filtro Modo tiene «No se sabe» para los que no lo tienen.

   Un puerto solo sale en el historial si cambia alguno de esos datos (en el historial, «Leído por SNMP en
   «sw-planta1»»). Su «Visto por última vez» se pone en cada lectura, sin historial. Lo escrito a mano no se toca:
   ni los **comentarios** ni **«Es enlace (a mano)»**. Lo que dice el equipo, en cambio, gana: si se cambia a mano
   la descripción o la VLAN de un puerto que lee el SNMP, la siguiente lectura pone la del equipo. Un puerto que deja
   de salir en la lectura se queda como estaba; lo quita la limpieza de los 30 días.
2. **Los vecinos LLDP/CDP** pasan a «Enlaces». Cada vecino se busca por su nombre (sin mayúsculas, y también por el
   nombre corto: sw-core.example.org = sw-core); si se llama igual que varias máquinas, por la MAC de su chasis y luego
   por su IP de gestión. Si ningún camino da una sola máquina, no se reconoce y va a
   [Equipos descubiertos](equipos-descubiertos.md), con «Visto por» el switch, aunque esté en el inventario: allí se
   asocia a la buena y desde entonces se reconoce por su MAC.
   - Sin enlace apuntado, se crea uno con origen LLDP/CDP.
   - Si ya había uno al que solo le faltaban puertos, se le rellenan y conserva su origen (el apuntado a mano o por
     plantilla no lo borra la limpieza de 30 días).
   - Si lo apuntado a mano o por plantilla dice otra cosa (otro equipo u otro puerto), gana LLDP/CDP: se cambia, pasa a
     origen LLDP/CDP y queda un aviso L en Avisos del escáner.
   - Si el cable ha cambiado de sitio (el puerto estaba en un enlace de LLDP/CDP con otro equipo, o el vecino sale en
     otro puerto), el enlace se mueve; no se crea otro.

   Los vecinos van antes que la tabla de MACs: así el puerto de un enlace nuevo entre dos switches ya cuenta como
   enlace, y las MACs que se ven por él no dan avisos de equipos desconocidos.
3. **La tabla de MACs** pasa a «MACs vistas» (origen SNMP): la que ya estaba (el mismo switch, puerto, MAC y VLAN) solo
   cambia cuándo se vio por última vez, y conserva su origen (la de la tabla ARP del mismo equipo, el paso 6, pasa a
   SNMP). El «Visto por última vez» de cada puerto donde se ven
   MACs también se pone al día. Una MAC vista en una interfaz que no es un puerto va sin puerto.
4. **Equipos desconocidos**: una MAC que no es de ninguna máquina, vista en un puerto que no es enlace donde «a la vez»
   se ven tantas MACs como dice «MACs por puerto sin avisar» de los Ajustes, o menos, da un aviso U (uno por MAC cada
   7 días, como los del escáner). «A la vez» es lo visto en la última lectura del switch: lo de la última hora antes
   de lo más reciente que se ha visto en él, o de los «minutos entre consultas SNMP» si son menos. En un puerto con más
   MACs (un punto de acceso, un hipervisor, un switch sin gestión) no se avisa.
5. **La cola**: los vecinos que no se reconocen y los equipos desconocidos van a
   [Equipos descubiertos](equipos-descubiertos.md), con «Visto por» el switch. Cada aviso U enlaza con su fila
   («En la cola»), y revisar la fila lo da por revisado. Si el equipo ya estaba en la cola, se pone al día su
   «Última vez visto».
6. **La tabla ARP en sus puertos**: cada MAC de la tabla ARP (la de un router, un switch de capa 3 o un cortafuegos)
   pasa a «MACs vistas» con el origen **Tabla ARP**, en el puerto del equipo por el que la ve: así se sabe a qué
   puerto del cortafuegos está conectado cada equipo. El puerto es el de la interfaz de la entrada (por su ifIndex) o,
   si es una subinterfaz (`ethernet1/2.20`, `Gi0/0.100`), el de su interfaz física, con la VLAN de la subinterfaz si
   se sabe. Si la interfaz **es una VLAN** (las de un FortiGate: `vlan20`, `lan-voz`...), el puerto que el equipo dice
   que tiene debajo (IF-MIB, la tabla `ifStackTable`: solo sus filas activas), si es **uno solo** y no hay nada más
   debajo: el físico o el agregado (de una VLAN sobre un agregado, el agregado, no sus miembros). Con la VLAN si su
   nombre la dice (`vlan20`, `Vlan20`; `lan-voz`, sin VLAN) y nada de lo que dice el equipo la contradice: el nombre
   lo escribe quien lo configura, así que, si el equipo dice las VLANs de ese puerto, tiene que ir en ella, y, si su
   tabla de MACs ve esa MAC en ese puerto, tiene que ser en ella. Un FortiGate no da ninguna de las dos (ni la tabla
   de MACs ni las VLANs de sus puertos): la VLAN es la de su nombre (pon a sus VLANs un nombre con su número,
   `vlan20`, o ninguno que lo parezca). Esa tabla se lee solo si alguna entrada es de una interfaz así: un recorrido más
   (si el equipo da un error de SNMP en ella, esas entradas van sin puerto, con un aviso:
   [Un valor que no se entiende](#un-valor-que-no-se-entiende)). Lo que se ve por una interfaz que no es un puerto y no
   tiene uno solo debajo (un túnel, una VLAN sin la tabla, un switch por software sobre varios puertos, un bridge con un
   puerto de un lado y del otro algo que no es un puerto, como el lado del cable de un CMTS) no se apunta, y no se crean
   puertos. Ni las direcciones del propio equipo ni las MACs de multidifusión. La que ya estaba solo cambia cuándo se
   vio por última vez, sin historial. Es **menos precisa que la tabla de MACs de un switch** (detrás de ese puerto puede
   haber un switch sin gestión o que no se lee):
   - «Conectada a», en la ficha de la máquina, y «MAC vista … en el puerto X de Y», en la de una IP, solo la usan si
     ningún switch ve esa MAC en un puerto suyo (aunque lo del switch sea más antiguo), y lo dicen: «por su tabla
     ARP». Una virtual, antes en el puerto de su anfitrión si un switch lo ve.
   - No cuenta como que el equipo responda (ni el «Visto por última vez» ni Activa/Apagada) ni para los equipos
     desconocidos (el aviso U): la IP de una MAC que no es de nadie ya va a la cola, abajo.
   - Si la tabla de MACs del mismo equipo ve esa MAC en ese puerto y VLAN, la fila pasa a origen SNMP; la que ya
     estaba por la tabla de MACs (o a mano, o por plantilla) no la toca la tabla ARP.
7. **La tabla ARP** (la de un router o un switch de capa 3: qué IP tiene cada MAC, también en las redes que el escáner
   no recorre) va a [Equipos descubiertos](equipos-descubiertos.md), con la fuente «SNMP: tabla ARP» y «Visto por» el
   router, en la tabla global (sin VRF):
   - Lo que ya está en el inventario no hace nada: una entrada cuya MAC es de una máquina y cuya IP ya está
     registrada (casi todas, en un router que lleva tiempo leyéndose). Tampoco las direcciones del propio router ni
     las MACs aleatorias o de multidifusión (no identifican a un equipo).
   - Una IP que no estaba registrada se da de alta como lo hace el escáner, con el mismo aviso y el router en el
     texto: si la MAC no es de nadie, en «Revisar», con su fila en la cola y un aviso B que lleva a ella; si es de una
     máquina, Asignada y enlazada a ella, con un aviso A y sin fila (ya está en el inventario). Un aviso así no se
     repite en 7 días.
   - Una IP de un rango DHCP (o la de red o la de difusión) no se da de alta: el equipo se apunta solo por su MAC.
   - Una MAC que no es de nadie y sale con varias IPs (un proxy ARP) cuenta una vez: con la IP de su fila o la
     primera.
   - Una entrada ARP **no cuenta como que el equipo responda**: el router la guarda horas después de que se apague. No
     cambia la «Última respuesta» de ninguna IP (la que se da de alta se queda sin ella hasta que la vea el escáner)
     ni el «Visto por última vez» de ninguna máquina.

## El software instalado de los servidores

De las máquinas que no son equipos de red (los servidores con un agente SNMP: Linux con net-snmp, Windows con su
servicio SNMP) se lee la tabla de software instalado (HOST-RESOURCES-MIB), sin el sistema operativo ni los
controladores, y cada programa se apunta en su software instalado con el del catálogo de [Aplicaciones →
Software](README.md#dónde-está-cada-cosa) que le toca, en este orden:

1. uno escrito a mano que case con lo leído (ver [Cómo se reconoce](#cómo-se-reconoce));
2. si no, el que tiene su mismo nombre y su misma versión, sin mirar mayúsculas;
3. si no está, **se da de alta en el catálogo** con ese nombre y esa versión, marcado **Alta automática**.

Así, un Tomcat 7.0.11 que aparece en un servidor está en el inventario sin hacer nada: en el catálogo y en el
software instalado de esa máquina. Lo que se escribe en el catálogo gana: para juntar varios paquetes en uno
(«PostgreSQL 17» para todo lo de PostgreSQL 17), escríbelo, y desde la siguiente lectura entera se apuntan con él (lo
que ya estaba apuntado pasa a ese, ver [Qué se apunta](#qué-se-apunta)).

### Cómo se reconoce

Sin mirar mayúsculas, tildes ni signos, y con los puntos como separadores. Un software del catálogo escrito a mano
casa con un programa leído si las palabras de su nombre empiezan el nombre del programa y, si tiene versión, las
palabras de su versión vienen después, seguidas:

| Catálogo | Programa leído | ¿Casa? |
|---|---|---|
| PostgreSQL, versión 17 | `postgresql-17_17.2-1`, `PostgreSQL 17.2` | Sí |
| PostgreSQL, versión 17 | `PostgreSQL 16.4` | No (otra versión) |
| Apache Tomcat, versión 9.0 | `Apache Tomcat 9.0.85` | Sí |
| Cliente Ofimático, sin versión | `cliente-ofimatico 2024 (64 bits)` | Sí: cualquier versión |
| PostgreSQL, sin versión | `Herramientas de PostgreSQL` | No: el nombre tiene que ir al principio |

Si casan varios, gana el de nombre más largo y, con el mismo nombre, el de versión más larga (con «PostgreSQL 17» y
«PostgreSQL» sin versión en el catálogo, `PostgreSQL 17.2` es «PostgreSQL 17»). Si empatan (dos que solo se
distinguen por las tildes), no se usa ninguno de los dos: el programa se apunta como si no casara con ninguno, con el
del catálogo de su mismo nombre y versión o, si no está, dado de alta.

Lo que dio de alta la lectura (o una [auditoría](importar-y-exportar.md#el-software-de-una-auditoría)) no casa así:
solo con el mismo nombre y la misma versión.

### Cómo se parte lo leído

Lo que se da de alta lleva el nombre y la versión que salen del texto leído:

| Leído | Nombre | Versión |
|---|---|---|
| `openssh-server_1:9.2p1-2+deb12u3_amd64` (Debian) | openssh-server | 1:9.2p1-2+deb12u3 |
| `kernel-core-5.14.0-362.8.1.el9_3.x86_64` (RPM) | kernel-core | 5.14.0-362.8.1.el9_3 |
| `Microsoft Visual C++ 2015-2022 Redistributable (x64) - 14.38.33130` (Windows) | Microsoft Visual C++ 2015-2022 Redistributable (x64) | 14.38.33130 |
| `Apache Tomcat 7.0.11` | Apache Tomcat | 7.0.11 |
| `xserver-xorg-video-0-1_1:2.99.917+git20210115-1_am` (cortado por el agente) | El texto entero | Vacía |

- La arquitectura no cuenta: `libc6_2.36-9+deb12u4_amd64` y `libc6_2.36-9+deb12u4_i386` son un solo programa.
- La versión es lo que va al final con algún punto («7.0.11», «v2.4», «- 14.38.33130»). «PostgreSQL 16» o «7-Zip
  23.01 (x64)» se quedan enteros como nombre, sin versión.
- Los espacios de más y los caracteres de control se limpian. El nombre tiene como mucho 100 caracteres y la versión,
  50: si no caben, el texto va entero como nombre, cortado a 100.
- Un texto que el agente ha cortado no se entiende como paquete: va entero como nombre.

### Qué se apunta

- Lo que no estaba en la máquina, con origen **Automático**, «Desde» el día de la lectura y su **Última vez visto**.
  Sale en el historial firmado «SNMP», con el motivo «Leído por SNMP en «srv-ejemplo»»; lo que se da de alta en el
  catálogo, con «Leído por SNMP en «srv-ejemplo»: no estaba en el catálogo».
- Lo automático que ya estaba solo cambia su Última vez visto, sin historial.
- Lo automático que ahora casa con otro del catálogo escrito a mano (lo has escrito después: «Apache Tomcat 9.0» para
  lo que se apuntó como «Apache Tomcat 9.0.85», o «PostgreSQL 17» con «PostgreSQL» sin versión) pasa a ese en la
  misma fila: sigue con su «Desde», sus comentarios y sus notas. Motivo: «Leído por SNMP en «srv-ejemplo»: ahora casa
  con uno del catálogo escrito a mano». Si la máquina ya tenía ese, el otro se quita (ver
  [Qué se quita](#qué-se-quita)).
- Lo apuntado a mano, importado o por una [auditoría](importar-y-exportar.md#el-software-de-una-auditoría) no se
  toca: sigue con su origen, aunque el SNMP también lo vea (la línea de la máquina lo cuenta como «ya apuntados con
  otro origen»). En lo apuntado por la lectura o por una auditoría no se cambian la máquina ni el software en el
  formulario (son lo que se lee); lo demás, sí.
- Lo de «Programas que no se apuntan» de [Ajustes](ajustes.md#software-instalado) no se apunta, aunque esté en el
  catálogo (`fonts-*` y `*-doc` dejan fuera las fuentes y la documentación).
- Como mucho, 5.000 programas por lectura: con más, se apuntan los 5.000 primeros, no se quita ninguno y la línea de
  la máquina lo dice.
- Como mucho, 10.000 programas apuntados por la lectura en una máquina: un agente que da cada vez programas distintos
  no llena el catálogo. Lo que no cabe no se apunta (primero, lo que habría que dar de alta en el catálogo) hasta que
  se quiten los que ya no se ven, y la línea de la máquina lo dice.

### Qué se quita

Solo lo de origen **Automático**, y solo en una lectura que lee entera la tabla de software de la máquina. Nunca si la
máquina no responde, da un error, da la tabla vacía o da más de 5.000 programas.

- Lo que no se ve desde hace más de «Días sin ver un programa para quitarlo» de [Ajustes](ajustes.md#software-instalado)
  (7 si no se cambia): se ha desinstalado o es la versión que había antes de actualizarlo (la otra versión es otro
  software del catálogo, que se apunta en cuanto se ve). Motivo: «El SNMP no lo ve en «srv-ejemplo» desde hace más de 7
  días».
- Lo que está en «Programas que no se apuntan» y lo que ahora casa con uno del catálogo escrito a mano que la máquina
  ya tiene, en la primera lectura entera.
- Sale en el historial firmado «SNMP», con su motivo.
- Lo que tiene algo de una persona (comentarios, campos personalizados o notas) no se quita solo: se queda hasta que
  alguien lo quite, y la línea de la máquina lo dice («1 no se quitan: tienen comentarios, campos personalizados o notas
  de una persona»).
- Lo apuntado a mano o importado no se quita nunca, aunque ya no se vea. Lo de una auditoría lo quita la auditoría
  siguiente de esa máquina, no la lectura (el de un servidor que ya no se audita, `importa_auditoria --quitar`: ver
  [SNMP o auditoría](#snmp-o-auditoría)).
- Una máquina retirada, excluida del descubrimiento o sin perfil de acceso no se lee: su software se queda como está.
- La [limpieza diaria](comprobacion-de-datos.md#la-limpieza-diaria) no toca el software: lo quita la propia lectura.

La línea de cada máquina en `lee_snmp` dice lo hecho: «Software: 3 apuntados y 840 puestos al día; 1 dados de alta en el
catálogo. Quitados de la máquina: 2 que no se ven desde hace más de 7 días.».

### El catálogo de software

- Al acabar cada ronda, se quita del catálogo lo que dio de alta la lectura o una auditoría y ya no está en ninguna
  máquina, con ningún origen, firmado «SNMP» («Ya no está instalado en ninguna máquina (lo dio de alta la lectura SNMP
  o una auditoría)»); al acabar una auditoría (o `importa_auditoria --quitar`), lo mismo, con su motivo, firmado
  «Limpieza automática» y no por quien importa (puede no tener permiso para quitar nada del catálogo, y lo que se queda
  huérfano puede ser de cualquier máquina). No se quita si alguien le ha puesto algo: licencia, fabricante, fin de
  soporte, comentarios, campos personalizados, etiquetas o notas, o si lo usa un despliegue.
- Su nombre y su versión no se cambian en el formulario: son los que lee, y así lo reconoce. Para llamarlo de otra
  forma, escribe en el catálogo uno que case con lo leído: en la siguiente lectura entera las máquinas pasan a ese (con
  su «Desde», sus comentarios y sus notas) y el de la lectura se va del catálogo al acabar la ronda.
- Los desplegables de software de los formularios (el del software instalado y el «Sobre» de un despliegue) enseñan
  solo el catálogo escrito a mano: lo que da de alta la lectura son miles. Para apuntar a mano uno de la lectura, ábrelo
  en el catálogo y usa **+ Máquina** en «Instalado en».
- El filtro **Alta automática** de la lista del catálogo separa lo que dio de alta la lectura o una auditoría (Sí) de
  lo escrito a mano o importado (No).

### SNMP o auditoría

El software de un servidor puede llegar de dos sitios, y los dos casan con el catálogo de la misma forma:

- **La lectura SNMP**, para los servidores con agente SNMP: sola, en cada ronda, y lo que deja de verse se quita a los
  días. Es lo normal: está siempre al día.
- **El fichero de una [auditoría](importar-y-exportar.md#el-software-de-una-auditoría)**, para los que no tienen agente
  SNMP o en los que no se quiere: cuando llega el fichero, se importa a mano, y en cada máquina que trae reemplaza a la
  auditoría anterior. Está al día de la auditoría, no de hoy.

Es una o la otra: un servidor que el SNMP lee entero no hace falta auditarlo. Si llegan las dos, cada una pone al día
y quita solo lo suyo (origen «Automático» o «Auditoría»), y lo que la otra ya ha apuntado igual (el mismo del
catálogo) no lo vuelve a apuntar: se queda con el origen de la primera que lo apuntó; si esa deja de verlo, lo quita, y
la otra lo apunta la siguiente vez. Pero lo que escriben de otra forma sale dos veces, uno de cada origen:

- en Linux, poco: los dos dan el nombre y la versión del paquete, salvo lo que el SNMP no sabe separar
  (`postgresql-17_17.2-1` va entero como nombre, y la auditoría trae `postgresql-17` y `17.2-1`);
- en Windows, casi todo: el SNMP solo da el nombre de «Programas y características» («7-Zip 23.01 (x64)», «Microsoft
  Edge»), sin la versión aparte, y la auditoría trae el nombre y la versión. La revisión de la auditoría avisa en cada
  máquina que ya tiene algo apuntado por la lectura SNMP.

Uno del catálogo escrito a mano que case con los dos («7-Zip», «PostgreSQL 17») los junta, pero no a la vez: la lectura
SNMP pasa a él en su siguiente lectura entera, y la auditoría en la siguiente auditoría de esa máquina; la segunda que
llega ve que la máquina ya lo tiene y quita el suyo.

**Un servidor que pasa de la auditoría al SNMP** (se le instala el agente): la lectura no toca lo de las auditorías,
que se queda como estaba el día de la última, con sus versiones de entonces, aunque ya no esté instalado (y con sus
avisos de fin de soporte). Cuando el SNMP ya lo lea, quítalo con
[`importa_auditoria --quitar`](importar-y-exportar.md#desde-el-servidor-importa_auditoria).

### Lo que no se ve por SNMP

- Solo sale lo que conoce el gestor de paquetes (dpkg, rpm) o la lista de programas de Windows. Un Tomcat
  descomprimido a mano en `/opt` no sale: apúntalo a mano, con la hoja «Software instalado» o en el fichero de la
  auditoría.
- Un software del catálogo sin versión se lleva todos los paquetes que empiezan por su nombre, de cualquier versión.
- Algunos programas de Windows llevan la versión en el nombre («… 2015-2022 …»): cada una es otro software del
  catálogo.
- Los equipos de red no dan software: no se les lee.

### Qué tiene un servidor y cuántos tienen un programa

- En la ficha de la máquina, la tarjeta **Software** dice cuántos tiene y enseña como mucho 20; con más, solo los del
  catálogo escritos a mano, y **Ver la lista** abre la de su software instalado, con la búsqueda y la columna Última
  vez visto.
- En **Aplicaciones → Software**, la búsqueda encuentra un programa y su ficha dice en cuántas máquinas está
  («Instalado en»), con las 20 primeras y el enlace a todas; solo a quien ve el software instalado y las máquinas (a
  un grupo hecho a mano que solo ve el catálogo, la tarjeta no le sale).
- En **Lecturas SNMP**, la columna Software cuenta los programas apuntados en la última lectura buena y lleva a la
  lista de esa máquina; al pasar por encima, dice cuándo se leyó entera su tabla por última vez.
- Antes de que se apunte nada, `manage.py snmp IP --software` dice lo que se daría de alta y lo que se apuntaría y se
  quitaría en su máquina ([Probar un switch o un router](#probar-un-switch-o-un-router)), y `lee_snmp --simular`, lo
  mismo de todos ([La lectura periódica](#la-lectura-periódica)).

## Los datos de la máquina

De cada equipo leído, sea de red o no, se ponen al día estos datos de su máquina. Se comparan con los
[Catálogos](README.md#dónde-está-cada-cosa) de fabricantes, modelos de equipo y sistemas operativos; lo que no está en
ellos se da de alta ([Lo que no está en el catálogo](#lo-que-no-está-en-el-catálogo)), si lo leído tiene la forma de lo
que es: si no, no cambia lo que hay.

| Dato | De dónde sale | Cuándo se pone |
|---|---|---|
| Sistema operativo | En los Fortinet y Palo Alto, su sistema y su versión exacta («FortiOS 7.4.11», «PAN-OS 10.2.4-h3»). En los demás, la descripción del equipo (sysDescr) o, si con ella no casa, su versión (ENTITY-MIB o la del fabricante), sola, detrás del fabricante o, en los switches de Juniper, HPE Aruba y Extreme, detrás de su sistema («Junos 18.4R4») | En los Fortinet y Palo Alto, el de esa versión, escrita como sea («FortiOS v7.4.11»), por su nombre o sus «Textos que lo identifican»; si no está, dado de alta (abajo). En los demás, si casa con uno del catálogo por su nombre o sus «Textos que lo identifican», como en el descubrimiento; si no, no cambia: de ellos no se da de alta ninguno (abajo) |
| Modelo | El fabricante (ENTITY-MIB o el número de empresa) y el modelo del chasis (ENTITY-MIB o, si no lo da, el del fabricante: [Los Fortinet y otros fabricantes](#los-fortinet-y-otros-fabricantes)) | Si el fabricante casa con uno del catálogo (por sus «Textos que lo identifican») y ese fabricante tiene un modelo con ese nombre o ese part number, sin mirar mayúsculas, signos ni espacios (en los Fortinet, con cualquiera de sus nombres: FortiGate 200F, FG-200F, FGT_200F); si no, en los Fortinet y Palo Alto, el único de ese fabricante que lleva su código como palabra entera («61F», «FortiGate 61F (FG-61F)», «Palo Alto PA-3220»); si no, el único modelo del catálogo, de cualquier fabricante, con ese nombre o ese part number (abajo); si no, dado de alta (abajo) |
| Nº de serie | El del chasis (ENTITY-MIB) o, si no lo da, el de la MIB del fabricante (Fortinet, Palo Alto, [switches](switches.md#lo-que-lee-de-cada-uno)) | Si sirve: no los de relleno («To be filled by O.E.M.», «0000000») ni los de menos de 4 letras o cifras. Si ya es el de otro equipo físico, no se pone, y la lectura lo dice («El nº de serie leído, «…», es el de la máquina «…»: no se pone») |
| Memoria | hrMemorySize (HOST-RESOURCES-MIB) o, si no la da, la de la MIB del fabricante, en MB | Solo en las que no son equipos de red (los servidores) |

Son datos que manda el equipo: lo leído **pisa lo escrito a mano** cuando no está vacío y es distinto. El cambio sale
en el historial de la máquina firmado «SNMP», con el motivo «Leído por SNMP en «srv-datos»», y solo si algo cambia:
una lectura igual que la anterior no deja nada en el historial. Si un dato leído no es el que quieres, corrige el
catálogo (los «Textos que lo identifican» del sistema operativo o del fabricante) en vez de la máquina: si no, la
siguiente lectura lo vuelve a poner. Las máquinas excluidas del descubrimiento y las retiradas no se leen.

### Lo que no está en el catálogo

«El SNMP manda»: si lo leído no casa con nada del catálogo (buscado como arriba, también por los «Textos que lo
identifican» y los part numbers) ni con algo que es lo mismo escrito de otra forma, se da de alta en él y la máquina
queda enlazada, en vez de quedarse vacía:

- **El sistema operativo**, el de su **versión exacta**, de los que se sabe cuál es (los FortiGate, FortiWeb y Palo
  Alto, por SNMP o por la API): `FortiOS 7.4.11 build2878` va con «FortiOS 7.4.11» (el build no cuenta: en Fortinet
  cada versión tiene el suyo); `PAN-OS 10.2.4-h3`, con «PAN-OS 10.2.4-h3» (un hotfix es otra versión: se publica y se
  instala aparte, así que «PAN-OS 10.2.4» no vale para él, ni al revés). Se busca en el catálogo esa versión escrita
  como sea, en el nombre o en los «Textos que lo identifican»: «FortiOS v7.4.11», «FortiOS 7.4.11 build2878»,
  «FortiOS 7.4.11 b2878», «FortiOS 7.4.11 GA», «Forti OS 7.4.11», «Fortinet FortiOS 7.4.11», con el fabricante o la
  línea en vez del sistema («Fortinet 7.4.11», «FortiGate 7.4.11»), «PANOS 10.2.4», «PAN-OS 10.2.4 h3», «PAN-OS
  10.2.4 Hotfix 3», «Palo Alto Networks 10.2.4-h3» (si hay varios, el más antiguo). Antes que ninguno, **el que ya
  tiene la máquina**, si lleva esa versión con sus números enteros, aunque se llame de otra forma («Cortafuegos 7.4.11
  (sede)»), y no es una rama ni de otro sistema («FortiWeb 7.4.11» para un FortiGate): lo eligió quien lo puso, y se
  queda. Las versiones se comparan enteras: «FortiOS 7.4.1» nunca es la 7.4.12. Si no está, se da de alta, de familia
  Firmware, con su fabricante, la versión exacta como versión y, si su **rama** está en el catálogo («FortiOS 7.4»,
  «FortiOS 7.4.x», «FortiOS 7.0 LTS», «FortiOS 7.4 Mature», «PANOS 10.2»...), el **fin de soporte de la rama** (y su
  fabricante, si lo tiene; si la rama está escrita de varias formas, el fin de soporte de la más antigua que lo
  tiene): la orden lo dice («el sistema operativo «FortiOS 7.4.11» (con el fin de soporte de «FortiOS 7.4»,
  31/03/2028)»). Ponle el fin de soporte a la rama y cada una de sus versiones lo hereda al darse de alta; el de una
  versión ya dada de alta se cambia en ella.

  La máquina **nunca va con la rama**: aunque esté en el catálogo (también con la versión en sus textos), o la máquina
  la tuviera de antes, la siguiente lectura la pasa a la de su versión exacta. Una lectura con otra versión, también
  de la misma rama (al actualizar el firmware), la pasa a la suya, dada de alta si hace falta. Así la columna
  «Sistema operativo» de la lista de máquinas, su ficha y el Excel dicen la versión que lleva cada equipo.

  Si lo leído no dice la versión entera (solo `7.4`), o la dice con algo pegado que no se reconoce (`10.2.4-h3.1`,
  `11.1.0-b1`), como antes: la rama, «FortiOS 7.4», escrita como sea («FortiOS v7.4», «FortiOS 7.4.x», «Palo Alto
  PAN-OS 10.2»...) o dada de alta con «7.4» como versión; nunca otra versión por la que empiece lo leído («PAN-OS
  10.2.4» no es `10.2.4-h3.1`). Una versión de relleno
  («0.0.0», «255.255.255») no da de alta nada. De los demás equipos (switches, servidores...) solo se sabe la
  descripción (sysDescr), un texto libre, y su versión (en los switches de Juniper, HPE Aruba y Extreme, con su sistema
  delante: «Junos 18.4R4»): van con el del catálogo que casa con ellas, como en el descubrimiento (el más largo por el
  que empieza, palabra a palabra: un «NimboOS 4» vale para `NimboOS 4.2.1`), y no se da de alta ninguno, ni su rama:
  si no casa con ninguno, la máquina se queda con el que tiene. Para que uno escrito de otra forma («Junos OS 18.4R4»)
  case, pon lo leído («Junos 18.4R4») en sus «Textos que lo identifican».
- **El modelo**, con su fabricante: el de Fortinet como lo escribe Fortinet («FGT_200F» es «FortiGate 200F»); el de
  Palo Alto, «PA-3220»; el de los demás, la referencia de ENTITY-MIB si es de una o dos palabras con letras y cifras
  («WS-C2960X-48FPD-L»). Nunca uno vacío, «Unknown», «To be filled by O.E.M.», solo cifras, sin cifras, con puntos,
  de una pieza («Chassis 1», «Slot1», «Member 2»), una revisión («V01», «Ver 2»), una arquitectura («x86_64»), el
  nombre del equipo o su nº de serie. Se busca también entre los modelos del fabricante que es (abajo).

  Antes de darlo de alta, en los Fortinet y los Palo Alto se busca su **código** («61F», «PA-3220») entre los
  modelos del catálogo de su fabricante, como palabra entera de su nombre o su part number, sin mirar mayúsculas ni
  separadores: un FortiGate que lee `FGT_61F` o `FortiGate 61F` es el «61F», el «FortiGate-61F», el «FGT-61F» o el
  «FortiGate 61F (FG-61F)» de Fortinet, y un `PA-3220`, el «Palo Alto PA-3220» o el «PA-3220 Firewall» de Palo Alto
  Networks. Nunca uno de otro fabricante, con otro número («161F», «60F»), con un añadido que lo hace otro modelo
  («61F-3G4G», «61F 3G/4G», «60E-DSLJ», «80F-2R», «80F-POE»), de otra línea de Fortinet («FortiWiFi 61F», «FortiGate
  Rugged 61F» para un FortiGate) ni de otro producto de Fortinet («FortiAnalyzer 200F», «FAZ-200F», «FortiManager
  200F», «FMG-200F», «FortiAP 231F»...: cualquier «Forti…» que no es una línea de cortafuegos, salvo «Fortinet»,
  «FortiOS», «FortiCare» y «FortiGuard»). Un nombre sin línea ni producto («61F», «Cortafuegos 61F (sede)») vale para
  cualquier línea de cortafuegos de Fortinet con ese código. Una `PA-VM` no es el «PA-VM-300» ni el «PA-VM 50» (su
  licencia, que lo leído no dice), sino el «PA-VM» o el «Palo Alto PA-VM». Solo si es uno: si el código está en
  varios («61F» y «FGT 61F (sede)»), no se sabe cuál es: la máquina se queda con el suyo, no se da de alta otro y la
  orden lo dice («No se da de alta el modelo «FortiGate 61F» ni cambia el de la máquina: su código está en …»); pon el
  nombre leído de part number del que es. De los demás fabricantes, solo el nombre o el part number enteros.

  Si el fabricante leído no lo tiene, o no se sabe cuál es, antes de darlo de alta se busca entre los modelos de
  **todos los fabricantes**, por su nombre o su part number enteros: si lo lleva uno, ese. Así un ArubaOS-Switch, que
  dice «HP» (su número de empresa, que en un catálogo con «HP Inc.» es ese), va con el «Aruba 2530-48G» de «Hewlett
  Packard Enterprise» que tiene `J9775A` de part number, y no se da de alta «HP Inc. J9775A». Si lo llevan varios, no
  se sabe cuál es: la máquina se queda con el suyo, no se da de alta otro y la orden lo dice («No se da de alta el
  modelo «J9775A» ni cambia el de la máquina: es el nombre o el part number de …, de fabricantes distintos»); déjalo
  solo en el que es.
- **El fabricante**, solo para el modelo o el sistema operativo que lo necesita: el de Fortinet o Palo Alto
  («Fortinet», «Palo Alto Networks»), o el que dice el equipo (ENTITY-MIB o su número de empresa), si no es de relleno,
  un número, una IP, solo una forma jurídica («Inc.»), el nombre del equipo o el del agente SNMP (Net-SNMP). Antes de
  darlo de alta se busca uno que es el mismo: escrito con otros espacios («Forti net», «PaloAlto Networks») o con un
  nombre más largo que empieza por lo leído, palabra a palabra: el número de empresa da el nombre corto («Cisco»,
  «Juniper», «Arista», «Huawei», «Aruba») y es el «Cisco Systems» o el «Juniper Networks» del catálogo, con sus
  modelos. Si se parece a varios («Cisco Systems» y «Cisco Meraki»), no se sabe cuál es: no se da de alta ni el
  fabricante ni su modelo, la máquina se queda con el suyo y la orden lo dice; pon lo leído en los «Textos que lo
  identifican» del que es. Lo que no se parece por escrito (una sigla: «PAN», «HP» para «Hewlett Packard Enterprise»)
  tampoco se reconoce: ponlo en sus textos.

Cada alta sale en su historial firmada «SNMP» (o «API»), con el motivo «Creado por la lectura de «fw-sede»», y la
orden lo dice («Nuevo en los catálogos: …»). Después es un elemento más del catálogo: se le puede poner su fin de
soporte o añadirle «Textos que lo identifican». Lo leído se tiene que seguir encontrando: si se le cambia el nombre, el
de antes va a sus «Textos que lo identifican» (en un modelo, que no los tiene, a su part number); si no, la siguiente
lectura lo vuelve a dar de alta. Si sobra (ya estaba con otro nombre), pasa sus máquinas al que vale, bórralo y pon su
nombre en los «Textos que lo identifican» del que vale (en un modelo, de part number).

**Antes de la primera ronda**, mira lo que hará: `lee_snmp --simular` ([La lectura periódica](#la-lectura-periódica))
dice de cada equipo lo que cambiaría en su máquina, con lo de antes y lo de después («Si se guardara, cambiaría en la
máquina: modelo («Cisco Systems Catalyst 2960X» → «Cisco Systems WS-C2960X-48FPD-L»)», o, en un FortiGate que
estaba con su rama, «sistema operativo («FortiOS 7.4» → «FortiOS 7.4.11»)»), y lo que se daría de alta («Se daría de
alta en los catálogos: el sistema operativo «FortiOS 7.4.11» (con el fin de soporte de «FortiOS 7.4», 31/03/2028)»),
sin guardar nada; sin `--equipo`, también la puerta de enlace y la VLAN que cambiarían en cada segmento ([Puerta de
enlace y VLAN de los segmentos](#puerta-de-enlace-y-vlan-de-los-segmentos)). Al actualizar, `actualizar.sh` vuelve a
arrancar `lecturas` y la primera ronda va sola: para mirarlo antes, actualiza con `--lecturas-en-pausa`
([Actualizar](instalar.md#actualizar)). Lo leído pisa lo escrito a mano:
si no es lo que quieres, pon en el catálogo, antes, los «Textos que lo identifican» de tus fabricantes y sistemas
operativos (los nombres que da el número de empresa: «Cisco», «HP», «Juniper»...; una versión exacta que tienes con
otro nombre: «FortiOS 7.4.11» en «FortiOS 7.4.11 (sede)»), los part numbers de tus modelos (con él, el modelo casa
aunque el fabricante leído sea otro: «HP» no puede ir en los textos de «Hewlett Packard Enterprise» si tienes «HP
Inc.») y el fin de soporte de las ramas («FortiOS 7.4»).

## La lectura periódica

**Cómo se activa.** Un equipo se lee cuando su máquina tiene un **perfil de acceso** de SNMP (v2c o v3), no está
marcada «Excluir del descubrimiento» y no está retirada. Los cortafuegos con un perfil de su API van en la misma ronda
([La API de los cortafuegos](cortafuegos.md#la-lectura-periódica)), y también, antes que los equipos, los clústeres
con un perfil de la API de Proxmox VE o de vCenter ([Proxmox VE y vCenter](hipervisores.md#la-lectura-periódica)).
No hay nada más que encender: el contenedor `lecturas`, que arranca con el descubrimiento
(`COMPOSE_PROFILES=descubrimiento`), lanza `manage.py lee_snmp` cada «Minutos entre consultas SNMP», en punto (con 60,
a las en punto de cada hora), una lectura cada vez. El perfil de acceso se elige en el formulario de la máquina (o en
la columna «Perfil de acceso» de su hoja).

**Por qué en su propio contenedor.** Para leer, hace falta descifrar la comunidad o las claves del perfil con la clave
del servidor (`INVENTARIO_CLAVE_CIFRADO`). El contenedor del descubrimiento no la lleva a propósito: es root, usa la
red del servidor y puede fabricar tramas (NET_RAW), y si alguien se hiciera con él no debería poder leer las
credenciales SNMP. `lecturas` es la misma imagen que la web, sin root, sin ningún permiso y en la red de los
contenedores: sus preguntas salen con la IP del servidor, como las de **Probar** (que va por la web). Con el
bastionado, el cortafuegos solo le deja preguntar por SNMP a los equipos de `RANGOS_SNMP` y al DNS interno
([docs/bastionado.md](../bastionado.md)). Hasta la versión que lo separó, la lectura periódica iba en el descubrimiento
y todos los equipos con perfil daban «Falta la clave de cifrado del servidor»: al actualizar (`actualizar.sh`, que
arranca `lecturas`), la siguiente lectura pone el resultado de verdad.

**Qué hace cada vez.**

- Lee los equipos a la vez (8 como mucho), en su IP principal o, si no tiene, por su nombre, con la comunidad o las
  claves de su perfil. Cada equipo tiene 5 minutos para acabar; si no, se deja para la siguiente. Al que ha cambiado
  de destino sin que lo confirme la administración no le manda nada ([Quién decide adónde van las
  claves](#quién-decide-adónde-van-las-claves)).
- A los equipos de red (por su categoría, o los que ya tienen puertos apuntados) les lee el sistema, los puertos, la
  tabla de MACs, los vecinos, la tabla ARP y sus direcciones, y lo guarda como dice [Lo que guarda de cada equipo de
  red](#lo-que-guarda-de-cada-equipo-de-red). A los demás (los servidores), solo el sistema y el software instalado,
  que se apunta como dice [El software instalado de los servidores](#el-software-instalado-de-los-servidores).
- En todos, pone al día los datos de la propia máquina (ver [Los datos de la máquina](#los-datos-de-la-máquina)).
- Guarda cada equipo por su lado: si uno falla, se queda con su error y los demás se guardan igual.
- Al acabar, pone la puerta de enlace y la VLAN de los segmentos con las direcciones de los equipos leídos que enrutan
  (ver [Puerta de enlace y VLAN de los segmentos](#puerta-de-enlace-y-vlan-de-los-segmentos)), y se olvida el estado de
  las máquinas que ya no se leen (sin perfil, excluidas o retiradas).
- Por último, pone al día el Visto por última vez de las máquinas y las pasa entre Activa y Apagada (ver [Activa y
  Apagada, solas](escaner.md#activa-y-apagada-solas)).

**La página Lecturas SNMP** (desde **Escáner y avisos**, abajo a la derecha, o desde la ficha de un perfil de acceso,
que enseña los equipos que se leen con él, cada uno con lo que dijo su última lectura: «leído hace…» o su error, con
de cuándo es esa lectura y la última buena; un «Falta la clave de cifrado del servidor» de una lectura sin la clave,
con el servidor ya con ella, dice que es de antes y que la siguiente dirá cómo va, y en qué corregir, que se espere a
ella). La ven quienes ven los perfiles de acceso (los dos grupos). Arriba, si los hay, los **Destinos por
confirmar**: los equipos que han cambiado de IP principal o de nombre sin la administración, con **Confirmar** (ver
[Quién decide adónde van las claves](#quién-decide-adónde-van-las-claves)). Por cada equipo: su perfil, la última
lectura, la última buena, su estado, lo que tardó y cuánto se leyó (puertos, MACs, vecinos, entradas ARP y programas
apuntados) en la última buena. El estado es uno de tres:

- **Bien**: la última lectura fue bien.
- **Error** (en rojo): no responde, no acaba a tiempo, no se llega... Puede arreglarse solo en la ronda siguiente.
- **Aviso de configuración** (en naranja): el error es de la configuración (el perfil, sus claves, el certificado del
  cortafuegos), no de la red, y no se arregla solo: dice **qué corregir** («revisa la clave de cifrado del perfil»,
  «compara la huella que presenta con la de su consola y, solo si es la suya, cópiala en el perfil (Editar)»...), con
  el error debajo. Qué hacer con cada uno: abajo, en «Qué hacer con cada error» y [Si falla](#si-falla) (los de la
  API, en [La API de los cortafuegos](cortafuegos.md)).

Si en la última ronda entera **no se ha cambiado la puerta de enlace de algún segmento por ese equipo**, bajo su
estado, en naranja, sale el segmento con el porqué en corto: «Puerta de enlace sin cambiar por él en 198.51.100.0/24: no
se ha podido leer y puede ser su router.» (una de sus direcciones está en el segmento o es su puerta de enlace) o «…:
no se ha podido leer y aún no se saben sus direcciones.» (su última lectura buena no las guardó, como las de antes de
actualizar; ver [Puerta de enlace y VLAN de los segmentos](#puerta-de-enlace-y-vlan-de-los-segmentos)). Cada segmento
lleva un enlace y, al pasar por encima, lo leído que no se ha puesto y con lo que se queda. Se arregla consiguiendo
que ese equipo se lea (su estado dice por qué no): en la siguiente ronda entera en la que se lea bien, el segmento se
pone como los demás. Solo sale mientras su última lectura falla: si después se lee bien suelto (`--equipo`), la fila
ya no lo dice (la ficha de la máquina, sí, como de la última ronda entera).

La columna **Direcciones** da las del propio equipo en su última lectura buena (las que mira la ronda para la
[puerta de enlace de los segmentos](#puerta-de-enlace-y-vlan-de-los-segmentos)), en corto: las tres primeras, cada
una con un enlace a su segmento (el más pequeño de la tabla global en el que cae; el equipo no dice de qué VRF es
cada una), y «y N más», que lleva a la ficha de la máquina, con todas. Una que no cae en ningún segmento sale sin
enlace. Quien no puede ver los segmentos (un grupo hecho a mano con los perfiles de acceso y sin ellos) ve las
direcciones y las redes sin enlace y sin la descripción del segmento, como en el mapa; quien no puede ver las
máquinas, su nombre y «y N más» sin enlace a la ficha. Aquí y en la ficha.

Los filtros **Con error** y **Aviso de configuración** dejan solo los de cada uno (con cuántos hay), y **Exportar**
descarga lo que se ve en Excel o CSV, con las columnas Estado, Error, Qué corregir, Direcciones (todas) y Puerta de
enlace sin cambiar (los segmentos y el porqué, como en la lista: solo de los que fallan). Es una tabla interna: no se
importa ni va en el Excel de todo el inventario, y al sobrescribir el inventario se vacía con las máquinas. Al
actualizar, un error de la configuración que ya estaba sale como error hasta la ronda siguiente, que lo pone como
aviso; las puertas de enlace sin cambiar salen desde la primera ronda entera.

**En la ficha de cada máquina** que se lee, la tarjeta **Lectura periódica** dice lo mismo de ella: por SNMP o por la
API de un cortafuegos ([La API de los cortafuegos](cortafuegos.md)), cuándo se leyó, con qué perfil, su error si lo
hubo (con la última buena; si es un aviso de configuración, como tal y con qué corregir), cuánto se leyó en la última
buena y **todas sus direcciones**, cada una con un enlace a su segmento. Si en la última ronda entera no se ha
cambiado por ella la puerta de enlace de algún segmento, lo dice entero: cada segmento con lo leído que no se ha
puesto y con lo que se queda («198.51.100.0/24: leída 198.51.100.2, VLAN 10; se queda como está (198.51.100.254,
VLAN 10); también por «rt-sede-3».») y el porqué. La ven quienes ven los perfiles de acceso. En la ficha del perfil,
cada equipo dice su estado.

**A mano**, en el servidor, en `/srv/inventario`, desde el contenedor `lecturas` (o desde el de la web: los dos
llevan la clave de cifrado; el del descubrimiento, no):

```
sudo docker compose exec lecturas python manage.py lee_snmp
sudo docker compose exec lecturas python manage.py lee_snmp --equipo sw-planta1
sudo docker compose exec lecturas python manage.py lee_snmp --simular
```

| Opción | Para qué |
|---|---|
| `--equipo NOMBRE` | Solo esa máquina. No borra el estado de las demás |
| `--simular` | Lee y dice lo leído, sin guardar nada: también lo que cambiaría en cada máquina (también su software) y lo que se daría de alta en los catálogos ([Lo que no está en el catálogo](#lo-que-no-está-en-el-catálogo)) y, sin `--equipo`, la puerta de enlace y la VLAN que cambiarían en cada segmento ([Puerta de enlace y VLAN de los segmentos](#puerta-de-enlace-y-vlan-de-los-segmentos)). Antes del resumen, lo que se daría de alta en el catálogo de software y lo que se quitaría de él («Catálogo de software: se darían de alta 12 programas distintos y se quitarían 3 que ya no estarían en ninguna máquina.») |

Dice lo leído de cada equipo y sus errores (en la periódica, en el registro de `lecturas`: `sudo docker compose logs
lecturas`; y en Lecturas SNMP), y acaba con un resumen: «12 equipos leídos, 1 con error y 2 con un aviso de
configuración.». Antes, si la ronda ha dado de alta o ha quitado software del catálogo, una línea lo dice: «Catálogo
de software: 12 dados de alta y 3 quitados que ya no estaban en ninguna máquina.». Cada equipo va en una línea: lo
leído, lo guardado y, al final, lo que la lectura ha tenido que decir
(una parte que no se ha podido leer, las MACs de un MLT de un VOSS...), como mucho unos 3.000 bytes de eso: si hay más
(un VOSS con decenas de MLT), los que no caben se cuentan, «Y 25 avisos más (todos, al final de manage.py snmp).», y la
línea llega entera al syslog interno (que corta las de más de 8 KB). Los **avisos** («AVISO: …») son los errores de la
configuración, que no se arreglan solos en la ronda siguiente: sin perfil de acceso, un destino sin confirmar, un
perfil al que le falta algo o
con un tipo que todavía no se puede usar, claves del perfil que no se pueden descifrar, un cortafuegos con el perfil sin
huella que no tiene una IP principal de la red de dentro, credenciales de SNMP v3 o una clave de API que el equipo
rechaza, y un certificado del cortafuegos que no es el de la huella del perfil o que no se puede comprobar. Su línea
acaba con «Qué corregir: …», lo mismo que dice Lecturas SNMP. Los demás (no responde, no acaba a tiempo, no se llega)
son **errores**. Ni unos ni otros hacen fallar la orden: acaba bien (código 0) aunque fallen equipos, y solo acaba con
error si falla la propia ronda (sin base de datos, un fallo de la aplicación), que en la periódica sale como «La pasada
de snmp ha fallado (código 1)», con la traza justo encima. Nunca van dos lecturas que guardan a la vez: si ya hay una en
marcha (la periódica, o otra a mano), dice «Ya hay una lectura SNMP en marcha en otro proceso: no se lanza otra.» y sale
sin leer nada (`--simular` no guarda, así que va siempre). Cada equipo va en una sola línea: si lo que dice el equipo
(el texto de un error, un aviso) lleva un salto de línea u otro carácter de control, sale escrito como en Python (`\n`,
`\x1b`), y no parte la línea ni llega a la terminal o al syslog como si lo hubiera escrito la aplicación. Los nombres de
los puertos del aviso de un MLT van como se guardan (sin saltos de línea ni espacios de más).

**Qué hacer con cada error** (sale en la columna Estado y en la orden; los de la configuración, como avisos de
configuración, con qué corregir):

- **Falta la clave de cifrado del servidor** o **no se puede leer la comunidad / la clave con ella**: no se ha
  mandado nada al equipo. Pon la clave en el `.env` (y `actualizar.sh`, que vuelve a crear los contenedores con ella)
  o vuelve a escribir las claves del perfil (ver [Perfiles de acceso](#perfiles-de-acceso)). Si la web ya tiene la
  clave (la lista de perfiles no avisa) y aún sale este error, es de una lectura de antes: la ficha del perfil y
  Lecturas SNMP dicen de cuándo es, y la siguiente lectura lo cambia. Entonces «Qué corregir» ya no dice que pongas la
  clave, sino que esperes a la siguiente lectura: **no pongas otra**, que lo cifrado con la de ahora dejaría de poderse
  leer. Si sigue, mira que el contenedor `lecturas` esté en marcha (`sudo docker compose ps lecturas`).
- **El perfil no vale para leer**: le falta la comunidad, el usuario o una clave. Corrígelo en el perfil.
- **Ha cambiado adónde se lee**: su IP principal o su nombre han cambiado y no lo ha confirmado la administración; no
  se le ha mandado nada. Compruébalo y confírmalo en **Destinos por confirmar** (arriba en Lecturas SNMP), o corrige
  su ficha (ver [Quién decide adónde van las claves](#quién-decide-adónde-van-las-claves)).
- **No responde** y los demás de [Si falla](#si-falla): los mismos que en `manage.py snmp`. Pruébalo con **Probar** en
  el perfil o con `manage.py snmp`.
- **No ha acabado de leerse en 300 s**: un equipo muy grande o muy lento. Sube la espera del perfil solo si hace falta;
  mira antes si responde con `manage.py snmp --sin-macs`.
- **No se llega desde el servidor**: el servidor no tiene ruta hasta el equipo (o un cortafuegos lo corta: ver [El
  cortafuegos del servidor](#el-cortafuegos-del-servidor)).
- **Se ha leído, pero no se ha podido guardar lo leído**: un fallo de la aplicación con ese equipo; el resto se ha
  guardado. Si se repite, avisa a quien mantiene la aplicación con el texto del error.

### Puerta de enlace y VLAN de los segmentos

Al acabar cada ronda entera (no con `--equipo`: con un equipo suelto no se sabría si hay otro router en el mismo
segmento; con `--simular`, solo dice lo que cambiaría, abajo), la aplicación mira las direcciones de los equipos
leídos **que enrutan** (también de uno leído cuyo resultado no se ha podido guardar: se ha leído, y sus direcciones
cuentan). En cada segmento de la tabla global, IPv4 y que no agrupa a otros, las candidatas son las direcciones que
caen dentro **con su mismo prefijo** (la 198.51.100.1/24 en el 198.51.100.0/24; una /32 de gestión o un prefijo
distinto, no):

- **Solo cuentan los equipos que enrutan.** Cada equipo lo dice por SNMP (ipForwarding, de IP-MIB: sí o no); un
  cortafuegos leído por su API enruta siempre. Así, la IP de gestión de un switch que no enruta no pasa a ser la
  puerta de enlace de su segmento, aunque sea la única leída en él. Si un equipo no lo dice, sus direcciones tampoco
  cuentan (sus segmentos se quedan como estén) y la orden lo dice al final («No se sabe si enruta «sw-planta1» (no lo
  dice por SNMP: ipForwarding de IP-MIB)…»). En **Lecturas SNMP** y en la ficha de la máquina, las direcciones de un
  equipo que no enruta llevan detrás «(no enruta)»; `manage.py snmp` lo dice en la línea «Enruta:».
- **Una sola IP candidata** (aunque la tengan varios equipos): es su **puerta de enlace** y, si se sabe, su **VLAN**:
  la del nombre de su interfaz (Vlan10, Vl10, Vlanif30, irb.20...) o, si es un puerto de acceso, su VLAN de acceso.
  Son datos [auto]: lo escrito a mano se pisa. Sale en el historial del segmento firmado «SNMP», con el motivo «Leída
  en «rt-sede» (antes 198.51.100.254, VLAN 110)». Si no se sabe la VLAN, se queda la que había.
- **Varias** (dos routers con HSRP o VRRP, cada uno con su IP): no se cambia nada, y la orden lo dice al final («2
  routers candidatos (...), no se cambia su puerta de enlace»). Se escribe a mano la IP virtual.
- Si en la ronda **un equipo de red no se ha podido leer**, podría ser el otro router de un segmento (y el que sí se
  ha leído parecería el único): esa ronda no cambian los segmentos de los que puede ser el router, que son los que
  tienen dentro una de **sus IPs del inventario** (las de su máquina), una de las **direcciones de su última lectura
  buena** (cada lectura buena las guarda) o tienen una de ellas de **puerta de enlace**. Los demás segmentos se ponen
  como siempre. La orden dice al final cuáles no se han cambiado y por qué equipo («No se cambia la puerta de enlace
  de 198.51.100.0/24 y 203.0.113.0/24: no se ha podido leer «rt-sede-2», que puede ser su router.»); solo los
  segmentos en los que algo cambiaría, no los que ya están como lo leído. Lo mismo queda en ese equipo, en **Lecturas
  SNMP** (bajo su estado, mientras su última lectura falle) y en la tarjeta **Lectura periódica** de su ficha (cada
  segmento, con lo leído que no se ha puesto y por qué), hasta la siguiente ronda entera en la que ya no frene
  ninguno: un `--equipo` suelto no lo cambia. Uno cuya última lectura buena dijo que **no enruta** no es el router de
  nadie: sin leer, no deja ningún segmento sin cambiar.
- **Al actualizar**, las lecturas que ya había no tienen guardadas sus direcciones (se guardan desde entonces, en
  cada lectura buena). De un equipo sin leer cuya última lectura buena es de hace **menos de 7 días** y no las
  guardó, no se sabe en qué otros segmentos está: además de los de sus IPs del inventario, esa ronda no se cambia por
  otra **ninguna puerta de enlace ya puesta** (las vacías sí se ponen), y la orden lo dice («De «rt-sede-2» no se
  saben aún sus direcciones…» y «No se cambia por otra la puerta de enlace de …»). Lo mismo sale en **Lecturas SNMP**
  («…: no se ha podido leer y aún no se saben sus direcciones.», bajo su estado) y en la ficha de la máquina. Así la IP
  virtual de HSRP o VRRP escrita a mano no pasa a la IP propia del otro router por haberse parado un rato justo
  después de actualizar. En cuanto se lea bien una vez, cuenta como los demás, aunque no tenga ninguna dirección (un
  switch solo de nivel 2: se sabe que no es el router de nadie): lo que lo quita es conseguir que ese equipo se lea
  (su estado dice por qué no).
- De un equipo sin leer del que **solo se saben sus IPs del inventario** (nunca se ha leído bien, o su última lectura
  buena, sin sus direcciones, es de hace más de 7 días) solo se dejan sin cambiar los segmentos de esas IPs, y la
  orden lo dice («De «rt-sede-2» (sin leer) solo se saben sus IPs del inventario…»). Si es un router que comparte
  otros segmentos con otro (HSRP o VRRP), **registra en su máquina la IP de cada interfaz** en esos segmentos, o
  espera a que se lea bien una vez: si no, mientras no responda, el leído parecería el único en ellos.
- De un equipo sin leer del que **no se sabe ninguna dirección** (uno nuevo que nunca se ha leído bien y sin su IP
  registrada) no se sabe de qué segmentos puede ser el router: no deja ninguno sin cambiar, y la orden lo dice («No
  se ha podido leer «sw-nuevo» y no se sabe ninguna de sus direcciones…»). Es a propósito: si dejara todos sin cambiar,
  un solo equipo nuevo con el perfil mal (o apagado) pararía las puertas de enlace de todos los segmentos ronda tras
  ronda; a cambio, si fuera el otro router de un segmento con HSRP o VRRP, el leído pasaría por el único hasta que
  registres su IP en su máquina o se lea bien una vez. Registra la IP de los routers nuevos al darlos de alta.
- Los **segmentos con VRF** no se tocan: la misma red puede estar en varias VRF y el equipo no dice de cuál es cada
  dirección.

**Para verlo antes** (antes de la primera ronda, o de dar un perfil de acceso a más equipos), `lee_snmp --simular`
sin `--equipo` lee todos y dice, sin guardar nada, la puerta de enlace y la VLAN que cambiarían en cada segmento, con
lo que tiene ahora («198.51.100.0/24: pasaría a 198.51.100.1, VLAN 10. Leída en «rt-sede» (antes 198.51.100.254, VLAN
110).»), los que no se cambiarían y por qué, y al final qué equipos cuentan («Cuentan las direcciones de «rt-sede» y
«fw-sede», que enrutan; no cuentan las de 12 equipos que no enrutan.»). Si un segmento pasaría a una IP que no es su
puerta de enlace, es de un equipo que enruta y tiene ahí una dirección (un switch de nivel 3 con su IP de gestión en
ese segmento, cuando la puerta de enlace es otro equipo que no se lee): dale un perfil de acceso también al equipo
que hace de puerta de enlace (con dos candidatas, el segmento no se cambia) o, hasta entonces, no le des perfil a ese
switch. Las puertas de enlace de los segmentos son de la ronda entera: con `--equipo`, la orden solo dice cómo verlas.

**Las MACs vistas** que lee el SNMP (de la tabla de MACs o de la tabla ARP) y dejan de verse se borran a los 365 días,
en la [limpieza diaria](comprobacion-de-datos.md#la-limpieza-diaria); las escritas a mano o importadas, nunca.

## Solo lectura

La aplicación nunca cambia nada en los equipos: solo hace consultas SNMP de lectura (GET, GETNEXT y GETBULK), y una
prueba del código comprueba que ninguna parte manda un SET ni usa `snmpset`. Aun así, que el equipo tampoco lo deje:

- **SNMPv3 con autenticación y cifrado** (authPriv: SHA o mejor, y AES) y un usuario de una vista de **solo lectura**.
  En v2c, una comunidad de **solo lectura** (RO), nunca una de escritura, y distinta de la de fábrica.
- **En cada equipo, una lista de acceso** que solo acepte SNMP desde la IP del servidor del inventario.

Las órdenes de cada switch (Junos, ArubaOS-Switch, AOS-CX, EXOS, Enterasys y VOSS), en [Switches por
SNMPv3](switches.md).

## El cortafuegos del servidor

El servidor del inventario solo necesita hablar con los equipos que lee: la salida **UDP 161** hacia las IPs de los
equipos con perfil SNMP (o, si es más fácil, hacia los rangos que se escanean). Si el servidor tiene un cortafuegos de
salida, ábrela solo para eso; la aplicación no abre nada por su cuenta. Las preguntas de la lectura periódica (el
contenedor `lecturas`) y las de **Probar** (la web) salen de contenedores de Docker, con la IP del servidor: pasan por
la cadena de reenvío (forward), no por la de salida; las de `manage.py snmp` en el descubrimiento, por la de salida.
Por ejemplo, con nftables y los equipos de red en 192.0.2.0/24:

```
nft add rule inet filter output ip daddr 192.0.2.0/24 udp dport 161 accept
nft add rule inet filter forward ip daddr 192.0.2.0/24 udp dport 161 accept
```

Con el bastionado ([docs/bastionado.md](../bastionado.md)) ya está: `RANGOS_SNMP` y `PUERTOS_SNMP` de
`bastionado.conf` (y, para la API de los cortafuegos, TCP 443 a los de `RANGOS_API`: ver [La API de los
cortafuegos](cortafuegos.md#en-el-inventario)). La API de Proxmox VE (TCP 8006) y la de vCenter (TCP 443) van por
los mismos `RANGOS_API` y `PUERTOS_API`: añade la IP del servidor de cada una y el puerto 8006 ([Proxmox VE y
vCenter](hipervisores.md#en-el-inventario)).

Hacia dentro no hace falta nada: las respuestas de SNMP vuelven por la misma conexión.

## Si falla

El error dice qué pasa:

- **No responde: ¿la IP, el puerto, la comunidad o un firewall?** En v2c, una comunidad equivocada no da error: el
  equipo simplemente no contesta.
- **La clave de autenticación no es esa**, **el equipo no conoce ese usuario**, **la clave de cifrado no es esa**,
  **el equipo no admite ese nivel de seguridad**: revisa los datos de SNMP v3 del equipo. En la lectura periódica
  salen como avisos de configuración ([La lectura periódica](#la-lectura-periódica)).
- **El equipo da un OID que no avanza (…)**: al recorrer una tabla, el equipo ha dado el mismo OID que se le pedía o
  uno de antes, un fallo de su agente de SNMP (`snmpwalk` lo llama «OID not increasing»). La lectura para ahí, en vez de
  pedir lo mismo sin fin: en `ifStackTable` y `rcMltTable` sale como aviso y lo demás se guarda
  ([Un valor que no se entiende](#un-valor-que-no-se-entiende)); en las demás tablas, es un error de todo el equipo. En
  un FortiGate lo da un snmp-index repetido en dos interfaces: búscalo con `show system interface | grep snmp-index` y
  ponle a una otro que no tenga ninguna (`set snmp-index` en `config system interface`).
- **El equipo corta la tabla con un error noSuchName (sigue detrás de …)**: al recorrer una tabla, el equipo ha
  respondido noSuchName, pero detrás de la última fila leída hay otra de la misma tabla (se mira con un GETNEXT): un
  fallo de su agente de SNMP, que la deja a medias (en v1, ese error quería decir «no hay nada más»; en v2c y v3, a lo
  que pide la aplicación, GETBULK, no se da). Como el anterior: en `ifStackTable` y `rcMltTable` sale como aviso y lo
  demás se guarda; en las demás tablas, es un error de todo el equipo, no media tabla sin avisar. Si `snmpwalk` da la
  tabla entera y `snmpbulkwalk` no, es su GETBULK: mira si hay un firmware más reciente. Si de verdad no hay nada detrás
  (un agente que responde así al final de lo que deja ver), la tabla acaba ahí, sin error.
