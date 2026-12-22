# Diagramas UML

El inventario en diagramas UML: quién hace qué (casos de uso), cómo se guardan los datos (clases), quién le pide qué a
quién paso a paso (secuencia), qué hace cambiar de estado a lo que lo tiene (estados), dos recorridos de principio a
fin (actividad) y cómo está montado (arquitectura). Completan la [documentación técnica](../tecnica/README.md), que
cuenta lo mismo con texto y esquemas Mermaid: aquí está el detalle, en UML.

Reflejan `main` en el commit `7025927e` (9 de diciembre de 2026), salvo los que tocan el software instalado (clases
04, 05 y 08, secuencia 06 y casos de uso 03), puestos al día el 11 de diciembre de 2026 con el alta y la baja
automáticas del software; la arquitectura 01 y la secuencia 02, el 13 de diciembre de 2026, con el cifrado del
proxy a la web; y la arquitectura 01 y 02, el 22 de diciembre de 2026, con la redirección a https (al puerto HTTPS
publicado) y la limpieza diaria, que solo lanza `tareas`. Todo lo que dibujan (mensajes, estados, condiciones,
componentes, puertos, horarios y nombres) sale del código, de los compose, de los scripts o de la documentación
técnica de ese commit (o, en los puestos al día, del de ese día). Si después cambia el código, el diagrama no se pone
al día solo: hay que repasarlo y volver a sacar su SVG.

Cada diagrama es un `.puml` (el texto de PlantUML: lo que se cambia) y, al lado y con el mismo nombre, su `.svg` (el
dibujo, que GitHub enseña al abrirlo). Los largos van en dos páginas: la segunda es el `_001.svg`.

## Qué hay en cada carpeta

| Carpeta | Qué hay |
|---|---|
| [casos-de-uso](casos-de-uso/) | Quién hace qué: los grupos de permisos, el reloj (lo que va solo) y lo de fuera |
| [clases](clases/) | El modelo de datos por áreas: las tablas, sus campos y cómo se enlazan |
| [secuencia](secuencia/) | Un caso concreto paso a paso (entrar, importar, una pasada del escáner...): quién le pide qué a quién |
| [estados](estados/) | Los estados de una IP, una máquina, un equipo descubierto, un puerto abierto, una importación y lo que caduca |
| [actividad](actividad/) | Dos recorridos de principio a fin: del código al servidor, y una persona que se va |
| [arquitectura](arquitectura/) | Los contenedores, el servidor y sus puertos, de dónde llegan las imágenes y las copias de la base |
| [estilo.iuml](estilo.iuml) | El aspecto común (fondo blanco, letra y colores): lo incluyen todos |

## Índice

### Casos de uso

| Diagrama | Qué enseña |
|---|---|
| [Visión general](casos-de-uso/01-vision-general.svg) | Los tres grupos (Solo lectura, Uso diario y Administración), el reloj y lo de fuera, con lo principal de cada uno |
| [El inventario del día a día](casos-de-uso/02-inventario-del-dia-a-dia.svg) | Máquinas, periféricos, personas, aplicaciones, licencias, certificados, préstamos y líneas móviles: qué consulta Solo lectura y qué cambia Uso diario |
| [La red, el escáner y el descubrimiento](casos-de-uso/03-red-escaner-y-descubrimiento.svg) | Segmentos e IPs, avisos, equipos descubiertos, conexiones y perfiles de acceso, y lo que hacen solos el escáner, la escucha de ARP y las lecturas de los equipos de red y del software de los servidores |
| [Importar y exportar](casos-de-uso/04-importar-y-exportar.svg) | Descargar listas, plantillas y el Excel de todo el inventario; subir, revisar e importar un Excel o un CSV; «Fusionar» y «Sobrescribir» |
| [Cuentas, ajustes y mantenimiento](casos-de-uso/05-administracion-y-cuentas.svg) | Entrar (con la cuenta local o la del dominio, y el bloqueo), la primera cuenta, los ajustes, las cuentas, los registros, la comprobación de datos y la limpieza diaria |

### Clases

| Diagrama | Qué enseña |
|---|---|
| [El mapa del modelo](clases/01-mapa-del-modelo.svg) | Lo principal de cada área y cómo se enlaza, sin campos: la máquina en el centro |
| [Las máquinas](clases/02-maquinas.svg) | La máquina con sus campos y sus catálogos (categoría, modelo, fabricante, sistema operativo y clúster), sus MACs y sus accesos |
| [La red](clases/03-red.svg) | VRF, segmentos, rangos, IPs y puertos abiertos, y cómo ve el escáner cada segmento |
| [Conexiones, escáner y descubrimiento](clases/04-conexiones-escaner-y-descubrimiento.svg) | Puertos de red, MACs vistas y enlaces; equipos descubiertos y perfiles de acceso; lecturas SNMP, avisos, avistamientos y conflictos de IP |
| [Aplicaciones y software](clases/05-aplicaciones-y-software.svg) | Las aplicaciones, dónde están desplegadas y de cuáles dependen; el software y dónde está instalado |
| [Personas, lugares y préstamos](clases/06-personas-lugares-y-prestamos.svg) | Las personas y sus grupos, su cuenta, las sedes y las ubicaciones, y los préstamos |
| [Lo común y el historial](clases/07-lo-comun-y-el-historial.svg) | Lo común a todas las tablas (los campos de `Base`, las etiquetas, las notas, los campos personalizados y los proveedores) y el historial de cambios |
| [Ajustes, cuentas e importación](clases/08-ajustes-cuentas-e-importacion.svg) | Los ajustes, el dominio, las cuentas y sus grupos de permisos, el registro de entradas, y las importaciones con sus tareas |
| [Periféricos y líneas móviles](clases/09-perifericos-y-lineas-moviles.svg) | Los tipos de periférico, los periféricos y las líneas móviles: dónde están, de quién son y a qué van |
| [Licencias y certificados](clases/10-licencias-y-certificados.svg) | Las licencias y a quién o a qué se asignan, y los certificados, con sus reglas |

### Secuencia

| Diagrama | Qué enseña |
|---|---|
| [Entrar](secuencia/01-entrar.svg) | Primero la cuenta local, con el bloqueo por intentos fallidos; luego el dominio; y lo que se apunta de cada entrada |
| [Una petición web](secuencia/02-peticion-web.svg) | Del navegador a la base y de vuelta: el proxy, los middlewares en su orden, la vista con sus permisos y el historial |
| [Importar un Excel](secuencia/03-importar-un-excel.svg) · [2 de 2](secuencia/03-importar-un-excel_001.svg) | Subir y revisar (al momento o en la cola de tareas), e importar en una sola transacción con la huella de la revisión |
| [De un equipo descubierto a una máquina](secuencia/04-dar-de-alta-un-descubierto.svg) | Dar de alta, Asociar o Ignorar un equipo descubierto, y lo que queda en el historial |
| [Una pasada del escáner](secuencia/05-pasada-del-escaner.svg) · [2 de 2](secuencia/05-pasada-del-escaner_001.svg) | Las IPs de los segmentos (cada 5 minutos por defecto) y sus puertos (cada 3 horas por defecto) |
| [Una ronda de lectura SNMP](secuencia/06-ronda-de-lectura-snmp.svg) · [2 de 2](secuencia/06-ronda-de-lectura-snmp_001.svg) | Leer los equipos por SNMP o por la API del cortafuegos, siempre en solo lectura, y guardar lo leído |
| [Actualizar el servidor](secuencia/07-actualizar-el-servidor.svg) · [2 de 2](secuencia/07-actualizar-el-servidor_001.svg) | Lo que hace `actualizar.sh`: la copia cifrada, las imágenes comprobadas con su huella, la base al día, el arranque y la copia diaria |

### Estados

| Diagrama | Qué enseña |
|---|---|
| [Una dirección IP](estados/01-direccion-ip.svg) | Asignada, Revisar, Candidata a liberar, Reservada, Rango DHCP y Conflicto de IP: qué cambia el escáner y qué una persona |
| [Una máquina](estados/02-maquina.svg) | Activa, Apagada, Averiada y Retirada: el escáner solo la pasa de Activa a Apagada y de vuelta |
| [Un equipo descubierto](estados/03-equipo-descubierto.svg) | Pendiente, Ignorado, Dado de alta y Asociado, y lo que borra la limpieza diaria |
| [Un puerto abierto](estados/04-puerto-abierto.svg) | Nuevo, Confirmado y Cerrado: el escaneo de puertos y la confirmación de una persona |
| [Una importación y sus tareas](estados/05-tarea-de-importacion.svg) | Los estados de una importación y los de sus tareas en la cola |
| [La caducidad](estados/06-caducidad.svg) | En vigor, Caduca pronto, Caducada y Retirada de una licencia (Caducado y Retirado, si es un certificado): se calcula con la fecha de hoy |

### Actividad

| Diagrama | Qué enseña |
|---|---|
| [Del código al servidor](actividad/01-del-codigo-al-servidor.svg) · [2 de 2](actividad/01-del-codigo-al-servidor_001.svg) | De una rama al servidor (pruebas, pipeline, exámenes de seguridad, publicar y actualizar) y el examen de cada mes de las imágenes publicadas |
| [Una persona que se va](actividad/02-persona-que-se-va.svg) | Lo que enseña la aplicación y lo que recoge o pasa a otra persona quien tiene permiso; aparte, su cuenta |

### Arquitectura

| Diagrama | Qué enseña |
|---|---|
| [Los contenedores](arquitectura/01-componentes.svg) | Cada contenedor con su usuario, sus puertos, sus redes y sus claves, y con qué se conecta fuera |
| [El despliegue](arquitectura/02-despliegue.svg) · [2 de 2](arquitectura/02-despliegue_001.svg) | El servidor, sus puertos y de dónde llegan las imágenes; las copias de la base |

## Cómo se leen

Lo justo de UML para leerlos. Lo demás lo cuentan las notas (las cajas con la esquina doblada) y, en algunos, la
leyenda de abajo; las dos, en naranja claro. Una línea de puntos que une una nota con una caja solo dice de qué habla
la nota.

Los colores son los de los esquemas de la documentación técnica: en las secuencias y las actividades, azul lo que hace
una persona, verde lo que hace la aplicación (o sus scripts y el pipeline), naranja lo que va solo y gris lo de fuera
(y la base de datos); morado, las decisiones y los estados. En las actividades, además, rojo claro donde el camino se
para.

### Clases

- **Cada caja es una tabla** (un modelo de Django): arriba su nombre y debajo sus campos, `campo : tipo`. `a | b | c`
  son los valores que admite. Una tabla de otra área va con su módulo delante (`maquinas.Maquina`) y sin campos, o con
  los justos: los suyos están en el diagrama de su área. Entre « », debajo del nombre, qué es en palabras (persona,
  cuenta, una sola fila...).
- **Multiplicidades**: el número de cada punta dice cuántas de esa punta van con una de la otra. `1`: una, siempre;
  `0..1`: ninguna o una; `0..*`: las que sean. Entre la máquina y el clúster, por ejemplo, el `0..1` junto al clúster
  dice que una máquina está en ninguno o en uno, y el `0..*` junto a la máquina, que un clúster tiene las máquinas que
  sean.
- **Flecha**: la tabla de la que sale tiene el campo que apunta a la otra (casi siempre, una clave ajena); el texto es
  el nombre del campo. **Línea sin flecha**: la relación se ve igual desde los dos lados: muchos a muchos (las
  etiquetas, los grupos de una persona) o uno a uno (la cuenta de una persona). La del historial (`pgh_obj`) apunta a
  su fila sin una restricción en la base: la foto se queda aunque se borre la fila.
- **El mapa del modelo** solo dice qué se enlaza con qué, con unas palabras en cada línea; entre paréntesis, la tabla
  por la que pasa el enlace. Los campos y las multiplicidades están en el diagrama de cada área.
- **Composición frente a asociación**: con un rombo relleno (composición), la parte es del todo y se borra con él (los
  accesos de una máquina, los puertos abiertos de una IP). Con un rombo hueco (agregación, solo en las MACs), la parte
  es del todo pero no se borra con él: si se borra la máquina, su MAC se queda, sin máquina. Una flecha o una línea sin
  rombo (asociación) solo dice que una tabla apunta a la otra.
- **Línea discontinua con flecha: lo calcula la base.** No es un campo: un segmento «contiene» sus IPs y sus rangos,
  pero ninguna IP guarda su segmento; PostgreSQL ve qué IPs y qué rangos caen dentro de su red.
- **Flecha con un triángulo hueco en la punta (herencia)**: la tabla de la que sale hereda los campos de aquella a la
  que apunta (en lo común, los de `Base`).

### Casos de uso

- **Monigote (actor)**: quien usa el inventario (un grupo de permisos o una persona, como quien administra el
  servidor), el reloj (lo que va solo) o un sistema de fuera (el directorio del dominio, los equipos de la red).
- **Óvalo**: un caso de uso, algo que se hace con el inventario. El rectángulo «Inventario» es la aplicación y los
  recuadros de dentro, sus áreas. Una línea de un actor a un óvalo dice que ese actor lo hace; de un óvalo a un sistema
  de fuera, que el caso habla con él.
- **Flecha con un triángulo hueco**: entre actores, el actor del que sale puede todo lo que puede aquel al que apunta, y
  más (Uso diario, todo lo de Solo lectura; Administración, todo lo de Uso diario). Entre casos de uso, el del que sale
  es una forma del otro (Dar de alta es una forma de revisar un equipo descubierto).
- **Discontinua «include»**: el caso del que sale lleva siempre el otro (dar de alta una máquina incluye apuntar sus
  MACs e IPs). **Discontinua «extend»**: el caso del que sale se puede hacer, además, desde aquel al que apunta (ver
  «Si se para» desde la ficha de una máquina).

### Secuencia

- Arriba, **los participantes**: el monigote es una persona; las cajas, piezas de la aplicación o de fuera; los
  cilindros, la base de datos y sus tablas de historial. Un recuadro con título alrededor de varias cajas: van en el
  mismo contenedor.
- **El tiempo va hacia abajo.** Flecha continua: una petición o una llamada; discontinua: la respuesta. Una flecha que
  vuelve a su misma columna: lo hace esa pieza sola. Los números dan el orden y siguen en la segunda página.
- **Los marcos**: `alt`, solo una de sus ramas, la de la condición que se cumple (cada condición, entre corchetes; las
  ramas, separadas por una línea de puntos); `opt`, solo si se cumple la condición; `loop`, se repite; `par`, a la vez;
  `group`, lo que va junto (por ejemplo, una transacción). Las barras con un título separan las fases.

### Estados

- **Cada caja redondeada es un estado**: un valor del campo que dice el título (por ejemplo, `DireccionIP.estado`). En
  la caducidad no se guarda: se calcula.
- **El punto negro** es el alta; **la diana** (un círculo con un punto dentro), que se borra.
- **Cada flecha es un cambio de estado**, y su texto dice qué lo provoca; entre corchetes, la condición. El rombo es una
  decisión (en la caducidad, cuánto falta).
- **Un recuadro con estados dentro**: una flecha que sale del recuadro vale para cualquiera de ellos. La H (historia):
  vuelve al estado en que estaba.
- **Continua y discontinua**: cuando un diagrama usa las dos, la continua es lo que hace la aplicación sola (en la
  caducidad, el paso de los días) y la discontinua, lo que hace una persona o una importación (en la caducidad, también
  el escáner con los certificados). La leyenda de cada uno dice lo justo de ese diagrama.

### Actividad

- **Las columnas** dicen quién lo hace (el PC de desarrollo, GitHub y el servidor; o Uso diario, la aplicación y la
  administración).
- **El punto negro** es el principio y **la diana**, el final. Cada caja es un paso; el rombo, una decisión, con la
  respuesta en cada salida. En un bucle, el rombo de abajo vuelve arriba mientras la respuesta sea la de la flecha de
  vuelta.

### Arquitectura

- **Caja en 3D (nodo)**: un equipo (el servidor, el puesto de administración) o Docker. **Caja con dos rectángulos
  pequeños a la izquierda (componente)**: una pieza que funciona, casi siempre un contenedor, con su nombre en negrita
  y, cuando cabe, el usuario con el que corre (101, 10001, postgres o root). **Nube**: lo de fuera (GitHub, SonarQube
  Cloud, la red de la organización). **Recuadro con pestaña**: lo que va junto (una red de Docker, una carpeta).
  **Cilindro**: un registro de imágenes o un volumen. **Caja con una hoja en la esquina**: un fichero o un script.
  **Carpeta**: una carpeta del servidor. **Círculo**: un puerto publicado.
- **Flecha**: quién se conecta a quién, con el puerto o el protocolo. **Línea de puntos**: lo opcional o lo que va a
  mano (en las copias, lo que pone el bastionado).

## Cómo se regeneran

Con PlantUML 1.2020.02 y Graphviz instalado, desde la raíz del repositorio:

```bash
plantuml -tsvg -nometadata docs/diagramas/*/*.puml
```

Cada `.puml` da su `.svg` al lado (y el `_001.svg`, si tiene segunda página). `-nometadata` deja el SVG sin el texto
del `.puml` dentro y sin los datos del equipo que lo saca (las versiones de Java y del sistema). Con otra versión de
PlantUML las cajas pueden salir en otro sitio, así que se regeneran todos con la misma.

Para mirar uno mientras se cambia, mejor en PNG y fuera del repositorio (por ejemplo,
`plantuml -tpng -nometadata -o /tmp/diagramas docs/diagramas/clases/02-maquinas.puml`). Al repositorio van solo los
`.puml`, `estilo.iuml`, este README y los `.svg`: las pruebas no dejan ningún PNG fuera de las capturas de la guía.

Al cambiar uno:

- Se copia el estilo de los demás: `!include ../estilo.iuml` al principio, un título claro, español sencillo y notas
  cortas. Solo se dibuja lo que está en el código.
- Un campo con paréntesis (`nombre : texto (único entre las no retiradas)`) lleva `{field}` delante; si no, PlantUML
  lo pone como un método.
- `A <-- B` deja A encima de B: el orden del texto manda. Con `left to right direction`, las flechas cortas (`.>`) van
  en vertical y las largas (`..>`) en horizontal, al revés que sin ella.
- Si pasa de unos 1800 px de ancho o se hace tan largo que no se lee, mejor partirlo en dos, como las aplicaciones y
  las licencias (clases 05 y 10) o las páginas «1 de 2» y «2 de 2».
- Como en todo el repositorio, sin datos de ninguna organización: las IPs y las MACs de ejemplo son las reservadas para
  documentación (192.0.2.0/24, 198.51.100.0/24 y 203.0.113.0/24; 00:00:5e:00:53:xx), y ninguna clave.
