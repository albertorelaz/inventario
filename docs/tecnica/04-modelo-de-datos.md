# 4. El modelo de datos

Todo lo que sabe el inventario está en una sola base de datos PostgreSQL: **50 tablas propias** y **39 de historial**
(una por cada tabla que guarda sus cambios), más las de Django (cuentas, grupos, permisos y sesiones) y la del
contexto del historial. Cada tabla es una clase de Python, un «modelo» de Django, en el `models.py` de su módulo.
Django crea y cambia las tablas con las migraciones, que van en el repositorio junto al código.

## El mapa

La máquina está en el centro: casi todo lo demás dice dónde está, de quién es, qué lleva, cómo se conecta o qué ha
visto la red de ella.

```mermaid
flowchart TB
    maquina(["<b>Máquina</b><br/>física o virtual"])
    org["<b>Organización</b><br/>sedes, ubicaciones,<br/>personas y grupos"]
    catalogos["<b>Catálogos</b><br/>categorías, fabricantes, modelos,<br/>sistemas operativos y proveedores"]
    ips["<b>IPs</b><br/>VRF, segmentos,<br/>rangos y direcciones"]
    conexiones["<b>Conexiones</b><br/>puertos, MACs vistas<br/>y enlaces"]
    servicios["<b>Servicios</b><br/>aplicaciones, software,<br/>licencias y certificados"]
    uso["<b>Uso</b><br/>periféricos, préstamos<br/>y líneas móviles"]
    lared["<b>Lo que trae la red</b><br/>perfiles de acceso, equipos descubiertos,<br/>apps encontradas, avisos y lecturas SNMP"]
    comun["<b>Común a todo</b><br/>etiquetas, notas, historial,<br/>campos personalizados y ajustes"]

    org -->|"dónde está y de quién es"| maquina
    catalogos -->|"qué es"| maquina
    maquina -->|"sus IPs"| ips
    maquina -->|"sus puertos y cables"| conexiones
    maquina -->|"lo que lleva y lo que sirve"| servicios
    maquina -->|"a quién se presta"| uso
    lared -->|"lo que ve y lo que lee"| maquina
    comun -.-> maquina

    classDef centro fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef area fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef auto fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef comunes fill:#F1F3F4,stroke:#5F6368,color:#202124
    class maquina centro
    class org,catalogos,ips,conexiones,servicios,uso area
    class lared auto
    class comun comunes
```

| Módulo | Tablas | Para qué |
|---|---|---|
| `nucleo` | Etiqueta, Proveedor, Nota, PreferenciaLista, Ajustes, Dominio, CampoPersonalizado, MaquinaFueraDeNagios, PuertoFueraDeNagios, UrlFueraDeNagios, CertificadoFueraDeNagios | Lo común: etiquetas, proveedores, las notas de cualquier ficha, las columnas que elige cada uno, los ajustes, la conexión al dominio, los campos que añade el administrador y lo que no va a Nagios |
| `accesos` | Acceso, DobleFactor | El registro de entradas a la aplicación, buenas y fallidas, y el doble factor de cada cuenta (su clave del móvil, cifrada, y la huella de sus códigos de recuperación) |
| `ubicaciones` | TipoUbicacion, Sede, Ubicacion | Dónde está cada cosa: las sedes y, dentro, las ubicaciones, unas dentro de otras |
| `personas` | GrupoContactos, Contacto | Las personas y sus grupos (departamentos, equipos), también en árbol |
| `maquinas` | Fabricante, Modelo, SistemaOperativo, CategoriaMaquina, Cluster, Maquina, Acceso, MAC | Las máquinas, sus catálogos, sus MACs y por dónde se entra a cada una (web, SSH, RDP, iDRAC...) |
| `red` | VRF, Segmento, Rango, DireccionIP, PuertoAbierto | El direccionamiento: VRF, segmentos, rangos, IPs y los puertos abiertos de cada IP |
| `conexiones` | PuertoRed, MacVista, Enlace, SugerenciaDescartada | Los puertos de los equipos, las MACs vistas en cada puerto, los cables entre equipos y los enlaces sugeridos que alguien ha descartado |
| `aplicaciones` | Aplicacion, Despliegue, Software, SoftwareInstalado | Las aplicaciones de la organización, en qué máquinas están y el software instalado |
| `licencias` | Licencia, AsignacionLicencia | Las licencias y a qué persona o máquina están asignadas |
| `certificados` | Certificado | Los certificados, dónde están puestos y cuál sustituye a cuál |
| `perifericos` | TipoPeriferico, Periferico | Monitores, impresoras, teléfonos... y a qué máquina están conectados |
| `prestamos` | Prestamo, LineaMovil | Lo que se presta y a quién, y las líneas móviles |
| `descubrimiento` | PerfilAcceso, EquipoDescubierto, WebEncontrada, GestionDescartada, NombresProbados | Las credenciales para leer los equipos y las colas de lo encontrado que no está en el inventario: los equipos y las webs de los puertos abiertos (las apps encontradas, con qué es cada una y, la gestión remota de un servidor, su máquina y las descartadas), y cuándo ha pedido el escáner cada nombre nuevo de un puerto |
| `escaner` | Avistamiento, Aviso, IPEnConflicto, ConflictoRevisado, EstadoSegmento, LecturaSNMP, LecturaCluster, VirtualLeida | Lo que ve el escáner y lo que lee el SNMP o la API: quién responde, los avisos, los conflictos y cómo va cada segmento, cada equipo y cada clúster |
| `importacion` | Importacion, Tarea | Los Excel subidos y la cola de tareas en segundo plano |

En los esquemas de abajo, cada caja es una tabla con el nombre de su modelo. Las patas de las líneas dicen cuántos:
`||` uno, `o|` ninguno o uno, `o{` ninguno o varios.

## La máquina, en el centro

```mermaid
erDiagram
    CategoriaMaquina |o--o{ Maquina : "la clasifica"
    Modelo |o--o{ Maquina : "es de"
    Fabricante ||--o{ Modelo : "fabrica"
    SistemaOperativo |o--o{ Maquina : "lleva"
    Cluster |o--o{ Maquina : "la agrupa"
    Sede |o--o{ Maquina : "está en"
    Ubicacion |o--o{ Maquina : "está en"
    Contacto |o--o{ Maquina : "es responsable"
    GrupoContactos |o--o{ Maquina : "es su departamento"
    Proveedor |o--o{ Maquina : "es su proveedor"
    PerfilAcceso |o--o{ Maquina : "la lee"
    Maquina |o--o{ Maquina : "aloja las virtuales"
    Maquina |o--o{ MAC : "tiene"
    Maquina ||--o{ Acceso : "se entra por"
    Maquina |o--o{ DireccionIP : "usa"
    Maquina |o--o| DireccionIP : "IP principal"
    Maquina ||--o{ SoftwareInstalado : "tiene instalado"
    Maquina {
        text nombre UK "único entre las no retiradas"
        text tipo "física o virtual"
        text estado "activa, apagada, averiada o retirada"
        text num_serie UK "único entre las físicas"
        text num_inventario UK
        text imei UK
        text criticidad
        text origen_alta "a mano, importación o descubrimiento"
        jsonb campos_extra "los campos personalizados"
    }
```

- Una máquina es **física o virtual**. Solo una virtual puede estar alojada en otra (su «host»): la base no deja
  ponérselo a una física.
- Su **nombre es único entre las que no están retiradas**, sin distinguir mayúsculas: el nombre de una retirada se
  puede volver a usar. El nº de inventario y los IMEI, únicos cuando tienen valor. El nº de serie, único entre las
  físicas cuando tiene valor (también frente a una retirada: es el mismo equipo); en las virtuales se puede repetir.
- La **categoría** decide qué es: de usuario, servidor, comunicaciones y seguridad, o dispositivo. Las de
  comunicaciones y seguridad (switches, routers, cortafuegos, wifi) llevan además las pestañas de puertos, MACs vistas
  y enlaces.
- Casi todo lo que cuelga de ella es opcional: una máquina se puede dar de alta solo con su nombre e ir completándose
  a mano, con un Excel o con lo que lee la red.

## Las IPs

```mermaid
erDiagram
    VRF |o--o{ Segmento : "separa"
    VRF |o--o{ Rango : "separa"
    VRF |o--o{ DireccionIP : "separa"
    Sede |o--o{ Segmento : "está en"
    Maquina |o--o{ Rango : "es su servidor DHCP"
    Maquina |o--o{ DireccionIP : "usa"
    DireccionIP ||--o{ PuertoAbierto : "tiene abierto"
    Aplicacion |o--o{ PuertoAbierto : "lo sirve"
    Segmento ||--o| EstadoSegmento : "cómo lo ve el escáner"
    Segmento {
        cidr red UK "única en su VRF"
        inet puerta_enlace
        int vlan
        bool escanear
    }
    Rango {
        inet inicio
        inet fin "sin solaparse con otro del VRF"
        text uso "DHCP o reservado"
    }
    DireccionIP {
        inet direccion UK "única en su VRF"
        text estado
        macaddr mac_vista "la pone el escáner"
        timestamp ultima_respuesta "la pone el escáner"
    }
    PuertoAbierto {
        int puerto UK "único con su IP y protocolo"
        text estado "Nuevo, Confirmado o Cerrado"
        text servicio "el de una persona o el que supone el escáner"
        text servicio_visto "lo identificado, lo pone el escáner"
        text riesgo "da el aviso S"
        bool tls
        bool http
    }
```

- **Una IP no guarda a qué segmento pertenece: lo calcula la base.** PostgreSQL sabe si una dirección está dentro
  de una red (`192.0.2.25` dentro de `192.0.2.0/24`), y un índice GiST en cada tabla hace que «las IPs de este
  segmento» no recorra la tabla entera. Si se cambia la máscara de un segmento, sus IPs se recolocan solas, sin tocar
  ninguna fila.
- **Los VRF** separan direccionamientos que se repiten (el mismo rango privado en dos sitios). Sin VRF, todo va en la
  tabla global, que cuenta como un VRF más.
- Las direcciones se guardan con los tipos de red de PostgreSQL (`inet`, `cidr`, `macaddr`): se ordenan como
  direcciones (`192.0.2.9` antes que `192.0.2.10`) y no como texto.
- **Un puerto abierto guarda lo que el escáner ha visto en él**: lo que identificó (`servicio_visto`, `producto`,
  `version`, `detalle`, `riesgo`, `tls`, `http` y cuándo, `identificado`). No se editan en el formulario y se exportan
  como columnas de solo lectura («Ya está» al importar). El `servicio` sigue siendo el de la lista, que puede corregir
  una persona; el escáner lo cambia por el identificado solo si era suyo. En el historial cuenta lo identificado, pero
  no cuándo (`identificado`, como `ultima`, no da eventos) ni el `producto` como nombre del puerto
  (`CAMPOS_NOMBRE_HISTORIAL`).

El **estado de una IP** lo cambia una persona o el escáner, nunca los dos a lo loco: el escáner sube y baja lo que ve,
pero liberar (borrar) una IP lo decide siempre una persona. Lo que hace el escáner con cada estado está en la guía,
[Los estados de una IP](../guia/escaner.md#los-estados-de-una-ip).

```mermaid
stateDiagram-v2
    state "Asignada" as asignada
    state "Revisar" as revisar
    state "Candidata a liberar" as candidata
    state "Reservada" as reservada
    state "Conflicto de IP" as conflicto

    [*] --> asignada: se registra
    [*] --> reservada: se reserva
    [*] --> revisar: el escáner la ve<br/>y nadie la registró
    asignada --> candidata: 45 días sin responder
    candidata --> asignada: responde con su MAC
    asignada --> revisar: responde otra MAC
    candidata --> revisar: responde otra MAC
    revisar --> asignada: una persona sabe de quién es
    reservada --> asignada: responde con la MAC prevista
    asignada --> conflicto: dos equipos a la vez
    conflicto --> asignada
    note left of conflicto
        Vuelve a como estaba
        tras 24 horas en calma
    end note
    candidata --> [*]: una persona la libera
```

Las de un rango DHCP las apunta el escáner cuando responden, pero nunca les cambia el estado.

## Las conexiones

Puertos, MACs vistas y enlaces son sobre todo de los equipos de red: lo que se escribe a mano o con una plantilla, y
lo que lee la lectura SNMP.

```mermaid
erDiagram
    Maquina ||--o{ PuertoRed : "tiene"
    Maquina ||--o{ MacVista : "ve en su tabla"
    PuertoRed |o--o{ MacVista : "en este puerto"
    Maquina ||--o{ Enlace : "es el extremo A"
    Maquina ||--o{ Enlace : "es el extremo B"
    PuertoRed |o--o| Enlace : "puerto A"
    PuertoRed |o--o| Enlace : "puerto B"
    PuertoRed {
        text puerto UK "único en su equipo"
        text estado "conectado, desconectado o deshabilitado"
        text modo "acceso o troncal"
        int vlan_acceso
        text vlans_permitidas
    }
    MacVista {
        macaddr mac
        int vlan
        text origen "a mano, plantilla, SNMP o tabla ARP"
    }
    Enlace {
        text medio "cobre, fibra, inalámbrica o virtual"
        text origen "a mano, plantilla, LLDP/CDP o sugerencia aceptada"
    }
```

De dónde sale cada fila:

```mermaid
flowchart LR
    mano["A mano<br/>en la ficha"]
    plantilla["Plantillas Excel<br/>Puertos, Tabla de MACs, Enlaces"]
    subgraph snmp["La lectura SNMP de un equipo de red"]
        interfaces["sus interfaces"]
        macs["su tabla de MACs"]
        arp["su tabla ARP<br/>(routers y cortafuegos)"]
        vecinos["sus vecinos<br/>LLDP o CDP"]
    end
    puertos["PuertoRed"]
    vistas["MacVista"]
    enlaces["Enlace"]
    cola["Equipos descubiertos"]

    mano --> puertos & vistas & enlaces
    plantilla --> puertos & vistas & enlaces
    interfaces --> puertos
    macs --> vistas
    arp --> vistas
    vecinos -->|"vecino conocido"| enlaces
    vecinos -->|"vecino desconocido"| cola
    macs -->|"MAC desconocida"| cola

    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef persona fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    class interfaces,macs,arp,vecinos app
    class puertos,vistas,enlaces,cola datos
    class mano,plantilla persona
```

- **Un enlace solo se crea solo con LLDP o CDP**: un switch dice «en mi puerto X está tal equipo, en su puerto Y». La
  tabla de MACs y la ARP dicen qué MAC se ve en cada puerto, pero no crean enlaces. Basta con que uno de los dos
  extremos lo cuente: un equipo que no manda LLDP ni CDP a sus vecinos, y que tampoco da los suyos por SNMP, no sale
  enlazado si nadie lo apunta a mano.
- Si LLDP dice otra cosa que un enlace apuntado a mano, gana LLDP y queda un aviso: el cable puede haber cambiado de
  sitio.
- Un puerto, en un solo enlace; y un enlace une dos equipos distintos. La base no deja repetir un puerto en la misma
  columna (dos enlaces con el mismo puerto A, o con el mismo puerto B) ni un enlace de un equipo consigo mismo; que
  un puerto no esté como A en un enlace y como B en otro lo comprueba Enlace.clean(), que pasan el formulario, la
  importación y las sugerencias aceptadas; la lectura SNMP, antes de poner un puerto en un enlace de LLDP/CDP, lo
  quita de los demás (conexiones/snmp.py).

## La organización: sedes, ubicaciones y personas

```mermaid
erDiagram
    Sede ||--o{ Ubicacion : "contiene"
    TipoUbicacion |o--o{ Ubicacion : "la tipifica"
    Ubicacion |o--o{ Ubicacion : "contiene"
    Contacto |o--o{ Sede : "es responsable"
    GrupoContactos |o--o{ GrupoContactos : "contiene"
    Contacto }o--o{ GrupoContactos : "es de"
    Proveedor |o--o{ Contacto : "es su empresa"
    Sede |o--o{ Contacto : "trabaja en"
    Ubicacion |o--o{ Contacto : "se sienta en"
    Contacto |o--o| User : "su cuenta en la aplicación"
    Contacto {
        text nombre
        text login UK "sin distinguir mayúsculas"
        text correo
        text telefono
        text tipo
        bool activo
    }
```

- Las **ubicaciones** van unas dentro de otras, hasta 10 niveles: edificio, planta, sala, armario. Los tipos de serie
  son Edificio, Planta, Aula, Despacho, CPD, Sala SAI, Armario o rack, Puesto y Otro, y se pueden añadir más. Todo lo
  de una ubicación es de su sede: una que tiene algo dentro (otras ubicaciones, máquinas, periféricos o personas) no
  cambia de sede (`Ubicacion.clean`).
- Los **grupos de personas** (departamentos, equipos) también van en árbol, y una persona puede estar en varios.
- Una **persona** puede tener cuenta en la aplicación (`User` de Django), o no: el inventario apunta a las personas
  aunque nunca entren.

## Los servicios: aplicaciones, software, licencias y certificados

```mermaid
erDiagram
    Aplicacion ||--o{ Despliegue : "está desplegada"
    Maquina ||--o{ Despliegue : "la tiene"
    Software |o--o{ Despliegue : "sobre"
    Aplicacion }o--o{ Aplicacion : "depende de"
    Aplicacion }o--o{ GrupoContactos : "la usan"
    Software ||--o{ SoftwareInstalado : "instalado en"
    Maquina ||--o{ SoftwareInstalado : "tiene"
    Fabricante |o--o{ Software : "lo hace"
    Licencia |o--o{ Software : "lo cubre"
    Licencia ||--o{ AsignacionLicencia : "se asigna"
    Contacto |o--o{ AsignacionLicencia : "a una persona"
    Maquina |o--o{ AsignacionLicencia : "o a una máquina"
    Aplicacion |o--o{ Licencia : "es para"
    Certificado }o--o{ Maquina : "puesto en"
    Certificado }o--o{ Aplicacion : "lo usa"
    Certificado |o--o| Certificado : "sustituye a"
    Certificado {
        text huella UK
        text nombre_comun
        date caducidad
        text num_serie
    }
    AsignacionLicencia {
        date desde
        date hasta
    }
```

- Una **aplicación** es lo que la organización usa (la intranet, la nómina); un **despliegue** dice en qué máquina
  está y sobre qué software (un servidor web, una base de datos).
- El **software instalado** lo apuntan una persona, la lectura SNMP o el fichero de una auditoría, y se cruza con el
  catálogo. Su **origen** dice quién: A mano, Importación, Automático (la lectura SNMP) o Auditoría. Lo que la lectura
  o una auditoría ve y no está en el catálogo lo da de alta en él (alta automática). La lectura quita de la máquina lo
  automático que deja de ver; una auditoría, lo de la auditoría anterior que ya no trae. Ninguna toca lo de otro
  origen.
- Una **asignación de licencia** va a una persona o a una máquina, nunca a las dos ni a ninguna; y la misma licencia
  no se puede asignar dos veces sin fecha de fin a la misma persona o máquina.
- Un **certificado** se reconoce por su huella; cuando se renueva, el nuevo dice a cuál sustituye.

## El uso: periféricos, préstamos y líneas móviles

```mermaid
erDiagram
    TipoPeriferico ||--o{ Periferico : "lo tipifica"
    Maquina |o--o{ Periferico : "lo tiene conectado"
    Ubicacion |o--o{ Periferico : "está en"
    Contacto ||--o{ Prestamo : "se lo llevó"
    Maquina |o--o{ Prestamo : "se presta"
    Periferico |o--o{ Prestamo : "se presta"
    User |o--o{ Prestamo : "lo entregó"
    Contacto |o--o{ LineaMovil : "la usa"
    Maquina |o--o{ LineaMovil : "va en el móvil"
    Proveedor |o--o{ LineaMovil : "es el operador"
    Prestamo {
        date desde
        date devuelto_el
    }
    LineaMovil {
        text numero UK "único entre las de alta"
        text iccid UK "único entre las de alta"
        text estado
    }
```

- Un **préstamo** es de una máquina o de un periférico, uno de los dos. Lo que está prestado y sin devolver no se
  puede volver a prestar: lo impide la base.
- Una **línea móvil** tiene número y SIM únicos entre las que están de alta: una línea dada de baja deja su número
  libre para otra.

## Lo que trae la red

El escáner y la lectura SNMP no escriben directamente en el inventario lo que no conocen: lo dejan en una cola que
revisa una persona.

```mermaid
erDiagram
    PerfilAcceso |o--o{ Maquina : "la lee"
    PerfilAcceso |o--o{ Cluster : "lo lee"
    Maquina ||--o| LecturaSNMP : "su última lectura"
    PerfilAcceso |o--o{ LecturaSNMP : "con este perfil"
    Cluster ||--o| LecturaCluster : "su última lectura por la API"
    Cluster ||--o{ VirtualLeida : "sus virtuales en la API"
    Maquina ||--o| VirtualLeida : "su ID en la API"
    DireccionIP |o--o{ EquipoDescubierto : "su IP"
    Maquina |o--o{ EquipoDescubierto : "lo vio"
    Maquina |o--o{ EquipoDescubierto : "es esta máquina"
    EquipoDescubierto |o--o{ Aviso : "sus avisos"
    PuertoAbierto ||--o| WebEncontrada : "su web"
    Certificado |o--o{ WebEncontrada : "el que enseña"
    Aplicacion |o--o{ WebEncontrada : "dada de alta como"
    Despliegue |o--o{ WebEncontrada : "con su despliegue"
    Maquina |o--o{ WebEncontrada : "su gestión remota"
    WebEncontrada ||--o{ GestionDescartada : "no es de esta máquina"
    Maquina ||--o{ GestionDescartada : "descartada"
    WebEncontrada ||--o| GestionRedfish : "se lee por Redfish"
    PerfilAcceso ||--o{ GestionRedfish : "con este perfil"
    PuertoAbierto ||--o{ NombresProbados : "cuándo se pidió cada nombre"
    PerfilAcceso {
        text tipo "SNMP v2c, SNMP v3, la API de un cortafuegos o un hipervisor, o Redfish"
        text comunidad "cifrada"
        text clave_autenticacion "cifrada"
        text clave_cifrado "cifrada"
        text clave_api "cifrada (también el secreto del token de Proxmox VE)"
        text contrasena "cifrada (la de vCenter o la de Redfish)"
        text servidor "el de la API de un hipervisor"
        text huella_tls
    }
    VirtualLeida {
        text id_externo "VMID o UUID de instancia"
        text ref "el ID de vCenter (vm-101)"
        text host "el nombre que le da la API"
        json macs "las de la última lectura entera"
        bool encendida_vista
    }
    LecturaCluster {
        timestamp ultima_buena
        json avisos
        json hosts_leidos "los de la última lectura buena"
        json detalles_pedidos "cuándo se pidió el detalle de cada virtual"
    }
    EquipoDescubierto {
        macaddr mac UK
        text nombre "el que da la red"
        text fuente "escáner, tabla de MACs, ARP, vecino..."
        text estado
    }
    WebEncontrada {
        int codigo "el código HTTP"
        text url "la de la última respuesta"
        text titulo "recortado y limpio"
        text redirige_a "otra máquina u otro puerto: no se sigue"
        text huella "la del certificado que enseña"
        text estado "nueva, dada de alta o descartada"
        text categoria "qué es: gestión remota, hipervisor..."
        text producto "iDRAC 9, Proxmox VE..."
        jsonb identificadores "nº de serie, modelo y nombre de su servidor"
        jsonb pistas "las del HTML, para volver a clasificarla"
        text cifrado_debil "si solo saluda con TLS de antes"
        text gestion "asociada por el escáner, por su Redfish o por una persona"
    }
    GestionRedfish {
        text destino_confirmado "IP:puerto que confirmó una persona"
        text huella_confirmada "la del certificado que se confirmó"
        timestamp pedida "Leer ahora"
        timestamp ultima_buena
        text error
        bool rechazada "las credenciales no valen"
        jsonb leido "lo que dijo, con sus MACs y sus nº de serie"
        text huella_vista "la de otro certificado, si lo presenta"
        jsonb propuestas_descartadas
    }
    NombresProbados {
        text paso "webs o certificados"
        jsonb probados "nombre: cuándo se pidió"
    }
    Avistamiento {
        inet ip
        macaddr mac
        timestamp desde
        timestamp hasta
    }
```

- **VirtualLeida** guarda, de cada máquina virtual que se ha casado con la API de su hipervisor, su ID allí (el VMID
  de Proxmox VE o el UUID de instancia de vCenter): con él se la encuentra en la siguiente lectura aunque cambie de
  nombre. Guarda también sus MACs (con ellas se sabe si un VMID que se vuelve a usar es otra virtual), su ID de
  vCenter (`ref`, «vm-101»: con él se la encuentra en una lectura que no ha leído su detalle, y no por su nombre) y
  cuándo se vio y se vio encendida (una MAC de una máquina que otro clúster sigue viendo no se le quita). Es de la
  lectura, no de una persona: se borra con su clúster y no tiene historial.
- **LecturaCluster** guarda cómo fue la última lectura de cada clúster por la API y, de la última buena, sus hosts
  (`hosts_leidos`, con el nombre y la IP que da la API: un clúster no se lleva la máquina de un host que otro sigue
  dando) y cuándo se pidió la configuración o el detalle de cada virtual (`detalles_pedidos`: si el plazo no llega
  para todas, la lectura siguiente empieza por las que faltan). Tampoco tiene historial.
- **Avistamiento**, **IPEnConflicto** y **ConflictoRevisado** no apuntan a ninguna otra tabla: guardan IPs y MACs
  tal cual, porque lo que ve la red puede no estar en el inventario.
- Las **credenciales de los perfiles** se guardan cifradas con la clave del servidor (Fernet) y no salen nunca en
  pantalla, en el Excel ni en el historial: solo la fecha en que se escribieron.
- **Maquina.destino_confirmado**: adónde puede mandar la lectura las credenciales de su perfil (su IP principal o su
  nombre), como lo dejó quien puede cambiar los perfiles. Se pone al poner el perfil, al cambiarlo si el de antes
  estaba confirmado (Maquina.save) y con «Confirmar» en Lecturas SNMP; no se edita, no se importa ni se exporta. Si no
  coincide con el de ahora, no se le manda nada (descubrimiento/probar.comprueba_destino), tampoco desde Nagios.
- **Nada entra solo en el inventario.** Un equipo descubierto se da de alta, se asocia a una máquina que ya existe o
  se ignora:

```mermaid
stateDiagram-v2
    state "Pendiente" as pendiente
    state "Dado de alta" as alta
    state "Asociado" as asociado
    state "Ignorado" as ignorado

    [*] --> pendiente: lo ve el escáner, un switch,<br/>un router o una plantilla
    pendiente --> alta: una persona crea la máquina
    pendiente --> asociado: una persona lo une<br/>a una máquina que ya existe
    pendiente --> ignorado: una persona lo descarta
    pendiente --> [*]: 30 días sin verse
    ignorado --> [*]: 180 días sin verse
```

Los dados de alta y los asociados no se borran nunca: quedan como la prueba de dónde salió cada máquina.

Las **apps encontradas** (WebEncontrada) son la otra cola: las webs de los puertos web abiertos, una fila por puerto
(PuertoAbierto) y nombre (`host`: vacío, la pedida a la IP; con un nombre, cada otra web de un servidor con varias en
la misma IP, leída con ese nombre en el SNI y en Host; la clave única es el puerto y el nombre), con lo que respondió
su página de inicio. Lo leído lo escribe el escáner, con la cuenta `escaner` de la base, que solo puede cambiar esas
columnas (el nombre solo lo pone al crearla); el estado y la revisión, solo los botones de su ficha. Se da de alta
como aplicación (con su despliegue en la máquina de la IP, si la tiene: quedan enlazados en `aplicacion` y
`despliegue`) o se descarta; las descartadas vuelven a nuevas con «Volver a mostrar», y las dadas de alta, si se borra
su aplicación. Que ya esté en el inventario (un despliegue en su máquina y su puerto, su puerto abierto con
aplicación, o la URL de acceso de una aplicación que va a ella; la leída por un nombre, solo la URL que va a ese
nombre de una aplicación desplegada en su máquina) no se guarda: se calcula al pintar la lista, con unas pocas
consultas (`descubrimiento/encontradas.py`). La `huella` del certificado que enseña cada una se guarda aparte del
certificado enlazado (que puede no estar en Certificados: un autofirmado), para comparar la leída por un nombre con lo
último de la de su IP; no va al historial.

Qué es cada una (`escaner/huellas_web.py`, una tabla de reglas sin base de datos) lo apunta el escáner en cada lectura
(`escaner/clasificacion.py`): `categoria` (vacía, aún sin clasificar), `producto`, `confianza` y, de la gestión remota
de un servidor, `identificadores` (nº de serie, modelo, nombre del servidor y de la gestión remota, firmware, y de
dónde sale cada uno). Para volver a clasificarlas sin leerlas (en cada escaneo de puertos, las que aún no lo están, y
con `manage.py clasifica_webs`) se guarda lo que no estaba ya en la fila: sus `pistas` (claves cortas de qué marcas
tenía su HTML, no el HTML), `certificado_visto` (el sujeto, el emisor y los nombres del que enseña, también uno
autofirmado) y `lectura_gestion` (lo que dijo su gestión remota sin entrar); ni eso ni `clasificada` (cuándo) van al
historial. `cifrado_debil` es el protocolo y el cifrado con los que saludó si solo lo hace con el TLS de antes.
`maquina_gestionada` es el servidor del que es la gestión remota: la pone el escáner (`gestion` «automatica») si su nº
de serie es el de una sola máquina, o una persona («confirmada», con `gestion_por`), con su porqué en `gestion_motivo`
(`descubrimiento/gestion.py`). **GestionDescartada** apunta, por web y máquina, la que una persona dijo que no es: el
escáner no la vuelve a asociar ni se vuelve a sugerir; se borra con la web o con la máquina. Las sugerencias (el nombre
de su servidor, la máquina de su IP) no se guardan: se calculan al pintar. **GestionRedfish** es la lectura por Redfish
de una gestión remota, con un perfil de Redfish (`descubrimiento/redfish.py`, `escaner/ronda_redfish.py`): el destino
que confirmó una persona (`destino_confirmado`, IP y puerto, y `huella_confirmada`, la del certificado, con quién y
cuándo), cómo fue su última lectura (como LecturaSNMP: `error`, `configuracion`, `corregir`; y `rechazada`, si no
valen las credenciales), lo que dijo en la última buena (`leido`, con las MACs, los nº de serie y los nombres de sus
servidores ya como se buscan, en arrays JSON: `leido__macs__contains`) y la huella del certificado que presenta si no
es el confirmado (`huella_vista`). Lo que cambia en cada lectura no va al historial; el perfil, la confirmación y las
propuestas descartadas, sí. Con ella, la web se asocia sola (`gestion` «redfish», firmada por «Gestión remota
(Redfish)») si una MAC o un nº de serie señalan a una sola máquina física; lo que propone para la máquina (su nº de
serie y su modelo, si los tiene vacíos) se calcula al pintar y lo pone una persona. Se borra con la web o con el
perfil. La cuenta de la base del escáner no la lee (`nucleo/cuentas_bd.py`): las credenciales no son suyas, y lo que
asocia Redfish no lo toca. **NombresProbados** guarda, por puerto abierto y paso (las webs o los
certificados), cuándo pidió el escáner cada nombre nuevo, para turnarlos cuando no caben todos; se borra con su
puerto, y solo lo escribe el escáner.

### Las sondas

```mermaid
erDiagram
    Sonda ||--o{ SegmentoDeSonda : "lee"
    Segmento ||--o| SegmentoDeSonda : "de una sonda como mucho"
    Sonda ||--o| TokenSonda : "su token"
    Sonda ||--o{ ReporteSonda : "sus informes"
    Sonda {
        text nombre "único: firma «Sonda <nombre>»"
        datetime revocada
        datetime ultima_conexion
        inet ultima_ip
        text version "la imagen que dice llevar"
        int rechazados "informes que no eran del formato"
    }
    TokenSonda {
        text huella "SHA-256 del token, única"
        datetime creado
    }
    ReporteSonda {
        text tipo "barrido o puertos"
        datetime recibido
        bytes contenido "el JSON comprimido, tal cual"
        text estado "pendiente, aplicado, descartado o error"
        int descartados "lo de fuera de sus segmentos"
        text resumen "lo que ha apuntado"
    }
```

Las [sondas](02-arquitectura.md#las-sondas-de-los-segmentos-lejanos) (`sondas/models.py`). **Sonda** es la máquina
de un segmento lejano: su nombre (único, con el que firma en el historial), cuándo y desde dónde habló por última vez,
la imagen que dice llevar y cuántos informes se le han rechazado. **SegmentoDeSonda** dice qué segmentos lee, con el
segmento único: uno es de una sonda como mucho, y el escáner del central no recorre los que lo son. **TokenSonda**
guarda solo la huella SHA-256 de su token (único, para buscarlo por ella): el token no se guarda en ningún sitio; al
revocarla se borra. **ReporteSonda** es cada informe tal como llegó (comprimido, ya sin lo de fuera de sus
segmentos), con su estado: lo guarda la web (pendiente) y lo apunta el descubrimiento, que solo puede cambiar su
estado, cuándo se apuntó, lo descartado, sus errores y su resumen. Sonda va al historial (su alta, su nombre, cuándo
se revoca o cambia su token; no cada conexión); SegmentoDeSonda, TokenSonda y ReporteSonda no (los segmentos de cada
una se ven en su ficha y en el registro de la aplicación; el token no debe estar en ninguna parte, y lo que apunta
cada informe ya va al historial de lo que cambia). La cuenta del escáner lee las sondas pero no su token.

## Las reglas que pone la propia base de datos

La aplicación comprueba los datos antes de guardar, para dar un mensaje claro en el formulario. Pero la última
palabra la tiene PostgreSQL: **54 reglas con nombre** que no se saltan ni una importación, ni el escáner, ni alguien
con acceso directo a la base. Las que más importan:

| Regla | Tabla | Qué impide |
|---|---|---|
| `ip_unica_por_vrf` | IPs | La misma IP dos veces en el mismo VRF (compara la dirección sin la máscara) |
| `segmento_unico_por_vrf` | Segmentos | El mismo segmento dos veces en el mismo VRF |
| `rango_sin_solapes_por_vrf` | Rangos | Dos rangos que se solapan en el mismo VRF |
| `maquina_nombre_unico` | Máquinas | Dos máquinas sin retirar con el mismo nombre |
| `maquina_inventario_unico`, `maquina_imei_unico` | Máquinas | Un nº de inventario o un IMEI repetidos |
| `maquina_serie_unico` | Máquinas | Dos equipos físicos con el mismo nº de serie (sin mirar mayúsculas) |
| `solo_las_virtuales_tienen_host` | Máquinas | Que una máquina física esté alojada en otra |
| `enlace_entre_dos_equipos` | Enlaces | Un cable de un equipo a sí mismo |
| `enlace_puerto_a_unico`, `enlace_puerto_b_unico` | Enlaces | Un puerto en dos enlaces |
| `licencia_a_usuario_o_maquina` | Asignaciones de licencias | Una asignación sin destino, o a una persona y a una máquina a la vez |
| `licencia_sin_fin_una_vez_por_persona` | Asignaciones de licencias | La misma licencia dos veces sin fin a la misma persona (y lo mismo por máquina) |
| `prestamo_de_maquina_o_periferico` | Préstamos | Un préstamo sin nada prestado, o con dos cosas |
| `prestamo_maquina_sin_devolver_una_vez` | Préstamos | Prestar lo que ya está prestado y sin devolver (y lo mismo con un periférico) |
| `lineamovil_numero_unico_sin_baja` | Líneas móviles | Dos líneas de alta con el mismo número (y lo mismo con la SIM) |
| `certificado_huella_unica` | Certificados | El mismo certificado dos veces |
| `equipodescubierto_con_mac_o_ip` | Equipos descubiertos | Una fila sin MAC ni IP, con la que no se sabría qué equipo es |
| `persona_login_unico` | Personas | Dos personas con el mismo usuario |

Las demás son de «nombre único» en los catálogos (fabricantes, categorías, etiquetas, sedes...).

Además, cada relación es una clave ajena: no puede quedar una fila apuntando a algo que no existe. Al borrar, la
aplicación sigue una de tres reglas, según la relación:

```mermaid
flowchart LR
    borrar(["Borrar una fila"])
    borrar --> protege["<b>No deja</b> · 35 relaciones<br/>una categoría con máquinas, un VRF con IPs,<br/>un host con virtuales, una máquina prestada,<br/>una persona con licencias"]
    borrar --> arrastra["<b>Se lleva lo suyo</b> · 22<br/>los puertos y enlaces de una máquina,<br/>sus accesos, su software instalado"]
    borrar --> vacia["<b>Deja el hueco</b> · 43<br/>si se borra una persona,<br/>sus máquinas se quedan sin responsable"]

    classDef rojo fill:#FDECEA,stroke:#C62828,color:#4A0B0B
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef externo fill:#F1F3F4,stroke:#5F6368,color:#202124
    class protege rojo
    class arrastra datos
    class vacia externo
```

Lo que PostgreSQL pone de su parte:

| Pieza | Para qué |
|---|---|
| Tipos `inet`, `cidr` y `macaddr` | Guardar IPs, redes y MACs como lo que son: se comparan, se ordenan y se sabe si una IP está dentro de una red |
| Índices GiST | Buscar por red deprisa: las IPs de un segmento, el segmento de una IP |
| Extensión `btree_gist` y tipo `inetrange` | La regla de que dos rangos del mismo VRF no se solapen |
| Extensión `pg_trgm` | Buscar por parecido: «pc042» encuentra OFICINAPC042 |
| Extensión `unaccent` | Buscar sin tildes: «garcia» encuentra García |
| `jsonb` | Los campos personalizados de cada fila |

Las tres extensiones son «de confianza» en PostgreSQL: las crea el dueño de la base, sin ser superusuario.

## El historial de cambios

Cada alta, cambio o baja de las 39 tablas que se siguen deja una **foto de la fila** en su tabla de historial. No la
hace la aplicación: la hace **un trigger de PostgreSQL**, así que queda apuntado venga el cambio de donde venga (la
web, una importación, el escáner o alguien con acceso directo a la base). Quién y por qué lo pone quien hace el
cambio, en el «contexto».

```mermaid
sequenceDiagram
    autonumber
    actor persona as Persona
    participant web as web (Django)
    participant pg as PostgreSQL
    participant hist as Tabla de historial
    persona->>web: Guarda la ficha de una máquina
    web->>pg: Contexto: quién y desde qué página
    web->>pg: UPDATE de la fila
    pg->>hist: el trigger copia la fila nueva con el contexto
    pg-->>web: Guardado
    Note over web,hist: El escáner y la lectura SNMP firman igual,<br/>con «Escáner» o «SNMP» y el motivo del cambio
```

- **Lo que cambia solo, no deja foto**: la última respuesta de una IP o la última vez que se vio un puerto cambian
  cada pocos minutos y llenarían el historial de ruido.
- **Los secretos no entran nunca**: las tablas de historial de los perfiles de acceso y del dominio no tienen las
  columnas de las claves, solo la fecha en que se escribieron.
- **No se borra solo**, ni siquiera cuando se borra la fila: la baja queda como la última foto.
- **Ni la aplicación ni el escáner pueden cambiarlo ni borrarlo**: sus tablas son de otra cuenta de la base,
  `historial`, y ellas solo pueden leerlas y añadirles fotos ([Seguridad](06-seguridad.md#las-cuentas-y-los-permisos)).
- Se ve en la pestaña Historial de cada ficha y, todo junto, en el Registro; las dos cosas se pueden descargar en
  Excel. Más en la guía: [El historial](../guia/historial.md).

## Notas, etiquetas y campos personalizados

- Las **notas** de todas las fichas van en una sola tabla, con el tipo de objeto y su número (la «relación genérica»
  de Django). Tienen cuatro tipos (información, correcto, atención e importante) y solo se escriben en la aplicación.
- Las **etiquetas** son una lista común que se pone en máquinas, IPs, segmentos, personas, aplicaciones...
- Los **campos personalizados** los define el administrador sin tocar el código ni la base:

```mermaid
flowchart LR
    admin["El administrador define un campo<br/>en una tabla: nombre y tipo,<br/>si es obligatorio, si sale en la lista,<br/>si se puede filtrar"]
    campo[("CampoPersonalizado")]
    formulario["El formulario<br/>lo pide"]
    lista["La lista lo enseña<br/>y lo filtra"]
    excel["El Excel lo exporta<br/>y lo importa"]
    fila[("La fila lo guarda<br/>en campos_extra · jsonb")]

    admin --> campo
    campo --> formulario & lista & excel
    formulario --> fila
    excel --> fila

    classDef persona fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class admin persona
    class formulario,lista,excel app
    class campo,fila datos
```

Los tipos son texto, texto largo, número, sí/no, fecha, lista de valores, URL y correo. En las máquinas, un campo
puede ser solo de una categoría; en los periféricos, solo de un tipo. Más en la guía:
[Campos personalizados](../guia/campos-personalizados.md).

## Ajustes, dominio y preferencias

- **Ajustes**: una sola fila, que crea su migración con los valores de serie (los minutos entre lecturas SNMP, los
  días para dar una IP por candidata a liberar, el formato de los números, los días sin ver un programa para
  quitarlo, los programas que no se apuntan, el escaneo amplio y su ritmo...). Cuándo fue el último escaneo de puertos
  y el último amplio los escribe el escáner, con su cuenta (`ultimo_escaneo_*`), y no dan eventos en el historial.
- **Dominio**: la conexión al directorio para entrar con las cuentas del dominio. La contraseña de la cuenta de
  lectura va cifrada como las de los perfiles, y tampoco pasa al historial.
- **Preferencias de lista**: las columnas que elige cada persona en cada lista.
- **Lo que no va a Nagios** («Elegir qué va a Nagios»): solo lo quitado, así lo nuevo va solo. Cuatro tablas con
  historial: las máquinas (MaquinaFueraDeNagios), los puertos de cada máquina (PuertoFueraDeNagios: la máquina, el
  protocolo y el número, no la fila del puerto abierto, que el escáner borra y vuelve a crear), las URL de las
  aplicaciones (UrlFueraDeNagios: por la aplicación, que tiene una sola URL) y los certificados
  (CertificadoFueraDeNagios). Cada fila se borra con lo suyo (CASCADE) y no sale en «Relacionado». Qué comprobaciones
  van (puertos, SNMP, certificados y URL) y el último servidor de Nagios elegido van en Ajustes (los campos
  `nagios_*`). No es del inventario: no va en el Excel global y se vacía al sobrescribirlo (el servidor de Nagios
  guardado también, porque es una máquina; las comprobaciones, no).

## Los datos de personas

El inventario guarda datos de personas en estos sitios. Ninguno sale de la aplicación salvo en las descargas que hace
quien tiene permiso.

| Dónde | Qué | Cuánto se guarda |
|---|---|---|
| Personas | Nombre, usuario, correo, teléfono, cargo, sede y ubicación | Hasta que se borra a mano |
| Registro de accesos | Usuario escrito, IP, hora, navegador y si entró | 365 días; se borra solo |
| Préstamos | Qué tiene cada persona y desde cuándo | Hasta que se borra a mano |
| Líneas móviles | Qué número usa cada persona | Hasta que se borra a mano |
| Licencias | Qué licencia tiene asignada cada persona | Hasta que se borra a mano |
| Historial | Quién cambió qué y cuándo | No se borra solo |

El registro de accesos no es parte del inventario: ni se exporta ni se importa.

## Lo que se borra solo

La limpieza diaria quita lo que la red ya no ve y lo que nadie va a usar; el software automático lo quita la propia
lectura SNMP, y el de una auditoría, la siguiente auditoría de esa máquina. Lo que escribe una persona no lo toca.

| Qué | Cuándo se borra |
|---|---|
| Enlaces que creó LLDP/CDP | 30 días sin verse |
| Puertos que leyó el SNMP | 30 días sin verse |
| MACs vistas por SNMP o en una tabla ARP | 365 días sin verse |
| Avistamientos del escáner | 365 días (se cambia en Ajustes) |
| Equipos descubiertos pendientes | 30 días sin verse |
| Equipos descubiertos ignorados | 180 días sin verse |
| Apps encontradas nuevas | 30 días sin verse su puerto abierto |
| Apps encontradas descartadas | 180 días sin verse su puerto abierto |
| Importaciones subidas y sin importar | 30 días (se borra el fichero, que lleva datos) |
| Tareas terminadas de la cola | 30 días |
| Registro de accesos | 365 días |
| Software instalado automático que ya no se ve | 7 días sin verse (se cambia en Ajustes), en una lectura entera de su máquina, si nadie le ha puesto comentarios, campos ni notas |
| Software instalado de una auditoría que la siguiente ya no trae | Al importar esa auditoría, si la máquina viene en ella entera y sin errores, y nadie le ha puesto comentarios, campos ni notas |
| Software del catálogo con alta automática (lo dio de alta la lectura o una auditoría) | Al acabar cada ronda SNMP y cada auditoría, si ya no está en ninguna máquina y nadie le ha puesto nada |
| Informes de las sondas ya apuntados, descartados o con error | 30 días (lo que apuntaron se queda) |

## El volumen

- Las cifras reales de la instalación no van en este documento.
- Las listas van paginadas y se ordenan y filtran en la base. **81 comprobaciones** de las pruebas miden que una
  página no hace más consultas ni lee más filas cuando hay más datos: un fallo de rendimiento de ese tipo no llega a
  producción sin que una prueba se ponga roja.
- Una importación admite hasta **50.000 filas** (se cambia con `INVENTARIO_MAX_FILAS_IMPORTACION`); las grandes van a
  la cola de tareas y no bloquean la web.
- Lo que más crece es el historial, porque no se borra; por eso lo que cambia solo cada pocos minutos no deja foto.

## Cómo cambia el modelo

```mermaid
flowchart LR
    codigo["Cambio en un<br/>models.py"]
    migracion["Migración nueva<br/>manage.py makemigrations"]
    repo["Repositorio<br/>código y migración juntos"]
    pipeline["Pipeline<br/>falla si falta una migración<br/>y prueba todas desde cero"]
    actualizar["actualizar.sh en el servidor<br/>1 · copia cifrada de la base<br/>2 · manage.py migrate<br/>3 · arranca lo nuevo"]

    codigo --> migracion --> repo --> pipeline --> actualizar

    classDef persona fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class codigo,migracion persona
    class repo,pipeline app
    class actualizar datos
```

- Cada módulo tiene su carpeta `migrations/`: la historia de sus tablas, paso a paso. La base sabe cuáles ya tiene
  aplicadas (la tabla `django_migrations`) y `migrate` aplica solo las que faltan.
- El pipeline comprueba que no falta ninguna (`makemigrations --check`) y las pruebas crean la base desde cero con
  todas, así que una migración que no aplica no llega al servidor.
- Antes de aplicarlas, `actualizar.sh` hace una copia cifrada de la base: si algo sale mal, se vuelve atrás con ella
  (ver [Actualizar](03-despliegue.md#actualizar)).
