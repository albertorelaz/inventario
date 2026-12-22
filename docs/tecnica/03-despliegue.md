# 3. Cómo está desplegado

Un servidor con Debian y Docker, una carpeta (`/srv/inventario`) con lo necesario para arrancarlo, y tres imágenes
que construye, examina y publica el pipeline. Instalar y actualizar es lo mismo: copiar a esa carpeta los ficheros de
la versión que se instala, poner en el `.env` la huella de sus imágenes y lanzar `actualizar.sh`.

## El camino del código al servidor

```mermaid
flowchart LR
    subgraph pc["Puesto de desarrollo"]
        rama["Rama de trabajo"]
        local["Pipeline local<br/>docker/local/pipeline.sh<br/>las mismas pruebas y exámenes"]
    end
    subgraph github["GitHub"]
        main["Rama main"]
        subgraph actions["Pipeline (GitHub Actions)"]
            pruebas["1 · Pruebas<br/>y Sonar"]
            examenes["2 · 15 exámenes<br/>de seguridad"]
            publicar["3 · Publicar<br/>las imágenes"]
        end
        ghcr[("ghcr.io<br/>imágenes con<br/>la versión y latest")]
        huella["imagenes.sha256<br/>huella de cada imagen"]
    end
    subgraph servidor["Servidor"]
        env[".env<br/>imagen y huella"]
        actualizar["actualizar.sh"]
        comprueba["comprueba_imagen.sh<br/>¿es la de la huella?"]
        compose["docker compose up"]
    end
    rama --> local -->|"en verde"| main
    main --> pruebas -->|"en verde"| examenes -->|"sin nada<br/>crítico ni alto"| publicar
    publicar --> ghcr
    publicar --> huella
    huella -->|"se copian sus líneas"| env
    env --> actualizar
    ghcr -->|"descarga, o docker load<br/>en un servidor sin internet"| actualizar
    actualizar --> comprueba -->|"coincide"| compose

    classDef pc fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef gh fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef srv fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class rama,local pc
    class main,pruebas,examenes,publicar gh
    class ghcr,huella,env datos
    class actualizar,comprueba,compose srv
```

Lo importante de este camino:

- **Solo se publica lo examinado.** Las imágenes que sube el pipeline son exactamente las que han pasado los
  exámenes (se guardan y se vuelven a cargar, no se reconstruyen), y solo si las pruebas y el veredicto de seguridad
  están en verde.
- **El servidor solo arranca lo de su huella.** Cada imagen tiene un identificador (sha256) que no se puede falsificar
  sin cambiar la imagen. El `.env` dice cuál tiene que ser y `actualizar.sh` no arranca nada si la imagen que tiene no
  es esa. Da igual de dónde haya llegado (descargada o en un fichero).
- **Sin internet también vale.** Las imágenes se pueden llevar en un fichero (`docker save` y `docker load`) desde un
  puesto que sí tenga, y se comprueban igual ([La huella de las imágenes](../guia/huella-de-las-imagenes.md)).

## El servidor

| | |
|---|---|
| Sistema | Debian 13 con Docker y su `docker compose` |
| Lo que necesita además | `gnupg` (cifra las copias en el propio servidor) y `openssl` (las claves) |
| Dónde está la instalación | `/srv/inventario`, solo para root y su grupo (permisos 750) |
| Datos | El volumen de Docker `postgres` (la base) y las copias en `/root/backups` |
| Redes internas de Docker | Si chocan con alguna de la organización, `daemon.json` las pasa a 10.254.0.0/16 |
| Salida a internet | No le hace falta: las imágenes pueden llegar en un fichero y los paquetes del sistema, de la réplica interna |

### La carpeta de la instalación

```
/srv/inventario/                     (750, root)
├── compose.yaml                     los siete contenedores
├── .env                             (600) imágenes, huellas, claves, nombres y puertos de esta instalación
├── env.ejemplo                      el .env de partida, con cada variable explicada
├── actualizar.sh                    instala y actualiza
├── comprueba_imagen.sh              compara cada imagen con su huella
├── cambia_postgres.sh               pasa los datos si cambia la versión de PostgreSQL
├── rehace_indices.sh                rehace y comprueba los índices si la imagen de la base cambia de libc
├── cuenta_bd.sh                     las cuentas de la aplicación y del escáner en la base (sin superusuario)
├── copia_bd.sh                      la copia cifrada de la base
├── clave_copias.sh                  crea la clave de las copias (una vez)
├── inventario-copia.service/.timer  la copia diaria (systemd)
├── daemon.json                      redes internas de Docker (si hace falta)
├── certs/                           (750, grupo del proxy) el certificado HTTPS y su clave (640)
├── certs-internos/                  (700) los certificados entre el proxy y la web y su autoridad (los hace actualizar.sh)
├── clave-copias/                    la clave PÚBLICA de las copias (con ella solo se cifra)
├── copias/                          (700, usuario de la aplicación) la copia de antes de «Sobrescribir»
├── imagenes.sha256(.sig)            las huellas de la versión instalada (del artefacto) y su firma
├── huellas/<versión>/               las de cada versión instalada, con su firma, para volver atrás
├── firma-imagenes.pub               la clave pública de la firma de las huellas (se pone una vez; sin ella, no
│                                    se comprueba la firma)
└── bastionado/                      los scripts y plantillas del bastionado

/root/backups/                       las copias de antes de actualizar
/root/backups/inventario_diarias/    las diarias, 30 días
/root/.inventario-copias/            el llavero de gpg de las copias (la clave privada, con contraseña)
```

```mermaid
flowchart LR
    subgraph carpeta["/srv/inventario"]
        env[".env"]
        certs["certs/"]
        internos["certs-internos/"]
        clave["clave-copias/<br/>clave pública"]
        copias["copias/"]
    end
    volumen[("volumen<br/>postgres")]
    proxy["proxy"]
    web["web"]
    tareas["tareas"]
    lecturas["lecturas"]
    descubrimiento["descubrimiento"]
    db["db"]
    env -->|"variables"| web
    env -->|"variables"| tareas
    env -->|"variables"| lecturas
    env -->|"variables, sin las claves"| descubrimiento
    env -->|"la clave de la base"| db
    certs -->|"solo lectura"| proxy
    internos -->|"proxy/, solo lectura"| proxy
    internos -->|"web/, solo lectura"| web
    clave -->|"solo lectura"| web
    clave -->|"solo lectura"| tareas
    web -->|"escribe"| copias
    tareas -->|"escribe"| copias
    db --- volumen

    classDef fich fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef cont fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    class env,certs,internos,clave,copias,volumen fich
    class proxy,web,tareas,lecturas,descubrimiento,db cont
```

## Las imágenes

| Imagen | Base | Qué lleva | Usuario |
|---|---|---|---|
| **Aplicación** (`web`, `tareas`, `descubrimiento`, `lecturas`) | `python:3.15-alpine3.25` (Alpine 3.25), fijada por su huella | Python 3.15, Django 6.1 y las 24 librerías de `requirements.txt` (cada una con su huella), `arp-scan` y `fping` (el escáner), `pg_dump` 19 y `gpg` (la copia de antes de sobrescribir), las librerías de LDAP, y Tabler, htmx y Cytoscape.js | 10001, sin root |
| **Proxy** (`proxy`, `redireccion`) | `nginx-unprivileged` en Alpine, con nginx mainline de los paquetes de nginx | nginx y su configuración | 101 |
| **Base de datos** (`db`) | `postgres:19-alpine3.25`, fijada por su huella | PostgreSQL 19 con los parches de Alpine del día, y amcheck para comprobar sus índices | `postgres` (999, como en la de Debian) |

Las tres son de Alpine (musl y busybox en lugar de glibc y las herramientas de Debian): llevan menos programas y
librerías, y menos fallos que vigilar. Al pasar a Alpine, en diciembre de 2026, la de la aplicación bajó de 488 a
264 MB y la de la base, de 755 a 452 MB; Trivy no encontró ningún fallo en sus paquetes del sistema, y en las de
Debian, más de 300 en cada una, ninguno con arreglo todavía.

Se construyen cada vez con los parches de seguridad del día (`apk upgrade`), así que un arreglo del sistema entra
aunque la imagen base aún no se haya rehecho. La de la aplicación se hace en tres etapas, para que lo que solo hace
falta para construir no llegue a la imagen final:

```mermaid
flowchart LR
    subgraph vendor["Etapa «vendor»"]
        v1["Descarga Tabler, sus iconos,<br/>htmx y Cytoscape.js"]
        v2["Comprueba la huella<br/>de cada fichero"]
        v1 --> v2
    end
    subgraph ldap["Etapa «ldap»"]
        l1["Descarga python-ldap<br/>comprobando su huella"]
        l2["Lo compila<br/>(compilador y -dev)"]
        l1 --> l2
    end
    subgraph final["Imagen final"]
        f1["Parches del día<br/>y herramientas del escáner"]
        f2["Librerías de Python<br/>con su huella"]
        f3["El código, carpeta<br/>a carpeta"]
        f4["Estáticos<br/>(collectstatic)"]
        f1 --> f2 --> f3 --> f4
    end
    v2 -->|"solo los ficheros"| f3
    l2 -->|"solo la rueda"| f2
    pip["pip se quita al acabar:<br/>la imagen solo lleva<br/>lo que usa la aplicación"]
    f4 --- pip

    classDef etapa fill:#F1F3F4,stroke:#5F6368,color:#202124
    classDef fin fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef nota fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class v1,v2,l1,l2 etapa
    class f1,f2,f3,f4 fin
    class pip nota
```

El código entra carpeta a carpeta, nombrando cada una (nada de «copiar todo»): un fichero que no sea de la aplicación
no puede colarse en la imagen.

### La huella de cada imagen

```mermaid
sequenceDiagram
    participant P as Pipeline
    participant R as ghcr.io
    participant A as Administrador
    participant S as Servidor
    P->>R: sube la imagen examinada con la etiqueta de su versión
    P->>P: lee su huella del registro y su id (sha256)
    P->>P: firma imagenes.sha256 con la clave del secreto FIRMA_IMAGENES (imagenes.sha256.sig)
    P->>A: imagenes.sha256 en el resumen de la ejecución
    A->>S: copia sus líneas INVENTARIO_* al .env
    A->>S: copia imagenes.sha256 y su firma a /srv/inventario
    S->>R: actualizar.sh descarga la imagen de esa versión
    S->>S: con firma-imagenes.pub, comprueba_imagen.sh mira la firma y que los ids del .env sean los firmados
    S->>S: comprueba_imagen.sh compara su id con el del .env
    alt coincide
        S->>S: arranca con ella
    else no coincide, o falta
        S-->>A: no arranca nada y dice cuál y por qué
    end
```

## Los puertos

```mermaid
flowchart LR
    fuera["La red de<br/>la organización"]
    subgraph servidor["Servidor"]
        p443["443 · HTTPS"]
        p80["80 · manda a https"]
        p8443["8443 y 8444<br/>(opcional)<br/>mandan a https"]
        p5433["5433 · la base<br/>solo 127.0.0.1"]
        p8000["8000 · la web<br/>sin publicar, solo TLS<br/>con el certificado del proxy"]
    end
    fuera --> p443
    fuera --> p80
    fuera -.-> p8443
    fuera -. "no llega" .-x p5433
    fuera -. "no llega" .-x p8000

    classDef abierto fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef opcional fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef cerrado fill:#FDECEA,stroke:#C62828,color:#4A0B0B
    classDef externo fill:#F1F3F4,stroke:#5F6368,color:#202124
    class p443,p80 abierto
    class p8443 opcional
    class p5433,p8000 cerrado
    class fuera externo
```

Si el servidor tiene varias IPs, el 80 y el 443 se publican solo en la de los usuarios (`IP_SERVICIO`). Los puertos se
pueden cambiar en el `.env` (una segunda instalación en el mismo servidor usa otros). Las redirecciones a https (la
del 80 y la de los puertos extra) mandan al puerto HTTPS publicado (`PUERTO_HTTPS`), no siempre al 443: si no, la de
una segunda instalación en el 9080 llevaría a la primera. nginx no lee el entorno: al arrancar, `puerto-https.sh` (en
la imagen del proxy) deja el puerto en un fichero de `/tmp` que incluye `nginx.conf`.

## Los secretos

| Secreto | Dónde está | Quién lo usa | Si se pierde |
|---|---|---|---|
| Clave secreta de Django (`INVENTARIO_SECRET_KEY`) | `.env` (600, root) | `web`, `tareas`, `lecturas` (el descubrimiento usa una al azar) | Se pone otra: se cierran las sesiones abiertas |
| Clave de la base (`INVENTARIO_BD_CLAVE`) | `.env` | La base: su superusuario, `inventario` (no llega a la aplicación) | Se cambia en la base y en el `.env` |
| Contraseña de la cuenta de la aplicación en la base (`INVENTARIO_BD_CLAVE_APLICACION`) | `.env`; la crea `actualizar.sh` si falta | `web`, `tareas`, `lecturas` (como `aplicacion`) | Se deja vacía en el `.env` y `actualizar.sh` pone otra (`cuenta_bd.sh` se la pone a la cuenta) |
| Contraseña de la cuenta del escáner en la base (`INVENTARIO_BD_CLAVE_ESCANER`) | `.env`; la crea `actualizar.sh` si falta, distinta de la de la aplicación | descubrimiento (como `escaner`) | Igual que la de la aplicación |
| Clave de cifrado (`INVENTARIO_CLAVE_CIFRADO`) | `.env`; la crea `actualizar.sh` si falta | `web`, `tareas`, `lecturas` | Las credenciales SNMP y la del dominio guardadas no se pueden leer: hay que volver a escribirlas. **Guarda una copia del `.env` fuera del servidor**: la copia de la base no la lleva |
| Clave del certificado HTTPS | `certs/inventario.key` (640, grupo del proxy) | `proxy` | Se pide otro certificado |
| Claves de los certificados internos | `certs-internos/`: la de la autoridad, solo root y en ningún contenedor; la de web, solo su usuario (10001); la del proxy, su grupo | `actualizar.sh` (la autoridad), `web`, `proxy` | `actualizar.sh` hace otras solo |
| Clave pública de las copias | `clave-copias/` y el llavero de root | `copia_bd.sh`, `web`, `tareas` | Se saca otra vez de la privada |
| **Clave privada de las copias** | El llavero de root, con contraseña, **y una copia fuera del servidor** | Solo para restaurar | Sin ella y su contraseña, ninguna copia se puede abrir |

Ningún secreto está en el repositorio ni en las imágenes: el `.env` no está en git, y gitleaks examina en cada
publicación el repositorio entero con toda su historia.

## Actualizar

Un solo script hace todo, en este orden:

```mermaid
sequenceDiagram
    autonumber
    actor A as Administrador
    participant S as actualizar.sh
    participant G as gpg
    participant D as Docker
    participant B as Base de datos
    A->>S: sudo bash /srv/inventario/actualizar.sh
    S->>S: la clave de cifrado del .env (si falta, la crea)
    S->>G: copia cifrada de la base, antes de tocar nada
    S->>S: permisos de certs/ y copias/
    S->>D: las imágenes del .env (descarga o las ya cargadas)
    S->>S: comprueba_imagen.sh: ¿es la de la huella?
    alt otra imagen
        S-->>A: no sigue, todo como estaba
    end
    S->>D: certificados entre el proxy y la web (los que faltan o caducan pronto)
    S->>B: si cambia la versión de PostgreSQL, pasa los datos y comprueba cada tabla
    S->>B: si su imagen cambia de libc o de ICU, rehace los índices y los comprueba
    S->>D: para tareas y lecturas
    S->>B: las cuentas, para migrar: todo de la aplicación (cuenta_bd.sh --para-migrar)
    S->>B: migraciones y grupos de permisos
    S->>B: el historial, otra vez solo para leer y añadir (cuenta_bd.sh)
    S->>D: arranca todo con las imágenes nuevas
    S->>S: activa la copia diaria (si no lo estaba)
    S-->>A: estado de los contenedores
```

- **La copia de antes** queda en `/root/backups/inventario_antes_actualizar_<fecha>.dump.gpg`. Sin ella no sigue:
  con el contenedor de la base parado, lo arranca (`docker start`, como `cambia_postgres.sh`) para hacerla; sin
  contenedor pero con su volumen (`docker compose down`), para, porque no sabe con qué imagen ni con qué
  `compose.yaml` leer esos datos, y dice cómo arrancarla como estaba: con la `INVENTARIO_BD_IMAGEN` de antes y, si
  es de antes de la 18 (el volumen `datos`), con el `compose.yaml` de antes. Con otra imagen, o una de antes de la 18
  con el `compose.yaml` de ahora (su `VOLUME` monta un volumen anónimo encima), arrancaría vacía y se copiaría y se
  migraría esa base vacía. Solo sin contenedor ni volumen es la primera instalación.
- **Si cambia la versión de PostgreSQL** (como de la 17 a la 19), `cambia_postgres.sh` pasa los datos a una base
  nueva en una sola transacción, comprueba que cada tabla tiene las mismas filas y deja la de antes como estaba.
- **Si la imagen de la base cambia de libc o de ICU** (como de la de Debian a la de Alpine), los datos sirven tal
  cual, pero no sus índices de textos: glibc y musl no pasan igual a minúsculas algunos caracteres raros (los del
  español, igual), y cada ICU puede ordenar distinto. `rehace_indices.sh` hace una copia cifrada, deja parado lo que
  escribe en la base, la arranca con la imagen nueva sobre el mismo volumen, rehace sus índices (`REINDEX`), los
  comprueba todos con amcheck, con cada fila de su tabla, y apunta en la base con qué libc e ICU (así sabe si una vuelta
  se cortó a medias, o cómo estaba una base sin contenedor). Si algo no está bien, vuelve a la imagen de antes, con sus
  índices rehechos, y no sigue.
- **La aplicación entra en la base con su propia cuenta**, `aplicacion`, que no es superusuario y es la dueña de la
  base; **el escáner, con la suya**, `escaner`, que solo puede lo que le da la aplicación al migrar
  (`nucleo/cuentas_bd.py`); y **el historial es de una tercera**, `historial`, que no entra: la aplicación y el
  escáner solo lo leen y le añaden. `cuenta_bd.sh` las prepara (las crea si no están, les pone la contraseña del
  `.env` y pasa lo que haya a nombre de quien debe). Antes de migrar, con `--para-migrar`, deja también el historial a
  nombre de la aplicación, porque una migración puede cambiar sus tablas; después, otra vez sin la opción. El
  superusuario, `inventario`, solo se usa desde dentro del contenedor de la base: la copia diaria, el paso de versión
  y restaurar.
- **La cola de importaciones y la lectura SNMP se paran antes de migrar**: no escriben con el código de antes en la
  base de después. Lo que estuviera en marcha en la cola queda «Interrumpida», sin nada guardado a medias (una revisión
  vuelve sola a la cola); una lectura SNMP a medias se queda con lo que ya había guardado y la siguiente lee todo otra
  vez.
- **Si algo falla, para ahí.** Si falla antes de parar la cola y la lectura SNMP (en la copia, las imágenes, su huella
  o el paso a otra versión de PostgreSQL), los contenedores y la base siguen como estaban. Si falla después, al migrar
  por ejemplo, no deshace nada: esas dos se quedan paradas, y la base puede quedar con unas migraciones hechas y otras
  no. Se vuelve atrás a mano, como dice el punto siguiente.
- **Volver atrás**: los ficheros y las líneas del `.env` de la versión de antes, y la copia de antes de actualizar.
  Si cambió la versión de PostgreSQL, ni eso: la base de antes sigue en su volumen
  ([Volver atrás](../guia/instalar.md#volver-atrás)). Si cambió la libc de la imagen de la base, primero vuelve la base
  sola: las dos líneas `INVENTARIO_BD_IMAGEN` de antes en el `.env` y el `actualizar.sh` de esta versión (el de antes
  no sabe), que rehace y comprueba sus índices con ella; después, lo demás.

## Las copias de seguridad

```mermaid
flowchart LR
    subgraph cuando["Cuándo"]
        diaria["Cada día, 02:30<br/>(systemd)"]
        antes["Antes de cada<br/>actualización"]
        sobrescribir["Antes de<br/>«Sobrescribir» el<br/>inventario con un Excel"]
    end
    dump["pg_dump<br/>de toda la base"]
    gpg["Cifrada al vuelo<br/>con la clave PÚBLICA<br/>(nada en claro en el disco)"]
    subgraph donde["Dónde"]
        d1["/root/backups/<br/>inventario_diarias<br/>30 días"]
        d2["/root/backups"]
        d3["/srv/inventario/copias"]
    end
    fuera["Recogida desde fuera<br/>del servidor<br/>(con el bastionado)"]
    privada["Clave PRIVADA, con<br/>contraseña: la única<br/>que las abre. Solo<br/>root, y una copia fuera"]
    diaria --> dump
    antes --> dump
    sobrescribir --> dump
    dump --> gpg
    gpg --> d1
    gpg --> d2
    gpg --> d3
    d1 --> fuera
    privada -.->|"restaurar"| fuera

    classDef cuando fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef proc fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef clave fill:#FDECEA,stroke:#C62828,color:#4A0B0B
    class diaria,antes,sobrescribir cuando
    class dump,gpg proc
    class d1,d2,d3,fuera datos
    class privada clave
```

- **Cifradas con clave pública**: la copia de cada noche y la web solo pueden cifrar. Abrir una copia necesita la
  clave privada, que solo puede leer root, y su contraseña, que no se guarda en el servidor. Quien se lleve las
  copias no puede leerlas.
- **Comprobadas al hacerse**: una copia vacía o que no empieza como un volcado de PostgreSQL da error y no se guarda.
- **Restaurar**: en una base vacía, que `cuenta_bd.sh --para-migrar` deja a nombre de la cuenta de la aplicación; la
  carga esa cuenta (`pg_restore --role=aplicacion --no-owner`: lo que se ejecuta al cargarla no se ejecuta como
  superusuario), luego las migraciones y, al final, `cuenta_bd.sh` deja el historial otra vez solo para leer y añadir
  ([Restaurar una copia](../guia/copias.md#restaurar-una-copia)).
- **La configuración** (Ajustes, categorías, catálogos) también se descarga y se carga aparte, en un fichero
  ([Descargar y cargar la configuración](../guia/copias.md#descargar-y-cargar-la-configuración)).

## El bastionado del servidor

El bastionado (endurecer el servidor: cortafuegos, SSH, sudo, auditoría, registros, actualizaciones sin internet) está
**preparado y probado** en un Debian 13 con Docker, con sus scripts en `docker/servidor/bastionado/`, una comprobación
que se puede pasar cuando se quiera y la forma de deshacerlo. **Aplicarlo en el servidor está pendiente** de que lo
haga el administrador del servidor, con la [guía](../bastionado.md#el-día-que-se-aplica).

Lo que hace, por capas, en [Seguridad](06-seguridad.md#las-capas); todo el detalle, en
[Bastionado del servidor](../bastionado.md).

## Una segunda instalación en el mismo servidor

Se puede tener otra (de pruebas, por ejemplo) en otra carpeta, con otro `COMPOSE_PROJECT_NAME`, otros puertos y otro
prefijo de las cookies en su `.env`: sus contenedores, su volumen y sus sesiones no se mezclan con los de la primera.
La copia diaria y el descubrimiento son solo de la instalación principal.
