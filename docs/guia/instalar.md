# Instalar: la primera hora

Los pasos para instalar están en el README: [Instalar en un servidor (Docker)](../../README.md#instalar-en-un-servidor-docker)
y [Variables de entorno](../../README.md#variables-de-entorno). Aquí va lo que conviene decidir antes, cómo comprobar
que arranca con las imágenes de su huella, cómo cargar los datos y lo que hay que hacer en la primera hora. El
inventario se instala **vacío**: los datos se cargan después, de una vez con el Excel de inventario o poco a poco con
las plantillas de cada lista.

## Antes de instalar

- **Un servidor Linux con Docker, gnupg y openssl**, en una red desde la que se vean los segmentos que quieres
  vigilar (ver el escáner, más abajo). `gnupg` cifra las copias de la base en el propio servidor y `actualizar.sh`
  no empieza sin él; `openssl` hace la clave secreta del `.env` y un certificado de prueba (README). Si no están:
  `apt-get install gnupg openssl` (sin internet, desde la réplica de paquetes interna).
- **Las imágenes** de la aplicación, del proxy y de la base (la oficial de PostgreSQL 19 sobre Alpine, con sus
  parches). Las tres las construye y las examina el pipeline de GitHub Actions y las sube a ghcr.io (ver
  [Pipeline](../../README.md#pipeline-github-actions)). Sus nombres, con la versión, y su huella van en el `.env`: las
  líneas `INVENTARIO_*` del `imagenes.sha256` de esa versión (`INVENTARIO_IMAGEN`, `INVENTARIO_IMAGEN_ID` y las dos
  del proxy y las dos de la base). Con ellas, `actualizar.sh` no arranca otras. Si el servidor no tiene salida a
  internet, se llevan desde un puesto que sí la tenga con `docker save` y `docker load`, con los ficheros de
  `docker/servidor` de esa versión: ver [La huella de las imágenes](huella-de-las-imagenes.md).
- **La IP y el nombre del servidor**, con los que entrará la gente en el navegador: `INVENTARIO_HOSTS` e
  `INVENTARIO_ORIGENES`.
- **La IP de tu PC**: `INVENTARIO_PRIMER_ACCESO`. Solo desde ella se puede crear la primera cuenta por la web.
- **Un certificado HTTPS** en `certs/inventario.crt` y `certs/inventario.key`, **emitido por la CA interna de la
  organización** (la que ya reconocen sus PCs, o una cuya raíz se reparte por GPO o MDM) para el nombre DNS del
  servidor, y entrando por ese nombre y no por la IP. Así el navegador no avisa nunca y un aviso de certificado
  significa que algo va mal: si la gente se acostumbra a aceptar el aviso de uno autofirmado, aceptará también el de
  quien se haga pasar por el servidor (ENS mp.com.2 y mp.com.3). Un autofirmado sirve solo para probar. Con el de
  confianza ya puesto, se activa HSTS (el navegador ya solo vuelve por HTTPS): `INVENTARIO_HSTS_SEGUNDOS=3600` en el
  `.env` y, comprobado que todo va, `31536000`. Si el servidor tiene varias IPs (por ejemplo una de gestión),
  `IP_SERVICIO` publica la web solo en la de los usuarios.
- **El escáner**, si lo quieres: `COMPOSE_PROFILES=descubrimiento` en el `.env`. Su contenedor usa la red del propio
  servidor. Por ARP ve los segmentos que llegan a alguna de sus tarjetas de red (las usa todas); los demás, por ping
  y puertos TCP, así que los cortafuegos tienen que dejar pasar el ping y las conexiones que salen del servidor. Más
  en [El escáner](escaner.md). Con él arranca también el contenedor `lecturas`, la lectura SNMP periódica de los
  equipos con perfil de acceso ([SNMP](snmp.md#la-lectura-periódica)).
- Si las redes internas de Docker (172.17–172.31) chocan con alguna de tu red, `docker/servidor/daemon.json` las
  pasa a 10.254.0.0/16 (ver el README).

## Comprobar que arranca

`sudo bash /srv/inventario/actualizar.sh` hace la copia de la base (si ya existe), descarga las imágenes (si no están
ya: cargadas con `docker load`, por ejemplo), comprueba que son las de su huella (si no, no arranca), pasa las
migraciones, crea los grupos de permisos y arranca. La primera vez pone además en el `.env` la clave que cifra las
credenciales SNMP (`INVENTARIO_CLAVE_CIFRADO`) y avisa: guarda una copia del `.env` fuera del servidor, porque la
copia de la base no la lleva. Con esa clave se cifra también la del móvil de quien tiene el
[doble factor](doble-factor.md#la-clave-de-cifrado-del-servidor). También deja preparadas, en `/srv/inventario`, `clave-copias/` (la clave pública de las
copias) y `copias/`: lo que usan la web y el contenedor `tareas` para la copia cifrada de antes de sobrescribir el
inventario con un Excel ([Copias de seguridad](copias.md)). Después:

```
sudo bash -c 'cd /srv/inventario && docker compose ps'
```

Todos los contenedores tienen que salir en marcha («Up»); `db` y `web`, además, «healthy». Si algo falla,
`sudo bash -c 'cd /srv/inventario && docker compose logs web'` (o el nombre del contenedor) dice por qué. (Con
`sudo bash -c`: `actualizar.sh` deja `/srv/inventario` solo para root, y sin root no se puede entrar en ella. Con
`-f /srv/inventario/compose.yaml` no vale: así Docker Compose no lee el `compose.override.yaml` del bastionado.)

**Los certificados internos.** `actualizar.sh` también hace, en `/srv/inventario/certs-internos/`, los certificados con
los que se hablan el proxy y la web dentro del servidor: lo que va de uno a otro va cifrado y la web solo atiende al
proxy. No hay que hacer nada a mano. La primera vez crea una autoridad propia de esta instalación (su clave solo la lee
root y no la ve ningún contenedor) y con ella los dos certificados; después, cada `actualizar.sh` renueva los que
caducan en menos de 60 días (duran dos años; la autoridad, diez) y dice hasta cuándo valen. No es el certificado HTTPS
de `certs/`, que sigue siendo cosa tuya. Si la web no sale «healthy» y su registro dice «Faltan los certificados
internos», o el navegador da 502 y `docker compose logs proxy` dice «upstream SSL certificate verify error», vuelve a
lanzar `actualizar.sh`: rehace lo que falte o haya quedado a medias, y el proxy vuelve a leer los suyos.

**La huella.** `sudo bash /srv/inventario/comprueba_imagen.sh` dice, de cada imagen en marcha, si es la de su huella:
tiene que decir «BIEN» en todas (la aplicación, el proxy y la base). Si dice otra cosa, para y mira
[La huella de las imágenes](huella-de-las-imagenes.md) antes de cargar ningún dato.

## Cargar los datos

Si tienes los datos en un **Excel de inventario** (una hoja por lista, con las hojas y las columnas de la plantilla
global: el que saca `exporta_global` de otra instalación, o la plantilla global rellena), cárgalo ahora, antes de dar
de alta nada a mano: sin más, `importa_global` solo carga en una instalación sin datos (las categorías de máquina y
los tipos de ubicación que trae de serie toman lo del Excel). Va por la línea de órdenes porque la página de
importar admite como mucho 500 filas con datos por fichero.

Copia el Excel al servidor, a tu carpeta y con permisos 600 (lleva datos personales), y pruébalo primero sin guardar
nada:

```
sudo bash -c 'cd /srv/inventario && docker compose exec -T web python manage.py importa_global --simular /dev/stdin' < ~/inventario.xlsx
```

(El `<` lo hace tu sesión: el Excel tiene que estar en tu carpeta, no en la de root.)

`--simular` lo comprueba y lo carga todo, y lo deshace al acabar. Si una fila no vale, dice la hoja, la fila y el
motivo, y no guarda nada: corrígela en el Excel y vuelve a probar. Cuando ya no da errores, de verdad:

```
sudo bash -c 'cd /srv/inventario && docker compose exec -T web python manage.py importa_global /dev/stdin' < ~/inventario.xlsx
```

Es **todo o nada**: si algo falla al guardarse, no queda nada. Al acabar dice cuántas filas ha cargado de cada hoja:
compáralas con las del Excel. Después, bórralo (`shred -u ~/inventario.xlsx`). No van en el Excel el historial, las
notas, las cuentas de la aplicación ni los perfiles de acceso (sus claves no salen de la instalación de la que sale el
Excel: se crean a mano, también antes de importar). Lo que trae y la web no deja escribir (un login con espacios,
una VLAN 0...) entra igual; los logins que la web no admite salen en la
[Comprobación de datos](comprobacion-de-datos.md). Más en
[Importar y exportar](importar-y-exportar.md#el-excel-de-inventario-todo-de-una-vez).

Sin Excel de inventario, los datos se dan de alta a mano o con las plantillas de cada lista, a partir de la primera
hora (abajo).

`tareas` también tiene que salir «Up» (no tiene «healthy»): es el que revisa e importa en segundo plano los ficheros
grandes, «Sobrescribir» y «Fusionar» el Excel entero
([Importar y exportar](importar-y-exportar.md#ficheros-grandes-en-segundo-plano)), y lanza la limpieza diaria cada
día a las 00:00 UTC. Si una importación se queda «En cola» y la página avisa de que no
hay ningún proceso de tareas en marcha, `sudo docker compose logs tareas` dice por qué: una línea al empezar y otra al
acabar cada tarea, con cómo ha ido y cuánto ha tardado.

## La primera hora

### 1. La primera cuenta

Desde tu PC (el de la IP de `INVENTARIO_PRIMER_ACCESO`), abre en el navegador la dirección del servidor: `https://`
y su nombre o su IP. Mientras no hay ninguna cuenta, la página de entrar ofrece **Crear la cuenta de administrador**. Eliges el usuario y la contraseña
(al menos 10 caracteres, que no sea solo números, ni muy común, ni parecida al usuario) y entras con ella. Es un
superusuario: puede hacerlo todo.

En cuanto existe la primera cuenta, esa opción desaparece. Desde otra IP, la página solo avisa de que la primera
cuenta se crea desde el PC del administrador. También se puede crear por consola:

```
sudo docker compose exec web python manage.py createsuperuser
```

Con esta cuenta ya creada se puede activar, si se quiere, la entrada con las cuentas del dominio, en Ajustes →
Dominio: [Entrar con el dominio](ldap.md).

### 2. El nombre de tu organización

Administración → Ajustes: el nombre, el subtítulo, el logo y el texto del pie. Ver [Ajustes](ajustes.md).

### 3. La clave de las copias

`actualizar.sh` ha creado la clave de las copias con la contraseña que le diste y ha activado la copia diaria. Guarda
ya fuera del servidor la clave privada: [Copias de seguridad](copias.md#guarda-la-clave-privada-fuera-del-servidor).

### 4. Las categorías de máquina

Catálogos → Categorías de máquina. La instalación trae unas cuantas (Sobremesa, Portátil, Servidor, Hipervisor,
Switch, Impresora...), y el Excel de inventario, si lo has cargado, las suyas. Forman el menú y cada una tiene su
plantilla de Excel: quita las que no uses y añade las tuyas antes de cargar máquinas. Ver
[Categorías y menú](categorias-y-menu.md).

### 5. Sedes y segmentos

Si no han llegado con el Excel de inventario, da de alta las sedes (Catálogos → Sedes) y los segmentos (IPs →
Segmentos), a mano o con sus plantillas (ver [Importar y exportar](importar-y-exportar.md)). En cada segmento que
quieras vigilar, marca **Escanear**: viene sin marcar (el Excel de inventario lo trae como lo tenía).

### 6. Comprueba el escáner

IPs → Avisos del escáner. Antes de 5 minutos tiene que decir «Escáner funcionando», y en «Cómo ve el escáner cada
segmento», cómo lo ve: «ARP y ping» o «Ping y puertos». Si dice «El escáner no ha pasado en los últimos 15
minutos», mira `sudo docker compose logs descubrimiento`.

### 7. Las cuentas de tus compañeros

Administración → Usuarios y permisos, cada una con su grupo. Ver [Permisos y cuentas](permisos-y-cuentas.md). Con
el dominio activado, se crean solas la primera vez que cada uno entra, en «Solo lectura» ([Entrar con el
dominio](ldap.md)).

Lo demás (personas, máquinas, aplicaciones...) lo va marcando la lista de [Primeros pasos](primeros-pasos.md), en
Inicio.

## Probar antes con datos de ejemplo

En una instalación de prueba, `sudo docker compose exec web python manage.py datos_de_ejemplo` carga una organización
inventada: dos sedes, sus segmentos, un clúster de Proxmox con sus servidores, puestos de trabajo, switches,
impresoras, personas, aplicaciones, licencias, certificados y periféricos. Solo se carga en una base sin máquinas ni
segmentos. No lo hagas en la instalación de verdad: luego habría que borrarlo todo a mano.

## Actualizar

```
sudo bash /srv/inventario/actualizar.sh
```

Antes, por este orden:

1. **Los ficheros de `docker/servidor` de la versión que instalas**, en `/srv/inventario`: `actualizar.sh`,
   `comprueba_imagen.sh`, `compose.yaml` y los demás van juntos, de la misma versión. El `.env` y `certs/` no están
   ahí: se quedan como están. Desde una copia del repositorio, en el commit de la versión:

   ```
   git archive <commit> docker/servidor | sudo tar -x -C /srv/inventario --strip-components=2 --no-same-owner --no-same-permissions
   ```

   Sin internet, se llevan con las imágenes (`servidor-<versión>.tar.gz`, en
   [La huella de las imágenes](huella-de-las-imagenes.md#llevar-las-imágenes-con-docker-save-y-docker-load)). Un
   `actualizar.sh` sin su `comprueba_imagen.sh` para antes de empezar y dice qué falta.
2. Sin internet, **sus imágenes**, cargadas con `docker load` (la misma guía).
3. **Las líneas `INVENTARIO_*` de su `imagenes.sha256`** en `/srv/inventario/.env`, en lugar de las que había.
   Guarda también el fichero en `/srv/inventario/imagenes.sha256`.
   Con la clave de la firma en el servidor (`/srv/inventario/firma-imagenes.pub`), también su firma, en
   `/srv/inventario/imagenes.sha256.sig` (los dos del mismo artefacto): sin ella, o si no es buena, `actualizar.sh`
   no arranca nada ([La firma de las huellas](huella-de-las-imagenes.md#la-firma-de-las-huellas)). Guarda los dos,
   además, en una carpeta con el nombre de la versión, para poder volver atrás a ella (la firma no se puede rehacer,
   y GitHub borra el artefacto a los 90 días):

   ```
   sudo mkdir -p /srv/inventario/huellas/<versión>
   sudo cp imagenes.sha256 imagenes.sha256.sig /srv/inventario/huellas/<versión>/
   ```

`actualizar.sh` hace una copia de la base antes de tocar nada, descarga las imágenes nuevas (si no están ya),
comprueba su huella (si no es la del `.env`, para sin arrancar nada y todo sigue como estaba), pasa la base a la
versión de PostgreSQL de su imagen si es otra (abajo), rehace y comprueba sus índices si su imagen cambia de libc
(de Debian a Alpine, abajo), pasa las migraciones, pone al día los grupos de permisos y arranca. Esa copia se queda
en `/root/backups` y no se borra sola (ver [Copias de seguridad](copias.md)). Sin esa copia no sigue: si la base
está parada (`docker compose stop`, o se ha caído), la arranca para hacerla, y si no arranca, para; si se quitó su
contenedor (`docker compose down`) y sus datos siguen en su volumen, para y pide arrancarla antes como estaba
(`docker compose up -d db`) con la `INVENTARIO_BD_IMAGEN` de antes y, si era PostgreSQL 17 o anterior (el volumen
`datos`), también con los ficheros de `docker/servidor` de antes (su `compose.yaml`). Con la imagen de otra versión, o
una 17 con el `compose.yaml` de ahora, la base arrancaría vacía: la copia y la actualización serían de esa base vacía y
tus datos se quedarían en su volumen sin usar. Antes de volver a lanzarlo, mira que tiene tus datos (el mensaje dice
cómo). Solo sin contenedor ni volumen la toma por la primera instalación.

### Si cambia la versión de PostgreSQL

Cuando la imagen de la base es de otra versión de PostgreSQL (de la 17 a la 19, por ejemplo), `actualizar.sh` pasa los
datos a la de la imagen él solo (`cambia_postgres.sh`, en su paso 5):

- Para la web, la cola de las importaciones, la lectura SNMP periódica y el descubrimiento (el proxy sigue) y arranca
  la base nueva aparte, sin red, al lado de la de antes, que sigue en marcha.
- Le pasa la de antes (`pg_dump | pg_restore`, en una sola transacción: entera o nada, sin nada en el disco) y
  comprueba que cada tabla tiene las mismas filas. Con una base como la de ahora, tarda unos segundos.
- La de antes **no se toca**: se queda en su volumen (el volumen `datos`, el de la 17; desde la 19, su carpeta del
  volumen `postgres`), para volver atrás. Al acabar, `actualizar.sh` dice cómo borrarla cuando ya no haga falta.
  Hace falta sitio en el disco para las dos.
- Si algo falla, quita lo que haya empezado de la base nueva, vuelve a arrancar lo que había parado y no sigue: todo
  queda como estaba, con la base de antes.

Si la base no tiene contenedor (por ejemplo, después de un `docker compose down`), `actualizar.sh` no llega aquí: para
antes de la copia y dice cómo arrancarla como estaba (arriba). Si el volumen nuevo ya tiene la carpeta de esa versión,
de un intento anterior o de antes de volver atrás, dice cómo quitar solo esa carpeta.

También arranca `lecturas`, la lectura SNMP periódica, aunque se hubiera parado a mano: su primera ronda va sola la
siguiente vez que toque («Minutos entre consultas SNMP»; con 60, a la siguiente en punto). Para mirar antes lo que
hará (`lee_snmp --simular`: [Lo que no está en el catálogo](snmp.md#lo-que-no-está-en-el-catálogo)) o dejarla parada
hasta que se diga:

```
sudo bash /srv/inventario/actualizar.sh --lecturas-en-pausa
```

Arranca todo menos `lecturas`, que no lee nada hasta que la arranques, y al acabar dice las dos órdenes: la de
simular (en el contenedor `web`) y la de arrancarla, `docker compose up -d lecturas` (con `start` no: su contenedor,
el de la imagen de antes, se ha quitado).

### Si la imagen de la base pasa de Debian a Alpine

La imagen de la base sobre Alpine sirve el mismo volumen, sin pasar los datos, pero no sus índices de textos: glibc
(Debian) y musl (Alpine) no pasan igual a minúsculas algunos caracteres raros (Ⓐ, por ejemplo; los del español,
igual), y cada una trae su versión de ICU (`orden_natural`, el orden de los puertos). Con uno de esos índices mal, un
nombre repetido podría entrar. Así que, si los índices de la base no son de la libc y el ICU de la imagen nueva,
`actualizar.sh` (en su paso 5, con `rehace_indices.sh`):

- Hace otra copia cifrada de la base (`/root/backups/inventario_antes_rehacer_indices_<fecha>.dump.gpg`): también
  cuando la de antes de actualizar no se ha podido hacer porque la base estaba parada.
- Para la web, la cola de las importaciones, la lectura SNMP periódica y el descubrimiento (el proxy sigue) y arranca
  la base con la imagen nueva, sobre el mismo volumen.
- Rehace todos sus índices (`REINDEX DATABASE`) y pone al día la versión de `orden_natural`. Mientras, la base avisa
  de que esa versión no es la de la imagen (`WARNING: collation "orden_natural" has version mismatch`): es lo que se
  arregla en ese paso.
- Comprueba cada índice con amcheck, con todas las filas de su tabla, y dice cuántos («amcheck: … índices btree,
  todos bien»). Con una base como la de ahora, todo tarda unos segundos.
- Apunta en la base (en su comentario) con qué libc e ICU los ha rehecho y comprobado: «índices: musl 1.2.6 ICU 78».
  Mientras tanto, «índices: a medio rehacer»: si se corta a medias (Ctrl-C, la sesión SSH), vuelve a lanzar
  `actualizar.sh` y los rehace.
- Si la base no arranca con la imagen nueva o algo no está bien, vuelve a la imagen de antes (rehace y comprueba sus
  índices igual), vuelve a arrancar lo que había parado y no sigue: la base sigue con la imagen de antes. El `.env`
  aún dice la nueva: hasta saber qué ha pasado, no lances `docker compose up` ni el [bastionado](../bastionado.md),
  que la arrancarían con ella sin rehacer sus índices. Después, `actualizar.sh` lo intenta otra vez (o vuelve a poner
  en el `.env` las dos líneas `INVENTARIO_BD_IMAGEN` de antes; con la clave de la firma en el servidor, como se dice
  abajo, en «Volver atrás»).

Si la base no tiene contenedor (después de un `docker compose down`), `actualizar.sh` para antes de la copia y pide
arrancarla con la imagen con la que estaba (arriba); con ella en marcha, sigue como siempre.

Las siguientes actualizaciones, con otra imagen de Alpine (con los parches del día), no rehacen nada: solo cuando
cambia la versión de la libc o de ICU. Para comprobar los índices cuando se quiera, con la base en marcha con la imagen
del `.env` (los rehace y los comprueba, con una copia antes y lo que escribe en la base parado unos segundos):

```
sudo bash /srv/inventario/rehace_indices.sh
```

### Las cuentas de la aplicación en la base

La aplicación (web, `tareas` y `lecturas`) entra en la base con su propia cuenta, `aplicacion`, que no es
superusuario: no puede crear bases ni cuentas, ni saltarse los permisos. Es la dueña de la base del inventario y de
todo lo que hay en ella menos el historial, así que las migraciones siguen pudiendo cambiar las tablas. El
descubrimiento (el escáner) entra con otra, `escaner`, que no es dueña de nada: solo lee lo de la red y del inventario
de equipos y escribe lo que apunta el escáner (los permisos se los da la aplicación al migrar). El historial es de una
tercera, `historial`, que no entra en la base: la aplicación y el escáner solo pueden leerlo y añadirle.

Las prepara `cuenta_bd.sh`, que `actualizar.sh` lanza en su paso 5 dos veces: antes de las migraciones con
`--para-migrar` (todo, también el historial, a nombre de `aplicacion`, porque una migración puede cambiar sus
tablas) y después, sin la opción. Crea las cuentas que falten, les pone la contraseña del `.env`
(`INVENTARIO_BD_CLAVE_APLICACION` e `INVENTARIO_BD_CLAVE_ESCANER`, que la primera vez genera `actualizar.sh`,
distintas) y pasa lo que haya a nombre de quien debe. Se puede lanzar las veces que haga falta. Si una migración
falla, el historial se queda a nombre de la aplicación hasta que se arregle y se vuelva a lanzar (`actualizar.sh` lo
dice). El superusuario de la base, `inventario` (con `INVENTARIO_BD_CLAVE`),
se queda para el mantenimiento (la copia diaria, el paso de versión de PostgreSQL, vaciar la base para restaurar una
copia), desde dentro del contenedor de la base: su contraseña ya no llega a los contenedores de la aplicación. Lo que
la aplicación deja en la base no lo ejecuta el superusuario: `cuenta_bd.sh` y `cambia_postgres.sh` consultan solo con
lo de PostgreSQL, y los datos, al restaurar una copia y al pasar de versión, los carga la propia cuenta.

Las contraseñas de las cuentas no hace falta guardarlas: si se pierde una o se quiere cambiar, deja vacía su línea
(`INVENTARIO_BD_CLAVE_APLICACION=` o `INVENTARIO_BD_CLAVE_ESCANER=`) en el `.env` y vuelve a lanzar `actualizar.sh`.

Una cuenta de solo lectura que hayas creado para consultas puede seguir leyendo el historial; lo que `cuenta_bd.sh` no
deja pasar es que otra cuenta (o todo el mundo, `PUBLIC`) pueda cambiarlo, añadirle o dar permisos sobre él.

### Volver atrás

Para volver a como estaba antes de actualizar, todo lo de antes a la vez: los ficheros de `docker/servidor` del commit
de antes (como en el paso 1), las líneas `INVENTARIO_*` de su `imagenes.sha256` en el `.env` y la copia que hizo
`actualizar.sh` antes de tocar nada (`/root/backups/inventario_antes_actualizar_<fecha>.dump.gpg`), cargada como dice
[Restaurar una copia](copias.md#restaurar-una-copia): su `migrate`, ya con el código de antes, no cambia nada. Se
pierde lo que se haya hecho después de actualizar.

Con la clave de la firma en el servidor, vuelve a poner también el `imagenes.sha256` y el `imagenes.sha256.sig` de la
versión a la que vuelves: los que guardaste en `/srv/inventario/huellas/<versión>/` (paso 3), copiados a
`/srv/inventario`. Si no los tienes, o para volver a una versión publicada sin firma, quita antes la clave
([La firma de las huellas](huella-de-las-imagenes.md#lo-que-protege-y-lo-que-no)).

Si la versión de antes no cifraba del proxy a la aplicación, deja `certs-internos/` donde está: la de antes no la usa,
y al volver a actualizar se aprovechan sus certificados.

Si la actualización cambió la versión de PostgreSQL, es más sencillo: la base de antes sigue como estaba en su
volumen. Con los ficheros de `docker/servidor` y las líneas `INVENTARIO_*` de antes, `actualizar.sh` (el de antes)
arranca la base de antes sobre él, sin cargar ninguna copia. También se pierde lo que se haya hecho después de
actualizar (está en la base nueva). Para volver a actualizar después, quita antes del volumen `postgres` la carpeta de
la versión a la que se pasó (la `19/`, por ejemplo), con lo que hubiera de antes de volver atrás (si no,
`actualizar.sh` no sigue y dice la orden).

Si la actualización pasó la imagen de la base de Debian a Alpine, vuelve primero la base sola a la de Debian, con los
ficheros de `docker/servidor` de la versión que instalaste: las dos líneas `INVENTARIO_BD_IMAGEN` de antes en el
`.env` y `actualizar.sh`, que rehace sus índices con ella (arriba). Con la clave de la firma en el servidor
(`firma-imagenes.pub`), esas dos líneas no son las del `imagenes.sha256` firmado y el paso 4 no sigue («MAL:
INVENTARIO_BD_IMAGEN_ID»): compara antes la imagen de la base con el `imagenes.sha256` de la versión de antes (`sudo
bash comprueba_imagen.sh huellas/<versión>/imagenes.sha256`, BIEN en la base) y quita la clave de la carpeta mientras
lanzas `actualizar.sh` (sin `INVENTARIO_FIRMA_OBLIGATORIA=si`); después, vuelve a ponerla. El `actualizar.sh` de antes
no lo sabe hacer, y la copia, cargada con la base aún en Alpine, tendría sus índices hechos con musl. Si dice «could
not create unique index … is duplicated», hay dos nombres que con Debian cuentan como el mismo (uno guardado ya con
Alpine, que solo cambia en una letra rara, como Ⓐ y ⓐ): la base sigue en Alpine, bien; cambia uno de los dos en la
aplicación y vuelve a lanzarlo. Después, lo demás como arriba.

Con los ficheros de antes, la aplicación vuelve a entrar en la base con `inventario`. La cuenta `aplicacion` se queda
en la base, y su línea en el `.env`, sin estorbar: al volver a actualizar, `cuenta_bd.sh` la deja otra vez como debe.
Igual con las de antes de la cuenta del escáner: el descubrimiento vuelve a entrar con `aplicacion`, el `cuenta_bd.sh`
de antes le vuelve a dar todo, también el historial, y las cuentas `escaner` e `historial` se quedan sin estorbar.

No vuelvas solo a las imágenes de antes con la base ya migrada (tampoco con `actualizar.sh`: su `migrate` no deshace
nada), ni deshagas migraciones con `manage.py migrate <aplicación> <número>`: el código de antes no conoce lo que la
base tiene de más, y alguna migración deshecha pierde datos sin avisar (las huellas de un perfil con varios
cortafuegos se quedan en la primera).
