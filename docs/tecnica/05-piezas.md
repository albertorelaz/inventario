# 5. Qué hace cada pieza

**La aplicación son quince módulos de Django, pero se entiende mejor en once partes, por lo que hacen.** Cinco son
lo que se usa a diario (las listas y las fichas, la red, las conexiones, el software y las personas); dos trabajan
solas, sin que nadie las lance (el escáner y la lectura SNMP), y llenan una tercera, el descubrimiento, que revisa una
persona; y las tres últimas son las herramientas de alrededor: importar y exportar, los ajustes y el mantenimiento, y
las cuentas.

Cada parte se cuenta igual: **qué hace** (lo que ve quien la usa), **cómo lo hace** (la idea y las decisiones que
importan) y **dónde está** (los ficheros, para quien tenga que tocarla). Los tres procesos con más pasos (una pasada
del escáner, una ronda de la lectura SNMP y una importación) llevan su diagrama de flujo.

## Las once partes

```mermaid
flowchart LR
    subgraph lared["La red"]
        gestion["Switches, routers<br/>y cortafuegos"]
        equipos["Los equipos<br/>de la red"]
    end
    subgraph solas["Lo que va solo"]
        snmp["5 · Lectura SNMP<br/>cada hora"]
        escaner["3 · Escáner<br/>cada 5 minutos"]
    end
    subgraph inventario["El inventario"]
        redp["2 · Red<br/>segmentos e IPs"]
        conexiones["6 · Conexiones<br/>puertos y cables"]
        cola["4 · Descubrimiento<br/>la cola"]
        maquinas["Máquinas"]
        servicios["8 · Software, licencias<br/>y certificados"]
        personas["9 · Personas<br/>y préstamos"]
    end
    usuarios(["Quien usa<br/>la aplicación"])
    cuentas["11 · Cuentas<br/>y entrada"]
    listas["1 · Listas, fichas<br/>y formularios"]
    importar["7 · Importar<br/>y exportar"]
    ajustes["10 · Ajustes y<br/>mantenimiento"]

    equipos -->|"ARP, ping y puertos"| escaner
    gestion -->|"SNMP y API,<br/>solo lectura"| snmp
    escaner -->|"quién responde"| redp
    escaner -->|"lo que no conoce"| cola
    snmp -->|"puertos, MACs y vecinos"| conexiones
    snmp -->|"lo que no conoce"| cola
    cola -->|"dar de alta<br/>o asociar"| maquinas
    cola -->|"dar de alta<br/>una web"| servicios
    usuarios --> cuentas --> listas
    listas --> inventario
    importar --> inventario
    ajustes -.->|"plazos y frecuencias"| solas

    classDef persona fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef auto fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef herramienta fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef externo fill:#F1F3F4,stroke:#5F6368,color:#202124
    class usuarios persona
    class redp,conexiones,cola,maquinas,servicios,personas app
    class escaner,snmp auto
    class cuentas,listas,importar,ajustes herramienta
    class equipos,gestion externo
```

| Parte | Qué hace | Módulos |
|---|---|---|
| [1. Listas, fichas y formularios](#1-listas-fichas-y-formularios) | Las páginas de las 50 tablas: la lista con sus filtros y columnas, la ficha con pestañas, el alta, la edición, el historial y las notas; el buscador e Inicio | `nucleo` |
| [2. Red](#2-red-vrf-segmentos-rangos-e-ips) | El direccionamiento: VRF, segmentos, rangos e IPs, el estado de cada IP, la ocupación de cada segmento y sus puertas de enlace | `red` |
| [3. Escáner y avisos](#3-el-escáner-y-los-avisos) | Quién responde en cada segmento y con qué MAC, los conflictos de IP, los puertos abiertos y los avisos | `escaner` |
| [4. Descubrimiento](#4-el-descubrimiento) | Las colas de lo que aparece en la red sin estar en el inventario (los equipos y las webs de los puertos abiertos), y los perfiles de acceso para leer los equipos | `descubrimiento` |
| [5. Lectura SNMP](#5-la-lectura-de-los-equipos-de-red) | Lo que dicen los switches, routers y cortafuegos: sus puertos y VLAN, su tabla de MACs, sus vecinos, su tabla ARP y su software | `escaner/snmp` |
| [6. Conexiones](#6-las-conexiones) | Los puertos de cada equipo, las MACs que se ven en cada uno y los cables entre equipos; el mapa de la red y la vista de cables | `conexiones` |
| [7. Importar y exportar](#7-importar-y-exportar) | Las plantillas de cada tabla y el Excel entero, de ida y vuelta, con una revisión antes de guardar nada | `importacion` |
| [8. Software, licencias y certificados](#8-software-licencias-y-certificados) | Las aplicaciones y dónde están, qué pasa si falla una, el software instalado, las licencias y los certificados con su caducidad | `aplicaciones`, `licencias`, `certificados` |
| [9. Personas y préstamos](#9-personas-lugares-y-préstamos) | Las personas y sus grupos, las sedes y ubicaciones, lo que tiene cada persona, los préstamos, las líneas móviles y los periféricos | `personas`, `ubicaciones`, `prestamos`, `perifericos` |
| [10. Ajustes y mantenimiento](#10-ajustes-y-mantenimiento) | Los ajustes de la instalación, las categorías y el menú, los campos personalizados, la comprobación de datos y la limpieza diaria | `nucleo` |
| [11. Cuentas y entrada](#11-cuentas-y-entrada) | Las cuentas locales y las del dominio, los grupos de permisos, el bloqueo por intentos y el registro de accesos | `accesos`, `nucleo` |

## 1. Listas, fichas y formularios

**Qué hace.** Cada una de las 50 tablas tiene las mismas páginas: una **lista** con filtros, columnas a elegir, orden,
páginas y descarga; una **ficha** con pestañas; el **alta**, la **edición** y el **borrado**; su **historial** de
cambios y sus **notas**. Encima de todo, un **buscador** que busca en todas las tablas a la vez y la página de
**Inicio**, con lo que hay pendiente.

**Cómo lo hace.** Lo común está escrito una sola vez. Cada módulo declara cuatro cosas de su tabla (el modelo, las
columnas, los filtros y el formulario) y una llamada a `rutas()` le da todas sus páginas (está dibujado en
[Arquitectura](02-arquitectura.md#cómo-se-hace-una-página)). Así, una mejora en las listas llega a las 50 a la vez, y
una tabla nueva cuesta poco más que su modelo.

- **Filtrar sin recargar.** Al cambiar un filtro, el navegador pide al servidor solo la tabla, con htmx, y la cambia en
  su sitio; la dirección de la página se pone al día, así que un filtro se puede guardar en favoritos o mandar por
  correo.
- **Crear al vuelo.** Junto a cada desplegable de un formulario, un botón **+** abre el alta de lo que se elige en él
  en una ventana, sin salir de la página, y al guardar lo deja elegido. Es la misma vista de alta, con el mismo
  formulario, los mismos permisos y el mismo historial; solo cambian sus campos, que llevan delante «ventana-» para no
  confundirse con los de la página, y la respuesta: sin página (204), con lo creado en una cabecera que lee
  `inventario.js`. El botón solo sale a quien puede crear eso, y la vista lo vuelve a comprobar. El alta sabe para
  qué desplegable es (`?para=maquinas.maquina.host`): guarda dentro de una transacción y, si lo creado no saldría en
  ese desplegable (un anfitrión que no es de servidor, una máquina que no se presta), la deshace, historial incluido, y
  la ventana dice por qué. Lo que depende de otro campo de la página (la sede de la ubicación, el equipo del puerto)
  lo mira `inventario.js`: si no casa, lo añade sin elegirlo. Si llegan dos ventanas (dos **+** seguidos con el
  servidor lento), solo se pinta la del último.
- **Las columnas** que elige cada uno se guardan por cuenta y por lista (PreferenciaLista).
- **La descarga** de una lista («Exportar»), con sus filtros puestos, sale en CSV o en Excel de dos formas: «Lo que
  ves» (las columnas que se ven, hasta 100.000 filas) o con las columnas de la plantilla de importación de esa tabla,
  para retocarlo y volver a subirlo (hasta 20.000 filas: ese libro se monta entero en memoria, y con más se vuelve a
  la lista con un aviso para filtrarla). El CSV va con «;» y en UTF-8 (lo abre bien Excel), y con un apóstrofo delante
  de lo que Excel tomaría por una fórmula.
- **El historial** lo escribe la propia base de datos, con disparadores, en cada cambio: quién, cuándo, desde qué
  página y, si no fue una persona, qué proceso («Escáner», «SNMP», una importación) y por qué. Está en
  [Modelo de datos](04-modelo-de-datos.md#el-historial-de-cambios).
- **El buscador** busca en cada tabla como el «Buscar» de su propia lista, sin mirar tildes ni mayúsculas: una
  consulta por tabla (en las apps encontradas, unas pocas más para saber si las que salen ya están en el inventario,
  solo de esas: `encontradas.pon_situacion`), con un tope de resultados, y solo en las tablas que esa cuenta puede ver. Una IP registrada va directa a su ficha.
- **Inicio y las tarjetas de las fichas.** Cada módulo añade sus líneas a la tarjeta «Pendientes» de Inicio (los
  equipos descubiertos sin revisar, lo que caduca, las personas que se van...) y sus tarjetas a las fichas de los
  demás (la ficha de una máquina enseña «Si se para», que es de las aplicaciones), sin tocar la página del otro: cada
  uno las declara en su `inicio.py` o su `fichas.py`. Si una falla, va al registro y no tira la página.

```mermaid
sequenceDiagram
    autonumber
    actor P as Persona
    participant N as Navegador
    participant W as Aplicación web
    participant B as PostgreSQL
    P->>N: marca un filtro
    N->>W: pide solo la tabla, con los filtros (htmx)
    W->>W: comprueba la sesión y el permiso de ver
    W->>W: arma la consulta con los filtros y las columnas de esa cuenta
    W->>B: una consulta, con la página pedida
    B-->>W: las filas
    W-->>N: el trozo de HTML de la tabla
    N->>P: cambia la tabla y la dirección, sin recargar
```

Crear al vuelo, paso a paso:

```mermaid
sequenceDiagram
    autonumber
    actor P as Persona
    participant N as Navegador
    participant W as Aplicación web
    participant B as PostgreSQL
    P->>N: pulsa el + junto a «Ubicación»
    N->>W: pide el alta de una ubicación para la ventana (htmx), con la sede elegida
    W->>W: comprueba la sesión y el permiso de añadir
    W-->>N: solo el formulario, con sus campos con «ventana-» delante
    N->>P: abre la ventana con la sede ya puesta
    P->>N: rellena y pulsa Guardar
    N->>W: manda el formulario (htmx)
    W->>B: lo guarda, con su historial, como en la página
    W->>B: ¿sale en el desplegable de «Ubicación»? Si no, lo deshace y vuelve el formulario con el porqué
    W-->>N: 204 y en una cabecera el id y el texto de lo creado
    N->>P: cierra la ventana y deja la ubicación nueva elegida
```

La ficha de una máquina es la que más reúne, y es un buen ejemplo de cómo encajan las piezas:

```mermaid
flowchart LR
    maquina(["Ficha de<br/>una máquina"])
    subgraph pestanas["Sus pestañas"]
        ips["IPs"]
        macs["MACs"]
        abiertos["Puertos abiertos"]
        licencias["Licencias"]
        certificados["Certificados"]
        dered["Puertos de red, MACs vistas<br/>y enlaces (equipos de red)"]
    end
    subgraph tarjetas["Sus tarjetas"]
        conectada["Conectada a:<br/>switch y puerto"]
        sesepara["Si se para:<br/>a qué afecta"]
        visto["Visto por última vez"]
    end
    comun["Historial y notas"]

    maquina --> pestanas
    maquina --> tarjetas
    maquina --> comun

    classDef centro fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef parte fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef comunes fill:#F1F3F4,stroke:#5F6368,color:#202124
    class maquina centro
    class ips,macs,abiertos,licencias,certificados,dered,conectada,sesepara,visto parte
    class comun comunes
```

**Dónde está.** En `nucleo/`: `rutas.py` (las páginas de cada tabla), `vistas.py` (las vistas genéricas),
`filtros.py`, `columnas.py`, `descargas.py`, `historial.py`, `busqueda.py`, `pendientes.py` (Inicio), `tarjetas.py`
(las tarjetas de las fichas), `menu.py` y `crear.py` (crear al vuelo); la lista que se repinta, en
`nucleo/templates/nucleo/inc/lista_tarjeta.html`, y la ventana de crear al vuelo, en
`nucleo/templates/nucleo/ventana.html` y `nucleo/static/inventario/inventario.js`. La descarga de las listas, en
`importacion/exportar.py`.

## 2. Red: VRF, segmentos, rangos e IPs

**Qué hace.** Guarda el plan de direcciones: los segmentos (con su VLAN, su puerta de enlace y su sede), los rangos
(DHCP o reservados) y cada IP, con su máquina y su **estado**. De cada segmento enseña su **ocupación** (cuántas IPs
hay en cada estado y cuáles quedan libres, con un mapa de casillas) y su pestaña General, con lo que hay que mirar.
Los VRF (tablas de rutas separadas, donde la misma IP puede repetirse) son opcionales: se encienden en Ajustes
(«Usa VRF»), y sin ellos no salen ni en el menú ni en los formularios.

**Cómo lo hace.**

- **PostgreSQL entiende de redes.** Las IPs, los segmentos y las MACs se guardan con los tipos de red de PostgreSQL
  (`inet`, `cidr` y `macaddr`), no como texto. Así la base compara y ordena las direcciones como direcciones, y
  responde ella a «¿qué segmento contiene esta IP?»: el más pequeño que la contiene, en su mismo VRF. Ese segmento
  **no se guarda en la IP**: se calcula al pedirlo, así que nunca se queda desfasado al crear o cambiar un segmento.
- **Las reglas, en la base.** Que una IP o un segmento no se repitan en su VRF, o que dos rangos no se solapen, lo
  impide PostgreSQL ([las reglas](04-modelo-de-datos.md#las-reglas-que-pone-la-propia-base-de-datos)).
- **La ocupación se calcula sin recorrer las direcciones**: utilizables − registradas − DHCP dinámico sin registrar
  = libres. Vale igual para una red /16. Solo el mapa de casillas va una a una, y por eso llega hasta /22 (1.024
  direcciones).
- **Las puertas de enlace y las VLAN** las rellena la lectura SNMP: al acabar cada ronda, con las direcciones de los
  equipos que enrutan. Lo que se lee de la red manda sobre lo escrito a mano, y el cambio queda en el historial. Solo
  en los segmentos IPv4 de la tabla global y que no agrupan a otros: los de un VRF no se tocan, porque el equipo no
  dice de qué VRF es cada dirección. Si un segmento tiene dos routers (HSRP o VRRP), no se cambia nada.

Los seis estados de una IP, y quién la mueve de uno a otro:

| Estado | Qué quiere decir |
|---|---|
| Asignada | En uso por su máquina |
| Revisar | Algo no cuadra (responde con una MAC que no es la esperada, o no se sabe de quién es): que la mire una persona |
| Candidata a liberar | Asignada, pero lleva 45 días sin responder (los días se cambian en Ajustes): quizá se pueda liberar |
| Reservada | Ocupada aunque no conteste (una IP que se guarda para algo); el escáner no la pasa nunca a candidata |
| Rango DHCP | De un rango DHCP: su equipo cambia, y el escáner no la toca |
| Conflicto de IP | Dos equipos la usan a la vez: rojo hasta que se arregla |

```mermaid
flowchart LR
    nueva(["IP que responde<br/>y no está registrada"])
    asignada["Asignada"]
    revisar["Revisar"]
    candidata["Candidata<br/>a liberar"]
    reservada["Reservada"]
    conflicto["Conflicto de IP"]

    nueva -->|"con la MAC de<br/>una sola máquina"| asignada
    nueva -->|"con otra MAC<br/>o sin MAC"| revisar
    asignada -->|"45 días sin responder"| candidata
    asignada -->|"responde otra MAC"| revisar
    revisar -->|"sin máquina, responde la<br/>MAC de una sola: se enlaza"| asignada
    candidata -->|"responde su MAC"| asignada
    reservada -->|"responde su MAC"| asignada
    candidata -->|"otra MAC o sin MAC"| revisar
    reservada -->|"otra MAC o sin MAC"| revisar
    asignada -.->|"un conflicto<br/>que se repite"| conflicto
    conflicto -.->|"deja de verse:<br/>vuelve a su estado"| asignada

    classDef bien fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef mirar fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef mal fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    classDef gris fill:#F1F3F4,stroke:#5F6368,color:#202124
    class asignada,reservada bien
    class revisar,candidata mirar
    class conflicto mal
    class nueva gris
```

Todos los cambios del diagrama los hace el escáner, cada uno con su motivo en el historial, firmado «Escáner». Las
líneas de puntos valen desde cualquier estado salvo Rango DHCP. **El escáner nunca borra ni libera una IP**: lo más
que hace es proponerlo (Candidata a liberar); liberarla es cosa de una persona.

**Dónde está.** En `red/`: `models.py` (las tablas y los estados), `ocupacion.py`, `general.py` (la pestaña General de
segmentos e IPs), `snmp.py` (las puertas de enlace y las VLAN) y `fichas.py`. Los tipos de red, en
`nucleo/campos.py`.

## 3. El escáner y los avisos

**Qué hace.** Cada 5 minutos recorre los segmentos marcados «Escanear» y apunta quién responde, cómo y con qué MAC.
Con eso pone al día el estado de las IPs (el apartado anterior), detecta los **conflictos de IP**, da de alta las IPs
nuevas, manda a la cola lo que no conoce y crea los **avisos**. También dice de cada máquina cuándo se vio por última
vez y la pasa sola de Activa a Apagada, y al revés. Cada 3 horas, además, mira los **puertos abiertos** de las IPs
registradas.

**Cómo lo hace.** Va en el contenedor `descubrimiento`, el único con la red del propio servidor, y no necesita ninguna
credencial: solo escucha y pregunta. Una pasada, paso a paso:

```mermaid
flowchart TB
    inicio(["Cada 5 minutos,<br/>en punto en el reloj"])
    lee["1 · Lee los segmentos con «Escanear»,<br/>sus IPs y la MAC que se espera en cada una"]
    mismo{"¿El segmento está en el<br/>mismo cable que el servidor?"}
    arp["2 · Barrido ARP<br/>(da la MAC y ningún<br/>cortafuegos lo para)"]
    ping["2 · Ping y unos pocos<br/>puertos TCP<br/>(redes detrás de un router)"]
    calidad{"3 · ¿Contestan al menos la mitad<br/>de los equipos fijos del segmento?"}
    descarta["Se descarta la pasada<br/>de ese segmento: aviso E"]
    estados["4 · Pone al día cada IP:<br/>última respuesta, MAC vista y<br/>cambios de estado, con su motivo"]
    altas["Da de alta las IPs nuevas<br/>que responden (nunca borra ni libera)"]
    cola["5 · Lo que no conoce,<br/>a la cola de descubiertos"]
    guarda["6 · Guarda el histórico<br/>de respuestas y los avisos"]
    vivas["7 · Visto por última vez y<br/>Activa / Apagada de las máquinas"]

    inicio --> lee --> mismo
    mismo -->|"sí"| arp
    mismo -->|"no"| ping
    arp --> calidad
    ping --> calidad
    calidad -->|"no"| descarta
    calidad -->|"sí"| estados
    estados --> altas --> cola --> guarda --> vivas

    classDef paso fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef pregunta fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef mal fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    classDef reloj fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class lee,arp,ping,estados,altas,cola,guarda,vivas paso
    class mismo,calidad pregunta
    class descarta mal
    class inicio reloj
```

Las decisiones que más importan:

- **El método lo averigua solo.** Primero prueba ARP por la tarjeta del servidor que está en ese segmento (o por la
  principal); si alguien contesta, ese segmento está en el mismo cable. Si no contesta nadie, usa ping y, a las IPs
  registradas que no responden al ping, siete puertos TCP comunes: muchos equipos no responden al ping pero sí a
  algún puerto.
- **El control de calidad evita falsas alarmas.** Si en un segmento no contesta ni la mitad de los equipos que llevan
  más de un día respondiendo sin parar, lo raro es la pasada (un corte, un cortafuegos), no los equipos: esa pasada no
  cuenta para nada y sale un aviso E («Escáner sin visibilidad»). Así un fallo de red no llena el inventario de IPs
  candidatas ni de máquinas apagadas.
- **También escucha.** Además del barrido, el contenedor escucha todo el rato el ARP que circula por la red. Así ve lo
  que un barrido no puede ver: un Windows que intenta coger una IP ocupada, pregunta antes («sonda ARP»), ve que la
  tiene otro y se retira. Ese intento también es un conflicto.
- **Los conflictos, por tipos.** Dos MACs a la vez en la misma IP (duplicada), un intento como el de arriba, o MACs
  que se turnan (un cambio de equipo). Solo los que se repiten ponen la IP en «Conflicto de IP»; uno puntual solo se
  enseña. En un rango DHCP solo cuenta el primero, porque que una IP dinámica cambie de equipo es lo normal.
- **Apagada, con cuidado.** Una máquina pasa sola a Apagada si lleva 24 horas sin verse (otro plazo de Ajustes), pero
  solo si el escáner sigue mirando su segmento, o el switch donde se vio su MAC se sigue leyendo bien. Si no se cumple
  ninguna de las dos (el escáner no mira su segmento y ese switch no se lee), no se apaga. Si vuelve a verse, pasa a
  Activa. Las averiadas, las retiradas y las excluidas del descubrimiento no se tocan nunca.
- **Los plazos se cuentan en pasadas.** Los umbrales (cuándo una pasada va retrasada, cuántas respuestas hacen un
  conflicto real) se pensaron para pasadas de 5 minutos y se cuentan en pasadas: siguen valiendo si en Ajustes se
  espacian.

**El escaneo de puertos** (cada 3 horas, solo TCP) intenta abrir una conexión con unos 260 puertos comunes (o con los
de Ajustes) de cada IP registrada, más los que ya tiene abiertos esa IP, y la cierra. Un puerto nuevo queda «Nuevo», con un aviso P, hasta que
alguien lo confirma; uno que deja de responder pasa a «Cerrado», pero solo si la IP sigue viva (de un equipo apagado no
se cierra nada). De paso, apunta el nombre DNS de cada IP (por DNS inverso), crea en la máquina el acceso que
corresponde a un puerto de gestión (web, SSH, RDP...), lee el certificado de los puertos HTTPS y pide la página de
inicio de los puertos web (las apps encontradas: ver el descubrimiento, abajo). Los dos últimos pasos van fuera de la
transacción del escaneo: si fallan, los puertos ya están guardados y el resultado lo dice. Los dos piden cada puerto a
la IP y, después, con los nombres que se le conocen (`escaner/nombres.py`, abajo): un servidor con varias webs en la
misma IP enseña cada una, con su certificado, solo a quien la pide por su nombre.

**Qué hay en cada puerto** (antes de los certificados y las webs). Dos piezas, aparte a propósito:

- `escaner/servicios.py` **lee la red y no toca la base** (ni importa Django): `identifica(ip, puerto)` devuelve un
  `Identificado` (servicio, producto, versión, lo que contesta, riesgo, si habla TLS o HTTP, la huella del
  certificado), datos simples que van y vuelven en JSON (`como_dict()` / `de_dict()`, que vuelve a limpiar lo que
  llega). Así lo usa también la sonda de un segmento lejano (`sondas/lectura.py`), que manda lo que ve. Por puerto: escucha lo que dice al conectar
  (2 s) y, si calla, prueba los saludos por orden (primero los que tocan a ese número, `PISTAS`): TLS (y HTTP dentro),
  HTTP, AJP (CPing), JDWP, Java RMI, Redis (PING y HELLO), Memcached (version), MongoDB (isMaster, buildInfo y
  listDatabases solo con los nombres, para saber si pide usuario), AMQP (la cabecera del protocolo), MQTT (CONNECT sin
  usuario, y DISCONNECT), RDP (la petición X.224 de conexión), Zookeeper (srvr) y PostgreSQL (SSLRequest). Cada
  saludo en su conexión; 3 s por operación, 16 KB leídos como mucho y 25 s por puerto. Lo de HTTP se reconoce por las
  cabeceras y la página de «/» (Docker, Kubernetes, kubelet, Elasticsearch, Jenkins...): solo etcd pide una segunda
  ruta, `/version`, porque en «/» no dice nada. Nunca manda usuarios ni contraseñas ni nada que cambie algo; a
  `NO_SE_TOCAN` (impresoras, protocolos industriales) no les manda nada; a `BASICOS` (SMB, LDAP, Kerberos...) solo TLS
  y HTTP. Lo recibido se limpia como en `webs.py` (sin caracteres de control ni invisibles, con su largo) y lo que no
  se entiende (BSON, tablas de AMQP o largos que mienten) da «no se reconoce», nunca una excepción.
- `escaner/identificacion.py` **lo apunta**: a cada puerto abierto no cerrado, cada 20 horas como mucho (`RELEER`; el
  que se acaba de abrir, siempre), 20 a la vez y 4 por IP, fuera de cualquier transacción; cada puerto se apunta en la
  suya, con `select_for_update` y el motivo «Identificado en IP:puerto». Un fallo (no conecta, no acaba a tiempo) solo
  pone al día cuándo se preguntó: se queda lo de antes. El servicio de la lista se cambia solo si estaba vacío, era el
  del número del puerto o el que se reconoció antes (no el de una persona). Con riesgo, un aviso **S** por puerto, con
  el prefijo «Puerto N/tcp » de los de P: no se repite (ni revisado) mientras siga el mismo riesgo; se cierra al dejar
  de estarlo, al cambiar de riesgo (y sale el nuevo) o al cerrarse el puerto (`PuertoAbierto.save()`, como los P).
  Los de un VRF no dan aviso (los avisos llevan la IP sola). Lo de una sonda lo apunta igual, con el lector de su
  informe en vez de `servicios.identifica` (`lee(..., sonda=...)`, firmado «Sonda <nombre>»); la sonda decide a qué
  puertos preguntar con `toca` y lo que quedará de cada uno con `queda` (sin la base), con lo que le dice su
  configuración.

Lo que habla TLS o HTTP (`tls`, `http`) entra después en `certificados.que_leer` y `webs.que_leer`, en cualquier
número; un puerto de los que suelen ser web en el que se reconoció otra cosa no se pide como web, ni los de
`webs.NO_SON_WEB` (WSD en el 5357 y el 5358, WinRM en el 5985, el 5986 y el 47001: Windows los sirve por HTTP.sys sin
ser una página). Lo deciden `certificados.es_tls` y `webs.como_web`, que no usan la base: la sonda elige con ellas lo
mismo.

**El escaneo amplio** (`EscaneoAmplio` en `escaner/puertos.py`, con `manage.py puertos --amplio`) es una tarea aparte
(«puertos amplio», que el reloj mira cada hora), apagada en Ajustes: todos los puertos (o los de Ajustes) de las
mismas IPs, con `sondas.abiertos_a_ritmo`, que reparte las conexiones puerto a puerto entre las IPs (`en_orden`) y no
pasa de N por segundo (un cubo de turnos; las conexiones a la vez, las que hacen falta para ese ritmo con 1 s de
espera). Medido en 127.0.0.1: 65.535 puertos a 5000 por segundo, 13 s y 40 MB. Apunta la fecha al empezar (si se
para, no vuelve a empezar en una hora), no lee el DNS y lo que encuentra lo apunta como el de puertos (y después lo
identifica, con sus certificados y sus webs). Los dos guardan con el mismo cerrojo de PostgreSQL
(`pg_advisory_xact_lock`) y un puerto solo se cierra si no se ha visto abierto después de empezar ese escaneo: el
amplio, que tarda horas, no cierra lo que el de puertos vio entretanto. El de puertos prueba en cada IP, además de los
comunes, los que tiene abiertos: lo que encuentra el amplio se vigila desde entonces. Ninguno de los dos recorre los
segmentos de una sonda; allí la sonda prueba los comunes y los que ya se conocen abiertos (el amplio no se hace).

**Los avisos** son lo que una persona debería mirar. Cada uno lo revisa una persona, y uno igual no se repite mientras
está sin revisar, ni en los 7 días siguientes:

| Aviso | Qué dice | De dónde sale |
|---|---|---|
| A | Una MAC conocida responde en una IP que es de otra máquina | Escáner, tabla ARP |
| B | Responde una IP que no estaba registrada (se da de alta) | Escáner, tabla ARP |
| D | Una IP responde con otra MAC, o hay un conflicto de IP | Escáner |
| E | El escáner no ve bien un segmento (pasada descartada) | Escáner |
| P | Un puerto nuevo abierto | Escaneo de puertos |
| S | Un servicio expuesto: algo que cualquiera puede usar sin contraseña (Redis, la API de Docker...) o que no debería estar a la vista (JDWP, AJP) | Escaneo de puertos (lo que contesta cada uno) |
| U | Un equipo desconocido conectado a un puerto de un switch | Lectura SNMP |
| L | Un enlace distinto del apuntado (según LLDP/CDP) | Lectura SNMP |

**Dónde está.** En `escaner/`: `motor.py` (la pasada), `sondas.py` (ARP, ping, puertos, DNS y certificados: no tocan
la base), `altas.py` (qué IP se da de alta y cómo), `conflictos.py`, `escucha.py` (la escucha de ARP), `puertos.py`
(el escaneo de puertos y el amplio), `servicios.py` (qué hay en cada puerto: no toca la base), `identificacion.py`
(lo apunta, con sus avisos), `certificados.py`, `webs.py` (la página de inicio de los puertos web), `nombres.py` (los nombres con los que se piden
las webs y sus certificados), `vivas.py` (Visto y Apagada), `parametros.py`
(los plazos) y `periodicas.py` (el reloj: cada tarea en su propio proceso y en punto, y nunca dos pasadas de la misma
tarea a la vez). Se lanza con `manage.py descubrimiento`.

## 4. El descubrimiento

**Qué hace.** Junta en una cola, **Equipos descubiertos**, todo lo que aparece en la red y no está en el inventario,
venga de donde venga. Una persona revisa cada uno: **Dar de alta** (crea la máquina con lo detectado), **Asociar** (es
una máquina que ya existe: le pasa la MAC y la IP) o **Ignorar** (con un motivo). También guarda los **perfiles de
acceso**: las credenciales para leer los equipos por SNMP o por la API de un cortafuegos, con un botón «Probar».

**Cómo lo hace.**

```mermaid
flowchart LR
    subgraph fuentes["De dónde llega"]
        escaner["El escáner"]
        macs["La tabla de MACs<br/>de los switches"]
        arp["La tabla ARP de<br/>routers y cortafuegos"]
        vecinos["Los vecinos LLDP/CDP<br/>que no se reconocen"]
        plantilla["La plantilla<br/>Resultado de escaneo"]
    end
    apunta{"¿Ya está en<br/>el inventario?"}
    nada["No entra"]
    pendiente["Pendiente<br/>(una fila por MAC<br/>o, sin ella, por IP)"]
    alta["Dado de alta:<br/>una máquina nueva"]
    asociado["Asociado a una<br/>máquina que ya existe"]
    ignorado["Ignorado,<br/>con su motivo"]

    escaner --> apunta
    macs --> apunta
    arp --> apunta
    vecinos --> apunta
    plantilla --> apunta
    apunta -->|"sí"| nada
    apunta -->|"no"| pendiente
    pendiente -->|"Dar de alta"| alta
    pendiente -->|"Asociar"| asociado
    pendiente -->|"Ignorar"| ignorado
    ignorado -.->|"Volver a pendientes"| pendiente
    alta -.->|"si su máquina ya no lo tiene<br/>y vuelve a verse"| pendiente

    classDef fuente fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef pregunta fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef estado fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef gris fill:#F1F3F4,stroke:#5F6368,color:#202124
    class escaner,macs,arp,vecinos,plantilla fuente
    class apunta pregunta
    class pendiente,alta,asociado estado
    class ignorado,nada gris
```

- **Una fila por equipo.** Se reconoce por su MAC (o por su IP, si no trae MAC); si ya está en la cola, se pone al día
  (cuándo y dónde se vio, con qué IP). Las MACs aleatorias de los móviles no cuentan (cambian solas), salvo las de las
  máquinas virtuales de QEMU/KVM, que parecen de ese tipo pero son fijas.
- **Lo detectado se casa con los catálogos**: el fabricante por el nombre que da el equipo o, si no, por los primeros
  dígitos de su MAC; el sistema operativo, por sus textos. Solo propone: rellena el formulario de alta y una persona
  lo confirma.
- **Revisar es todo o nada.** Dar de alta crea la máquina, le añade la MAC y la IP y revisa sus avisos, todo en una
  transacción: si algo falla, no queda nada a medias. Si la MAC o la IP ya son de otra máquina, no cambia nada y dice
  por qué.
- **La cola se limpia sola**: un pendiente que no se ve en 30 días y un ignorado que no se ve en 180 se borran. Los
  dados de alta y los asociados no se borran nunca: dicen de dónde salió cada máquina.
- **Las credenciales de los perfiles van cifradas** en la base (Fernet, con una clave derivada de la del `.env` del
  servidor, que no va en las copias de seguridad). Ninguna página las enseña. «Probar» lee el equipo con el perfil, en
  ese momento y sin guardar nada, y solo lo puede usar la administración.

**Las apps encontradas** son la otra cola: las webs de la red interna, para darlas de alta como aplicaciones.

- **Lo que lee el escáner** (`escaner/webs.py`, detrás de los certificados en cada escaneo de puertos): un GET de «/» a
  cada puerto web que acaba de ver abierto (por su servicio o su número), por HTTPS en los puertos TLS y por HTTP en
  los demás, con el otro esquema una vez si la respuesta dice que era ese. La petición la escribe a mano (sin
  `urllib` ni `requests`, que podrían leer un proxy o credenciales del entorno): Host, un User-Agent y las cabeceras
  de cualquier GET (Accept, `Accept-Encoding: identity` y `Connection: close`), sin cookies ni credenciales; 5 segundos
  por operación, 20 por puerto y 256 KB como mucho; TLS sin comprobar la cadena. Solo sigue las redirecciones a la
  misma IP y a uno de los puertos web que acaba de ver abiertos en ella (3 como mucho): a otro puerto (uno cerrado, el
  9100 de una impresora) no se conecta. Adónde redirige se apunta con el nombre en ASCII y limpio (una IPv6 con zona,
  «%», no se entiende) y 500 caracteres como mucho. 20 lecturas a la vez, fuera de cualquier transacción; cada web se
  apunta en la suya. Una leída bien no se relee en 20 horas (una que falló, en 2).
- **Por su nombre** (`escaner/nombres.py`): después de la de la IP, cada puerto se pide con sus nombres: los que ya
  tienen fila en él, los del inventario de esa IP (`Conocidos.de`: el nombre DNS de la IP, el de su máquina si tiene
  algún punto, los de las URLs de las aplicaciones desplegadas en ella y los de las que van a esos nombres o a su forma
  corta; nunca los de otra máquina ni los de una aplicación sin desplegar) y los del certificado que enseña a la IP (CN
  y SAN DNS, de sus 200 primeros, `POR_CERTIFICADO`; un certificado que cryptography no lee entero, por una extensión
  repetida o un nombre de tipo raro, da lo que se entienda, sin parar el paso; un comodín no se pide ni añade nombres).
  El nombre va en el SNI y en Host; la
  conexión, siempre a la misma IP (no se resuelve: `create_connection` recibe la IP). Cada nombre se comprueba antes
  (`valido`): ASCII (IDNA, el de otras letras en «xn--» que vuelve igual), partes LDH de 1 a 63, 253 en total,
  minúsculas, sin el punto del final; nada que parezca una IP (también en hexadecimal o con la última parte en
  cifras), ni «localhost», ni caracteres de control, invisibles o de formato. Topes (`para` y `topes`): por puerto,
  los que ya tienen fila (todos) y 10 nuevos: primero los de las aplicaciones desplegadas en ese puerto
  (`Conocidos.del_puerto`) y después, por turnos, los demás del inventario y los del certificado (estos, en lo que
  dejen libre de 10 las filas que no están descartadas), los que hace más que no se piden primero; cuándo se pidió
  cada uno se guarda por puerto y paso (NombresProbados: `probados_en` y `apunta_probados`, que olvida los que ya no
  son del puerto), así que con más de 10 se prueban todos en unas pocas pasadas. Por pasada, 30 por IP y 1000 en
  total, primero los que ya tienen fila; 4 a la vez por IP. Lo que no vale o no cabe se cuenta en el resultado y en el
  log. Los nuevos, solo con la de la IP recién leída (si responde HTTP o falla su saludo TLS); los que tienen fila,
  con su RELEER (o REINTENTAR si falló; la que no enseña nada suyo se leyó bien: RELEER). `ultima_vez`: la de la IP,
  cada vez que su puerto se ve abierto; la de un nombre, solo cuando se lee y enseña algo suyo. Una que tiene fila y
  ahora no enseña nada suyo (`sin_nada_propio` da el porqué) se queda con lo de antes y ese porqué en `error`, sin
  verse: así la limpieza la borra pasados sus días. Una redirección al mismo nombre (o a la IP) se sigue con las reglas
  de siempre; a otro nombre, se apunta. Una nueva solo se guarda si responde, acaba en su propio puerto y no enseña lo
  mismo que la de la IP (`sin_nada_propio`: esquema, código, ruta, título, servidor, tipo, adónde redirige y huella,
  sin el nombre ni la IP en las URLs), para que un servidor de una sola web no dé una fila por nombre. La de la IP es
  la leída en esa pasada o, si no toca o no responde, lo guardado de ella (`la_de_la_ip`, con `huella`), así que la
  comparación vale aunque cada una se lea con su tiempo. El paso de los certificados hace lo mismo con el SNI (sin la
  condición de respuesta: hay servidores que sin nombre no saludan) y apunta cada huella una vez, así que cada web
  queda enlazada con el suyo. Sus textos (CN, SAN, emisor) se guardan sin caracteres de las categorías C de Unicode
  (un NUL no cabe en un texto de PostgreSQL: `certificados._texto`, la única limpieza), y cada certificado se apunta
  en su savepoint: uno que la base no admite (DatabaseError) o que falla por otra cosa se cuenta en los errores, una
  vez por certificado e IP, y no para el paso.
- **Lo que guarda** (WebEncontrada, una fila por puerto abierto y nombre: `host` vacío es la de la IP; única por
  puerto y host): el código, la URL final, el título (con las entidades traducidas, sin caracteres de control y
  recortado), el servidor, el tipo, adónde redirige, la huella del certificado que enseña y el de Certificados con esa
  huella. Es texto de la red: se enseña siempre escapado y solo la URL es un enlace, si es http o https. El nombre lo
  ha comprobado el escáner.
- **Ya en el inventario** se calcula, no se guarda (`encontradas.py`): un despliegue en la máquina de la IP con su
  puerto, su puerto abierto con aplicación, o la URL de acceso de una aplicación que va a su IP o a un nombre de su
  máquina con su puerto; su puerto, también el del final de las redirecciones que se siguen y el de adónde redirige si
  es su IP o un nombre de su máquina (`a_su_maquina`). Una leída por un nombre, solo por la URL que va a ese nombre
  (el despliegue y el puerto abierto no dicen cuál de las webs del puerto es), y solo si el inventario pone la
  aplicación en su máquina: desplegada en ella, en cualquier puerto, o el nombre de su URL es uno de los de su máquina
  o su IP (`sitios_de`); entonces el nombre corto vale por el largo. Una aplicación cuya URL va a ese nombre pero no
  está desplegada en su máquina (una copia, o la de un proxy inverso sin su despliegue en el proxy) no casa, y la
  ficha lo dice (`sin_desplegar`). La de la IP de un puerto con leídas por un nombre no casa con las aplicaciones de
  esas (con la que se dio de alta cada una y con las que casan por su URL), salvo con las de la del nombre al que
  manda (adónde redirige o la URL final, a ese nombre y a uno de sus puertos: `_adonde_va`), con las que casa también.
  Esas dos se calculan en Python (`_casan`), también para la consulta (`_calculadas`, por pk, solo de las nuevas que
  han respondido como web; el filtro del estado va el último, así que solo de las que dejan los demás filtros); las
  demás, en la consulta. Con unas pocas consultas, las mismas para cualquier número de filas, en la lista (una
  anotación con `Exists` y las condiciones de las URLs, para filtrar) y en la tabla (las aplicaciones de cada fila).
- **Revisar**: «Dar de alta como aplicación» abre el formulario de la aplicación relleno con lo leído y, si la IP es de
  una máquina, crea también su despliegue, todo en una transacción con la web bloqueada; «Descartar» y «Volver a
  mostrar» van por POST. Si se borra la aplicación, sus webs vuelven a nuevas (una señal). La limpieza diaria borra
  las nuevas que no se ven en 30 días y las descartadas en 180.

**Dónde está.** En `descubrimiento/`: `apuntar.py` (cómo entra un equipo en la cola), `revision.py` (los tres botones),
`catalogo.py` (el fabricante y el sistema operativo), `probar.py`, `cifrado.py` y `limpiezas.py`; de las apps
encontradas, `encontradas.py` (si ya están en el inventario y su revisión), `fichas.py` (su tarjeta en la ficha de la
máquina), `inicio.py` y `senales.py`.

## 5. La lectura de los equipos de red

**Qué hace.** Cada hora lee los switches, routers y cortafuegos que tienen un perfil de acceso, los servidores con
SNMP y los clústeres de Proxmox VE y vCenter con un perfil de su API. De los equipos de red saca sus puertos (con su
estado, su velocidad y sus VLAN), su tabla de MACs (qué equipo está detrás de cada puerto), sus vecinos LLDP/CDP (con
qué otros equipos de red está cableado), su tabla ARP y sus propias direcciones; de los servidores, el software
instalado; de todos, sus datos de sistema (modelo, número de serie, sistema operativo, memoria); y de los clústeres,
sus hosts y sus máquinas virtuales. Lo leído alimenta las conexiones, la cola de descubiertos, los avisos U y L, las
puertas de enlace de los segmentos y las máquinas virtuales.

**Cómo lo hace.** Va en el contenedor `lecturas`, que tiene la clave para descifrar las credenciales pero no la red
del servidor ni root (por qué, en [Arquitectura](02-arquitectura.md#qué-lleva-cada-contenedor)). Una ronda:

```mermaid
flowchart TB
    inicio(["Cada hora,<br/>en punto en el reloj"])
    quien["Qué leer: las máquinas con perfil de SNMP<br/>o de API, sin retirar ni excluir"]
    clave["Descifra las credenciales de su perfil<br/>(si no puede, ese equipo se queda con el error)"]
    lee["Lee hasta 8 equipos a la vez,<br/>5 minutos como mucho cada uno<br/>(SNMP v2c o v3; la API de los cortafuegos)"]
    tipo{"¿Es un equipo de red?"}
    red["Sistema, puertos y VLAN, tabla de MACs,<br/>vecinos LLDP/CDP, tabla ARP y direcciones"]
    servidor["Sistema y software instalado"]
    guarda["Guarda lo de cada equipo por separado<br/>(si uno falla, los demás siguen)"]
    subgraph aplica["En los equipos de red, en este orden"]
        a1["1 · Sus puertos"]
        a2["2 · Vecinos → enlaces"]
        a3["3 · Tabla de MACs → MACs vistas"]
        a4["4 · MACs sin dueño → aviso U"]
        a5["5 · Lo que no conoce → cola"]
        a6["6 · Tabla ARP → MACs vistas,<br/>cola y altas"]
    end
    lectura["La lectura de cada equipo:<br/>cuándo, qué se leyó o qué error dio"]
    final["Al acabar la ronda: puertas de enlace<br/>y VLAN de los segmentos; Visto y Apagada"]

    inicio --> quien --> clave --> lee --> tipo
    tipo -->|"sí"| red --> guarda
    tipo -->|"no"| servidor --> guarda
    guarda --> a1 --> a2 --> a3 --> a4 --> a5 --> a6 --> lectura --> final

    classDef paso fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef pregunta fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef reloj fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef orden fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    class quien,clave,lee,red,servidor,guarda,lectura,final paso
    class tipo pregunta
    class inicio reloj
    class a1,a2,a3,a4,a5,a6 orden
```

- **El orden importa.** Los vecinos van antes que la tabla de MACs: así un cable nuevo entre dos switches ya cuenta como
  enlace cuando se buscan los equipos desconocidos, y por ese puerto (donde se ven las MACs de todo lo que hay detrás)
  no sale un aviso U por cada equipo.
- **Lo que se lee, y de dónde.** SNMP es un estándar, pero cada fabricante lo cumple a su manera. Se leen las MIB
  estándar y, donde hace falta, las del fabricante:

  | Qué | De dónde (MIB) |
  |---|---|
  | Sistema: nombre, descripción, modelo y número de serie | SNMPv2-MIB, ENTITY-MIB y las del fabricante |
  | Puertos: nombre, estado, velocidad | IF-MIB |
  | VLAN de cada puerto | Q-BRIDGE-MIB (y las de algunos fabricantes); en Cisco, VTP |
  | Tabla de MACs | Q-BRIDGE-MIB o BRIDGE-MIB; en Cisco, VLAN a VLAN |
  | Vecinos | LLDP-MIB; en Cisco, CDP |
  | Tabla ARP y direcciones propias | IP-MIB |
  | Software instalado | HOST-RESOURCES-MIB |

- **Un fallo no para la ronda.** Cada equipo tiene su plazo y su resultado. Los errores de configuración (credenciales
  que el equipo no acepta, un perfil incompleto, un certificado que no es el esperado) no se arreglan solos: quedan como
  «Aviso de configuración» en la ficha de la máquina hasta que alguien los corrige.
- **Los clústeres de Proxmox VE y vCenter**, en la misma ronda y antes que los equipos: los de un perfil de la API de
  su hipervisor (el perfil va en el clúster y dice dónde está la API). Se leen los hosts y las máquinas virtuales (sin
  las plantillas), con su host, sus vCPU, su memoria, sus discos, sus MACs y, si lo da el agente de dentro, sus IPs.
  Cada host casa con su máquina física (por su IP o su nombre; no con una de otro clúster que también se lee por su
  API y cuya última lectura buena la sigue dando como host: cuando deja de darla, sí) y cada virtual con su máquina
  por su ID en la API (guardado de la lectura anterior; en vCenter, sin su detalle, por su ID de vCenter), su MAC o
  su nombre, en ese orden; por su MAC, no con una máquina que va con una virtual que otro clúster sigue viendo (salvo
  que esa esté apagada y esta encendida), y por su nombre, no con una que ya va con otra virtual, para que dos
  clústeres no se la quiten en cada ronda y una virtual nueva que se llama como una borrada no se quede con su
  máquina. Si no se sabe si una virtual es la de su enlace (sin su configuración), esa máquina queda reservada esa
  vuelta y no cambia. Se ponen al día el anfitrión, el clúster, las vCPU, la memoria, el disco y Activa o Apagada,
  firmados «API» en el historial, y nada más. Las virtuales nuevas van a la cola de descubiertos (no se da de alta
  ninguna máquina) y las que ya no están salen como aviso (nunca se borran). Dos clústeres del inventario con el
  mismo perfil de vCenter que se llaman igual sin mirar mayúsculas no se leen (leerían el mismo). Cada clúster tiene
  su plazo: si se acaba leyendo la configuración (o el detalle) de las virtuales, lo leído vale y las que faltan no
  cambian sus MACs ni su disco; la lectura siguiente empieza por las que nunca se han pedido y luego por las que hace
  más (con N por ronda, todas en ceil(total / N) rondas). Todo lo de un clúster se guarda o no, en una transacción;
  `lee_snmp --simular` lo hace en una que se deshace. Cada clúster deja su lectura (`LecturaCluster`) con su error o
  su aviso de configuración, sus hosts y cuándo se pidió el detalle de cada virtual.
- **El software instalado** que se lee por SNMP se compara con el catálogo de software: lo que casa con uno escrito a
  mano se apunta con él, y lo demás, con el de su nombre y su versión, que se da de alta en el catálogo si no está
  («alta automática»). Lo automático que ahora casa con otro escrito a mano pasa a ese en la misma fila; lo que deja
  de verse se quita de la máquina pasados los días de Ajustes (salvo lo que tiene comentarios, campos o notas de una
  persona), y lo que ya no está en ninguna máquina, del catálogo.
- **El software de los servidores sin agente SNMP** llega del fichero de una auditoría (Administración → Software de
  la auditoría, o `importa_auditoria` en el servidor: `importacion/auditoria.py`). Casa con el catálogo con el mismo
  código que la lectura (`escaner/snmp/software.py`, con otra «fuente»: origen Auditoría, firmado por quien importa y
  con el motivo «Auditoría del dd/mm/aaaa»), pero en cada máquina del fichero reemplaza a la auditoría anterior: lo
  que ya no trae se quita en el momento, no a los días. Se revisa entero antes de guardar nada y se importa en una
  transacción, con el bloqueo de las importaciones; lo que se queda huérfano en el catálogo al acabar se quita
  firmado «Limpieza automática» (en su propio contexto del historial), no por quien importa. El fichero se lee una
  vez, al subirlo: se guarda lo leído, comprimido, y la revisión, su descarga y la importación salen de ahí. Cada
  fuente solo pone al día y quita lo suyo: lo de un servidor que ya no se audita (ha pasado a leerse por SNMP, o se ha
  retirado) lo quita `importa_auditoria --quitar`. Una máquina con filas con errores no pierde nada, y si una fila
  con errores no dice con seguridad de qué máquina es (sin la máquina, movida por un `;` de más, o que sigue en otra
  línea por una comilla sin cerrar), ninguna.

**Por qué no puede cambiar nada en los equipos.** La lectura es de solo lectura por construcción, no por promesa:

- El cliente SNMP de la aplicación solo sabe hacer las tres operaciones de leer (GET, GETNEXT y GETBULK). La de
  escribir (SET) no está en el código, y una prueba automática falla si alguien la añade.
- A la API de los cortafuegos solo se le mandan tres consultas fijas (información del sistema, las interfaces y la
  tabla ARP). La clave va en una cabecera, nunca en la dirección, y el certificado del cortafuegos se comprueba (o su
  huella SHA-256, si es autofirmado).
- A la API de Proxmox VE y a la de vCenter solo se les mandan GET de una lista cerrada de rutas de lectura (y, en
  vCenter, abrir y cerrar su sesión): todo lo que sale pasa por una sola función de cada cliente, que no deja otra
  cosa, y una prueba lo comprueba. Antes de mandar nada se mira la IP a la que se ha conectado de verdad (no la del
  propio servidor ni una que no es de un equipo; una pública, solo con la huella del certificado en el perfil). Las
  respuestas se leen con tope de tamaño y JSON estricto, sin seguir redirecciones, y sus textos se limpian y se
  cortan antes de guardarlos.
- Lo recomendable, además, es que el usuario SNMP de cada equipo sea de solo lectura: entonces ni con otro programa se
  podría escribir. El detalle, en [Seguridad](06-seguridad.md#la-red-en-solo-lectura).

**Dónde está.** En `escaner/snmp/`: `ronda.py` (la ronda), `cliente.py` (las tres operaciones de leer), `lectura.py`
(qué se lee), `fabricantes.py` (lo propio de cada fabricante), `aplica.py` (el orden de guardar), `catalogo.py` y
`software.py`. La API de los cortafuegos, en `escaner/api_panos.py` y `escaner/api_https.py`; la de Proxmox VE y
vCenter, en `escaner/hipervisores/` (`proxmox.py` y `vcenter.py`, los clientes; `aplica.py`, lo que cambia en el
inventario; `ronda.py`, su parte de la ronda). La gestión remota de los servidores por Redfish, en `escaner/redfish.py`
(el cliente: solo GET) y `escaner/ronda_redfish.py` (su ronda, `manage.py lee_redfish`, cada 5 minutos en el mismo
contenedor), con lo de la web en `descubrimiento/redfish.py` y la asociación en `descubrimiento/gestion.py`. Lo que se
guarda en las conexiones, en `conexiones/snmp.py`. Se lanza con `manage.py lecturas_snmp`. Las pruebas usan grabaciones de lo que contestan equipos de varios fabricantes (ficheros
`.snmprec`): así se prueba la lectura sin tener los equipos; las de las API de los hipervisores, respuestas JSON
inventadas y un servidor HTTPS de mentira en el propio equipo.

## 6. Las conexiones

**Qué hace.** Dice cómo está cableada la red: los **puertos** de cada equipo de red, las **MACs que se ven** en cada
puerto y los **enlaces** (los cables entre dos equipos). Con eso, la ficha de cada máquina dice a qué switch y a qué
puerto está **conectada**, el **mapa de la red** dibuja las ubicaciones con lo que tienen dentro, las redes y los
cables, y la **vista de cables** dibuja un equipo con todo lo que tiene conectado.

**Cómo lo hace.**

- **De dónde sale cada dato.** Los puertos y las MACs vistas, de la lectura SNMP (o a mano, o de una plantilla); los
  enlaces, de los vecinos LLDP/CDP, a mano o de una plantilla. Si el LLDP/CDP dice que un cable va a otro sitio que
  el apuntado a mano, gana lo que ve la red: el enlace se cambia (queda en el historial) y sale un aviso L para que
  alguien lo mire.
- **Conectada a.** Es la vez más reciente que se ha visto una MAC de la máquina en un puerto que **no** es un enlace.
  Los enlaces se descartan porque en un puerto hacia otro switch se ven las MACs de todo lo que hay detrás. La tabla ARP
  de un router o un cortafuegos cuenta menos que la tabla de MACs de un switch: solo vale si ningún switch ve esa MAC.
- **El mapa** se dibuja en el navegador con Cytoscape.js; dónde va cada cosa lo calcula el servidor, una vez. Tiene
  tres niveles de detalle según se acerca uno: de lejos, cada ubicación con su resumen («2 hipervisores · 7 NAS · 3
  switches»); en medio, sus máquinas por categoría; de cerca, todo, con las virtuales dentro de su hipervisor y los
  cables puerto a puerto. Las redes se encienden con una casilla. **La vista de cables** la dibuja el servidor como una
  imagen SVG, en un tiempo que crece en línea con el número de equipos y cables.
- **Los iconos de las máquinas** (los dos mapas) dicen qué es cada una (el icono de su categoría), su plataforma
  (Proxmox VE, VMware ESXi, TrueNAS, pfSense...: su logo en grande), su sistema operativo y su fabricante (su logo o sus
  iniciales). La plataforma sale de lo que ya está en el inventario, en este orden: el clúster (no retirado) de una
  física, el sistema operativo, una aplicación desplegada (no retirada), el software instalado, un puerto abierto que
  reconoce el escáner (el 8006 de Proxmox; solo de una física de servidores o sin categoría) y el título o la cabecera
  Server de una web encontrada (no descartada). Cuenta lo que es la plataforma (el nombre empieza por ella; de una web,
  un trozo de su título), no lo que la nombra (clientes, agentes de virtuales, una wiki): en una virtual, un hipervisor
  solo por su sistema operativo. Cada fuente se lee solo si quien mira tiene permiso para ver su tabla (y el sistema
  operativo, para ver las máquinas): ni el logo ni el porqué dicen lo que su cuenta no puede ver. Todo con cuatro
  consultas como mucho, sean cuantas sean las máquinas, y solo al dibujar (el buscador del mapa no las hace). Los
  dibujos (SVG de Tabler Icons, MIT, y de Simple Icons, CC0) van en el repositorio con su versión exacta y su huella, y
  `lee_svg` solo acepta de ellos lo que sabe que es seguro (el `<svg>` con unos atributos, `<title>` y `<path d>`); el
  servidor manda solo los trazos que se usan: el mapa los pinta en un canvas, en capas compartidas (lo de en medio,
  los aros de las insignias, del color del nodo, y lo de dentro de cada una: una imagen por icono, no por combinación
  ni por color), y la vista de cables los pone una vez en la página (`<symbol>`) y cada caja los usa. El PNG del mapa
  espera a tener todas las imágenes (también si el tema cambia mientras), y un doble clic hace uno solo.
- **Lo que deja de verse se va.** Los enlaces de LLDP/CDP y los puertos leídos por SNMP que no se ven en 30 días se
  borran, y las MACs vistas, a los 365 días. Lo apuntado a mano no se borra nunca.
- **Enlaces sugeridos.** Los cables que seguramente hay y no están apuntados se deducen al pedirlos, con unas pocas
  consultas: la MAC de una máquina sola en un puerto, la descripción de un puerto que nombra una máquina, varias
  máquinas en un puerto (hay un switch en medio) y una máquina en la misma ubicación que un switch sin tabla de MACs.
  Nada se apunta solo: una persona los crea (origen «Sugerencia aceptada»), los ajusta o los descarta (no vuelven por
  el mismo motivo).

```mermaid
flowchart LR
    nucleo["Switch central"]
    planta["Switch de planta"]
    pc["Un PC<br/>MAC conocida"]
    otro["Un equipo<br/>sin dar de alta"]

    nucleo ===|"enlace (LLDP):<br/>aquí se ven las MACs<br/>de todo lo de detrás"| planta
    planta ---|"puerto 3"| pc
    planta ---|"puerto 7"| otro

    ficha["Ficha del PC:<br/>Conectada a switch de planta,<br/>puerto 3"]
    aviso["Aviso U, y a la<br/>cola de descubiertos"]
    pc -.-> ficha
    otro -.-> aviso

    classDef red fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef equipo fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef raro fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef sale fill:#F1F3F4,stroke:#5F6368,color:#202124
    class nucleo,planta red
    class pc equipo
    class otro raro
    class ficha,aviso sale
```

**Dónde está.** En `conexiones/`: `models.py` (puertos, MACs vistas y enlaces), `snmp.py` (lo que guarda la lectura
SNMP), `conectada.py`, `equipos.py` (qué cuenta como equipo de red), `mapa.py`, `diagrama.py` (la vista de cables),
`simbolos.py` (los iconos de las máquinas), `sugerencias.py` (los enlaces sugeridos) y `limpiezas.py`. El dibujo del
mapa, en `conexiones/static/`; los dibujos de los iconos, en `conexiones/static/conexiones/iconos/` (con
`LICENCIAS.md`), y el script que los baja y comprueba, `docker/vendor/iconos.py`.

## 7. Importar y exportar

**Qué hace.** Cada tabla tiene su **plantilla** (Excel o CSV) para dar de alta o cambiar muchas filas de una vez, y hay
un **Excel global** con todas las hojas: se descarga el inventario entero y se puede volver a subir (por ejemplo, a
otra instalación). Antes de guardar nada, enseña una **revisión** con lo que va a pasar en cada fila: nueva, ya está,
cambia (y qué cambia) o tiene errores. Se puede subir en modo «Solo altas» o «Altas y cambios».

**Cómo lo hace.**

```mermaid
flowchart TB
    sube(["Se sube un Excel o un CSV"])
    lee["Lo lee: solo los valores, sin fórmulas<br/>ni macros; hasta 20 MB y 50.000 filas"]
    cabeceras{"¿Todas las cabeceras<br/>son de la plantilla?"}
    bloquea["Esa hoja no se importa<br/>hasta marcar las que sobran<br/>como «ignorar»"]
    tamano{"¿Hasta 200 filas<br/>y 5 MB?"}
    momento["Se revisa al momento,<br/>en la misma página"]
    tareas["Se revisa en la cola de tareas,<br/>con una barra de progreso<br/>y un botón «Parar»"]
    revision["La revisión: cada fila es nueva, ya está,<br/>cambia o tiene errores. No guarda nada"]
    importar["La persona pulsa «Importar»"]
    huella{"¿Sale lo mismo<br/>que se revisó?"}
    otra["No importa nada:<br/>hay que volver a revisar"]
    guarda["Guarda por capas: catálogos, sedes, personas,<br/>segmentos, máquinas, IPs, aplicaciones...<br/>Todo al historial, con quién y qué fichero"]
    borra["Borra el fichero subido"]

    sube --> lee --> cabeceras
    cabeceras -->|"no"| bloquea
    cabeceras -->|"sí"| tamano
    tamano -->|"sí"| momento --> revision
    tamano -->|"no"| tareas --> revision
    revision --> importar --> huella
    huella -->|"no: el inventario<br/>ha cambiado"| otra
    huella -->|"sí"| guarda --> borra

    classDef paso fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef pregunta fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef para fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    classDef persona fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class lee,momento,tareas,revision,guarda,borra paso
    class cabeceras,tamano,huella pregunta
    class bloquea,otra para
    class sube,importar persona
```

- **Lo que se revisa es lo que se importa.** Al pulsar «Importar» se vuelve a comprobar todo y se compara con la
  «huella» de lo revisado. Si entre medias alguien ha cambiado el inventario y ya no sale lo mismo, no se importa nada.
- **Por capas.** Las hojas se importan en orden (primero los catálogos, luego las sedes, las personas, los segmentos,
  las máquinas con los servidores delante, las IPs...), así una fila puede apuntar a algo que crea otra hoja del mismo
  libro.
- **Una fila, o todo.** Con una plantilla, cada fila se guarda por separado: si una falla, las demás siguen. El Excel
  global es todo o nada: con un error, no se importa ninguna fila.
- **Los permisos, fila a fila.** Cada fila mira si quien importa puede crear o cambiar lo que toca, también lo que se
  crea de paso (un fabricante, la MAC de una máquina).
- **La cola de tareas.** Lo grande no cabe en una petición web (que se corta a los 60 segundos): va a una cola en la
  propia base, que atiende el contenedor `tareas`, una tarea cada vez y por orden. Si se para o se cae a mitad, la
  transacción lo deshace todo.
- **Exportar** saca cada lista (con sus filtros) o el inventario entero con las mismas columnas que la plantilla, y
  cada fila con un identificador propio (`<tabla>-<número>@<instalación>`): al volver a subirlo, se reconoce cada fila
  aunque se le haya cambiado el nombre.
- **Exportar a Nagios** (Ajustes → Nagios) escribe la configuración de Nagios Core 4 con lo que sabe el inventario:
  un equipo por máquina en uso con IP principal y uno por web, sus servicios (puertos, URL, certificados y SNMP), los
  grupos y los padres. Solo lee la base y escribe texto (no se conecta a nada); las claves de SNMP van como macros
  `$USERn$` que se ponen en el `resource.cfg` de Nagios (tres por perfil SNMP, con números que guarda el perfil y no
  cambian al borrar otro), y cada descarga queda en el registro `nucleo.auditoria`. Los textos y las URL que salen del
  inventario no llevan nada que la shell interprete, y el nombre de un equipo nunca pasa de una máquina a otra (dos
  que se llaman igual llevan las dos su número). En **Elegir qué va a Nagios** se quitan máquinas (una a una o todas
  las de un filtro, en el servidor), los puertos de cada una (en una página por máquina, de 200 en 200: así ningún
  formulario pasa del tope de campos de Django, 1000), las comprobaciones enteras, las URL de las aplicaciones y los
  certificados: se guarda solo lo quitado y vale para todas las descargas. Una máquina quitada va como una que no
  puede ir (lo que colgaba de ella cuelga del siguiente que va, y sus certificados no vuelven como una web), las
  cuentas de la ventana son las del LEEME.txt, y sin nada quitado la salida es la de siempre (salvo la fecha del
  LEEME.txt: lo comprueba una salida de referencia).
- **Sobrescribir o fusionar** un Excel global en una instalación con datos. Fusionar añade lo nuevo y cambia lo que ya
  está, con la revisión de siempre. Sobrescribir borra el inventario y carga el Excel en la misma transacción: solo lo
  puede hacer un superusuario, pide escribir una confirmación y, antes de tocar nada, hace una **copia cifrada** de la
  base (`pg_dump` cifrado con GPG).

**Dónde está.** En `importacion/`: `vistas.py` (las páginas), `lectura.py` (leer el fichero y sus límites), `excel.py`
(las plantillas y su hoja «Léeme»), `proceso.py` (la revisión y la importación), `reglas.py` (lo que se comprueba en
cada columna de cada plantilla), `orden.py` (el orden de las capas), `automaticas.py` (las plantillas que salen solas
de los formularios), `exportar.py`, `segundo_plano.py` (la cola de tareas), `guardada.py` (la revisión guardada),
`sobrescribir.py` y `copia.py`. La cola se atiende con `manage.py atiende_tareas`. La de Nagios, en `nucleo/nagios/`:
`inventario.py` (qué se exporta), `eleccion.py` (lo quitado en «Elegir qué va a Nagios»), `padres.py`, `escapa.py`,
`escribe.py` (los .cfg, el LEEME.txt y el .zip), `tablas.py`, `vistas.py` y `ventana.py` (la ventana para elegir).

## 8. Software, licencias y certificados

**Qué hace.**

- **Aplicaciones.** Las aplicaciones de la organización, en qué máquinas están desplegadas (y con qué función: base de
  datos, web, ...), de qué otras aplicaciones dependen y quién las usa. Con eso, la ficha de una aplicación dice **«Si
  falla»** (qué otras dejan de funcionar y a cuántas personas afecta) y la de una máquina, **«Si se para»**. Un gráfico
  dibuja las dependencias.
- **Software instalado** en cada máquina, contra un catálogo de software; la lectura SNMP apunta lo que encuentra (y
  lo da de alta en el catálogo si no está) y quita lo que deja de ver. En los servidores sin agente SNMP, lo mismo con
  el fichero de una auditoría, que se importa a mano.
- **Licencias**, asignadas a personas o a máquinas, con sus fechas, su coste anual y su caducidad.
- **Certificados**, con su caducidad, dónde están puestos y cuál sustituye a cuál; el escaneo de puertos lee los de
  los puertos HTTPS.

**Cómo lo hace.**

- **El impacto se calcula recorriendo las dependencias al revés**: si falla A, fallan las que dependen de A, y las que
  dependen de esas, y así (con un tope de 150 para que una red de dependencias enorme no tumbe la página). Las
  aplicaciones retiradas no cuentan. De las afectadas se sacan sus grupos de usuarios y cuántas personas hay en ellos,
  contando a cada una una vez.
- **El gráfico de dependencias** lo dibuja el servidor como SVG, por capas, para que las flechas vayan en un sentido y
  se crucen lo menos posible.
- **La caducidad no se guarda: se calcula** con la fecha de hoy cada vez que se enseña (en vigor, caduca pronto,
  caducada o retirada). Así nunca se queda desfasada. «Caduca pronto» es caducar en los 90 días siguientes (se cambia
  en Ajustes).
- **Ni la clave de una licencia ni la clave privada de un certificado se guardan**: solo dónde están.

```mermaid
flowchart RL
    servidor["Servidor de base de datos<br/><b>se para</b>"]
    bd["Base de datos<br/>de la intranet"]
    intranet["Intranet"]
    portal["Portal del empleado"]
    grupos["Sus grupos de usuarios:<br/>cuántas personas"]

    servidor -->|"tiene desplegada"| bd
    bd -->|"la necesita"| intranet
    intranet -->|"la necesita"| portal
    intranet -.-> grupos
    portal -.-> grupos

    classDef parada fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    classDef afectada fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef gente fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    class servidor parada
    class bd,intranet,portal afectada
    class grupos gente
```

**Dónde está.** En `aplicaciones/` (`impacto.py`, `grafo.py`, `fichas.py`), `licencias/` y `certificados/`; la
caducidad, en `nucleo/caducidad.py`; la lectura de certificados, en `escaner/certificados.py` (a la IP y con cada
nombre del puerto en el SNI: `escaner/nombres.py`).

## 9. Personas, lugares y préstamos

**Qué hace.**

- **Personas y grupos**: las personas (con su usuario, su código y su correo) y sus grupos (departamentos, equipos),
  unos dentro de otros. La ficha de una persona dice **lo que tiene** (lo que hay que recoger si se va) y **de qué es
  responsable** (lo que hay que pasar a otro). Inicio avisa de las personas que se van.
- **Sedes y ubicaciones**: dónde está cada cosa, con ubicaciones unas dentro de otras (edificio, planta, sala,
  armario).
- **Préstamos**: de una máquina o de un periférico a una persona, con sus fechas y su devolución.
- **Líneas móviles**, con su número, su SIM y a quién están asignadas.
- **Periféricos** (monitores, impresoras, teléfonos...), en una sola tabla con un catálogo de tipos.

**Cómo lo hace.**

- **La cuenta y la persona se enlazan solas** por el usuario (el login), también la de quien entra por primera vez
  con el dominio.
- **Los árboles** (grupos dentro de grupos, ubicaciones dentro de ubicaciones) se guardan como un enlace al padre, y se
  enseñan con su ruta completa («Sistemas / Redes»). No se puede meter un grupo dentro de sí mismo, ni a través de
  otros.
- **Un préstamo no se solapa**: lo que está prestado y sin devolver no se puede volver a prestar, y lo impide la propia
  base de datos. Qué se presta lo dice la categoría de la máquina o el tipo de periférico (los portátiles sí, los
  servidores no).
- **Los números de móvil** se guardan en formato internacional (E.164, con el prefijo del país): «+44 7700 900123»,
  «0044 7700 900123» y «+447700900123» son el mismo número, y se encuentra escrito de cualquiera de esas formas.

```mermaid
flowchart LR
    baja(["Una persona<br/>con fecha de baja"])
    inicio["Inicio:<br/>«Personas que se van»"]
    tiene["Lo que tiene:<br/>máquinas, periféricos,<br/>préstamos sin devolver,<br/>líneas móviles y licencias"]
    responsable["De lo que es responsable:<br/>aplicaciones, licencias,<br/>certificados, sedes y grupos"]
    recoger["Recogerlo"]
    pasar["Pasarlo a otra persona"]

    baja --> inicio
    inicio --> tiene --> recoger
    inicio --> responsable --> pasar

    classDef persona fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef lista fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef accion fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class baja,inicio persona
    class tiene,responsable lista
    class recoger,pasar accion
```

**Dónde está.** En `personas/` (`lo_suyo.py`: lo que tiene y de qué es responsable; `cuentas.py`: el enlace con la
cuenta; `grupos.py`), `ubicaciones/`, `prestamos/` (`se_presta.py`) y `perifericos/`.

## 10. Ajustes y mantenimiento

**Qué hace.** La administración ajusta la instalación sin tocar el servidor: los plazos del escáner y de la lectura
SNMP, los días de aviso de lo que caduca, el formato de los números, los VRF, el dominio, las **categorías** (de las que
sale el menú), los **campos personalizados** (campos que se añaden a una tabla desde la propia aplicación) y los
catálogos. Además, la aplicación se cuida sola: una **limpieza diaria** borra lo que ya no sirve y una **comprobación de
datos** busca incoherencias.

**Cómo lo hace.**

- **Los ajustes son una sola fila** en la base, que se lee una vez por página (no una vez por cada dato). Se pueden
  descargar y subir en JSON, para llevarlos a otra instalación.
- **El menú sale de los datos**: cada categoría de máquina y cada tipo de periférico pueden tener su entrada en el
  menú. Así se reorganiza sin tocar el código.
- **La limpieza y la comprobación se registran solas.** Cada módulo declara las suyas en su `limpiezas.py` y su
  `comprobaciones.py`, y `nucleo` las encuentra y las lanza. Una que falla no para las demás.
- **La limpieza diaria** va a las 00:00 UTC (hora universal), con un candado en la base para que nunca vaya dos veces a
  la vez. Qué borra y a los cuántos días, en [Modelo de datos](04-modelo-de-datos.md#lo-que-se-borra-solo).
- **La comprobación de datos** se lanza desde Administración, o con `manage.py comprueba_datos`, y no cambia nada: solo
  enseña lo que no cuadra.
- **Primeros pasos**: en una instalación vacía, Inicio enseña qué hacer primero (las sedes, los segmentos, los
  perfiles de acceso...), hasta que se oculta.

**Dónde está.** En `nucleo/`: `models.py` (Ajustes y CampoPersonalizado), `ajustes.py`, `registros.py` (el registro de
limpiezas y comprobaciones), `comprobaciones.py`, `menu.py` y `primeros_pasos.py`; las órdenes, en
`nucleo/management/commands/` (`limpieza_diaria`, `comprueba_datos`, `prepara_grupos`, `datos_de_ejemplo`, `prueba_ldap`).
La orden `certificados_internos` (`nucleo/certificados_internos.py`) hace y renueva los certificados entre el proxy y
la aplicación; la lanza `actualizar.sh` ([Despliegue](03-despliegue.md#la-carpeta-de-la-instalación)).

## 11. Cuentas y entrada

**Qué hace.** Se entra con una **cuenta local** de la aplicación o, si se activa, con la **cuenta del dominio**
(Directorio Activo u OpenLDAP). Lo que cada uno puede hacer lo dice su **grupo**:

| Grupo | Qué puede |
|---|---|
| Solo lectura | Ver todo el inventario, sin cambiar nada |
| Uso diario | Lo de cada día: crear, cambiar y borrar máquinas, MACs, IPs, personas, aplicaciones, licencias, certificados, puertos y enlaces; prestar y devolver; revisar avisos y equipos descubiertos; añadir notas. No toca segmentos, rangos, catálogos, perfiles de acceso ni cuentas |
| Administración (superusuario) | Todo, también los Ajustes, las cuentas y «Sobrescribir» |

Ninguna página enseña las claves de los perfiles de acceso, ni siquiera a la administración.

**Cómo lo hace.**

```mermaid
flowchart TB
    entra(["Usuario y contraseña"])
    bloqueado{"¿Está bloqueado<br/>por intentos fallidos?"}
    no["No entra, ni con la<br/>contraseña buena"]
    local{"¿Es una cuenta local<br/>y la contraseña es buena?"}
    dominio{"¿Está activado el dominio<br/>y el directorio la acepta?"}
    falla["Intento fallido:<br/>se apunta y cuenta"]
    nueva["La primera vez, cuenta nueva<br/>en «Solo lectura», enlazada<br/>con su persona"]
    doble{"¿Tiene el doble factor?"}
    codigo{"¿Código del móvil o de<br/>recuperación bueno (5 minutos)?"}
    dentro["Dentro: ve su último acceso y los<br/>intentos fallidos desde entonces"]
    sesion["Sesión: se cierra tras 60 minutos sin uso,<br/>al cerrar el navegador y, siempre, a las 12 horas"]

    entra --> bloqueado
    bloqueado -->|"sí"| no
    bloqueado -->|"no"| local
    local -->|"sí"| doble
    local -->|"no"| dominio
    dominio -->|"no"| falla
    dominio -->|"sí"| nueva --> doble
    doble -->|"no"| dentro
    doble -->|"sí"| codigo
    codigo -->|"sí"| dentro
    codigo -->|"no"| falla
    dentro --> sesion

    classDef persona fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef pregunta fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef bien fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef mal fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    class entra persona
    class bloqueado,local,dominio,doble,codigo pregunta
    class nueva,dentro,sesion bien
    class no,falla mal
```

- **Las contraseñas locales** se guardan con Argon2, el algoritmo recomendado hoy para guardarlas.
- **El bloqueo por intentos**: 5 fallos seguidos con un usuario desde una IP en 15 minutos bloquean ese usuario desde
  esa IP 15 minutos; 20 fallos con un usuario desde cualquier IP lo bloquean también (contra un ataque repartido entre
  muchos equipos). Se bloquea igual exista o no la cuenta, para no decir qué usuarios existen, y se cuenta en la base,
  así los tres procesos de la web ven los mismos intentos. Delante, el proxy deja como mucho 10 intentos por minuto y
  por IP. Cuentan también la contraseña de ahora mala al cambiarla (Cambiar mi contraseña, también la del admin, que
  manda ahí: nucleo/acceso.py CambiarContrasena) y los códigos del doble factor malos con la sesión abierta: con una
  sesión ajena tampoco se prueban sin fin.
- **Cada entrada, buena o mala, se apunta** (usuario, IP, navegador y hora) en la base, donde se guarda un año, y en
  el registro de la aplicación. La contraseña, nunca.
- **Las cuentas del dominio van detrás de las locales**: se entra aunque el directorio no responda, y el dominio nunca
  entra en una cuenta local ni en un superusuario, ni recibe su contraseña. La conexión al directorio va siempre
  cifrada y comprobando su certificado. Los permisos no salen de los grupos del directorio, sino de los del inventario:
  quien entra la primera vez tiene «Solo lectura», y la edición se la da la administración.
- **El primer acceso**: en una instalación nueva, sin ninguna cuenta, la página de entrar ofrece crear la del
  administrador, solo desde las IPs que dice el `.env` del servidor. Desaparece en cuanto existe la primera cuenta.
- **El doble factor**: cada uno puede activarlo en su menú (un código QR para la aplicación de autenticación del móvil:
  TOTP, 6 cifras cada 30 segundos) y la administración puede hacerlo obligatorio para los superusuarios o para todos
  (Ajustes → Seguridad). Tras la contraseña buena aún no se entra: la sesión guarda solo quién es, 5 minutos, y la
  página del código lo pide. Un código malo cuenta como un intento fallido (mismo bloqueo y mismo registro), también
  el que se escribe dentro para hacer otros códigos o quitarlo, y cada código vale una sola vez. El alta a medias es
  solo de la sesión que la empezó: otra sesión de la cuenta recibe otro código QR. Sin el móvil, uno de los 10
  códigos de recuperación, que se guardan como huella (SHA-256 con sal). La clave de cada móvil va cifrada con la
  clave del servidor, como las de SNMP. Vale igual para las cuentas del dominio. `/admin/login/` manda a la página de
  entrar del inventario: el admin de Django no deja entrar solo con la contraseña. A quien pierde el móvil se lo
  quita un superusuario (en el admin o con `manage.py quita_doble_factor`).

**Dónde está.** En `accesos/`: `backend.py` (la entrada con el bloqueo), `bloqueo.py`, `sesion.py`, `senales.py` (lo que
se apunta), `models.py` (el registro de accesos y el doble factor), `totp.py`, `doble_factor.py` y `vistas.py` (el doble
factor y sus páginas) y la orden `quita_doble_factor`. En `nucleo/`: `acceso.py` (la página de entrar y el primer acceso),
`entrada_dominio.py` y `entrada_ldap.py` (la entrada con el dominio), `dominio.py` y `ajustes_dominio.py` (Ajustes →
Dominio, con «Probar conexión»), y la orden `prepara_grupos` (los grupos de permisos). Cómo encaja todo esto con el
resto de la seguridad, en [Seguridad](06-seguridad.md).
