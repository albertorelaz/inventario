# 2. Arquitectura general

El inventario son **siete contenedores Docker en un solo servidor**: una base de datos PostgreSQL, un proxy nginx
que pone el HTTPS, y la aplicación (Django), que hace cuatro papeles según la orden con que arranca: la web, la cola
de tareas, el escáner de la red y la lectura SNMP. Todos guardan en la misma base de datos, que es lo único que
comparten.

## El esquema general

```mermaid
flowchart TB
    usuarios["Personas<br/>con su navegador"]
    subgraph servidor["Servidor · Debian con Docker"]
        subgraph entrada["Entrada"]
            proxy["<b>proxy</b><br/>nginx · HTTPS en el 443"]
            redireccion["<b>redireccion</b><br/>nginx · 8443 y 8444<br/>(opcional)"]
        end
        subgraph aplicacion["La aplicación: una sola imagen"]
            web["<b>web</b><br/>Django con gunicorn"]
            tareas["<b>tareas</b><br/>importaciones grandes<br/>y limpieza diaria"]
            lecturas["<b>lecturas</b><br/>lectura SNMP<br/>cada hora"]
            descubrimiento["<b>descubrimiento</b><br/>escáner cada 5 min,<br/>escucha ARP y puertos"]
        end
        subgraph datos["Datos"]
            db[("<b>db</b><br/>PostgreSQL 19")]
            copia["copia diaria<br/>systemd, 02:30"]
        end
    end
    subgraph organizacion["Red de la organización"]
        directorio["Directorio del dominio<br/>(opcional)"]
        equipos["Switches, routers<br/>y cortafuegos"]
        segmentos["Segmentos<br/>marcados «Escanear»"]
    end

    usuarios -->|"HTTPS"| proxy
    usuarios -.->|"otro puerto"| redireccion
    redireccion -.->|"manda a https"| proxy
    proxy -->|"HTTPS interno :8000<br/>(TLS 1.3, con su certificado)"| web
    web --> db
    tareas --> db
    lecturas --> db
    descubrimiento -->|"127.0.0.1:5433"| db
    copia -->|"pg_dump cifrado"| db
    web -->|"LDAPS o StartTLS"| directorio
    web -.->|"«Probar» un perfil"| equipos
    lecturas -->|"SNMP y API HTTPS"| equipos
    descubrimiento -->|"ARP, ping y puertos TCP"| segmentos

    classDef persona fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef borde fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef externo fill:#F1F3F4,stroke:#5F6368,color:#202124
    class usuarios persona
    class web,tareas,lecturas,descubrimiento app
    class proxy,redireccion borde
    class db,copia datos
    class segmentos,equipos,directorio externo
```

Las líneas de puntos son lo opcional o lo que solo pasa a mano. La web, las tareas y la lectura SNMP llegan a la base
por la red interna de Docker; el descubrimiento, que usa la red del propio servidor, por el puerto 5433, publicado solo
en `127.0.0.1` (nadie de fuera del servidor lo alcanza).

## Las piezas

| Contenedor | Qué hace | Imagen | Usuario | Red | Puertos | Cuándo |
|---|---|---|---|---|---|---|
| `db` | La base de datos: PostgreSQL 19, en el volumen `postgres` | la de la base (la oficial sobre Alpine, con los parches del día) | `postgres` (999), sin root | la de los contenedores | 5433, solo en `127.0.0.1` | siempre |
| `web` | La aplicación web: gunicorn sirve Django | la de la aplicación | 10001, sin root | la de los contenedores | 8000, sin publicar y solo para el proxy (TLS 1.3, los dos con certificado) | siempre |
| `tareas` | La cola de las importaciones grandes, «Sobrescribir» y «Fusionar» el Excel entero, una cada vez; y la limpieza diaria a las 00:00 UTC | la de la aplicación | 10001 | la de los contenedores | ninguno | siempre |
| `descubrimiento` | La escucha de ARP, el escáner cada 5 minutos y el escaneo de puertos cada 3 horas; entra en la base con su propia cuenta (`escaner`), que solo escribe lo que apunta el escáner | la de la aplicación | root, con el permiso NET_RAW | la del servidor | ninguno | con el perfil `descubrimiento` |
| `lecturas` | La lectura SNMP (y por API) de los equipos con perfil de acceso y la de los clústeres por la API de Proxmox VE o vCenter, cada 60 minutos | la de la aplicación | 10001 | la de los contenedores | ninguno | con el perfil `descubrimiento` |
| `proxy` | El HTTPS: certificado, protocolos, cabeceras y límite de intentos al entrar; el 80 manda a https (al puerto HTTPS publicado) | la del proxy (nginx sin root) | 101 | la de los contenedores | 80 y 443 | siempre |
| `redireccion` | Dos puertos más que solo mandan a https (al puerto HTTPS publicado), para quien entra por otro puerto | la del proxy | 101 | la de los contenedores | 8443 y 8444 | con el perfil `redireccion` |

Los perfiles se encienden en el `.env` del servidor (`COMPOSE_PROFILES`). En producción van los dos primeros: sin el
descubrimiento no hay escáner ni lectura SNMP.

## Una imagen, cuatro papeles

```mermaid
flowchart TB
    imagen["Imagen de la aplicación<br/>el mismo código, las mismas librerías"]
    imagen -->|"gunicorn config.wsgi"| web["web"]
    imagen -->|"manage.py atiende_tareas"| tareas["tareas"]
    imagen -->|"manage.py descubrimiento"| descubrimiento["descubrimiento"]
    imagen -->|"manage.py lecturas_snmp"| lecturas["lecturas"]
    web --> db[("PostgreSQL")]
    tareas --> db
    descubrimiento --> db
    lecturas --> db
    candados["Candados de la base:<br/>nunca dos limpiezas,<br/>dos lecturas SNMP<br/>ni dos importaciones a la vez"]
    db -.- candados

    classDef img fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef nota fill:#F1F3F4,stroke:#5F6368,color:#202124
    class imagen img
    class web,tareas,descubrimiento,lecturas app
    class db datos
    class candados nota
```

Así una actualización cambia todo a la vez (no puede quedar una web de un día con un escáner de otro) y no hay
mensajería entre procesos: se coordinan por la base. La misma imagen tiene un papel más fuera del servidor, el de las
[sondas](#las-sondas-de-los-segmentos-lejanos) (`manage.py sonda`, sin base). Lo que no debe ir dos veces a la vez (la limpieza diaria, una
lectura SNMP que guarda, una importación) lo impide un candado de PostgreSQL (`pg_advisory_lock`): el segundo espera o
sale sin hacer nada.

## Qué lleva cada contenedor

Cada contenedor lleva solo lo que necesita. Es la decisión de diseño que más pesa en la seguridad: el contenedor más
expuesto (el escáner, que necesita root y la red del servidor) es el que menos tiene que perder.

| | `web` | `tareas` | `lecturas` | `descubrimiento` | `proxy` |
|---|---|---|---|---|---|
| Clave que firma las sesiones | sí | sí | sí | **no** (una al azar en cada arranque) | no |
| Clave que cifra las credenciales SNMP y la del dominio | sí | sí | sí | **no** | no |
| Root | no | no | no | **sí** | no |
| Red del servidor y NET_RAW (fabricar tramas ARP) | no | no | no | **sí** | no |
| Disco de solo lectura (`read_only`) | sí | sí | sí | sí | sí |
| Sin capacidades (`cap_drop: ALL`) ni ganar privilegios | sí | sí | sí | sí, salvo NET_RAW | sí |
| Dónde puede escribir | `/tmp` y `copias/` | `/tmp` y `copias/` | `/tmp` | `/tmp` | `/tmp` |
| Tope de procesos | 256 | 256 | 256 | 256 | 64 |

Por eso la lectura SNMP no va en el descubrimiento: para leer hay que descifrar la comunidad o las claves SNMP, y el
contenedor que es root y usa la red del servidor no debe tener la clave que las descifra.

## Por dentro de la web

La aplicación es **Django 6.1 con plantillas en el servidor**: el servidor genera el HTML de cada página y el
navegador lo enseña. No hay una aplicación de JavaScript aparte ni una API: menos piezas y menos código que revisar,
y la política de contenido puede prohibir todo script que no venga del propio servidor.

### El camino de una petición

```mermaid
sequenceDiagram
    autonumber
    participant N as Navegador
    participant P as proxy (nginx)
    participant M as Capas de Django
    participant V as Vista
    participant B as PostgreSQL
    N->>P: HTTPS (TLS 1.2 o 1.3)
    Note over P: límite de 10 intentos por minuto<br/>en las páginas de entrar
    P->>M: HTTPS interno (TLS 1.3), con la IP real del navegador
    Note over M: solo se fía de esa IP si viene del proxy<br/>HTTPS, cabeceras y política de contenido<br/>sesión, CSRF, cuenta y tope de sesión
    M->>V: la petición, con su usuario
    V->>V: ¿tiene permiso para esto?
    V->>B: consulta (filtros, orden, página)
    B-->>V: filas
    V-->>M: HTML hecho con la plantilla
    Note over M,B: si la vista cambia datos, un trigger de la base<br/>guarda una foto de la fila, con quién y por qué
    M-->>P: respuesta, sin caché si hay sesión
    P-->>N: HTTPS
```

Las capas, en el orden en que pasa la petición (`MIDDLEWARE` en `config/settings.py`):

| Capa | Qué hace |
|---|---|
| `nucleo.proxy.SoloDelProxy` | Las cabeceras con la IP y el HTTPS del navegador solo valen si llegan del proxy |
| `SecurityMiddleware` | HTTPS obligatorio, HSTS (cuando se activa), `nosniff` |
| `nucleo.cabeceras.PoliticaDeContenido` | La política de contenido (CSP): scripts, estilos y conexiones, solo del propio servidor |
| `nucleo.nulos.SinNulos` | Rechaza con un 400 lo que trae un carácter nulo, que PostgreSQL no guarda |
| `WhiteNoiseMiddleware` | Sirve los ficheros estáticos (CSS, JavaScript, iconos), comprimidos y con caché |
| `nucleo.peticion.PorPeticion` | Lo que una página lee varias veces (los Ajustes, el menú, las categorías, los campos personalizados) se lee una sola vez por petición |
| Sesión, CSRF y autenticación | Las de Django: la cookie de sesión y la clave CSRF de cada formulario |
| `accesos.sesion.TopeDeSesion` | Corta la sesión a las 12 horas de entrar, aunque se use sin parar |
| `accesos.vistas.ObligaDobleFactor` | Con el doble factor obligatorio (Ajustes → Seguridad), quien aún no lo tiene solo puede activarlo o salir |
| `nucleo.cabeceras.SinCacheConSesion` | Ninguna página con datos se guarda en la caché del navegador |
| `XFrameOptionsMiddleware` | Ninguna página se puede meter dentro de otra (clickjacking) |
| `pghistory.middleware.HistoryMiddleware` | Le dice a la base quién hace cada cambio, para el historial |

### Cómo se hace una página

Casi todas las páginas salen de las mismas piezas. Cada módulo declara su modelo, su tabla, sus filtros y su
formulario, y `nucleo.rutas.rutas()` le da las seis páginas de siempre:

```mermaid
flowchart LR
    subgraph modulo["Lo que declara cada módulo"]
        modelo["Modelo<br/>(la tabla de la base)"]
        tabla["Tabla<br/>(las columnas)"]
        filtros["Filtros"]
        formulario["Formulario"]
    end
    rutas["nucleo.rutas.rutas()"]
    subgraph paginas["Las seis páginas"]
        lista["Lista"]
        ficha["Ficha"]
        alta["Alta"]
        edicion["Edición"]
        borrado["Borrado"]
        historial["Historial"]
    end
    modelo --> rutas
    tabla --> rutas
    filtros --> rutas
    formulario --> rutas
    rutas --> lista
    rutas --> ficha
    rutas --> alta
    rutas --> edicion
    rutas --> borrado
    rutas --> historial

    classDef decl fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef nucleo fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef pag fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    class modelo,tabla,filtros,formulario decl
    class rutas nucleo
    class lista,ficha,alta,edicion,borrado,historial pag
```

Lo común (los permisos, la paginación, la exportación, los campos personalizados, el historial, las notas) está una
sola vez en `nucleo/` y vale para todos. Lo propio de cada área (la ocupación de un segmento, el mapa de la red, la
revisión de un equipo descubierto) son páginas suyas. Las partes que cambian sin recargar (los filtros, las pestañas,
una lista dentro de una ficha, la ventana para crear al vuelo desde un formulario) las pide htmx al servidor, que
devuelve solo ese trozo de HTML.

### Los módulos

```mermaid
flowchart TB
    nucleo["<b>nucleo</b><br/>lo común: vistas genéricas, historial,<br/>Ajustes, búsqueda, menú, notas, etiquetas"]
    accesos["<b>accesos</b><br/>entrada, bloqueo<br/>por intentos, sesión<br/>y doble factor"]
    subgraph lugares["Lugares y personas"]
        ubicaciones["ubicaciones"]
        personas["personas"]
    end
    subgraph equiposm["Equipos"]
        maquinas["maquinas"]
        perifericos["perifericos"]
        prestamos["prestamos"]
    end
    subgraph redm["Red"]
        red["red"]
        conexiones["conexiones"]
        escaner["escaner"]
        descubrimiento["descubrimiento"]
    end
    subgraph softwarem["Software"]
        aplicaciones["aplicaciones"]
        licencias["licencias"]
        certificados["certificados"]
    end
    importacion["<b>importacion</b><br/>importar y exportar<br/>CSV y Excel, y el software<br/>de las auditorías"]
    nucleo --- accesos
    nucleo --- lugares
    nucleo --- equiposm
    nucleo --- redm
    nucleo --- softwarem
    importacion --- lugares
    importacion --- equiposm
    importacion --- redm
    importacion --- softwarem

    classDef comun fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef area fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    class nucleo,accesos,importacion comun
    class ubicaciones,personas,maquinas,perifericos,prestamos,red,conexiones,escaner,descubrimiento,aplicaciones,licencias,certificados area
```

Quince módulos (aplicaciones de Django), cada uno en su carpeta, con sus modelos, vistas, plantillas, migraciones y
pruebas. El detalle de cada uno, en [Qué hace cada pieza](05-piezas.md). El software de una auditoría
(`importacion/auditoria.py`) vive en `importacion` pero apunta el software con el código de la lectura SNMP
(`escaner/snmp/software.py`): las dos fuentes casan con el catálogo igual.

## Lo que lleva el navegador

| Librería | Versión | Para qué |
|---|---|---|
| [Tabler](https://tabler.io) | 1.8.1 | El aspecto: estilos y componentes (menús, tarjetas, pestañas, tablas, ventanas) |
| Tabler Icons | 3.55.0 | Los iconos, como fuente: el navegador solo baja los trozos que usa la página |
| [htmx](https://htmx.org) | 2.0.11 | Cambiar una parte de la página sin recargarla (filtros, pestañas, listas dentro de una ficha, la ventana de crear al vuelo) |
| [Cytoscape.js](https://js.cytoscape.org) | 3.35.0 | Dibujar el mapa de la red |
| Tabler Icons (SVG) y [Simple Icons](https://simpleicons.org) | 3.55.0 y 16.41.0 | Los iconos y los logos de las máquinas en los dos mapas: solo los que se usan, como trazos dentro de la página |

Se descargan **al construir la imagen**, con su versión exacta, y la construcción falla si la huella (SHA-256) de
algún fichero no es la esperada. Los dibujos de los iconos de los mapas no: van en el repositorio
(`conexiones/static/conexiones/iconos/`, con su huella y la nota de sus licencias), copiados tal cual por
`docker/vendor/iconos.py`. Después las sirve la propia aplicación: **el navegador nunca va a internet**, y la
política de contenido no le dejaría. Además hay unas 2.800 líneas propias de JavaScript y CSS (las de toda la aplicación,
el tema claro u oscuro, y el mapa y el diagrama de la red), sin ningún script dentro del HTML.

## Con qué se conecta fuera del servidor

| Desde | Hacia | Cómo | Para qué | Cuándo |
|---|---|---|---|---|
| Los navegadores | `proxy` | HTTPS, 443 (el 80 manda a https) | Usar la aplicación | Siempre |
| `descubrimiento` | Los segmentos marcados «Escanear» | ARP, ping y, a las IPs registradas que no contestan, 7 puertos TCP comunes | Ver quién responde y con qué MAC | Cada 5 minutos |
| `descubrimiento` | Las IPs de esos segmentos | Conectar y cerrar en unos 260 puertos TCP comunes (o los de Ajustes) y los que ya tienen abiertos; a cada puerto abierto, su saludo y una pregunta de «¿quién eres?», sin contraseñas; DNS inverso; el certificado de los puertos TLS; «/» de las webs | Puertos abiertos, qué hay en cada uno, nombre DNS, certificados, apps encontradas | Cada 3 horas |
| `descubrimiento` | Las IPs de esos segmentos | Conectar y cerrar en todos los puertos TCP (o los de Ajustes), a 300 por segundo (o el ritmo de Ajustes) | El escaneo amplio: los puertos abiertos en un número raro | Apagado; cada día, semana o 30 días si se enciende |
| `lecturas` | Los equipos con perfil de acceso | SNMP v2c o v3 (UDP 161); la API HTTPS de los cortafuegos | Puertos, MACs, vecinos, tabla ARP, software | Cada 60 minutos |
| `lecturas` | El servidor de la API de los clústeres con perfil: un nodo de Proxmox VE (TCP 8006) o vCenter (TCP 443) | HTTPS con el certificado comprobado: solo GET (y, en vCenter, abrir y cerrar su sesión) | Los hosts y las máquinas virtuales, con su host, sus vCPU, su memoria, su disco y si están encendidas | Cada 60 minutos |
| `web` | Un equipo, o el servidor de la API de un hipervisor | SNMP, la API de un cortafuegos o la de Proxmox VE o vCenter | El botón «Probar» de un perfil de acceso | A mano |
| `web` | El directorio del dominio | LDAPS (636) o LDAP con StartTLS (389), siempre cifrado | Entrar con una cuenta del dominio | Si se activa |
| El servidor | El registro de imágenes (ghcr.io) | HTTPS | Descargar las imágenes al actualizar (sin internet: se llevan en un fichero) | Al actualizar |
| `copia_bd.sh` | La base | `pg_dump` dentro del contenedor | La copia diaria, cifrada | 02:30 |
| Cada [sonda](#las-sondas-de-los-segmentos-lejanos) | `proxy` (`/sondas/api/`) | HTTPS, 443, con su token; el certificado del central, por su huella o su autoridad | Pedir su configuración y mandar lo que ha leído | Cada pasada |

Ninguna conexión sale hacia los equipos para cambiar algo: todas preguntan o comprueban. El detalle de lo que se
permite y lo que no, con el bastionado, en [Seguridad](06-seguridad.md#la-red-en-solo-lectura).

## Las sondas de los segmentos lejanos

Un segmento al que no llega el escáner (una sede lejana, una red detrás de un cortafuegos que no deja pasar el ARP)
lo lee una **sonda**: una máquina pequeña en ese segmento (Debian 13, 1 vCPU y 1 GB) que **solo tiene Docker** y
arranca **la misma imagen** que el servidor, fijada por la misma huella, con otra orden (`manage.py sonda`) y en modo
sonda (`INVENTARIO_MODO=sonda`: sin base de datos). Su `compose.yaml` (`docker/sonda`) es un solo contenedor, con la
red de la máquina y NET_RAW como el descubrimiento, el disco de solo lectura y `restart: unless-stopped`. No tiene
base, ni la clave de cifrado, ni credenciales SNMP o de API: solo la URL del central, su token y la huella del
certificado del central. La guía de cómo se instala, en [Sondas](../guia/sondas.md).

```mermaid
flowchart LR
    subgraph lejos["Segmento lejano"]
        sonda["<b>sonda</b><br/>la misma imagen<br/>manage.py sonda<br/>sin base"]
        equipos2["Equipos del segmento"]
    end
    subgraph servidor["Servidor central"]
        proxy["<b>proxy</b><br/>/sondas/api/<br/>con su tope"]
        web["<b>web</b><br/>comprueba y guarda<br/>el informe tal cual"]
        db[("<b>db</b><br/>ReporteSonda")]
        descubrimiento["<b>descubrimiento</b><br/>informes_sondas<br/>cada minuto, cuenta escaner"]
    end
    sonda -->|"ARP, ping, puertos,<br/>qué hay en cada uno,<br/>certificados y webs"| equipos2
    sonda -->|"HTTPS 443: GET su configuración,<br/>POST su informe (gzip)"| proxy
    proxy --> web
    web -->|"cuenta aplicacion"| db
    descubrimiento -->|"apunta con el código<br/>del escáner"| db

    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef borde fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef externo fill:#F1F3F4,stroke:#5F6368,color:#202124
    class sonda,web,descubrimiento app
    class proxy borde
    class db datos
    class equipos2 externo
```

- **Siempre la sonda al central**, nunca al revés: la única regla de cortafuegos es de la sonda al 443 del central.
  Cada pasada pide su configuración (`GET /sondas/api/configuracion/`: sus segmentos, los puertos, cada cuánto, los
  nombres de las webs, lo que se sabe de cada puerto (si está cerrado y cuándo se identificó) y la imagen que tiene
  que llevar) y manda lo que ha leído (`POST /sondas/api/informe/`, JSON comprimido con gzip, de un formato fijo:
  `sondas/esquema.py`).
- **Lee con el código del escáner, sin base**: `sondas/lectura.py` llama a las mismas funciones que la pasada y el
  escaneo de puertos (`escaner/motor.py`: `lee_red`, `completa_con` y `sondea`; `escaner/sondas.py`,
  `servicios.py`, `certificados.py` y `webs.py`, y de `identificacion.py`, `toca` y `queda`, que no usan la base) con lo
  que le dice su configuración en vez de las filas de la base: los mismos puertos (los de la lista y los que ya se
  conocen abiertos), lo que hay en cada uno cuando toca (los nuevos y reabiertos en el momento, los demás cada 20
  horas) y, con eso, los mismos certificados y webs.
- **La ingesta va partida por privilegios**: la web (la cuenta `aplicacion`) solo comprueba el token y el formato y
  guarda el informe tal cual (`ReporteSonda`); lo apunta el descubrimiento (`manage.py informes_sondas`, cada minuto,
  con la cuenta `escaner`), con las mismas clases que el escáner (`sondas/aplica.py`: una `Pasada` y un
  `EscaneoPuertos` que leen del informe en vez de la red: sus lectores de lo identificado, los certificados y las
  webs), así que sale lo mismo que si el central hubiera leído esa red (también los avisos S), firmado «Sonda
  <nombre>» en el historial.
- **Un segmento es de una sonda como mucho**, y el escáner del central no recorre los segmentos de una sonda (ni sus
  puertos, ni el escaneo amplio, ni lo que hay en cada puerto, ni sus certificados, ni sus webs, ni sus conflictos de
  IP) ni se conecta a sus IPs, para que no se pisen. El escaneo amplio tampoco lo hace la sonda
  ([Limitaciones](09-limitaciones.md)).
- **Se actualiza a mano**, volviendo a lanzar `instalar.sh` con la imagen nueva (`docker compose pull` y `up -d`): que
  se actualizara sola pediría el socket de Docker dentro del contenedor, que es root en la máquina. La lista de Sondas
  avisa de las que no llevan la imagen del central.

## Por qué está separado así

```mermaid
flowchart LR
    q1{"¿Necesita root<br/>o la red del servidor?"}
    q1 -->|"sí: el escáner"| d1["descubrimiento<br/>sin claves"]
    q1 -->|"no"| q2{"¿Necesita descifrar<br/>credenciales?"}
    q2 -->|"sí, cada hora"| d2["lecturas<br/>sin root ni puertos"]
    q2 -->|"sí, a petición"| q3{"¿Puede tardar<br/>minutos?"}
    q3 -->|"sí: importar un Excel grande"| d3["tareas<br/>una cada vez"]
    q3 -->|"no: una página"| d4["web<br/>detrás del proxy"]

    classDef pregunta fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    class q1,q2,q3 pregunta
    class d1,d2,d3,d4 app
```

- **Mínimo privilegio**: lo que necesita root y la red del servidor no lleva claves; lo que lleva claves no es root.
- **Lo lento no para lo rápido**: un Excel de 50.000 filas se importa en `tareas` mientras la web sigue
  respondiendo, y una lectura SNMP larga no retrasa una pasada del escáner.
- **Se actualiza sin perder trabajo**: al parar, `tareas` y `lecturas` esperan hasta 25 y 20 segundos a lo que tienen
  en marcha; lo que se corta queda marcado y no deja nada a medias (todo va en transacciones).
- **El proxy aparte**: el TLS, los límites y las cabeceras están en nginx, que es lo único publicado; la aplicación
  nunca se expone directamente.
