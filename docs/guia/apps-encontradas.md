# Apps encontradas

En **Descubrimiento → Apps encontradas** están las webs (páginas HTTP y HTTPS) que el escáner encuentra en los puertos
abiertos de la red interna: paneles de gestión, aplicaciones internas, la página de inicio de un equipo... Sirve para
saber qué aplicaciones web hay y darlas de alta en el inventario como **aplicaciones**. Nada entra solo: una persona
revisa cada una. La página se abre con las que hay que revisar («Por revisar» marcado en el filtro **Estado**).

## Qué lee

Justo después de cada escaneo de puertos (cada 3 horas por defecto: [Ajustes](ajustes.md)), el escáner pide la página
de inicio de los puertos web que acaba de ver abiertos (ver [El escáner](escaner.md#las-webs-de-los-puertos-abiertos)):

- **Solo la red interna**: las mismas IPs que el escaneo de puertos (las registradas de los segmentos con «Escanear»;
  nunca las de las máquinas excluidas del descubrimiento) y solo los puertos web que ha visto abiertos, también al
  seguir una redirección. Nada de internet.
- **Los puertos web**: los de un servicio web (http, https y los demás que se abren con el navegador), unos números
  que suelen ser una web (81 a 85, 444, 7443, 8001, 8002, 8082, 8083, 8090, 8181, 10443, los de las consolas de
  gestión de servidores...) y **cualquier puerto que habla HTTP**, sea cual sea su número: el escaneo de puertos
  pregunta antes a cada puerto qué es (ver [Qué hay en cada puerto](escaner.md#qué-hay-en-cada-puerto)), así que una
  web en el 31337 o la de un Jenkins en el 8081 también sale aquí. No los de bases de datos, impresoras ni correo, ni
  uno de los que suelen ser una web en el que contesta otra cosa (un SSH en el 8080), ni los de Windows que hablan
  HTTP sin ser una página (abajo, [Lo de Windows que no es una web](#lo-de-windows-que-no-es-una-web)). En los puertos
  TLS (443, 8443... y los que «Habla TLS») se pide por HTTPS; en los demás, por HTTP.
- **Pocas peticiones**: «/» (la página de inicio), como la pediría un navegador con `http://192.0.2.10:8080/`, con un
  nombre de programa que dice que es el inventario. Con el cambio de esquema y las redirecciones (abajo), 5 como mucho
  por puerto. Nunca manda cookies, usuarios ni contraseñas, ni pasa por un proxy. Solo a la gestión remota de un
  servidor (un iDRAC, un iLO...) se le piden además, sin entrar, una o dos páginas que su fabricante publica para
  eso (abajo, [La gestión remota de los servidores](#la-gestión-remota-de-los-servidores)).
- **Con límites**: 5 segundos por paso (conectar, el saludo TLS, cada lectura), 20 segundos para todo lo de un puerto
  y, de la página, 256 KB como mucho (el título va al principio; después del título se mira, como mucho, otros 16 KB
  para saber qué es, sin esperar más de un momento a lo que tarda en llegar). 20 webs a la vez.
- **Si responde lo contrario** (un HTTPS que contesta que hay que entrar por HTTP, o al revés), se prueba el otro una
  vez.
- **Redirecciones**: si la web manda a otra página de la misma IP (de http a https, a otra ruta o a otro de los
  puertos web que acaba de ver abiertos en ella), se sigue, 3 veces como mucho. Si manda a otra máquina
  (`https://sso.example.org/...`) o a otro puerto de la IP (uno cerrado, o el 9100 de una impresora, que imprime lo
  que le llega), se apunta en «Redirige a» y no se sigue: no se le manda nada.
- **En HTTPS** no se comprueba el certificado (los de la red interna suelen ser propios o autofirmados). Si su
  certificado está en Certificados (lo apunta el escaneo de puertos justo antes), sale con su caducidad. Si no saluda
  con el TLS de hoy porque solo sabe el de antes (TLS 1.0, un cifrado o una clave que ya no se aceptan, como el
  firmware de un equipo de hace años), se prueba una vez más con lo de antes y, si así responde, la web queda marcada
  **Cifrado débil** (abajo, [Cifrado débil](#cifrado-débil)).
- **A la IP y por sus nombres**: primero se pide a la IP y después con los nombres que se conocen de ese puerto, por
  si el servidor tiene varias webs en la misma IP (abajo, [Varias webs en la misma IP](#varias-webs-en-la-misma-ip)).
- **Una vez al día**: una web que se leyó bien no se vuelve a leer hasta pasadas 20 horas; una que falló, 2 horas.
  Entre medias, de la pedida a la IP solo se pone al día cuándo se vio su puerto abierto (la leída por un nombre se ve
  solo cuando se lee y enseña algo suyo: abajo).

De cada una apunta: el **código HTTP** (200, 302, 401...), la **URL** de la última respuesta (sin lo que va detrás de
«?», que puede llevar una sesión), el **título** de la página, lo que dice de su **servidor**, el **tipo de
contenido**, adónde **redirige** si no se sigue, el **certificado**, el **último error**, la primera y la última
vez que se vio, y **qué es** (abajo). Si una lectura falla, se queda lo de la última que salió bien, con el error.

## Qué es cada una

Con lo que ha leído, el escáner dice qué es cada web: su **categoría**, su **producto** (con su número, si lo dice:
«iDRAC 9», «iLO 5») y cuánta **confianza** hay en ello. Lo saca del título, de lo que dice su servidor, de adónde
redirige, del tipo de contenido, de unas pistas del principio de su HTML (el nombre de un fichero de su panel, por
ejemplo: no se guarda la página, solo qué pistas tenía), del certificado que enseña (también uno autofirmado, que no
va a Certificados), del puerto y de lo que el escaneo de puertos ha visto en él. Las reglas son una tabla del escáner
(`escaner/huellas_web.py`), cada una con sus ejemplos y sus pruebas.

| Categoría | Qué es (unos ejemplos) |
|---|---|
| **Gestión remota de servidor** | La consola de un servidor sin su sistema: iDRAC, iLO, XClarity, IMM, BMC de Supermicro, MegaRAC, iRMC, CIMC, OpenBMC, AMT, la de un chasis |
| **Hipervisor** | ESXi, vCenter, Proxmox VE, oVirt, Xen Orchestra, Nutanix |
| **Equipo de red** | Switches, routers y wifi: MikroTik, UniFi, Omada, Aruba, ProCurve, Juniper, Cisco |
| **Cortafuegos** | FortiGate, PAN-OS y GlobalProtect, pfSense, OPNsense, Sophos, SonicWall, WatchGuard, Check Point |
| **Impresora** | HP, Brother, Kyocera, Ricoh, Xerox, Canon, Konica Minolta, Lexmark, Epson, CUPS |
| **SAI y energía** | APC, Eaton, Vertiv, CyberPower, Raritan (SAI y regletas de energía) |
| **Almacenamiento** | Synology, QNAP, TrueNAS, NetApp, Unisphere, PowerVault, MSA, MinIO, Proxmox Backup |
| **Cámara y vídeo** | Hikvision, Dahua, Axis |
| **Telefonía** | 3CX, FreePBX, Issabel, Yealink, Grandstream, Polycom, Cisco Unified CM |
| **Climatización e industrial** | SIMATIC, Niagara, Carel, Moxa, WAGO |
| **Panel de administración** | Webmin, Cockpit, Portainer, phpMyAdmin, pgAdmin, Plesk, cPanel, Windows Admin Center, Kubernetes, Rancher |
| **Monitorización** | Zabbix, Grafana, Prometheus, Nagios, Icinga, Kibana, PRTG, Checkmk, LibreNMS, Observium, Uptime Kuma, Netdata |
| **Servidor de aplicaciones** | Tomcat, WildFly, WebLogic, WebSphere, GlassFish, Jetty |
| **Servicio de Windows** | Lo que Windows sirve por HTTP sin ser una página: WSD, WinRM y HTTP.sys sin ninguna web (abajo, [Lo de Windows que no es una web](#lo-de-windows-que-no-es-una-web)) |
| **Página por defecto** | La de un servidor web recién instalado: nginx, Apache, IIS, Tomcat, Caddy, OpenResty, lighttpd |
| **Sin clasificar** | Nada de lo que enseña dice qué es |

**La confianza**: alta, si lo dice algo claro (su título, su certificado de fábrica); media, si lo dice algo menos
seguro (lo que vio el escaneo de puertos, un servidor de aplicaciones que puede llevar cualquier cosa); baja, si solo
lo dice una palabra suelta o el puerto (un «Printer» en el título, el 631): en ese caso el producto es general
(«Impresora», «SAI o PDU», «BMC»). Es una ayuda para revisar, no una certeza: el título y el servidor los ha escrito
cualquiera.

**Cuándo**: en cada lectura que responde. Las que ya estaban antes se clasifican con lo guardado en el siguiente
escaneo de puertos, aunque no toque volver a leerlas. Después de cambiar las reglas, `manage.py clasifica_webs` las
vuelve a clasificar todas con lo guardado, sin conectarse a nada (en el contenedor descubrimiento: `docker compose exec
descubrimiento python manage.py clasifica_webs`); con `--simular` no guarda nada y solo dice cuántas habría de cada
categoría y producto, cuántas cambiarían y cuántas siguen sin clasificar, sin IPs ni nombres. Lo que cambia queda en
el historial de cada web, firmado por el escáner o por «clasifica_webs».

## Lo de Windows que no es una web

Un equipo con Windows tiene abiertos puertos que hablan HTTP (los sirve HTTP.sys, que contesta con el servidor
`Microsoft-HTTPAPI/2.0`) sin ser una página que se abra con el navegador. **No se leen como web** (se siguen
escaneando, y el escaneo de puertos los identifica: ver [Qué hay en cada
puerto](escaner.md#qué-hay-en-cada-puerto)):

| Puertos | Qué es |
|---|---|
| **5357 y 5358** | WSD (Web Services for Devices): con lo que un Windows se anuncia en la red y encuentra impresoras y escáneres. Casi todos los equipos lo tienen abierto y contesta un 503 |
| **5985, 5986 y 47001** | WinRM, la gestión remota de Windows (PowerShell remoto): una API, sin página |

Las que ya estaban en la lista de antes (una por equipo con Windows, más o menos) no se borran ni cambian de estado
solas: como ya no se leen, dejan de verse, y la [limpieza](#cuándo-desaparece) borra las que siguen nuevas a los 30
días. Para quitarlas ya:

1. Que tengan su categoría: el siguiente escaneo de puertos clasifica con lo guardado las de HTTP.sys (sin
   conectarse a ellas), o en el momento `manage.py clasifica_webs` (en el contenedor descubrimiento: `docker compose
   exec descubrimiento python manage.py clasifica_webs`). Salen como **Servicio de Windows**: «WSD (dispositivos de
   Windows)» y «WinRM» por su puerto y su servidor, y «HTTP.sys sin web» la de HTTP.sys que en cualquier otro puerto
   contesta su 404 o su 503 sin título o con el de su página de error («Not Found», «Service Unavailable»): un
   HTTP.sys sin ninguna web puesta en ese puerto.
2. En la lista, filtra **Categoría** «Servicio de Windows» (o pulsa la suya en las de encima de la tabla) y
   **Descartar las de este filtro**, abajo en [Cómo se revisa](#cómo-se-revisa). Mira antes la lista: una web de
   verdad detrás de HTTP.sys que hoy contesta un 503 (su aplicación parada) también sale ahí.

## La gestión remota de los servidores

La web de la gestión remota de un servidor (su iDRAC, su iLO, su BMC) dice de qué servidor es sin entrar en ella: en
su ficha sale la tarjeta **Gestión remota**, con su **nº de serie**, su modelo, el nombre del servidor y el de la
propia gestión remota, cada uno con de dónde sale. Nunca con usuarios ni contraseñas:

- **Su nombre de fábrica**: un iDRAC sale de fábrica con el nombre `idrac-` y la etiqueta de servicio del servidor
  (`idrac-ABC1234`) en su certificado y en su nombre DNS; un iLO, con `ILO` y el nº de serie del servidor. Si sigue
  así, de ahí sale su nº de serie.
- **Lo que publica para quien no ha entrado**, solo en estas y solo con un GET, sin cookies ni cabeceras de sesión:
  la raíz de Redfish, `/redfish/v1/` (el estándar de gestión de servidores la deja abierta para que se sepa qué equipo
  es; la de un iDRAC trae la etiqueta de servicio y la de un iLO, su nombre y el del servidor), y en un iLO, además,
  `/xmldata?item=all` (su nº de serie, su modelo y su firmware: HPE la deja abierta por defecto y se puede cerrar en
  el propio iLO). 64 KB como mucho de cada una, 10 segundos para todo, y solo a la web de la IP: no a la leída por un
  nombre, ni a lo que no es una gestión remota, ni a los puertos de impresoras y equipos industriales, que no se tocan.
  Los segmentos de una sonda los lee la sonda: el central no se conecta a ellos (ver [Sondas](sondas.md)).

**Su máquina**: si su nº de serie es el de **una sola** máquina del inventario (sin mayúsculas ni espacios, y no uno
de relleno como «0000000»), el escáner la asocia solo, y queda en el historial firmado por él con el porqué. Lo demás
lo **sugiere**, para que lo decida una persona en la tarjeta: una máquina que se llama como el servidor que dice
Redfish o como su nombre DNS sin «-idrac», «-ilo», «-bmc», «-mgmt»... (`srv01-idrac.example.org` sugiere `srv01`) y la
máquina de su IP. Las sugerencias se calculan al abrir la página: no se guardan.

- **Es esta**: la asocia a esa máquina. Lo que asocia una persona no lo cambia el escáner.
- **No es esta**: esa máquina no es: no se vuelve a sugerir ni la asocia el escáner, aunque tenga su nº de serie. Si
  era la asociada, deja de estarlo.
- **Añadir esta IP a la máquina**: con una asociada, la IP de la web pasa a ser de su máquina (si no es de otra: entonces
  no se toca y lo dice) y la máquina gana su acceso «iDRAC / iLO / IPMI» con la URL de la web.

En la **ficha de la máquina**, en «Accesos», sale su gestión remota encontrada, con el enlace a su web, su producto y
su IP, y la que se le sugiere, por confirmar.

**Con un usuario de solo lectura**, por Redfish, la gestión remota dice mucho más (el nº de serie, el modelo, el
nombre y las MAC de su servidor) y se asocia sola por una MAC o un nº de serie de una sola máquina: lo explica
[Gestión remota por Redfish](redfish.md). Lo que asocia Redfish tampoco lo cambia el escáner.

## Cifrado débil

Una web que solo saluda con el TLS de antes (TLS 1.0 o 1.1, un cifrado o una clave que ya no se aceptan) se lee igual,
con un segundo saludo que acepta lo de antes, y queda marcada **Cifrado débil**, con el protocolo y el cifrado con los
que saludó (`TLSv1 · ECDHE-RSA-AES256-SHA`). Ese segundo saludo solo se prueba cuando el primero no sale por lo que
pide el equipo (no cuando no es TLS o pide un certificado de cliente), una sola vez y con los mismos límites; no
comprueba nada ni confía en nada, y lo que se manda dentro es el mismo GET de la página de inicio. La de la IP da el
aviso **C · Cifrado débil** del escáner (ver [El escáner](escaner.md#los-avisos)); se cierra solo cuando ya saluda con
el TLS de hoy o se cierra el puerto. La ficha del certificado que enseña lo dice también, con las webs que lo usan.

## Varias webs en la misma IP

Un servidor puede tener varias webs en la misma IP y el mismo puerto: `intranet.example.org` y `wiki.example.org` en
`192.0.2.10:443`, por ejemplo, detrás de un proxy inverso. A quien pide la IP le enseña solo una, la que tiene por
defecto; cada una de las demás, solo a quien la pide por su nombre. Por eso, además de a la IP, el escáner pide cada
puerto web con los nombres que conoce de él:

- **Los del inventario**, solo los que el inventario pone en esa IP: el nombre DNS de la IP, el de su máquina si es un
  nombre completo (con algún punto: un nombre como `srv-web` no se pide) y los de la URL de acceso de las aplicaciones
  desplegadas en esa máquina o que van a uno de esos nombres (o a su forma corta: `https://srv41` en la de
  `srv41.example.org`; no al revés, porque `web` no dice de qué dominio es). A un equipo nunca se le mandan los nombres
  de otra máquina ni los de una aplicación que no está desplegada en ninguna.
- **Los de su certificado**: el que enseña ese puerto a quien pide la IP (su nombre y sus otros nombres). Un nombre con
  comodín (`*.example.org`) no se pide ni se completa con otros: los que cubre de esa IP ya van en los del inventario.
- **Los de las webs que ya se han encontrado por su nombre** en ese puerto, para volver a leerlas.

Cómo los pide:

- **Siempre a la misma IP**: el nombre no se busca en el DNS ni sirve para ir a otra parte. Solo va en la petición: en
  el saludo TLS (lo que se llama SNI, para que el servidor elija la web y su certificado) y en la cabecera Host, como
  un navegador que abre `https://intranet.example.org/` cuando ese nombre es esa IP.
- **Con las mismas reglas** que a la IP: los mismos límites, lo mismo que se manda y las mismas redirecciones. Una que
  va al mismo nombre (o a la IP) se sigue; una que va a otro nombre se apunta y no se sigue.
- **Solo nombres que valen**: lo que trae un certificado lo ha escrito cualquiera. No se pide lo que no es un nombre
  normal: con caracteres raros o invisibles, espacios, partes vacías, demasiado largo, que parece una IP, `localhost`...
  Los nombres con otras letras (`bücher.example.org`) se piden como lo hace un navegador (`xn--bcher-kva.example.org`).
- **Pocos, y por turnos**: de cada puerto, las webs ya encontradas por su nombre y, de los nuevos, 10 como mucho cada
  vez: primero los de las aplicaciones desplegadas en ese puerto, y después los demás del inventario y los del
  certificado (estos, mientras el puerto tenga menos de 10; las descartadas no cuentan) por turnos: primero los que no
  se han pedido nunca y luego los que hace más que no se piden. Así, si no caben todos, en unas pocas lecturas se
  prueban todos. De un certificado se miran sus 200 primeros nombres. En cada escaneo, 30 lecturas por nombre a una
  misma IP y 1000 en total (primero las de las webs ya encontradas), y 4 a la vez a una misma IP. Lo que se queda
  fuera lo cuenta el resultado del escaneo.
- **Cuándo**: los nombres nuevos se prueban cuando se lee la web de la IP (si responde como web, o si no saluda sin
  nombre: hay servidores que sin nombre cortan). Una web ya encontrada por su nombre se vuelve a leer como las demás:
  a las 20 horas si se leyó bien (también si enseñaba lo mismo que la de la IP), a las 2 si falló.

**Una fila más solo si es otra web**: la leída por un nombre tiene su fila si responde y enseña algo distinto de la de
la IP en ese mismo puerto (otro título, otro código, otra página, otro servidor, otro certificado...). Se compara con
la de la IP leída en el mismo escaneo o, si esa no toca (cada una se lee con su tiempo) o ahora no responde, con lo
último que se leyó bien de ella. Si da lo mismo que la de la IP, no responde o acaba en otro puerto (de `http://` a
`https://`, que ya se lee por su cuenta), no se apunta: así un servidor con una sola web no llena la lista con una
fila por cada nombre suyo. La fila lleva el nombre en su URL y su ficha dice con qué nombre se leyó. Si una que ya
tiene su fila deja de enseñar algo suyo (el servidor ya no tiene esa web y enseña la de por defecto), se queda lo de
antes, con el porqué en el último error, y no cuenta como vista: si sigue así, la limpieza la borra (abajo, [Cuándo
desaparece](#cuándo-desaparece)).

**Su certificado**: el escaneo de puertos lee también el certificado de cada nombre (ver [El
escáner](escaner.md#los-certificados-de-los-puertos-https)) y cada web sale con el suyo. El mismo certificado leído
con varios nombres se apunta una vez.

## Lo que no hace

- No sale a internet ni lee otras IPs que las del escaneo de puertos. De cada IP lee solo los puertos web que ha
  visto abiertos, también al seguir una redirección.
- No busca nombres en el DNS: los nombres con los que pide una web solo van en la petición, a la misma IP. Tampoco
  adivina nombres: solo prueba los que ya conocen el inventario o el certificado.
- No entra en ninguna web: no rellena formularios, no sigue enlaces, no ejecuta su código ni guarda la página; del
  HTML solo busca el título y unas pistas de qué es. De la gestión remota de un servidor lee además, sin entrar, lo
  que su fabricante publica para quien no ha entrado (arriba), nunca con usuarios ni contraseñas.
- No cambia nada del inventario por su cuenta: solo apunta lo leído en esta lista y, en la gestión remota de un
  servidor, la máquina que gestiona cuando su nº de serie lo dice sin dudas. Añadir su IP a la máquina, o dar de alta
  o descartar, lo hace siempre una persona.
- Solo avisa del cifrado débil (aviso C, arriba): lo que está expuesto sin contraseña (la API de Docker, un
  Elasticsearch...) lo avisa el escaneo de puertos con el aviso S, y está en [Servicios
  expuestos](escaner.md#servicios-expuestos).

Lo que llega de la red lo ha escrito cualquiera: se guarda limpio y recortado (el título, como mucho 200 caracteres) y
se enseña siempre como texto. Solo la URL de la web es un enlace, y solo si es `http://` o `https://`: se abre en otra
pestaña, sin decirle a la web de dónde vienes. «Redirige a» no es un enlace.

## La lista

Cada fila es una web: la de un puerto pedida a la IP y, en un servidor con varias webs, una más por cada nombre que
enseña otra (arriba). Con el título (sin título, «Sin título»), la URL (la leída por un nombre, con ese nombre), la
máquina de la IP, el puerto, el código HTTP, la **categoría** (con su confianza al pasar el ratón; «Por clasificar»,
la que aún espera al siguiente escaneo), el **producto**, **Gestiona a** (la máquina de una gestión remota, o cuántas
se sugieren), el servidor, el certificado con su caducidad, cuándo se vio por última vez y el estado. Con **Columnas**
se añaden el **Nombre** con el que se leyó (vacío, la de la IP), la IP, la primera vez vista, el tipo de contenido, el
último error, el **cifrado débil** y cómo va su lectura por **Redfish**.

Encima de la tabla, **cuántas hay de cada categoría** con los demás filtros (y, si alguna se lee por Redfish, cuántas
hay de cada estado de esa lectura); cada una lleva a la lista con ella. La administración tiene además **Leer por
Redfish…** (ver [Gestión remota por Redfish](redfish.md#ponérselo-a-las-gestiones-remotas)).

El **Estado** no es solo el de la revisión: dice también si la web ya está en el inventario.

| Estado | Qué es |
|---|---|
| **Por revisar** | Nueva, responde como web y no está en el inventario. Es lo que se abre por defecto y lo que cuenta Inicio |
| **Ya en el inventario** | Nueva, pero ya hay una aplicación que va a ella (abajo): sale con el enlace a esa aplicación |
| **Sin web** | Nueva, pero su puerto nunca ha respondido como web (el último error dice por qué) |
| **Dada de alta** | Se dio de alta como aplicación: sale con el enlace a ella |
| **Descartada** | Alguien dijo que no es una aplicación (o no interesa) |

Se pueden marcar varios estados a la vez; sin ninguno marcado, salen todas. Los demás filtros: **Buscar** (el título,
la URL, el nombre con el que se leyó, el servidor, adónde redirige, el producto, la IP, su nombre DNS, el nombre de la
máquina y el de la que gestiona), **Máquina**, **Código HTTP** (2xx, 3xx, 4xx, 5xx o sin respuesta), **Categoría**
(«Sin clasificar» incluye las que aún no se han clasificado), **Producto**, **Gestión remota** (asociada a su
máquina, por el escáner, por su Redfish, confirmada por una persona o sin asociar), **Redfish** (sin perfil, destino
por confirmar, aún sin leer, leída bien o con error) y **Cifrado débil**.

### Ya en el inventario

Una web está ya en el inventario si alguna aplicación va a ella:

- tiene un **despliegue** en la máquina de su IP con su puerto;
- su **puerto abierto** dice de qué aplicación es (Puertos abiertos → Aplicación);
- o su **URL de acceso** va a ella: a su IP, o a un nombre de la máquina de su IP (el nombre DNS de una de sus IPs o
  el de la máquina; en una IP sin máquina, su nombre DNS), con su puerto. Sin puerto en la URL, el 80 en `http://` y
  el 443 en `https://` (sin ninguno de los dos delante, cualquiera de ellos). Un nombre corto vale por el largo que
  empieza por él: `https://intranet` y `https://intranet.example.org` van a la misma máquina.

Si la web manda a otro puerto de su misma máquina, cuenta también ese puerto: el del final, si el escáner ha seguido
la redirección (de `http://192.0.2.10/` a `https://192.0.2.10/`), y el de «Redirige a», si va a su IP o a un nombre
de su máquina (`https://intranet.example.org/`). La que solo lleva a la web de una aplicación no queda por revisar.
Esto no se guarda: se calcula al abrir la lista, así que en cuanto se añade el despliegue o la URL de la aplicación,
la web deja de estar por revisar.

Lo de arriba es de la web pedida a la IP. Una **leída por su nombre** es una de las varias webs que puede haber en ese
puerto, y un despliegue o el puerto abierto no dicen cuál de ellas es. Así que está en el inventario solo si la **URL
de acceso** de una aplicación va a ese nombre y a su puerto (o al de «Redirige a» si manda a su mismo nombre o a su
máquina) **y** el inventario pone esa aplicación en su máquina: está **desplegada en ella** (en cualquier puerto) o el
nombre de la URL es uno de los de su máquina (el nombre DNS de una de sus IPs o el de la máquina; en una IP sin
máquina, su nombre DNS). Entonces el nombre corto vale por el largo. Su nombre puede venir del certificado, que lo ha
escrito cualquiera, y una copia de una aplicación en otro equipo no es esa aplicación: si la aplicación está
desplegada en otra máquina, o en ninguna, la web sigue por revisar, y su ficha lo dice («La URL de acceso de «A» va a
este nombre, pero no está desplegada en «proxy01»…»).

**Detrás de un proxy inverso**: si `a.example.org` es la aplicación A, desplegada en el servidor que hay detrás
(`srv-web`, puerto 8080), y el proxy (`proxy01`) la sirve en su 443 con ese nombre, el escáner la lee en la IP del
proxy. Para que esa web cuente como ya en el inventario, añade a la aplicación A también su **despliegue en el proxy**
(`proxy01`, puerto 443, con la función «Proxy inverso», por ejemplo). El aviso de la ficha lleva a eso.

Y la **pedida a la IP** de un puerto con webs leídas por su nombre no cuenta con las aplicaciones de esas (con la que
se dio de alta cada una y las que van a ellas por su URL): son otras webs de ese puerto, no la que enseña a la IP. Así,
dar de alta una leída por su nombre, que crea su despliegue en la máquina y ese puerto, no saca de «Por revisar» la
web por defecto del servidor. Salvo una: la leída por el nombre al que manda la de la IP (su «Redirige a» o la URL del
final, a ese nombre y a uno de sus puertos). La web de la IP que solo redirige a `https://wiki.example.org/` lleva a
esa, así que cuenta con lo suyo: su despliegue, y las aplicaciones de la leída por ese nombre («redirige a su URL de
acceso»).

## Cómo se revisa

En la ficha de cada una están el estado, las aplicaciones del inventario que van a ella (y por qué) y los botones.
Solo ellos cambian el estado y quién la revisó y cuándo; **Editar** solo cambia los comentarios.

- **Dar de alta como aplicación**: abre el formulario de una aplicación nueva, relleno con lo leído:
  - el **nombre**, el título de la página; sin título, el nombre con el que se leyó o, la de la IP, el nombre DNS de
    la IP (o la IP), con el puerto si no es el de siempre (`intranet:8080`). Si ya hay una aplicación que se llama así,
    el título lleva eso detrás, entre paréntesis («Intranet (intranet:8080)»);
  - la **URL de acceso**, la de la web o, si manda a su misma máquina (a su IP o a un nombre suyo), la de «Redirige
    a»; si va a la IP, con el nombre con el que se leyó la web o, la de la IP, con su nombre DNS, si lo tiene;
  - si la IP es de una máquina, **su despliegue en ella**: Producción, con la función «Frontal web» y el puerto de esa
    URL. Se puede cambiar todo antes de guardar.

  Si ya está en el inventario, lo dice arriba: dala de alta solo si es otra aplicación. Al guardar se crean la
  aplicación y su despliegue, y la web queda **Dada de alta**, con el enlace a ella; en la ficha de la aplicación,
  «Relacionado» enseña las webs que se dieron de alta como ella. Es todo o nada: si algo no se puede guardar (otra
  aplicación con ese nombre, por ejemplo), no se crea nada. Si la IP no es de ninguna máquina, solo se crea la
  aplicación: añade su despliegue cuando la IP tenga máquina.
- **Descartar**: no es una aplicación (la página por defecto de un equipo, por ejemplo) o no interesa. Sigue en la
  lista con el estado Descartada, por si hay que deshacerlo. Una «Sin web» no se descarta ni se da de alta: no tiene
  nada que revisar.
- **Volver a mostrar**: una descartada vuelve a estar nueva, sin su revisión (el historial la guarda). Una descartada
  también se puede dar de alta directamente.
- **Descartar las de este filtro**, en la lista: descarta de una vez todas las que se ven con sus filtros (en todas
  sus páginas) que aún no se han revisado y responden como web: todas las «Página por defecto», por ejemplo. Antes
  dice cuántas son y de qué categorías, y hay que confirmarlo. Cada una queda en su historial con el motivo
  «Descartada en bloque en «Apps encontradas»» y se puede volver a mostrar una a una. Nada se descarta solo.

Si se borra la aplicación con la que se dio de alta, la web vuelve a estar nueva (Por revisar, si nada más del
inventario va a ella) y su ficha dice que se dio de alta como una aplicación que luego se borró.

## Dónde más sale

- **Inicio**: la línea «Apps encontradas por revisar» de Pendientes, con el enlace a la lista.
- **La ficha de la máquina**: la tarjeta «Apps encontradas», con las webs de sus IPs (todas menos las «Sin web»), cada
  una con su estado (y su nombre, la leída por un nombre), y el enlace a la lista con esas mismas.
- **La ficha del puerto abierto, del certificado y del despliegue**: en «Relacionado».
- **El buscador de arriba**, solo a quien puede ver las apps encontradas: las encuentra por lo mismo que **Buscar** de
  la lista (el título, la URL, el nombre con el que se leyó, adónde redirige, el servidor, la IP, su nombre DNS y el
  nombre de la máquina; ver [Buscar](buscar.md)), de todos los estados. Cada una sale con su estado, el de la lista
  (Por revisar, Ya en el inventario, Sin web, Dada de alta o Descartada) y, debajo, su URL, adónde redirige, la
  máquina y el servidor, como texto.

## Cuándo desaparece

La limpieza diaria borra las nuevas que no se ven desde hace 30 días y las descartadas que no se ven desde hace 180.
La pedida a la IP se ve cada vez que su puerto se ve abierto; la leída por un nombre, solo cuando se lee y enseña algo
suyo (arriba). Las dadas de alta no las borra: dicen de dónde salió cada aplicación. Si el puerto vuelve a abrirse (o
el nombre vuelve a enseñar su web), el escáner la vuelve a apuntar, como nueva. Al borrar una dirección IP, sus
puertos abiertos se borran con ella, y sus apps encontradas también.

## Quién puede

Las ven los dos grupos. «Uso diario» las revisa (descartar, también las de un filtro, volver a mostrar, asociar la
gestión remota a su máquina o descartarla, y los comentarios) y las da de alta, que pide además poder crear
aplicaciones y despliegues (los dos, en «Uso diario»); «Añadir esta IP a la máquina» pide además poder cambiar IPs y
añadir accesos (también en «Uso diario»). No las borra. La administración, también. No hay «Añadir»: la lista la
llena el escáner.

## Exportar

**Exportar** de la lista da lo leído y la revisión (con el nombre con el que se leyó cada una), con el estado de la
tabla de arriba, la categoría, el producto, la confianza, el nº de serie del servidor (la gestión remota), el cifrado
débil y la máquina que gestiona, con cómo se asoció, en Excel o CSV. No se vuelve
a importar ni va en el Excel de todo el inventario: la vuelve a llenar el escáner.
