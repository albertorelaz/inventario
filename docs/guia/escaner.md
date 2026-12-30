# El escáner

El escáner mantiene al día el estado de las IPs: mira cada 5 minutos, o los de «Minutos entre pasadas del escáner»
de [Ajustes](ajustes.md#escáner), quién responde en cada segmento y con qué MAC, compara con lo que dice el
inventario y avisa de lo que no cuadra. Da de alta las IPs que responden sin estar registradas (en «Asignada» y en su
máquina si responden con la MAC de una del inventario; si no, en «Revisar»), pero nunca borra ni libera una IP: eso
lo decide siempre una persona. Lo que no está en el inventario lo manda además a la
[cola de equipos descubiertos](equipos-descubiertos.md#de-dónde-llega), donde se revisa. Cada cambio que hace queda en
el [historial](historial.md), firmado «Escáner» y con su motivo.

![IPs → Avisos del escáner: el estado del escáner, los avisos sin revisar y cómo ve cada segmento](img/escaner.png)

## Cómo funciona

Va en el contenedor `descubrimiento`, que solo arranca con `COMPOSE_PROFILES=descubrimiento` en el `.env` (ver
[Instalar](instalar.md)). Usa la red del propio servidor, con todas sus tarjetas de red con IPv4, y hace tres cosas:

- **Una pasada cada 5 minutos, o los de «Minutos entre pasadas del escáner» de Ajustes**, en punto (con 5: :00, :05,
  :10...). Si una no ha acabado, la siguiente espera. Un cambio en Ajustes vale desde la pasada siguiente.
- **La escucha de ARP**, siempre en marcha. Oye lo que los equipos del mismo cable anuncian por ARP, también las
  «sondas» de un equipo que intenta coger una IP ocupada (es cuando Windows enseña el aviso de conflicto de IP). Un
  barrido no las ve nunca. Oye todas las tarjetas del servidor y solo apunta las IPs de los segmentos que el escáner
  ve por ARP.
- **El escaneo de puertos**, cada 3 horas si no se cambia en Ajustes (ver [Puertos abiertos](#puertos-abiertos)), con
  el nombre DNS de cada IP, los certificados de sus puertos HTTPS y sus webs (las
  [apps encontradas](apps-encontradas.md)).

La [limpieza diaria](comprobacion-de-datos.md#la-limpieza-diaria) no va aquí: la lanza el contenedor `tareas`, que
está siempre en marcha. Este entra en la base con la cuenta del escáner, que solo puede escribir lo que apunta el
escáner, y la limpieza borra de todo el inventario.

La [lectura SNMP periódica](snmp.md#la-lectura-periódica) de los equipos con perfil de acceso no va aquí, sino en el
contenedor `lecturas`, que arranca con el descubrimiento: necesita la clave de cifrado de los perfiles, y este
contenedor (root, con la red del servidor) no la lleva.

Los plazos de esta página (cada 5 minutos, o los de «Minutos entre pasadas del escáner» de Ajustes; los 7 días de
una IP que ha respondido hace poco y los 45 días sin responder para pasar a Candidata a liberar) son los de siempre y
salen de [Ajustes](ajustes.md). Lo que depende de cada cuánto pasa se cuenta en pasadas, así que cambia con ellos: el
escáner «no ha pasado» a las 3 pasadas (15 minutos), la General de un segmento lo da por retrasado a las 4 (20
minutos), más de 4 pasadas sin verse abre otro rato en el histórico, y dos equipos a la vez durante 2 pasadas (10
minutos) son un conflicto de IP. Las páginas enseñan siempre los de Ajustes.

### Qué segmentos recorre

Los que tienen marcado **Escanear** (viene sin marcar), de IPv4 y sin VRF. Un segmento que agrupa otros (un /16 con
sus /24) no se recorre él mismo: se recorren sus subsegmentos.

**Los de una [sonda](sondas.md) no los recorre el escáner del servidor**: ni su barrido, ni sus puertos (tampoco los
que ya se les conocen abiertos), ni lo que hay en cada puerto, ni sus certificados, ni sus webs, ni el [escaneo
amplio](#el-escaneo-amplio), ni sus conflictos de IP: el servidor no se conecta a esas IPs. Los lee la sonda, en el
propio segmento, y lo que ve se apunta igual que lo del escáner, firmado «Sonda» y su nombre. Al quitárselo a la sonda
(o al borrarla), lo vuelve a recorrer el escáner.

**El escáner solo ve la tabla global.** Un segmento de un VRF se puede marcar «Escanear», pero no se recorre: sale
«Sin escanear (el escáner solo ve la tabla global)», también en IPs → Avisos del escáner, y el formulario y la
importación lo avisan al marcarlo. Lo que guarda el escáner (el histórico, los avisos, los conflictos) va por la
dirección, sin VRF, así que es de la tabla global: en una IP, un segmento o un rango de un VRF no se lee nunca (la
192.0.2.5 de un VRF no enseña lo de la 192.0.2.5 global). Sus pestañas Histórico, Avisos, Conflictos de IP y Cambios
del escáner salen vacías, con la nota «El escáner solo ve la tabla global», y la ocupación de un rango de un VRF solo
cuenta sus IPs registradas.

En cada pasada averigua solo cómo ve cada segmento:

| Método | Cuándo | Qué hace |
|---|---|---|
| **ARP y ping** | Alguien contesta al ARP: el segmento llega a una tarjeta de red del servidor | Barrido ARP, que da la MAC de cada equipo y no lo para ningún cortafuegos. Si no es la red de ninguna tarjeta del servidor, las IPs registradas que no contestan al ARP se prueban además con ping y puertos |
| **Ping y puertos** | Nadie contesta al ARP: el segmento está detrás de un router | Ping a todas las direcciones; las IPs registradas que no contestan al ping se prueban en unos puertos TCP comunes (22, 80, 135, 443, 445, 3389 y 9100) |

El ARP de cada segmento sale por la tarjeta del servidor que tiene una dirección en él; si ninguna, por la que está en
una red que lo toca y, si no, por la principal (la de la ruta por defecto). Así un servidor con una tarjeta en cada
VLAN las ve todas por ARP.

Por ping y puertos no se ve la MAC, así que el escáner sabe que la IP está viva, pero no qué equipo es.

### Pasadas descartadas

Una pasada solo cuenta si contestan al menos la mitad de los equipos «fijos» del segmento (los que llevaban más de un
día respondiendo sin parar; con menos de tres, no se mira). Si no, se descarta, no se cambia nada y sale un aviso E:
así un corte de red no da por apagados todos los equipos.

### Lo que apunta en cada IP

La última respuesta, cómo respondió (ARP, Escucha ARP, Ping o Puertos TCP) y la MAC vista. Eso cambia en cada pasada
y no va al historial. Lo que sí queda es la pestaña **Histórico** de la IP: cada rato seguido en que respondió, con qué
MAC y cómo.

La actividad de una IP sale con un símbolo: ● ha respondido en los últimos 7 días, ◐ entre 7 y 45 días, ○ hace más
de 45 días o nunca.

## Los estados de una IP

Lo que el escáner compara es la **MAC esperada** de cada IP: las MACs de su máquina o, si no tiene máquina (o la
máquina no tiene MACs), la última MAC vista.

| Estado | Qué significa | Cómo cambia |
|---|---|---|
| **Asignada** | En uso por un equipo conocido. Es el estado al registrar una IP | Si pasa 45 días sin responder, el escáner la pasa a Candidata a liberar. Si responde otra MAC y no la de su equipo, a Revisar (con aviso D); si esa MAC es de otra máquina del inventario, no cambia nada y sale el aviso A |
| **Revisar** | Hay algo que mirar: responde una MAC que no es la esperada, o apareció sin estar registrada | Lo quita una persona, cuando sabe de quién es la IP: la asigna a su máquina y la pasa a Asignada, la marca como Reservada o la borra. Si no tiene máquina y responde con la MAC de una sola, el escáner la enlaza a ella y la pasa a Asignada (sin aviso) |
| **Candidata a liberar** | Lleva 45 días o más sin responder | Si vuelve a responder con su MAC, pasa sola a Asignada; con otra MAC, o sin MAC (por ping o puertos), a Revisar. Liberarla (borrarla) lo decide siempre una persona |
| **Reservada** | Ocupada aunque no responda: un equipo apagado, de reserva, de alguien de baja... | El escáner nunca la envejece. Si responde con la MAC prevista, pasa a Asignada; si no se puede confirmar quién es, a Revisar |
| **Rango DHCP** | La reparte el servidor DHCP | El escáner apunta si responde, pero nunca le cambia el estado |
| **Conflicto de IP** | Dos equipos la usan a la vez o se la disputan, y se repite | La pone y la quita el escáner: vuelve a su estado anterior tras 24 horas sin señales o al marcar el conflicto como revisado (o a Revisar, si ahora responde una MAC que no es la de su equipo). No se puede poner a mano |
| **Libre** | No es un estado guardado: una dirección del segmento sin registrar y fuera de los rangos DHCP y reservados | Si responde (fuera del rango DHCP), el escáner la da de alta: en Asignada y en su máquina si responde con la MAC de una sola (con aviso A); si no, en Revisar, con aviso B (o A si la MAC es de una máquina conocida) |

Algunos detalles:

- **Los 45 días solo cuentan con el escáner viendo el segmento**. Se cuentan desde la última respuesta o desde que
  empezó la «cobertura» del segmento, lo que sea más tarde; un corte de más de un día vuelve a empezar la cuenta. En
  una instalación nueva, ninguna IP pasa a Candidata antes de 45 días.
- **Los rangos cuentan en la ocupación**. Las direcciones sin registrar de un rango «DHCP dinámico» salen como DHCP
  dinámico, y las de un rango «Reservado», como Reservada: ninguna de las dos se propone como libre.
- Las IPs que responden dentro del rango DHCP no se dan de alta: solo quedan en el histórico.
- **Enlazar por la MAC**: una IP se enlaza a una máquina solo si todas las MACs con que responde son de esa máquina y
  la máquina no tiene «Excluir del descubrimiento». Si responden MACs de varias máquinas, o una que no es de ninguna,
  la IP nueva entra en Revisar (y una que ya estaba en Revisar se queda así). Queda en su historial: «Enlazada a X
  por su MAC Y». Si era la IP principal de otra máquina, esa la pierde.
- **Sin Escanear, las libres no están comprobadas**: puede haber un equipo usándolas sin que nadie lo sepa.

## Activa y Apagada, solas

Al final de cada pasada del escáner y de cada lectura SNMP, cada máquina queda con su **Visto por última vez**: lo
último que se sabe de ella encendida. Es lo más reciente de tres cosas: la última respuesta de sus IPs, la última vez
que un switch ha visto una de sus MACs en su tabla de MACs y su última lectura SNMP buena. Una entrada en la tabla ARP
de un router no cuenta (tampoco la MAC vista de la tabla ARP en el puerto de un cortafuegos): el router la guarda horas
y daría por encendida una máquina apagada.

- **Pasa sola a Apagada** la máquina Activa que lleva las **Horas sin responder para Apagada** de
  [Ajustes](ajustes.md#escáner) (24 por defecto) o más sin verse, pero solo si el descubrimiento sigue mirando donde
  se la veía: una IP suya está en un segmento que el escáner ha recorrido bien en sus últimas pasadas y que ve sin
  cortes desde antes de esas horas, o el switch donde se vio su MAC por última vez se ha leído bien por SNMP después.
  Si no se cumple ninguna de las dos (el escáner no ve bien su segmento y ese switch no se lee), no se apaga.
- **Vuelve sola a Activa** la máquina Apagada que se ha visto en esas horas y después de pasar a Apagada. También la
  que se apagó a mano y vuelve a responder: si responde, está encendida. Lo que respondió antes de apagarla no cuenta.
- **No se tocan nunca** las que no se han visto nunca, las Averiadas, las Retiradas y las marcadas «Excluir del
  descubrimiento» (ver abajo). Solo pasan entre Activa y Apagada.

Cada cambio queda en el historial de la máquina, firmado «Escáner», con su motivo: «Activa → Apagada: lleva 30 horas
sin responder (visto por última vez: 12/03/2026 18:40)» o «Apagada → Activa: vuelve a responder». El Visto por última
vez cambia en cada pasada y no va al historial.

## Dónde se ve

### En cada segmento

IPs → Segmentos, y el segmento. Sus pestañas:

- **General**: la ocupación, lo pendiente (a revisar, candidatas, conflictos y avisos), las libres agrupadas en
  tramos (un clic en un tramo registra su primera dirección), el DHCP (cuántas del rango dinámico se usan ahora mismo,
  reservas de equipos que nunca aparecen y reservas que usa otra MAC), las candidatas «para liberar primero» (de más a
  menos días sin responder, con el motivo de cada una), los avisos, los últimos cambios del escáner y los datos de la
  red: la máscara, la puerta de enlace y, junto a ella, el **Router** (la máquina de la IP registrada con esa
  dirección en su VRF, con su enlace; «—» si esa IP no está registrada o no tiene máquina). La puerta de enlace y la
  VLAN se escriben a mano o las lee el SNMP de los routers, si solo uno tiene una dirección en el segmento (ver
  [Puerta de enlace y VLAN de los segmentos](snmp.md#puerta-de-enlace-y-vlan-de-los-segmentos)).
- **Ocupación**: el mapa de casillas, de segmentos de hasta /22 (1024 direcciones) en IPv4. Al pasar el ratón por una
  casilla salen sus datos; un clic en una libre la registra.
- **Direcciones IP**, **Avisos** y **Conflictos de IP** de ese segmento. Las dos últimas tienen **Exportar**: sus
  avisos y el histórico de respuestas de sus direcciones (ver [Descargar lo del escáner](#descargar-lo-del-escáner)).
- **Cambios del escáner**: cada cambio de estado y cada alta que ha hecho, con el estado de antes, el nuevo y el
  motivo, de los últimos 7, 30, 90 o 365 días.

![El mapa de ocupación de un /23: asignadas, una a revisar, el rango DHCP y las libres](img/ocupacion.png)

### En cada IP

La ficha dice por qué está en su estado, si ha respondido hace poco, la MAC vista, su equipo, sus avisos, su reserva
DHCP y sus últimas respuestas. Sus pestañas: **Histórico** (todas sus respuestas; enseña las 500 últimas y
**Exportar** las baja todas), **Avisos** (con su **Exportar**), **Puertos abiertos** e **Historial**.

![La ficha de una IP en «Revisar»: la detectó el escáner y no está asignada a ninguna máquina](img/ip-revisar.png)

### En cada máquina

La tarjeta **Avisos del escáner** de su ficha reúne los avisos sin revisar de sus IPs y de sus MACs (solo sale si hay
alguno). Se calculan con las IPs y las MACs que tiene hoy: si la MAC de una máquina responde en la IP de otra, el
aviso sale en las dos fichas. Las IPs con VRF no cuentan, porque el escáner solo ve la tabla global.

### En IPs → Avisos del escáner

Arriba dice si el escáner funciona (si lleva 3 pasadas sin pasar, 15 minutos con los plazos de siempre, sale en
rojo). Debajo, los avisos sin
revisar y cómo ve cada segmento: el método, cuántos responden, la media y la última pasada buena (o por qué se
descartó). La explicación de cada aviso y de cada cambio de estado se despliega en la propia página. **Exportar**
baja los avisos (con el tipo elegido), el histórico de respuestas de todas las IPs y cómo ve el escáner cada segmento.

## Los avisos

| Aviso | Cuándo sale | Qué hacer |
|---|---|---|
| **A · MAC conocida en otra IP** | Una máquina del inventario responde en una IP que no estaba registrada: la IP se da de alta en Asignada, ya en esa máquina (en Revisar si son MACs de varias máquinas o la máquina está excluida del descubrimiento). O responde solo la MAC de otra máquina en una IP asignada: no se cambia nada | Si es otra IP del mismo equipo, nada. Si la IP es de otra máquina, mira cuál de las dos la tiene mal puesta. El aviso sale en las fichas de las dos máquinas |
| **B · IP sin registrar que responde** | Contesta una IP sin registrar, fuera del rango DHCP. Se da de alta en Revisar y el equipo entra en la [cola de equipos descubiertos](equipos-descubiertos.md) | Averigua de quién es (el fabricante de la MAC, la pestaña Histórico) y revisa su fila de la cola («En la cola»): darlo de alta, asociarlo a su máquina o ignorarlo revisa también el aviso. O desconecta el equipo |
| **D · Otra MAC o conflicto de IP** | Una IP Asignada responde con una MAC que no es la de su equipo, o hay un conflicto de IP que se repite | Mira la pestaña Conflictos de IP o el Histórico de la IP: un equipo cambiado, una IP puesta a mano en dos sitios... |
| **E · Escáner sin visibilidad** | Se ha descartado una pasada de un segmento (ver arriba) | Si se repite, revisa la conexión del servidor o del segmento. Se cierra solo cuando el escáner vuelve a verlo |
| **P · Puerto nuevo abierto** | El escaneo de puertos (o un resultado de escaneo que se importa) ve un puerto que no estaba, o uno cerrado que se abre otra vez | Mira qué es y confírmalo (ver [Puertos abiertos](#puertos-abiertos)). Se cierra solo al confirmarlo o al cerrarse el puerto |
| **S · Servicio expuesto** | En un puerto abierto hay algo que cualquiera de la red puede usar sin contraseña (un Redis, un MongoDB, la API de Docker...) o que no debería estar a la vista (un depurador de Java, AJP): ver [Qué hay en cada puerto](#qué-hay-en-cada-puerto). Uno por puerto: no se repite en cada escaneo | Ciérralo en el cortafuegos del equipo o ponle contraseña. Se cierra solo cuando el escáner ve que ya no está expuesto o que el puerto se ha cerrado; confirmar el puerto no lo cierra |
| **C · Cifrado débil** | La web de un puerto abierto (la pedida a su IP) solo saluda con el TLS de antes: TLS 1.0 o 1.1, un cifrado o una clave que ya no se aceptan (ver [Cifrado débil](apps-encontradas.md#cifrado-débil)). El aviso dice con qué protocolo y qué cifrado saludó. Uno por puerto: no se repite en cada escaneo | Actualiza el firmware del equipo o su configuración de TLS. Se cierra solo cuando el escáner ve que ya saluda con el TLS de hoy o que el puerto se ha cerrado; confirmar el puerto no lo cierra |
| **U · Equipo desconocido en un puerto** | La tabla de MACs de un switch (por SNMP) tiene, en un puerto que no es un enlace, la MAC de un equipo que no es de ninguna máquina. Solo en los puertos con pocas MACs a la vez (las de «MACs por puerto sin avisar» de [Ajustes](ajustes.md), o menos): en uno con más, un punto de acceso o un hipervisor, no se avisa | Averigua qué es (el fabricante de la MAC, el switch y el puerto del aviso) y apúntalo en el inventario con su MAC, o desconéctalo |
| **L · Enlace distinto del apuntado (LLDP/CDP)** | Un switch anuncia por LLDP/CDP un vecino distinto del apuntado a mano o por plantilla en ese enlace. Gana lo que anuncia el equipo: el enlace se cambia (pasa a ser de LLDP/CDP) y el cambio queda en su historial | Mira el historial del enlace: si lo apuntado era lo bueno, revisa el cableado; si no, nada |

- **En la cola** lleva a la fila del equipo en la [cola de equipos descubiertos](equipos-descubiertos.md): la tienen
  el B de una IP que el escáner da de alta en Revisar y el U de la tabla de MACs de un switch. Revisar esa
  fila (darla de alta, asociarla o ignorarla) revisa también sus avisos, con «(al revisar el equipo descubierto)»
  detrás de quién lo hizo; «Volver a pendientes» no los reabre. Lo ve quien puede ver los equipos descubiertos.
- **Revisado** solo quita el aviso de pendientes: no cambia nada en la IP. «Marcar todos como revisados» lo hace con
  todos (o con los del segmento, desde su pestaña Avisos: exactamente los que enseña, así que desde un segmento que
  agrupa otros, también los de sus subsegmentos).
- La pestaña Avisos de un segmento que agrupa otros (un /16 con sus /24) enseña también los de sus subsegmentos:
  los de sus IPs y los que son de todo un subsegmento (como el E).
- El mismo aviso no se repite en 7 días.
- Pueden marcar avisos como revisados el grupo «Uso diario» y los superusuarios.

## Conflictos de IP

IPs → Conflictos de IP enseña las IPs que han tenido más de una MAC en los últimos 30 días, según el escáner y la
escucha de ARP. Hay tres tipos:

- **IP duplicada (a la vez)**: dos equipos responden con la misma IP al mismo tiempo.
- **Otro equipo intentó usarla**: un equipo pidió la IP (la «sonda ARP»), vio que estaba cogida y se retiró.
- **Cambio de equipo**: las MACs se turnan sin coincidir. Un solo cambio es un equipo sustituido.

Un conflicto es **real** si se repite en los últimos 7 días y ha dado señales en las últimas 24 horas: dos MACs
respondiendo a la vez 10 minutos o más (tres pasadas), otra MAC que ha intentado coger la IP dos veces o más, o MACs
que se turnan y vuelven (A → B → A). Entonces la IP pasa a «Conflicto de IP» y sale un aviso D. Los demás son
**puntuales**: solo se enseñan en la página y la IP no cambia. En el rango DHCP dinámico solo cuenta la IP duplicada
(que una IP dinámica cambie de equipo es lo normal).

Para resolverlo, quita la IP al equipo que no debe tenerla (una IP puesta a mano o una reserva DHCP equivocada) y deja
que el escáner lo compruebe. **Revisado** quiere decir «ya lo he visto»: el conflicto no vuelve a salir salvo que
aparezca otra MAC, y si la IP estaba en «Conflicto de IP», vuelve a su estado anterior en la siguiente pasada. «Ver
también los revisados» los enseña otra vez.

Una IP que llega en «Conflicto de IP» sin que lo haya puesto este escáner (en el Excel entero de otra instalación,
que no trae lo que vio su escáner) pasa a **Revisar** en la primera pasada buena de su segmento que no vea en ella
ningún conflicto real: no se sabe cuál era su estado anterior. Si el conflicto sigue, se queda hasta que deje de
verse. Fuera de los segmentos que recorre el escáner no cambia: cámbiala en su ficha.

## Descargar lo del escáner

Lo que guarda el escáner no se importa, pero se puede bajar entero, en Excel o en CSV, desde el botón **Exportar** de
sus páginas:

| Qué | Desde dónde | Columnas |
|---|---|---|
| **Histórico de respuestas** | La pestaña Histórico de una IP, las pestañas Avisos y Conflictos de IP de un segmento (lo de sus direcciones, registradas o no) e IPs → Avisos del escáner (el de todas las IPs) | IP, MAC, Fabricante, Fuente, Cómo, Desde, Hasta, Veces |
| **Avisos** | IPs → Avisos del escáner (con el tipo elegido), la pestaña Avisos de un segmento (con los de sus subsegmentos) y la de una IP. Los sin revisar o, en «también los revisados», todos | Tipo, IP, MAC, Red, Texto, Creado, Revisado, Revisado por, Equipo descubierto (su fila de la cola: su MAC o, sin ella, su IP) |
| **Conflictos revisados** | IPs → Conflictos de IP | IP, MACs, Revisado, Revisado por |
| **IPs en conflicto** | IPs → Conflictos de IP | IP, Estado anterior, Motivo, Desde |
| **Cómo ve el escáner cada segmento** | IPs → Avisos del escáner | Segmento, Método, Cobertura desde, Última pasada buena, Última pasada, Respuestas, Media, Nota, Estado |

- **Lo más reciente primero**, y como mucho **100.000 filas**. Si hay más, el fichero lo dice en su primera fila y la
  página, encima: «Solo las 100.000 filas más recientes: filtra para descargar el resto» (por ejemplo, el histórico de
  un segmento o de una IP en vez del de todas).
- Las fechas van en la **hora local**, la que se ve en las páginas. El CSV, separado por `;`, como el de las listas.
- El **Estado** de cada segmento se calcula al descargar: **Buena** (la última pasada es reciente y contó), **Descartada**
  (la última pasada no contó: contestaron muy pocos de sus equipos fijos o falló el barrido), **Retrasada** (la última
  pasada es de hace más de 4 pasadas, 20 minutos con los plazos de siempre) o **Sin escanear** (sin Escanear, de un VRF,
  un segmento que agrupa otros, que se recorre por sus subsegmentos, o todavía sin ninguna pasada).
- Lo de una IP o un segmento de un VRF sale vacío: el escáner solo ve la tabla global.
- Las puede bajar quien ve las direcciones IP (los grupos «Solo lectura» y «Uso diario»).

### Cuánto se guarda

La limpieza diaria borra los periodos del histórico de respuestas que acabaron hace más de **«Días que se guardan los
avistamientos»** de [Ajustes](ajustes.md) (365 si no se cambia). Un periodo que sigue abierto (la IP sigue
respondiendo) no se borra, aunque empezara antes. Los avisos, los conflictos revisados y lo demás del escáner no se
borran por antigüedad.

## Excluir del descubrimiento

Es una casilla de cada máquina, en el bloque «Administración» de su formulario. Sirve para equipos
delicados (electromedicina, industriales) o que no se pueden leer. Con ella marcada:

- el escáner no hace ping a sus IPs ni prueba sus puertos, y el escaneo de puertos se las salta;
- si su segmento se ve por ARP, el barrido ARP les pregunta como a cualquier otra IP (es lo que hace cualquier equipo
  de la red) y la escucha oye lo que anuncian: se apunta que han respondido;
- su estado no cambia nunca por el escáner: ni pasan a Candidata, ni a Revisar, ni a Conflicto de IP;
- la máquina tampoco pasa sola entre Activa y Apagada.

## Puertos abiertos

El escaneo de puertos busca puertos TCP abiertos en las IPs **registradas** de los segmentos que se escanean (salvo
las de máquinas excluidas del descubrimiento). Se ven en IPs → Puertos abiertos, en la pestaña Puertos abiertos de
cada IP y en la de cada máquina (los que no están cerrados, de todas sus IPs). La lista tiene la columna Máquina (la de
la IP del puerto: se calcula), que se puede ordenar. Nadie los da de alta a mano: los pone el escáner o un fichero de
escaneo que se importa (ver abajo).

**Cuándo**: según Ajustes → Escaneo de puertos → «Frecuencia del escaneo de puertos»: Cada hora, Cada 3 horas (la de
siempre), Cada 6 horas, Diaria o Semanal. El ping y el ARP siguen con sus pasadas (cada 5 minutos, o los de Ajustes).
El descubrimiento mira cada hora si ya toca.

**Qué puertos**: «Puertos que busca el escáner». Vacío, unos 260, los más comunes (servicios, gestión, bases de
datos, aplicaciones como Redis, Elasticsearch o Kafka, contenedores, hipervisores, equipos de red...). O una lista con
rangos: `1-1024, 3389, 8006`, hasta 20.000 puertos (con más, cada escaneo tardaría horas). Además, en cada IP prueba
siempre los puertos que ya tiene abiertos (los que encontró el [escaneo amplio](#el-escaneo-amplio) o se importaron),
aunque no sean de la lista: así se ve si se cierran. Ver [Ajustes](ajustes.md).

Cada puerto tiene un estado:

| Estado | Qué significa |
|---|---|
| **Nuevo** | El escáner lo acaba de ver (o se ha vuelto a abrir). Da un aviso P hasta que alguien lo confirma |
| **Confirmado** | Alguien ha dicho que está bien que esté abierto |
| **Cerrado** | Dejó de verse. Solo se cierra si la IP sigue viva: si el equipo está apagado, sus puertos no se cierran |

Lo que hace una persona: abrir el puerto, **Editar**, decir qué hay en él (Descripción, y la Aplicación si es de una
del inventario) y pasarlo a Confirmado. Al confirmarlo se cierra su aviso de puerto nuevo. También puede corregir el
**Servicio**, que el escáner supone por el número del puerto o por lo que contesta (ver [Qué hay en cada
puerto](#qué-hay-en-cada-puerto)). La IP, el puerto y el protocolo se ven pero no se cambian, y un
puerto Confirmado o Cerrado ya no cambia de estado a mano: es el registro de lo que vio el escáner. Hace falta permiso
para cambiar puertos abiertos (los superusuarios lo tienen; el grupo «Uso diario», no).

El escaneo de puertos pone el servicio a los que encuentra nuevos; en uno que ya estaba, solo si no tenía (así no
pisa el que corrigió una persona). Lo que reconoce al preguntarle sí lo cambia, pero solo si el que había lo puso el
escáner (el del número del puerto o el que reconoció antes).

**Importar un resultado de escaneo** (la plantilla «Puertos abiertos»): la IP tiene que estar registrada (se busca
por su dirección, sin la máscara, en su VRF) o darla de alta otra hoja del mismo Excel (Direcciones IP, o la columna
IP de una hoja de máquinas). Lo nuevo entra como Nuevo, con su aviso de puerto nuevo, aunque el
fichero diga Confirmado (el de una IP de un VRF entra Nuevo sin aviso: los avisos son de la tabla global). Lo que ya
está depende del fichero:

- **sin la columna Estado** es un resultado de escaneo: el puerto cuenta como visto otra vez (su «Última vez visto»
  pasa a ser ahora y, si estaba Cerrado, vuelve a Nuevo con su aviso), su servicio pasa a ser el del fichero y la
  descripción, la aplicación y los comentarios solo se ponen si no tenía. Esto pide permiso para cambiar puertos
  abiertos: sin él, la revisión lo avisa y el puerto no se toca;
- **con la columna Estado** es una exportación de la lista: lo que ya está sale «Ya está» y no se toca (ni su estado
  ni sus fechas); si trae otra descripción, aplicación, comentarios o servicio, la revisión avisa de que eso se cambia
  en el propio puerto. Un puerto que no está y viene como Cerrado es un error.

Así, exportar la lista y volver a importarla no cambia nada.

Los puertos de gestión crean solos el **acceso** que les corresponde en la máquina de la IP, si no lo tenía, con la
descripción «Lo encontró el escáner»: SSH (22), RDP (3389), web (80, 443 y 8443), la consola de Proxmox (8006) y la
gestión remota de iLO (17988) e Intel AMT (16992).

### Qué hay en cada puerto

Después de buscarlos, el escaneo **pregunta a cada puerto abierto qué es**, como haría un programa que se conecta a él:
escucha lo que dice al conectar (SSH, FTP, correo, MySQL, VNC... se presentan solos) y, si no dice nada, le manda el
saludo de cada protocolo, uno detrás de otro, hasta que uno le contesta. Lo que reconoce se apunta en el puerto:

- **Servicio identificado**: lo que es (ssh, redis, mongodb, docker, kubelet...), con el **Producto** y su **Versión**
  si los dice (OpenSSH 9.2p1, Redis 7.2.4, nginx 1.24.0...);
- **Lo que contesta**: un resumen en una línea (el saludo, el título de la web, el certificado, si pide contraseña);
- **Habla TLS** y **Habla HTTP**: si el puerto va cifrado y si es una web, en cualquier número de puerto;
- **Riesgo**: si es algo que no debería estar abierto así, con su explicación; da el aviso [S · Servicio
  expuesto](#los-avisos);
- **Identificado**: cuándo se le preguntó por última vez.

Lo que sabe reconocer:

| Qué | Cómo lo sabe |
|---|---|
| SSH, FTP, SMTP, POP3, IMAP, Telnet, VNC, MySQL y MariaDB, rsync | Lo que dicen al conectar |
| PostgreSQL | Le pregunta si admite TLS (y, si sí, lee su certificado) |
| Redis, Memcached, MongoDB, Zookeeper | Le pide su versión (PING, «version», «isMaster», «srvr») |
| AJP (Tomcat), JDWP (el depurador de Java), Java RMI, AMQP (RabbitMQ), MQTT, RDP | El primer paso de su protocolo |
| Cualquier puerto con TLS | El saludo TLS: lee el certificado, como en [los certificados](#los-certificados-de-los-puertos-https) |
| Cualquier web (HTTP o HTTPS) | Un GET de «/», como en [las webs](#las-webs-de-los-puertos-abiertos) |
| La API de Docker, Kubernetes, el kubelet, Elasticsearch y OpenSearch, etcd, Consul, Jenkins, Prometheus y sus exportadores, Grafana, Kibana, InfluxDB, CouchDB, RabbitMQ, MinIO, Tomcat, WinRM, WSD... | Lo que contesta esa web: sus cabeceras y su página |

**Lo que no hace nunca**: no manda usuarios ni contraseñas (tampoco las de fábrica), no cambia nada en el equipo, no
aprovecha ningún fallo. Solo saluda y pregunta «¿quién eres?» con lo que cualquier programa manda al conectar. Cada
conexión espera 3 segundos como mucho, se leen como mucho 16 KB de lo que contesta y todo el puerto tiene 25
segundos. A las impresoras (9100, 515), a los autómatas y equipos industriales (Modbus 502, S7 102, EtherNet/IP 44818,
DNP3 20000, IEC 104 2404, OPC UA 4840) no se les manda nada: solo se escucha lo que dicen solos (una impresora puede
imprimir lo que le llega, y un autómata puede no estar hecho para que le hablen cosas raras). Lo que contesta un
puerto se guarda sin caracteres de control ni invisibles y cortado a su largo.

Pregunta a varios puertos a la vez, pero a pocos de una misma IP, y a cada puerto, como mucho, cada 20 horas (a uno
que se acaba de abrir, siempre). Si un puerto no contesta a tiempo, se queda lo que se sabía de él. En IPs → Puertos
abiertos salen el Producto y el Riesgo; el servicio identificado, lo que contesta, si habla TLS o HTTP y cuándo se
identificó son columnas que se pueden añadir (botón Columnas). Se filtra por Riesgo, Expuesto, Habla TLS y Habla HTTP,
y la búsqueda encuentra también el producto.

Lo que reconoce queda en el historial del puerto, firmado «Escáner», con «Identificado en IP:puerto». La línea
«Servicios: …» del resultado de `manage.py puertos` dice cuántos puertos ha preguntado, cuántos ha reconocido y
cuántos están expuestos por primera vez.

En los segmentos de una [sonda](sondas.md) pregunta la sonda, con las mismas reglas, los mismos topes y cada 20 horas
(a uno nuevo o que se acaba de abrir, siempre), y el servidor lo apunta igual, con su aviso S, firmado «Sonda» y su
nombre.

**Los riesgos** (los que dan el aviso S):

| Riesgo | Por qué |
|---|---|
| Redis sin contraseña, Memcached sin contraseña, MongoDB sin contraseña, Elasticsearch sin contraseña | Cualquiera de la red puede leer (y borrar) sus datos |
| API de Docker sin protección, API de Kubernetes con acceso anónimo, kubelet sin autenticación, etcd sin cifrar | Quien llega a ella puede arrancar contenedores o leer los secretos: es como tener el equipo entero |
| AJP abierto (Ghostcat) | El conector interno de Tomcat: si se usa desde fuera, puede dejar leer los ficheros de la aplicación |
| Depuración remota de Java abierta | El depurador de Java (JDWP): quien se conecta puede ejecutar lo que quiera en el programa |
| Java RMI abierto | Muchas versiones aceptan objetos que ejecutan código al leerlos |
| VNC sin contraseña, Escritorio remoto sin NLA, Telnet abierto | El escritorio o la consola, sin contraseña, enseñando la pantalla de entrar a cualquiera o con la contraseña sin cifrar |
| MQTT sin contraseña | Cualquiera puede leer y mandar los mensajes de los sensores |

La explicación de cada uno sale en la ficha del puerto. El aviso se cierra solo cuando el puerto deja de estar
expuesto (ya pide contraseña) o se cierra; si después vuelve a estarlo, sale otro. Si en el puerto aparece algo con
otro riesgo, el aviso de antes se cierra y sale uno nuevo. Revisar el aviso no hace que vuelva a salir: si sigue
expuesto, el puerto se queda en [Servicios expuestos](#servicios-expuestos).

Lo que habla HTTP o TLS en un puerto que no es de los de siempre (un 31337 con una web dentro) también se lee después:
su certificado va a Certificados y la web a [Apps encontradas](apps-encontradas.md). Y al revés: un puerto de los que
suelen ser una web, pero en el que contesta otra cosa (un SSH en el 8080), no se pide como web. Tampoco los de Windows
que hablan HTTP sin ser una página, aunque se identifiquen: WSD (5357 y 5358) y WinRM (5985, 5986 y 47001); ver [Lo de
Windows que no es una web](apps-encontradas.md#lo-de-windows-que-no-es-una-web).

### Servicios expuestos

**Descubrimiento → Servicios expuestos** es la lista de los puertos abiertos con un riesgo (los que tienen o tuvieron
un aviso S), los peores primero: el riesgo, la IP y su máquina, el servicio y lo que contesta. Se filtra por riesgo,
estado, segmento, puerto, IP, máquina y aplicación, y se exporta (CSV o Excel) con las mismas columnas que la lista de
puertos. La ve quien puede ver los puertos abiertos. Un puerto que se cierra sale de la lista; uno que deja de estar
expuesto, también.

### El escaneo amplio

El escaneo de puertos solo busca los de la lista. El **escaneo amplio** busca todos (del 1 al 65535, o los que digas)
para encontrar lo que se ha publicado en un puerto raro. Está apagado: se enciende en Ajustes → Escaneo de puertos →
«Escaneo amplio» (Cada día, Cada semana o Cada 30 días). Va aparte del de puertos y a su ritmo: «Ritmo del escaneo
amplio», en conexiones por segundo, 300 si no dices otro (de 10 a 5000). «Puertos del escaneo amplio» vacío es
1-65535; o una lista con rangos, como `1-49151`.

Lo que encuentra es como lo que encuentra el de puertos: entra Nuevo con su aviso P, se pregunta qué es (y, si
habla TLS o HTTP, se lee) y a partir de ahí el de puertos lo vigila en cada pasada (prueba siempre los que tiene
abiertos cada IP). No lee los nombres DNS: eso lo hace el de puertos.

**No recorre los segmentos de una [sonda](sondas.md)**, y la sonda tampoco lo hace: en ellos solo se buscan los
puertos de la lista y los que ya se conocen abiertos (por ejemplo, los de un escaneo importado). Ver
[Limitaciones](../tecnica/09-limitaciones.md).

Cuánto tarda: todas las IPs × todos los puertos ÷ el ritmo. Con el ritmo de 300 por segundo:

| IPs | 1-65535 | 1-49151 |
|---|---|---|
| 1 | unos 4 minutos | unos 3 minutos |
| 50 | unas 3 horas | unas 2 horas y cuarto |
| 200 | unas 12 horas | unas 9 horas |
| 1000 | unos 2 días y medio | casi 2 días |

Al empezar, la primera línea de `manage.py puertos --amplio` dice cuánto va a tardar, y cada 10.000 conexiones,
cuántas lleva. Con más ritmo tarda menos, pero carga más la red y los cortafuegos (algunos cortan a quien abre tantas
conexiones). Si se para a medias (se reinicia el servidor), no empieza otra vez hasta que vuelva a tocar: la fecha
se apunta al empezar. Si un puerto se abrió mientras tanto y el de puertos lo vio, el amplio no lo cierra.

En el cortafuegos del servidor: el escaneo amplio usa todos los puertos TCP de destino. Si en el bastionado
limitaste los puertos que puede escanear (`PUERTOS_ESCANEO` de `bastionado.conf`), tienen que incluir los del escaneo amplio (ver
[Bastionado](../bastionado.md)).

### El nombre DNS

Con los puertos, el escaneo lee el **nombre DNS** de cada una de esas IPs por DNS inverso (no en cada pasada del
escáner: el DNS no cambia tan a menudo). Pregunta pocas a la vez y no espera más de 2 segundos por cada una.

- Si el DNS da otro nombre, sustituye al que tenía la IP, también al que escribió una persona: es un dato del
  descubrimiento. Queda en el historial de la IP, firmado «Escáner», con el nombre de antes («DNS inverso: antes
  ...»). Solo mayúsculas distintas no cuentan como otro nombre.
- Si no da ninguno (o no contesta), se deja el que hubiera: un fallo pasajero del DNS no borra nombres.

La línea del resultado de `manage.py puertos` dice cuántos nombres DNS ha cambiado.

### ¿Responde? de los despliegues

Cada despliegue de una aplicación con puerto dice si responde, según lo que ha visto el escáner de puertos (solo TCP)
en las IPs de su máquina:

| ¿Responde? | Cuándo |
|---|---|
| **Sí** | El escáner ve ese puerto abierto (Nuevo o Confirmado) en alguna IP de la máquina |
| **No** | El escáner ya ha visto algún puerto en esa máquina, el del despliegue es de los que busca y no lo ve abierto (o lo vio y se cerró) |
| **Sin datos** | Lo demás: el despliegue no tiene puerto, la máquina no tiene IPs, el escáner nunca ha visto ningún puerto en ella o el puerto no es de los que busca |

Sale en la lista de despliegues (con su filtro), en la tarjeta «Dónde está desplegada» de la aplicación y en la de
aplicaciones de la máquina. Solo con «No» la ficha de la aplicación avisa: «srv-web01:443 no responde». Un puerto que
el escáner no busca nunca da «No»: así no salen falsas alarmas.

### Los certificados de los puertos HTTPS

Al acabar, el escaneo de puertos lee el **certificado** de los puertos TLS que acaba de ver abiertos en esas mismas
IPs (las registradas de los segmentos con «Escanear», nunca las de máquinas excluidas del descubrimiento):

- los de un servicio TLS (https, https-alt, proxmox, winrm-https) o con uno de estos números: 443, 4443, 7443, 8006,
  8443, 9443 y 10443;
- los que «Habla TLS» (ver [Qué hay en cada puerto](#qué-hay-en-cada-puerto)), en cualquier número;
- además, el puerto de los despliegues de la máquina que responden «Sí» (ver arriba): un 8080 con TLS también se lee.

Solo se lee el certificado del saludo TLS, sin comprobar su cadena, y no se envía nada más. Se usan los mismos puertos
TCP que ya abren el escaneo de puertos y ¿Responde?, así que no hace falta otra regla en el cortafuegos. Si el equipo
solo saluda con el TLS de antes (TLS 1.0, una clave DH pequeña...), se prueba una vez más con un saludo que acepta lo
de antes: así también se lee el certificado de un equipo de hace años (lo mismo hacen las webs y la identificación del
puerto, que lo dice con «cifrado débil»: ver [Cifrado débil](apps-encontradas.md#cifrado-débil)).

Primero se pide sin nombre, como quien abre `https://IP`, y después con cada nombre que se conoce de ese puerto: un
servidor con varias webs en la misma IP enseña el certificado de cada una solo a quien la pide por su nombre (en el
saludo TLS: es lo que se llama SNI). Los nombres son los mismos con los que se piden las webs (ver [Varias webs en la
misma IP](apps-encontradas.md#varias-webs-en-la-misma-ip)): los del inventario, los del certificado que acaba de
enseñar y los de las webs que ya se han encontrado por su nombre en ese puerto. Siempre a la misma IP: el nombre no se
busca en el DNS. Con los mismos topes que las webs: unos 10 nombres por puerto (los de las aplicaciones desplegadas en
ese puerto primero, y los demás por turnos de un escaneo a otro), 30 por IP y 1000 en cada escaneo. Un certificado mal
hecho (que no se puede leer entero) no para el paso: se apunta lo que se entiende de él. Sus textos se guardan sin
caracteres de control ni invisibles (un nombre con un carácter nulo no se puede guardar tal cual), y uno que aun así
no se puede apuntar sale con «!!» y el paso sigue con los demás. El mismo certificado leído con varios nombres (o en
varios puertos) se apunta una vez.

Qué hace con cada uno, en Certificados:

| Lo que lee | Qué hace |
|---|---|
| **Uno nuevo** | Lo da de alta con Origen **Escáner**, de tipo Servidor, instalado en la máquina de la IP: el nombre (CN, o el primero de sus otros nombres), los otros nombres (SAN), el emisor, las fechas, el nº de serie y la huella SHA-256 |
| **Uno que ya está** (por su huella) | Solo añade la máquina a «Instalado en». El mismo certificado en dos máquinas es uno solo, con las dos |
| **Uno escrito a mano sin huella**, con el mismo CN, caducidad y nº de serie | Le pone la huella y la máquina, y nada más: sigue A mano |
| **Una renovación** | Si esa máquina tiene uno de origen Escáner, no retirado, con el mismo CN y que caduca antes, el nuevo lo sustituye (Sustituye a) y el anterior pasa a Retirado. Uno escrito a mano no se retira nunca solo: hazlo tú al ver el nuevo |
| **Uno autofirmado** (el de muchos switches, iDRAC o impresoras) | No se apunta, solo se cuenta: llenaría la lista y las pendientes de Inicio de avisos de caducidad de equipos |
| **Uno en una IP sin máquina** (en Revisar) | No se apunta: primero hay que saber qué equipo es |

Lo que da de alta o cambia queda en su historial firmado «Escáner», con «Leído en https://IP:puerto» (y el nombre
detrás, entre paréntesis, si se leyó con uno). La línea «Certificados: …» del resultado de `manage.py puertos` dice
cuántos puertos TLS ha mirado, cuántos certificados ha leído, cuántos son nuevos, renovados o autofirmados, cuántas
lecturas ha hecho con un nombre y, si los hay, cuántos nombres se han quedado sin probar por los topes; uno que no se
puede apuntar (por ejemplo, porque ya hay otro con el mismo CN, caducidad y nº de serie pero con otra huella) sale
debajo con «!!» y el escaneo sigue con los demás. Uno mal hecho (una extensión repetida, un tipo de nombre que no se
conoce) se apunta sin sus otros nombres, y uno que no se entiende en absoluto se deja: ninguno para la lectura de los
demás. Uno que «no caduca» (el 31/12/9999, como el de algunos equipos) se lee con esa caducidad, y los caracteres de
control de sus nombres se quitan.

### Las webs de los puertos abiertos

Después de los certificados, el escaneo de puertos pide la página de inicio («/») de los puertos web que acaba de ver
abiertos en esas mismas IPs: los de un servicio web (http, https y los demás que se abren con el navegador), unos
números que suelen ser una web (81 a 85, 8082, 10443...) y cualquiera que «Habla HTTP» (ver [Qué hay en cada
puerto](#qué-hay-en-cada-puerto)); no los que suelen ser una web pero en los que contesta otra cosa, ni el 5357, el
5358, el 5985, el 5986 y el 47001 (WSD y WinRM, de Windows: hablan HTTP sin ser una página). Por HTTPS en los
puertos TLS y por HTTP en los demás, con un
GET y nada más: sin cookies, usuarios ni contraseñas, sin proxy, 5 segundos por paso y 256 KB de la página como mucho.
Solo sigue las redirecciones a la misma IP y a uno de los puertos web que acaba de ver abiertos en ella; la que va a
otra máquina o a otro puerto se apunta y no se sigue. Una web leída bien no se vuelve a pedir hasta pasadas 20 horas
(una que falló, 2 horas). Además de a la IP, pide cada puerto con los nombres que conoce de él (solo los que el
inventario pone en esa máquina y los de su certificado; de muchos, unos pocos en cada escaneo, por turnos), por si el
servidor tiene varias webs en la misma IP: siempre a la misma IP, con el nombre solo en la petición (ver [Varias webs
en la misma IP](apps-encontradas.md#varias-webs-en-la-misma-ip)).

Lo que responde cada una (el código HTTP, el título, el servidor, adónde redirige, su certificado) se apunta en
**Descubrimiento → Apps encontradas**, una fila por puerto (y una más por cada nombre que enseña otra web), con qué
es (su categoría y su producto: [Qué es cada una](apps-encontradas.md#qué-es-cada-una)), para darla de alta como
aplicación o descartarla: ver [Apps encontradas](apps-encontradas.md). A la gestión remota de un servidor (un iDRAC, un
iLO) se le pide además, sin entrar, lo que su fabricante publica para quien no ha entrado (la raíz de Redfish y, en un
iLO, su XML), y si su nº de serie es el de una sola máquina, queda asociada a ella (ver [La gestión remota de los
servidores](apps-encontradas.md#la-gestión-remota-de-los-servidores)). Una que solo saluda con el TLS de antes da el
aviso C. Solo se conecta a los
puertos web que el escaneo de puertos acaba de ver abiertos (también al seguir una redirección), así que tampoco hace
falta otra regla en el cortafuegos. Lo que apunta o cambia queda en su historial firmado «Escáner», con «Leída en
http://IP:puerto» (o «Leída en https://nombre (IP 192.0.2.10)»).

La línea «Webs: …» del resultado de `manage.py puertos` dice cuántos puertos web ha visto, cuántos ha leído (los
demás se leyeron hace poco), cuántos responden y cuántas webs son nuevas (las que responden por primera vez); también
cuántas lecturas ha hecho por un nombre (y cuántas no se apuntan porque enseñan lo mismo que la de la IP) y, si los
hay, cuántos nombres se han quedado sin probar por los topes y cuántas de las de antes se han clasificado con lo
guardado. Los nombres de los certificados que no valen se cuentan
en el log, con unos ejemplos. Si una no se puede apuntar, sale debajo con «!!»; si la lectura entera falla, lo dice
con «!!» (y va al log con su detalle), y el escaneo de puertos ya está guardado.

## Probarlo a mano

En el servidor, en `/srv/inventario`:

```
sudo docker compose exec descubrimiento python manage.py escaner --simular --detalle
sudo docker compose exec descubrimiento python manage.py puertos --ya
```

- `escaner --simular` barre y calcula, pero no guarda nada; `--detalle` añade el informe de cada segmento.
- `puertos --ya` escanea los puertos ahora, aunque no toque (y, detrás, pregunta qué hay en cada uno y lee sus
  certificados y sus webs).
- `puertos --amplio --ya` hace ahora el [escaneo amplio](#el-escaneo-amplio), aunque esté apagado o no toque: tarda
  (ver su tabla).
