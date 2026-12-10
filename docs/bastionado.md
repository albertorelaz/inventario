# Bastionado del servidor del inventario

Cómo se deja el servidor del inventario (Debian 12 o 13 con Docker) para que solo haga lo que tiene que hacer: qué se
protege y de quién, cada capa, lo que no se puede evitar, la correspondencia con el Esquema Nacional de Seguridad
(RD 311/2022, anexo II), cómo se ha probado (también lo que encontró una auditoría independiente y cómo se ha
arreglado), la lista de comprobación del día que se aplica y el [paso a paso](#paso-a-paso-para-aplicarlo-hoy) con la
vuelta atrás de cada paso.

Todo es genérico: ni este documento ni los scripts llevan IPs ni nombres de ninguna organización. Lo de cada una (la red
de administración, los rangos que escanea, sus servidores DNS, NTP, syslog, la réplica de paquetes...) va en
`/etc/bastionado/bastionado.conf`, que se rellena en el servidor a partir de
[`bastionado.conf.ejemplo`](../docker/servidor/bastionado/bastionado.conf.ejemplo) y no va a git. Las direcciones de los
ejemplos son de documentación (192.0.2.0/24, 198.51.100.0/24 y 203.0.113.0/24): no existen.

## En una página

| Objetivo | Cómo queda |
|---|---|
| **Solo los puertos que hacen falta hacia dentro** | HTTPS 443 y el 80 (que solo redirige a https) desde las redes de los usuarios; SSH solo desde la red de administración (y el servidor de copias, que solo puede leer su carpeta); los de la redirección (8443 y 8444 si no se dicen otros) solo si se usan. Con varias IPs, todo eso solo en la principal. Nada más: ni la base, ni nada que abra un proceso |
| **Sin salida a internet** | El cortafuegos del servidor tira todo lo que sale salvo lo que necesita, que es interno: DNS, NTP, syslog, la réplica de paquetes y, para el escáner, ping, TCP y SNMP a los rangos que escanea. Lo del escáner, los contenedores y los paquetes, **solo para root**: un agente o una cuenta sin root no llega a los equipos escaneados. Lo que se fabrica a mano por debajo del cortafuegos (tramas con NET_RAW) lo para una **guarda en cada tarjeta**. Los DNS internos no tienen que resolver internet para el servidor (si lo hacen, `comprueba_bastionado.sh` da FALLO). Lo mismo en el cortafuegos perimetral. Lo que se intenta y no sale queda apuntado, con el usuario que lo intentó |
| **Si algo se vuelve loco o lo comprometen, que no pueda hacer nada** | Ningún contenedor abre conexiones a internet; el de descubrimiento, que puede fabricar tramas (NET_RAW), solo las saca con la MAC y las IPs del servidor y hacia las redes internas de `bastionado.conf`; la base y el proxy no salen a ningún sitio; el proxy no llega a la base. Ningún contenedor tiene permisos de más (el de descubrimiento, solo NET_RAW). El servidor no guarda ninguna cuenta de administración de otros equipos: SNMP de solo lectura, LDAP de solo lectura (si se usa), ninguna clave SSH hacia otros servidores, sudo siempre con contraseña y nadie en el grupo docker. Si el cortafuegos no carga al arrancar, Docker no arranca (falla cerrado). Lo que pasa se registra fuera (syslog, con un latido cada 15 minutos para saber que sigue llegando) y las copias las recoge otro servidor, que no deja que le cambien las que ya tiene |
| **Se actualiza sin abrir internet** | Paquetes de Debian desde una réplica o un proxy de paquetes interno, cada día y solos (los de seguridad). Imágenes de Docker con `docker save` en el puesto de administración y `docker load` en el servidor (`carga_imagenes.sh`), o desde un registro interno. Si alguna vez hace falta salir, una ventana con hora de cierre (`--ventana`) |

Se aplica con tres órdenes y se puede deshacer:

```
sudo bash aplica_bastionado.sh              # enseña lo que cambiaría, sin cambiar nada
sudo bash aplica_bastionado.sh --aplicar    # lo hace; el cortafuegos, el SSH y quitar la regla NOPASSWD de cloud-init quedan «a prueba» unos minutos
sudo bash aplica_bastionado.sh --confirmar  # desde una sesión SSH NUEVA: se quedan (si no, o si se reinicia antes, vuelven solos)
sudo bash comprueba_bastionado.sh           # lo comprueba todo: OK, AVISO o FALLO
sudo bash deshace_bastionado.sh --aplicar   # todo como estaba antes del primer --aplicar
sudo bash deshace_bastionado.sh --carpeta /var/backups/bastionado/AAAAMMDD-HHMMSS --aplicar   # solo un --aplicar
```

## Qué hay en el servidor y qué necesita

El inventario son siete contenedores ([`compose.yaml`](../docker/servidor/compose.yaml)) y unos pocos ficheros en
`/srv/inventario`:

| Contenedor | Qué es | Red | Usuario y permisos |
|---|---|---|---|
| `proxy` | nginx: HTTPS en el 443, el 80 manda a https | «frontal» | 101 (sin root), sin ningún permiso, sistema de ficheros de solo lectura. **No tiene los secretos del `.env`**: solo el certificado |
| `redireccion` | Dos puertos más (8443 y 8444 si no se dicen otros) que solo mandan al 443; solo con el perfil `redireccion` | «frontal» | Como el proxy |
| `web` | La aplicación (Django con gunicorn) | «frontal» y «datos» | 10001 (sin root), sin ningún permiso, solo lectura |
| `tareas` | La cola de las importaciones (lo grande, «Sobrescribir» y «Fusionar» el Excel entero) y la limpieza diaria; la misma imagen que la web | «datos» | Como la web |
| `db` | PostgreSQL 19; sus datos en el volumen `postgres` | «datos»; publicada solo en 127.0.0.1:5433 | 999 (sin root); con el bastionado, sin ningún permiso y solo lectura salvo sus datos |
| `descubrimiento` | El escáner y la escucha de ARP | **La del servidor** (`network_mode: host`) | root con un solo permiso, NET_RAW (para ARP y ping); solo lectura. **No tiene la clave de cifrado de las credenciales SNMP** |
| `lecturas` | La lectura SNMP periódica de los equipos con perfil de acceso (`lee_snmp` cada «Minutos entre consultas SNMP»), también la de los cortafuegos por su API; la misma imagen que la web, con el descubrimiento | «datos» | Como la web. Tiene la clave de cifrado de las credenciales SNMP y de las claves de API (por eso no va en el descubrimiento) |

Todas las conexiones que necesita, y nada más (es lo que deja pasar el cortafuegos):

| Quién | A dónde | Protocolo y puerto | Para qué |
|---|---|---|---|
| Usuarios | Servidor | TCP 443 y 80 (o los del `.env`) | La web (el 80 solo redirige a https) |
| Administración | Servidor | TCP 22, ping | Administrar (SSH con clave) |
| Servidor de copias | Servidor | TCP 22 | Recoger las copias cifradas (solo lectura, solo su carpeta) |
| Monitorización | Servidor | Ping y lo de `ENTRADA_EXTRA` (por ejemplo TCP 10050) | El agente de monitorización, si lo hay |
| Servidor (descubrimiento) | Rangos que escanea | ARP, ICMP eco, TCP | Ver quién responde y qué puertos tiene abiertos (escaneo de puertos: los de Ajustes) |
| Servidor (descubrimiento), lecturas y web | Switches y routers (`RANGOS_SNMP`) | UDP 161 (`PUERTOS_SNMP`) | SNMP, solo lectura (la tabla de MACs, LLDP/CDP...): la lectura periódica (lecturas); la web, para «Probar» un perfil de acceso; el descubrimiento, `manage.py snmp` a mano |
| Lecturas y web | Cortafuegos que se leen por su API (`RANGOS_API`) | TCP 443 (`PUERTOS_API`) | La API XML de los cortafuegos, solo lectura (`show system info`, `show interface all` y `show arp all`): la lectura periódica (lecturas); la web, para «Probar» un perfil de API y «Obtener la clave de API» ([la guía](guia/cortafuegos.md)) |
| Servidor (descubrimiento) | Rangos que escanea | TCP 443 | Leer certificados de los equipos (cuando se use) |
| Servidor, web y lecturas | DNS internos | UDP/TCP 53 | Nombres por DNS inverso; los equipos que se escriben en «Probar» o que se leen por SNMP por su nombre (sin IP principal) |
| Servidor | NTP internos | UDP 123 | La hora (registros, copias) |
| Servidor | Syslog interno | TCP 514 (o UDP, o 6514 con TLS) | Copia de todos los registros |
| Servidor | Réplica o proxy de paquetes | TCP 80/443 (o 3142) | Actualizaciones de Debian |
| Servidor | Registro interno de imágenes | TCP 443 | Solo si las imágenes no llegan con `docker load` |
| Web | LDAP | TCP 636 | Solo si se entra con el dominio (Ajustes → Dominio) |
| Servidor y web | Relé de correo | TCP 25 | Solo si se usa (hoy la aplicación no manda correo) |

Con varias IPs en el servidor, lo que llega de fuera (usuarios, administración, copias, monitorización) va a la
principal, y el escáner y lecturas salen por la IP que el servidor tiene en cada red
([Un servidor con varias IPs y rutas estáticas](#un-servidor-con-varias-ips-y-rutas-estáticas)).

El `descubrimiento` usa la red del propio servidor, así que lo que puede hacer en la red es lo que puede hacer el
servidor: el cortafuegos de salida del servidor es el suyo. Es root en el servidor (no hay `userns-remap`): las
reglas del escáner valen solo para root, y ningún otro usuario del servidor las aprovecha.

## Modelo de amenazas

### Qué se protege

- **El mapa de la red**: segmentos, IPs, MACs, qué hay en cada puerto de cada switch, puertos abiertos de cada equipo,
  versiones de software, certificados y sus caducidades. Para un atacante es el plano para moverse por la red: es lo
  más valioso del servidor.
- **Datos personales** (RGPD): nombre y apellidos, login, correo, teléfono, cargo y departamento de las personas, y a
  quién está asignado cada equipo y cada licencia.
- **Los secretos del `.env`**: la clave de Django (`INVENTARIO_SECRET_KEY`: con ella se fabrican sesiones), la de la
  base y la que cifra las credenciales SNMP y la contraseña de la cuenta de búsqueda del dominio
  (`INVENTARIO_CLAVE_CIFRADO`). Y la clave privada del certificado HTTPS.
- **Las credenciales SNMP** de los perfiles de acceso: cifradas en la base, solo se escriben, nunca se enseñan. Son de
  solo lectura (ver [Lo que no se puede evitar](#lo-que-no-se-puede-evitar-y-cómo-se-limita)).
- **La posición del escáner**: llega a todos los segmentos que escanea. Es lo que lo hace útil y lo que lo hace
  peligroso si se compromete.
- **Las copias de la base**: cifradas con la clave pública de las copias; la privada no tiene que estar en el servidor.

### De qué

| Amenaza | Qué podría hacer sin bastionado | Qué puede hacer con él |
|---|---|---|
| **Alguien en la red de usuarios** prueba contraseñas o fallos de la web | Llegar a cualquier puerto del servidor (SSH, lo que abra un proceso) | Solo ve 80 y 443. Al entrar, 10 intentos por minuto (nginx), contraseñas con Argon2 y de 10 caracteres o más. SSH ni lo ve |
| **Una cuenta de la aplicación robada** | Lo que permita su grupo | Lo mismo (es control de acceso de la aplicación: grupos «Solo lectura» y «Uso diario»), y queda en el historial de la aplicación con su nombre |
| **El contenedor `proxy` comprometido** (un fallo de nginx) | Salir a internet, llegar a la base, a la red interna | Nada de eso: no sale a ningún sitio, no llega a la base (otra red) y no tiene los secretos del `.env`. Solo ve la web por el 8000 y la clave del certificado |
| **El contenedor `web` comprometido** (un fallo de Django o de una librería) | Leer la base, salir a internet, ir a por otros servidores | Lee la base (es su trabajo) y tiene los secretos del `.env` (también la clave de cifrado: puede descifrar las credenciales SNMP y las claves de API de los perfiles), pero no sale a internet: solo a DNS interno, SNMP a los switches, LDAP, correo y HTTPS a la gestión de los cortafuegos (TCP `PUERTOS_API` de `RANGOS_API`, para «Probar» y «Obtener la clave de API»). Con la clave de API, ese HTTPS vale para **cualquier petición operativa** del cortafuegos, no solo las tres que manda la aplicación: también reiniciarlo o borrar sus sesiones ([la guía](guia/cortafuegos.md#en-el-cortafuegos-una-cuenta-solo-para-esto)). Sin root ni permisos, sistema de ficheros de solo lectura, 2 GB y 256 procesos como mucho. **Ojo**: entra en la base con una cuenta que hoy es superusuario de PostgreSQL, así que podría ejecutar órdenes dentro del contenedor de la base (`COPY ... FROM PROGRAM`, como el usuario 999 y sin salida a ningún sitio) o cambiar su configuración. Queda apuntado fuera (cada conexión y cada cambio de estructura o de configuración, al syslog); quitarle el superusuario es lo primero de [Pendiente](#pendiente) |
| **El contenedor `descubrimiento` comprometido** | Todo lo que puede el servidor en la red | Ver abajo: es el más delicado |
| **El contenedor `lecturas` comprometido** | Leer las credenciales SNMP y las claves de API de los perfiles (tiene la clave de cifrado), usarlas contra otros equipos, salir a internet | Lee la base y descifra las credenciales (es su trabajo; las de SNMP son de solo lectura en los equipos; la clave de API, de una cuenta con solo las peticiones operativas de la API XML, que son todas las operativas: con ella se podría también reiniciar el cortafuegos o borrar sus sesiones, no solo leer). No sale a internet ni a nada más que UDP `PUERTOS_SNMP` de `RANGOS_SNMP`, TCP `PUERTOS_API` de `RANGOS_API` (los cortafuegos) y el DNS interno: ni SSH, ni HTTP, ni LDAP, ni correo. Sin root ni permisos, solo lectura, 512 MB y 128 procesos como mucho. Por eso la clave va aquí y no en el descubrimiento (root, red del servidor, NET_RAW) |
| **Un agente o un proceso del servidor que se vuelve loco** (un agente de monitorización, de copias, de IA, un script) | Salir a internet, borrar sus huellas, usar credenciales que haya en el servidor | Ver abajo |
| **Robo de una copia** | Leer todo el inventario | Va cifrada: sin la clave privada (solo para root, con una copia fuera del servidor) y su contraseña, que no se guarda en él, no se abre |
| **Una imagen o un paquete cambiado** (cadena de suministro) | Meter código | Las imágenes las construye el pipeline (con sus exámenes) y se preparan por su **digest** (la huella del registro que da el pipeline al publicarlas, en `imagenes.sha256`: con él, Docker solo acepta esa imagen exacta); en el servidor, `carga_imagenes.sh` comprueba que son las que se prepararon (por sus capas) y `comprueba_imagen.sh` y `actualizar.sh`, que son las del id de `imagenes.sha256` ([La huella de las imágenes](guia/huella-de-las-imagenes.md)). La huella del fichero (`.sha256`) viaja con él: protege de un fichero roto, no de quien pueda cambiar los dos. Con el repositorio público, el pipeline publica además una atestación de procedencia firmada de cada imagen (`gh attestation verify`; en uno privado GitHub solo las hace con Enterprise Cloud, y el pipeline no la pide); `carga_imagenes.sh` aún no la comprueba ([Pendiente](#pendiente)). Los paquetes de Debian van firmados por Debian, también desde la réplica |
| **Acceso físico o al hipervisor** | Todo | Fuera de este documento (medidas mp.if y del hipervisor). Recomendable: disco cifrado en el hipervisor |

#### El contenedor de descubrimiento

Es el que más puede: corre como root (con un solo permiso, NET_RAW) en la red del propio servidor. Si se compromete:

- **Tiene la cuenta de la base de la web** (el mismo `.env`; hoy superusuario de PostgreSQL), aunque no la clave de
  Django de la web ni la de las credenciales SNMP (`compose.yaml` se las cambia por una al azar y por ninguna).
  Comprometerlo es comprometer los datos de la aplicación.
- **Puede escuchar el tráfico del servidor**, también el de los puentes de Docker: el proxy habla con la web en HTTP
  dentro del servidor, así que vería las contraseñas y las cookies de quien entra en la web. TLS entre el proxy y la web
  está en [Pendiente](#pendiente).
- **Puede fabricar tramas a mano** (AF_PACKET, como hace arp-scan). Esas tramas **no pasan por las cadenas de IP del
  cortafuegos**, ni a la ida ni a la vuelta (la respuesta la recibe antes que la cadena `entrada`). Sin nada más, tendría
  ida y vuelta con cualquier IP, también de internet si el perimetral la deja, con su IP o suplantando otra, y podría
  suplantar por ARP a otros equipos del segmento (la auditoría lo probó). Lo para la **guarda de capa 2** (ver
  [capa 2](#2-cortafuegos-del-servidor-nftables)): por cada tarjeta del servidor solo salen tramas con su MAC y su IP
  (ARP incluido) y hacia las redes de `bastionado.conf`. Además, el perimetral y, en el puerto del switch del servidor,
  inspección de ARP (DAI) o seguridad de puerto.
- **No puede**: abrir conexiones a internet ni a nada que no sea lo de la tabla de arriba (el cortafuegos del
  servidor); sacar tramas hechas a mano con otra MAC u otra IP, o hacia redes que no son las del `.conf` (la guarda de
  capa 2); abrir un puerto que se vea desde fuera (la entrada lo tira todo); cambiar el cortafuegos (no tiene
  NET_ADMIN); cargar módulos, montar discos o ver los procesos del servidor; escribir en su sistema de ficheros; ganar
  privilegios con un programa setuid (no-new-privileges); entrar en otros equipos con credenciales (no hay ninguna de
  administración).

#### Un agente que se vuelve loco

Cualquier proceso del servidor (un agente de monitorización o de copias, un agente de IA, un script de alguien) que
falla o lo comprometen:

- **Sin root**: no sale a internet (la salida del cortafuegos vale para todos los procesos del servidor, y lo que
  intenta queda en el registro con su usuario: `bastionado-salida ... UID=`); **no llega a los equipos escaneados**
  (SSH, SMB, RDP, WinRM, SNMP...), ni a la base, ni a la web sin pasar por el proxy, ni al proxy o la réplica de
  paquetes: esas reglas valen solo para root (`meta skuid`); no puede usar sudo (pide contraseña); no está en el grupo
  docker (que sería ser root sin contraseña); no puede borrar lo que hizo (el registro ya está en el syslog interno);
  AIDE ve lo que cambie en el sistema. Le queda el DNS interno (por eso los DNS internos no tienen que resolver
  internet para este servidor: [El DNS](#el-dns)).
- **Con root** puede con este servidor (puede quitar el cortafuegos del servidor, parar rsyslog y auditd). Entonces
  cuenta lo que hay fuera: el cortafuegos perimetral sigue sin dejarle salir a internet; lo que pasó hasta entonces ya
  está en el syslog interno, y si para los registros deja de llegar el latido y el SIEM avisa a los 30 minutos; las
  copias están en otro servidor, que las recoge sin sobrescribir las que ya tiene (aunque cambie las que esperan aquí,
  las recogidas no cambian); y en el servidor **no hay nada con lo que entrar en otros**: ninguna clave SSH, ninguna
  cuenta de administración, SNMP de solo lectura. Lo que no está no se puede robar.
- Por eso: **ningún agente corre como root ni en el grupo de administración**, y un agente que necesita internet (uno
  de IA que llama a su servicio) no va en este servidor: va en el puesto de administración, y lo que haga se revisa
  antes de llevarlo al servidor.

## Las capas

### 1. Cortafuegos perimetral

La primera barrera, y la única que no se puede quitar desde el propio servidor. Reglas por objeto y servicio (los
objetos se crean en el cortafuegos con las IPs de verdad):

| # | Origen | Destino | Servicio | Acción |
|---|---|---|---|---|
| 1 | RED-USUARIOS | SRV-INVENTARIO | TCP 443, TCP 80 (o los del `.env`) | Permitir |
| 2 | RED-ADMINISTRACION | SRV-INVENTARIO | TCP 22, ICMP eco | Permitir |
| 3 | SRV-COPIAS | SRV-INVENTARIO | TCP 22 | Permitir |
| 4 | MONITORIZACION | SRV-INVENTARIO | ICMP eco y el puerto del agente (`ENTRADA_EXTRA`, por ejemplo TCP 10050) | Solo si se usa |
| 5 | SRV-INVENTARIO | RANGOS-ESCANEADOS | ICMP eco, TCP (los puertos del escaneo, o todos) | Permitir |
| 6 | SRV-INVENTARIO | EQUIPOS-SNMP | UDP 161 (`PUERTOS_SNMP`) | Permitir |
| 6b | SRV-INVENTARIO | GESTION-CORTAFUEGOS (`RANGOS_API`) | TCP 443 (`PUERTOS_API`) | Permitir, solo si se lee algún cortafuegos por su API |
| 7 | SRV-INVENTARIO | DNS-INTERNOS | UDP/TCP 53 | Permitir, y que esos DNS **no reenvíen a internet** las preguntas de esta IP ([El DNS](#el-dns)) |
| 8 | SRV-INVENTARIO | NTP-INTERNOS | UDP 123 | Permitir |
| 9 | SRV-INVENTARIO | SYSLOG-INTERNO | TCP 514 (o 6514) | Permitir |
| 10 | SRV-INVENTARIO | REPLICA-PAQUETES | TCP 80/443 (o 3142) | Permitir (un proxy, solo si no trae lo que no es de Debian: capa 9) |
| 11 | SRV-INVENTARIO | LDAP, RELE-CORREO, REGISTRO-IMAGENES | TCP 636, 25, 443 | Solo si se usan |
| 12 | SRV-INVENTARIO | Internet | Todo | **Denegar y registrar** |
| 13 | Cualquiera | SRV-INVENTARIO | Todo | **Denegar y registrar** |

- La regla 12 es la que importa: un aviso en la consola del cortafuegos cada vez que el servidor intenta salir.
- Si un día hay que bajar imágenes desde el servidor (no es lo previsto), una regla temporal con fecha de caducidad y
  con objetos por nombre (FQDN) solo de los registros que hagan falta (por ejemplo el de GitHub, `ghcr.io` y
  `pkg-containers.githubusercontent.com`), y la ventana del servidor (`--ventana`, abajo).
- Los equipos que se leen por SNMP: con su lista de acceso (ACL) que solo deje consultar desde la IP del servidor, y
  con una vista de solo lectura.

### 2. Cortafuegos del servidor (nftables)

Lo genera y lo carga `aplica_bastionado.sh` a partir de [la plantilla](../docker/servidor/bastionado/plantillas/cortafuegos.nft)
y de `bastionado.conf`. Son dos tablas de nftables: `inet bastionado`, con tres cadenas, y `netdev bastionado_l2`, la
guarda de capa 2, con una cadena por tarjeta. Todas con política **drop** (lo que no está permitido, fuera):

| Cadena | Punto | Qué deja pasar |
|---|---|---|
| `entrada` | Lo que llega al propio servidor | Las respuestas de lo que el servidor ha empezado (también a sus IPs secundarias); SSH desde `RED_ADMIN` y desde el servidor de copias, ping desde la administración y la monitorización y lo de `ENTRADA_EXTRA` (el agente de monitorización), solo a la IP principal (`IP_PRINCIPAL`). Nada más: ni la base, ni un puerto que abra un proceso, ni nada desde los contenedores al servidor |
| `salida` | Lo que sale del propio servidor (también del contenedor descubrimiento) | DNS y NTP a sus IPs internas (cualquier usuario); syslog y correo (si lo hay); la réplica o el proxy de paquetes, solo root y `_apt`; el registro (si lo hay), los contenedores y, para el escáner, ping, TCP y SNMP a los rangos que escanea, **solo root**. Nada más |
| `adelante` | Lo que cruza el servidor: los contenedores en las redes de Docker | Los puertos que publica Docker (los del `.env`: 80 y 443 si no dice otros; los de la redirección si se usan; `PUERTOS_WEB_EXTRA`) solo desde las redes de los usuarios y solo en la IP principal; lo que sale de la web, solo a DNS, SNMP, LDAP y correo (cadena `salida_web`); lo que sale de lecturas, solo a SNMP (UDP `PUERTOS_SNMP` a `RANGOS_SNMP`), a la API de los cortafuegos (TCP `PUERTOS_API` a `RANGOS_API`) y DNS (cadena `salida_lecturas`, por su IP fija); la web, también a esa API («Probar» y «Obtener la clave de API»); entre contenedores, lo que deje Docker. La base, tareas y el proxy no salen a ningún sitio. El servidor no enruta entre sus redes aunque tenga una IP en cada una |
| `egreso_N` (tabla `netdev bastionado_l2`) | Lo que sale por cada tarjeta del servidor, **también las tramas hechas a mano** (AF_PACKET), que no pasan por las otras tres | Solo tramas con la MAC de la tarjeta: ARP con su MAC y sus IPs (la principal y las secundarias), IPv4 con una de ellas de origen y hacia las redes de `bastionado.conf` (todas: usuarios, administración, servicios internos, rangos escaneados...). Nada más: ni otra MAC, ni otra IP, ni IPv6, ni internet |

Por qué así:

- **Su propia tabla, sin `flush ruleset`**: Docker tiene sus tablas (`ip filter`, `ip nat`) y no se tocan. En un mismo
  punto de paso se recorren todas las cadenas: un drop en cualquiera es definitivo, un accept solo deja pasar a la
  siguiente. Así Docker sigue decidiendo lo suyo y esta tabla quita todo lo que no hace falta. Funciona igual con el
  Docker de Debian (que usa iptables-nft) y con el motor nftables de las versiones recientes de Docker, y no depende de la
  cadena `DOCKER-USER`.
- **Los puertos publicados** pasan por `adelante` (Docker los traslada a la IP del contenedor antes de filtrar), así
  que se miran por su puerto original (`ct original proto-dst`), su IP original (`ct original ip daddr`) y su origen.
- **Solo en la IP principal**: con `IP_PRINCIPAL`, el SSH, el ping, `ENTRADA_EXTRA` y los puertos publicados por Docker
  solo se abren en ella (conjunto `principal`); en las secundarias solo entran las respuestas de lo que empieza el
  servidor (el escáner y lecturas salen por ellas). Vacío, el conjunto es `0.0.0.0/0`: contestan en cualquiera de las
  suyas, como en un servidor con una sola IP. Ver
  [Un servidor con varias IPs y rutas estáticas](#un-servidor-con-varias-ips-y-rutas-estáticas).
- **Lo que sale de los contenedores** se reconoce por su IP: `compose.override.yaml` fija las redes y las IPs de la
  base, el proxy y la redirección, y la web es la única con IP en el tramo dinámico de las dos redes.
- **Quién conecta** (`meta skuid`): en la salida, lo que solo hace root lleva el usuario en la regla: el escáner (el
  contenedor descubrimiento es root en el servidor), los contenedores (Docker, y el descubrimiento, que llega a la base
  publicada en 127.0.0.1), el registro de imágenes (Docker) y los paquetes (root y `_apt`, el usuario con el que apt
  descarga). Sin eso, cualquier proceso del servidor (un agente, una cuenta comprometida) llegaría a SSH, SMB, RDP o
  WinRM de todos los equipos escaneados, aunque no haya credenciales en el servidor (la auditoría lo probó). DNS y NTP
  no se pueden limitar así (cada proceso resuelve nombres; chrony no es root), y el syslog no gana nada (cualquiera
  escribe en él con `logger`). Lo que sale de la web cruza el servidor y no tiene usuario en él: se reconoce por su IP.
- **Ni por 127.0.0.1**: con `"userland-proxy": false`, lo que va a la base publicada en `127.0.0.1:PUERTO_BD` lo lleva
  Docker al contenedor con un DNAT en la salida, y el paquete sigue saliendo «por `lo`». Por eso la regla que tira lo que
  va a las redes de Docker de un usuario que no es root va **antes** de la que deja pasar todo lo de `lo`: sin ella, una
  cuenta sin root del servidor llegaba a PostgreSQL (lo encontró el ensayo general del cambio; le faltaba la contraseña,
  que está en el `.env`, solo de root). Siguen llegando root (`psql -h 127.0.0.1`, `docker compose`) y el
  descubrimiento (root, con la red del servidor). Lo mismo con la web: una cuenta sin root tampoco llega a
  `https://127.0.0.1/`; un agente de monitorización que mire la web desde el propio servidor deja de llegar (que la mire
  desde fuera, o como root). Lo que se tira se apunta como `bastionado-salida`, con el usuario.
- **La guarda de capa 2** (`/etc/bastionado/guarda-l2.nft`, tabla `netdev bastionado_l2`): una cadena `egress` en cada
  tarjeta del servidor (las que tienen IPv4, salvo las de Docker; o las de `TARJETAS`), generada con su MAC y sus IPs
  (todas las que tiene la tarjeta al aplicarlo, también las secundarias; una que se pone después, al volver a aplicarlo
  con `--solo cortafuegos`: hasta entonces no sale, y `comprueba_bastionado.sh` da FALLO). Es
  lo único que para las tramas que fabrica a mano el descubrimiento (NET_RAW), que no pasan por las cadenas de IP; a las
  normales también las mira, y todas cumplen. Lo que tira se apunta como `bastionado-l2`. Necesita núcleo 5.16 y
  nftables 1.0.1 o más nuevos (Debian 12 y 13 cumplen); la carga `bastionado-guarda-l2.service`, que espera a que estén
  las tarjetas. Límites: con `USA_DHCP="si"` no mira la IP de origen (puede cambiar), solo la MAC y el destino; con
  `REDES_USUARIOS` vacío no corta internet (los usuarios pueden ser cualquiera), solo la suplantación; si la tarjeta es
  una VLAN, un bond o un puente, una trama hecha a mano en la de debajo no pasa por ella (`aplica_bastionado.sh` avisa;
  lo para el switch). Tira también lo que no sea IPv4 ni ARP (IPv6, LLDP): si la organización usa `lldpd` en el
  servidor, hay que saberlo. Se puede quitar con `GUARDA_L2="no"`.
- **Falla cerrado**: si al arrancar el cortafuegos no carga (un fichero roto, un nftables nuevo que no lo acepta),
  `bastionado-alarma@` lo apunta como crítico (`auth.crit`: «bastionado: FALLO: bastionado-cortafuegos no ha
  arrancado...») y **Docker no arranca** (`/etc/systemd/system/docker.service.d/bastionado.conf` comprueba antes que la
  tabla esté cargada): la web no responde, pero no queda abierta a todos ni con la salida sin filtrar. Lo mismo, el
  aviso, si no carga la guarda de capa 2. Ese fichero de Docker se pone al confirmar el cortafuegos; para arrancar
  Docker sin cortafuegos, a sabiendas: borrarlo y `systemctl daemon-reload`.
- **Los puertos de la web** se leen del `.env` del inventario (`PUERTO_HTTP` y `PUERTO_HTTPS`; con
  `PUERTOS_REDIRECCION="si"`, también `PUERTO_REDIRECCION_1` y `PUERTO_REDIRECCION_2`; 80, 443, 8443 y 8444 si no dice
  otros) y se añaden los de `PUERTOS_WEB_EXTRA`. El SNMP, los de `PUERTOS_SNMP`
  (161 de serie; si un perfil de acceso usa otro, se añade aquí). La API de los cortafuegos, los de `PUERTOS_API` (443
  de serie) y solo a `RANGOS_API`: vacío, a ninguno. Ver también
  [Una segunda instalación](#una-segunda-instalación-en-el-mismo-servidor).
- **Lo que se tira se apunta** (con límite, para no llenar el disco): `bastionado-entrada`, `bastionado-salida` (con el
  UID del proceso), `bastionado-adelante` y `bastionado-l2`, en el registro del núcleo, que va al syslog interno. Es la
  alarma de «algo intenta salir».
- **No se queda nadie fuera**: al aplicarlo, el cortafuegos (y el SSH) quedan a prueba `MINUTOS_CONFIRMAR` minutos; si
  nadie confirma desde una sesión SSH nueva (que demuestra que se puede entrar), vuelven solos a como estaban. También si
  el servidor se reinicia antes de confirmar (por el hipervisor, un corte): la señal de que hay algo a prueba está en
  disco (`/var/lib/bastionado/a-prueba`) y `bastionado-vuelta-arranque.service` lanza la misma vuelta atrás al
  arrancar, antes que el SSH (el temporizador de los minutos no sobrevive al reinicio). Antes de
  aplicarlo, el script comprueba que la sesión desde la que se lanza viene de la red de administración (también con
  `sudo`, que no pasa la dirección de la sesión: la busca en los procesos de la sesión). La guarda de capa 2 queda a
  prueba con el resto. Al confirmar se instalan `bastionado-cortafuegos.service` y `bastionado-guarda-l2.service`, que
  los cargan al arrancar, antes que la red y que Docker, y el fichero que hace que Docker no arranque sin ellos.
- **Ventanas**: `aplica_bastionado.sh --ventana 30 tcp:192.0.2.90:443` abre esa salida 30 minutos (y se cierra sola;
  `--ventana 0` la cierra antes). Solo al propio servidor, no a los contenedores. Una ventana nueva cierra la anterior a
  su hora. Queda en el registro quién la abrió.
- **IPv6**: no se usa. El núcleo lo apaga (sysctl, sin anuncios de router: nadie del segmento le puede dar una IPv6
  global) y, si alguien lo vuelve a encender, el cortafuegos solo deja la vecindad del enlace local (`fe80::/10`, sin
  anuncios de router) y la guarda de capa 2 no deja salir nada de IPv6.
- Ojo con `nftables.service` de Debian: su `/etc/nftables.conf` de serie empieza con `flush ruleset`, que borra también
  las reglas de Docker. El servicio del bastionado se carga después, pero un `systemctl restart nftables` a mano lo
  borraría todo: mejor `systemctl disable nftables` (los dos scripts avisan).

### 3. Docker

[`daemon.json`](../docker/servidor/bastionado/plantillas/daemon.json) (se añade a lo que ya había, como las redes
10.254.0.0/16):

| Opción | Para qué |
|---|---|
| `"no-new-privileges": true` | Ningún contenedor (tampoco uno que se lance a mano) gana privilegios con un programa setuid |
| `"icc": false` | Sin tráfico entre contenedores en la red por defecto (`docker0`). Las del inventario son redes propias: su separación la ponen las dos redes y el cortafuegos |
| `"userland-proxy": false` | Los puertos publicados los lleva el núcleo, sin un proceso `docker-proxy` por puerto (dockerd sigue reservando el puerto: por eso sale en `ss`) |
| `"live-restore": true` | Reiniciar o actualizar Docker no para los contenedores |
| `"log-driver": "journald"` | Lo que escriben los contenedores (accesos a la web, errores) va al diario del sistema, con sus límites de tamaño, y de ahí al syslog interno. `docker compose logs` sigue funcionando |
| `"dns": [...]` | Los DNS internos. Sin esto, si el servidor solo tiene DNS en 127.0.0.x, Docker puede usar los públicos de Google |

No se activa todavía `userns-remap` (que el root de un contenedor sea un usuario sin privilegios en el servidor): el
contenedor de descubrimiento usa la red del servidor, que no es compatible, y cambiar el almacenamiento de Docker el día
de la puesta en marcha deja la base «vacía» hasta moverla. Queda en [Pendiente](#pendiente).

Nadie está en el grupo `docker`: estar en él es ser root sin contraseña. `aplica_bastionado.sh` saca a quien esté (y
`deshace_bastionado.sh` lo vuelve a meter); se usa `sudo docker ...`, con contraseña y con registro.

### 4. Los contenedores

`compose.yaml` ya los tenía endurecidos (sin root salvo el descubrimiento, `cap_drop: [ALL]`, solo lectura,
no-new-privileges, la base solo en 127.0.0.1). El bastionado añade
[`compose.override.yaml`](../docker/servidor/bastionado/plantillas/compose.override.yaml), que Docker Compose lee solo
junto a `compose.yaml` (no se toca `compose.yaml`):

| | db | web | tareas | lecturas | proxy | redireccion | descubrimiento |
|---|---|---|---|---|---|---|---|
| Usuario | 999 (la imagen ya arranca así) | 10001 | 10001 | 10001 | 101 | 101 | root |
| Permisos añadidos | ninguno (sin el bastionado, los que pide el arranque como root de la imagen oficial: CHOWN, DAC_OVERRIDE, FOWNER, SETGID y SETUID; la del inventario, que arranca como postgres, no los usa) | ninguno | ninguno | ninguno | ninguno | ninguno | NET_RAW |
| Solo lectura | sí (antes no) | sí | sí | sí | sí | sí | sí |
| Memoria máxima | 2 GB | 2 GB | 2 GB | 512 MB (`MEMORIA_LECTURAS`) | 256 MB | 128 MB | 1 GB |
| Procesos máximos | 512 | 256 | 256 | 128 | 128 | 64 | 256 |
| Healthcheck | sí | sí | no | no | nuevo | nuevo | nuevo |
| Red | «datos» (IP fija) | «frontal» y «datos» | «datos» (IP fija) | «datos» (IP fija, la .132) | «frontal» (IP fija) | «frontal» (IP fija) | la del servidor |
| Sale a | nada | DNS, SNMP, la API de los cortafuegos (LDAP, correo) | nada | SNMP (UDP `PUERTOS_SNMP` a `RANGOS_SNMP`), la API de los cortafuegos (TCP `PUERTOS_API` a `RANGOS_API`) y DNS | nada | nada | lo del servidor |

- **La base sin ningún permiso**: `compose.yaml` le da los que necesita para arrancar como root (dejar sus datos a
  nombre de postgres y pasar a ese usuario); con el usuario 999 no hacen falta, y el override los quita con
  `cap_add: !reset []` (Docker Compose suma los `cap_add` de los dos ficheros: sin `!reset`, se quedarían). Hace falta
  **Docker Compose 2.24.4 o posterior** (el de Debian 13 es el 2.26); con uno más antiguo, `aplica_bastionado.sh` no
  deja el override («docker compose no acepta el compose.override.yaml nuevo»).
- **Solo lo que no está en `compose.yaml`**: Docker Compose suma las listas de los dos ficheros (`security_opt`,
  `cap_drop`, `tmpfs`...) y el de Debian 13 (2.26.1) rechaza la que repite algo («services.db.security_opt array
  items[0,1] must be unique»; los más nuevos quitan las repetidas y no lo ven). Por eso `cap_drop: [ALL]` y
  `no-new-privileges`, que `compose.yaml` ya pone a todos, no se repiten en el override (lo mira una prueba,
  `nucleo/tests_bastionado.py`). Y `aplica_bastionado.sh` pasa el override nuevo por `docker compose config` con el
  `compose.yaml` y el `.env` de la instalación **antes de cambiar nada**: si no lo acepta, para sin haber reiniciado
  Docker (antes se veía después, con Docker ya reiniciado y los contenedores «healthy» pero sin el override).
- **Dos redes**: el proxy, que es lo que ven los usuarios, no llega a la base.
- **La base apunta** cada conexión y desconexión (`log_connections` y `log_disconnections`, como en `compose.yaml`) y
  cada cambio de estructura o de configuración (`log_statement=ddl`: CREATE, ALTER, DROP, `ALTER SYSTEM`): va al diario
  por Docker y de ahí al syslog interno, donde quien entre en la base no lo puede borrar. No apunta las consultas ni los cambios de datos (serían datos personales en el syslog) ni
  `COPY ... FROM PROGRAM`: para eso, la cuenta de la aplicación sin superusuario ([Pendiente](#pendiente)).
- **Memoria y procesos**: un contenedor que se vuelve loco (un Excel enorme, un bucle) no tumba el servidor ni a los
  demás.
- Con `IMAGENES="carga"`, `pull_policy: never`: Docker no intenta nunca descargar las imágenes, y el
  `docker compose pull` de `actualizar.sh` se las salta (sale «Skipped»), así que `actualizar.sh` funciona sin internet
  con las imágenes que se han cargado antes.

### 5. SSH

[`sshd_config.d/01-bastionado.conf`](../docker/servidor/bastionado/plantillas/sshd-bastionado.conf) (va antes que el
resto: en sshd manda el primer valor que se lee):

- Solo con clave (`AuthenticationMethods publickey`), nunca con contraseña; root no entra.
- Solo entran los del grupo de administración (`AllowGroups`) y la cuenta que recoge las copias.
- Sin reenvíos de ningún tipo (`DisableForwarding yes`): el servidor no sirve de puente hacia otros equipos.
- 3 intentos por conexión y 30 segundos para entrar; una conexión que deja de responder se cierra a los 10 minutos, y
  una sesión sin usar, a los 15 (`TMOUT` en `/etc/profile.d`: solo cuenta el tiempo en el indicador, una orden larga no
  se corta).
- `LogLevel VERBOSE`: la huella de la clave con la que entra cada uno, en el registro.
- Sin los algoritmos viejos (CBC, SHA-1, MD5, grupos Diffie-Hellman pequeños). Probado con OpenSSH 9.2 (Debian 12) y
  10.0 (Debian 13).
- Aviso de uso restringido al entrar.
- Con `IP_PRINCIPAL`, solo escucha en ella (`ListenAddress`; es la excepción a «manda el primer valor»: se suman todos,
  así que un `ListenAddress` que quede en `sshd_config` hace que escuche también ahí, y `comprueba_bastionado.sh` lo
  ve). Si al arrancar la IP aún no está, sshd no puede escuchar y termina con el código 255, que el `ssh.service` de
  Debian no reintenta: nadie entraría hasta ir a la consola. Por eso
  [`ssh.service.d/bastionado.conf`](../docker/servidor/bastionado/plantillas/ssh-bastionado.conf) lo arranca después de
  `network-online.target` y lo reintenta cada 10 segundos, sin límite. Va en todos los servidores, también sin
  `IP_PRINCIPAL`: sshd arranca después de la red y, si falla por otra cosa (una configuración que `sshd -t` no acepta,
  que también termina con 255), se reintenta igual cada 10 segundos, con el error en el registro cada vez, en vez de
  quedarse parado. Con `ssh.socket` activo (no es lo de serie en Debian), sshd no lee `ListenAddress`: los dos scripts
  avisan, y el cortafuegos lo limita igual.

Antes de cambiarlo, `aplica_bastionado.sh` comprueba que alguien del grupo de administración tiene clave (y que quien
lo lanza está en el grupo y tiene clave) y, con `IP_PRINCIPAL`, que es una IP del servidor y que la sesión desde la que
se lanza ha entrado por ella; si no, no lo cambia. Lo comprueba con `sshd -t` y, si no vale, deja el de antes. Y queda
a prueba como el cortafuegos: si nadie confirma, la vuelta atrás deja el SSH de antes y, si sshd se había parado, lo
arranca.

### 6. Cuentas y sudo

- **Cuentas personales**, una por persona, en el grupo de administración (`GRUPO_ADMIN`, el `sudo` de Debian si no se
  dice otro). Nada de cuentas compartidas.
- **sudo siempre con contraseña** ([`sudoers.d/90-bastionado`](../docker/servidor/bastionado/plantillas/sudoers-bastionado)):
  en un terminal propio (`use_pty`), con cada orden en `/var/log/sudo.log` (y en auditd y el syslog), 5 minutos de
  validez. `comprueba_bastionado.sh` da FALLO si sudo no le pide la contraseña a alguna cuenta (lo que dice el propio
  sudo, `sudo -l -U`, de cada administrador y cada cuenta con shell: también `Defaults !authenticate`, `Defaults:cuenta
  !authenticate` y las reglas de un `@include` de fuera de `/etc/sudoers.d`, que no llevan la palabra `NOPASSWD` donde
  se mira), si un administrador no tiene contraseña o la tiene bloqueada (`passwd -S`: `L`) y si cloud-init puede
  volver a poner la regla (abajo).
- **La regla NOPASSWD de cloud-init**: en un servidor de nube, `/etc/sudoers.d/90-cloud-init-users` da
  `NOPASSWD:ALL` a la cuenta que crea cloud-init, y la cuenta no tiene contraseña. La parte `sudo` la quita **sin dejar
  a nadie fuera**: solo si cada cuenta que nombra está en `GRUPO_ADMIN` y tiene contraseña. Si no, no la toca y dice
  cómo ponerla (`sudo passwd <cuenta>`, con el SSH que ya no acepte contraseñas: `sshd -T | grep -E
  '^(passwordauthentication|kbdinteractiveauthentication) '`, las dos `no`). La quita al final del `--aplicar` (la
  guarda en su carpeta de `/var/backups/bastionado`), comprueba `visudo -c` y la deja **a prueba**, como el SSH y el
  cortafuegos: se confirma con `sudo bash .../aplica_bastionado.sh --confirmar` desde una sesión SSH nueva, en la que
  sudo ya pide la contraseña (así se ve que funciona); si no se confirma en `MINUTOS_CONFIRMAR` minutos, la vuelta
  atrás la vuelve a poner (también si se reinicia antes: [capa 2](#2-cortafuegos-del-servidor-nftables)). Un
  `NOPASSWD` que no es de cloud-init (o un fichero de cloud-init con más cosas) no se toca: se avisa.
- **Que cloud-init no la vuelva a poner ni rehaga las claves SSH**: si cambia el identificador de la instancia (un
  reaprovisionamiento desde el hipervisor), cloud-init vuelve a crear su cuenta con la regla NOPASSWD y borra y rehace
  las claves SSH del servidor (el puesto de administración dejaría de reconocerlo). La parte `sudo` deja
  [`/etc/cloud/cloud.cfg.d/99-bastionado.cfg`](../docker/servidor/bastionado/plantillas/cloud-init-bastionado.cfg)
  (`users: []` y `ssh_deletekeys: false`). Se elige esto, y no desactivar cloud-init, porque es lo más conservador:
  cloud-init sigue con lo demás (la red, los discos, el nombre) y no se rompe nada que el hipervisor necesite. Pero lo
  que manda el hipervisor (user-data y vendor-data) va por delante de `/etc/cloud/cloud.cfg.d`: si trae `user:`,
  `users:`, `password:`, `chpasswd:` o `ssh_deletekeys:`, ese fichero no basta (con `user:` vuelve la cuenta por defecto,
  que en Debian lleva `NOPASSWD:ALL` y la contraseña bloqueada, también si la cuenta ya existe). Los dos scripts lo
  miran (solo los nombres de las claves, sin sus valores, en `/var/lib/cloud/instance/*cloud-config.txt`) y avisan.
  Entonces hay dos salidas: que el equipo del hipervisor lo quite de la configuración de esta máquina o, si confirma que
  cloud-init ya no hace falta para la red ni para los discos, desactivarlo (`sudo touch /etc/cloud/cloud-init.disabled`:
  la red que dejó configurada se queda como está). No probarlo en el servidor con `cloud-init single --name
  users_groups`: bloquea la contraseña.
- **El AVISO «root tiene claves SSH»** en un servidor de nube: cloud-init deja en `/root/.ssh/authorized_keys` una
  línea que no deja entrar como root (`disable_root`). Con `PermitRootLogin no` no sirve de nada: `sudo truncate -s 0
  /root/.ssh/authorized_keys`.
- **root**: no entra por SSH; su contraseña, solo para la consola del hipervisor, en el gestor de contraseñas o en sobre
  cerrado.
- **La aplicación no tiene cuenta en el servidor**: corre dentro de los contenedores con su usuario (10001, sin shell).
- **`recogida-copias`**: la crea el bastionado si hay servidor de copias. Sin contraseña; su clave la pone root
  (`restrict`, solo desde la IP del servidor de copias, y la orden forzada `rrsync -ro`: solo puede leer la carpeta de
  las copias).
- **Ninguna clave SSH privada en el servidor**: no tiene que entrar en ningún otro equipo. Los dos scripts avisan si
  encuentran alguna.

### 7. Auditoría (auditd)

[`rules.d/50-bastionado.rules`](../docker/servidor/bastionado/plantillas/auditd-bastionado.rules), cada regla con su
clave para buscar (`sudo ausearch -k docker -i`):

| Clave | Qué |
|---|---|
| `docker` | Quién usa `docker` y quién toca su configuración, su servicio o su socket |
| `sudoers`, `sudo` | Cambios en sudoers y cada uso de sudo |
| `ssh`, `ssh_claves` | La configuración de SSH y las claves con las que se entra (de root y de cada administrador) |
| `cuentas` | passwd, shadow, group |
| `inventario_secretos` | **Quién lee** el `.env` y el certificado |
| `inventario`, `inventario_copias` | Cambios en `/srv/inventario`, en la clave de las copias y en las copias |
| `bastionado`, `cortafuegos`, `registros`, `paquetes`, `tareas`, `systemd`, `auditoria` | Cambios en el propio bastionado, el cortafuegos, los registros, apt, cron, los servicios y auditd |
| `modulos` | Cargar o quitar módulos del núcleo |
| `comandos_root` | Cada orden que una persona lanza como root (con sudo), con quién la lanzó |

Y se manda al syslog (`audisp-syslog`). Más adelante, si se quiere, `-e 2` hace las reglas inmutables hasta reiniciar.

### 8. Registros

- El diario del sistema se guarda en disco (2 GB como mucho) y pasa a rsyslog
  ([`journald`](../docker/servidor/bastionado/plantillas/journald-bastionado.conf)).
- rsyslog manda una copia de todo al syslog interno, con una cola en disco de hasta 1 GB si no responde
  ([`rsyslog.d/90-bastionado.conf`](../docker/servidor/bastionado/plantillas/rsyslog-bastionado.conf)). Lo que ya ha
  salido no se puede borrar desde el servidor.
- Van: el sistema, SSH, sudo, auditd, el cortafuegos (`bastionado-*`) y los contenedores (`docker-inventario-web-1`...;
  sin «/», que rsyslog corta ahí el nombre y en el syslog interno solo saldría «docker»).
- **Latido**: `bastionado-latido.timer` escribe «bastionado: latido» cada 15 minutos. Si deja de llegar al syslog
  interno, el servidor ha dejado de mandar registros (o alguien con root ha parado rsyslog): en el SIEM, una regla
  «sin latido del servidor del inventario en 30 minutos».
- Qué vigilar en el syslog: **el silencio** (sin latido en 30 minutos), `bastionado-salida` (algo intenta salir),
  `bastionado-l2` (alguien fabrica tramas con otra MAC, otra IP o hacia fuera: el descubrimiento comprometido),
  «bastionado: FALLO» (`auth.crit`: el cortafuegos o la guarda no han cargado al arrancar, o Docker no arranca por
  eso), `bastionado-entrada` repetido (alguien prueba puertos), fallos de SSH, `sudo` fuera de horario,
  `inventario_secretos` (quién lee el `.env`), `docker`, los `statement:` de la base (un `ALTER SYSTEM`, un `DROP` o un
  `CREATE FUNCTION` que no sea de una actualización) y «Sin confirmar en ... minutos» (un bastionado que volvió atrás
  solo).
- Si el syslog interno admite TLS (6514), mejor: hace falta `rsyslog-gnutls` y su certificado de CA (ver
  [Pendiente](#pendiente)).

### 9. Actualizaciones sin internet

**Paquetes de Debian** (`APT_MODO`):

- `replica` (**la recomendada**): `sources.list.d/debian.sources` apunta a la réplica interna (de `deb.debian.org` y
  `security.debian.org`); las líneas de `sources.list` quedan comentadas. Un espejo estático no pide nada a nadie.
- `proxy`: los orígenes no cambian y apt va por el proxy de paquetes (por ejemplo apt-cacher-ng). **Cuidado**: un proxy
  de caché con su configuración de serie descarga cualquier URL con forma de paquete de cualquier servidor, no solo de
  Debian: sería una salida a internet de ida y vuelta (se saca información en la URL, se traen herramientas). Con
  apt-cacher-ng: `ForceManaged: 1`, solo los `Remap` de `deb.debian.org` y `security.debian.org`, sin
  `PassThroughPattern` (nada de CONNECT) y con su lista de acceso para la IP del servidor. Se comprueba desde el
  servidor con `curl -x "$APT_PROXY_URL" http://example.org/x.deb`, que tiene que fallar (403); `comprueba_bastionado.sh`
  lo prueba y da FALLO si lo trae. En el cortafuegos del servidor, el proxy solo lo pueden usar root y `_apt`.
- En los dos casos **las firmas siguen siendo las de Debian** (`Signed-By`): ni la réplica ni el proxy pueden colar un
  paquete cambiado.
- `unattended-upgrades` instala cada día las actualizaciones de seguridad y de la versión estable, y lo apunta en el
  syslog. Sin reinicio automático salvo que se pida (`REINICIO_AUTOMATICO`, a la hora de `HORA_REINICIO`); una
  actualización de seguridad de Docker no para los contenedores (live-restore).

**Imágenes de Docker** (`IMAGENES`), tres formas, de mejor a peor:

1. **`carga`** (la de serie): en el puesto de administración, que sí tiene internet,
   `bash carga_imagenes.sh --prepara inventario-imagenes.tar.gz IMAGEN_APP@sha256:... IMAGEN_PROXY@sha256:... IMAGEN_DB@sha256:...`
   descarga las tres imágenes **por su digest** y deja el fichero, su huella y, de cada imagen, su identificador, sus
   capas y su digest. Las tres (la aplicación, el proxy y la base, `…/db`) las publica el pipeline: cada una con la
   etiqueta de su versión, la que va en el `.env`, y su digest, la «huella del registro» del resumen de la ejecución
   y de `imagenes.sha256` ([La huella de las imágenes](guia/huella-de-las-imagenes.md)). Con el
   digest, Docker solo acepta esa imagen exacta: si alguien cambia la del registro, no coincide. Sin digest (solo la
   etiqueta) prepara la que haya en ese momento y avisa. Se copian al servidor por SSH y allí
   `sudo bash carga_imagenes.sh inventario-imagenes.tar.gz` comprueba la huella, las carga y comprueba que cada imagen
   es la que se preparó (por sus capas: el identificador cambia de un Docker a otro, por ejemplo de un Docker Desktop
   o un Docker 29 en el puesto al Docker de Debian en el servidor) y la del `.env`, y enseña el digest con el que se
   preparó. Después, `sudo bash /srv/inventario/actualizar.sh` como siempre. Lo que protege cada cosa: el digest ata
   la imagen a la que construyó el pipeline; la huella del fichero (`.sha256`, que viaja con él) solo protege de un
   fichero roto o de una equivocación, no de quien pueda cambiar los dos. Ya cargadas,
   `sudo bash /srv/inventario/comprueba_imagen.sh imagenes.sha256` las compara con el id que dio el pipeline (el mismo
   tras `docker load`), y `actualizar.sh` no arranca una que no sea la de su huella. Con el repositorio público, el
   pipeline publica además una atestación de procedencia firmada de cada imagen; comprobarla en
   `carga_imagenes.sh --prepara`, en [Pendiente](#pendiente).
2. **`registro`**: un registro interno de imágenes; el `.env` apunta a él y el cortafuegos deja ir a su IP y puerto
   (`REGISTRO_DESTINOS`), solo a Docker (root). Que tenga **solo las imágenes que sube el pipeline**: un registro con
   réplica abierta («proxy-cache») de `ghcr.io` o de Docker Hub traería cualquier imagen de internet, que es otra salida.
3. **Ventana temporal**: regla temporal en el perimetral (por FQDN) y `--ventana` en el servidor, solo mientras dura la
   actualización. Es la última opción: mientras está abierta, cualquier proceso del servidor puede salir a ese destino.

### 10. La hora

chrony (o systemd-timesyncd, si es el que hay) con los NTP internos, sin los de internet de serie
(`pool 2.debian.pool.ntp.org` queda comentado). La hora buena importa para los registros, las copias y los
certificados.

### 11. Integridad (AIDE)

AIDE guarda la huella de los ficheros del sistema y de `/srv/inventario` (scripts, compose, `.env`, certificado), sin
lo que cambia solo (los datos de Docker, las copias). Debian lo comprueba cada día (`dailyaidecheck.timer`) y avisa de
lo que cambie. La base de AIDE se hace al final del bastionado (unos minutos, en segundo plano); conviene guardar una
copia fuera (`/var/lib/aide/aide.db`). Después de un cambio previsto (una actualización), se rehace: `sudo aideinit -y -f`.

### 12. Copias

Ya eran cifradas (ver [Copias de seguridad](guia/copias.md)). El bastionado añade:

- **Las recoge otro servidor**: después de cada copia diaria, las cifradas de los últimos `RECOGIDA_DIAS` días se dejan
  en `/var/lib/inventario-recogida`, y el servidor de copias las recoge con su clave:

  ```
  rsync -a --ignore-existing --exclude='.*' -e ssh recogida-copias@SRV-INVENTARIO: /copias/inventario/
  ```

  Solo puede leer esa carpeta; el servidor del inventario no tiene ninguna credencial para llevarlas a otro sitio, ni
  para borrar las de fuera. **`--ignore-existing` es imprescindible**: sin él, un root del servidor del inventario (un
  ransomware) cambiaría las copias que esperan en la carpeta y la siguiente recogida sustituiría por basura las que el
  servidor de copias ya tenía (la auditoría lo probó con `rsync -a`). Con él, una copia ya recogida no se toca nunca
  (cada copia tiene un nombre nuevo, con su fecha). `--exclude='.*'`: los ficheros a medio dejar (`.….parcial`) no se
  recogen. Sin `--delete`.
- **En el servidor de copias**: instantáneas o almacenamiento inmutable (WORM) con su propia retención, y un aviso si la
  copia nueva es mucho más pequeña que la anterior o no se descifra (con la restauración trimestral, abajo).
- **La clave privada de las copias, fuera**: `clave_copias.sh` deja una copia en
  `/root/.inventario-copias/clave-privada.asc` para sacarla. Una vez guardada fuera, se borra
  (`sudo shred -u /root/.inventario-copias/clave-privada.asc`); `comprueba_bastionado.sh` avisa mientras siga ahí. La
  copia del llavero sigue protegida por su contraseña (quitarla del todo, en [Pendiente](#pendiente)).
- Una vez al trimestre, **restaurar una copia** en un PC (`docker/local/cargar_copia.sh`): una copia que no se ha
  probado no es una copia.
- `comprueba_bastionado.sh` da FALLO por **cualquier fichero de `/root/backups` que no sea `.gpg`** (no solo los
  `.dump`: también un `.sql` o un `.tgz` de otra instalación) y avisa si otros que no son root pueden leer alguna copia.
  Las copias salen 600 (`UMask=0077` en `inventario-copia.service` y `umask 077` en `copia_bd.sh`).

### 13. El núcleo

[`sysctl.d/90-bastionado.conf`](../docker/servidor/bastionado/plantillas/sysctl-bastionado.conf): sin punteros del
núcleo ni `dmesg` para quien no es root, ptrace solo entre padre e hijo, sin `kexec` ni BPF sin privilegios, sin
espacios de nombres de usuario para quien no es root, enlaces y FIFOs protegidos, sin volcados de procesos setuid, sin
redirecciones ICMP ni rutas de origen, filtro de origen laxo (`rp_filter` 2: tira lo que llega de una dirección a la
que el servidor no tiene ninguna ruta; nunca el estricto, 1, que tira las respuestas que vuelven por otra tarjeta que la
de ida: rutas asimétricas, una tarjeta en cada VLAN; `all` en 2 manda sobre lo que diga cada tarjeta) e IPv6 apagado
(también los anuncios de router; `lo` sigue con `::1`). Si la sesión SSH desde la que se aplica viene por IPv6, esta
parte no se aplica (se cortaría a medias) y lo avisa. Con IPv6 apagado, una estrofa `iface ... inet6` en
`/etc/network/interfaces` hace fallar `ifup` al arrancar: los dos scripts avisan (quitarla). El reenvío de paquetes no
se toca: lo necesita Docker (el cortafuegos, en `adelante`, no deja pasar nada más).

### Un servidor con varias IPs y rutas estáticas

El servidor puede tener una sola tarjeta con su IP principal (en una red grande, por ejemplo una /23) y, en la misma
tarjeta, una IP en cada una de las otras redes del mismo cable (las secundarias: el mismo número de equipo en cada
una), y rutas estáticas a otras redes por el cortafuegos de la organización o por otro router. Así el escáner barre por
ARP cada red desde la IP que tiene en ella, y lecturas lee el SNMP y la API de los cortafuegos de todas, también de las
de detrás de las rutas. Lo que hace el bastionado con eso:

| Qué | Cómo |
|---|---|
| SSH y la web | Solo en la IP principal (`IP_PRINCIPAL`): el cortafuegos (conjunto `principal`; lo que publica Docker, por su destino original), sshd (`ListenAddress`) y Docker (`IP_SERVICIO` del `.env`). En las secundarias el servidor no contesta a nada que no haya empezado él: ni SSH, ni la web, ni ping |
| El escáner y lecturas | Salen por la IP de cada red (la elige el núcleo por la ruta) y les vuelven las respuestas: el cortafuegos de salida mira el destino, no la IP de origen, y la guarda de capa 2 deja salir todas las IPs de la tarjeta, también por ARP |
| Rutas asimétricas | En el servidor pasa lo que va por el cortafuegos de la organización y vuelve por el otro router (o al revés): filtro de origen laxo ([capa 13](#13-el-núcleo)) y el cortafuegos del servidor sigue cada conexión por su estado, no por por dónde llega. Fuera, no depende del servidor: un cortafuegos con estado que solo ve un sentido corta el TCP (el escaneo de puertos, la API); el SNMP (UDP) llega igual. Ver abajo |
| Quien entra desde la red de una secundaria | Llega a la principal por su router y el servidor le contesta directamente por el cable (tiene una IP en su red), sin pasar por el router. Si ese router es un cortafuegos con estado, no entra por TCP (ni el SSH ni la web): lo avisan los dos scripts. Ver abajo |
| `RANGOS_ESCANEO`, `RANGOS_SNMP`, `RANGOS_API` | Tantas redes como haga falta, separadas por espacios: las del cable y las de detrás de las rutas. También van a la guarda de capa 2 |
| La configuración de la red | El bastionado no la toca: las IPs y las rutas siguen donde estén y se ponen al arrancar como siempre. `comprueba_bastionado.sh` mira que cada una de `bastionado.conf` esté puesta y en un fichero de la red (si no, al reiniciar no vuelve) |
| El servidor como router | No: Docker necesita el reenvío de paquetes encendido, pero el cortafuegos no deja cruzar el servidor de una red a otra |

En `bastionado.conf` (con direcciones de documentación: la principal va con su máscara de verdad, una /23 si lo es):

```
IP_PRINCIPAL="192.0.2.10"                                          # sin máscara; vacío si el servidor tiene una sola IP
IPS_SECUNDARIAS="198.51.100.10/25 203.0.113.10/26"                 # con la máscara de su red
RUTAS="203.0.113.128/25:192.0.2.1 198.51.100.128/25:192.0.2.254"   # RED:PUERTA, una por ruta estática
RANGOS_ESCANEO="192.0.2.0/24 198.51.100.0/25 203.0.113.0/26 203.0.113.128/25"
USA_DHCP="no"
```

- `IP_PRINCIPAL` solo con `USA_DHCP="no"` (con DHCP puede cambiar, y el SSH se quedaría escuchando en una IP que ya no
  es del servidor); `IPS_SECUNDARIAS` sin `IP_PRINCIPAL`, tampoco: `aplica_bastionado.sh` para con un ERROR.
- `RUTAS` no pone ninguna ruta: dice cuáles tiene que haber, para comprobarlas. Las pone la configuración de la red.
- `aplica_bastionado.sh` no cambia el SSH ni el cortafuegos si `IP_PRINCIPAL` no es una IP del servidor, si es una IP
  que ha dado un DHCP (`dynamic` en `ip -4 addr`: caduca, el cortafuegos no deja renovarla y el SSH y la web se
  quedarían sin IP; ponerla fija) o si la sesión desde la que se lanza ha entrado por otra (el SSH nuevo ya no la
  dejaría volver a entrar por ella): entrar por la principal. Y avisa, sin parar, de una IP del servidor dada por DHCP
  con `USA_DHCP="no"`, de una IP del servidor que no está en `bastionado.conf`, de una secundaria que no está puesta o
  cuya red no está en `RANGOS_ESCANEO`, de una ruta de `RUTAS` que no está puesta, de un `IP_SERVICIO` distinto de
  `IP_PRINCIPAL`, de la principal, una secundaria o una ruta que no están en la configuración de la red (al reiniciar no
  vuelven: la principal, antes de seguir) y de quien entra (`RED_ADMIN`, `REDES_USUARIOS`...) desde la red de una
  secundaria (abajo). Estos avisos salen al principio («== la red del servidor»), antes de cambiar nada, siempre que
  vayan el SSH o el cortafuegos, también con `--solo ssh`.
- Una secundaria que se pone después de aplicarlo: volver a aplicar el cortafuegos (`--solo cortafuegos --aplicar`),
  que la guarda de capa 2 solo deja salir las IPs que tiene la tarjeta al aplicarlo. Una de `IPS_SECUNDARIAS` que no
  está en la tarjeta no la deja salir (con una errata sería la de otro equipo, que el descubrimiento podría suplantar).
- En el `.env` del inventario, `IP_SERVICIO=192.0.2.10` (la principal) y `actualizar.sh`: Docker publica la web solo
  en ella. Sin él la publica en todas; el cortafuegos la tapa en las secundarias, pero `comprueba_bastionado.sh` avisa.
- Lo que entra al servidor (la administración, el servidor de copias, la monitorización, los usuarios a la web; y el
  perimetral), a la IP principal.
- En los equipos que lee el inventario, las ACL de SNMP y de la API: la IP que el servidor tiene en la red del equipo
  (la secundaria) o, si el equipo está detrás de una ruta, la de la red de la puerta de esa ruta (la principal, en el
  ejemplo). `ip -4 route get IP_DEL_EQUIPO` en el servidor dice cuál: la que va detrás de `src`.

**Quien entra desde la red de una secundaria.** Un puesto de la administración o de un usuario que está en la red de
una secundaria (198.51.100.30, en la de 198.51.100.10/25) llega a la principal por su puerta de enlace, un router; el
servidor tiene una IP en su red y le contesta directamente por el cable, sin pasar por el router (lo decide el núcleo
por sus rutas, con o sin bastionado). Sin el bastionado podía entrar por la secundaria, por el cable; con él, solo por
la principal. Si el router solo reenvía, entra. Si es un cortafuegos con estado (lo normal en el de la organización),
ve empezar la conexión pero no la respuesta, y tira lo siguiente que manda el puesto: el SSH y la web no entran (el
ping suele pasar: no vale para probarlo). Los dos scripts avisan cuando `RED_ADMIN`, `REDES_USUARIOS` (vacío:
cualquiera), `RED_MONITORIZACION`, `RECOGIDA_IP` o `ENTRADA_EXTRA` tienen equipos en la red de una secundaria.
Entonces:

- Probarlo desde uno de esos puestos antes de confirmar el paso 9 (allí dice cómo). La sesión desde la que se aplica
  tiene que haber entrado por la principal (si no, no lo aplica): la de la administración ya lo prueba; los usuarios no.
- Si no entra: que quien lleva ese cortafuegos deje pasar ese tráfico aunque solo vea un sentido (muchos lo permiten
  por regla o por zona), o entrar desde otra red. Que el servidor conteste por el router (rutas por origen: `ip rule`
  con una tabla propia) también lo arregla, pero es configuración de la red, que el bastionado no toca: si se hace, en
  sus ficheros y probándolo antes.
- Lo mismo pasa con lo que empieza el servidor (el escáner, lecturas) hacia un equipo de detrás de una ruta que vuelve
  por otro router: si en el camino hay un cortafuegos con estado que solo ve un sentido, el TCP (el escaneo de puertos,
  la API) no llega y el SNMP (UDP) sí. Es de las rutas de la red, no del servidor.

**Que vuelva al reiniciar.** Las IPs y las rutas, en la configuración de la red del servidor, en uno de estos (lo que ya
use; no mezclarlos). Ifupdown, en `/etc/network/interfaces` (lo de serie en un Debian sin escritorio), una estrofa por
IP (`interfaces(5)`: varias `iface` de la misma tarjeta suman sus direcciones):

```
auto ens18
iface ens18 inet static
    address 192.0.2.10/24
    gateway 192.0.2.1
    # las rutas estáticas: por el cortafuegos y por el otro router
    up ip route add 203.0.113.128/25 via 192.0.2.1
    up ip route add 198.51.100.128/25 via 192.0.2.254
# las secundarias: el mismo número de equipo en cada red del mismo cable
iface ens18 inet static
    address 198.51.100.10/25
iface ens18 inet static
    address 203.0.113.10/26
```

systemd-networkd, en `/etc/systemd/network/10-ens18.network`:

```
[Match]
Name=ens18

[Network]
Address=192.0.2.10/24
Address=198.51.100.10/25
Address=203.0.113.10/26
Gateway=192.0.2.1
LinkLocalAddressing=no
IPv6AcceptRA=no

[Route]
Destination=203.0.113.128/25
Gateway=192.0.2.1

[Route]
Destination=198.51.100.128/25
Gateway=192.0.2.254
```

netplan, en un fichero propio (`/etc/netplan/60-inventario.yaml`, 600 de root):

```
network:
  version: 2
  ethernets:
    ens18:
      dhcp4: false
      dhcp6: false
      accept-ra: false
      addresses: [192.0.2.10/24, 198.51.100.10/25, 203.0.113.10/26]
      routes:
        - to: default
          via: 192.0.2.1
        - to: 203.0.113.128/25
          via: 192.0.2.1
        - to: 198.51.100.128/25
          via: 192.0.2.254
```

(Con NetworkManager: `nmcli connection modify CONEXIÓN +ipv4.addresses 198.51.100.10/25 +ipv4.routes "203.0.113.128/25
192.0.2.1"`.) Y además:

- **cloud-init**: en un servidor de nube, la configuración de la red la puede escribir cloud-init
  (`/etc/netplan/50-cloud-init.yaml`, `/etc/network/interfaces.d/50-cloud-init`) y volver a escribirla, sin las
  secundarias ni las rutas, si cambia la instancia. Se le dice que no la toque con
  `echo 'network: {config: disabled}' | sudo tee /etc/cloud/cloud.cfg.d/99-sin-red.cfg`, y la configuración va a un
  fichero propio. `comprueba_bastionado.sh` avisa si una IP o una ruta solo está en lo de cloud-init.
- **IPv6**: el bastionado lo apaga ([capa 13](#13-el-núcleo)). Una estrofa `iface ... inet6` en ifupdown hace fallar
  `ifup` al arrancar (y lo que venga después en esa tarjeta puede no ponerse): quitarla. En netplan y networkd, lo de
  arriba (`dhcp6: false`, `accept-ra: false`, `LinkLocalAddressing=no`).
- **Que nada lo reescriba**: el bastionado no toca ninguno de esos ficheros; `USA_DHCP="no"` solo hace que el
  cortafuegos no deje salir el DHCP y que la guarda de capa 2 mire la IP de origen.
- **Antes de reiniciar**: con netplan, `sudo netplan try` (vuelve atrás solo si no se confirma); con ifupdown,
  `sudo ifquery ens18` enseña lo que pondrá al arrancar (bajar y subir la tarjeta por SSH corta la sesión: no). Lo que
  dice que vuelve es el reinicio del [paso 13](#13-reinicio-en-una-ventana-de-mantenimiento), con la consola del
  hipervisor a mano.
- **Al arrancar**, sshd espera a la red (`network-online.target`) y, si la IP principal aún no está, se reintenta cada
  10 segundos ([capa 5](#5-ssh)). Lo que hace que `network-online.target` espere a las IPs es
  `ifupdown-wait-online.service` (ifupdown) o `systemd-networkd-wait-online.service` (networkd):
  `systemctl is-enabled` dice si está.

### Una segunda instalación en el mismo servidor

El README permite una segunda instalación en el mismo servidor (otra carpeta, su `COMPOSE_PROJECT_NAME` y sus puertos,
por ejemplo 9080 y 9443). El bastionado se pensó para una: el cortafuegos lee los puertos del `.env` de
`INVENTARIO_DIR` y solo deja salir a la web de esa. Para la segunda:

- Sus puertos, en `PUERTOS_WEB_EXTRA` («9080 9443»); si no, los usuarios no llegan a ella y `comprueba_bastionado.sh`
  da FALLO («publica ..., que no es de los previstos»).
- Su web no sale a ningún sitio (no está en las redes de `compose.override.yaml`): no resuelve nombres por DNS ni hace
  el «Probar» SNMP de un perfil de acceso. Para una instalación de prueba vale así; si tiene que hacerlo, necesita su
  propio `compose.override.yaml` con otra `RED_CONTENEDORES`, que hoy el bastionado no genera.
- Sin el escáner (`COMPOSE_PROFILES` sin `descubrimiento`), como dice `compose.yaml` para una segunda instalación del mismo servidor.

### Qué datos guarda la aplicación y cómo se protegen

| Datos | Dónde | Cómo se protegen |
|---|---|---|
| Inventario de red (segmentos, IPs, MACs, puertos, enlaces, puertos abiertos), máquinas, aplicaciones, licencias, certificados (sin sus claves privadas) | PostgreSQL, en el volumen `postgres` | La base solo escucha en la red «datos» y en 127.0.0.1; solo la ven la web, tareas, lecturas y el descubrimiento. Control de acceso por grupos en la aplicación; historial de cada cambio con quién lo hizo |
| Personas: nombre, login, correo, teléfono, cargo, departamento, qué tienen asignado (datos personales) | PostgreSQL | Lo mismo; solo lo que hace falta para el inventario (minimización). Entran en el registro de actividades de tratamiento de la organización |
| Cuentas de la aplicación | PostgreSQL | Contraseñas con Argon2, 10 caracteres o más; sesiones de 12 horas, cookies solo por HTTPS; 10 intentos por minuto |
| Credenciales SNMP y claves de API de los perfiles de acceso | PostgreSQL, cifradas | Cifradas con `INVENTARIO_CLAVE_CIFRADO` (que no va en las copias; solo la tienen la web, tareas y lecturas, no el descubrimiento); solo se escriben, no se enseñan nunca; de solo lectura en los equipos (la de API, de una cuenta del cortafuegos con solo las peticiones operativas de la API XML; la contraseña de esa cuenta no se guarda) |
| Secretos (`.env`) y clave del certificado | `/srv/inventario` | `.env` 600 de root; clave del certificado 640 (grupo 101, el del proxy: en el servidor ese número puede ser de otro grupo, en Debian 13 `_ssh`; `comprueba_bastionado.sh` da FALLO si tiene cuentas y avisa con su nombre); auditd apunta quién los lee |
| Copias | `/root/backups` y el servidor de copias | Cifradas con la clave pública; la privada, solo para root y con contraseña, y una copia fuera |
| Registros | Diario del sistema y syslog interno | Fuera del servidor en cuanto se escriben |
| En tránsito | | HTTPS (TLS 1.2 y 1.3), SSH, SNMP v3 authPriv cuando el equipo lo admite, LDAPS (si se usa) |

### El DNS

El servidor, la web y el escáner necesitan DNS, pero solo de lo interno: los nombres de los equipos (las zonas
internas) y el DNS inverso de los rangos que escanea (`in-addr.arpa`). Si los DNS de `SERVIDORES_DNS` resuelven
también nombres de internet para la IP del servidor, cualquier proceso (también uno sin root, también la web) puede
sacar información en las preguntas (`datos-robados.dominio-del-atacante.example`) aunque no haya ninguna otra salida.
Por eso:

- En los DNS internos, para la IP del servidor, **sin recursión hacia internet**: una vista sin recursión (BIND), una
  política de recursión por subred cliente (DNS de Windows Server 2016 o más nuevo:
  `Add-DnsServerRecursionScope` y `Add-DnsServerQueryResolutionPolicy`), o una zona de respuesta (RPZ) que solo deje
  las zonas internas. Que tampoco reenvíen a otro DNS las preguntas de esa IP.
- Las zonas internas y las inversas de los rangos, en esos mismos DNS (o con reenvío condicional solo a los internos).
- `comprueba_bastionado.sh` pregunta por `www.debian.org` desde el servidor: si lo resuelve, **FALLO**.
- En el perimetral, la regla 7: DNS solo a los internos.

### Lo que no se puede evitar y cómo se limita

| Lo que no se puede evitar | Cómo se limita |
|---|---|
| **El escáner llega a los segmentos que escanea**: es su trabajo | Solo a `RANGOS_ESCANEO`, solo ping, TCP y SNMP (UDP 161), solo como root (ningún otro usuario del servidor), y lo mismo en el perimetral. Marcar «Excluir del descubrimiento» en los equipos delicados |
| **El descubrimiento puede fabricar tramas** (NET_RAW: ARP para el escáner, pero también cualquier otra), que no pasan por las cadenas de IP del cortafuegos; sin más, tendría ida y vuelta con cualquier IP | La guarda de capa 2: solo con la MAC y la IP del servidor y solo hacia las redes de `bastionado.conf` (con `REDES_USUARIOS` vacío, cualquier IP: entonces lo para el perimetral). DAI o seguridad de puerto en el switch del servidor |
| **El descubrimiento ve el tráfico de los puentes de Docker**, también el HTTP entre el proxy y la web (contraseñas y cookies de quien entra) | Contenedor de solo lectura, con un solo permiso; lo que haga hacia fuera lo para la guarda de capa 2. TLS entre el proxy y la web: [Pendiente](#pendiente) |
| **La cuenta de la base de la web y del descubrimiento es superusuario de PostgreSQL** (la que crea la imagen oficial) | Su contraseña solo está en el `.env` (600 de root); la base no sale a ningún sitio y corre sin root ni permisos; cada conexión y cada cambio de estructura o de configuración van al syslog. Una cuenta sin superusuario para la aplicación: [Pendiente](#pendiente), lo primero |
| **El descubrimiento tiene los secretos de la aplicación** (el mismo `.env`) | Contenedor de solo lectura, con un solo permiso, sin salida a internet. Separar sus secretos de los de la web es un cambio de la aplicación ([Pendiente](#pendiente)) |
| **Las credenciales SNMP están en el servidor** (cifradas) | Solo lectura (una vista RO, v3 authPriv), con ACL en cada equipo para la IP del servidor: con ellas no se cambia nada en ningún equipo |
| **El DNS**: es la única salida que tienen todos (la web, el descubrimiento y cualquier usuario del servidor). Si los DNS internos resuelven nombres de internet, se puede sacar información escondida en las preguntas (túnel DNS) | Que los DNS que usa este servidor **no resuelvan internet para su IP** ([El DNS](#el-dns)); `comprueba_bastionado.sh` da **FALLO** si resuelve `www.debian.org` |
| **El escaneo de puertos llena la tabla de conexiones** (conntrack) si se piden muchos puertos en muchos equipos | Limitar «Puertos que busca el escáner» en Ajustes; si hace falta, subir `net.netfilter.nf_conntrack_max` |
| **Quien administra el servidor (root) puede con todo en el servidor** | Lo que hace queda fuera (syslog), AIDE, las copias fuera, y nada en el servidor da acceso a otros equipos |
| **Quien es superusuario de la aplicación ve todo el inventario** | Es organizativo: pocos superusuarios, grupos para lo demás, y el historial de cambios |

## Correspondencia con el ENS (RD 311/2022, anexo II)

Orientativa: qué medidas del anexo II cubre lo que hay aquí. La declaración de aplicabilidad, con la categoría del
sistema, la hace el responsable de seguridad.

| Medida | Qué pide (resumido) | Cómo se cubre aquí | Dónde se ve |
|---|---|---|---|
| op.pl.2 Arquitectura de seguridad | Documentar el sistema, sus flujos y sus líneas de defensa | Este documento: componentes, flujos, capas | Este documento |
| op.acc.1 Identificación | Cada usuario, una identidad única | Cuentas personales en el servidor y en la aplicación; una clave SSH por persona | `comprueba` (Cuentas) |
| op.acc.2 Requisitos de acceso | Acceso solo a lo autorizado | `AllowGroups`, SSH solo desde administración, la web solo desde usuarios, grupos de la aplicación | Cortafuegos, SSH |
| op.acc.3 Segregación de funciones | Separar quién administra, quién opera, quién audita | Administración del servidor (sudo), de la aplicación (superusuarios), recogida de copias (solo lectura); nadie en el grupo docker | Cuentas y sudo |
| op.acc.4 Gestión de derechos de acceso | Mínimo privilegio | Contenedores sin root ni permisos (salvo NET_RAW), sudo con contraseña, SNMP y LDAP de solo lectura | Contenedores, `comprueba` |
| op.acc.6 Autenticación (usuarios de la organización) | Mecanismos robustos; doble factor según categoría | SSH solo con clave; contraseñas de la aplicación con Argon2. Doble factor: [Pendiente](#pendiente) | SSH |
| op.exp.1 Inventario de activos | Inventario actualizado | El propio inventario; este documento lista los componentes del servidor | |
| op.exp.2 Configuración de seguridad | Configuración segura antes de producción | `aplica_bastionado.sh`: cortafuegos, SSH, sudo, núcleo, Docker, contenedores | Las plantillas |
| op.exp.3 Gestión de la configuración de seguridad | Mantenerla y controlar sus cambios | Configuración en git (genérica) + `bastionado.conf`; `comprueba_bastionado.sh`; AIDE; auditd | `comprueba`, AIDE |
| op.exp.4 Mantenimiento y actualizaciones de seguridad | Parches a tiempo | `unattended-upgrades` diario desde la réplica; imágenes del pipeline con sus exámenes; `carga_imagenes.sh` | Actualizaciones |
| op.exp.5 Gestión de cambios | Cambios planificados y reversibles | `aplica` enseña lo que cambia antes; copia de lo anterior; a prueba con vuelta atrás automática; `deshace_bastionado.sh` | `/var/backups/bastionado` |
| op.exp.6 Protección frente a código dañino | Prevenir, detectar y reaccionar | Sin salida a internet (tampoco por tramas hechas a mano ni por el proxy de paquetes), contenedores de solo lectura y sin privilegios, imágenes examinadas (Trivy) y preparadas por su digest, AIDE | |
| op.exp.7 Gestión de incidentes | Detectar y responder | Alarmas en el syslog (`bastionado-salida`...), registros fuera del servidor, copias fuera | Registros |
| op.exp.8 Registro de la actividad | Registrar la actividad de usuarios y del sistema | auditd, sudo, SSH (VERBOSE), cortafuegos, contenedores, la base (conexiones y cambios de estructura y de configuración) y el historial de la aplicación, con la hora de los NTP internos, al syslog interno | Auditoría, registros |
| op.exp.10 Protección de claves criptográficas | Proteger las claves | `.env` 600 root, clave del certificado 640 (y quién tiene el grupo 101), clave privada de las copias con contraseña y una copia fuera, credenciales SNMP cifradas | `comprueba` (Secretos) |
| op.mon.1 Detección de intrusión | Herramientas de detección | Lo que tira el cortafuegos (también la guarda de capa 2: `bastionado-l2`), auditd, AIDE y los cambios de estructura de la base, al syslog; el latido cada 15 minutos para ver que el servidor no se ha callado; «bastionado: FALLO» si el cortafuegos no carga | Registros |
| op.mon.3 Vigilancia | Vigilancia continua del sistema | `comprueba_bastionado.sh` periódico y las alarmas del syslog | `comprueba` |
| mp.com.1 Perímetro seguro | Cortafuegos que separe y controle | Perimetral + el del servidor (con la guarda de capa 2 en cada tarjeta), con política drop y registro; si no carga, Docker no arranca | Cortafuegos |
| mp.com.2 Protección de la confidencialidad | Cifrar lo que viaja | HTTPS (TLS 1.2/1.3), SSH, SNMP v3 authPriv, LDAPS | |
| mp.com.3 Integridad y autenticidad | Que no se altere lo que viaja | TLS, SSH, SNMP v3 con autenticación, paquetes firmados por Debian | |
| mp.com.4 Separación de flujos | Segmentar | Usuarios / administración / rangos escaneados / servicios internos; redes «frontal» y «datos»; salida por contenedor | Cortafuegos, contenedores |
| mp.info.1 Datos personales | Cumplir la normativa de protección de datos | Solo los datos necesarios, control de acceso, copias cifradas | Datos que guarda |
| mp.info.6 Copias de seguridad | Copias que permitan recuperar | Diarias, cifradas, recogidas desde fuera sin sobrescribir las ya recogidas, con procedimiento de restauración | Copias |
| mp.s.2 Protección de servicios y aplicaciones web | Proteger la aplicación web | Proxy con TLS, límite de intentos al entrar, cabeceras de seguridad, sin modo de depuración; los exámenes del pipeline | |
| mp.s.4 Protección frente a la denegación de servicio | Que no se caiga por saturación | Límite de intentos, memoria y procesos por contenedor, syncookies | Contenedores, núcleo |
| mp.sw.2 Aceptación y puesta en servicio | Comprobar antes de poner en servicio | El pipeline (sus exámenes) y `comprueba_bastionado.sh` el día de la puesta en servicio | |

## Cómo se ha probado

**Dónde.** En un Debian 13 (trixie) de prueba: un contenedor con systemd 257 como un servidor, el Docker de Debian
(26.1.5, con Docker Compose 2.26.1), nftables 1.1.3, OpenSSH 10.0, sudo 1.9.16, rsyslog, chrony y AIDE, con su propia
red (las reglas se cargan ahí, sin tocar el cortafuegos del equipo en el que corre). Dentro, una red de pruebas con un
espacio de red (netns) por equipo, todo con direcciones de documentación:

| Equipo | Dirección | Qué tiene |
|---|---|---|
| Servidor | 192.0.2.10 y 198.51.100.10, salida por 192.0.2.1 | El inventario |
| «Internet» | 1.1.1.1, 8.8.8.8, 9.9.9.9 y 203.0.113.50, detrás del router | 80, 443 y 53 abiertos: si se llega, se ve |
| Servicios internos | 192.0.2.53 DNS, .123 NTP, .60 syslog, .80 réplica, .89 LDAP | Cada uno, el suyo |
| Administración | 192.0.2.20 (`RED_ADMIN` 192.0.2.16/28) | El PC de administración |
| Usuario | 198.51.100.200 (`REDES_USUARIOS` 198.51.100.128/25) | Un puesto de usuario |
| Ajeno | 192.0.2.150 | Ni administración ni usuarios |
| Equipos escaneados | 198.51.100.20 y .21, en el segmento del servidor (ARP); 203.0.113.130, en otro detrás del router (ping) | TCP 22, 80 y 443 y SNMP (simulado) |
| Servidor de copias | 192.0.2.40 | Su clave para recogerlas |

El inventario completo: las imágenes construidas de este repositorio (la aplicación y el proxy) y la de postgres:17,
llevadas al servidor con `carga_imagenes.sh` desde un Docker 29 (con el almacén de imágenes de containerd); los perfiles
web, proxy y descubrimiento; la base con datos y una cuenta. Primero sin bastionado y después con él, lanzado como en el
servidor: por SSH desde la administración y con `sudo` (las partes que se pueden probar en un contenedor: abajo).

| Prueba | Sin bastionado | Con bastionado |
|---|---|---|
| Servidor (como root y como un usuario sin privilegios) → «internet»: TCP 80 y 443, DNS, ping | Sale | **No sale** |
| Servidor → DNS, NTP, syslog y réplica internos | Sale | Sale |
| Servidor → LDAP | Sale | **No** (solo la web) |
| Servidor y descubrimiento → equipos escaneados (TCP 22, 80 y 443, SNMP, ping), en su segmento y detrás del router | Sale | Sale |
| Servidor → el PC de administración, un equipo ajeno, el servidor de copias | Sale | **No sale** |
| Web → «internet» | Sale | **No sale** |
| Web → DNS interno, LDAP, SNMP de un equipo | Sale | Sale |
| Web → NTP, syslog, réplica, SSH de un equipo escaneado | Sale | **No sale** |
| Base y proxy → nada de fuera (tampoco DNS ni SNMP) | Sale | **No sale** |
| Proxy → base (5432) | Llega | **No llega** |
| Un contenedor cualquiera en la red por defecto de Docker → fuera | Sale | **No sale** |
| Administración → SSH, ping | Entra | Entra |
| Administración → web | Entra | No (en la prueba no está en `REDES_USUARIOS`) |
| Usuario → web (443; el 80 manda a https) | Entra | Entra, y se entra con la cuenta y se ven las páginas |
| Usuario → SSH, ping | Entra | **No** |
| Ajeno, equipo escaneado → SSH, web, base (5433), Docker (2375) | Entra o llega | **No** |
| Servidor de copias → SSH | Entra | Solo `rrsync` de lectura |
| El escáner: ARP en su segmento y ping en el de detrás del router | 7 IPs vivas | 7 IPs vivas |
| Los contenedores | En marcha | «healthy», sin root (salvo el descubrimiento), solo lectura, con límites |

Y además:

- `aplica_bastionado.sh` sin `--aplicar` no cambia nada: la huella de `/etc`, `/srv/inventario`, `/usr/local`, el
  cortafuegos, las cuentas, los servicios y Docker, antes y después, iguales. Lo mismo `deshace_bastionado.sh` sin
  `--aplicar`. Y lanzado dos veces, la segunda: «Nada que cambiar».
- **La vuelta atrás**: sin confirmar, a los `MINUTOS_CONFIRMAR` (2 en la prueba) el temporizador quita el cortafuegos
  (la primera vez) o vuelve a las reglas confirmadas de antes (al cambiar algo, por ejemplo la IP del servidor de
  copias), y lo apunta («Sin confirmar en 2 minutos...»). Mientras está a prueba, el SSH ya solo entra desde la
  administración. `--confirmar` desde la sesión en la que se aplicó (también multiplexada) se rechaza; desde una
  sesión SSH nueva se queda y se carga al arrancar.
- **Reinicio** (del «servidor» con systemd): el cortafuegos se carga antes que Docker, los contenedores vuelven solos,
  la web y el escáner siguen bien.
- `actualizar.sh` después del bastionado, sin internet: las imágenes salen «Skipped» (`pull_policy: never`), y hace la
  copia, las migraciones y el arranque.
- Más tarde, **el paso a PostgreSQL 19** (de la 17, con `cambia_postgres.sh`) con la base bastionada (999, solo
  lectura, sin permisos, con su IP fija en «datos») y el Docker Compose de Debian (2.26): la base nueva arranca sin red
  al lado de la de antes (con la misma IP fija chocarían) y los datos llegan enteros.
- **SSH**: con clave entra; con contraseña y como root, no; el reenvío (`ssh -W`) se rechaza; sale el aviso.
- **La recogida de copias**: el servidor de copias se lleva solo las cifradas (no un `.dump` en claro que había al
  lado), no puede lanzar ninguna orden ni subir nada, y con la misma clave desde otra IP no entra.
- `--ventana`: abre solo esa salida y solo al servidor (los contenedores siguen sin salir), se cierra sola a su hora y
  `--ventana 0` la cierra antes.
- `deshace_bastionado.sh --aplicar`: los ficheros y las cuentas como estaban, sin la tabla, y el inventario en marcha.
- Al syslog interno llegan el sistema, SSH, sudo (con la orden), los contenedores (los accesos al proxy, la web) y la
  línea de prueba de `comprueba`. La hora: chrony llega al NTP interno («Reach 377»).
- `comprueba_bastionado.sh`: 88 OK; el único FALLO (auditd) y los avisos del núcleo son de lo que no se puede probar en
  un contenedor (abajo).
- Lo generado, también en Debian 12: `nft -c` (nftables 1.0.6), `sshd -t` (OpenSSH 9.2) y `visudo -c`.
- shellcheck no encuentra nada (tampoco de estilo) en los scripts del bastionado.

**Lo que falló en la prueba y se ha arreglado:**

1. `--aplicar` se paraba a medias, después de auditd: en Debian 12 y 13 `auditd.service` no tiene «reload» y el script
   se cortaba antes de Docker, los contenedores, el SSH y el cortafuegos. Ahora auditd lee lo nuevo con la señal HUP
   (o se arranca), y un servicio que no se deja recargar es un AVISO, no un corte.
2. Al crear otra vez los contenedores, el script se paraba con la web caída: `docker compose config --networks` no
   existe en el Docker Compose de Debian (2.26). Ahora las redes se leen de `docker compose config`.
3. La comprobación de que la sesión viene de la administración no funcionaba con `sudo`, que quita `SSH_CONNECTION`: el
   cortafuegos se aplicaba desde una IP de fuera de `RED_ADMIN` sin avisar (lo salvaba la vuelta atrás). Ahora la
   dirección se busca en los procesos de la sesión.
4. `deshace_bastionado.sh --aplicar` dejaba el inventario parado: al volver a un `daemon.json` sin live-restore, el
   reinicio de Docker para los contenedores y no vuelven solos. Ahora se crean otra vez también si están parados (y
   lo mismo en `aplica_bastionado.sh`).
5. `carga_imagenes.sh` rechazaba imágenes buenas si el puesto tiene un Docker con el almacén de containerd (Docker
   Desktop, Docker 29): el identificador cambia. Ahora compara las capas.
6. En el syslog interno, los registros de los contenedores llegaban como «docker», sin el nombre del contenedor.
7. `--ventana`: una salida mal escrita después de una buena dejaba la buena abierta sin temporizador que la cerrara.
8. shellcheck: `inactividad.sh` sin la shell declarada (un «error» para el examen del pipeline) y avisos de estilo.

**Lo que encontró el ensayo general del cambio** (en un Debian 13.8 de prueba como el servidor de verdad: Docker
26.1.5, Docker Compose 2.26.1, 2 CPU y 7,5 GB sin swap, con cloud-init y su regla NOPASSWD) **y se ha arreglado**,
probado otra vez en un contenedor igual, con el inventario en marcha (los cinco contenedores) y el bastionado de las
partes cuentas, sudo, docker, compose, ssh y cortafuegos:

9. El paso 8 se paraba con el Docker Compose de Debian: la plantilla del override repetía en la base el `security_opt`
   de `compose.yaml` («services.db.security_opt array items[0,1] must be unique»), y se veía después de reiniciar
   Docker, con los contenedores «healthy» pero sin el override. Ahora el override no repite nada de `compose.yaml` (lo
   mira una prueba) y se comprueba antes de cambiar nada: con la plantilla de antes, para sin tocar `daemon.json`; con
   la de ahora, «Hecho (avisos: 0)», los cinco «healthy» y la base como 999, sin ningún permiso (`CapAdd` vacío,
   `CapEff` 0), de solo lectura y con no-new-privileges.
10. Una cuenta sin root llegaba a la base en `127.0.0.1:PUERTO_BD` (con `"userland-proxy": false`, el DNAT de Docker
    deja el paquete con `oif lo`, y `oif "lo" accept` iba antes que la regla de root). Ahora la que lo tira va antes:
    `nobody` y el 10001 no llegan («timed out»); root (también `psql`) y el descubrimiento, sí. Con el cortafuegos de
    antes, `nobody` llegaba (la base contestaba).
11. `comprueba_bastionado.sh` daba un FALLO falso con la redirección: `docker ps` junta 8443 y 8444 en un rango
    (`0.0.0.0:8443-8444`). Ahora mira cada puerto del rango.
12. La regla NOPASSWD de cloud-init: se avisaba, pero no había cómo quitarla sin riesgo, y el paso 7 decía que
    `sudo -k; sudo true` pedía la contraseña (con la regla, no la pide). Ahora la quita la parte `sudo`, a prueba
    ([capa 6](#6-cuentas-y-sudo)). Probado: con la cuenta sin contraseña no la quita y dice cómo ponerla; sin confirmar,
    vuelve sola a los 2 minutos (con el SSH y el cortafuegos); desde una sesión SSH nueva, sin contraseña sudo no deja,
    con otra tampoco, y con la suya se confirma. Con `99-bastionado.cfg`, `cloud-init single` de `users_groups` y `ssh`
    (como en una instancia nueva) no crea ninguna cuenta ni cambia las claves SSH; sin él, vuelve la regla para la
    cuenta por defecto (con la contraseña bloqueada) y las claves cambian, y `comprueba_bastionado.sh` lo da por FALLO.
13. Las copias diarias salían con 644 (`UMask=0077` y `umask 077`), y `copia_bd.sh FICHERO` contaba las de otra
    carpeta.
14. Los pasos 4 y 6 usaban `nft` y `sysctl` sin `sudo` (no están en el `PATH` de una cuenta normal), y la vuelta atrás
    de un paso, `sudo ls .../2*`, que con la cuenta del administrador no expande el patrón: `R` salía vacía y no hacía
    nada.
15. Lo de las revisiones de la guía, probado en el mismo Debian 13 (Docker 26.1.5, Compose 2.26.1, systemd):
    - Un reinicio con algo a prueba lo dejaba como confirmado (la señal en `/run` y el temporizador se perdían; el SSH
      nuevo y el sudoers sin la regla, no). Ahora la señal está en `/var/lib/bastionado` y
      `bastionado-vuelta-arranque.service` lanza la vuelta atrás al arrancar, antes que el SSH: con el SSH y la regla
      NOPASSWD a prueba, y con el SSH y el cortafuegos, tras reiniciar vuelven el `sshd_config.d` y la regla de antes y
      no queda ni el cortafuegos a prueba ni la señal; el registro dice «El servidor se ha reiniciado sin confirmar».
      La vuelta atrás quita también las unidades del cortafuegos que trajo ese `--aplicar` (si no, el siguiente las
      daba por puestas y no las guardaba en su carpeta).
    - La vuelta atrás de un paso: la del paso 9 «solo el SSH» borraba también las unidades del cortafuegos (todo lo de
      la carpeta) y, al reiniciar, Docker no arrancaba; y la copia de toda la carpeta dejaba `/etc/audit` a 755. Ahora
      `deshace_bastionado.sh --carpeta R [--solo PARTE]`, fichero a fichero: deshecho solo el SSH del paso 9, el
      cortafuegos sigue y se carga al reiniciar; deshecho el cortafuegos, se va entero y Docker arranca sin él;
      deshecho el paso 7, `/etc/audit` sigue a 750; deshecho el paso 8, los cinco contenedores vuelven sin el override
      y sin sus redes.
    - sudo sin contraseña que no dice `NOPASSWD` en `/etc/sudoers.d` (`Defaults:admin1 !authenticate`, o una regla en
      un `@include /etc/sudoers.local`): `comprueba` daba «sudo siempre con contraseña». Ahora FALLO con lo que dice
      `sudo -l -U`, y `aplica` avisa.
    - `RED_CONTENEDORES` fuera de `DOCKER_REDES`: la base quedaba fuera de `@redes_docker` y cualquier usuario volvía a
      llegar a ella por 127.0.0.1. Ahora `aplica` para con un ERROR y, además, `RED_CONTENEDORES` va en el conjunto.
    - Una copia en claro con nombre oculto (`/root/backups/.inventario.sql`) no daba FALLO: solo se deja fuera el
      `.bloqueo` de `copia_bd.sh`.

**Un servidor con varias IPs y rutas estáticas** ([arriba](#un-servidor-con-varias-ips-y-rutas-estáticas)), con
[`prueba_varias_ips.sh`](../docker/servidor/bastionado/prueba_varias_ips.sh) (núcleo 6.18, nftables 1.0.9; lo lanza
también `nucleo/tests_bastionado.py` si las pruebas corren como root): en espacios de red, un «switch» con el servidor
(la principal 192.0.2.10/24 y las secundarias 198.51.100.10/25 y 203.0.113.10/26 en la misma tarjeta, rutas a
203.0.113.128/25 por el cortafuegos y a 198.51.100.128/25 por otro router), la administración, un usuario en la red de
la principal y otro en la de una secundaria (su puerta es el cortafuegos), un equipo de una red secundaria, un equipo
detrás del cortafuegos que vuelve por el otro router y, detrás del servidor, la web publicada en el 443 de todas sus
IPs (como con `IP_SERVICIO` vacío; como Docker, solo lo que va a una IP del servidor) y lecturas, con masquerade como
Docker. El bastionado se genera dentro del servidor y se cargan el cortafuegos y la guarda de capa 2. Cada equipo
contesta con su nombre, y la prueba mira que conteste el que tiene que contestar (no otro que lo coja por el camino):

| Prueba | Resultado |
|---|---|
| Administración → SSH en la IP principal / en una secundaria | Entra / **no** |
| Usuario → la web (443) en la IP principal / en una secundaria | Entra / **no** |
| Usuario → SSH; un equipo de la red secundaria → SSH en la secundaria | **No** |
| Usuario de la red de una secundaria → la web en la IP principal, por el cortafuegos / en la secundaria | Entra / **no** |
| Escáner (root) → un equipo de la red secundaria, desde la secundaria, también sin caché ARP | Llega, y el equipo aprende la MAC del servidor por ARP |
| Escáner (root) → el equipo detrás del cortafuegos, que vuelve por el otro router (ruta asimétrica), desde la principal y desde una secundaria | Llega |
| Lecturas → SNMP de un equipo de la red secundaria y del de detrás del cortafuegos; la API (443) del de detrás del cortafuegos | Llega (la contesta él, no la web del servidor) |
| Lecturas → SSH del equipo de detrás del cortafuegos | **No** |
| ARP hecho a mano (como arp-scan) desde la principal y desde cada secundaria / desde una IP que no es del servidor | Sale / **no** (la guarda: «No buffer space available») |
| Con el cortafuegos de la prueba **con estado**: usuario → la web; lecturas → SNMP del de detrás del cortafuegos | Llega |
| Con el cortafuegos **con estado**: usuario de la red de una secundaria → la web; escáner → TCP al de detrás del cortafuegos que vuelve por el otro router | **No**: lo de [Quien entra desde la red de una secundaria](#un-servidor-con-varias-ips-y-rutas-estáticas), de la red y no del servidor |

Con `IP_PRINCIPAL` vacío, el SSH y la web contestan también en la secundaria y la prueba da esos MAL: mira lo que
tiene que mirar. Lo mismo si la API de detrás del cortafuegos no escucha: da MAL (antes de que cada equipo contestara
con su nombre, la cogía la web del servidor y daba «bien»). Las pruebas de `nucleo/tests_bastionado.py` miran además
las reglas generadas, que `nft -c` las acepta (como root), lo que no vale en `bastionado.conf` (una IP con máscara,
`IP_PRINCIPAL` con DHCP, secundarias sin principal, una ruta sin puerta), que no se aplica el SSH ni el cortafuegos con
una `IP_PRINCIPAL` que ha dado un DHCP, los avisos (la principal fuera de la configuración de la red, quien entra desde
la red de una secundaria) y cómo se encuentran las IPs y las rutas en los ficheros de ifupdown, networkd, netplan y
NetworkManager. Lo que no se ha probado es el arranque de verdad: sshd con `ListenAddress` antes de que esté la IP
(la unidad de `ssh.service.d` lo reintenta) y que la configuración de la red de cada sistema vuelva: en el servidor,
el [paso 13](#13-reinicio-en-una-ventana-de-mantenimiento).

**Lo que no se puede probar en un contenedor, y cómo se prueba en el servidor:**

| Qué | Por qué no en la prueba | En el servidor |
|---|---|---|
| auditd y sus reglas | La auditoría del núcleo no funciona dentro de un contenedor | `sudo augenrules --load; sudo auditctl -l \| wc -l` (más de 20); `sudo cat /srv/inventario/.env >/dev/null` y `sudo ausearch -k inventario_secretos -i \| tail` lo enseña |
| Los ajustes del núcleo (`sysctl`) | Los `kernel.*` y `fs.*` son del núcleo, compartido con el equipo de la prueba. Se pusieron solo los `net.ipv4.*` (que son de cada red) y todo siguió funcionando | `comprueba_bastionado.sh`, apartado «Núcleo»: todo OK |
| El registro de lo que tira el cortafuegos (`bastionado-salida`...) | El núcleo no apunta lo que se tira en un espacio de red que no es el principal | En el servidor, `curl -m 3 https://1.1.1.1` (no sale) y `sudo journalctl -k \| grep bastionado-salida` (sale, con el UID); también en el syslog interno |
| Que chrony ponga el reloj en hora | La prueba no podía cambiar el reloj del equipo | `chronyc tracking` y `timedatectl` («System clock synchronized: yes») |
| Actualizaciones desde la réplica de verdad | La réplica de la prueba estaba vacía | `sudo apt-get update` sin errores y `sudo unattended-upgrade --dry-run -d` |
| Un reinicio de la máquina | Se reinició el contenedor con systemd | Reiniciar en una ventana de mantenimiento y pasar `comprueba_bastionado.sh` |
| El perimetral, el switch (DAI) y la consola del hipervisor | Están fuera del servidor | Desde un puesto de usuario, uno de administración y uno ajeno, las pruebas de la tabla de arriba (`nc -zv SERVIDOR 22`, `curl -k https://SERVIDOR/`) |
| SNMP y LDAP de verdad | Simulados: se probó que se llega al puerto | «Probar» un perfil de acceso en la aplicación |
| La guarda de capa 2 en el núcleo del servidor (6.1 en Debian 12, 6.12 en Debian 13) | Se probó en otro núcleo (6.18) y con el nftables de Debian 12 (1.0.6) solo `nft -c` | [Paso a paso](#paso-a-paso-para-aplicarlo-hoy), pasos 4 y 9: `nft -c`, y una trama con otra MAC no sale |
| IPv6 apagado | El núcleo de la prueba no tiene IPv6 | `ip -6 addr` sin direcciones globales; `comprueba_bastionado.sh`, «Núcleo» |
| Varias IPs y rutas estáticas, al reiniciar | Espacios de red: se probó el cortafuegos y la guarda, no el arranque | [Paso 13](#13-reinicio-en-una-ventana-de-mantenimiento): las IPs y las rutas vuelven, sshd escucha solo en la principal; `comprueba_bastionado.sh`, «La red del servidor» |
| Docker no arranca sin el cortafuegos (al reiniciar) | Sin systemd en esa prueba: se probó la condición con y sin la tabla | Reiniciar en una ventana de mantenimiento: arranca todo; `systemctl cat docker` enseña `bastionado.conf` |
| El latido y las alarmas en el SIEM | No hay SIEM en la prueba | En el SIEM: «bastionado: latido» cada 15 minutos y las reglas de [Qué vigilar](#8-registros) |
| El proxy de paquetes (si `APT_MODO="proxy"`) | No hay apt-cacher-ng en la prueba | `curl -x "$APT_PROXY_URL" http://example.org/x.deb` falla (403); `comprueba_bastionado.sh` lo prueba |

### La auditoría independiente (segunda vuelta)

Un auditor independiente atacó el bastionado como lo haría la web comprometida, el descubrimiento comprometido, un
usuario sin privilegios y un agente, con y sin root, con el cortafuegos generado desde `bastionado.conf.ejemplo` y
cargado en espacios de red propios. Lo que encontró y lo que se ha hecho (las pruebas nuevas, también en espacios de
red, con direcciones de documentación):

| Gravedad | Lo que encontró | Qué se ha hecho | Cómo se ha comprobado |
|---|---|---|---|
| Alta | Cualquier proceso del servidor, de cualquier usuario, llegaba a SSH, SMB, RDP, WinRM, SNMP y ping de todos los equipos escaneados: las reglas del escáner no miraban quién conecta | Las reglas del escáner, de los contenedores, del registro y de los paquetes, solo para root (`meta skuid 0`; los paquetes, también `_apt`). `comprueba_bastionado.sh` lo prueba con un usuario sin root (SNMP a un equipo, la réplica, la base) y mira las reglas | nobody y 10001 ya no llegan a 22, 445, 3389, 5985 ni 161 de un equipo escaneado ni a un «contenedor»; root sí; `_apt` llega a la réplica y no a los equipos. La comprobación nueva da FALLO con las reglas de antes y OK con las nuevas |
| Alta | El descubrimiento (NET_RAW) fabrica tramas que no pasan por el cortafuegos: ida y vuelta con cualquier IP, también suplantando la de origen o por ARP; y escucha el HTTP entre el proxy y la web. Este documento lo rebajaba a «tramas de capa 2 (ARP)» y decía «ningún contenedor sale a internet» | La guarda de capa 2 en cada tarjeta, a prueba y con vuelta atrás como el resto del cortafuegos. Corregido el documento. Lo de escuchar, documentado; TLS entre el proxy y la web, en [Pendiente](#pendiente) | Tramas a 1.1.1.1 (con y sin `PACKET_QDISC_BYPASS`), con la IP de otro equipo y ARP con otra IP: no salen (las tira la guarda: «No buffer space available»); a un equipo escaneado y el ARP propio, salen y vuelven. Con el nftables de Debian 12, `nft -c` acepta las dos tablas. Falta en el núcleo del servidor |
| Media | La cuenta de la base de la web y del descubrimiento es superusuario de PostgreSQL (`COPY ... FROM PROGRAM`, `ALTER SYSTEM`), sin rastro fuera | La base apunta conexiones y cambios de estructura y de configuración, que van al syslog. Documentado el riesgo. La cuenta sin superusuario no se hace hoy: toca `compose.yaml`, `actualizar.sh`, las copias y la restauración ([Pendiente](#pendiente), lo primero) | postgres:17 endurecido como en el override: en su registro salen «connection authorized» y «statement: ALTER SYSTEM ...» |
| Media | Con `rsync -a`, un root del servidor sustituye por basura las copias ya recogidas | `--ignore-existing --exclude='.*'` en la orden de recogida; instantáneas o WORM y avisos en el servidor de copias | La auditoría: con `--ignore-existing` se conserva la buena |
| Media | El proxy de paquetes (o un registro con réplica abierta) es una salida a internet para cualquier usuario | Solo root y `_apt` llegan a él; recomendada la réplica; la configuración segura de apt-cacher-ng y su prueba en `comprueba_bastionado.sh`; el registro, solo con las imágenes del pipeline | La regla: nobody no llega a la réplica, `_apt` sí. Un apt-cacher-ng de verdad, no (no hay en la prueba) |
| Media | El DNS es la salida de todos y `comprueba` solo avisaba | `comprueba_bastionado.sh` da FALLO si resuelve internet; [El DNS](#el-dns); la lista de comprobación y la regla 7 del perimetral | Es una comprobación del servidor de verdad |
| Media | Puertos fijos en el código (80 y 443, 161): otros puertos del `.env`, una segunda instalación o un perfil SNMP en otro puerto no funcionaban | Los puertos de la web se leen del `.env`; `PUERTOS_WEB_EXTRA` y `PUERTOS_SNMP`; lo mismo en `comprueba`; [Una segunda instalación](#una-segunda-instalación-en-el-mismo-servidor) | Generado con `PUERTO_HTTPS=9443` en el `.env`: el cortafuegos deja 80 y 9443 |
| Baja | Un root para rsyslog y auditd y nadie se entera | El latido cada 15 minutos y la regla del SIEM; «el silencio» en Qué vigilar. `-e 2` en auditd sigue en Pendiente (hasta que las reglas no cambien: con él, `aplica` no podría cargarlas sin reiniciar) | `systemd-analyze verify` de las unidades (systemd 252 de Debian 12) |
| Baja | Si el cortafuegos no carga al arrancar, Docker arranca igual, abierto | Docker no arranca sin la tabla (falla cerrado) y el fallo se apunta como crítico | La condición de Docker, con y sin la tabla; las unidades, con `systemd-analyze verify`. Falta el reinicio del servidor |
| Baja | IPv6: el servidor acepta anuncios de router de cualquiera; la vecindad sale a cualquier destino | IPv6 apagado en el núcleo; la vecindad, solo del enlace local; la guarda no deja salir IPv6 | `nft -c`. El núcleo de la prueba no tiene IPv6: falta en el servidor |
| Baja | La «huella comprobada» de las imágenes viaja con el fichero; se bajan por etiqueta; el pipeline no firma | `carga_imagenes.sh` prepara por digest (y avisa si no lo tiene); este documento dice lo que protege cada cosa. Firmar, en Pendiente | Con un registro local: por digest, bien; con un digest que no es, falla; sin digest, avisa; en el servidor, enseña el digest con el que se preparó |
| Baja | La clave del certificado la lee el gid 101, que en Debian 13 es `_ssh` | `comprueba_bastionado.sh`: FALLO si el gid 101 tiene cuentas, AVISO con su nombre. Un gid propio para el proxy, en Pendiente (toca `actualizar.sh`) | Es una comprobación del servidor de verdad |
| Baja | No había forma de dejar entrar al agente de monitorización | `ENTRADA_EXTRA` (y sus redes, en la guarda de capa 2) | 192.0.2.70 llega al 10050; un equipo ajeno no; la administración, solo al 22 |

## El día que se aplica

### Antes

1. Rellenar `bastionado.conf` (en un PC, a partir del ejemplo) con las IPs de verdad: red de administración, redes de
   usuarios, rangos que escanea el inventario (los segmentos con «Escanear»), switches, DNS, NTP, syslog, réplica. Con
   varias IPs en el servidor, la principal, las secundarias y las rutas estáticas (`ip -4 -br addr` y `ip -4 route` en
   el servidor): [Un servidor con varias IPs y rutas estáticas](#un-servidor-con-varias-ips-y-rutas-estáticas). Que
   cada IP y cada ruta estén en la configuración de la red (que vuelvan al reiniciar), la principal fija (no de DHCP),
   sin `iface ... inet6`, y, en el `.env` del inventario, `IP_SERVICIO` con la principal. Si hay puestos de la
   administración o de usuarios en la red de una secundaria, preguntar a quien lleva el cortafuegos de esa red si deja
   pasar lo que vuelve por otro camino (o tener a mano uno de esos puestos para probarlo en el paso 9).
2. Tener preparadas en el perimetral las reglas de [arriba](#1-cortafuegos-perimetral).
3. Cada administrador con su cuenta, su contraseña (para sudo) y su clave SSH en `~/.ssh/authorized_keys`, en el grupo
   de administración. En un servidor de nube, la cuenta que crea cloud-init no tiene contraseña: ponérsela antes del
   paso 7 (allí se quita su regla NOPASSWD).
4. Acceso a la **consola del hipervisor** del servidor, por si acaso.
5. La réplica o el proxy de paquetes, accesible desde el servidor.
6. Una copia de la base reciente y la clave privada de las copias guardada fuera.

### Aplicarlo

Los comandos exactos, por partes y con la vuelta atrás de cada una, en el
[paso a paso](#paso-a-paso-para-aplicarlo-hoy). De una vez:

```
# desde el puesto de administración: solo la configuración (los scripts ya están, de root, en /srv/inventario/bastionado)
scp bastionado.conf admin@SRV-INVENTARIO:
ssh admin@SRV-INVENTARIO
sudo install -d -m 700 /etc/bastionado
sudo install -m 600 -o root -g root ~/bastionado.conf /etc/bastionado/bastionado.conf && rm ~/bastionado.conf

sudo bash /srv/inventario/bastionado/aplica_bastionado.sh         # leer lo que cambiaría
sudo bash /srv/inventario/bastionado/aplica_bastionado.sh --aplicar
```

Con `--aplicar`, por este orden: apt (réplica), paquetes que falten (auditd, AIDE, rsyslog, gnupg...), actualizaciones
desatendidas, hora, registros, núcleo, cuentas, sudo, auditd, recogida de copias, Docker (se reinicia), contenedores (se
paran y se crean otra vez: **la web no responde un par de minutos**), SSH y cortafuegos (a prueba) y AIDE (en segundo
plano); al final, la regla NOPASSWD de cloud-init, si la hay (a prueba). Se puede hacer por partes: `--solo
docker,compose`.

Después, **sin cerrar esa sesión**:

```
# desde OTRA ventana del puesto de administración, sin multiplexar
ssh -o ControlMaster=no -o ControlPath=none admin@SRV-INVENTARIO
sudo bash /srv/inventario/bastionado/aplica_bastionado.sh --confirmar
sudo bash /srv/inventario/bastionado/comprueba_bastionado.sh | tee comprobacion.txt
```

### Lista de comprobación

- [ ] `bastionado.conf` relleno y revisado por otra persona (`/etc/bastionado`, 600 de root).
- [ ] Reglas del perimetral puestas; la 12 (servidor → internet: denegar y registrar) la primera.
- [ ] Los DNS de `SERVIDORES_DNS` **no resuelven internet** para la IP del servidor (sin recursión o RPZ; el escáner
      solo necesita las zonas internas y las `in-addr.arpa`): [El DNS](#el-dns).
- [ ] Si hay agente de monitorización: su puerto en `ENTRADA_EXTRA` y en el perimetral (regla 4), y la monitorización
      sigue viendo el servidor después de aplicarlo.
- [ ] Con `APT_MODO="proxy"`: el proxy solo trae de Debian (`curl -x "$APT_PROXY_URL" http://example.org/x.deb`
      falla).
- [ ] La guarda de capa 2 la acepta el núcleo del servidor (`nft -c`, paso 4 del paso a paso) y, ya puesta, una trama
      con otra MAC no sale (paso 9).
- [ ] Con varias IPs: `IP_PRINCIPAL`, `IPS_SECUNDARIAS` y `RUTAS` como en `ip -4 addr` y `ip -4 route`; cada red (las
      del cable y las de detrás de las rutas) en `RANGOS_ESCANEO`/`RANGOS_SNMP`/`RANGOS_API` si toca; `IP_SERVICIO`
      con la principal; las ACL de SNMP y de la API de los equipos con la IP que el servidor usa para llegar a ellos; se
      entra por SSH a la principal y no a una secundaria (paso 9); desde la red de una secundaria, si hay quien entre
      desde ella, la web y el SSH a la principal (paso 9); tras el reinicio, todo sigue (paso 13).
- [ ] Cada administrador entra con su clave y tiene contraseña para sudo; consola del hipervisor a mano.
- [ ] Sin regla NOPASSWD (la de cloud-init, quitada y confirmada en el paso 7) y `/etc/cloud/cloud.cfg.d/99-bastionado.cfg`
      puesto; si avisa de lo que manda el hipervisor a cloud-init, hablado con su equipo o cloud-init desactivado.
- [ ] Copia de la base reciente; clave privada de las copias fuera del servidor.
- [ ] `aplica_bastionado.sh` sin `--aplicar`: leído lo que cambia, sin avisos que no se entiendan.
- [ ] `aplica_bastionado.sh --aplicar` termina con «Hecho».
- [ ] Desde una sesión SSH **nueva**: se entra.
- [ ] La web responde desde un puesto de usuario (https y el 80 que redirige); se entra con una cuenta.
- [ ] `--confirmar` desde esa sesión nueva.
- [ ] `sudo bash -c 'cd /srv/inventario && docker compose ps'`: todo «Up» y «healthy».
- [ ] IPs → Avisos del escáner: «Escáner funcionando» antes de 5 minutos.
- [ ] `comprueba_bastionado.sh`: ningún FALLO (tampoco «resuelve www.debian.org» ni los de «Sin root no se llega...»);
      los AVISO, entendidos o apuntados.
- [ ] Desde el servidor no se sale a internet (lo dice `comprueba`; y el perimetral registra el intento).
- [ ] En el syslog interno se ve la línea de prueba de `comprueba`, las de SSH y sudo de hoy, el «bastionado: latido»
      cada 15 minutos y las conexiones de la base («connection authorized»).
- [ ] En el SIEM, las alarmas: sin latido en 30 minutos, `bastionado-salida`, `bastionado-l2`, «bastionado: FALLO».
- [ ] `sudo ausearch -k inventario_secretos -i | tail`: se ve quién ha leído el `.env` (al menos `docker compose`).
- [ ] El servidor de copias recoge con `rsync -a --ignore-existing --exclude='.*'` (capa 12) y, mañana, la copia de
      esta noche está allí; tiene instantáneas o WORM.
- [ ] `shred -u /root/.inventario-copias/clave-privada.asc` (si ya está guardada fuera).
- [ ] La base de AIDE hecha (`systemctl status bastionado-aide`) y una copia fuera.
- [ ] `systemctl disable nftables` si estaba activo con `flush ruleset`.
- [ ] Reiniciar el servidor en una ventana de mantenimiento y volver a pasar `comprueba` (que todo arranca solo: el
      cortafuegos, la guarda de capa 2 y después Docker).

## Paso a paso para aplicarlo hoy

Los comandos exactos, en el orden en que se lanzan, con lo que hay que ver en cada paso y su vuelta atrás. Todo en
el servidor, por SSH desde el puesto de administración (que tiene que estar en `RED_ADMIN`), con la cuenta personal
de un administrador (aquí `admin`) y sudo. `SRV-INVENTARIO` es el nombre del servidor. Antes: tener a mano la consola
del hipervisor, las reglas del perimetral preparadas y `bastionado.conf` relleno y revisado por otra persona.

Los scripts se lanzan **desde `/srv/inventario/bastionado`**, la copia de root que llega con los ficheros de la versión
(`docker/servidor`), y no desde una carpeta de la cuenta del administrador: cualquier proceso que corra con esa cuenta
sin root (un agente, una sesión robada) podría cambiarlos y ser root la próxima vez que se lanzan con `sudo`, sin
pasar por la contraseña; y AIDE vigila `/srv/inventario`, no `~`. Al servidor solo va `bastionado.conf`. Las órdenes de
`docker compose` van con `sudo bash -c 'cd /srv/inventario && ...'`: `actualizar.sh` deja `/srv/inventario` solo para
root (750), así que `cd /srv/inventario` sin root no entra. (`sudo docker compose -f /srv/inventario/compose.yaml` no
vale de atajo: con `-f`, Docker Compose no lee el `compose.override.yaml` del bastionado.)

Cada `--aplicar` guarda lo que había en su carpeta, `/var/backups/bastionado/AAAAMMDD-HHMMSS/` (y, la primera vez,
en `/var/backups/bastionado/original/`), y de qué parte es cada fichero. La dice en la segunda línea («Se APLICA. Lo
que había se guarda en ... y en /var/backups/bastionado/AAAAMMDD-HHMMSS») y en la última («Para deshacer solo este
--aplicar ...»): **apuntarla en cada paso**. Más tarde, después de otros pasos, «la última carpeta» ya no es la de ese
paso (el paso 10 también crea la suya). **Vuelta atrás de un paso** (deja sus ficheros como estaban, uno a uno, y
recarga lo que toca: el SSH, auditd, journald, Docker y los contenedores...; después, lo que diga el paso):

```
R=/var/backups/bastionado/AAAAMMDD-HHMMSS     # la que se apuntó en ese paso
sudo bash /srv/inventario/bastionado/deshace_bastionado.sh --carpeta $R             # enseña lo que haría
sudo bash /srv/inventario/bastionado/deshace_bastionado.sh --carpeta $R --aplicar
```

Si no se apuntó: `sudo bash /srv/inventario/bastionado/deshace_bastionado.sh --carpetas` las lista con las partes que
cambió cada una (`ssh,cortafuegos`, `aide`...). Con `--solo ssh` (o la parte que sea) solo deshace esa parte de la
carpeta. Si la carpeta trajo el cortafuegos, lo quita entero (y antes, que Docker no dependa de él). No se puede
mientras haya algo a prueba (para eso, su `vuelta.sh`). Cada `--aplicar` guarda solo lo que cambia esa vez: si un paso
se ha lanzado **más de una vez** (otra vez después de un ERROR, por ejemplo), hay que deshacer cada una de sus
carpetas, de la más nueva a la más vieja; la última sola deja lo de las anteriores (el `daemon.json` del bastionado,
por ejemplo).

**Vuelta atrás de todo**, en cualquier momento: `sudo bash /srv/inventario/bastionado/deshace_bastionado.sh` (enseña lo
que haría) y `sudo bash /srv/inventario/bastionado/deshace_bastionado.sh --aplicar`.

### 1. La configuración al servidor y entrar (los scripts ya están)

```
# en el puesto de administración: solo el bastionado.conf que se preparó y revisó
scp bastionado.conf admin@SRV-INVENTARIO:
ssh admin@SRV-INVENTARIO
sudo ls /srv/inventario/bastionado/                # aplica_bastionado.sh, comprueba..., plantillas/: los de la versión
```

Si no están (una instalación de antes de que el bastionado viajara con `docker/servidor`), se ponen como los demás
ficheros de la versión ([Actualizar](guia/instalar.md#actualizar)), no en `~`.

Vuelta atrás: `rm ~/bastionado.conf`.

### 2. Copia de la base y foto de lo que hay

```
sudo systemctl start inventario-copia.service
sudo ls -lt /root/backups/inventario_diarias | head -3     # la de ahora, la primera
sudo nft list ruleset > ~/cortafuegos-antes.txt
sudo bash -c 'cd /srv/inventario && docker compose ps' > ~/contenedores-antes.txt
```

Vuelta atrás: no hace falta (no cambia nada).

### 3. La configuración

```
sudo install -d -m 700 /etc/bastionado
sudo install -m 600 -o root -g root ~/bastionado.conf /etc/bastionado/bastionado.conf && rm ~/bastionado.conf
sudoedit /etc/bastionado/bastionado.conf       # para mirarlo (el ejemplo: /srv/inventario/bastionado/bastionado.conf.ejemplo)
```

Vuelta atrás: `sudo rm -r /etc/bastionado`.

### 4. Que este núcleo acepte el cortafuegos y la guarda de capa 2 (sin cargar nada)

```
uname -r; sudo nft --version   # la guarda: núcleo 5.16 y nftables 1.0.1 o más nuevos (Debian 12 y 13 cumplen)
sudo bash /srv/inventario/bastionado/aplica_bastionado.sh --genera /tmp/bastionado-gen
sudo nft -c -f /tmp/bastionado-gen/etc/bastionado/cortafuegos-a-prueba.nft && echo "cortafuegos: bien"
sudo nft -c -f /tmp/bastionado-gen/etc/bastionado/guarda-l2-a-prueba.nft && echo "guarda de capa 2: bien"
sudo grep -E '^\s+# |device|arp saddr ip' /tmp/bastionado-gen/etc/bastionado/guarda-l2-a-prueba.nft   # tarjetas, MAC e IPs
ip -4 -br addr; ip -4 route                    # con varias IPs: las de IP_PRINCIPAL, IPS_SECUNDARIAS y RUTAS
```

(`nft` y `sysctl` están en `/usr/sbin`, que no está en el `PATH` de una cuenta normal de Debian: sin `sudo`, «command
not found».)

Tienen que salir las dos líneas «bien» y la tarjeta (o tarjetas) del servidor con su MAC y sus IPs (con varias, todas:
la principal y las secundarias). Si la guarda no se acepta: `GUARDA_L2="no"` en `bastionado.conf`, apuntarlo y
seguir (la para el perimetral). Si no está `nft`, se instala en el paso 6: este paso se repite después de él.

Vuelta atrás: `sudo rm -r /tmp/bastionado-gen`.

### 5. Ver lo que cambiaría

```
sudo bash /srv/inventario/bastionado/aplica_bastionado.sh | tee ~/bastionado-ver.txt
```

Leerlo: ningún AVISO que no se entienda, y en ningún caso «Esta sesión viene de ..., que no está en RED_ADMIN»,
«Esta sesión ha entrado por ... y lo nuevo solo deja entrar por IP_PRINCIPAL» (entrar por la principal), «IP_PRINCIPAL
(...) no es de este servidor», «IP_PRINCIPAL (...) la ha dado un DHCP» (ponerla fija) ni «docker compose no aceptaría
el compose.override.yaml nuevo». Con varias IPs, los avisos de la red (una IP que no está en `bastionado.conf`, una
ruta que no está, `IP_SERVICIO` distinto, una IP o una ruta que no está en la configuración de la red) se arreglan
antes de seguir; el de quien «tiene equipos en la red de una IP secundaria» se prueba en el paso 9 desde uno de ellos
([Quien entra desde la red de una secundaria](#un-servidor-con-varias-ips-y-rutas-estáticas)). En un servidor de nube
saldrá en la parte `sudo` lo de la
regla NOPASSWD de cloud-init (se quita en el paso 7) y, si sale, lo que manda el hipervisor a cloud-init
([capa 6](#6-cuentas-y-sudo)).

Vuelta atrás: no hace falta (no cambia nada).

### 6. Paquetes, actualizaciones, hora, registros y núcleo

```
sudo bash /srv/inventario/bastionado/aplica_bastionado.sh --solo apt,paquetes,actualizaciones,tiempo,registros,sysctl --aplicar
sudo apt-get update                          # sin errores: llega a la réplica (o al proxy)
chronyc sources                              # los NTP internos (con systemd-timesyncd: timedatectl timesync-status)
logger -t bastionado "prueba del paso 6"     # tiene que verse en el syslog interno
systemctl list-timers bastionado-latido.timer
cat /proc/sys/net/ipv6/conf/all/disable_ipv6 # 1 (sysctl, sin sudo, no está en el PATH)
```

Vuelta atrás: la de un paso (para el latido y recarga journald, rsyslog, chrony y el núcleo) y después

```
sudo sysctl -w net.ipv6.conf.all.disable_ipv6=0 net.ipv6.conf.default.disable_ipv6=0   # si se usaba IPv6
sudo apt-get update
```

### 7. Cuentas, sudo, auditd y la carpeta de las copias

En un servidor de nube, sudo no pide hoy la contraseña: la regla NOPASSWD de cloud-init
(`/etc/sudoers.d/90-cloud-init-users`). Este paso la quita, sin dejar a nadie fuera ([capa 6](#6-cuentas-y-sudo)).
Antes, con la consola del hipervisor a mano:

```
sudo sshd -T | grep -E '^(passwordauthentication|kbdinteractiveauthentication) '   # las dos: no
sudo passwd -S admin                         # 2.º campo: P (tiene contraseña). Si sale L o NP: sudo passwd admin
```

(Si `sshd -T` dice `yes` en alguna de las dos, primero el SSH sin contraseñas: con la contraseña puesta, desde la red se
podrían probar contraseñas contra una cuenta con sudo. `printf 'PasswordAuthentication no\nKbdInteractiveAuthentication
no\n' | sudo tee /etc/ssh/sshd_config.d/00-sin-contrasena.conf; sudo sshd -t && sudo systemctl reload ssh`; el paso 9
lo deja así para siempre.) Después:

```
sudo bash /srv/inventario/bastionado/aplica_bastionado.sh --solo cuentas,sudo,auditd,recogida --aplicar
sudo auditctl -l | wc -l                     # más de 20
```

Apuntar la carpeta (`R`, arriba). Si había regla NOPASSWD de cloud-init, al final sale «sudo: fuera la regla NOPASSWD
de cloud-init (a prueba)» y las instrucciones: hay `MINUTOS_CONFIRMAR` minutos. **Sin cerrar esa sesión**, otra desde el
puesto, sin multiplexar:

```
ssh -o ControlMaster=no -o ControlPath=none admin@SRV-INVENTARIO
sudo -k; sudo -n true 2>/dev/null && echo "MAL: sigue sin pedirla" || echo "bien: sin contraseña no deja"
sudo bash /srv/inventario/bastionado/aplica_bastionado.sh --confirmar     # pide la contraseña de admin
```

(`sudo -k; sudo true` solo pide la contraseña cuando ya no está la regla: con ella, sudo nunca la pide.) Si no la
acepta, no confirmar: a los `MINUTOS_CONFIRMAR` minutos la regla vuelve sola. También queda
`/etc/cloud/cloud.cfg.d/99-bastionado.cfg`, para que cloud-init no la vuelva a poner ni rehaga las claves SSH: si el
paso avisa de lo que manda el hipervisor, ver [capa 6](#6-cuentas-y-sudo). Apuntar la huella de la clave SSH del
servidor (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`): tiene que ser la misma tras cada reinicio.

Vuelta atrás: antes de confirmar, no hacer nada (vuelve la regla; también si se reinicia el servidor) o `sudo bash
$R/vuelta.sh`. Si se ha quedado sin sudo y sin la sesión de siempre, desde la consola del hipervisor como root: `bash
$R/vuelta.sh`. Después de confirmar, la de un paso (vuelve la regla NOPASSWD, se va `99-bastionado.cfg` y se recargan
las reglas de auditd); quien salió del grupo docker está en
`sudo cat /var/backups/bastionado/original/cuentas.txt` (líneas «docker USUARIO»): `sudo gpasswd -a USUARIO docker`; la
cuenta de la recogida, si se creó: `sudo userdel recogida-copias; sudo rm -rf /var/lib/recogida-copias
/var/lib/inventario-recogida`.

### 8. Docker y los contenedores (la web no responde un par de minutos)

```
sudo bash /srv/inventario/bastionado/aplica_bastionado.sh --solo docker,compose --aplicar   # «Hecho (avisos: 0)»
sudo bash -c 'cd /srv/inventario && docker compose ps'            # todo «Up» y «healthy»
sudo bash -c 'cd /srv/inventario && docker compose logs db' | grep -m3 'connection authorized'
sudo docker inspect -f '{{.Config.User}} {{.HostConfig.CapAdd}}' inventario-db-1    # 999:999 []
```

Apuntar la carpeta (`R`). Lo que dice que está bien es «Hecho (avisos: 0)», no solo «healthy»: si `docker compose` no
acepta el override, el
script para antes de reiniciar Docker con «docker compose no acepta el compose.override.yaml nuevo (no se ha cambiado
nada)», y todo sigue como estaba.

Y desde un puesto de usuario, la web: `https://SRV-INVENTARIO/`, entrar con una cuenta.

Vuelta atrás: la de un paso, de cada vez que se lanzó este paso (deja `daemon.json` y el override como estaban,
reinicia Docker y crea otra vez los contenedores, sin las redes del override; la web no responde un par de minutos).
Después, `sudo bash -c 'cd /srv/inventario && docker compose ps'`: todo «Up».

### 9. SSH y cortafuegos, a prueba

En la sesión de siempre:

```
sudo bash /srv/inventario/bastionado/aplica_bastionado.sh --solo ssh,cortafuegos --aplicar
```

Apuntar la carpeta (`R`). Desde ese momento hay `MINUTOS_CONFIRMAR` minutos (5 de serie). **Sin cerrar esa sesión**,
en otra ventana del puesto,
sin multiplexar (con `ControlMaster` o `ControlPersist` en el `~/.ssh/config` del puesto, un `ssh` normal va por la
conexión que ya está abierta: entra aunque el SSH o el cortafuegos nuevos no dejen, y `--confirmar` dice «esta sesión
ya estaba abierta antes de aplicar»):

```
ssh -o ControlMaster=no -o ControlPath=none admin@SRV-INVENTARIO    # tiene que entrar, con la clave (a la IP principal)
sudo nft list table netdev bastionado_l2 | grep -E 'device|counter'
# con varias IPs: sshd solo en la principal, y una secundaria no contesta al SSH (desde el puesto: IP_SECUNDARIA)
sudo ss -Htlnp | grep sshd                                          # solo IP_PRINCIPAL:22
# un usuario sin root no llega a los equipos escaneados (IP_SNMP: un switch de RANGOS_SNMP)
sudo -u nobody bash -c 'exec 3<>/dev/udp/IP_SNMP/161 && echo prueba >&3' && echo "SALE: MAL" || echo "no sale: bien"
sudo bash -c 'exec 3<>/dev/udp/IP_SNMP/161 && echo prueba >&3' && echo "root sí: bien"
# ni a la base en 127.0.0.1 (5433: el PUERTO_BD del .env)
sudo -u nobody timeout 5 bash -c 'exec 3<>/dev/tcp/127.0.0.1/5433' && echo "LLEGA: MAL" || echo "no llega: bien"
sudo timeout 5 bash -c 'exec 3<>/dev/tcp/127.0.0.1/5433' && echo "root sí: bien"
# una trama hecha a mano con otra MAC no sale por la tarjeta (TARJETA: la del paso 4, por ejemplo ens18)
IMAGEN=$(sudo sed -n 's/^INVENTARIO_IMAGEN=//p' /srv/inventario/.env | tail -1)
sudo docker run --rm --pull never --network host --user 0 --cap-drop ALL --cap-add NET_RAW --entrypoint python "$IMAGEN" \
  -c 'import socket; s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW); s.bind(("TARJETA", 0)); s.send(b"\xff" * 6 + b"\x02\x00\x00\x00\x00\x01" + b"\x88\xb5" + b"\x00" * 46); print("SALE: MAL")'
```

La primera prueba da «Operation not permitted» y «no sale: bien»; la segunda, «root sí: bien»; las de la base, «no
llega: bien» (a los 5 segundos) y «root sí: bien»; la de la trama termina en «OSError: [Errno 105] No buffer space
available» (la tira la guarda: bien) y el contador `ether saddr != ...` sube a 1. Desde un puesto de usuario, la web
sigue funcionando. Con varias IPs, además, desde el puesto: `nc -zv -w 5 IP_SECUNDARIA 22` no conecta, y la web solo
responde en la principal (el SSH de arriba, a `IP_PRINCIPAL`: lo que escribe `aplica_bastionado.sh`; un nombre que
lleve a una secundaria no entra). Si `aplica_bastionado.sh` ha avisado de equipos en la red de una secundaria, desde
uno de ellos (de usuario y, si los hay, de la administración): `nc -zv -w 5 IP_PRINCIPAL 443` (y `22`, desde el de la
administración) conecta y la web abre (`curl -k https://IP_PRINCIPAL/`; en Windows, `Test-NetConnection IP_PRINCIPAL
-Port 443`). El ping no sirve: pasa aunque el TCP no. Si no conecta, no confirmar
([Quien entra desde la red de una secundaria](#un-servidor-con-varias-ips-y-rutas-estáticas)). Si todo está bien,
desde esa sesión nueva:

```
sudo bash /srv/inventario/bastionado/aplica_bastionado.sh --confirmar
```

Vuelta atrás: antes de confirmar, no hacer nada (a los `MINUTOS_CONFIRMAR` minutos el cortafuegos, la guarda y el SSH
vuelven solos; también si se reinicia el servidor) o, para no esperar, `sudo bash $R/vuelta.sh` (desde la consola del
hipervisor, como root, si ya no se entra). Después de confirmar, con la `R` de este paso:

```
# solo la guarda de capa 2, ya: (y después GUARDA_L2="no" en bastionado.conf y --solo cortafuegos --aplicar)
sudo nft delete table netdev bastionado_l2; sudo systemctl disable bastionado-guarda-l2.service
# solo el SSH (el cortafuegos se queda, y se carga al arrancar):
sudo bash /srv/inventario/bastionado/deshace_bastionado.sh --carpeta $R --solo ssh --aplicar
# todo el cortafuegos (y antes, que Docker no dependa de él):
sudo bash /srv/inventario/bastionado/deshace_bastionado.sh --carpeta $R --solo cortafuegos --aplicar
```

La vuelta atrás de un paso sin `--solo` deshace las dos cosas. (Antes, la de un paso copiaba toda la carpeta: en este
paso borraba también las unidades del cortafuegos aunque solo se quisiera deshacer el SSH, y en el siguiente reinicio
el servidor arrancaba sin cortafuegos y Docker no arrancaba.) Si `--solo cortafuegos` no dice «El cortafuegos (lo trajo
este --aplicar)», el cortafuegos llegó en otra carpeta (`--carpetas`): la de esa, o a mano:
`sudo rm /etc/systemd/system/docker.service.d/bastionado.conf; sudo systemctl daemon-reload; sudo systemctl disable
bastionado-cortafuegos.service bastionado-guarda-l2.service; sudo nft delete table netdev bastionado_l2; sudo nft delete
table inet bastionado; sudo rm /etc/bastionado/cortafuegos.nft /etc/bastionado/guarda-l2.nft`.

### 10. AIDE

```
sudo bash /srv/inventario/bastionado/aplica_bastionado.sh --solo aide --aplicar
systemctl status bastionado-aide --no-pager      # se hace en segundo plano, unos minutos
```

Vuelta atrás: la de un paso.

### 11. Comprobarlo todo

```
sudo bash /srv/inventario/bastionado/aplica_bastionado.sh                  # «Nada que cambiar»
sudo bash /srv/inventario/bastionado/comprueba_bastionado.sh | tee ~/comprobacion-$(date +%F).txt
```

Ningún FALLO. Los que más pueden salir el primer día: «resuelve www.debian.org» (los DNS internos resuelven internet:
[El DNS](#el-dns)), el gid 101 con cuentas, «Sin root ... el paquete sale» (el cortafuegos no es el nuevo), «ficheros sin
cifrar en /root/backups» (copias de otra instalación: cifrarlas con la clave de las copias o borrarlas) y, en un
servidor de nube, la regla NOPASSWD o la contraseña bloqueada (paso 7). Los AVISO, entendidos o apuntados («root tiene
claves SSH» y lo del hipervisor: [capa 6](#6-cuentas-y-sudo)). El informe se guarda para el expediente.

Vuelta atrás: no hace falta (no cambia nada).

### 12. Fuera del servidor, el mismo día

- **Servidor de copias**: la recogida, con `rsync -a --ignore-existing --exclude='.*' -e ssh
  recogida-copias@SRV-INVENTARIO: /copias/inventario/` (capa 12), en su programador; instantáneas o WORM.
- **SIEM**: las alarmas «sin latido en 30 minutos», `bastionado-salida`, `bastionado-l2` y «bastionado: FALLO».
- **Perimetral**: las reglas de la [capa 1](#1-cortafuegos-perimetral), la 12 la primera.
- **DNS**: sin recursión para la IP del servidor; después, otra vez `comprueba_bastionado.sh`.
- **Monitorización**: sigue viendo el servidor (si usa agente, su puerto en `ENTRADA_EXTRA`).

### 13. Reinicio, en una ventana de mantenimiento

```
sudo systemctl reboot
# al volver a entrar:
systemctl is-active bastionado-cortafuegos bastionado-guarda-l2 docker bastionado-latido.timer
sudo -l | grep -E 'NOPASSWD|!authenticate' && echo "MAL: sudo sin contraseña" || echo "sudo con contraseña: bien"
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub     # la misma que se apuntó en el paso 7
sudo bash /srv/inventario/bastionado/comprueba_bastionado.sh | tail -3
ip -4 -br addr; ip -4 route; sudo ss -Htlnp | grep sshd   # con varias IPs: todas, las rutas, sshd en la principal
```

Con varias IPs, `comprueba_bastionado.sh`, «La red del servidor», tiene que dar OK en cada IP y cada ruta («puesta» y
«vuelve al reiniciar»). Si sshd no está (`systemctl status ssh`: «Cannot bind any address»), entrar por la consola del
hipervisor y ver por qué no está la IP principal (`journalctl -b -u networking -u systemd-networkd`); en cuanto esté,
sshd arranca solo (lo reintenta cada 10 segundos).

Si Docker no arranca porque no ha cargado el cortafuegos («bastionado: FALLO» en el registro): ver por qué con
`sudo journalctl -b -u bastionado-cortafuegos -u bastionado-guarda-l2` y arreglarlo. Solo si hace falta la web ya y a
sabiendas de que queda sin cortafuegos: `sudo rm /etc/systemd/system/docker.service.d/bastionado.conf; sudo systemctl
daemon-reload; sudo systemctl start docker`.

## Después

- **Actualizar el inventario**: `carga_imagenes.sh` y `actualizar.sh` (ver [Actualizaciones](#9-actualizaciones-sin-internet)).
  `actualizar.sh` no se cambia; los contenedores siguen con su `compose.override.yaml`.
- **Cambiar algo** (un rango nuevo que escanear, otro DNS): `bastionado.conf` y `aplica_bastionado.sh --aplicar`; solo
  cambia lo que cambia, y el cortafuegos vuelve a quedar a prueba.
- **Cada semana**: `comprueba_bastionado.sh` (o en el sistema de monitorización) y una mirada a `bastionado-salida` en el
  syslog.
- **Quitar los puertos de la redirección** cuando ya nadie entre por ellos: `COMPOSE_PROFILES` sin `redireccion` (y
  `actualizar.sh`), `PUERTOS_REDIRECCION="no"` y `aplica_bastionado.sh --aplicar`.
- **Deshacerlo todo**: `deshace_bastionado.sh` (enseña) y `deshace_bastionado.sh --aplicar`. Usa lo que se guardó en
  `/var/backups/bastionado/original` la primera vez.

## Pendiente

Lo que mejoraría más, y por qué no se hace hoy:

- **Una cuenta de la base sin superusuario para la aplicación** (lo primero). Hoy la web y el descubrimiento entran
  con `POSTGRES_USER`, que en la imagen oficial es superusuario: con ella se pueden ejecutar órdenes dentro del
  contenedor de la base (`COPY ... FROM PROGRAM`), cambiar su configuración (`ALTER SYSTEM`) o tocar el historial de
  la aplicación. Lo que hay que hacer: un rol `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE` dueño de la base y de sus
  tablas (uno a uno: `REASSIGN OWNED` no vale con el superusuario con el que se creó la base), su contraseña en
  `INVENTARIO_BD_USUARIO` e `INVENTARIO_BD_CLAVE`, y la del superusuario fuera del `.env` que leen la web y el
  descubrimiento (para administrar, `docker compose exec db psql -U inventario`, por el socket del contenedor). Para el
  descubrimiento, otro rol con solo lo que necesita. Y quitar a la aplicación `UPDATE` y `DELETE` sobre las tablas del
  historial. No se hace hoy porque toca `compose.yaml`, `actualizar.sh`, las migraciones, la copia y la restauración
  (una base restaurada en un volumen nuevo tiene que quedar igual), y hay que probarlo entero antes de llevarlo al
  servidor. Mientras, cada conexión y cada cambio de estructura o de configuración de la base van al syslog.
- **TLS entre el proxy y la web**: el descubrimiento (NET_RAW, en la red del servidor) puede escuchar el HTTP de los
  puentes de Docker, con las contraseñas y las cookies de quien entra. Con TLS entre los dos (o la web en un socket que
  el descubrimiento no vea) dejaría de verlo. Es un cambio del proxy y de la web.
- **Un gid propio para el proxy** (`user: "101:10101"` en el override y el mismo `chgrp` en `actualizar.sh`), para que
  la clave del certificado no dependa de qué grupo es el 101 en el servidor. Toca `actualizar.sh` y hay que comprobar
  que nginx-unprivileged arranca con ese gid. Mientras, `comprueba_bastionado.sh` mira quién tiene el 101.
- **Comprobar la firma de las imágenes al prepararlas**: con el repositorio público (en uno privado, solo con
  Enterprise Cloud), el pipeline publica una atestación de procedencia firmada de cada una (Sigstore, con la identidad
  del propio pipeline); falta comprobarla en `carga_imagenes.sh --prepara` (`gh attestation verify`). Hoy lo que ata la
  imagen al pipeline es el digest, y el id de `imagenes.sha256`.
- **Doble factor en SSH**: claves FIDO2 (`ed25519-sk`, una llave física por administrador) o clave + TOTP. Depende de
  tener las llaves; si la categoría del sistema lo exige (op.acc.6), es lo primero.
- **Doble factor en la aplicación** o entrar con la cuenta corporativa: un cambio de la aplicación.
- **Separar los secretos del descubrimiento**: ya no lleva la clave de Django de la web ni la de cifrado de los
  perfiles (`compose.yaml`: una al azar y ninguna); falta un usuario de la base con solo lo que necesita (hoy usa la
  cuenta de la web). Un cambio de la aplicación y de `compose.yaml`.
- **Quitar del todo la clave privada de las copias del servidor** (también del llavero): hace falta que
  `clave_copias.sh` mire la clave pública y no la privada para saber si ya hay clave.
- **`userns-remap`** para la web, el proxy y la base (y `userns_mode: host` solo para el descubrimiento), con la base
  movida a la nueva carpeta de Docker.
- **Syslog con TLS** (6514) y **auditd inmutable** (`-e 2`, cuando las reglas ya no cambien: con él, `aplica` no las
  puede volver a cargar sin reiniciar).
- **Una segunda instalación con su propio `compose.override.yaml`** (otra `RED_CONTENEDORES`), si alguna vez su web
  tiene que salir a DNS o SNMP.
- **IDS** en el perimetral o en el segmento del servidor, y que el SIEM avise de `bastionado-salida` y `bastionado-l2`.
- **Disco cifrado** en el hipervisor.

## Los ficheros

| Fichero | Qué es |
|---|---|
| [`bastionado.conf.ejemplo`](../docker/servidor/bastionado/bastionado.conf.ejemplo) | Lo de cada organización (se copia a `/etc/bastionado/bastionado.conf`; no va a git) |
| [`aplica_bastionado.sh`](../docker/servidor/bastionado/aplica_bastionado.sh) | Lo aplica (por defecto solo enseña); `--confirmar`, `--solo`, `--ventana`, `--genera` |
| [`comprueba_bastionado.sh`](../docker/servidor/bastionado/comprueba_bastionado.sh) | Lo comprueba desde el servidor y desde dentro de cada contenedor |
| [`deshace_bastionado.sh`](../docker/servidor/bastionado/deshace_bastionado.sh) | Lo deshace todo, o solo un `--aplicar` (`--carpeta`, `--solo`, `--carpetas`) |
| [`carga_imagenes.sh`](../docker/servidor/bastionado/carga_imagenes.sh) | Las imágenes sin internet (`docker save` en el puesto, `docker load` en el servidor) |
| [`comun.sh`](../docker/servidor/bastionado/comun.sh) | Lo común de los tres: leer y comprobar `bastionado.conf`, y las IPs, las rutas y los ficheros de la red del servidor |
| [`prueba_varias_ips.sh`](../docker/servidor/bastionado/prueba_varias_ips.sh) | Para un equipo de pruebas, no el servidor: el cortafuegos y la guarda con varias IPs y rutas estáticas, en espacios de red ([Cómo se ha probado](#cómo-se-ha-probado)) |
| [`plantillas/`](../docker/servidor/bastionado/plantillas) | nftables, daemon.json, compose.override.yaml, sshd (y su unidad: `ssh.service.d`), sudoers, cloud-init, auditd, sysctl, apt, chrony, rsyslog, journald, AIDE, servicios (el cortafuegos, la guarda de capa 2, la alarma, el latido, la vuelta atrás al arrancar y lo que hace que Docker no arranque sin cortafuegos). La guarda de capa 2 (`guarda-l2.nft`) la escribe `aplica_bastionado.sh` con las tarjetas del servidor |
