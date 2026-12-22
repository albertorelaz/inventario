# 8. Desarrollo y calidad

**Es una aplicación Django normal, en español y con el porqué de cada decisión escrito junto al código: otra persona
con Python y Django puede mantenerla. Cada cambio pasa por unas 3.600 pruebas y 15 exámenes de seguridad antes de
llegar al servidor. El código lo escribe un asistente de IA, dirigido por una persona que decide qué se hace y qué se
publica, y con los mismos controles que cualquier otro código.**

## El código

| | |
|---|---|
| Lenguaje y marco | Python 3.15 y Django 6.1, con el HTML hecho en el servidor (sin una aplicación de JavaScript aparte) |
| Base de datos | PostgreSQL 19 |
| En el navegador | Tabler (los estilos y las ventanas), htmx (filtrar, paginar y crear al vuelo sin recargar la página), Cytoscape.js (el mapa de la red) y los iconos de Tabler. Los sirve la propia aplicación: nada se carga de internet |
| Tamaño | Unas 36.000 líneas de Python, 4.900 de plantillas HTML y 2.800 de JavaScript y CSS ([en cifras](01-resumen.md#en-cifras)) |
| Organización | Quince módulos de Django, cada uno con sus modelos, vistas, plantillas, migraciones y pruebas ([Los módulos](02-arquitectura.md#los-módulos)) |
| Idioma | Todo en español: los nombres, los comentarios, los mensajes y la documentación. Los ficheros con lógica propia empiezan explicando qué hacen y por qué, y lo que no es obvio se explica donde está |

**Las librerías de Python** son 15 directas (25 contando las que traen ellas), cada una con su versión exacta y la
huella de cada fichero: la imagen no instala ninguna que no coincida.

| Librería | Para qué |
|---|---|
| Django | El marco: páginas, formularios, cuentas, migraciones |
| psycopg | Hablar con PostgreSQL |
| django-tables2 y django-filter | Las tablas de las listas y sus filtros |
| django-pghistory | El historial de cambios, con disparadores en la propia base |
| gunicorn | El servidor de la aplicación, detrás del proxy |
| whitenoise | Servir los estilos, los scripts y las imágenes de la aplicación |
| argon2-cffi | Guardar las contraseñas con Argon2 |
| cryptography | Cifrar las credenciales de los perfiles de acceso |
| openpyxl y defusedxml | Leer y escribir Excel, sin los riesgos de su XML |
| pysnmp | Leer los equipos de red por SNMP |
| django-auth-ldap y python-ldap | Entrar con las cuentas del dominio |
| segno | El código QR para activar el doble factor en el móvil |

Lo demás (el escáner, la lectura SNMP, la importación, los avisos, el mapa) es código propio. Menos librerías es menos
código ajeno que vigilar: por eso, por ejemplo, el escaneo de puertos y la API de los cortafuegos se hacen con la
biblioteca estándar de Python.

## Las pruebas

Unas 3.600 pruebas en más de 200 ficheros, unas 52.000 líneas: más código de pruebas que de aplicación. Corren contra un
PostgreSQL 19 de verdad (las reglas de la base también se prueban) y, las del dominio, contra un directorio LDAP que
arrancan ellas mismas con datos inventados. Tardan unos diez minutos en cuatro procesos.

```mermaid
flowchart LR
    pruebas(["Unas 3.600<br/>pruebas"])
    funciona["Que hace<br/>lo que debe"]
    seguro["Que es<br/>seguro"]
    instala["Que se<br/>instala bien"]
    guia["Que la guía<br/>dice la verdad"]
    rapido["Que va<br/>deprisa"]
    pruebas --> funciona & seguro & instala & guia & rapido

    funciona --> modelos["Los modelos y las<br/>reglas de la base"]
    funciona --> paginas["Cada lista, ficha<br/>y formulario"]
    funciona --> importar["Importar y exportar,<br/>también de ida y vuelta"]
    funciona --> red["Escáner, SNMP y API,<br/>sin red: con equipos<br/>inventados"]
    seguro --> permisos["Cada página<br/>con cada grupo"]
    seguro --> cabeceras["Cabeceras, CSRF, sesión,<br/>redirecciones y proxy"]
    seguro --> lectura["Solo lectura: ningún SET,<br/>nada escrito en el directorio"]
    seguro --> cadena["Librerías e imágenes<br/>fijadas por su huella"]
    instala --> scripts["Los scripts del servidor,<br/>con un Docker de mentira"]
    instala --> compose["compose.yaml y el<br/>bastionado: ningún<br/>contenedor sin topes"]
    guia --> enlaces["Sus enlaces, sus capturas y<br/>lo que cuenta del código"]
    guia --> generico["Ni datos reales ni<br/>restos de otros proyectos"]
    rapido --> consultas["Las mismas consultas<br/>con 10 filas que con 1.000"]

    classDef raiz fill:#F1F3F4,stroke:#5F6368,color:#202124
    classDef f fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef s fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    classDef i fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef g fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef r fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class pruebas raiz
    class funciona,modelos,paginas,importar,red f
    class seguro,permisos,cabeceras,lectura,cadena s
    class instala,scripts,compose i
    class guia,enlaces,generico g
    class rapido,consultas r
```

Las que más protegen, porque fallan solas cuando alguien se olvida de algo:

- **Los permisos, página a página.** Recorren cada página de cada tabla (lista, ficha, alta, edición, borrado,
  historial, exportar) con cada grupo. Una página nueva que no diga quién la ve hace fallar las pruebas.
- **Ida y vuelta.** Exportan el inventario entero, lo vuelven a importar en una base vacía y comprueban que sale lo
  mismo: lo que se descarga sirve de verdad para volver a cargarlo.
- **Las puertas traseras.** Leen el código y apuntan cada sitio que abre una conexión, lanza un proceso o ejecuta
  código que no está escrito en el fichero; uno que no esté en la lista revisada hace fallar las pruebas y el
  pipeline.
- **La guía.** Comprueban que lo que la guía de uso cuenta del código (los estados de las IPs, los avisos, los grupos,
  las órdenes) sigue siendo verdad. Si el código cambia, hay que cambiar la guía.
- **El rendimiento.** Las páginas más usadas hacen las mismas consultas a la base con pocas filas que con muchas: una
  lista no se vuelve lenta al crecer el inventario.
- **Solo cifras del 0 al 9.** `isdigit()` y el `\d` de las expresiones dan por cifras también «²» o las de otros
  alfabetos, que `int()` no lee: una dirección con `?sede=²` acababa en un error 500. El código lee un id con
  `nucleo.filtros.un_id()` y las cifras con `[0-9]`; un `isdigit()` sin `isascii()` o un `\d` nuevos hacen fallar las
  pruebas (`nucleo/tests_cifras.py`).

## El pipeline

Cada cambio que llega a `main` pasa por el pipeline de GitHub: las pruebas, los ajustes de producción de Django
(`check --deploy`), SonarQube Cloud, los 15 exámenes de seguridad y, solo si todo va bien, la publicación de las
imágenes con su huella. Lo que examina cada uno, en [Los exámenes](06-seguridad.md#los-exámenes); cómo llega al
servidor, en [El camino del código al servidor](03-despliegue.md#el-camino-del-código-al-servidor).

Lo mismo se puede pasar en el PC antes de unir nada, sin gastar minutos de GitHub: `docker/local/pipeline.sh`, con las
mismas versiones de cada herramienta ([Cómo se trabaja](../contribuir.md)).

## Cómo se trabaja

```mermaid
sequenceDiagram
    autonumber
    actor R as Responsable
    participant A as Asistente de IA
    participant G as GitHub
    participant S as Servidor
    R->>A: lo que hace falta: una función, un fallo, un cambio
    A->>A: en una rama: el código, sus pruebas y la guía
    A->>A: la batería entera de pruebas
    A-->>R: qué cambia, cómo se ha probado y qué falta
    R->>A: visto bueno para unirlo
    A->>G: une la rama en main
    G->>G: pipeline: pruebas y exámenes y, si todo va bien, publica las imágenes
    R->>S: actualiza el servidor con actualizar.sh
```

- **Una rama por cambio**, y a `main` solo llega lo que aprueba el responsable. Cada función nueva lleva sus pruebas y,
  si cambia lo que ve el usuario, su guía.
- **Cada cambio de los datos, con su migración**, que convierte sin perder nada lo que ya tiene una instalación en
  marcha. El pipeline falla si falta una (`makemigrations --check`).
- **Los cambios grandes, con una revisión aparte**: otras sesiones del asistente, que no han escrito ese código, lo
  revisan buscando fallos, y lo que encuentran se arregla antes de unirlo.
- **Nunca datos reales**: ni en el código, ni en las pruebas, ni en los ejemplos, ni en los issues. Las pruebas usan
  redes, MACs y personas inventadas, y una prueba vigila que nada del repositorio hable de otros proyectos ni de
  documentos de trabajo.

## El asistente de IA

El código, las pruebas, los scripts y esta documentación se escriben con **Claude Code**, el asistente de
programación con IA de Anthropic. Trabaja en un entorno aislado, conectado al repositorio: escribe, lanza las pruebas y
propone. Quien decide es una persona: qué se hace, en qué orden, qué llega a `main` y cuándo se instala.

```mermaid
flowchart LR
    subgraph persona["Decide el responsable"]
        que["Qué se hace<br/>y en qué orden"]
        une["Qué llega a main"]
        instala["Cuándo se instala"]
    end
    subgraph asistente["Hace el asistente"]
        codigo["El código, las pruebas,<br/>los scripts y la guía"]
        prueba["Pasa las pruebas<br/>y explica el resultado"]
    end
    subgraph controles["Lo comprueba siempre"]
        bateria["Unas 3.600 pruebas"]
        examenes["15 exámenes<br/>de seguridad"]
        huella["El servidor solo arranca<br/>imágenes con su huella"]
    end
    que --> codigo --> prueba --> une
    une --> bateria --> examenes --> huella --> instala

    classDef p fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef a fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef c fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class que,une,instala p
    class codigo,prueba a
    class bateria,examenes,huella c
```

| Lo que podría salir mal | Cómo se cubre |
|---|---|
| Que el código no haga lo que se pidió | Las pruebas, la guía (que una prueba compara con el código) y la revisión de los cambios grandes; y la persona lo ve funcionando antes de darlo por bueno |
| Que meta un fallo de seguridad | Los mismos 15 exámenes que a cualquier código, las pruebas de seguridad y de permisos, y la lista revisada de puertas traseras |
| Que añada una librería peligrosa | Cada librería nueva entra con su versión y su huella en `requirements.txt`, a la vista en el cambio, y pasa por pip-audit, osv-scanner y guarddog |
| No saber qué hizo el asistente | Todo queda en git: cada commit lleva la marca «Co-Authored-By: Claude» (los de `main`, todos) y su explicación |
| Depender del asistente para mantenerlo | Es código Django corriente, en español, comentado y con sus pruebas: se lee y se cambia sin el asistente |

El asistente que escribe el código no entra en el servidor. Las actualizaciones las hace el responsable con la guía,
también cuando lo ayuda una sesión del asistente en su propio PC, siempre con su permiso.

## Cómo se mantiene al día

- **Todo en su última versión**: Python 3.15, Django 6.1, PostgreSQL 19 y nginx en su rama principal.
- **Dependabot**, una vez al mes, propone las versiones nuevas de las librerías de Python, de las imágenes base, de las
  acciones del pipeline y de las librerías del navegador. Se pueden probar juntas en el PC y subir con un solo cambio.
- **El examen de cada mes** vuelve a pasar Trivy a las imágenes publicadas con los fallos conocidos ese día; si sale
  algo crítico o alto con arreglo, GitHub avisa y se rehacen.
- **La documentación, con el código**: la guía de uso tiene sus propias pruebas, que fallan si deja de decir lo que
  hace el código; de esta documentación técnica se comprueban sus enlaces y sus textos.
