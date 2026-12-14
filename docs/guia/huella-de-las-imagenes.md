# La huella de las imágenes

El servidor arranca tres imágenes, las tres construidas por el pipeline de GitHub Actions: la de la aplicación, la
del proxy y la de la base (`…/db`: la oficial de PostgreSQL 19 sobre Alpine, con sus parches). Antes de publicarlas en
ghcr.io, el pipeline pasa las pruebas y los exámenes de seguridad (Trivy en cada imagen, entre ellos), y publica las
mismas que ha examinado. Con su **huella** (un SHA-256) se comprueba que lo que arranca el servidor es exactamente
eso, byte a byte: ni otra imagen con el mismo nombre ni una cambiada por el camino. `actualizar.sh` no arranca una
imagen que no sea la de su huella, y `comprueba_imagen.sh` enseña las huellas de las imágenes en uso y las compara.

## Las dos huellas de cada imagen

Las dos empiezan por `sha256:` y llevan 64 cifras hexadecimales.

- **La huella del registro** es la del manifiesto de la imagen en el registro (ghcr.io). Con ella se descarga esa
  y ninguna otra (`ghcr.io/USUARIO/REPOSITORIO@sha256:…`), y es la que enseñan `docker buildx imagetools inspect` y
  `gh attestation verify`. Docker solo la sabe de las imágenes que ha
  descargado: `docker save` y `docker load` no la llevan.
- **El id de la imagen** es la huella de su configuración, que lleva a su vez la de cada una de sus capas: cambiar un
  solo byte de la imagen lo cambia. Es el mismo en cualquier Docker y después de llevarla con `docker save` y
  `docker load`, así que es el que comprueba el servidor (`INVENTARIO_IMAGEN_ID` en el `.env`).

`docker images` no siempre enseña ese id: con el almacén de imágenes de containerd (el de un Docker 29 recién
instalado), el que enseña es el de su manifiesto. El bueno lo dice `comprueba_imagen.sh`, que lo saca en los dos.

## Dónde está la huella de cada versión

Cada vez que el pipeline publica las imágenes (en `main`, con `PUBLICAR_IMAGENES=si`: un push a `main` o «Run
workflow» en `main`; las pull requests y las demás ramas no publican nunca) deja su huella en dos sitios, y en tres si
el repositorio es público:

- **El resumen de la ejecución**, en la pestaña Actions de GitHub (la ejecución, «Summary»): la tabla «Imágenes
  publicadas», con la huella del registro y el id de cada imagen, y si tienen atestación o por qué no.
- **El artefacto `imagenes-<versión>`** de esa ejecución, abajo en el mismo resumen: `imagenes.sha256`, con las
  líneas del `.env` del servidor, su firma, `imagenes.sha256.sig` (si el repositorio tiene el secreto de la firma:
  [La firma de las huellas](#la-firma-de-las-huellas)), y el SBOM de cada imagen (`sbom-aplicacion.cdx.json`,
  `sbom-proxy.cdx.json` y `sbom-db.cdx.json`, en CycloneDX: los paquetes del sistema y de Python que lleva, con su
  versión). GitHub borra los artefactos a los 90 días: guarda `imagenes.sha256` y su firma con la instalación (en
  `/srv/inventario/imagenes.sha256` e `/srv/inventario/imagenes.sha256.sig` y, para volver atrás, también en
  `/srv/inventario/huellas/<versión>/`: [Instalar](instalar.md#actualizar)).
- **La atestación de procedencia** de cada una, solo si el repositorio es público: un documento firmado (con un
  certificado de Sigstore para esa ejecución) que dice que la imagen de esa huella la construyó el pipeline de ese
  repositorio, en ese commit. La hace un trabajo aparte del que construye y del que publica, el único con permiso para
  firmar. En un repositorio privado, GitHub solo las hace con el plan Enterprise Cloud: el pipeline no la pide (el
  trabajo sale «skipped»), el resumen lo dice y la huella sigue valiendo igual.

`latest` pasa a la que se publica al final, cuando ya se ha comprobado que lo que hay en ghcr.io es lo que se ha
examinado y se ha publicado `imagenes.sha256`, y por su huella (sin volver a subirla). Si algo falla antes, se queda
donde estaba.

Así es `imagenes.sha256` (la versión es el principio del commit; las que se rehacen a mano, con «Run workflow» en
`main` y los parches de ese día, llevan detrás el día y el número de la ejecución, `1a2b3c4-2026-12-01-e57`, y las de
una ejecución relanzada, el intento, `1a2b3c4-r2`: así una etiqueta nunca pisa la de otra versión):

```
# Imágenes del inventario publicadas por el pipeline: versión 1a2b3c4 (commit 1a2b3c4…),
# 2026-11-23 10:00 UTC, https://github.com/USUARIO/REPOSITORIO/actions/runs/…
# …
INVENTARIO_IMAGEN=ghcr.io/USUARIO/REPOSITORIO:1a2b3c4
INVENTARIO_IMAGEN_ID=sha256:12d2efc0…
#   huella del registro: ghcr.io/USUARIO/REPOSITORIO@sha256:e5d54279…
INVENTARIO_PROXY_IMAGEN=ghcr.io/USUARIO/REPOSITORIO/proxy:1a2b3c4
INVENTARIO_PROXY_IMAGEN_ID=sha256:f5388ad3…
#   huella del registro: ghcr.io/USUARIO/REPOSITORIO/proxy@sha256:2b58952c…
INVENTARIO_BD_IMAGEN=ghcr.io/USUARIO/REPOSITORIO/db:1a2b3c4
INVENTARIO_BD_IMAGEN_ID=sha256:41d7a92b…
#   huella del registro: ghcr.io/USUARIO/REPOSITORIO/db@sha256:7c3e1f90…
```

## En el .env del servidor

Las líneas `INVENTARIO_*` de `imagenes.sha256` van tal cual en `/srv/inventario/.env`, en lugar de las de antes.
Cada imagen va por la etiqueta de su versión (no `latest`) y con su id. Valen con internet y sin él. Con internet, en
vez de la etiqueta puede ir la huella del registro (la de la línea «huella del registro»):
`INVENTARIO_IMAGEN=ghcr.io/USUARIO/REPOSITORIO@sha256:…`, y Docker descarga esa.

Con `INVENTARIO_HUELLA_OBLIGATORIA=si` (la de `env.ejemplo`), una imagen sin huella tampoco arranca. Vale `si`, `sí`,
`yes`, `true` o `1` (en mayúsculas o minúsculas); `no`, `false`, `0` o nada, avisa y sigue; con otra cosa,
`comprueba_imagen.sh` no adivina y falla.

`actualizar.sh` y `comprueba_imagen.sh` van con los demás ficheros de `docker/servidor` de la misma versión: al
actualizar, cópialos antes a `/srv/inventario` ([Instalar](instalar.md#actualizar)). Un `actualizar.sh` sin su
`comprueba_imagen.sh` no empieza.

Con ellas, `sudo bash /srv/inventario/actualizar.sh`:

1. Si ya está la imagen de esa huella (descargada antes o cargada con `docker load`), no la descarga; si no, la
   descarga.
2. Compara cada imagen con su huella (`comprueba_imagen.sh`): las que arranca de verdad `docker compose` en esa
   carpeta, también si un `compose.override.yaml` o `COMPOSE_FILE` le cambia la imagen a un servicio. Si alguna no
   es la suya, **no arranca**: ni pasa las migraciones (que van en la imagen nueva) ni toca los contenedores, que
   siguen con las imágenes de antes, y deja su nombre en la imagen que tenía (si no había ninguna, se lo quita a la
   descargada: un `docker compose up` a mano tampoco la arranca).
3. Si son las suyas, sigue como siempre: migraciones, arranque y copia diaria.

Un `.env` sin huella sigue funcionando: `actualizar.sh` avisa de que no puede comprobar las que no la
tienen y sigue sin comprobarlas (a menos que ponga `INVENTARIO_HUELLA_OBLIGATORIA=si`). Sin las líneas de la base, la
base es la oficial, `postgres:19`, sin comprobar.

## Comprobarla desde un puesto con internet

En un puesto de administración con Docker y una copia del repositorio, con un token de GitHub que pueda leer los
paquetes (`read:packages`), porque las imágenes son privadas:

```
docker login ghcr.io
docker buildx imagetools inspect ghcr.io/USUARIO/REPOSITORIO:1a2b3c4
```

Su `Digest` es la huella del registro: tiene que ser la del resumen de la ejecución. Si el repositorio es público, la
atestación, con la [CLI de GitHub](https://cli.github.com/) (`gh auth login` antes):

```
gh attestation verify oci://ghcr.io/USUARIO/REPOSITORIO@sha256:<huella del registro> -R USUARIO/REPOSITORIO
```

Dice si la firma es buena y de qué flujo, commit y repositorio sale la imagen. Y, ya descargadas, sus id:

```
docker pull ghcr.io/USUARIO/REPOSITORIO:1a2b3c4
docker pull ghcr.io/USUARIO/REPOSITORIO/proxy:1a2b3c4
docker pull ghcr.io/USUARIO/REPOSITORIO/db:1a2b3c4
bash docker/servidor/comprueba_imagen.sh imagenes.sha256
```

## Comprobarla en el servidor, también sin internet

```
sudo bash /srv/inventario/comprueba_imagen.sh
sudo bash /srv/inventario/comprueba_imagen.sh /srv/inventario/imagenes.sha256
sudo bash /srv/inventario/comprueba_imagen.sh ghcr.io/USUARIO/REPOSITORIO:1a2b3c4 sha256:<id o huella del registro>
```

El primero compara las imágenes que arranca `docker compose` en esa carpeta (las del `.env`, o las que ponga un
`compose.override.yaml` o `COMPOSE_FILE`) con las huellas del `.env`, y también las de los contenedores en marcha. El
segundo, las imágenes que dice ese `imagenes.sha256` con sus huellas, esté el `.env` como esté: así se comprueban
recién cargadas, antes de poner sus líneas en el `.env` (si el `.env` aún dice otras, lo apunta, pero no cuenta); si
al fichero le falta alguna de las tres (recortado o mal copiado), es «MAL»: vuelve a copiarlo entero. El tercero,
una imagen con una huella. De cada imagen dice su id, su huella del registro (si Docker la sabe), su versión y su
commit, lo que se espera y si coincide («BIEN» o «MAL»); el primero, también los contenedores en marcha que la
usan, y si alguno usa otra (por ejemplo, porque falta lanzar `actualizar.sh`), la compara también. Sale con 0 si todo
coincide, con 1 si algo no y con 3 si a alguna le falta la huella. Con la clave de la firma en el servidor, el primero
y el segundo comprueban antes la firma ([La firma de las huellas](#la-firma-de-las-huellas)): si no es buena, sale con
1 sin comparar ninguna imagen.

## La firma de las huellas

La huella dice que una imagen es la de `imagenes.sha256`. La firma dice que ese `imagenes.sha256` lo ha escrito el
pipeline, y no alguien que lo ha cambiado por el camino (en el artefacto, en el puesto de administración o al
llevarlo al servidor) para que el servidor arranque otras imágenes. El pipeline lo firma con una clave privada que
está guardada en GitHub (el secreto `FIRMA_IMAGENES` del repositorio) y deja la firma al lado, en
`imagenes.sha256.sig`. El servidor la comprueba con la clave pública, `/srv/inventario/firma-imagenes.pub`, antes de
fiarse de esas huellas.

La firma es la de `ssh-keygen` (OpenSSH, con una clave ed25519): está en GitHub y en cualquier servidor Debian que se
administra por SSH (el paquete `openssh-client`), y no necesita un llavero aparte, como el de `gpg` de las copias.

Con la clave en el servidor:

- `comprueba_imagen.sh imagenes.sha256` necesita `imagenes.sha256.sig` al lado y comprueba la firma antes que nada.
  Si falta o no es buena, dice «MAL», sale con 1 y no dice «BIEN» de ninguna imagen: sus huellas no valen.
- `actualizar.sh` (en su paso 4) solo arranca si el id de cada imagen del `.env` (`INVENTARIO_IMAGEN_ID`,
  `INVENTARIO_PROXY_IMAGEN_ID` e `INVENTARIO_BD_IMAGEN_ID`) es el de `/srv/inventario/imagenes.sha256` y su firma,
  `/srv/inventario/imagenes.sha256.sig`, es buena. Si no, no arranca nada y los contenedores siguen como estaban.
  `comprueba_imagen.sh` sin nada hace la misma comprobación. El nombre de cada imagen en el `.env` puede ser otro (la
  etiqueta de su versión, su huella del registro o el de un registro interno): lo que cuenta es el id, y después se
  compara el de la imagen que arranca `docker compose` con el del `.env`.

Sin la clave, todo sigue como antes, y `comprueba_imagen.sh` lo avisa en una línea («sin la clave de la firma no se
comprueba quién publicó estas huellas»). Con `INVENTARIO_FIRMA_OBLIGATORIA=si` en el `.env`, `actualizar.sh` tampoco
arranca sin la clave: así no basta con quitarla para saltarse la firma. Vale `si` o `no` como
`INVENTARIO_HUELLA_OBLIGATORIA`.

### Crear la clave (quien administra el repositorio, una vez)

La crea y la guarda en GitHub quien administra el repositorio. Después nadie la puede leer en GitHub, pero cualquier
workflow del repositorio la puede usar (abajo, «Lo que protege y lo que no»). En tu PC (Linux, macOS o Windows, con
OpenSSH), en una carpeta tuya:

```
ssh-keygen -t ed25519 -N '' -C inventario-imagenes -f firma-imagenes
```

Deja dos ficheros: `firma-imagenes`, la clave privada, y `firma-imagenes.pub`, la pública. La privada va sin
contraseña (`-N ''`; si aun así te la pide, deja las dos vacías) porque el pipeline no puede escribirla: la guarda el
almacén de secretos de GitHub, donde nadie la puede volver a ver en la web (tampoco quien administra el repositorio),
y el pipeline nunca la enseña (solo su huella).

1. En GitHub, en el repositorio: Settings → Secrets and variables → Actions → New repository secret. En «Name»,
   `FIRMA_IMAGENES`; en «Secret», todo lo que hay dentro de `firma-imagenes`, desde la línea
   `-----BEGIN OPENSSH PRIVATE KEY-----` hasta la línea `-----END OPENSSH PRIVATE KEY-----`, las dos incluidas.
   «Add secret».
2. Apunta la huella de la clave: `ssh-keygen -l -f firma-imagenes.pub` (la que empieza por `SHA256:`).
3. Borra la privada del PC (`rm firma-imagenes`; en Windows, `del firma-imagenes`). Si quieres una copia, guárdala
   fuera de línea (en un USB cifrado, bajo llave). Si se pierde, no pasa nada: se crea otra pareja (abajo, «Cambiar
   la clave»).
4. La próxima publicación sale firmada: el resumen de la ejecución lo dice, con la huella de la clave (tiene que ser
   la del paso 2), y su artefacto trae `imagenes.sha256.sig`. Si el secreto no es una clave privada sin contraseña,
   el trabajo falla sin publicar el artefacto, y `latest` no se mueve.
5. Cuando vayas a instalar esa versión (la primera firmada; antes no, que una sin firma ya no arrancaría), pon la
   pública en el servidor, en la carpeta de la instalación y solo de root. No es secreta, pero tiene que llegar sin
   cambios: por eso, después, se compara su huella.

   ```
   sudo install -o root -g root -m 644 firma-imagenes.pub /srv/inventario/firma-imagenes.pub
   sudo ssh-keygen -l -f /srv/inventario/firma-imagenes.pub
   ```

   La huella tiene que ser la del paso 2. Desde entonces, en cada actualización van `imagenes.sha256` e
   `imagenes.sha256.sig` a `/srv/inventario` ([Instalar](instalar.md#actualizar)). Cuando ya funcione, pon
   `INVENTARIO_FIRMA_OBLIGATORIA=si` en el `.env`.

La clave pública no va con los ficheros de `docker/servidor` de cada versión (ni en el artefacto): se pone una vez y
se queda, como el `.env` y `certs/`. Así unos ficheros de una versión cambiados no traen su propia clave.

### Cambiar la clave

Si se pierde la privada, si alguien la ha podido ver o cada cierto tiempo:

1. Crea otra pareja como arriba y pon la privada nueva en el secreto: Settings → Secrets and variables → Actions →
   `FIRMA_IMAGENES` → «Update secret». Borra la privada del PC.
2. En el servidor, añade la pública nueva debajo de la de antes (una línea cada una):
   `sudo tee -a /srv/inventario/firma-imagenes.pub < firma-imagenes.pub`. Con las dos, vale la firma de cualquiera:
   puedes instalar la primera versión firmada con la nueva y volver atrás a una firmada con la de antes.
3. Cuando ya no vayas a volver a una versión firmada con la de antes, quita su línea. Si alguien la ha podido ver,
   quítala enseguida.

### Lo que protege y lo que no

- Protege de un `imagenes.sha256` cambiado después de publicarlo: sin la clave privada no se puede firmar otro, y
  sin su firma el servidor no arranca sus imágenes.
- No protege de quien puede escribir en `/srv/inventario` como root: puede cambiar la clave pública o
  `comprueba_imagen.sh`, o arrancar lo que quiera sin `actualizar.sh` (para eso está el bastionado del servidor).
  Tampoco de unos ficheros de `docker/servidor` cambiados antes de llevarlos: no van en el artefacto firmado, salen
  de la copia del repositorio del puesto (`git archive`).
- La firma dice que lo ha publicado un workflow de este repositorio, no que el código sea bueno. Y no protege de
  quien puede escribir en el repositorio: GitHub da los secretos del repositorio a los workflows que lanza un push a
  cualquier rama (no a los de un fork), así que quien puede subir una rama puede subir con ella un workflow suyo que
  use la clave para firmar lo que quiera, o que la saque. La firma protege de los cambios después de publicar, no de
  quien tiene permiso de escritura en el repositorio: dalo solo a quien haga falta, y cambia la clave si alguien deja
  de tenerlo. Para que solo `main` pueda usarla, el secreto tendría que ir en un entorno de GitHub (environment)
  limitado a `main` y nombrado en el trabajo `publicar`; en un repositorio privado, los entornos solo están en
  algunos planes de GitHub, y hoy el pipeline no lo usa.
- No dice de qué versión es: un `imagenes.sha256` de otra versión publicada, con su firma, también es bueno (así se
  puede volver atrás). Quien cambiara por el camino el artefacto por el de una versión publicada antes haría
  instalar esa. Antes de instalar, mira que la primera línea de `imagenes.sha256` (también va firmada) dice la
  versión y el commit que quieres.
- Para volver atrás a una versión firmada, vuelven a `/srv/inventario` su `imagenes.sha256` y su
  `imagenes.sha256.sig`, los que se guardaron en `/srv/inventario/huellas/<versión>/` al instalarla
  ([Instalar](instalar.md#actualizar), paso 3): la firma no se puede rehacer, y GitHub borra el artefacto a los 90
  días. Si no los tienes, o para volver a una versión publicada sin firma (de antes del secreto), quita antes la
  clave del servidor (`sudo mv /srv/inventario/firma-imagenes.pub /root/`) y, si está,
  `INVENTARIO_FIRMA_OBLIGATORIA=si`; vuelve a ponerlas al instalar después una firmada. A una versión de antes de la
  firma (sin esta comprobación) se vuelve como siempre: su `comprueba_imagen.sh` no mira la clave.

## Llevar las imágenes con docker save y docker load

Para un servidor sin salida a internet. En el puesto de administración (con internet y la copia del repositorio en
el commit de la versión), con su `imagenes.sha256`:

```
docker login ghcr.io
docker pull ghcr.io/USUARIO/REPOSITORIO:1a2b3c4
docker pull ghcr.io/USUARIO/REPOSITORIO/proxy:1a2b3c4
docker pull ghcr.io/USUARIO/REPOSITORIO/db:1a2b3c4
bash docker/servidor/comprueba_imagen.sh imagenes.sha256
docker save -o inventario-1a2b3c4.tar ghcr.io/USUARIO/REPOSITORIO:1a2b3c4 \
  ghcr.io/USUARIO/REPOSITORIO/proxy:1a2b3c4 ghcr.io/USUARIO/REPOSITORIO/db:1a2b3c4
git archive -o servidor-1a2b3c4.tar.gz 1a2b3c4 docker/servidor
sha256sum inventario-1a2b3c4.tar servidor-1a2b3c4.tar.gz > inventario-1a2b3c4.sha256
```

`comprueba_imagen.sh` tiene que decir «BIEN» de las tres antes de guardarlas. `servidor-1a2b3c4.tar.gz` son los
ficheros de `docker/servidor` del commit de esa versión (`actualizar.sh`, `comprueba_imagen.sh`, `compose.yaml`…),
que van con ella (`git archive` solo lleva los del repositorio: nunca un `.env`). Lleva al servidor los cuatro
ficheros: el `.tar` de las imágenes, el `.tar.gz` de los ficheros, su `inventario-1a2b3c4.sha256` e
`imagenes.sha256` (y su firma, `imagenes.sha256.sig`, si el artefacto la trae). En el servidor, como root, en la
carpeta a la que los hayas llevado (vale también para la primera instalación: el `mkdir` no hace nada si la carpeta ya
está):

```
mkdir -p /srv/inventario
sha256sum -c inventario-1a2b3c4.sha256
docker load -i inventario-1a2b3c4.tar
tar -xzf servidor-1a2b3c4.tar.gz -C /srv/inventario --strip-components=2 --no-same-owner --no-same-permissions
cp imagenes.sha256 /srv/inventario/imagenes.sha256
cp imagenes.sha256.sig /srv/inventario/imagenes.sha256.sig
bash /srv/inventario/comprueba_imagen.sh /srv/inventario/imagenes.sha256
```

(Sin firma en el artefacto, sin el segundo `cp`). Con la clave de la firma en el servidor, `comprueba_imagen.sh`
dice antes que nada si la firma es buena («BIEN: la firma es buena»); si no, «MAL» y no compara ninguna imagen.

`sha256sum -c` dice si los ficheros han llegado enteros. El `tar -x` pone en `/srv/inventario` los ficheros de
`docker/servidor` de la versión, también `comprueba_imagen.sh` (no trae ni el `.env` ni `certs/`, que se quedan como
están, o se crean después en una primera instalación). Lo que dice que las imágenes son las del pipeline es su id, y
eso lo compara `comprueba_imagen.sh` con el `imagenes.sha256` que has bajado de GitHub (otra vez «BIEN» de las tres,
aunque el `.env` aún diga las de antes o no exista: lo dice, pero no cuenta). Después, las líneas `INVENTARIO_*` de
`imagenes.sha256` en `/srv/inventario/.env` (en una primera instalación, el `.env` se hace como dice el README) y
`sudo bash /srv/inventario/actualizar.sh`: como ya están, no intenta descargarlas, las vuelve a comparar con su
huella y arranca. Las de antes se quedan cargadas (`docker images`); cuando ya no hagan falta,
`docker image rm ghcr.io/USUARIO/REPOSITORIO:<la de antes>` y lo mismo con la del proxy y la de la base.

## Si no coincide

No la arranques. Mira primero lo sencillo: que las líneas del `.env` sean las de la versión que has llevado y que
estén enteras (una huella mal copiada también sale «MAL»: «no es una huella»), y que no haya en `/srv/inventario` un
`compose.override.yaml` (ni un `COMPOSE_FILE` en el `.env`) que cambie una imagen («en el .env: …, docker compose
arranca la de arriba»). Si todo eso está bien, la imagen no es la que publicó el pipeline: vuelve a descargarla
en el puesto, compara su huella del registro con la del resumen de la ejecución y, si tampoco coincide, avisa a
quien administra el repositorio: alguien ha cambiado la imagen de ghcr.io.
Mientras, los contenedores siguen con las imágenes de antes.

Si lo que sale «MAL» es la firma: mira que `imagenes.sha256` e `imagenes.sha256.sig` sean los dos del mismo
artefacto (vuelve a descargarlo y a copiarlos), que los ids de las imágenes del `.env` (`INVENTARIO_*_ID`) sean los
de ese `imagenes.sha256`, y que la huella de `/srv/inventario/firma-imagenes.pub` (`sudo ssh-keygen -l -f …`) sea la
del resumen de la ejecución. Si todo eso está bien y sigue «MAL», no instales esa versión y avisa a quien administra
el repositorio.
