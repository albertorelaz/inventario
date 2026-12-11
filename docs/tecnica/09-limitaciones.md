# Limitaciones y próximos pasos

**Lo que el inventario no hace, lo deja fuera a propósito. Lo que todavía le falta está apuntado, con su riesgo y su
orden.** En pocas palabras:

- **No configura ni vigila la red**: la lee y avisa dentro de la propia aplicación. Configurar equipos, monitorizar,
  repartir IPs o llevar tickets es cosa de otras herramientas.
- **Tiene límites conocidos**: el escáner solo recorre IPv4 y la tabla global (sin VRF), lo que sabe de cada equipo
  depende de lo que ese equipo publica y todo vive en un solo servidor.
- **El riesgo que más pesa hoy es que el bastionado está sin aplicar.** Detrás van que la aplicación entra en la base
  como superusuario y que las copias solo salen del servidor si alguien se las lleva.
- **Lo siguiente**: llevar al servidor lo que ya está hecho (entrar con el dominio, los filtros con varias opciones,
  crear al vuelo desde los formularios, la configuración de Nagios y el alta y la baja automáticas del software) y
  aplicar el bastionado; en el código, las imágenes Alpine.

## De un vistazo

```mermaid
flowchart LR
    raiz(["Lo que no hace<br/>y lo que falta"])
    raiz --> aproposito["No lo hace,<br/>a propósito"]
    raiz --> limites["Límites<br/>de hoy"]
    raiz --> riesgos["Riesgos<br/>conocidos"]
    raiz --> siguiente["Lo<br/>siguiente"]
    aproposito --> a1["Configurar equipos"]
    aproposito --> a2["Monitorizar y<br/>mandar alertas"]
    aproposito --> a3["DHCP, DNS<br/>y tickets"]
    limites --> l1["Solo IPv4 y<br/>la tabla global"]
    limites --> l2["Ve lo que publican<br/>los equipos"]
    limites --> l3["Un solo servidor,<br/>sin doble factor"]
    riesgos --> r1["El bastionado,<br/>sin aplicar"]
    riesgos --> r2["La base, con<br/>superusuario"]
    riesgos --> r3["Las copias salen<br/>del servidor a mano"]
    siguiente --> s1["Llevar al servidor dominio,<br/>filtros y crear al vuelo"]
    siguiente --> s2["Aplicar el<br/>bastionado"]
    siguiente --> s3["Imágenes<br/>Alpine"]

    classDef raiz fill:#F1F3F4,stroke:#5F6368,color:#202124
    classDef fuera fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef limite fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef riesgo fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    classDef luego fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    class raiz raiz
    class aproposito,a1,a2,a3 fuera
    class limites,l1,l2,l3 limite
    class riesgos,r1,r2,r3 riesgo
    class siguiente,s1,s2,s3 luego
```

## Lo que no hace, a propósito

El inventario guarda qué hay, de quién es y dónde está, y lo comprueba contra la red. Lo que está al otro lado de esa
línea lo hacen mejor otras herramientas, y meterlo aquí haría la aplicación más grande, más difícil de revisar y, en
el caso de configurar equipos, peligrosa.

```mermaid
flowchart LR
    subgraph dentro["Lo que hace el inventario"]
        direction TB
        lee["Lee la red: escáner,<br/>SNMP y la API de<br/>los cortafuegos"]
        guarda["Guarda qué hay,<br/>de quién es y<br/>dónde está"]
        avisa["Avisa dentro de<br/>la aplicación"]
        lee --> guarda --> avisa
    end
    subgraph fuera["Lo que deja a otras herramientas"]
        direction LR
        conf["Configurar switches,<br/>routers y cortafuegos"]
        moni["Monitorizar: gráficas,<br/>alertas por correo"]
        dhcp["Repartir IPs:<br/>DHCP y DNS"]
        tickets["Tickets y<br/>gestión de cambios"]
        sw["Instalar software<br/>en los equipos"]
    end
    dentro ~~~ fuera

    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef externo fill:#F1F3F4,stroke:#5F6368,color:#202124
    class lee,guarda,avisa app
    class conf,moni,dhcp,tickets,sw externo
```

| No hace | Por qué | Si hiciera falta |
|---|---|---|
| **Configurar equipos** | Solo lee: lo que no escribe no puede romper la red, y la credencial de cada equipo puede ser de solo lectura. Una prueba automática falla si aparece en el código una orden SNMP de escritura | Las herramientas del fabricante o de automatización. El inventario puede darles la lista de equipos, en Excel |
| **Monitorizar** | Medir cada minuto, guardar gráficas y avisar a cualquier hora es otro problema, con otra forma de guardar los datos. El inventario mira cada 5 minutos (el escáner) o cada hora (la lectura SNMP), y lo que le interesa es qué hay y qué cambia | Nagios (o Naemon), con la configuración que saca el inventario en Ajustes → Nagios: sus equipos, puertos, webs, certificados y SNMP, con sus grupos y sus padres ([Exportar a Nagios](../guia/nagios.md)) |
| **Mandar correos o mensajes** | No tiene servidor de correo configurado ni manda nada: sus avisos se miran en Inicio y en cada lista. Una contraseña olvidada la cambia un superusuario; las del dominio, el dominio | Se podría añadir un resumen de los avisos por correo: necesita un servidor de correo y abrirle el paso desde el servidor |
| **Repartir IPs** | No es un servidor DHCP ni DNS: refleja lo que hacen ellos y avisa de los conflictos | — |
| **Tickets o cambios** | Guarda el estado y su historia (quién cambió qué y cuándo), no el flujo de trabajo | Una herramienta de tickets, que puede enlazar la ficha del inventario |
| **Instalar software** | Apunta lo que tiene cada equipo; no entra en ellos | — |
| **Salir a internet** | Todo lo que usa (librerías, iconos, fuentes) va dentro de su imagen | — |

## Los límites de hoy

Lo que el inventario sabe de la red depende de dos cosas: hasta dónde llega el escáner desde el servidor y qué
publican los equipos que se leen por SNMP o por API.

```mermaid
flowchart LR
    servidor["Servidor del<br/>inventario"]
    subgraph recorre["Lo recorre el escáner"]
        mismo["Segmentos IPv4 en el<br/>mismo cable que el<br/>servidor: barrido ARP,<br/>con su MAC"]
        otros["Segmentos IPv4 detrás de<br/>un router: ping y puertos,<br/>sin la MAC"]
    end
    subgraph norecorre["Se apunta, pero no se recorre"]
        v6["Segmentos e IPs<br/>de IPv6"]
        vrf["Segmentos de<br/>un VRF"]
    end
    subgraph equipos["Lo que dicen los equipos, si lo publican"]
        arp["La MAC de cada IP de<br/>otras redes: la tabla ARP<br/>del router o del cortafuegos"]
        boca["En qué puerto está cada<br/>equipo: la tabla de MACs<br/>del switch"]
        cables["Los cables entre equipos<br/>de red: sus vecinos<br/>LLDP o CDP"]
    end
    servidor -->|"cada 5 minutos"| recorre
    servidor -.->|"no"| norecorre
    servidor -->|"SNMP o API,<br/>cada hora"| equipos
    arp -.->|"completa"| otros

    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef medio fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef no fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    classDef externo fill:#F1F3F4,stroke:#5F6368,color:#202124
    class servidor externo
    class mismo app
    class otros,arp,boca,cables medio
    class v6,vrf no
```

| Límite | Qué supone | Mientras tanto |
|---|---|---|
| **Solo IPv4** | Los segmentos y las IPs de IPv6 se pueden apuntar a mano, pero ni el escáner ni el escaneo de puertos los recorren, y los vecinos IPv6 de los equipos no se leen | Lo de IPv6 se mantiene a mano o importando |
| **Solo la tabla global** | Un segmento de un VRF se puede marcar «Escanear», pero no se recorre: desde el servidor, una IP de un VRF no se distingue de la misma IP en la tabla global | Sus pestañas lo dicen («El escáner solo ve la tabla global») y sus datos se mantienen a mano o importando |
| **Ve lo que publican los equipos** | Detrás de un router, el escáner sabe si una IP responde, pero su MAC solo llega si se lee la tabla ARP de ese router. En qué puerto del switch está cada equipo lo da la tabla de MACs del switch. Un cable entre dos equipos de red sale si uno lo anuncia por LLDP o CDP y el otro lo da por SNMP. Un PC normalmente no anuncia ninguno de los dos | Configurar SNMP de solo lectura en routers, cortafuegos y switches, y LLDP en los equipos de red ([la guía](../guia/snmp.md)). Lo que no se lee se puede importar |
| **API solo de un tipo de cortafuegos** | Hoy solo se lee por API un tipo de cortafuegos (PAN-OS). Los demás se leen por SNMP, con lo que publiquen | Si un cortafuegos no da por SNMP lo que hace falta, se puede añadir un lector de su API, como el de PAN-OS |
| **Un solo servidor** | Si el servidor se para, no hay inventario hasta que vuelve. Si se pierde, se restaura la última copia: la diaria es a las 02:30, así que se pueden perder los cambios del día | Copia diaria y antes de cada actualización; la guía de restauración, con una prueba recomendada cada tres meses ([Operación](07-operacion.md)) |
| **Sin doble factor** | Para entrar basta el usuario y la contraseña (de 10 caracteres o más, con bloqueo por intentos) | Está en [lo que falta de seguridad](06-seguridad.md#lo-que-falta) |
| **Sin API para otras herramientas** | Otra aplicación no puede leer ni escribir en el inventario directamente | Se exporta a Excel y se importa desde Excel |
| **Importar desde la página: 20 MB y 50.000 filas** | Un fichero más grande no se sube por la web. Las 50.000 filas se pueden cambiar en el `.env` | Lo más grande se importa con una orden en el servidor (`importa_global`, hasta 50 MB y sin tope de filas) |
| **SonarQube Cloud gratuito: hasta 50.000 líneas** | Su plan gratuito analiza como mucho 50.000 líneas de código entre todos los proyectos privados de la organización. Si se pasan, rechaza el análisis («Number of lines exceeded») y su web se queda con el último que hizo | Sonar mira solo la aplicación (lo de `docker/` lo revisan los exámenes de seguridad), y en la organización no se dejan proyectos que ya no se usan: también cuentan. Si la aplicación llega al tope, hace falta un plan de pago |
| **Solo en español** | Las pantallas, los mensajes y la documentación | — |

## Los riesgos conocidos

Lo que podría salir mal, agrupado por cómo está cada riesgo hoy: abierto (lo cierra un paso que está por dar),
reducido (hay medidas en marcha) o aceptado (con su motivo).

```mermaid
flowchart LR
    riesgos(["Riesgos<br/>conocidos"])
    riesgos --> abierto["Abiertos: los cierra<br/>un paso pendiente"]
    riesgos --> reducido["Reducidos: con<br/>medidas en marcha"]
    riesgos --> aceptado["Aceptados,<br/>con su motivo"]
    abierto --> ab1["El bastionado,<br/>sin aplicar"]
    abierto --> ab2["La aplicación entra en<br/>la base como superusuario"]
    abierto --> ab3["Las copias salen del<br/>servidor solo a mano"]
    reducido --> re1["Se estropea el<br/>servidor o su disco"]
    reducido --> re2["Se pierde la clave de<br/>las copias o su contraseña"]
    reducido --> re3["Un fallo grave en una<br/>librería o una imagen"]
    reducido --> re4["Datos incompletos: lo que<br/>los equipos no publican"]
    reducido --> re5["Depende de<br/>una persona"]
    aceptado --> ac1["Bloquear una cuenta<br/>15 minutos a propósito"]
    aceptado --> ac2["GitHub caído: se paran<br/>las actualizaciones"]

    classDef raiz fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef mal fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    classDef medio fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef externo fill:#F1F3F4,stroke:#5F6368,color:#202124
    class riesgos raiz
    class abierto,ab1,ab2,ab3 mal
    class reducido,re1,re2,re3,re4,re5 medio
    class aceptado,ac1,ac2 externo
```

| Riesgo | Qué pasaría | Qué lo reduce hoy | Qué falta |
|---|---|---|---|
| **El bastionado, sin aplicar** | Un ataque desde la red interna encontraría menos barreras: faltan las reglas preparadas para el cortafuegos perimetral y el cortafuegos del propio servidor, los contenedores podrían salir a internet si la red lo deja y el proxy llega a la base | Contenedores de solo lectura, sin poder ganar privilegios y casi todos sin root; HTTPS; bloqueo por intentos; la base no se publica fuera del servidor | Aplicarlo con quien administra el servidor y el cortafuegos perimetral ([Bastionado](../bastionado.md)) |
| **La aplicación entra en la base como superusuario** | Un fallo que dejara a alguien hacer consultas a su antojo podría hacer cualquier cosa en la base | Ninguna consulta se arma con lo que escribe alguien: van por el ORM de Django, con parámetros. Cada conexión queda en el registro de la base | Una cuenta de la base sin superusuario, probando entera la instalación, la actualización, las copias y la restauración |
| **Las copias salen del servidor solo a mano** | Si se pierde el disco del servidor, se pierden con él las copias que nadie se haya llevado | La revisión mensual de que alguien se las lleva ([Operación](07-operacion.md#lo-que-se-hace-a-mano)) | Con el bastionado, si hay un servidor de copias, este las recoge solo cada día |
| **Se estropea el servidor o su disco** | El inventario se para hasta restaurarlo, y se pierden los cambios desde la última copia | Copias diarias cifradas, la guía para restaurar y la recomendación de probarla cada tres meses | Una prueba de restauración hecha y apuntada |
| **Se pierde la clave de las copias o su contraseña** | Ninguna copia se podría abrir | La guía pide guardar la clave privada y su contraseña fuera del servidor nada más crearlas | Comprobar que de verdad están guardadas fuera. Y, como pide el bastionado, que la clave privada ni siquiera quede en el servidor: hoy queda en el llavero de root, protegida por su contraseña |
| **Un fallo grave en una librería o una imagen** | Un fallo publicado que afectara a lo que usa la aplicación | Todo fijado por su huella; exámenes en cada publicación y un examen mensual de las imágenes publicadas; Dependabot propone cada mes lo nuevo | Comprobar la firma de las imágenes al instalarlas, además de su huella ([Seguridad](06-seguridad.md#lo-que-falta)) |
| **Datos incompletos** | Equipos o cables que no salen porque nadie los publica, o IPs sin MAC | Equipos descubiertos, conflictos de IP y avisos en Inicio; lo que no se lee se puede importar | Configurar SNMP y LLDP en los equipos de red que falten: es trabajo de red, no de la aplicación |
| **Depende de una persona** | Si el responsable falta, nadie sabe actualizar ni restaurar | Código en español, con sus pruebas, esta documentación y la guía de uso; las actualizaciones, con un solo script ([Desarrollo y calidad](08-desarrollo.md)) | Que una segunda persona haga al menos una actualización y una restauración de prueba |
| **Bloquear una cuenta 15 minutos a propósito** | Quien pruebe 20 contraseñas falsas contra una cuenta la bloquea 15 minutos, también para su dueño, y si insiste, sigue bloqueada. No hay orden para desbloquearla antes | El proxy deja 10 intentos por minuto y por IP, y cada intento queda en el registro de entradas, con su IP | Aceptado: es el precio de frenar a quien prueba contraseñas |
| **GitHub caído o la cuenta perdida** | No se podría publicar nada nuevo | El servidor sigue funcionando con las imágenes que tiene; nada de lo que hace a diario depende de GitHub | Aceptado. Conviene tener una copia del repositorio fuera de GitHub |

Los riesgos del uso de un asistente de IA para escribir el código, y cómo se cubren, están en
[Desarrollo y calidad](08-desarrollo.md#el-asistente-de-ia).

## El orden de lo siguiente

Van en dos carriles que avanzan a la vez: lo que se hace en el servidor, con quien lo administra, y lo que se hace en
el código, que llega al servidor con una actualización.

```mermaid
flowchart LR
    subgraph listo["Hecho, falta llevarlo al servidor"]
        direction LR
        h1["Entrar con las cuentas<br/>del dominio"]
        h2["Filtros de las listas<br/>con varias opciones"]
        h3["Crear al vuelo desde<br/>cualquier formulario"]
        h4["Exportar la configuración<br/>de Nagios"]
        h5["Alta y baja automáticas<br/>del software instalado"]
    end
    subgraph servidor["En el servidor"]
        direction TB
        v1["1 · Actualizar: dominio, filtros,<br/>crear al vuelo, Nagios y software"]
        v2["2 · Aplicar el<br/>bastionado"]
        v1 --> v2
    end
    subgraph codigo["En el código"]
        direction LR
        c1["Imágenes Alpine: menos<br/>programas, menos fallos"]
    end
    subgraph despues["Después: seguridad"]
        direction LR
        d1["Cuenta de la base<br/>sin superusuario"]
        d2["Doble factor"]
        d3["Firma de las imágenes<br/>al instalarlas"]
        d4["Cifrar del proxy<br/>a la aplicación"]
    end
    listo --> servidor
    listo --> codigo
    servidor --> despues
    codigo --> despues

    classDef ok fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef borde fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef luego fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class h1,h2,h3,h4,h5 ok
    class v1,v2 borde
    class c1 luego
    class d1,d2,d3,d4 datos
```

| Paso | Qué aporta | Qué necesita | Quién |
|---|---|---|---|
| **Llevar al servidor lo que ya está hecho** | Entrar con la cuenta del dominio, con solo lectura salvo que la administración dé más; filtrar las listas por varias opciones a la vez; crear lo que falta (una ubicación, una persona) en una ventana, sin salir del formulario; sacar de Ajustes la configuración de Nagios; y que la lectura SNMP dé de alta el software que ve en los servidores y quite el que deja de verse | Unirlo a la rama principal, que el pipeline publique las imágenes y una actualización con el script de siempre | El responsable |
| **Aplicar el bastionado** | Las capas 1 y 2 de la seguridad, topes de memoria, dos redes de contenedores, la base sin root y, si hay un servidor de copias, que las recoja cada día | Una ventana con quien administra el servidor y, para el perimetral, con quien administra el cortafuegos. Todo está escrito y probado, con su guía, y el cortafuegos del servidor se deshace solo si un cambio corta la conexión | El responsable, con ellos |
| **Imágenes Alpine** | Imágenes más pequeñas: en la prueba que se hizo, el examen de sus programas del sistema no encontró ningún fallo, frente a los que traen hoy los de Debian | Cambiar las imágenes. La base se queda en su volumen: al cambiar, se rehacen y se comprueban sus índices de textos, porque Alpine pasa a minúsculas de otra forma unos pocos caracteres raros (los del español, igual) | El responsable, con el asistente |
| **Cuenta de la base sin superusuario** | Que un fallo en la aplicación no pueda hacer cualquier cosa en la base | Tocar la instalación, la actualización, las copias y la restauración, y probarlo todo | El responsable, con el asistente |
| **Doble factor** | Que una contraseña robada no baste para entrar, en la aplicación y en el servidor | Para el servidor, llaves físicas; para la aplicación, desarrollo | Por decidir |
| **Firma de las imágenes** | Comprobar al instalar quién publicó cada imagen, además de su huella | Que el pipeline publique la atestación firmada, que hoy solo publica si el repositorio es público | Por decidir |
| **Cifrar del proxy a la aplicación** | Que ni el contenedor del escáner, que ve la red del servidor, pudiera ver ese tráfico | Certificados entre contenedores | El responsable, con el asistente |

Y dos más, pequeñas: repasar con el responsable los hallazgos que SonarQube Cloud enseña en su web, y darle al
contenedor del escáner su propia cuenta de la base, con solo lo que necesita
([Seguridad](06-seguridad.md#lo-que-falta)).

## Cómo se mantiene esta lista

Cada cambio que cierra un punto lo quita de aquí, y cada límite o riesgo nuevo que aparezca se añade con su motivo.
Lo de seguridad sale de [lo que falta](06-seguridad.md#lo-que-falta) en Seguridad y, con el detalle técnico, de lo
[pendiente](../bastionado.md#pendiente) del bastionado.
