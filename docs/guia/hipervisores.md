# Proxmox VE y vCenter

Las máquinas virtuales cambian a menudo: se crean, se apagan, pasan de un host a otro y les cambian las vCPU o la
memoria. La aplicación lee la API de **Proxmox VE** y la de **VMware vCenter** para que el inventario siga a lo que
hay de verdad: pone al día cada máquina virtual (en qué host está, su clúster, sus vCPU, su memoria, su disco y si está
Activa o Apagada) y propone en la [cola de equipos descubiertos](equipos-descubiertos.md) las que todavía no están.
Solo lee: nunca enciende, apaga, crea ni cambia nada en el hipervisor.

Un **ESXi suelto** (sin vCenter) no se puede leer: no tiene la API de vCenter. Se lee a través del vCenter que lo
gestiona; sin vCenter, sus virtuales se apuntan a mano o con el [Excel](importar-y-exportar.md).

## Qué lee y qué cambia

Cada clúster del inventario con un perfil de acceso de su hipervisor se lee en la misma
[lectura periódica](snmp.md#la-lectura-periódica) que los switches (el contenedor `lecturas`, cada «Minutos entre
consultas SNMP» de Ajustes). En cada lectura:

| Lee | Para qué |
|---|---|
| Proxmox VE: la versión, el clúster y sus nodos (con su IP y si están en línea) | Los **hosts**: cada nodo, con la máquina física del inventario que tiene su IP, su nombre o su nombre corto (lo de antes del primer punto). No una que es de otro clúster que también se lee por su API y que en su última lectura buena la sigue dando como host (por su nombre o su IP): dos clústeres con un nodo `pve1`, o dos sedes que repiten las IPs de sus nodos, no se lo quitan el uno al otro (lo dice en los avisos). Cuando el otro clúster deja de darlo (el host ha pasado de verdad a este), sí. Esa máquina queda en el clúster (y sus virtuales, con él). Solo puede alojar virtuales una de una categoría de tipo **Servidor** (la de «Hipervisor», por ejemplo) |
| vCenter: el clúster que se llama como el del inventario (sin mirar mayúsculas; si vCenter tiene uno solo y el perfil no lo lleva otro clúster del inventario, ese) y sus hosts | Lo mismo, con los hosts de ese clúster (un host que pasa de un clúster de vCenter a otro se sigue, aunque se añadiera a vCenter por su nombre y la API no dé su IP). Los hosts sueltos, fuera de un clúster de vCenter, no se leen |
| Las máquinas virtuales y los contenedores (LXC), con su host, si están encendidas, sus vCPU y su memoria | Cada una, con su máquina del inventario (abajo). Las **plantillas** no son máquinas: se cuentan y no se leen |
| La configuración de cada una (en vCenter, su detalle): sus tarjetas de red con su MAC, sus discos y el tipo de sistema (en vCenter, también su UUID) | Para casar cada virtual con su máquina por su MAC, su disco y el sistema para la cola |
| Si se puede, lo que dice el agente de dentro (el agente QEMU de Proxmox VE, las interfaces de un LXC o VMware Tools): las IPs de cada tarjeta y el sistema | La IP con la que se propone en la cola una virtual nueva. Si no hay agente, no responde o la cuenta no tiene permiso para eso, esa virtual se queda sin IPs y la lectura sigue |

**Cómo encuentra la máquina de cada virtual**, en este orden:

1. **Por su ID en la API**, que guarda en cada lectura: el VMID en Proxmox VE (el número, 100, 101...) y el UUID de
   instancia en vCenter (que no cambia aunque se mueva a otro clúster de vCenter). Así la sigue aunque le cambies el
   nombre en el hipervisor. Proxmox VE vuelve a usar el VMID de una virtual borrada: si la de ese VMID ahora se llama
   de otra forma y ninguna de sus MACs es de las que tenía en la última lectura (se guardan con su ID) ni de la
   máquina de antes, es otra virtual. Si esa vuelta no se ha podido leer su configuración, no se sabe: no se casa ni
   se olvida (esa máquina no cambia, no sale como que ya no está y ninguna otra virtual se la lleva esa vuelta). En
   vCenter, sin su detalle no hay UUID: sigue con la máquina con la que iba por su ID de vCenter (`vm-101`, que también
   se guarda; no por su nombre: una nueva que se llama como una borrada no es ella) y lo que se sabe de ella no cambia.
2. **Por su MAC**, si es de una sola máquina virtual del inventario. Si es de un equipo físico, o de varias máquinas,
   no se toca nada y lo dice en los avisos. Tampoco si esa máquina va con una virtual de otro clúster que la sigue
   viendo (una copia con la misma MAC, como la réplica de otro CPD): lo dice en los avisos y cada una se queda como
   está. Si la de ese otro clúster está apagada y esta encendida, sí: la máquina pasa a la que está encendida.
3. **Por su nombre**, o por su nombre corto (`db01` casa con `db01.example.org`), si hay una sola máquina virtual sin
   retirar con ese nombre y no va ya con otra virtual, de este clúster o de otro (una nueva que se llama como una
   borrada va a la cola, y la borrada sale como que ya no está; dos clústeres con una virtual que se llama igual no se
   quitan la máquina el uno al otro).

**Lo que cambia en cada máquina virtual**, y solo eso:

- **Alojada en** y **Clúster**: el host en el que está ahora (si ese host está en el inventario). Si se ha movido de
  host, se mueve también en el inventario. Si su host no está en el inventario, no se cambia su anfitrión; a una sin
  anfitrión se le pone el clúster.
- **CPU** (las vCPU), **Memoria** y **Disco** (la suma de sus discos, sin los CD-ROM), si la API los dice. El disco
  sale de la configuración (o del detalle) de la virtual: si esa vuelta no se ha podido leer, no cambia.
- **Estado**: Activa si está encendida y Apagada si está apagada (una en pausa o suspendida, no cambia), en las
  activas y apagadas que no están marcadas «Excluir del descubrimiento». Que la API la vea encendida cuenta también
  como **Visto por última vez**, así que el escáner no la pasa a Apagada aunque no responda a la red.

Nada más: el nombre, la categoría, el responsable, la sede, los comentarios, las IPs... son de quien los escribe y
la lectura no los toca. Cada cambio queda en el [historial](historial.md) de la máquina firmado «API», con el motivo
«Leído por la API de Proxmox VE en «Proxmox CPD»» (o «de vCenter en …»), y una lectura igual no deja nada.

**Lo que nunca hace:**

- **No da de alta máquinas.** Las virtuales que no casan con ninguna van a la cola de **equipos descubiertos**, con la
  fuente «API de un hipervisor», su MAC, la IP que da su agente (si la da), su nombre, su sistema y su host como
  «Visto por»: al darla de alta desde la cola, el formulario sale como máquina virtual alojada en ese host. Las que no
  tienen MAC ni IP no se pueden proponer: salen en los avisos.
- **No borra ni retira nada.** Una virtual del clúster que la API ya no da sale en los avisos («no está en la API»):
  si ya no existe, retírala tú.
- **No toca las excluidas ni las retiradas.** Una máquina marcada «Excluir del descubrimiento» no cambia; una retirada
  que sigue en el clúster sale en los avisos.

## En Proxmox VE: un token de solo lectura

En la consola de un nodo (por SSH, como root), una cuenta solo para esto, con el rol **PVEAuditor** (ver, sin poder
cambiar nada) en todo el clúster, y un token suyo:

```
pveum user add inventario@pve --comment "Inventario: solo lectura"
pveum acl modify / --users inventario@pve --roles PVEAuditor
pveum user token add inventario@pve lectura --privsep 0
```

La última orden enseña **una sola vez** el secreto del token (`value`): cópialo en el perfil (abajo) y no lo guardes en
otro sitio. El ID del token es `inventario@pve!lectura`. La cuenta no necesita contraseña: solo entra con el token.

Con `--privsep 0`, el token tiene los permisos de su cuenta. Si prefieres que el token tenga los suyos (`--privsep 1`,
el valor de serie), dale también a él el rol en `/`:

```
pveum user token add inventario@pve lectura --privsep 1
pveum acl modify / --tokens 'inventario@pve!lectura' --roles PVEAuditor
```

Lo mismo se hace en la web de Proxmox VE: Datacenter → Permissions → Users (Add), → API Tokens (Add) y →
Permissions (Add, ruta `/`, rol PVEAuditor, propagado).

**Las IPs de dentro.** Preguntar al agente QEMU de una virtual necesita un permiso que, según la versión, PVEAuditor
no da: sin él, la lectura lo dice una vez en los avisos y sigue, y las virtuales nuevas se proponen en la cola solo
por su MAC. En Proxmox VE 9 ese permiso es `VM.GuestAgent.Audit` (solo las órdenes de lectura del agente): si quieres
las IPs, dáselo aparte, en un rol con solo él:

```
pveum role add InventarioAgente --privs VM.GuestAgent.Audit
pveum acl modify / --users inventario@pve --roles InventarioAgente
```

(con `--privsep 1`, también con `--tokens 'inventario@pve!lectura'`). En Proxmox VE 8 el permiso es `VM.Monitor`, que
deja además mandar órdenes al monitor de QEMU: no lo des para esto, y quédate sin las IPs de las QEMU. Las interfaces
de los contenedores (LXC) se leen con PVEAuditor. Para que el agente dé las IPs, la virtual lo tiene que tener
instalado y activado (Options → QEMU Guest Agent).

**El servidor y el puerto.** La API está en el puerto **8006** de cualquier nodo del clúster: pon en el perfil el
nombre o la IP de uno (el que esté siempre encendido) y deja que el servidor del inventario llegue a ese puerto.

## En vCenter: una cuenta de solo lectura

En el cliente web de vCenter (Administration → Single Sign On → Users and Groups):

1. **Una cuenta solo para esto**, por ejemplo `inventario-lectura@vsphere.local` (o una del dominio), con una
   contraseña larga y solo para esto.
2. **El rol «Read-only» en la raíz** (Hosts and Clusters → el vCenter → Permissions → Add): la cuenta, el rol
   **Read-only** y **Propagate to children** marcado. Read-only ve los hosts, las virtuales y lo que da VMware Tools, y
   no puede cambiar nada.
3. **Que el servidor del inventario llegue al HTTPS de vCenter** (TCP **443**).

La aplicación usa la API REST de vCenter (`/api`, de vCenter 7.0 U2 en adelante): abre una sesión con el usuario y la
contraseña (`POST /api/session`), lee con ella (solo GET) y la cierra al acabar (`DELETE /api/session`), también si
algo falla o se acaba el tiempo de la lectura. Son las dos únicas peticiones que no son de lectura, y solo abren y
cierran su propia sesión.

**Cada clúster del inventario, con su nombre de vCenter.** Un perfil de vCenter vale para todos los clústeres de ese
vCenter: cada clúster del inventario lee el de vCenter que se llama igual (sin mirar mayúsculas ni espacios de más).
Si vCenter tiene un solo clúster y el perfil va en un solo clúster del inventario, ese, se llame como se llame. Si el
perfil va en varios, cada uno tiene que llamarse como el suyo (si no, todos leerían el mismo), y no puede haber dos que
se llamen igual sin mirar mayúsculas («CPD Principal» y «cpd principal»): el clúster no deja ponerle el perfil, y si ya
están, no se lee ninguno de los dos (los dos leerían el mismo de vCenter). Si es vCenter el que tiene dos así, vale el
que se llama exactamente como el del inventario.

## En el inventario

1. **El perfil de acceso** (Descubrimiento → Perfiles de acceso → Añadir; solo la administración), de tipo **API de
   Proxmox VE** o **API de vCenter**:
   - Proxmox VE: el **ID del token** (`inventario@pve!lectura`) y su **secreto**.
   - vCenter: el **usuario** y su **contraseña**.
   - **Servidor**: el nombre o la IP de vCenter, o de un nodo del clúster de Proxmox VE, sin `https://` ni el puerto
     (`pve1.example.org`, `192.0.2.11`). Va en el perfil, y no en el clúster, para que solo la administración decida
     adónde van el secreto y la contraseña. No vale una IP del propio servidor (ni `localhost`), de enlace local o de
     multidifusión. Tampoco un nombre que lleve a una así: al conectar, antes de mandar nada, se mira la IP a la que se
     ha llegado de verdad, y si es de bucle local, sin especificar, de enlace local, de multidifusión o reservada, no
     se le manda nada (en cada lectura, no solo al guardar el perfil). Si es una IP pública, solo con la huella del
     certificado en el perfil (abajo): sin ella, solo se lee en una IP de la red de dentro.
   - El **puerto** (8006 en Proxmox VE, 443 en vCenter) y la **espera** (10 segundos por petición) se ponen solos si
     se dejan los de SNMP.

   El secreto y la contraseña se guardan **cifrados** con la clave del servidor, como la comunidad SNMP, y **solo se
   escriben**: no se vuelven a enseñar en la ficha, la lista, el historial ni lo exportado. Al editar, dejarlos vacíos
   deja los que había, salvo si cambias el **servidor** o el **tipo** del perfil, **añades una huella** del
   certificado o **las quitas todas**: entonces hay que volver a escribirlos (lo guardado no se manda a otro sitio, ni
   a otro certificado, sin que lo escribas). Quitar una huella de varias, o cambiar el puerto, no lo pide. La clave de
   un perfil del cortafuegos tampoco pasa a uno de Proxmox VE, ni al revés.
2. **La huella del certificado.** Proxmox VE y vCenter suelen tener un certificado autofirmado. La aplicación nunca
   deja de comprobarlo, como con la [API de los cortafuegos](cortafuegos.md#en-el-inventario): sin huella en el
   perfil, con las autoridades del sistema; con la **Huella SHA-256 del certificado**, solo el de esa huella. Si no lo
   puede comprobar, no le manda nada y el error (en **Probar** también) dice la huella del certificado que presenta.
   Con un servidor en una IP pública, la huella es obligatoria.
   **Compárala** antes de copiarla: en Proxmox VE, en el nodo, Certificates (o
   `pvenode cert info --output-format json` en su consola); en vCenter, la del candado del navegador desde un PC de la
   administración. Con OpenSSL, desde un PC de la administración:

   ```
   openssl s_client -connect 192.0.2.11:8006 </dev/null 2>/dev/null | openssl x509 -noout -fingerprint -sha256
   ```
3. **El clúster** (Todo el inventario → Clústeres → Editar): **Plataforma** Proxmox o VMware y **Perfil de acceso**
   el de arriba. Un perfil de Proxmox VE lee su clúster entero: va en un solo clúster sin retirar. Uno de vCenter puede
   ir en varios (uno por clúster de vCenter). Un perfil de hipervisor no se pone en las máquinas, solo en los clústeres.
   El perfil de un clúster solo lo pone, lo cambia o lo quita la administración (a los demás el campo les sale sin
   poder tocarlo, y en la importación es un error de la fila), como el de una máquina; pero, al contrario que el de
   una máquina, no hay un destino que confirmar en Lecturas SNMP: se lee siempre en el servidor del perfil (con la IP
   a la que lleva mirada antes de mandar nada, en cada lectura: punto 1), y lo que otros cambian en el clúster o en
   sus hosts no lo lleva a otro sitio. Con otro servidor, otro tipo, una huella del certificado nueva o sin ninguna,
   el secreto o la contraseña del perfil se vuelven a escribir ([Quién decide adónde van las
   claves](snmp.md#quién-decide-adónde-van-las-claves)).
4. **Los hosts**: que cada nodo de Proxmox VE o host de vCenter esté en el inventario como máquina física de una
   categoría de tipo Servidor (como «Hipervisor»), con su IP o con el nombre que le da el hipervisor. Los que no están,
   salen en los avisos.
5. **Probar**, en la ficha del perfil: lee el servidor del perfil y enseña la versión, el clúster (o los clústeres de
   vCenter), los hosts y cuántas virtuales (y cuántas encendidas) y plantillas tiene, sin guardar nada y sin leer el
   detalle de cada virtual (con 10 segundos por petición, sin reintentos y 50 segundos como mucho). Cada prueba queda
   en el registro de la aplicación (quién, qué perfil y cómo fue).
6. **El cortafuegos del servidor**: las preguntas salen del contenedor `lecturas` (y las de Probar, de la web) con la
   IP del servidor, a TCP 8006 de los nodos de Proxmox VE o TCP 443 de vCenter. Con el bastionado, la IP del servidor
   de la API va en `RANGOS_API` de `/etc/bastionado/bastionado.conf` y el puerto 8006 en `PUERTOS_API` (los dos, junto
   a los de los cortafuegos), y después `aplica_bastionado.sh --solo cortafuegos`
   ([docs/bastionado.md](../bastionado.md)). Si hay un cortafuegos en medio, la regla del servidor del inventario a esa
   IP y ese puerto.

## La lectura periódica

No hay nada más que encender: en cada ronda de la lectura periódica, antes que los switches, se leen los clústeres
sin retirar con un perfil de su hipervisor (cuatro a la vez, con 5 minutos como mucho cada uno). Lo leído de cada
clúster se guarda todo o nada. Si en esos 5 minutos no da tiempo a leer la configuración (o el detalle) de todas sus
virtuales, lo leído vale: las que faltan se quedan esa vuelta sin sus MACs ni su disco (lo que se sabe de ellas no
cambia) y lo dice en los avisos. La vuelta siguiente empieza por las nuevas y luego por las que hace más que se
leyeron, así que en un clúster grande se leen todas en unas pocas vueltas (si en cada una da tiempo a 300, las 1000 en
cuatro). Si no se ha podido leer ni la lista, la lectura queda con su error.

Cómo fue cada uno sale en **Lecturas SNMP** (IPs → Avisos del escáner, abajo a la derecha), en la tabla
**Clústeres que se leen por la API de su hipervisor**: la versión, la última lectura y la última buena, su estado,
cuántos hosts y virtuales casan con el inventario, cuántas máquinas cambiaron y cuántas nuevas fueron a la cola, y los
avisos. Lo mismo en la ficha del clúster (la tarjeta **Lectura por la API**) y, en corto, en la del perfil.

A mano, en el contenedor `lecturas`:

```
sudo docker compose exec lecturas python manage.py lee_snmp --cluster "Proxmox CPD" --simular
sudo docker compose exec lecturas python manage.py lee_snmp --cluster "Proxmox CPD"
```

Con `--simular` lee y no guarda nada: dice, máquina por máquina, lo que cambiaría («~ «web01»: host: pve2 → pve1,
CPU: 2 → 4») y los avisos. Las virtuales de un host que entra en el clúster también salen («clúster: — → Proxmox CPD
(el de su host)»), aunque la API no las dé. Con `--cluster` solo se lee ese clúster; sin él, la ronda entera (los
clústeres y los equipos de SNMP).

## Si falla

El error sale en Lecturas SNMP, en la ficha del clúster y en Probar. Ninguno lleva el secreto ni la contraseña:

| Error | Qué pasa y qué hacer |
|---|---|
| Rechaza el token (401) | El ID o el secreto del token no valen, o el token ha caducado o se ha borrado. Revisa el perfil, o crea otro token |
| No deja leer al token (403) | Le falta permiso: el rol PVEAuditor en `/` (y, con `--privsep 1`, también al token) |
| Rechaza el usuario o la contraseña (401) | La cuenta de vCenter, su contraseña, que esté bloqueada o que su contraseña haya caducado |
| No deja leer a la cuenta (403) | Dale el rol Read-only en la raíz de vCenter, propagado a los hijos |
| No tiene la API REST de vCenter | Ese servidor no es un vCenter 7.0 U2 o posterior (un ESXi suelto, por ejemplo) |
| vCenter no tiene un clúster que se llame «…»; tiene «…» | Pon al clúster del inventario el nombre que tiene en vCenter (si el perfil lo tienen varios clústeres, cada uno el suyo) |
| El clúster «…» lleva el mismo perfil de vCenter y se llama igual sin mirar mayúsculas | Dos clústeres del inventario leerían el mismo de vCenter: no se lee ninguno. Cambia el nombre de uno por el que tiene en vCenter, o quítale el perfil |
| vCenter tiene 2 clústeres que se llaman «…» sin mirar mayúsculas | Pon al clúster del inventario el nombre del suyo con sus mayúsculas (o cámbiaselo en vCenter) |
| … es una dirección de bucle local (el propio servidor), sin especificar, de enlace local, de multidifusión o reservada: ahí no se mandan las credenciales del perfil | El servidor del perfil lleva (por su nombre, o por un DNS que ha cambiado) al propio servidor del inventario o a una IP que no es de un equipo. No se le ha mandado nada. Revisa el servidor del perfil y el DNS |
| … es una IP pública y el perfil no tiene la huella de su certificado | Sin huella, solo se lee en una IP de la red de dentro. No se le ha mandado nada. Compara la huella que dice y cópiala en el perfil |
| No se puede comprobar su certificado (…). La huella SHA-256 del certificado que presenta es … | Un certificado autofirmado y el perfil sin huella. No se le ha mandado nada. Compara la huella y cópiala en el perfil |
| El certificado que presenta no es el de la huella del perfil | Se renovó el certificado (o es otro equipo). No se le ha mandado nada. Compárala en su consola y, si es la suya, cámbiala en el perfil |
| No responde en 10 s | El nombre o la IP, el puerto (8006 o 443), un cortafuegos en medio o `RANGOS_API` y `PUERTOS_API` del bastionado |
| Responde con una redirección, que no se sigue | Ese puerto no es el de la API (en Proxmox VE, el 8006; en vCenter, el 443 del propio vCenter) |
| Su respuesta no es JSON válido / no es la de la API de Proxmox VE | Ese servidor y ese puerto no son la API (un proxy, otra web en la misma IP) |
| Su respuesta pasa de 8 MB | Una respuesta demasiado grande para ser la de un clúster: no se lee |
| No da ningún nodo | El token no ve los nodos: dale el rol PVEAuditor en `/` |

**Avisos que no son errores** (la lectura sigue y se guarda): los hosts que no están en el inventario, el host que se
llama como el de otro clúster que también se lee por su API (o tiene su IP) y que ese sigue dando, las virtuales que
ya no están en la API, las nuevas que
no se pueden proponer, las MACs de un equipo físico o de varias máquinas, la MAC de una máquina que va con una
virtual de otro clúster, la configuración o el detalle de una virtual que no se ha podido leer (su nodo no responde),
el tiempo que se acaba antes de leerlos todos y que el agente de dentro no responde o no tiene permiso.

En la lectura periódica, el token o la cuenta que no valen, la falta de permiso, el certificado, el clúster que no
está en vCenter (o que se llama como otro), la IP a la que lleva el servidor y lo que le falta al perfil son de la
configuración, no de la red: salen como **Aviso de
configuración**, con lo que hay que corregir, y `lee_snmp` los da como avisos («AVISO: …»). Mientras falla, el
clúster se queda con lo de su última lectura buena.

## Qué no hace (todavía)

- No lee un ESXi suelto (sin vCenter), ni los hosts de vCenter que no están en un clúster.
- No da de alta máquinas ni hosts: las virtuales nuevas van a la cola, y los hosts que faltan salen en los avisos.
- No lee los discos uno por uno, las redes virtuales (vSwitch, bridges) ni las instantáneas.
