# Limitaciones y próximos pasos

**Lo que el inventario no hace, lo deja fuera a propósito. Lo que todavía le falta está apuntado, con su riesgo y su
orden.** En pocas palabras:

- **No configura ni vigila la red**: la lee y avisa dentro de la propia aplicación. Configurar equipos, monitorizar,
  repartir IPs o llevar tickets es cosa de otras herramientas.
- **Tiene límites conocidos**: el escáner solo recorre IPv4 y la tabla global (sin VRF), lo que sabe de cada equipo
  depende de lo que ese equipo publica y todo vive en un solo servidor (las sondas solo leen la red de los segmentos
  lejanos y se lo mandan).
- **El riesgo que más pesa hoy es que el bastionado está sin aplicar.** Detrás va que las copias solo salen del
  servidor si alguien se las lleva.
- **Lo siguiente**: llevar al servidor lo que ya está hecho (la cuenta propia del escáner y el historial solo para
  añadir) y aplicar el bastionado.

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
    limites --> l3["Un solo servidor;<br/>SSH sin llave física"]
    riesgos --> r1["El bastionado,<br/>sin aplicar"]
    riesgos --> r3["Las copias salen<br/>del servidor a mano"]
    siguiente --> s1["Llevar al servidor<br/>lo que ya está hecho"]
    siguiente --> s2["Aplicar el<br/>bastionado"]

    classDef raiz fill:#F1F3F4,stroke:#5F6368,color:#202124
    classDef fuera fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef limite fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef riesgo fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    classDef luego fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    class raiz raiz
    class aproposito,a1,a2,a3 fuera
    class limites,l1,l2,l3 limite
    class riesgos,r1,r3 riesgo
    class siguiente,s1,s2 luego
```

## Lo que no hace, a propósito

El inventario guarda qué hay, de quién es y dónde está, y lo comprueba contra la red. Lo que está al otro lado de esa
línea lo hacen mejor otras herramientas, y meterlo aquí haría la aplicación más grande, más difícil de revisar y, en
el caso de configurar equipos, peligrosa.

```mermaid
flowchart LR
    subgraph dentro["Lo que hace el inventario"]
        direction TB
        lee["Lee la red: escáner,<br/>SNMP y la API de los<br/>cortafuegos y los<br/>hipervisores"]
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
| **Buscar vulnerabilidades** | Dice qué hay en cada puerto y avisa de lo que cualquiera puede usar sin contraseña, pero no prueba contraseñas (ni las de fábrica), no busca fallos por versión ni los aprovecha: sería una herramienta de ataque dentro de la red, con la posición del escáner | Un escáner de vulnerabilidades, lanzado por quien tiene permiso. Los servicios expuestos y las versiones se exportan desde Servicios expuestos y Puertos abiertos |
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
| **Las webs de un servidor, solo por los nombres que se conocen** | Un servidor con varias webs en la misma IP enseña cada una solo a quien la pide por su nombre. El escáner las pide con los nombres que el inventario pone en esa IP (el nombre DNS de la IP, el de la máquina si es un nombre completo y las URLs de las aplicaciones desplegadas en esa máquina o que van a esos nombres) y el certificado de ese puerto, con sus topes (unos 10 nuevos por puerto en cada escaneo, los de lo desplegado en ese puerto primero y los demás por turnos; 30 por IP); no busca nombres en el DNS ni los adivina, y un comodín (`*.example.org`) no añade ninguno: a un equipo no se le mandan los nombres de las aplicaciones que no están desplegadas en él. Una web cuyo nombre no sale en ninguno de esos sitios no se ve; con muchos nombres en una máquina, uno nuevo puede tardar unos escaneos en probarse. Y una leída por su nombre solo cuenta como ya en el inventario si la aplicación de esa URL está desplegada en esa máquina: la de un proxy inverso necesita también su despliegue en el proxy. El nombre DNS de la IP lo pone el escáner con el DNS inverso: si este da otro, el puesto a mano se pierde | Apuntar en el inventario la aplicación con su URL de acceso y su despliegue en esa máquina (en el proxy inverso, si es el que la sirve): la siguiente lectura de esa IP (en 20 horas como mucho) prueba ese nombre, y la web pasa a ya en el inventario ([Apps encontradas](../guia/apps-encontradas.md#varias-webs-en-la-misma-ip)) |
| **Qué hay en cada puerto: solo lo que se dice sin entrar** | El escáner reconoce un servicio por su saludo o por lo que contesta a una pregunta que no cambia nada, sin usuario ni contraseña: lo que solo se enseña al que entra (la versión de un servicio que pide usuario antes de decir nada, lo que hay detrás de un SMB, un LDAP o un Kerberos) no se ve. «Sin contraseña» es que contesta a esa pregunta sin pedirla: una contraseña débil o la de fábrica no se detecta. Solo TCP e IPv4, y solo en la tabla global: UDP (SNMP, DNS, NTP...) no se mira, y las IPs de un VRF se identifican sin dar avisos. A las impresoras y los protocolos industriales no se les pregunta nada, así que salen sin reconocer. Lo que va detrás de un proxy o de un TLS que pide certificado de cliente sale como «tls» o «http», sin más. Un servicio que contesta despacio (más de 3 s por operación o 25 s por puerto) sale sin reconocer | Lo que no se reconozca se apunta a mano en el puerto (Servicio y Descripción). La lista de lo que reconoce se amplía en `escaner/servicios.py` |
| **Qué es cada web: lo que dice ella** | La categoría y el producto salen de lo que enseña sin entrar (el título, el servidor, el certificado, unas pistas del principio de su HTML y lo que vio el escaneo de puertos), con una tabla de reglas: lo que no está en ella sale «Sin clasificar», un equipo que esconde lo que es o enseña lo de otro se clasifica mal, y lo que solo se ve dentro (después de entrar) no se ve. Solo las reglas de una palabra suelta o un puerto van con confianza baja | Revisar con la confianza a la vista; añadir reglas, con sus ejemplos, en `escaner/huellas_web.py` y volver a clasificar con `manage.py clasifica_webs` ([Qué es cada una](../guia/apps-encontradas.md#qué-es-cada-una)) |
| **La gestión remota de un servidor, sin entrar** | El nº de serie de su servidor sale de su nombre de fábrica (en el certificado o en su nombre DNS: si se ha cambiado, ya no), de la raíz de Redfish (la de un iDRAC trae la etiqueta de servicio; la de otros fabricantes, no) y del XML de un iLO (si no se ha cerrado en el iLO). De un XClarity, un BMC de Supermicro y los demás, casi nunca: se sugiere por su nombre o su IP, o se asocia a mano | Asociarla a mano en su ficha («Es esta»), o leerla por Redfish con un usuario de solo lectura (abajo) |
| **Redfish: solo con un destino confirmado, y desde el servidor** | La lectura con usuario ([Gestión remota por Redfish](../guia/redfish.md)) necesita que una persona confirme el destino de cada gestión remota (su IP, su puerto y la huella de su certificado); cada cambio de certificado (una renovación, un firmware nuevo) la para hasta que se vuelve a confirmar. No se leen las que solo hablan HTTP o TLS 1.0 o 1.1, las de un VRF ni las de los segmentos de una sonda (las sondas no llevan credenciales). Lee solo el servidor (su SKU, su nº de serie, su modelo, su nombre, su UUID y las MACs de sus tarjetas) y el gestor (su firmware y su MAC): ni los discos, ni la memoria, ni los sensores, ni el registro de sucesos. De una colección paginada solo la primera página, y 64 miembros como mucho en cada lectura: un chasis con muchas hojas no se lee entero. La asociación automática pide una MAC o un nº de serie de una sola máquina física; por el nombre solo se sugiere, y el nº de serie y el modelo de la máquina solo se proponen | Confirmar los destinos en «Apps encontradas» (filtro Redfish: «Destino por confirmar»); activar TLS 1.2 en las viejas; para las de una sonda o un VRF, asociarlas a mano |
| **Cifrado débil, solo en las webs** | El aviso C y la marca «Cifrado débil» salen de la web de un puerto (la pedida a su IP): un puerto TLS que no es una web (un LDAPS, un SMTPS) lo dice solo en su detalle («cifrado débil»), sin aviso; un certificado lo dice en su ficha solo si lo enseña una web | Mirar el detalle de los puertos TLS en Puertos abiertos |
| **El escaneo amplio, despacio** | Todos los puertos de todas las IPs llevan tiempo: a 300 por segundo, unas 3 horas por cada 50 IPs (y si el equipo tira los paquetes en vez de rechazarlos, cada puerto espera 1 s, ya contado en el ritmo). Algunos cortafuegos cortan o avisan de un equipo que abre tantas conexiones. Si se para a medias, no vuelve a empezar hasta que vuelva a tocar | Encenderlo a la frecuencia que dé tiempo (cada semana o cada 30 días con muchas IPs), limitar sus puertos en Ajustes (`1-49151`) o lanzarlo a mano con `puertos --amplio --ya`; avisar antes a quien vigila el cortafuegos |
| **API solo de un tipo de cortafuegos** | Hoy solo se lee por API un tipo de cortafuegos (PAN-OS). Los demás se leen por SNMP, con lo que publiquen | Si un cortafuegos no da por SNMP lo que hace falta, se puede añadir un lector de su API, como el de PAN-OS |
| **Un ESXi sin vCenter no se lee** | Las máquinas virtuales se ponen al día solas por la API de Proxmox VE y la de vCenter (la REST de `/api`, de vCenter 7.0 U2 en adelante). Un ESXi suelto no tiene esa API, ni se leen los hosts de vCenter fuera de un clúster. Tampoco se leen las redes virtuales, las instantáneas ni cada disco por separado. Cada clúster tiene 5 minutos por ronda: en uno muy grande, o con un nodo lento, cada ronda lee la configuración de las que le da tiempo (empezando por las nuevas y las que hace más que se leyeron), así que las MACs y el disco de cada una se ponen al día cada pocas rondas, no en cada una (lo demás, sí) | Las virtuales de un ESXi suelto se apuntan a mano o importando ([Proxmox VE y vCenter](../guia/hipervisores.md)) |
| **Un solo servidor** | Si el servidor se para, no hay inventario hasta que vuelve. Si se pierde, se restaura la última copia: la diaria es a las 02:30, así que se pueden perder los cambios del día | Copia diaria y antes de cada actualización; la guía de restauración, con una prueba recomendada cada tres meses ([Operación](07-operacion.md)) |
| **Doble factor solo en la aplicación** | En la aplicación, cada uno lo activa en su menú y Ajustes lo puede hacer obligatorio. Para entrar en el servidor por SSH aún basta la clave de SSH, sin llave física | Está en [lo que falta de seguridad](06-seguridad.md#lo-que-falta) |
| **Sin API para otras herramientas** | Otra aplicación no puede leer ni escribir en el inventario directamente | Se exporta a Excel y se importa desde Excel |
| **Importar desde la página: 20 MB y 50.000 filas** | Un fichero más grande no se sube por la web. Las 50.000 filas se pueden cambiar en el `.env` | Lo más grande se importa con una orden en el servidor (`importa_global`, hasta 50 MB y sin tope de filas) |
| **El software de una auditoría desde la página: 20.000 filas** | Se revisa y se importa en la propia petición (sin la cola), y una petición se corta al minuto. Con 20.000 filas, la importación tarda unos 20 s si cambia casi todo. Contando las vacías, no se leen más de 40.000 | Lo más grande se divide por máquinas o se importa con `importa_auditoria` en el servidor (hasta 50 MB y sin tope de filas; lo lee entero en memoria: medido con 50 MB, un millón de filas, unos 250 MB para leerlo y unos 460 MB en total con `--simular`; importarlo ocupa más) |
| **El software de los servidores sin SNMP está al día de su auditoría** | Lo que se instala o se quita entre dos auditorías no se ve hasta la siguiente; un servidor que no viene en el fichero se queda como estaba | Un agente SNMP en el servidor, si se puede: la lectura lo pone al día cada hora. La lectura no quita lo de las auditorías de antes: se quita con `importa_auditoria --quitar` |
| **El SNMP y la auditoría en un mismo servidor** | Lo que los dos escriben de otra forma sale dos veces, uno de cada origen; en Windows, casi todo (el SNMP no da la versión aparte) | Es uno o el otro: la revisión de la auditoría avisa en las máquinas que ya lee el SNMP ([SNMP o auditoría](../guia/snmp.md#snmp-o-auditoría)) |
| **SonarQube Cloud gratuito: hasta 50.000 líneas** | Su plan gratuito analiza como mucho 50.000 líneas de código entre todos los proyectos privados de la organización. Si se pasan, rechaza el análisis («Number of lines exceeded») y su web se queda con el último que hizo | Sonar mira solo la aplicación (lo de `docker/` lo revisan los exámenes de seguridad), y en la organización no se dejan proyectos que ya no se usan: también cuentan. Si la aplicación llega al tope, hace falta un plan de pago |
| **Las sondas: un segmento, de una sola** | Un segmento lo lee el escáner del servidor o una sonda, nunca los dos: mientras es de una sonda (también revocada), el servidor no lo recorre (ni sus puertos, ni lo que hay en ellos, ni sus certificados, ni sus webs, ni sus conflictos de IP) ni se conecta a sus IPs. Las sondas no tienen la escucha de ARP (las «sondas» de ARP de un equipo que intenta coger una IP ocupada no se oyen en sus segmentos) ni leen por SNMP o por API (no tienen credenciales: eso lo sigue haciendo el servidor, si llega). Solo IPv4 y la tabla global, como el escáner | Quitarle el segmento a la sonda (o borrarla) lo devuelve al escáner del servidor. Lo de SNMP de esos segmentos, desde el servidor si el cortafuegos lo deja ([Sondas](../guia/sondas.md)) |
| **Sin escaneo amplio en los segmentos de una sonda** | El [escaneo amplio](../guia/escaner.md#el-escaneo-amplio) (todos los puertos) no recorre los segmentos de una sonda, y la sonda no lo hace: en ellos solo se buscan los puertos de la lista y los que ya se conocen abiertos (los de un escaneo importado, por ejemplo), y de esos se identifica qué hay, con sus certificados y sus webs. Un servicio en un puerto raro de un segmento lejano no se ve | Añadir ese puerto a «Puertos que busca el escáner» ([Ajustes](../guia/ajustes.md)), o importar un escaneo de ese segmento hecho por quien tenga permiso ([Sondas](../guia/sondas.md)): lo importado se vigila desde entonces |
| **Las sondas se actualizan a mano** | Tras actualizar el central, cada sonda sigue con su imagen hasta que se vuelve a lanzar `instalar.sh` con la nueva: actualizarse sola pediría el socket de Docker dentro del contenedor (root en la máquina). Si cambia el formato de los informes, el central rechaza los de las sondas sin actualizar | La lista de Sondas enseña «Otra: actualízala» y la sonda lo dice en su registro ([Actualizar](../guia/sondas.md#actualizar)) |
| **Las sondas y el bastionado** | El bastionado del central solo deja entrar al 443 desde `REDES_USUARIOS`: las IPs de las sondas van ahí, porque aún no tiene una lista propia para ellas. La máquina de la sonda no lleva bastionado (solo Docker; la sonda no escucha en ningún puerto) | Añadir la IP de cada sonda (con /32) a `REDES_USUARIOS` ([El cortafuegos](../guia/sondas.md#el-cortafuegos)) |
| **Los informes de las sondas se apuntan cada minuto** | Lo que lee una sonda llega al inventario en el minuto siguiente a mandarlo (20 informes por minuto como mucho), y solo con el descubrimiento del central en marcha (`COMPOSE_PROFILES=descubrimiento`): sin él se quedan por apuntar, y a los 50 el central no acepta más. Los que llevan más de 24 horas sin apuntar se descartan | La lista de Sondas enseña los que hay por apuntar |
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
    abierto --> ab3["Las copias salen del<br/>servidor solo a mano"]
    reducido --> re1["Se estropea el<br/>servidor o su disco"]
    reducido --> re2["Se pierde la clave de<br/>las copias o su contraseña"]
    reducido --> re3["Un fallo grave en una<br/>librería o una imagen"]
    reducido --> re4["Datos incompletos: lo que<br/>los equipos no publican"]
    reducido --> re5["Depende de<br/>una persona"]
    reducido --> re6["La aplicación, dueña<br/>de sus tablas"]
    reducido --> re7["Los certificados internos<br/>se renuevan al actualizar"]
    aceptado --> ac1["Bloquear una cuenta<br/>15 minutos a propósito"]
    aceptado --> ac2["GitHub caído: se paran<br/>las actualizaciones"]

    classDef raiz fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef mal fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    classDef medio fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef externo fill:#F1F3F4,stroke:#5F6368,color:#202124
    class riesgos raiz
    class abierto,ab1,ab3 mal
    class reducido,re1,re2,re3,re4,re5,re6,re7 medio
    class aceptado,ac1,ac2 externo
```

| Riesgo | Qué pasaría | Qué lo reduce hoy | Qué falta |
|---|---|---|---|
| **El bastionado, sin aplicar** | Un ataque desde la red interna encontraría menos barreras: faltan las reglas preparadas para el cortafuegos perimetral y el cortafuegos del propio servidor, los contenedores podrían salir a internet si la red lo deja y el proxy llega a la base | Contenedores de solo lectura, sin poder ganar privilegios y casi todos sin root; HTTPS; bloqueo por intentos; la base no se publica fuera del servidor | Aplicarlo con quien administra el servidor y el cortafuegos perimetral ([Bastionado](../bastionado.md)) |
| **Las copias salen del servidor solo a mano** | Si se pierde el disco del servidor, se pierden con él las copias que nadie se haya llevado | La revisión mensual de que alguien se las lleva ([Operación](07-operacion.md#lo-que-se-hace-a-mano)) | Con el bastionado, si hay un servidor de copias, este las recoge solo cada día |
| **Se estropea el servidor o su disco** | El inventario se para hasta restaurarlo, y se pierden los cambios desde la última copia | Copias diarias cifradas, la guía para restaurar y la recomendación de probarla cada tres meses | Una prueba de restauración hecha y apuntada |
| **Se pierde la clave de las copias o su contraseña** | Ninguna copia se podría abrir | La guía pide guardar la clave privada y su contraseña fuera del servidor nada más crearlas | Comprobar que de verdad están guardadas fuera. Y, como pide el bastionado, que la clave privada ni siquiera quede en el servidor: hoy queda en el llavero de root, protegida por su contraseña |
| **Un fallo grave en una librería o una imagen** | Un fallo publicado que afectara a lo que usa la aplicación | Todo fijado por su huella; exámenes en cada publicación y un examen mensual de las imágenes publicadas; Dependabot propone cada mes lo nuevo | Crear la clave de la firma de las huellas y ponerla en el servidor: el código ya firma y comprueba ([La firma de las huellas](../guia/huella-de-las-imagenes.md#la-firma-de-las-huellas)) |
| **Datos incompletos** | Equipos o cables que no salen porque nadie los publica, o IPs sin MAC | Equipos descubiertos, conflictos de IP y avisos en Inicio; lo que no se lee se puede importar | Configurar SNMP y LLDP en los equipos de red que falten: es trabajo de red, no de la aplicación |
| **La aplicación es la dueña de sus tablas** | Un fallo que dejara a alguien hacer consultas a su antojo podría cambiar o borrar datos del inventario, también su historial, o dejar en la base algo para que lo ejecutara quien entre como superusuario | Entra en la base con su propia cuenta, sin superusuario: no puede ejecutar órdenes en el contenedor de la base, ni cambiar su configuración, ni crear cuentas. El historial no es suyo: lo lee y le añade, pero no lo cambia ni lo borra (de cada contexto, quién y por qué, solo completa lo de la última hora). El escáner entra con otra cuenta, que solo lee lo de la red y del inventario de equipos y escribe lo que apunta. Los scripts de mantenimiento consultan solo con lo de PostgreSQL y las copias las carga la propia cuenta. Ninguna consulta se arma con lo que escribe alguien: van por el ORM de Django, con parámetros. Cada conexión queda en el registro de la base, y las copias diarias guardan cómo estaba | Llevar las cuentas nuevas al servidor. Mientras se migra (unos segundos en cada actualización) el historial vuelve a ser de la aplicación, y si una migración fallara se quedaría así hasta arreglarla y volver a lanzar `cuenta_bd.sh` (el script lo dice). Y entrar a mano como superusuario solo con `PGOPTIONS='-c search_path=pg_catalog,pg_temp'` ([Seguridad](06-seguridad.md#las-cuentas-y-los-permisos)) |
| **Los certificados internos se renuevan al actualizar** | Duran dos años: si pasara casi ese tiempo sin lanzar actualizar.sh, el proxy dejaría de llegar a la aplicación (502) | actualizar.sh renueva los que caducan en menos de 60 días, dice hasta cuándo vale cada uno y al acabar el proxy los vuelve a leer; se actualiza mucho más a menudo | Lanzar actualizar.sh, que los renueva (o, si se quiere, renovarlos también desde la copia diaria) |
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
        h2["El escáner, con su<br/>propia cuenta de la base"]
        h3["El historial,<br/>solo para añadir"]
    end
    subgraph servidor["En el servidor"]
        direction TB
        v1["1 · Actualizar:<br/>las cuentas nuevas"]
        v2["2 · Aplicar el<br/>bastionado"]
        v1 --> v2
    end
    subgraph despues["Después: seguridad"]
        direction LR
        d1["Doble factor<br/>en el servidor (SSH)"]
    end
    listo --> servidor
    servidor --> despues

    classDef ok fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef borde fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class h2,h3 ok
    class v1,v2 borde
    class d1 datos
```

| Paso | Qué aporta | Qué necesita | Quién |
|---|---|---|---|
| **Llevar al servidor lo que ya está hecho** | El escáner, que es el contenedor más expuesto, entra en la base con su propia cuenta y solo puede lo suyo; el historial ya no lo puede cambiar ni borrar ninguna de las dos cuentas | Una actualización con el script de siempre: pone la contraseña nueva del escáner en el `.env` y deja las cuentas como deben antes y después de migrar | El responsable |
| **Aplicar el bastionado** | Las capas 1 y 2 de la seguridad, topes de memoria, dos redes de contenedores, la base sin root ni ningún permiso y, si hay un servidor de copias, que las recoja cada día | Una ventana con quien administra el servidor y, para el perimetral, con quien administra el cortafuegos. Todo está escrito y probado, con su guía, y el cortafuegos del servidor se deshace solo si un cambio corta la conexión | El responsable, con ellos |
| **Doble factor en el servidor** | Que una clave de SSH robada no baste para entrar en el servidor (el de la aplicación ya está) | Llaves físicas para SSH | Por decidir |
| **Firma de las huellas de las imágenes** | Comprobar al instalar que la lista de las huellas la publicó el pipeline, además de cada huella | Hecho en el código; falta que quien administra el repositorio cree la clave (el secreto `FIRMA_IMAGENES`) y ponga la pública en el servidor ([La firma de las huellas](../guia/huella-de-las-imagenes.md#la-firma-de-las-huellas)) | El responsable |

Y una más, pequeña: repasar con el responsable los hallazgos que SonarQube Cloud enseña en su web.

## Cómo se mantiene esta lista

Cada cambio que cierra un punto lo quita de aquí, y cada límite o riesgo nuevo que aparezca se añade con su motivo.
Lo de seguridad sale de [lo que falta](06-seguridad.md#lo-que-falta) en Seguridad y, con el detalle técnico, de lo
[pendiente](../bastionado.md#pendiente) del bastionado.
