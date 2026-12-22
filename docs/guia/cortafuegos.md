# La API de los cortafuegos

Algunos cortafuegos no publican su tabla ARP por SNMP: los PAN-OS, por ejemplo, dejan vacías por SNMPv3 las tablas
de IPs y MACs (ipNetToPhysical, ipNetToMedia, ipAddr). Pero su API XML sí contesta a «show arp all». La aplicación
la lee por esa API, con una cuenta de solo lectura, y así ve las IPs y las MACs de lo que hay detrás del cortafuegos,
igual que en la tabla ARP de un router leído por SNMP ([SNMP](snmp.md#lo-que-guarda-de-cada-equipo-de-red)).

Un cortafuegos que sí la da por SNMP (un FortiGate, por ejemplo) se lee por SNMP como un router. La que ve por sus
VLANs (`vlan20`, `lan-voz`: interfaces que no son puertos) va al puerto que dice que tiene debajo cada VLAN (IF-MIB,
`ifStackTable`), si es uno solo, con la VLAN si su nombre la dice: de un FortiGate no se lee el número de cada VLAN,
así que la de una VLAN llamada `vlan20` es la 20 aunque no lo sea; ponles un nombre con su número o ninguno que lo
parezca ([La tabla ARP en sus puertos](snmp.md#lo-que-guarda-de-cada-equipo-de-red)).

Hoy, los cortafuegos **PAN-OS** (el tipo de perfil «API XML del cortafuegos (PAN-OS)»). La misma forma de leer
(un tipo de perfil por fabricante, con su lista cerrada de órdenes de lectura, el mismo HTTPS comprobado y la clave
cifrada) está pensada para los cortafuegos de otros fabricantes más adelante, y es la que lee los clústeres de
[Proxmox VE y vCenter](hipervisores.md).

## Qué lee y qué hace con ello

La aplicación **solo manda tres órdenes**, siempre las mismas y siempre de lectura (peticiones operativas de la API
XML, `type=op`):

| Orden | Para qué |
|---|---|
| `show system info` | El nombre, el modelo, el nº de serie y la versión de PAN-OS: los [datos de la máquina](snmp.md#los-datos-de-la-máquina) (modelo, nº de serie y sistema operativo), firmados «API» en su historial con «Leído por la API en «fw-sede»». Lo que no está en los catálogos se da de alta: «Palo Alto Networks», «PA-3220» y «PAN-OS 11.1.3» (su versión exacta, con el fin de soporte de «PAN-OS 11.1» si está), firmados «API» con «Creado por la lectura de «fw-sede»» ([Lo que no está en el catálogo](snmp.md#lo-que-no-está-en-el-catálogo)) |
| `show interface all` | Sus puertos (las interfaces físicas y los agregados: estado, velocidad y MAC; la descripción no la da esta orden y se queda la que tengan) y sus direcciones: no van a la cola, y valen para la [puerta de enlace y la VLAN de los segmentos](snmp.md#puerta-de-enlace-y-vlan-de-los-segmentos) |
| `show arp all` | Su tabla ARP, a la [cola de equipos descubiertos](equipos-descubiertos.md) como la de un router, con la fuente «API: tabla ARP» y «Visto por» el cortafuegos: las IPs sin registrar se dan de alta en Revisar, con su aviso B (o A, si la MAC es de una máquina); las MACs aleatorias no entran; las incompletas, tampoco. Y **a qué puerto del cortafuegos está conectado cada equipo**: cada MAC, en las «MACs vistas» del puerto físico que dice la entrada (el de una subinterfaz `ethernet1/2.20`, con su VLAN), con el origen «Tabla ARP» ([La tabla ARP en sus puertos](snmp.md#lo-que-guarda-de-cada-equipo-de-red)) |

Nunca manda nada de configuración (ni `type=config`, ni `commit`, ni `set`, ni ninguna otra orden): todo lo que sale
pasa por un solo sitio del código que solo deja esas tres (y pedir la clave de API, abajo), y una prueba lo comprueba.
La clave de API va en la cabecera `X-PAN-KEY` de un POST a `/api/`: nunca en la URL (que se queda en los registros
del cortafuegos y de cualquier proxy), en un error ni en un registro de la aplicación.

## En el cortafuegos: una cuenta solo para esto

En la consola web del cortafuegos (o en Panorama, en la plantilla de ese cortafuegos):

1. **Un perfil de administración** (Device → Admin Roles → Add), por ejemplo `inventario-lectura-api`, de tipo
   Device:
   - **Web UI**: todo deshabilitado.
   - **XML API**: solo **Operational Requests** habilitado; todo lo demás deshabilitado (Report, Log, Configuration,
     Commit, User-ID Agent, Export, Import y los que tenga tu versión).
   - **Command Line**: None.
   - **REST API** (si tu versión la tiene): todo deshabilitado.
2. **Un administrador con ese perfil** (Device → Administrators → Add), por ejemplo `inventario-api`: autenticación
   local con una contraseña larga y solo para esto, Administrator Type **Role Based** y el perfil de arriba.
3. **Que el servidor del inventario llegue al HTTPS de su gestión**, y solo él:
   - Por la interfaz de gestión: Device → Setup → Interfaces → Management, con **HTTPS** activado y la IP del servidor
     del inventario en **Permitted IP Addresses**.
   - O por una interfaz de datos: un perfil de gestión (Network → Network Profiles → Interface Mgmt) con solo
     **HTTPS** y la IP del servidor en **Permitted IP Addresses**, puesto en esa interfaz; y, si el servidor está en
     otra zona, una regla de seguridad que deje pasar HTTPS (TCP 443) del servidor a la IP de esa interfaz.
4. **Commit.**

**Lo que puede esa cuenta.** «Operational Requests» no distingue entre órdenes: deja usar todas las operativas,
también alguna que cambia cosas (reiniciar, borrar sesiones...). La aplicación solo manda las tres de arriba, pero
la clave, en otras manos, valdría para más. Por eso la clave se guarda cifrada (como las credenciales SNMP: solo la
leen el contenedor `lecturas` y la web), solo se manda por HTTPS con el certificado comprobado, el bastionado solo
deja ese HTTPS desde el servidor ([`RANGOS_API`](../bastionado.md)) y el cortafuegos, con **Permitted IP
Addresses**, solo lo acepta del servidor. Si tu versión tiene una vida máxima de las claves de API (Device → Setup →
Management → Authentication Settings), puedes ponerla: cuando caduque, la lectura lo dirá («rechaza la clave de API»)
y se saca otra con **Obtener la clave de API**.

## En el inventario

1. **El perfil de acceso** (Descubrimiento → Perfiles de acceso → Añadir; solo la administración): tipo
   **API XML del cortafuegos (PAN-OS)**. El puerto (443) y la espera (10 segundos por petición) se ponen solos si se
   dejan los de SNMP; los reintentos, como en SNMP.
2. **La huella del certificado.** El cortafuegos suele tener un certificado autofirmado, que no se puede comprobar
   con las autoridades del sistema. La aplicación **nunca deja de comprobarlo**:
   - sin huella en el perfil, comprueba la cadena y el nombre (o la IP) con las autoridades del sistema: vale para un
     certificado de una autoridad en la que confía el servidor. Así, solo se lee **en su IP principal, si es de la red
     de dentro**: ni por su nombre ni en una IP pública, porque los puede cambiar quien edita la máquina y con ellos
     decidiría adónde va la clave (para un nombre suyo o una IP pública, cualquiera puede tener un certificado de una
     autoridad de confianza);
   - con la **Huella SHA-256 del certificado** en el perfil, solo acepta el certificado con esa huella (la cadena y las
     fechas no se miran: la huella es la confianza).

   Si no lo puede comprobar, no le manda nada (ni la clave ni la contraseña) y el error dice la huella del
   certificado que ha presentado. **Antes de copiarla, compárala** con la del cortafuegos desde un PC de la
   administración: abre `https://` y la IP de su gestión en el navegador y mira la huella SHA-256 del certificado
   (en el candado), o, con OpenSSL:

   ```
   openssl s_client -connect 192.0.2.10:443 </dev/null 2>/dev/null | openssl x509 -noout -fingerprint -sha256
   ```

   Se pega tal cual (con «:» o sin ellos, en mayúsculas o minúsculas, con «SHA256:» delante o con el «sha256
   Fingerprint=» de OpenSSL).

   **Un certificado por cortafuegos.** Cada cortafuegos tiene el suyo (también cada uno de un par en alta
   disponibilidad): si el perfil lee varios, lleva **la huella de cada uno, una por línea** (hasta 20), y vale el
   certificado que tenga una de ellas. Si se leen con el perfil más cortafuegos que huellas tiene, su ficha lo avisa:
   el que no tenga la suya falla en cada ronda con «no es el de la huella del perfil». Para que cada cortafuegos solo
   acepte su certificado, dale a cada uno su propio perfil.

   **Al añadir una huella, o al quitarlas todas, la clave de API se borra** si no la vuelves a escribir en el mismo
   **Editar**: la guardada no se manda a otro certificado sin que lo decidas. Al guardar, un aviso lo dice; con la
   huella nueva ya guardada, se vuelve a sacar con **Obtener la clave de API** (o se pega en **Editar**). Quitar una
   huella de varias, o cambiar el puerto, la deja como estaba.
3. **La máquina del cortafuegos**: en su formulario (Administración), **Perfil de acceso** = ese perfil. Se lee en su
   IP principal (la de la gestión a la que llega el servidor) o, si no tiene y el perfil lleva la huella, por su
   nombre.
4. **La clave de API**: en la ficha del perfil, **Obtener la clave de API** (solo la administración): se elige el
   cortafuegos, se escriben una vez el usuario y la contraseña de la cuenta de arriba, y la aplicación se los manda
   por POST (en el cuerpo, nunca en la URL) y por el HTTPS ya comprobado, y guarda solo la clave que devuelve, cifrada.
   **La contraseña no se guarda** ni sale en la página, en el registro de la aplicación (que apunta quién la pidió,
   para qué perfil, a qué cortafuegos y con qué cuenta) ni en el informe de un error. Si prefieres sacarla a mano, se
   pega en **Editar** → «Clave de API»: como la comunidad, solo se escribe («Guardada el … · solo se escribe»).

   **La clave es una por perfil**: la usan todos los cortafuegos que se leen con él, y obtenerla con uno sustituye la
   que usaban los demás. Si no la aceptan todos (cada cortafuegos da la suya: otra cuenta, otra contraseña u otra
   clave maestra), **Probar** con cada uno lo dice («rechaza la clave de API»): esos necesitan su propio perfil.

   **A mano**, desde un PC de la administración, con la petición `keygen` **por POST** (el usuario y la contraseña en
   el cuerpo, nunca en la URL, que se queda en los registros) y la contraseña leída sin que salga en pantalla ni en
   la lista de procesos (`printf` va dentro de bash). Con un certificado autofirmado, se guarda una vez, se compara su
   huella con la de la consola del cortafuegos y, de él, la huella de su clave pública, para que curl no mande nada a
   otro equipo:

   ```
   openssl s_client -connect 192.0.2.10:443 </dev/null 2>/dev/null | openssl x509 > cortafuegos.pem
   openssl x509 -in cortafuegos.pem -noout -fingerprint -sha256      # ¿la de su consola?
   PIN=$(openssl x509 -in cortafuegos.pem -pubkey -noout | openssl pkey -pubin -outform der \
         | openssl dgst -sha256 -binary | base64)
   read -rsp 'Contraseña: ' CLAVE; echo
   printf '%s' "$CLAVE" | curl -sS -k --pinnedpubkey "sha256//$PIN" -X POST https://192.0.2.10/api/ \
     --data-urlencode type=keygen --data-urlencode user=inventario-api --data-urlencode password@-
   unset CLAVE
   ```

   (`-k` solo quita la comprobación de la cadena: con `--pinnedpubkey`, curl corta antes de mandar nada si la clave
   pública no es esa. Con un certificado de una autoridad que conoce el PC, sin `-k` ni `--pinnedpubkey`.) La
   respuesta trae la clave en `<result><key>…</key></result>`: cópiala en el perfil y no la guardes en otro sitio.
5. **Probar**, en la ficha del perfil: lee las tres órdenes con el cortafuegos elegido y enseña su nombre, su modelo,
   su nº de serie, su versión, cuántos puertos, cuántas direcciones propias y cuántas entradas ARP tiene y las zonas
   de sus interfaces, sin guardar nada (con 10 segundos por petición, sin reintentos y 50 segundos como mucho en
   total). Sin la clave todavía, no se conecta: para ver la huella de un certificado autofirmado antes de tenerla,
   **Obtener la clave de API**, que la dice sin mandarle nada si no la puede comprobar.
6. **El cortafuegos del servidor**: con el bastionado, la IP de gestión de cada cortafuegos en `RANGOS_API` de
   `/etc/bastionado/bastionado.conf` (y el puerto en `PUERTOS_API`, si no es el 443), y
   `aplica_bastionado.sh --solo cortafuegos` ([docs/bastionado.md](../bastionado.md)). En el cortafuegos perimetral,
   la regla del servidor del inventario a esas IPs, TCP 443.

## La lectura periódica

No hay nada más que encender: los cortafuegos con un perfil de la API van en la misma
[lectura periódica](snmp.md#la-lectura-periódica) que los equipos de SNMP (el contenedor `lecturas`, cada «Minutos
entre consultas SNMP», con el mismo candado: nunca dos a la vez), cada uno con la clave de su perfil. En cada ronda:

- lee las tres órdenes (5 minutos como mucho por cortafuegos, con las esperas y los reintentos de su perfil: lo que
  no acaba en ese plazo se corta y queda con su error) y guarda su sistema, sus puertos y su tabla ARP como dice
  arriba;
- solo la tabla ARP de IPv4 (`show arp all`): los vecinos IPv6 no se leen, como en SNMP;
- su tabla ARP no cuenta sus propias direcciones (las de sus interfaces y la de gestión);
- cada MAC de su tabla ARP queda en la pestaña **MACs vistas** de su ficha, en su puerto: la ficha de una máquina que
  ningún switch ve dice que está «conectada a fw-sede, ethernet1/2 por su tabla ARP», y la de una IP, «en el puerto
  ethernet1/2 de fw-sede». Si un switch leído por SNMP la ve en uno de sus puertos, gana el switch, que es más preciso;
- al acabar la ronda entera, sus direcciones cuentan para la puerta de enlace y la VLAN de los segmentos (la de una
  subinterfaz, su etiqueta de VLAN): un cortafuegos leído por su API siempre cuenta como un equipo que enruta;
- deja su estado en **Lecturas SNMP** (columna **Cómo**: «API»), en la ficha del perfil («leído hace…» o su error) y
  en la ficha de la máquina del cortafuegos (la tarjeta **Lectura periódica**: «por la API», cuándo y su error).

A mano, como la de SNMP: `sudo docker compose exec lecturas python manage.py lee_snmp --equipo fw-sede`.

## Si falla

El error sale en Lecturas SNMP, en la ficha del perfil y en Probar:

| Error | Qué pasa y qué hacer |
|---|---|
| No se puede comprobar su certificado (…). La huella SHA-256 del certificado que presenta es … | Un certificado autofirmado (o de una autoridad que el servidor no conoce) y el perfil sin huella. No se le ha mandado nada. Compara la huella y cópiala en el perfil (arriba) |
| El certificado que presenta no es el de la huella del perfil (presenta …) | El cortafuegos ha cambiado de certificado (se renovó), es otro cortafuegos del perfil sin su huella, o alguien se hace pasar por él. No se le ha mandado nada. Compárala en su consola y, si es la suya, cámbiala o añádela en el perfil (una por línea) |
| No tiene IP principal y el perfil no tiene la huella de su certificado (o su IP principal es pública, o del propio servidor) | Sin huella, un cortafuegos solo se lee en su IP principal de la red de dentro. No se le ha mandado nada. Ponle su IP principal (la de su gestión) o pon la huella de su certificado en el perfil (arriba) |
| Rechaza la clave de API | La clave no vale, ha caducado o la cuenta ya no tiene «Operational Requests» en la API XML. **Obtener la clave de API** |
| Rechaza el usuario o la contraseña | Al obtener la clave: la cuenta, su contraseña, o que su perfil no deje usar la API XML |
| No responde en 10 s | La IP o el puerto, que esa interfaz no deje entrar HTTPS desde el servidor (Permitted IP Addresses), la regla del perimetral o `RANGOS_API` del bastionado |
| No ha acabado de responder en el plazo de su lectura | Responde, pero tan despacio (o a trozos) que no acaba en 5 minutos (50 segundos en Probar): la red hasta su gestión, o un cortafuegos muy cargado |
| Rechaza la conexión al puerto 443 | Esa interfaz no tiene HTTPS (su perfil de gestión) |
| Responde HTTP … sin el XML de la API | Ese puerto no es la gestión de un PAN-OS (por ejemplo, un portal de VPN en la misma IP) |
| Responde con un error (código …) | El cortafuegos no acepta la orden (una versión sin ella, o un perfil sin «Operational Requests»): el texto es el suyo |
| Falta la clave de API | Obtenla o escríbela (Editar) |
| No se puede leer la clave de API con la clave de cifrado del servidor | La clave del servidor (`INVENTARIO_CLAVE_CIFRADO`) cambió: vuelve a obtenerla o escribirla, como dice [SNMP](snmp.md#perfiles-de-acceso) |

En la lectura periódica, «Rechaza la clave de API», «Falta la clave de API», «No se puede leer la clave de API…», los
dos del certificado (el que no es el de la huella del perfil y el que no se puede comprobar, con «Qué corregir:
compara la huella que presenta con la de su consola y, solo si es la suya, cámbiala o añádela en el perfil (Editar)»
o «…cópiala en el perfil (Editar)») y el de sin huella fuera de su IP principal de dentro («No tiene IP principal y
el perfil no tiene la huella de su certificado…», o que es pública o del propio servidor, con «Qué corregir: ponle su
IP principal (la de su gestión, en la red de dentro) o copia en el perfil la huella de su certificado, la de su
consola (Editar)») son de la configuración, no de la red: en Lecturas SNMP, en la ficha del perfil y en la de la
máquina salen como **Aviso de configuración**, con lo que hay que corregir, y `lee_snmp` los da como avisos
(«AVISO: …»). Ni estos ni los demás errores la hacen acabar con error ([La lectura
periódica](snmp.md#la-lectura-periódica)).
