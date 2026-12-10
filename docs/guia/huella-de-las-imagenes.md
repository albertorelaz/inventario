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
  líneas del `.env` del servidor, y el SBOM de cada imagen (`sbom-aplicacion.cdx.json`, `sbom-proxy.cdx.json` y
  `sbom-db.cdx.json`, en CycloneDX: los paquetes del sistema y de Python que lleva, con su versión). GitHub borra
  los artefactos a los 90 días: guarda `imagenes.sha256` con la instalación (en `/srv/inventario/imagenes.sha256`).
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
coincide, con 1 si algo no y con 3 si a alguna le falta la huella.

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
`imagenes.sha256`. En el servidor, como root, en la carpeta a la que los hayas llevado (vale también para la primera
instalación: el `mkdir` no hace nada si la carpeta ya está):

```
mkdir -p /srv/inventario
sha256sum -c inventario-1a2b3c4.sha256
docker load -i inventario-1a2b3c4.tar
tar -xzf servidor-1a2b3c4.tar.gz -C /srv/inventario --strip-components=2 --no-same-owner --no-same-permissions
cp imagenes.sha256 /srv/inventario/imagenes.sha256
bash /srv/inventario/comprueba_imagen.sh /srv/inventario/imagenes.sha256
```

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
