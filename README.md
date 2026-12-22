# Inventario

Inventario de red y de equipos para cualquier organización: IPs y segmentos, máquinas físicas y virtuales,
personas, aplicaciones, licencias, certificados y periféricos, con un escáner que mantiene al día el estado de las
IPs. Cada organización lo instala en su servidor y carga sus datos desde Excel.

**Django 6.1 (plantillas de servidor + htmx + Tabler) · gunicorn detrás de nginx · PostgreSQL 19**, todo en Docker.

**[Guía de uso](docs/guia/README.md)**, para quien lo instala y lo usa: la primera hora, primeros pasos, categorías,
importar y exportar, el escáner, permisos, copias de seguridad...

**[Documentación técnica](docs/tecnica/README.md)**, para quien tiene que entenderlo o decidir sobre él: cómo está
montado y desplegado, el modelo de datos, qué hace cada pieza y cómo, la seguridad, la operación, el desarrollo y las
limitaciones, con sus esquemas.

## Qué hace

- **Red**: segmentos, rangos (DHCP o reservados), direcciones IP con su estado y su máquina, VRF si se activan en
  Ajustes, y los **puertos abiertos** de cada IP.
- **Máquinas**: físicas y virtuales en una sola tabla. Cada organización define sus **categorías** (Portátil,
  Hipervisor, Switch...), que forman el menú (de usuario, servidores, comunicaciones y seguridad y dispositivos). Con sus MACs, IPs, clúster
  (por plataforma: VMware, Proxmox, Hyper-V...), ubicación, usuarios y **accesos** (web, SSH, RDP, iDRAC...).
- **Personas, aplicaciones, licencias, certificados y periféricos**, con lo que caduca a la vista.
- **Escáner**: ARP y ping cada 5 minutos o los de Ajustes (el método lo averigua solo), escucha pasiva de ARP y **escaneo de puertos**
  cada 3 horas (configurable). Avisos de IPs nuevas, conflictos de IP y puertos nuevos. Las máquinas no entran solas: lo que el escáner
  encuentra sin registrar queda como IP «a revisar» hasta que una persona dice qué es.
- **SNMP** (en construcción): la lectura de switches y routers (puertos, VLANs, tabla de MACs, vecinos LLDP/CDP y
  tabla ARP) ya funciona; `manage.py snmp <IP>` enseña lo que se lee de un equipo sin guardar nada.
- **Historial de todo**: cada alta, cambio y baja, venga de la web, del escáner o de un script.
- **Importar y exportar en cada página**, en CSV o Excel: cada lista tiene su plantilla (las de máquinas, una por
  categoría; las demás salen solas de su formulario), se revisa cada fila antes de guardar y lo exportado se puede
  retocar y volver a importar.
- **Campos personalizados** en cualquier tabla, sin programar: en el formulario, la ficha, la lista, los filtros y
  las plantillas.
- **Ajustes** (Administración → Ajustes): nombre de la organización, subtítulo, logo, texto del pie, enlace al código
  fuente, VRF y escaneo de puertos.
- **Exportar a Nagios** (Ajustes → Nagios): la configuración de Nagios Core 4 (o Naemon) con los equipos en uso, las
  webs de las aplicaciones, los puertos abiertos, los certificados y SNMP, con sus grupos y sus padres; sin claves.
- **Primeros pasos** en Inicio, al instalar: lo que falta por hacer (sedes, segmentos, personas, máquinas, escáner,
  cuentas), que se da por hecho solo al mirar los datos.

## Estructura

| Carpeta | Qué hay |
|---|---|
| `config/` | Ajustes de Django (leen las variables `INVENTARIO_*`), URLs y `gunicorn.conf.py` |
| `nucleo/` | Lo común: tipos de red de PostgreSQL (`campos.py`), historial con triggers (`historial.py`), vistas genéricas de lista/ficha/alta/edición/borrado/historial (`vistas.py`, `rutas.py`), registro de cambios, notas, etiquetas, proveedores, búsqueda global, menú, acceso, Ajustes (`ajustes.py`), iconos (`iconos.py`), exportar a Nagios (`nagios/`), plantillas base |
| `ubicaciones/` | Sedes y ubicaciones |
| `maquinas/` | Máquinas (físicas y virtuales en una tabla), con sus MACs y accesos; categorías, fabricantes, modelos, clústeres |
| `red/` | VRF, segmentos, rangos, direcciones IP, puertos abiertos, la ocupación (`ocupacion.py`) y la pestaña General (`general.py`) |
| `personas/` | Personas y grupos de personas (las máquinas de cada una son las que tiene a su cargo) |
| `aplicaciones/` | Aplicaciones y dónde está desplegada cada una |
| `licencias/` | Licencias: a quién o a qué están asignadas, puestos usados y caducidad |
| `certificados/` | Certificados: en qué máquinas están, qué aplicaciones los usan y cuándo caducan |
| `perifericos/` | Periféricos (monitores, cámaras, micrófonos…) |
| `importacion/` | Importar y exportar en CSV o Excel: plantillas (escritas, por categoría y automáticas), revisión de cada fila antes de guardar y el alta en bloque |
| `escaner/` | Escáner (arp-scan, fping), escaneo de puertos (`puertos.py`), lectura por SNMP de switches y routers (`snmp/`), escucha pasiva de ARP, avisos y conflictos de IP |
| `docker/` | `servidor/` (lo que va en `/srv/inventario`), `proxy/` (la imagen de nginx) y `local/` (probar en un PC con WSL) |

Cada módulo declara solo su modelo, tabla, filtros y formulario; `nucleo.rutas.rutas()` le da las seis páginas.

## Lo que hace PostgreSQL

- `inet`, `cidr` y `macaddr` con índices GiST: "qué IPs caen en este segmento" lo resuelve la base de datos.
- Índices únicos por expresión (una IP por VRF sin mirar la máscara) y restricción de exclusión con un tipo rango
  propio (`inetrange`): dos rangos del mismo VRF no se pueden solapar.
- Historial con triggers (django-pghistory).
- Búsqueda sin tildes (`unaccent`) y por parecido (`pg_trgm`).

## Instalar en un servidor (Docker)

En el servidor hacen falta Docker, `gnupg` (las copias cifradas de la base las hace el propio servidor) y `openssl`
(las claves y el certificado de prueba de abajo): `apt-get install gnupg openssl`, sin internet desde la réplica de
paquetes interna; `actualizar.sh` no empieza sin gpg. Y la carpeta `/srv/inventario`, con los ficheros de
`docker/servidor/` de la versión que se instala. Desde una copia del repositorio, en el commit de esa versión:

```
sudo mkdir -p /srv/inventario
git archive <commit> docker/servidor | sudo tar -x -C /srv/inventario --strip-components=2 --no-same-owner --no-same-permissions
```

Sin internet, esos ficheros van en un `.tar.gz` con las imágenes (cómo se hacen y se comprueban, en [La huella de las
imágenes](docs/guia/huella-de-las-imagenes.md#llevar-las-imágenes-con-docker-save-y-docker-load)); en el servidor:

```
sudo mkdir -p /srv/inventario
sudo tar -xzf servidor-<versión>.tar.gz -C /srv/inventario --strip-components=2 --no-same-owner --no-same-permissions
```

Después, en `/srv/inventario`:

1. `.env` a partir de `env.ejemplo` (permisos 600): las imágenes con su huella (las líneas `INVENTARIO_*` del
   `imagenes.sha256` de la versión: [La huella de las imágenes](docs/guia/huella-de-las-imagenes.md)), las claves
   (`openssl rand -hex 32`), los nombres e IPs del servidor (`INVENTARIO_HOSTS`, `INVENTARIO_ORIGENES`) y la IP desde
   la que se crea la primera cuenta (`INVENTARIO_PRIMER_ACCESO`). La clave de cifrado (`INVENTARIO_CLAVE_CIFRADO`) no
   hay que generarla a mano: se deja vacía y la pone `actualizar.sh`. Tampoco las contraseñas de las cuentas con las
   que la aplicación y el escáner entran en la base (`INVENTARIO_BD_CLAVE_APLICACION`,
   `INVENTARIO_BD_CLAVE_ESCANER`). Con la firma de las huellas, pon también aquí la clave pública
   `firma-imagenes.pub`, `imagenes.sha256` e `imagenes.sha256.sig`
   ([La firma de las huellas](docs/guia/huella-de-las-imagenes.md#la-firma-de-las-huellas)).
2. El certificado HTTPS en `certs/inventario.crt` y `certs/inventario.key` (la carpeta `certs/` se crea a mano), el
   de la CA de la organización ([Instalar](docs/guia/instalar.md#antes-de-instalar)). Solo para probar, uno
   autofirmado:

   ```
   sudo openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=<nombre> -addext subjectAltName=DNS:<nombre> \
     -keyout certs/inventario.key -out certs/inventario.crt
   ```

3. `sudo bash /srv/inventario/actualizar.sh`: la clave de cifrado del `.env` si falta, y la contraseña de la cuenta de
   la aplicación en la base si falta; la primera vez, la clave de las
   copias (pide su contraseña); copia cifrada de la base (si ya existe), las carpetas `clave-copias/` y `copias/` de la
   copia que hace la web antes de sobrescribir el inventario con un Excel, descarga de las imágenes (o las que ya
   están, cargadas con `docker load` en un servidor sin internet), comprobación de su huella (`comprueba_imagen.sh`:
   si no es la del `.env`, no arranca), la cuenta de la aplicación en la base (`cuenta_bd.sh`, sin superusuario),
   migraciones, grupos de permisos, arranque y copia diaria. Para actualizar,
   antes se copian a `/srv/inventario` los ficheros de `docker/servidor` de la versión que se instala
   ([Instalar](docs/guia/instalar.md#actualizar)).
4. Guarda fuera del servidor la clave privada de las copias y una copia del `.env`
   ([Copias de seguridad](docs/guia/copias.md)).

El inventario se instala vacío. Los datos se cargan con el Excel de inventario (una hoja por lista, todo o nada), con
`manage.py importa_global`: primero `--simular` y luego de verdad
([Cargar los datos](docs/guia/instalar.md#cargar-los-datos)).

Entrar con las cuentas del dominio (Directorio Activo u otro LDAP) es opcional: se activa y se prueba en la
aplicación, en Ajustes → Dominio, y quien entra lo hace en «Solo lectura» hasta que le des edición
([Entrar con el dominio](docs/guia/ldap.md)).

| Contenedor | Qué hace |
|---|---|
| `db` | PostgreSQL 19 (volumen `postgres`); publicado solo en 127.0.0.1:5433 (`PUERTO_BD`) |
| `web` | La aplicación (gunicorn); solo la ve el proxy, por TLS 1.3 y con el certificado del proxy (los de `certs-internos/`, que hace y renueva `actualizar.sh`). Lleva `pg_dump` y `gpg` para la copia cifrada de antes de sobrescribir con un Excel: lee la clave pública de las copias en `clave-copias/` y solo escribe en `copias/` |
| `tareas` | La cola de las importaciones (`manage.py atiende_tareas`): revisa e importa en segundo plano lo grande, «Sobrescribir» (y hace antes su copia cifrada, en las mismas carpetas que `web`) y «Fusionar» el Excel entero, una cada vez; y lanza la limpieza diaria a las 00:00 UTC (con un candado: nunca van dos a la vez). La imagen de `web`, sin puertos ni permisos especiales; siempre en marcha |
| `descubrimiento` | Escucha de ARP + escáner cada 5 min (o los de Ajustes) + escaneo de puertos (cuando toca). Red del servidor y solo el permiso NET_RAW. Entra en la base con su propia cuenta (`escaner`), que solo lee lo de la red y el inventario y solo escribe lo que apunta el escáner. Solo arranca con `COMPOSE_PROFILES=descubrimiento` |
| `lecturas` | La lectura SNMP de los equipos con perfil de acceso (`manage.py lecturas_snmp`, que lanza `lee_snmp` cada «Minutos entre consultas SNMP» de Ajustes, una cada vez). Lleva la clave de cifrado de los perfiles, que `descubrimiento` no lleva: la imagen de `web`, sin root, sin puertos ni permisos especiales, en la red de los contenedores. Arranca con `descubrimiento` (`COMPOSE_PROFILES=descubrimiento`) |
| `proxy` | nginx: HTTPS en el 443 con el certificado de `certs/`; el 80 manda a https |
| `redireccion` | Dos puertos más del servidor (`PUERTO_REDIRECCION_1` y `PUERTO_REDIRECCION_2`) que solo mandan a https (al puerto HTTPS publicado), para quien entra por otro puerto. Solo arranca con `redireccion` en `COMPOSE_PROFILES` |

La primera cuenta: con la base sin usuarios, la página de entrada ofrece "Primer acceso" desde las IPs de
`INVENTARIO_PRIMER_ACCESO`; también por consola con `docker compose exec web python manage.py createsuperuser`.

Si las redes internas de Docker (172.17–172.31) chocan con una red de la organización, `docker/servidor/daemon.json`
las pasa a 10.254.0.0/16 (va en `/etc/docker/daemon.json`).

El bastionado del servidor (cortafuegos sin salida a internet, SSH, sudo, auditd, registros, actualizaciones sin
internet, contenedores con límites y la correspondencia con el ENS) está en [Bastionado del servidor](docs/bastionado.md)
y en `docker/servidor/bastionado/`.

### Variables de entorno

| Variable | Para qué |
|---|---|
| `INVENTARIO_SECRET_KEY` | Clave secreta de Django (obligatoria) |
| `INVENTARIO_CLAVE_CIFRADO` | Cifra las credenciales SNMP de los perfiles de acceso y la contraseña de la cuenta de búsqueda del dominio. La leen `web`, `tareas` y `lecturas` (no `descubrimiento`). La pone `actualizar.sh` si falta; la copia de la base no la lleva: guarda una copia del `.env` |
| `INVENTARIO_COPIAS_CLAVE_PUBLICA`, `INVENTARIO_COPIAS_CARPETA` | La copia cifrada de antes de sobrescribir el inventario con un Excel: el fichero de la clave pública de las copias y la carpeta donde la deja. La usan `web` y `tareas`. En Docker no se ponen en el `.env`: las pone `compose.yaml` (`/clave-copias/clave-publica.asc` y `/copias`, que son `clave-copias/` y `copias/` de la carpeta de la instalación) |
| `INVENTARIO_MAX_FILAS_IMPORTACION` | El máximo de filas con datos de una importación desde la página, también la del Excel entero (por defecto, 50000). `importa_global` (manage.py) no tiene máximo |
| `INVENTARIO_BD_CLAVE`, `INVENTARIO_BD_SERVIDOR`, `INVENTARIO_BD_PUERTO`, `INVENTARIO_BD`, `INVENTARIO_BD_USUARIO` | La base de datos |
| `INVENTARIO_BD_CLAVE_APLICACION` | En Docker, la contraseña de `aplicacion`, la cuenta con la que la aplicación (web, tareas y lecturas) entra en la base: no es superusuario y es la dueña de la base menos el historial, que solo puede leer y al que solo puede añadir (`cuenta_bd.sh`). `compose.yaml` la da a esos contenedores como `INVENTARIO_BD_CLAVE` (con `INVENTARIO_BD_USUARIO=aplicacion`); la del `.env`, la de `inventario`, el superusuario de la base, no les llega. La pone `actualizar.sh` si falta; si se pierde, basta con dejarla vacía y volver a lanzarlo |
| `INVENTARIO_BD_CLAVE_ESCANER` | En Docker, la contraseña de `escaner`, la cuenta con la que entra el descubrimiento: no es dueña de nada, lee lo de la red y del inventario de equipos (no las cuentas, las sesiones, las claves ni las personas) y solo escribe lo que apunta el escáner (`nucleo/cuentas_bd.py`). `compose.yaml` se la da como `INVENTARIO_BD_CLAVE` (con `INVENTARIO_BD_USUARIO=escaner`) y le deja vacía la de la aplicación. Distinta de la de la aplicación; la pone `actualizar.sh` si falta, igual |
| `INVENTARIO_HOSTS`, `INVENTARIO_ORIGENES` | Nombres e IPs con los que se entra |
| `INVENTARIO_PRIMER_ACCESO` | IPs desde las que se puede crear la primera cuenta por la web |
| `INVENTARIO_TIME_ZONE`, `TZ` | Zona horaria de la aplicación y de los contenedores (por defecto, Europe/Madrid) |
| `INVENTARIO_COOKIE_PREFIJO` | Prefijo de las cookies: distinto en cada instalación de un mismo servidor |
| `INVENTARIO_IMAGEN`, `INVENTARIO_PROXY_IMAGEN`, `INVENTARIO_BD_IMAGEN` | Las imágenes que arranca `compose.yaml`, las tres del pipeline: la aplicación, el proxy y la base (`…/db`, la oficial sobre Alpine, con sus parches y revisada con Trivy; sin ella, la oficial `postgres:19`). Por la etiqueta de su versión o por su huella del registro (`…@sha256:…`) |
| `INVENTARIO_IMAGEN_ID`, `INVENTARIO_PROXY_IMAGEN_ID`, `INVENTARIO_BD_IMAGEN_ID` | El id de cada una (`sha256:…`, el de `imagenes.sha256`): `actualizar.sh` no arranca otra ([La huella de las imágenes](docs/guia/huella-de-las-imagenes.md)) |
| `INVENTARIO_HUELLA_OBLIGATORIA` | `si` (la de `env.ejemplo`; también `sí`, `yes`, `true` o `1`): sin huella ni id, `actualizar.sh` no arranca; `no` (o nada): avisa y sigue; otra cosa es un error |
| `INVENTARIO_FIRMA_OBLIGATORIA` | `si` (también `sí`, `yes`, `true` o `1`): sin la clave de la firma de las huellas (`firma-imagenes.pub` en la carpeta de la instalación), `actualizar.sh` no arranca; `no` (o nada, como en `env.ejemplo`): sin la clave, avisa y sigue ([La firma de las huellas](docs/guia/huella-de-las-imagenes.md#la-firma-de-las-huellas)) |
| `COMPOSE_PROFILES` | Los contenedores que no arrancan siempre: `descubrimiento` (el escáner y, con él, `lecturas`, la lectura SNMP periódica) y `redireccion` (los dos puertos que mandan a https). Si se quita uno, `actualizar.sh` lo para |
| `COMPOSE_PROJECT_NAME` | Solo en una segunda instalación en el mismo servidor: otro nombre (sin él, comparte los contenedores y el volumen con la de `/srv/inventario`) |
| `PUERTO_HTTP`, `PUERTO_HTTPS`, `PUERTO_BD`, `PUERTO_REDIRECCION_1`, `PUERTO_REDIRECCION_2` | Los puertos del servidor: 80, 443 y 5433 (la base, solo en 127.0.0.1) si no se dicen, otros en una segunda instalación; los de la redirección (perfil `redireccion`), 8443 y 8444 si no se dicen |
| `INVENTARIO_DEBUG` | `1` solo para desarrollar |
| `IP_SERVICIO` | La IP del servidor en la que se publican el 80 y el 443 (y los de la redirección), si tiene varias; vacía, en todas. La línea va aunque esté vacía (`IP_SERVICIO=`, como en `env.ejemplo`): sin ella, Docker Compose avisa en cada orden de que no está puesta |
| `INVENTARIO_HSTS_SEGUNDOS` | HSTS: `0` (apagado) mientras el certificado no sea de la CA de la organización; después `3600` y, comprobado, `31536000` ([Instalar](docs/guia/instalar.md)) |
| `INVENTARIO_MINUTOS_SESION` | Minutos sin usar la aplicación tras los que hay que volver a entrar (60 si no se dice); aunque se use, a las 12 horas de entrar |
| `INVENTARIO_PROXIES` | Quién es el proxy, el único del que valen las cabeceras X-Forwarded-For y X-Forwarded-Proto: `proxy` (el de `compose.yaml`) si no se dice |

## Pipeline (GitHub Actions)

En GitHub solo corre lo que va a producción: los push a `main` (los que no llevan `[skip ci]` ni sus otras formas en
el mensaje de su último commit) y el botón «Run workflow» en `main` lanzan `.github/workflows/pipeline.yml`. Las pull
requests (también las de Dependabot) y las demás ramas no lo lanzan: se prueban en el PC, antes de fusionarlas, con
`bash docker/local/pipeline.sh`, que pasa las mismas pruebas y los mismos exámenes sin gastar minutos de Actions (sin
Sonar y sin ejecutar los cambios del propio pipeline: [Contribuir](docs/contribuir.md#probar-una-pull-request-o-una-rama)).

1. **Sonar check**: `check --deploy`, `manage.py check`, que no falte ninguna migración y todas las pruebas con
   cobertura (en dos procesos), con un PostgreSQL de usar y tirar. En `main`, el análisis de SonarQube Cloud si está el
   secreto `SONAR_TOKEN`: si su «quality gate» no pasa, avisa en el resumen de la ejecución, pero no frena (lo que
   frena son las pruebas y los exámenes de seguridad).
2. **Exámenes de seguridad**, después de Sonar check y solo si ha ido bien (con las pruebas en rojo no se publica, y
   así no gastan minutos): los del código (gitleaks, bandit, semgrep, pip-audit, osv-scanner, guarddog, la prueba
   de puertas traseras, Trivy, checkov, hadolint y shellcheck), construye las imágenes de la aplicación, del proxy y de
   la base de datos y las revisa con Trivy, y examina la aplicación arrancada con OWASP ZAP. El **Veredicto de
   seguridad** deja la tabla de resultados en la página de la ejecución y el informe completo en el artefacto
   `informe-seguridad` ([Contribuir](docs/contribuir.md#los-exámenes-de-seguridad)).
3. **Publicar imágenes**: solo en `main`, si la variable del repositorio `PUBLICAR_IMAGENES` vale `si` y lo anterior
   ha ido bien; es el único trabajo que puede escribir en ghcr.io. Sube las tres imágenes examinadas y deja la huella
   de cada una (la del registro y su id) en el resumen de la ejecución y en el artefacto `imagenes-<versión>`
   (`imagenes.sha256`, con las líneas del `.env` del servidor, y el SBOM de cada imagen en CycloneDX). Con el secreto
   `FIRMA_IMAGENES`, firma `imagenes.sha256` (`imagenes.sha256.sig`, en el mismo artefacto), y el servidor comprueba
   la firma antes de fiarse de esas huellas. `latest` pasa a la nueva al final, ya comprobada. Ver [La huella de las
   imágenes](docs/guia/huella-de-las-imagenes.md).
4. **Atestación de procedencia**: solo si el repositorio es público (en uno privado, GitHub solo las hace con
   Enterprise Cloud): después de publicar, un trabajo aparte (el único con permiso para firmar) hace una atestación de
   procedencia firmada de cada imagen. En uno privado sale «skipped» y la huella vale igual.

Además, el día 1 de cada mes revisa con Trivy las imágenes publicadas (`latest`, las del servidor) con los fallos
del día, sin pruebas, sin construir y sin publicar: si falla, «Run workflow» en `main` las rehace con los parches del
día. Dependabot abre el día 1 de cada mes una pull request por ecosistema (las librerías, las acciones, las imágenes
base y las herramientas de los exámenes, y las librerías web); sus alertas de seguridad llegan en cuanto se publica el
fallo. Lanzado a mano en otra rama, no lanza ningún trabajo (no gasta minutos: las ramas se prueban en el PC).

## Desarrollar

Con Python 3.15 y un PostgreSQL local (del 15 en adelante). python-ldap (llega con django-auth-ldap, para entrar con
las cuentas del dominio) se compila al instalarla: en Debian o Ubuntu necesita `libldap-dev libsasl2-dev`; y las pruebas
de LDAP, `slapd ldap-utils` (arrancan su propio slapd en 127.0.0.1; sin ellos, esas pruebas se saltan):

```
sudo apt-get install libldap-dev libsasl2-dev slapd ldap-utils
python -m venv ../venv && ../venv/bin/pip install -r requirements-dev.txt
export INVENTARIO_DEBUG=1 INVENTARIO_BD_SERVIDOR=localhost INVENTARIO_BD_CLAVE=<clave>
../venv/bin/python manage.py migrate
../venv/bin/python manage.py test
../venv/bin/python manage.py runserver
```

Los ficheros grandes, «Sobrescribir» y «Fusionar» el Excel entero se revisan e importan en segundo plano: en Docker
lo hace el contenedor `tareas`; en un PC sin Docker, `../venv/bin/python manage.py atiende_tareas` en otro terminal
(o, de vez en cuando, `manage.py atiende_tareas --una`, que atiende lo que haya en la cola y sale).

Para probarlo con datos, `manage.py datos_de_ejemplo` carga una organización inventada en una base vacía. Sus
segmentos (10.10.0.0/16 y 10.20.0.0/24) quedan marcados «Escanear»: si se arranca el escáner en esa instalación,
los recorre.

Tabler, sus iconos, htmx y Cytoscape.js van en `../vendor` (las mismas versiones y huellas que el `Dockerfile`). Los
datos de ejemplo de las pruebas (`nucleo/pruebas.py`) son inventados; normas en `docs/contribuir.md`.

## Licencia

Por decidir: de momento el repositorio es privado.
