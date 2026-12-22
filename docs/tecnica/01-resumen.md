# 1. Resumen

**En una frase**: un único sitio, instalado en un servidor propio y sin depender de internet, donde está todo lo
que tiene una IP o una MAC (y lo que lo rodea: personas, lugares, software, licencias, certificados), que se mantiene
al día solo con lo que ve en la red y que guarda quién cambió qué y cuándo.

## Qué es

Una aplicación web interna, hecha a medida, con cuatro bloques:

| Bloque | Qué guarda |
|---|---|
| **Equipos** | Máquinas físicas y virtuales (con sus MACs, IPs, clúster, ubicación, responsable y accesos de gestión), periféricos, préstamos y líneas móviles |
| **Red** | Segmentos, rangos (DHCP y reservados), direcciones IP con su estado, VRF, puertos abiertos, puertos de los switches, qué MAC se ve en cada puerto y los enlaces entre equipos |
| **Personas y lugares** | Personas, departamentos, sedes y ubicaciones, y qué tiene asignado cada uno |
| **Software** | Aplicaciones y dónde está desplegada cada una, software instalado, licencias, certificados y proveedores, con lo que caduca a la vista |

Y tres automatismos que la distinguen de una hoja de cálculo:

- **El escáner** recorre cada 5 minutos los segmentos marcados, ve quién responde y con qué MAC, da de alta lo que
  responde sin estar registrado y avisa de lo que no cuadra (una IP ocupada por otro equipo, un conflicto de IP, un
  puerto nuevo abierto).
- **La lectura SNMP** pregunta a los switches, routers y cortafuegos qué tienen: sus puertos, qué equipo está
  conectado a cada uno, sus vecinos y su tabla ARP. Solo lee: nunca cambia nada en ningún equipo.
- **El historial**: cada alta, cambio y baja queda guardada con quién la hizo, cuándo y desde dónde (la web, el
  escáner, una importación).

```mermaid
flowchart LR
    subgraph entra["De dónde salen los datos"]
        personas["Las personas<br/>en la web"]
        excel["El Excel de<br/>inventario"]
        escaner["El escáner<br/>de la red"]
        snmp["La lectura SNMP<br/>de switches y routers"]
    end
    subgraph centro["El inventario"]
        bd[("Base de datos<br/>PostgreSQL")]
        historial[("Historial de<br/>cada cambio")]
    end
    subgraph sale["Lo que da"]
        fichas["Fichas y listas<br/>con filtros"]
        mapa["Mapa y diagrama<br/>de la red"]
        avisos["Avisos y cola de<br/>equipos descubiertos"]
        caduca["Lo que caduca:<br/>licencias, certificados,<br/>garantías"]
        exporta["Exportar a<br/>Excel o CSV"]
        nagios["Configuración<br/>de Nagios"]
    end
    personas --> bd
    excel --> bd
    escaner --> bd
    snmp --> bd
    bd --- historial
    bd --> fichas
    bd --> mapa
    bd --> avisos
    bd --> caduca
    bd --> exporta
    bd --> nagios

    classDef fuente fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef salida fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    class personas,excel,escaner,snmp fuente
    class bd,historial datos
    class fichas,mapa,avisos,caduca,exporta,nagios salida
```

## Qué problema resuelve

| Antes | Con el inventario |
|---|---|
| Los datos repartidos en varios Excel, cada uno con su versión de la verdad | Una sola base, con un Excel de entrada y de salida que se puede retocar y volver a importar |
| Una IP «libre» en el papel que en realidad usa alguien | El escáner dice qué IPs responden de verdad y desde cuándo, y propone las que llevan 45 días sin responder |
| Un conflicto de IP que nadie ve hasta que alguien se queja | El escáner lo detecta (dos equipos con la misma IP) y avisa |
| Un equipo desconocido conectado a la red | Entra en la cola de equipos descubiertos: alguien decide qué es |
| No saber en qué puerto de qué switch está un equipo | La lectura SNMP lo dice, y lo dibuja en el mapa de la red |
| Licencias, certificados y garantías que caducan sin aviso | Lo que caduca sale a la vista con antelación (90 días por defecto) |
| No saber quién cambió un dato ni cuándo | El historial de cada ficha y el registro de cambios de todo el inventario |
| No saber qué equipo tiene prestado cada persona | Préstamos y líneas móviles, con la devolución prevista |

## Qué no hace

Saber lo que no hace evita esperar de ella lo que no es:

- **No configura nada**: no cambia la configuración de ningún switch, router, cortafuegos ni servidor. Escanea y lee;
  una prueba automática falla si aparece en el código cualquier orden SNMP de escritura.
- **No es una herramienta de monitorización**: no hace gráficas de tráfico ni de uso, no vigila servicios cada minuto
  y no manda alertas por correo ni por mensajería. Sus avisos se miran en la propia aplicación.
- **No reparte IPs**: no es un servidor DHCP ni DNS. Refleja lo que hacen ellos.
- **No es una herramienta de tickets** ni de gestión de cambios: guarda el estado y su historia, no el flujo de
  trabajo.
- **No instala ni actualiza software** en los equipos: apunta lo que tienen.
- **No sale a internet**: todo lo que usa (librerías, iconos, fuentes) va dentro de su imagen.

## Por qué una aplicación propia

Antes de esta aplicación se usaron dos herramientas conocidas de código abierto, y se dejaron por lo mismo: no es
abarcable revisar su código entero en cada versión.

```mermaid
flowchart LR
    php["<b>phpIPAM</b><br/>PHP · unas 76.000 líneas<br/>60 CVE desde 2015<br/>(35 de XSS, 9 de inyección SQL)"]
    netbox["<b>NetBox y sus plugins</b><br/>Python · unas 232.000 líneas<br/>45 dependencias directas, 93 en total<br/>32 versiones en un año"]
    propia["<b>Aplicación propia</b><br/>Python · unas 36.000 líneas<br/>14 dependencias directas, 24 en total<br/>sin plugins"]
    php -->|"siguen saliendo fallos:<br/>28 CVE desde 2024"| netbox
    netbox -->|"demasiado que revisar<br/>en cada versión"| propia

    classDef antes fill:#F1F3F4,stroke:#5F6368,color:#202124
    classDef ahora fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    class php,netbox antes
    class propia ahora
```

- **phpIPAM** (solo IPs y segmentos): sus fallos siguen saliendo. En 2026, un acceso completo a su API sin
  autenticarse ([CVE-2026-67602](https://nvd.nist.gov/vuln/detail/CVE-2026-67602), CVSS 9,1). El proyecto, además, no
  emite CVE de todo lo que corrige.
- **NetBox** es mucho más completo, pero es grande y cambia mucho, y lo que hacía falta (escáner, préstamos,
  licencias) va en plugins: cada uno es un proyecto aparte que corre «con el mismo acceso y privilegios que NetBox», y
  sus mantenedores no dan «absolutamente ninguna garantía» sobre la seguridad de una instalación con plugins
  ([su documentación](https://netboxlabs.com/docs/netbox/configuration/plugins/)).
- **La propia**:
  - **cabe entera en una revisión**: unas 6 veces menos código que NetBox;
  - **sin plugins**: lo que se ejecuta queda fijado al construir la imagen;
  - **a medida**: hace exactamente lo que se inventaría, en el orden en que se trabaja;
  - **comprobable**: unas 3.600 pruebas automáticas y 15 exámenes de seguridad antes de publicar cada versión.

Las cifras de phpIPAM y NetBox se midieron el 23/11/2026 (las líneas, con cloc, sin líneas en blanco ni comentarios;
las de NetBox y la propia, sin pruebas ni migraciones), con las fuentes en las notas de la presentación. Las de la
propia son las de hoy. Lo que no se dice: que el código de phpIPAM o NetBox sea secreto (es público) ni que sean malas
herramientas; se dice lo que costaría revisarlas.

## En qué punto está

En producción desde finales de noviembre de 2026, en un servidor de la organización con Docker. Desde entonces se ha
actualizado varias veces con el mismo procedimiento, la última en diciembre de 2026: la cuenta de la base sin
superusuario, el cifrado del proxy a la aplicación, el doble factor, la firma de las huellas y la ventana para elegir
qué va a Nagios.

```mermaid
flowchart LR
    subgraph hecho["En producción"]
        h1["Red, IPs y escáner<br/>con sus avisos"]
        h2["Máquinas, periféricos,<br/>personas y lugares"]
        h3["Software, licencias,<br/>certificados"]
        h4["Préstamos y<br/>líneas móviles"]
        h5["Lectura SNMP, mapa<br/>y diagrama de la red"]
        h6["Importar y exportar,<br/>también en segundo plano"]
        h7["Entrar con las cuentas<br/>del dominio"]
        h8["Filtros de las listas<br/>con varias opciones"]
        h9["Crear al vuelo desde<br/>cualquier formulario"]
        h10["Exportar la configuración<br/>de Nagios"]
        h11["Alta y baja automáticas<br/>del software instalado"]
        h12["Doble factor al entrar<br/>en la aplicación"]
        h13["La aplicación entra en la<br/>base sin superusuario"]
        h14["Cifrado del proxy<br/>a la aplicación"]
        h15["Firma de las huellas<br/>de las imágenes"]
        h16["Elegir qué va<br/>a Nagios"]
    end
    subgraph curso["Hecho, a falta de llevarlo al servidor"]
        c1["Imágenes más pequeñas<br/>(Alpine)"]
    end
    subgraph siguiente["Lo siguiente"]
        s2["Aplicar el bastionado<br/>en el servidor"]
    end
    hecho --> curso --> siguiente

    classDef ok fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef curso fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef luego fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    class h1,h2,h3,h4,h5,h6,h7,h8,h9,h10,h11,h12,h13,h14,h15,h16 ok
    class c1 curso
    class s2 luego
```

El detalle, en [Limitaciones y próximos pasos](09-limitaciones.md).

## Qué cuesta mantenerla

| Concepto | Coste |
|---|---|
| **Licencias** | Ninguna: Django, PostgreSQL, nginx y todas las librerías son de código abierto, sin coste de licencia |
| **Servidor** | Una máquina virtual con Debian y Docker. Lo más pesado medido es importar un Excel de 50.000 filas: hasta unos 900 MB de memoria en el contenedor de las tareas |
| **Servicios externos** | GitHub (el repositorio, privado, y el pipeline: unos 45 minutos de GitHub Actions por cada publicación), su registro de imágenes (ghcr.io) y SonarQube Cloud en su plan gratuito |
| **Trabajo cada mes** | Revisar las propuestas de Dependabot (librerías, imágenes base, herramientas) y el examen mensual de las imágenes publicadas; actualizar el servidor cuando se publica algo (unos minutos, con un solo script) |
| **Trabajo cada día** | Ninguno: el escáner, la lectura SNMP, la limpieza y la copia de seguridad van solos. Mirar los avisos es parte del uso, no del mantenimiento |
| **Riesgo de dependencia** | Es código propio, en español y documentado, con sus pruebas: otra persona con Python y Django puede mantenerlo ([Desarrollo y calidad](08-desarrollo.md)) |

## En cifras

| | |
|---|---|
| Tablas propias en la base de datos | 50 (más 39 de historial) |
| Código de la aplicación | unas 36.000 líneas de Python, 4.900 de plantillas HTML y 2.800 de JavaScript y CSS |
| Pruebas automáticas | unas 3.600 (52.000 líneas), contra PostgreSQL 19 y un directorio LDAP de verdad |
| Exámenes de seguridad antes de publicar | 15 (11 del código y la configuración, 3 de las imágenes y 1 de la web arrancada) |
| Dependencias de Python | 15 directas, 25 en total, todas con su versión exacta y su huella |
| Librerías en el navegador | 3 (Tabler, htmx y Cytoscape.js), una fuente de iconos y los dibujos de los iconos de los mapas (de Tabler Icons y de Simple Icons), servidos por la propia aplicación |
| Contenedores en el servidor | 7: 4 siempre en marcha y 3 que se encienden en el `.env` (el descubrimiento con su lectura SNMP, y la redirección de puertos) |
