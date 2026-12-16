# Copias de seguridad

Todo el inventario está en la base de datos: las máquinas, las IPs, el historial, los Ajustes y hasta el logo. Basta
con copiarla. Las copias van cifradas: solo se abren con la clave privada de las copias y su contraseña.

## Qué se copia y cuándo

- Cada día a las 02:30, `copia_bd.sh` (en `/srv/inventario`) copia la base entera con `pg_dump`. Si el servidor
  estaba apagado a esa hora, la hace al arrancar. La lanza `inventario-copia.timer`, que `actualizar.sh` instala y
  activa solo: no hay que hacer nada.
- La cifra según sale: en el disco no queda nada sin cifrar, ni a medias. Si la copia falla o sale vacía, termina con
  error y no deja nada. Si no hay clave, no copia y dice qué hacer.
- Las deja en `/root/backups/inventario_diarias`, una carpeta que solo ve root, con el nombre
  `inventario_<fecha>_<hora>.dump.gpg` y solo para root (600). Guarda 30 días: borra las de más de 30 días.
- `actualizar.sh` hace otra antes de cada actualización, en `/root/backups`
  (`inventario_antes_actualizar_<fecha>.dump.gpg`). Esas no se borran solas: bórralas tú cuando ya no hagan falta.
- La aplicación hace otra antes de **sobrescribir** el inventario con un Excel, en `/srv/inventario/copias`
  (`inventario_antes_de_sobrescribir_<fecha>_<hora>.dump.gpg`): desde la página (Importar → Sobrescribir) la hace el
  contenedor `tareas`, que es el que importa en segundo plano; con `importa_global --sobrescribir`, el contenedor
  web. Tampoco se borran solas. Es la única carpeta del servidor en la que escriben los dos: las diarias y las de
  antes de actualizar no están a su alcance. La cifran igual, con la clave pública de las copias, que
  `clave_copias.sh` deja en `/srv/inventario/clave-copias/clave-publica.asc` y que solo pueden leer (con ella no se
  abre ninguna copia). `actualizar.sh` prepara las dos carpetas y `compose.yaml` se las da a los contenedores web y
  tareas, con las dos variables que dicen dónde están (`INVENTARIO_COPIAS_CLAVE_PUBLICA` e
  `INVENTARIO_COPIAS_CARPETA`: no van en el `.env`). Si falta algo, la página no deja sobrescribir y dice qué falta.
  Mientras se escribe, la copia se llama `….dump.gpg.parcial`, y solo pierde el `.parcial` cuando está entera. Si
  el proceso se cae a media copia (un corte, un `docker compose stop` que no espera), el `.parcial` se queda: no
  sirve para restaurar, y `tareas` borra al arrancar los que tienen más de un día.

Para ver que funciona, y para hacer una copia ahora mismo:

```
systemctl list-timers inventario-copia.timer
sudo journalctl -u inventario-copia.service
sudo ls -lh /root/backups/inventario_diarias
sudo systemctl start inventario-copia.service
```

Las copias se quedan en el mismo servidor: si se pierde el disco, se pierden con él. Llévalas cada día a otro sitio
(`/root/backups` y `/srv/inventario/copias`) con el sistema de copias de tu organización. Guarda también, aparte,
`/srv/inventario/.env` y la carpeta `certs/`: no están en la base y sin ellos hay que volver a configurar el
servidor. El `.env` lleva además la clave que cifra las credenciales SNMP de los perfiles de acceso y la
contraseña de la cuenta de búsqueda del dominio (`INVENTARIO_CLAVE_CIFRADO`): sin ella, la copia de la base se carga
entera, pero esas credenciales hay que volver a escribirlas. Con esa clave se cifra también la del móvil de quien
tiene el [doble factor](doble-factor.md#la-clave-de-cifrado-del-servidor): sin ella, los códigos del móvil dejan de
valer. Cada uno entra con un código de recuperación y lo vuelve a activar, o un superusuario se lo quita
(`manage.py quita_doble_factor`).

Con la firma de las huellas, guarda también aparte la clave pública `/srv/inventario/firma-imagenes.pub` y la
carpeta `/srv/inventario/huellas/` (el `imagenes.sha256` y su firma de cada versión instalada, para volver atrás:
[La firma de las huellas](huella-de-las-imagenes.md#la-firma-de-las-huellas)).

## La clave

La primera vez que se lanza `actualizar.sh`, `clave_copias.sh` crea la clave de las copias en
`/root/.inventario-copias` y pide la contraseña que las abrirá: dos veces, sin que salga en pantalla, de al menos 10
caracteres. Puede ser la misma que tu contraseña de administrador de la aplicación. Si ya hay clave, no la cambia.

La clave tiene dos partes: la pública, con la que se cifra cada noche sin pedir nada, y la privada, protegida por la
contraseña, que es la única que abre las copias. Cada vez que se lanza, `clave_copias.sh` deja la pública, la de
ahora, en `clave-copias/clave-publica.asc` de su carpeta: con ella cifra la web la copia de antes de sobrescribir.

## Guarda la clave privada fuera del servidor

`clave_copias.sh` la deja en `/root/.inventario-copias/clave-privada.asc`. Es un texto corto: sácalo con
`sudo cat /root/.inventario-copias/clave-privada.asc` y guárdalo entero (de `-----BEGIN` a `-----END`) fuera del
servidor: en un fichero `clave-privada.asc` en tu PC, en un USB o en el gestor de contraseñas. Apunta también la
contraseña.

**Sin la contraseña y sin esa clave no se puede abrir ninguna copia**: si se pierde el servidor y no las tienes, sus
copias no sirven de nada.

## Restaurar una copia

Como root (por ejemplo, después de `sudo -i`). La copia se carga en una base vacía: se borra la base que hay y se crea
otra. Todo lo que se hizo después de esa copia se pierde.

Primero se paran la web, el descubrimiento, la lectura SNMP periódica y la cola de las importaciones, y se hace una
copia de cómo está ahora, por si la que vas a cargar resulta no ser la buena:

```
cd /srv/inventario
docker compose stop web descubrimiento lecturas tareas
bash copia_bd.sh
```

Después, la base vacía, a nombre de la cuenta con la que entra la aplicación (`cuenta_bd.sh --para-migrar`: todo
suyo, también el historial, hasta el final), y la copia (`gpg` pide la contraseña). La carga esa cuenta
(`--role=aplicacion`), sin los dueños que diga la copia (`--no-owner`): así todo queda a su nombre, también lo de una
copia de antes de esa cuenta, y lo que se ejecuta al cargarla (las comprobaciones de las tablas, los índices) no se
ejecuta como superusuario. La base vacía se crea desde `template0`: en una instalación que viene de las imágenes de
antes de Alpine, desde la plantilla de siempre `createdb` falla («new collation (C) is incompatible with the
collation of the template database (C.UTF-8)»); desde `template0` sale igual en todas.

```
export GNUPGHOME=/root/.inventario-copias
docker compose exec -T db dropdb -U inventario --force inventario
docker compose exec -T db createdb -U inventario --template=template0 inventario
bash cuenta_bd.sh --para-migrar
gpg --decrypt FICHERO | docker compose exec -T db pg_restore -U inventario --role=aplicacion --no-owner -d inventario
```

`FICHERO` es la copia, por ejemplo `/root/backups/inventario_diarias/inventario_20261115_0230.dump.gpg`. La línea
en la que `gpg` dice con qué clave está cifrada (`gpg: encrypted with rsa4096 key, ID …` y el nombre de la clave) es
normal: no es un error. Si `gpg` o `pg_restore` escriben algún error, la copia no se ha cargado entera: no arranques
la web y repite las cuatro órdenes de la base, con esa copia o con la que acabas de hacer.

No uses `pg_restore --clean` sobre la base que hay: solo borra lo que está en la copia, así que si después de la copia
hubo una actualización (como con las `inventario_antes_actualizar_*.dump.gpg`), sus tablas nuevas impiden borrar las
de antes y la copia no se carga.

Una copia de una base con PostgreSQL 17 se carga igual en la 19. Al revés no siempre: después de
[volver atrás](instalar.md#volver-atrás) a la 17, una copia hecha con la 19 puede no cargarse (PostgreSQL no lo
asegura).

Luego, la base al día con el código (si la copia es de antes de una actualización, le faltan sus migraciones; si no,
no cambia nada), el historial otra vez de su cuenta (`cuenta_bd.sh`, sin `--para-migrar`: la aplicación y el escáner
solo lo leen y le añaden) y todo en marcha otra vez:

```
docker compose run --rm --no-deps web python manage.py migrate --noinput
docker compose run --rm --no-deps web python manage.py prepara_grupos
bash cuenta_bd.sh
docker compose up -d
```

La próxima vez que lances `actualizar.sh`, su paso 5 puede rehacer los índices (con su copia antes): después de
cargar una copia es normal: la base recién creada no lleva la nota de con qué libc e ICU se hicieron sus índices.

### En un servidor nuevo

Prepara `/srv/inventario` como dice el README y, **antes de lanzar `actualizar.sh`**, pon en su sitio la clave
privada que guardaste (por ejemplo, pegando su texto en `/root/clave-privada.asc`). Así no crea otra y las copias
nuevas siguen con la misma:

```
sudo -i
mkdir -m 700 /root/.inventario-copias
gpg --homedir /root/.inventario-copias --batch --import /root/clave-privada.asc
bash /srv/inventario/actualizar.sh
```

Con la firma de las huellas, antes de esa última orden pon también en `/srv/inventario` la clave pública
`firma-imagenes.pub` y el `imagenes.sha256` y el `imagenes.sha256.sig` de la versión que instalas (de la carpeta
`huellas/` que guardaste o del artefacto): con `INVENTARIO_FIRMA_OBLIGATORIA=si` en el `.env`, sin la clave no
arranca nada; y sin ella en el `.env`, el servidor nuevo, sin la clave, no comprobaría la firma.

Después, trae la copia y restáurala como arriba (la copia de cómo está ahora no hace falta: la base está vacía).

Para probar una copia en un PC (con WSL), importa allí la clave igual, descífrala
(`gpg --decrypt FICHERO > copia.dump`) y cárgala con `docker/local/cargar_copia.sh`, que la borra al acabar.

## Cambiar la contraseña

```
sudo -i
export GNUPGHOME=/root/.inventario-copias
gpg --passwd 'Copias del inventario'
gpg --armor --export-secret-keys 'Copias del inventario' > /root/.inventario-copias/clave-privada.asc
```

`gpg --passwd` pide la contraseña de ahora y dos veces la nueva. Desde entonces la nueva abre todas las copias,
también las de antes. La segunda orden saca otra vez la clave privada (pide la nueva): guárdala fuera en lugar de la
que tenías, que sigue abriéndose con la contraseña antigua.

## Si se pierde la clave o la contraseña

Si se pierde solo el servidor, la clave privada que guardaste fuera y la contraseña abren las copias (ver
[En un servidor nuevo](#en-un-servidor-nuevo)). Si se pierde la contraseña, o la clave del servidor y la de fuera,
nadie puede abrir las copias que hay: no sirven. Con el servidor aún en marcha, crea una clave nueva y haz una copia
en seguida:

```
sudo -i
mv /root/.inventario-copias /root/.inventario-copias-perdida
bash /srv/inventario/clave_copias.sh
systemctl start inventario-copia.service
```

(Si queda en marcha un agente de gpg del llavero de antes, `clave_copias.sh` lo para antes de crear la clave: si no,
la clave nueva iría a ese agente, que no tiene dónde guardarla, y fallaría con «agent_genkey failed: No such file or
directory». Al acabar, tampoco deja ninguno en marcha.)

`clave_copias.sh` deja también la pública nueva en `/srv/inventario/clave-copias`, así que la web cifra ya con ella
(si hay otra instalación en el servidor, lanza también el `clave_copias.sh` de su carpeta). Guarda fuera la clave
privada nueva. Las copias de antes siguen sin poderse abrir: bórralas cuando tengas nuevas.

## Descargar y cargar la configuración

En Administración → Ajustes, abajo, quien puede cambiar los Ajustes tiene **Descargar la configuración**: un fichero
`configuracion.json` con todos los Ajustes de la página, el logo incluido. Sirve para guardarlos aparte o pasarlos a
otra instalación. Es solo eso: las máquinas, las IPs y lo demás van en las copias de la base.

**Cargar la configuración** sube uno de esos ficheros y lo aplica. Comprueba cada campo como la página y el tamaño
(512 KB como mucho): si algo no vale, o el fichero trae algo que no conoce, dice qué y no cambia nada. Lo que el
fichero no trae se queda como está.
