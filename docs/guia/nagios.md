# Exportar a Nagios

Un .zip con la configuración de Nagios Core 4 (vale también para Naemon) hecha con lo que ya sabe el inventario: las
máquinas en uso con su IP principal, las webs de las aplicaciones, los puertos abiertos, los certificados y SNMP, con
sus grupos y sus padres. Al exportar no se prueba nada en la red: solo se lee el inventario. Por eso lo que sale es
tan bueno como lo que hay en él: una máquina sin IP principal o un puerto que el escáner no ha visto no se vigilan.

## Dónde está

En **Administración → Ajustes**, la tarjeta **Nagios** lleva a **Exportar a Nagios**. La página cuenta qué se vigila y
qué no va, y tiene un solo campo:

- **Servidor de Nagios** (opcional): la máquina donde está Nagios, si está en el inventario. El desplegable lleva los
  servidores que no están retirados. Con ella se sabe por dónde llega Nagios a cada switch, router y cortafuegos (ver
  [Los padres](#los-padres)). Se guarda al descargar: la próxima vez ya sale puesto (y se puede cambiar). Si se
  sobrescribe el inventario con un Excel, se vacía: esa máquina ya no está.

El botón **Elegir qué va a Nagios** abre la ventana donde se quitan máquinas, puertos, comprobaciones, webs y
certificados (ver [Elegir qué va a Nagios](#elegir-qué-va-a-nagios)).

**Descargar la configuración de Nagios** da `nagios_AAAAMMDD-HHMM.zip` (con el día y la hora), con una carpeta
`inventario`: seis ficheros `.cfg` y un `LEEME.txt` que dice cómo instalarlo, qué claves poner en `resource.cfg` y lo
que se ha quedado fuera.

| Fichero | Qué lleva |
|---|---|
| `00-plantillas.cfg` | Las plantillas, el periodo (`inv-24x7`) y el grupo de contactos (`inv-avisos`) |
| `01-comandos.cfg` | Las órdenes de comprobación |
| `02-grupos-de-equipos.cfg` | Los grupos de equipos (hostgroups) |
| `03-equipos.cfg` | Los equipos (hosts): las máquinas y las webs |
| `04-servicios.cfg` | Lo que se comprueba de cada equipo y de cada web |
| `05-grupos-de-servicios.cfg` | Los grupos de servicios (servicegroups) |

Todo lo que define empieza por `inv-`, para no chocar con lo que ya haya en el servidor de Nagios. Los `.cfg` no
llevan fecha (el LEEME.txt, sí) y salen siempre en el mismo orden: dos exportaciones se comparan con
`diff -r -x LEEME.txt`. Cada equipo lleva el enlace a su ficha del inventario (en `notes_url`).

Los nombres de los equipos (`host_name`) salen del nombre de la máquina, sin tildes, en minúsculas y con guiones. Si
dos máquinas que no están retiradas se quedan con el mismo («SRV Copias» y «srv-copias»), las dos llevan detrás su
número en el inventario (`inv-srv-copias-12` y `inv-srv-copias-15`): así un nombre nunca pasa de una máquina a otra
(Nagios guarda por el nombre el estado, los comentarios y las paradas programadas). Una máquina cuyo nombre no lleva
ninguna letra ni cifra que valga sale con su IP (`inv-198.51.100.6`).

Los textos que salen del inventario (el nombre que se ve, el alias, las notas y los alias de los grupos) solo llevan
letras, cifras, espacios y «. , : / @ + = _ - · « » º ª»; lo demás va como un espacio. Las URL de `notes_url` y
`action_url` llevan con «%» delante todo lo que la shell interpreta. Así nada de lo que se escriba en el inventario
puede lanzar una orden en el servidor de Nagios. Aun así, si usas `$HOSTALIAS$`, `$HOSTNOTES$` o las URL en tus propias
órdenes, ponlas entre comillas dobles: los espacios separan palabras.

El .zip lleva el mapa de toda la red (equipos, IPs, puertos y webs): guárdalo solo donde lo vea quien administra
Nagios. Las claves de SNMP no van en él (ver [Las claves de SNMP](#las-claves-de-snmp)). Cada descarga queda
apuntada (ver [Quién puede](#quién-puede)).

## Qué se vigila de cada cosa

| Del inventario | En Nagios | Cómo |
|---|---|---|
| Cada máquina activa o apagada con IP principal | Un equipo `inv-<nombre>` con su IP principal, en los grupos de su clase, su sede, su sistema operativo, su criticidad y su VRF | Un ping cada 5 minutos; caída tras 3 fallos seguidos. La que el escáner no ha visto por ping (solo por ARP o por sus puertos TCP), con uno de sus puertos abiertos, si se sabe alguno (el 22, 443, 80, 3389, 445 o 9100, por ese orden, o el más bajo). Avisa de caída y de recuperada, no de inalcanzable (ver [Los padres](#los-padres)) |
| Los PCs, portátiles, tablets, móviles y teléfonos IP | Igual, con la plantilla de los puestos | Cada 15 minutos y sin avisos. Sin los puertos que ve el escáner: abren y cierran puertos sin parar |
| Una IP principal dinámica (DHCP) | El equipo va con el nombre DNS de la IP o el de la máquina, si es un nombre completo (`pc-ejemplo-01.example.org`) | Sin nombre, con la IP, que puede cambiar: el LEEME.txt lo dice en «Revisa» |
| La URL de cada aplicación que no está retirada | Una web `inv-web-<nombre>` por cada nombre de las URL (en el grupo inv-webs) y un servicio por URL | Que conteste: bien con 2xx y 3xx, aviso con 4xx y crítico con 5xx o si no contesta. Si la URL lleva usuario (la web pide entrar), bien también con 401 y crítico con cualquier otra respuesta. Si es https, también cuándo caduca su certificado. Las de aplicaciones que no están en producción, sin avisos |
| Los puertos abiertos que ha visto el escáner (Nuevo o Confirmado) y los puertos de los despliegues | Un servicio por puerto: «SSH 22», «NTP 123/udp», o «SSH 22 en 198.51.100.11» si no es la IP principal | Con el plugin de su protocolo (la tabla de abajo) o que acepte conexiones, cada 5 minutos y crítico tras 3 fallos seguidos; los que llevan TLS, con el nombre de la máquina (SNI) si se sabe: el de su certificado o su nombre DNS. Los de los despliegues, por TCP: los que suelen ir por UDP (RADIUS, syslog, IPsec...), solo si el escáner los ve abiertos por TCP, y el 123, con `check_ntp_time`. Los que solo son de aplicaciones que no están en producción, sin avisos |
| Los certificados de servidor que no están retirados | Un servicio «Certificado» | Cuándo caduca: aviso a 30 días y crítico a 15 (20 y 10 si se renueva solo), cada 12 horas, con `check_tcp` (solo la conexión TLS: vale en cualquier puerto). En cada máquina donde está instalado, aunque también lo mire la URL de una aplicación (en el 443 o en el primer puerto con TLS que tiene abierto) o, si no está en ninguna, en la máquina que lleva su nombre o en una web con su nombre |
| El perfil de acceso SNMP de una máquina (v2c o v3) | Un servicio «SNMP» | Que responda, cada 10 minutos, y aviso si el equipo o su agente SNMP se ha reiniciado en la última hora (en un servidor, también al reiniciar snmpd) |

Los avisos van al grupo de contactos inv-avisos. De cada URL solo se usa lo que va antes de «?»: el usuario y la
contraseña que lleve no salen nunca del inventario.

Los puertos más comunes y su comprobación (la lista entera, en el LEEME.txt):

| Puerto | Comprobación |
|---|---|
| 21 (FTP) | `check_ftp` |
| 22 (SSH) | `check_ssh` |
| 25 y 587 (SMTP) | `check_smtp` |
| 53 (DNS, por TCP o por UDP) | `check_dns`, que le pregunta por su propio nombre, si se sabe; si no, `check_tcp` si está abierto por TCP |
| 80 (HTTP) | `check_http` (que conteste por HTTP: vale cualquier respuesta; lo que responde cada web lo miran sus URL) |
| 443 (HTTPS) | `check_http` con TLS (igual, con TLS) |
| 110 y 995 (POP3 y POP3S) | `check_pop`; el 995, con TLS |
| 143 y 993 (IMAP e IMAPS) | `check_imap`; el 993, con TLS |
| 389 y 3268 (LDAP) | `check_ldap` |
| 123/udp (NTP) | `check_ntp_time` (aviso con 0,5 s de diferencia y crítico con 1 s) |
| 465, 636 y 3269 (LDAPS), 2376, 4443, 5061, 5671 (AMQPS), 5986, 6443, 7443, 8006, 8443, 8883 (MQTT con TLS), 9443, 10250 (kubelet) y 10443 | `check_tcp` con TLS |
| Los demás, también el 8080, el 8000 y otros que suelen ser webs | `check_tcp`: que acepte conexiones |

## Los grupos

Solo van los que tienen algún equipo o algún servicio: uno que se queda sin nada desaparece en la exportación
siguiente, así que lo que pongas en tus propios ficheros no debe contar con ellos. Los nombres, sin tildes, en
minúsculas y con guiones: la sede «Oficina norte» es `inv-sede-oficina-norte`.

**Grupos de equipos (hostgroups).** Uno por clase de equipo. La clase sale del icono de la categoría de la máquina
(ver [Categorías y menú](categorias-y-menu.md)) o, si es otro, del tipo de la categoría:

| Grupo | Qué equipos |
|---|---|
| inv-switches | Switches |
| inv-routers | Routers |
| inv-cortafuegos | Cortafuegos (la categoría Firewall) |
| inv-vpn | VPN |
| inv-waf | WAF (cortafuegos de aplicaciones web) |
| inv-otros-de-red | Otros equipos de red |
| inv-puntos-de-acceso | Puntos de acceso wifi |
| inv-servidores | Servidores |
| inv-hipervisores | Hipervisores, y los servidores físicos con clúster o con máquinas virtuales |
| inv-almacenamiento | Almacenamiento (NAS) |
| inv-impresoras | Impresoras |
| inv-sai | SAI |
| inv-camaras | Cámaras IP |
| inv-telefonos | Teléfonos IP |
| inv-otros-dispositivos | Otros dispositivos |
| inv-puestos | Puestos de usuario: Sobremesa, Portátil, Tablet, VDI, SharedPC, Surface y Móvil |
| inv-sin-categoria | Las máquinas sin categoría |

Y además:

- **inv-equipos-de-red**: junta los grupos de los equipos de red (switches, routers, cortafuegos, VPN, WAF, otros de
  red y puntos de acceso).
- **inv-sede-** y la sede (su código o, si no tiene o no lleva ninguna letra ni cifra, su nombre): `inv-sede-cen`.
- **inv-so-** y la familia del sistema operativo: `inv-so-linux`, `inv-so-windows`...
- **inv-criticidad-** y la criticidad: `inv-criticidad-alta`.
- **inv-vrf-** y la VRF de la IP principal, si la tiene.
- **inv-virtuales**: las máquinas virtuales.
- **inv-webs**: las webs de las aplicaciones y de los certificados.

**Grupos de servicios (servicegroups):**

- **inv-puertos**: los puertos abiertos y los de los despliegues.
- **inv-urls**: las URL de las aplicaciones.
- **inv-certificados**: la caducidad de los certificados.
- **inv-snmp**: SNMP.
- **inv-app-** y la aplicación: todo lo suyo (sus URL, su certificado y los puertos de sus despliegues).

## Lo que no va

- Las máquinas retiradas (no cuentan para nada), las averiadas y las marcadas como «Excluir del descubrimiento» (ver
  [El escáner](escaner.md#excluir-del-descubrimiento)).
- Las máquinas sin IP principal: las que tienen IPs, pero ninguna principal, salen con su nombre en el LEEME.txt
  (ponle una en su ficha); de las que no tienen ninguna IP, solo cuántas son.
- Las aplicaciones retiradas y, de cada URL, el usuario, la contraseña y lo que va detrás de «?» o de «#». Las URL
  que no son http ni https (`ftp://...`) y las de una IPv6 con zona (`https://[fe80::1%eth0]/`), tampoco.
- Los periféricos.
- Los puertos cerrados y los UDP que no son DNS ni NTP (SNMP tiene su propio servicio). De los despliegues, los
  puertos que suelen ir por UDP mientras el escáner no los vea abiertos por TCP.
- Los certificados retirados, los de cliente, los de firma y los demás que no sirve ningún equipo; los comodines sin
  un nombre que comprobar, y los que no llevan ningún nombre de máquina ni IP que valga.
- Las claves: SNMP usa macros que pones tú ([abajo](#las-claves-de-snmp)).
- Los contactos: los avisos van al grupo inv-avisos y tú pones en él a quien tenga que recibirlos.
- Lo que se ha quitado en [Elegir qué va a Nagios](#elegir-qué-va-a-nagios).

El LEEME.txt dice qué se ha quedado fuera de cada cosa («Lo que no va») y lo que conviene mirar en el inventario
(«Revisa»): las máquinas que el escáner da por apagadas, las IPs dinámicas sin nombre, la misma IP en dos VRF, las IPs
principales «Candidata a liberar» o «Conflicto de IP», las que solo responden a puertos TCP que no se conocen, los
servidores DNS sin un nombre que preguntarles (su 53 va solo por UDP), las que fallaron en la última lectura SNMP,
las que van sin SNMP porque su IP principal ha cambiado sin que lo confirme la administración (como la lectura del
inventario, Nagios no les manda las claves hasta que se confirma: ver [Quién decide adónde van las
claves](snmp.md#quién-decide-adónde-van-las-claves)) y los padres quitados para no hacer un ciclo.

## Elegir qué va a Nagios

Por defecto va todo lo que puede ir. En **Exportar a Nagios → Elegir qué va a Nagios** se quita lo que no quieras
vigilar. Lo que quitas se guarda y vale para todas las descargas, hasta que lo vuelvas a poner. Solo se guarda lo
quitado: lo nuevo (una máquina, un puerto, una aplicación o un certificado que aparecen después) va solo. Arriba,
**La próxima descarga** dice cuánto va y cuánto no de cada cosa, con las mismas cuentas que el LEEME.txt: lo que se
ha quitado y no iría de todas formas (un puerto de una máquina quitada, una URL `ftp://`) no cuenta.

La ventana tiene tres pestañas. En cada una, marca o desmarca y pulsa **Guardar**; lo que no se guarda se pierde al
cambiar de página o de pestaña.

- **Equipos**: las máquinas que no están retiradas, de 50 en 50, con filtros (Buscar, también por IP o MAC; A Nagios:
  las que van, las quitadas o las que no pueden ir; Tipo; Categoría; Sede; Criticidad y Estado). Cada una con su
  casilla y su enlace **Puertos**, que dice cuántos puertos irían a Nagios y cuántos se han quitado. Las que no pueden
  ir (averiadas, marcadas como «Excluir del descubrimiento» o sin IP principal) salen en gris con el porqué: para que
  vayan, cambia eso en su ficha.
  **Quitar todas las de este filtro** y **Poner todas las de este filtro** valen para todas las que se ven con los
  filtros, en todas sus páginas (también con miles), después de una confirmación que dice cuántas son.
- **Puertos** (el enlace de cada máquina): una página con los puertos de esa máquina que irían a Nagios (los que ha
  visto el escáner y los de sus despliegues), de 200 en 200, cada uno con su casilla y su **Guardar**. El DNS (53) es
  un solo puerto, por TCP y por UDP, como en Nagios. Abajo salen los quitados que el escáner ya no ve, para poder
  volver a ponerlos. **Volver a Equipos** vuelve a la misma página, con los mismos filtros.
- **Comprobaciones**: los puertos abiertos (también los de los despliegues), SNMP, la caducidad de los certificados y
  las URL de las aplicaciones, cada una de una vez. La del propio equipo (el ping, o un puerto TCP) va siempre: Nagios
  no tiene un equipo sin ella. Para no vigilar un equipo, quita la máquina.
- **Webs y certificados**: la URL de cada aplicación que no está retirada y cada certificado de servidor que no está
  retirado, uno a uno, con una búsqueda. Las URL que no son http ni https salen en gris y sin casilla: no van nunca.

Qué pasa con lo quitado:

- Una **máquina** quitada no va, con ninguno de sus servicios (puertos, SNMP, certificados). Sus certificados (los
  instalados en ella y los que llevan su nombre o su IP) tampoco van como una web aparte; uno que también está
  instalado en una máquina que va, sí, en ella. Lo que colgaba de ella en Nagios cuelga del siguiente equipo que va (o
  de ninguno); sus webs van sin padre. Los nombres de las demás no cambian: el número que llevan detrás las que se
  llaman igual cuenta todas las máquinas que no están retiradas, vayan o no.
- Si quitas el **servidor de Nagios**, no va como equipo, pero los padres de los demás se siguen calculando desde él.
- Un **puerto** quitado no va. Se guarda por la máquina, el protocolo y el número: si el escáner deja de verlo y lo
  vuelve a ver, sigue quitado. El DNS se quita entero (por TCP y por UDP).
- Una **URL** quitada no va, ni la caducidad de su certificado en esa URL. Si el certificado está en el inventario, se
  sigue mirando como los demás certificados.
- Un **certificado** quitado no va: ni su caducidad en las máquinas donde está ni en las URL que cubre.
- Una web que se queda sin nada que comprobar no va. Un grupo que se queda sin nada, tampoco.

El LEEME.txt cuenta en «Lo que no va» cuánto se ha quitado de cada cosa (solo cuántos, sin nombres) y qué
comprobaciones no van. Lo quitado se borra solo si se borra la máquina, la aplicación o el certificado; no va en el
Excel global y, al sobrescribir el inventario con uno, se vacía con él (también el servidor de Nagios guardado; las
comprobaciones quitadas se quedan, porque van en los Ajustes). Cada cambio queda en el historial y en el registro de
la aplicación (ver [Quién puede](#quién-puede)).

## Los padres

En Nagios, el padre de un equipo es el equipo por el que se llega a él. Si se cae un switch, lo que cuelga de él sale
como inalcanzable (UNREACHABLE) y no como caído: Nagios avisa del switch, no de todo lo que hay detrás (los equipos no
avisan de inalcanzable).

Salen de lo que ya sabe el inventario:

- **Los enlaces** entre equipos (Conexiones → Enlaces: escritos a mano, con la plantilla o leídos por LLDP/CDP).
- **Dónde ve cada MAC un switch**: la tabla de MACs que lee el SNMP, en un puerto que no es un enlace con otro equipo
  de red. La tabla ARP no cuenta: da el puerto de un router, no el switch.
- **El anfitrión** de cada máquina virtual.

Una máquina cuelga del equipo de red con el que tiene un enlace o, si no tiene, del switch que ve su MAC; una
virtual, de su anfitrión. Los equipos de red (switches, routers, cortafuegos...) cuelgan del que los conecta con el
servidor de Nagios, y por eso importa elegirlo al exportar. Dos puntos de acceso con un enlace entre ellos (un
radioenlace entre dos edificios o una red mallada) cuentan como equipos de red: el tráfico pasa por ellos.

- **Con el servidor de Nagios**: desde él hacia fuera. Los equipos de red que tiene al lado van sin padres, y cada uno
  de los demás cuelga del que lo conecta con él (de todos, si hay varios caminos igual de cortos). Uno sin un camino
  conocido hasta el servidor va sin padres (el LEEME.txt dice cuántos) o, si es virtual, cuelga de su anfitrión.
- **Sin él**, o si el inventario no sabe a qué switch está conectado: los equipos de red van sin padres (los
  virtuales, de su anfitrión), porque no se sabe por qué lado les llega el tráfico; lo demás, con los suyos. El
  LEEME.txt lo dice.

Nunca hay un padre que no se haya exportado (si uno no va, cuelga del padre de ese) ni un ciclo: si los datos lo
hicieran (dos virtuales anfitrionas la una de la otra), se quita el padre que lo cierra y el LEEME.txt lo dice. Una web
cuelga de la máquina que tiene su IP o su nombre, si es una sola.

## Las claves de SNMP

Las comunidades, los usuarios de SNMP v3 y sus claves no van en el .zip: el inventario ni los lee al exportar. Cada
orden SNMP usa macros de Nagios (`$USER201$`, `$USER202$`...) que pones tú en `/etc/nagios4/resource.cfg`, y el
LEEME.txt dice qué va en cada una:

```
  $USER201$  la comunidad del perfil «Perfil de ejemplo v2c» (SNMP v2c)
  $USER204$  el usuario del perfil «Perfil de ejemplo v3» (SNMP v3)
  $USER205$  la clave de autenticación del perfil «Perfil de ejemplo v3» (SNMP v3, SHA-256)
  $USER206$  la clave de cifrado del perfil «Perfil de ejemplo v3» (SNMP v3, AES-256-C)
```

- En `resource.cfg`, una línea por macro (`$USER201$=…`), con lo que se puso en ese perfil de acceso (ver
  [SNMP](snmp.md#perfiles-de-acceso)): sin comillas simples ni saltos de línea.
- Que solo lo lea Nagios:
  `sudo chown root:nagios /etc/nagios4/resource.cfg && sudo chmod 640 /etc/nagios4/resource.cfg`. Con Naemon:
  `sudo chown root:naemon /etc/naemon/resource.cfg && sudo chmod 640 /etc/naemon/resource.cfg`. En otras
  instalaciones, de root y del grupo con el que corre Nagios, con 640.
- Mientras se hace una comprobación SNMP, las claves van en la línea de órdenes de `check_snmp`: cualquier usuario del
  servidor de Nagios puede verlas con `ps`. Mejor un servidor de Nagios sin otros usuarios, o `/proc` montado con
  `hidepid=invisible`.
- Cada perfil SNMP tiene tres números seguidos, que recibe al guardarse y no cambian aunque se borren o cambien otros
  perfiles. Si se borra uno (o deja de ser SNMP), los suyos quedan libres y, cuando ya no quedan otros, los puede
  recibir un perfil SNMP nuevo. Un número puede seguir igual y cambiar lo que va en él (un perfil que pasa de v2c a
  v3). En cada actualización, mira si ha cambiado la lista (sale en la cabecera de `01-comandos.cfg`) y, si es así,
  cambia `resource.cfg` antes de recargar Nagios.
- AES-192 y AES-256 van con la variante «-C» de net-snmp, la misma con la que lee el inventario: si el inventario lee
  el equipo, Nagios también.
- No se pueden usar (el LEEME.txt dice cuáles): los perfiles con cifrado 3DES, que `check_snmp` no admite; los que
  tienen cifrado sin autenticación; y los que pasan de 18 perfiles SNMP. Cuentan todos los perfiles SNMP, también los
  que no usa ninguna máquina: borra los que no uses y vuelve a guardar el que se quedó sin macros para que las
  reciba.

## Instalarlo

En un Debian o un Ubuntu con el paquete `nagios4`:

1. Los plugins y las herramientas de SNMP y de DNS (`check_dns` usa `nslookup`):
   `sudo apt install monitoring-plugins-basic monitoring-plugins-standard snmp bind9-dnsutils`
2. Descomprímelo en `/etc/nagios4/` (crea la carpeta `/etc/nagios4/inventario`, que pueden leer todos):
   `sudo unzip nagios_AAAAMMDD-HHMM.zip -d /etc/nagios4/`
3. Añade la línea `cfg_dir=/etc/nagios4/inventario` a `/etc/nagios4/nagios.cfg`.
4. Pon las claves en `/etc/nagios4/resource.cfg` (ver [Las claves de SNMP](#las-claves-de-snmp)).
5. A cada contacto que tenga que recibir los avisos, ponle el grupo inv-avisos (detrás de una coma si ya tiene grupos):
   `contactgroups inv-avisos`
6. Compruébalo como el usuario de Nagios (así también sale si no puede leer algún fichero): tiene que acabar con
   «Total Warnings: 0» y «Total Errors: 0».
   `sudo -u nagios nagios4 -v /etc/nagios4/nagios.cfg`
7. Recarga Nagios: `sudo systemctl reload nagios4`

Si el navegador le cambió el nombre al .zip al bajarlo («nagios_AAAAMMDD-HHMM (1).zip»), usa el que tenga.

En otras instalaciones, `nagios` en vez de `nagios4` y `/usr/local/nagios/etc` en vez de `/etc/nagios4`. Con Naemon:
descomprímelo en `/etc/naemon/conf.d/` (Naemon lee entera esa carpeta), pon las claves en `/etc/naemon/resource.cfg`,
compruébalo con `sudo -u naemon naemon -v /etc/naemon/naemon.cfg` y recárgalo con `sudo systemctl reload naemon`.
Para actualizarlo, los pasos de [Actualizarlo](#actualizarlo) con `/etc/naemon/conf.d` en vez de `/etc/nagios4`, esa
comprobación y ese `systemctl`.

## Actualizarlo

Cada exportación sustituye la carpeta entera: no cambies sus ficheros a mano ni pongas otros en ella. Lo tuyo, en
tus propios ficheros fuera de esa carpeta (por ejemplo en `/etc/nagios4/conf.d`) y sin contar con los grupos `inv-`
(ver [Los grupos](#los-grupos)).

El nombre de un equipo solo cambia si cambia el de su máquina en el inventario o si aparece otra que se llama igual:
entonces las dos llevan detrás su número («-12»). Un nombre con número es siempre de la misma máquina. Nagios guarda
el estado, los comentarios y las paradas programadas por el nombre: en el diff, mira las líneas `host_name` y
`address`.

Todo en la misma terminal (la carpeta nueva queda en `$d`):

1. Descomprime el .zip nuevo en una carpeta nueva, solo de root:
   `d=$(sudo mktemp -d) && sudo unzip -q nagios_AAAAMMDD-HHMM.zip -d "$d"`
2. Mira qué cambia (el LEEME.txt cambia siempre: lleva la fecha):
   `sudo diff -r -x LEEME.txt /etc/nagios4/inventario "$d/inventario"`
3. Si ha cambiado la lista de las claves (en el diff, la cabecera de `01-comandos.cfg`: un número o lo que va en él),
   o si has cambiado una clave en el inventario, cambia `resource.cfg` antes de seguir: `nagios4 -v` no lo comprueba.
4. Pon la carpeta nueva en lugar de la otra, que se queda en `$d` por si hay que volver a ella, y compruébalo:
   `sudo mv /etc/nagios4/inventario "$d/la-que-funciona" && sudo mv "$d/inventario" /etc/nagios4/` y
   `sudo -u nagios nagios4 -v /etc/nagios4/nagios.cfg`. Si usas `check_curl` (abajo), vuelve a cambiarlo antes de
   comprobarlo.
5. Sin errores, recarga Nagios y borra la otra: `sudo systemctl reload nagios4 && sudo rm -r "$d"`. Con errores,
   vuelve a la que funcionaba (Nagios sigue con ella hasta que lo recargues):
   `sudo rm -r /etc/nagios4/inventario && sudo mv "$d/la-que-funciona" /etc/nagios4/inventario`

## check_http y check_curl

Las webs y los puertos HTTP y HTTPS usan `check_http`, que está en todas las instalaciones de los monitoring-plugins.
`check_curl` es el que lo sustituye y admite las mismas opciones. Para usarlo (y otra vez en cada actualización, en
el paso 4, antes de comprobarlo):

```
sudo sed -i 's|/check_http |/check_curl |' /etc/nagios4/inventario/01-comandos.cfg
```

Los certificados van con `check_tcp`: el cambio no les afecta.

## Quién puede

Quien puede cambiar los Ajustes y ver todo lo que el fichero cuenta de la red: las máquinas, las IPs, los puertos
abiertos, las aplicaciones y sus despliegues, los certificados, los enlaces, las MACs vistas y los perfiles de acceso.
Con los grupos de la instalación, los superusuarios: ni «Solo lectura» ni «Uso diario» (ver [Permisos y
cuentas](permisos-y-cuentas.md)). A quien le falta alguno de esos permisos no le sale la tarjeta.

Cada descarga queda en el registro de la aplicación (`nucleo.auditoria`, en `docker compose logs web`): quién, desde
qué IP, con qué servidor de Nagios y cuántos equipos, webs y servicios lleva. Lo mismo cada vez que se guarda algo en
«Elegir qué va a Nagios»: quién, desde qué IP y cuántos se quitan o se ponen (sin nombres). La ventana pide los
mismos permisos que la descarga.

Los puertos que se vigilan de cada máquina son los que ha visto el escáner (ver [El
escáner](escaner.md#puertos-abiertos)) y los de los despliegues de sus aplicaciones.
