# Gestión remota por Redfish

Sin entrar, la gestión remota de un servidor (su iDRAC, su iLO, su XClarity, su BMC) dice poco: el escáner la
encuentra y la clasifica en [Apps encontradas](apps-encontradas.md#la-gestión-remota-de-los-servidores), pero casi
nunca publica el nº de serie del servidor, y muchas máquinas del inventario no lo tienen apuntado. Con un **usuario de
solo lectura**, por Redfish (el estándar de gestión de servidores), la gestión remota dice el nº de serie de su
servidor (en un Dell, su etiqueta de servicio), su modelo, su nombre y las MAC de sus tarjetas de red. Con eso la
aplicación la asocia a su máquina y propone el nº de serie y el modelo que le faltan. Solo lee: nunca cambia nada en
la gestión remota.

El recorrido, todo en la aplicación y por la administración (quien puede cambiar los perfiles de acceso):

1. Crear el usuario de solo lectura en las gestiones remotas (abajo).
2. Crear un perfil de acceso de tipo **Redfish (gestión remota de servidores)** con ese usuario y su contraseña.
3. Ponérselo a las gestiones remotas, una a una o todas las de un filtro.
4. **Confirmar el destino** de cada una, mirando su IP, su producto y la huella de su certificado. Hasta entonces no
   se le manda nada.
5. Revisar lo que se asocia y lo que se propone.

## El usuario de solo lectura

Un usuario nuevo, solo para la aplicación, con el permiso más bajo que deja leer y nada más. Con el mismo usuario y
la misma contraseña en todas, un perfil sirve para todas (si no, un perfil para cada grupo). Los pasos, en general (los
menús cambian de un firmware a otro):

- **Dell iDRAC**: en su web, *iDRAC Settings → Users → Local Users*, un usuario libre: nombre, contraseña, activado y
  el rol **Read Only** (solo el privilegio **Login**). Sin IPMI ni SSH. La interfaz Redfish viene activada; si no, en
  *iDRAC Settings → Services → Redfish*.
- **HPE iLO**: *Administration → User Administration → New*, con solo el privilegio **Login** (sin consola remota,
  medios virtuales, configuración ni administrar usuarios).
- **Lenovo XClarity Controller (XCC)**: *BMC Configuration → User/LDAP*, un usuario con el rol **ReadOnly**.
- **Supermicro y otros BMC con Redfish**: un usuario con el rol **ReadOnly** de Redfish (en algunos, el nivel
  «User»). Comprueba que Redfish esté activado en el propio BMC.

Si hay un directorio de cuentas en las gestiones remotas, vale un usuario de ese directorio con un grupo de solo
lectura. Una cuenta que se bloquea tras varios intentos fallidos no es un problema: la aplicación no reintenta unas
credenciales que no valen (abajo, [Si falla](#si-falla)).

La contraseña se escribe solo en la aplicación, en el perfil: no la pongas en ningún fichero, correo ni nota.

## El perfil de acceso

En **Descubrimiento → Perfiles de acceso → Añadir**, el tipo **Redfish (gestión remota de servidores)**: el
**usuario**, su **contraseña**, el **puerto** (443, el de casi todas) y la espera de cada petición. La contraseña se
guarda cifrada con la clave del servidor y solo se escribe: no se vuelve a enseñar, ni en el historial ni en lo
exportado. No lleva servidor ni huella: cada gestión remota tiene su certificado, que se fija al confirmar su destino.

Un perfil de Redfish no va en una máquina ni en un clúster, solo en la gestión remota de un servidor. No hay
**Probar**: la contraseña solo la usa el contenedor `lecturas` (la web no la descifra nunca). Su ficha dice las
gestiones remotas que se leen con él y cómo va cada una.

## Ponérselo a las gestiones remotas

- **Todas las de un filtro**: en [Apps encontradas](apps-encontradas.md), filtra por «Categoría: Gestión remota de
  servidor» (y lo demás que quieras: un producto, un segmento) y pulsa **Leer por Redfish…**. Una página dice cuáles
  se pueden leer con el perfil elegido y cuáles no, y por qué; con **Ponerles el perfil** se les pone a las que sí.
- **Una**: en su ficha, en la tarjeta **Redfish**, elige el perfil y **Leer con este perfil**.

No se les pone a las que no se pueden leer, y la tarjeta dice por qué:

- Las que solo responden por **HTTP**: las credenciales nunca van sin cifrar.
- Las que solo saludan con **TLS de antes** (TLS 1.0 o 1.1: el aviso de [cifrado
  débil](apps-encontradas.md#cifrado-débil)): ese cifrado ya no protege. Actualiza su firmware o activa TLS 1.2 en ella.
- Las de un **segmento de una sonda**: el servidor central no se conecta ahí y las sondas no llevan credenciales (ver
  [Sondas](sondas.md)).
- Las de una IP de una VRF, las leídas por un nombre (va en la de su IP) y las de otro puerto que el del perfil.

## Confirmar su destino

Ponerle el perfil no manda nada. En su ficha, la tarjeta **Redfish** dice **Destino por confirmar** con lo que hay
que mirar: **adónde** iría (su IP y su puerto, `198.51.100.21:443`), **qué es** (su producto, «iDRAC 9») y la **huella
SHA-256 del certificado** que presenta. Compruébalo en la propia gestión remota (su certificado, en su web o en el
navegador) y pulsa **Confirmar este destino**. Desde entonces solo se le mandan las credenciales a esa IP, en ese
puerto y si presenta ese mismo certificado: se compara justo después del saludo TLS, antes de mandar nada.

Queda apuntado quién lo confirmó y cuándo (y en el registro de la aplicación). Se vuelve a pedir la confirmación si
cambia lo que se confirmó: otra IP o puerto, otro perfil o otro certificado (entonces la tarjeta enseña la huella del
que presenta ahora y no se le ha mandado nada).

Sin huella todavía (el escaneo de puertos la apunta al leer su web por HTTPS) no se puede confirmar.

## Lo que lee

La lee el contenedor `lecturas`, el de la [lectura periódica](snmp.md#la-lectura-periódica): cada 5 minutos mira si
alguna toca, y lee cada una **una vez al día** o en cuanto se pulsa **Leer ahora** (en su ficha). Solo peticiones GET,
sin abrir sesiones de Redfish (el usuario va en cada petición, así que no se queda nada abierto en la gestión remota):

| Lee | Para qué |
|---|---|
| La raíz del servicio (`/redfish/v1/`): su versión de Redfish, su producto y su fabricante | Que es Redfish |
| Cada sistema (`/redfish/v1/Systems/…`): su nº de serie, su SKU (en un Dell, la etiqueta de servicio), su modelo, su fabricante, su nombre y su UUID | Su máquina y lo que se propone |
| Las tarjetas de red de cada sistema: sus MAC | Su máquina, por las MAC que conoce el inventario |
| Cada gestor (`/redfish/v1/Managers/…`): su firmware, su modelo, su MAC y su nombre | Lo que sale en la tarjeta (su MAC no cuenta como del servidor) |

Con topes: 1 MB por respuesta, 64 miembros seguidos en toda la lectura, 160 peticiones y 2 minutos para todo. Solo
sigue enlaces que son rutas de Redfish de la misma gestión remota: nunca a otro equipo, ni una redirección.

En su ficha sale lo que dijo en la última lectura buena y cómo fue la última (bien, el error o un aviso de
configuración con qué corregir). En «Apps encontradas», la columna opcional **Redfish**, el filtro **Redfish** (sin
perfil, destino por confirmar, aún sin leer, leída bien, con error) y sus cuentas encima de la tabla.

## Su máquina

Con lo leído, se asocia sola, y queda en su historial firmado por **«Gestión remota (Redfish)»** con el porqué, si
señala a **una sola** máquina física del inventario por:

- una **MAC** de una tarjeta de su servidor que el inventario tiene en una máquina (en sus MAC, o la vista o reservada
  en una de sus IPs);
- o su **nº de serie** o su **etiqueta de servicio**, tal cual (sin mayúsculas ni espacios).

Lo demás se **sugiere** en la tarjeta **Gestión remota**, con su porqué, para que lo decida una persona (**Es esta**,
**No es esta**): si señala a varias, o si solo coincide el **nombre** de su servidor con el de una máquina o con el
nombre DNS de una de sus IPs. Lo que confirma o descarta una persona no lo cambian ni el escáner ni Redfish, y lo que
asocia Redfish no lo deshace el escáner.

## Lo que propone

Con su gestión remota asociada, la ficha de la máquina dice en **Accesos** cómo va su lectura por Redfish y, si la
máquina **no tiene** nº de serie o modelo, lo que propone: el nº de serie (en un Dell, la etiqueta de servicio) y el
modelo (si su fabricante está en el catálogo; si el modelo no está, se da de alta al ponerlo). Nunca se pone solo, ni
se cambia lo que ya tiene:

- **Poner**: lo pone en la máquina, con su historial firmado por quien lo pone. Pide poder cambiar máquinas (y, para
  un modelo nuevo, poder añadir modelos). Un nº de serie que ya tiene otro equipo físico no se pone: lo dice.
- **No**: no lo pone y no se vuelve a proponer con esa gestión remota.

## Si falla

| Dice | Qué hacer |
|---|---|
| Credenciales no válidas | El usuario o la contraseña no valen (o la cuenta está bloqueada o sin el permiso de entrar). No se vuelve a probar sola: cambia el perfil (**Editar**, la contraseña) o pulsa **Leer ahora** cuando esté arreglado |
| El certificado que presenta no es el que se confirmó | Ha cambiado su certificado (una renovación, un firmware nuevo) o alguien se hace pasar por ella. Compruébalo y vuelve a confirmar su destino |
| No hay saludo TLS 1.2 o más nuevo | Solo habla TLS de antes: no se le manda nada. Actualiza su firmware o activa TLS 1.2 |
| Ha cambiado adónde iría | Su IP o su puerto ya no son los que se confirmaron: confírmalo otra vez |
| No da ningún sistema | El usuario no tiene permiso para leerlos: dale el rol de solo lectura de Redfish |
| No se llega desde el servidor | El cortafuegos del servidor no deja al contenedor `lecturas` llegar a esa red por HTTPS (ver abajo) |

## Lo que necesita el servidor

El contenedor `lecturas` se conecta a cada gestión remota por HTTPS (su puerto, normalmente el 443). Con el
bastionado del servidor, el cortafuegos solo le deja llegar por HTTPS a las redes de las APIs: la de las gestiones
remotas tiene que estar en ellas (la instalación lo explica en su bastionado).

A mano, en ese contenedor:

    docker compose exec lecturas python manage.py lee_redfish
    docker compose exec lecturas python manage.py lee_redfish --web 12 --simular

Con `--web` solo esa (el número de su ficha), aunque no le toque; con `--simular`, lee y no guarda nada.

## Quién puede

La administración (quien cambia los perfiles de acceso) crea los perfiles, se los pone a las gestiones remotas,
confirma su destino y pulsa **Leer ahora**. Lo leído lo ven los que ven las apps encontradas. Las propuestas las pone o
las descarta quien puede cambiar máquinas («Uso diario» y la administración).
