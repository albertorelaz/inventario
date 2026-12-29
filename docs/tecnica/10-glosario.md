# Glosario

**Los términos que salen en esta documentación, en cinco grupos: la red, la aplicación, el servidor, la seguridad y
el desarrollo.** Cada uno con una definición corta y, cuando hace falta más, el enlace a donde se explica. Entre
comillas «», los nombres tal como salen en la propia aplicación.

## Cómo encajan los términos de red

Un ejemplo: un PC conectado a un switch, en un segmento cuyo router es la puerta de enlace. Las direcciones son de las
reservadas para documentación.

```mermaid
flowchart LR
    pc["PC<br/>IP 192.0.2.25<br/>MAC 00:00:5e:00:53:2a"]
    subgraph sw["Switch"]
        direction TB
        p12["Puerto 12<br/>(VLAN 20)"]
        fdb["Tabla de MACs:<br/>esa MAC, en el<br/>puerto 12"]
        p48["Puerto 48"]
    end
    subgraph rt["Router: la puerta de enlace"]
        direction TB
        gw["192.0.2.1 en el<br/>segmento 192.0.2.0/24"]
        tarp["Tabla ARP:<br/>192.0.2.25 es<br/>00:00:5e:00:53:2a"]
    end
    servidor["Servidor del<br/>inventario"]

    pc ---|"cable"| p12
    p48 ---|"enlace: LLDP o CDP<br/>dice quién está al otro lado"| gw
    servidor -.->|"escáner: ARP, ping<br/>y puertos TCP"| pc
    servidor -.->|"lectura SNMP:<br/>tabla de MACs y vecinos"| sw
    servidor -.->|"lectura SNMP o API:<br/>tabla ARP"| rt

    classDef persona fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef borde fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    class pc persona
    class p12,p48,gw borde
    class fdb,tarp datos
    class servidor app
```

Con eso el inventario sabe que la IP 192.0.2.25 es de esa MAC, que está en el puerto 12 del switch, en la VLAN 20,
y que el puerto 48 va al router.

## La red

| Término | Qué es |
|---|---|
| **API (de un cortafuegos)** | La puerta que da un equipo para que otro programa le pregunte cosas. El inventario la usa para leer lo que un cortafuegos PAN-OS no da por SNMP, como su tabla ARP |
| **API (de un hipervisor)** | La de Proxmox VE o la de vCenter. El inventario la usa, solo para leer, para poner al día las máquinas virtuales de cada clúster: en qué host están, sus vCPU, su memoria, su disco y si están encendidas |
| **ARP** | El protocolo con el que un equipo pregunta «¿quién tiene esta IP?» dentro de su segmento, y el dueño contesta con su MAC. El escáner lo usa en los segmentos en los que está el servidor, y además escucha el que circula por la red |
| **CDP** | Como LLDP, pero de Cisco |
| **Cortafuegos** | El equipo que decide qué tráfico pasa entre redes. El perimetral separa las redes de la organización; el del servidor, lo que entra y sale de él |
| **DHCP** | El servicio que reparte IPs a los equipos que las piden. Sus rangos se apuntan en el inventario para que el escáner no los trate como IPs fijas |
| **DNS y DNS inverso** | El servicio que traduce nombres a IPs; el inverso, una IP a su nombre. El escaneo de puertos apunta el nombre de cada IP con el inverso |
| **Enlace** | El cable entre dos equipos de red, con el puerto de cada uno. Sale solo de los vecinos LLDP o CDP, o se apunta a mano |
| **Hipervisor, host y clúster** | El hipervisor es el programa que hace funcionar las máquinas virtuales (Proxmox VE, VMware ESXi); el host, el servidor físico en el que corre; el clúster, varios hosts que comparten sus virtuales, que pueden pasar de uno a otro. vCenter gestiona los ESXi y sus clústeres |
| **IP, IPv4 e IPv6** | La dirección de un equipo en la red. IPv4 es la de cuatro números (192.0.2.25); IPv6, la larga, con letras y dos puntos. El escáner solo recorre IPv4 |
| **LLDP** | El protocolo con el que un equipo de red anuncia a los de al lado quién es y por qué puerto sale. Es lo que permite saber qué cable va a dónde |
| **MAC** | La dirección física de una tarjeta de red. La IP puede cambiar; la MAC es de la tarjeta. Las seis primeras cifras dicen el fabricante |
| **Ping** | La pregunta más simple a un equipo: «¿estás?». Muchos equipos no contestan, y por eso el escáner prueba también algunos puertos |
| **Puerta de enlace** | El router por el que un segmento sale a las demás redes |
| **Puerto** | Dos cosas distintas: la boca física de un switch donde se enchufa un cable, y el número de un servicio en un equipo (el 443 para la web segura, el 22 para SSH) |
| **Rango** | Un trozo de un segmento apartado para algo: el de un DHCP, el de las impresoras |
| **Router** | El equipo que une segmentos distintos y lleva el tráfico de uno a otro |
| **Segmento** | Una red (subred) de IPs seguidas, como 192.0.2.0/24: el /24 dice que son 256 direcciones. Un segmento grande puede agrupar otros |
| **SNI** | El nombre de la web que un navegador manda al empezar una conexión HTTPS (en el saludo TLS), para que un servidor con varias webs en la misma IP sepa cuál enseñar y con qué certificado. El escáner lo usa para leer cada web de un servidor por su nombre, conectando siempre a la misma IP ([Apps encontradas](../guia/apps-encontradas.md#varias-webs-en-la-misma-ip)) |
| **SNMP, v2c y v3** | El protocolo estándar para preguntar a un equipo de red por su estado y sus tablas. La v2c usa una contraseña compartida que viaja sin cifrar; la v3, usuario y contraseña, y puede ir cifrada. El inventario solo pregunta: nunca escribe |
| **Switch** | El equipo que conecta los cables de una misma red y sabe qué MAC hay detrás de cada puerto |
| **Tabla ARP** | La lista que tiene un router o un cortafuegos de qué MAC tiene cada IP de sus redes |
| **Tabla de MACs** | La lista que tiene un switch de qué MAC ha visto en cada puerto. Dice dónde está enchufado cada equipo |
| **TCP y UDP** | Las dos formas de mandar datos por la red: TCP con conexión y comprobando que llega (la web, SSH), UDP sin ella (SNMP, DNS) |
| **Vecino** | Lo que un equipo de red sabe, por LLDP o CDP, del que tiene al otro lado de un cable |
| **VLAN** | Una red separada dentro de los mismos switches: dos puertos de VLAN distintas no se ven aunque estén en el mismo switch |
| **VRF** | Una tabla de rutas aparte dentro de un router: permite repetir las mismas IPs en redes separadas. El escáner solo recorre la tabla global, la que no es de ningún VRF |

## La aplicación

| Término | Qué es |
|---|---|
| **Ajustes** | La página donde la administración cambia cómo trabaja el inventario: plazos, frecuencias, formatos, el dominio ([Ajustes y mantenimiento](05-piezas.md#10-ajustes-y-mantenimiento)) |
| **Alta automática y origen del software** | Lo que la lectura SNMP o una auditoría da de alta en el catálogo de software al verlo instalado y no encontrarlo: se reconoce por su nombre y su versión tal cual y se quita solo cuando ya no está en ninguna máquina. El software de cada máquina lleva su origen: A mano, Importación, Automático (la lectura SNMP) o Auditoría |
| **Apagada** | El estado al que pasa sola una máquina que lleva 24 horas sin verse (el plazo se cambia en Ajustes); vuelve a Activa cuando responde |
| **App encontrada** | Una web de la red interna: un puerto web abierto que responde a la lectura del escaneo de puertos, pedida a la IP o, en un servidor con varias webs en la misma IP, por su nombre (ver SNI). Queda por revisar hasta que alguien la da de alta como aplicación o la descarta, salvo que ya esté en el inventario ([Apps encontradas](../guia/apps-encontradas.md)) |
| **Auditoría (software de una)** | El fichero `Máquina;Software;Versión` que saca el equipo de la auditoría en los servidores sin agente SNMP. Se importa en Administración → Software de la auditoría: en cada máquina que trae, reemplaza al de la auditoría anterior ([Importar y exportar](../guia/importar-y-exportar.md#el-software-de-una-auditoría)) |
| **Aviso** | Algo que el escáner o la lectura SNMP ha visto y que tiene que mirar una persona. Cada tipo lleva una letra: una MAC en la IP de otra máquina, una IP nueva, un puerto nuevo, un equipo desconocido en un switch... ([El escáner y los avisos](05-piezas.md#3-el-escáner-y-los-avisos)) |
| **Candidata a liberar** | Una IP asignada que lleva 45 días sin responder (los días se cambian en Ajustes): quizá se pueda liberar. Liberarla es cosa de una persona |
| **Campos personalizados** | Campos que la administración añade a las fichas sin tocar el código: texto, número, fecha, lista de valores... |
| **Catálogo y categoría** | Las listas de valores que se eligen en los formularios (fabricantes, sistemas operativos...) y los tipos de máquina, que deciden en qué apartado del menú sale cada una |
| **Cola de tareas** | Donde esperan los trabajos largos, como importar un Excel grande, para hacerse en segundo plano, uno cada vez, sin que la página se quede esperando |
| **Conflicto de IP** | Dos equipos usando la misma IP a la vez. Sale en rojo hasta que se arregla |
| **Descubrimiento** | El contenedor que busca solo lo que hay en la red: el escáner, la escucha y el escaneo de puertos |
| **Equipo descubierto** | Un equipo que la red enseña y que no está en el inventario. Queda pendiente hasta que alguien lo da de alta, lo asocia a una máquina o lo ignora |
| **Escáner** | La parte que cada 5 minutos recorre los segmentos marcados «Escanear» y apunta quién responde y con qué MAC |
| **Escucha** | La parte del escáner que oye todo el rato el ARP que circula por la red, para ver lo que un barrido no ve |
| **Estados de una IP** | Asignada, Revisar, Candidata a liberar, Reservada, Rango DHCP y Conflicto de IP ([Red](05-piezas.md#2-red-vrf-segmentos-rangos-e-ips)) |
| **Excel global** | Todo el inventario en un solo Excel, una hoja por tabla, para sacarlo y para volver a cargarlo |
| **Ficha** | La página de una cosa (una máquina, una IP, una persona) con todos sus datos y su historial |
| **Historial** | La lista de cambios de cada ficha: quién cambió qué y cuándo. Lo escribe la propia base de datos, venga el cambio de donde venga: la web, una importación o el escáner ([El historial de cambios](04-modelo-de-datos.md#el-historial-de-cambios)) |
| **Importación y revisión** | Cargar datos desde un Excel. Antes de guardar nada, la revisión enseña qué se va a dar de alta, qué cambia y qué errores hay |
| **Lectura SNMP** | La parte que cada hora pregunta a los switches, routers y cortafuegos con perfil de acceso por sus puertos, tablas y vecinos, y a la API de los clústeres con perfil por sus hosts y sus virtuales. Sale en «Lecturas SNMP» |
| **Máquina** | Cualquier equipo con IP o que se quiera inventariar como tal: un PC, un servidor, un switch, una impresora |
| **Pasada** | Una vuelta completa del escáner por todos los segmentos |
| **Pendientes** | El resumen de Inicio con lo que tiene que mirar alguien: IPs a revisar, candidatas a liberar, conflictos, equipos descubiertos, renovaciones, garantías y préstamos vencidos |
| **Perfil de acceso** | Las credenciales para leer equipos por SNMP o por la API de un cortafuegos, o un clúster por la API de Proxmox VE o vCenter, guardadas cifradas, con un botón «Probar» |
| **Periférico** | Lo de los puestos de trabajo que no se inventaría como máquina: monitores, cámaras, micrófonos, bases de conexión... |
| **Plantilla** | El Excel vacío de una tabla, con sus columnas, para rellenar e importar |
| **Préstamo** | Algo que se deja a una persona, con la fecha en que tiene que volver |
| **Registro** | Dos listas: el registro de cambios de todo el inventario y el registro de entradas (quién entró, cuándo y desde qué IP, y los intentos fallidos) |
| **Sede y ubicación** | Dónde está cada cosa: la sede es el edificio o el centro; la ubicación, el sitio dentro de ella |
| **Sobrescribir y Fusionar** | Las dos formas de cargar el Excel global: Sobrescribir borra el inventario y carga el Excel; Fusionar añade lo nuevo y cambia lo que ya estaba. Antes de Sobrescribir se hace una copia de la base |
| **Sonda** | Una máquina pequeña en un segmento al que no llega el escáner del servidor, con la misma imagen: lee la red de ese segmento y se lo manda al servidor central por HTTPS, que lo apunta como si lo hubiera leído él, firmado «Sonda» y su nombre ([Sondas](../guia/sondas.md)). No es lo mismo que la «sonda» de ARP, la pregunta con la que un equipo comprueba que nadie usa la IP que va a coger |
| **Visto** | La última vez que una máquina respondió en la red |

## El servidor

| Término | Qué es |
|---|---|
| **`.env`** | El fichero de la instalación con su configuración y sus secretos (las claves de la base, de las sesiones y del cifrado). Solo lo lee root y nunca va al repositorio |
| **`actualizar.sh`** | El script que instala y actualiza el inventario en el servidor: comprueba la huella de las imágenes, hace una copia y arranca lo nuevo ([Actualizar](03-despliegue.md#actualizar)) |
| **Contenedor** | Un programa que corre aislado, con su propio disco y su propia red, a partir de una imagen. El inventario son siete ([Arquitectura](02-arquitectura.md#las-piezas)) |
| **Copia de seguridad** | Un volcado de toda la base (`pg_dump`) cifrado con GPG. Se hace cada día a las 02:30, antes de cada actualización y antes de Sobrescribir |
| **Debian y Alpine** | Dos distribuciones de Linux. Debian es la del servidor; Alpine, más pequeña y con menos programas, la de las tres imágenes: la aplicación, el proxy y la base de datos |
| **Docker y Docker Compose** | Docker hace funcionar los contenedores; Compose los arranca juntos según un fichero, `compose.yaml`, que dice cuáles son, cómo se conectan y con qué permisos |
| **gunicorn** | El programa que atiende las peticiones a la aplicación en el contenedor de la web, con tres procesos a la vez |
| **Huella (de una imagen)** | Un resumen único del contenido de la imagen (SHA-256). Si cambia un solo bit, cambia la huella: así se comprueba que la que se instala es la que publicó el pipeline |
| **Imagen** | El paquete con todo lo que necesita un contenedor: el sistema, Python, las librerías y la aplicación. Se construye una vez, en el pipeline, y no cambia después |
| **Índices y amcheck** | Los índices son las listas ordenadas con las que la base encuentra rápido una fila y no deja repetir un nombre. amcheck, la herramienta de PostgreSQL que comprueba que cada índice está en orden y tiene todas las filas de su tabla. `rehace_indices.sh` los rehace y los comprueba con ella cuando la imagen de la base cambia de libc ([Actualizar](03-despliegue.md#actualizar)) |
| **libc (glibc y musl)** | La librería de C sobre la que funcionan los programas del sistema. Debian lleva glibc y Alpine, musl: entre otras cosas, deciden cómo se pasa un texto a minúsculas, y en unos pocos caracteres raros no lo hacen igual |
| **nginx** | El servidor web del proxy |
| **PostgreSQL** | La base de datos |
| **Proxy** | El contenedor que recibe las conexiones del navegador por HTTPS y se las pasa a la aplicación |
| **Registro de imágenes (ghcr.io)** | El almacén de GitHub donde el pipeline publica las imágenes y de donde las baja el servidor |
| **systemd y temporizador** | systemd arranca y vigila los servicios del servidor; un temporizador lanza algo a una hora fija, como la copia diaria |
| **Volumen** | El disco de un contenedor que sobrevive cuando el contenedor se borra o se cambia. La base vive en el volumen `postgres` |

## La seguridad

| Término | Qué es |
|---|---|
| **Argon2** | La forma en que se guardan las contraseñas: no se guarda la contraseña, sino una huella que no se puede deshacer y que cuesta mucho calcular a quien quiera adivinarla |
| **Atestación firmada** | Un certificado de quién construyó una imagen y a partir de qué código. Hoy solo la publica el pipeline si el repositorio es público |
| **Bastionado** | Endurecer el servidor: cortafuegos, accesos mínimos, auditoría, registros fuera. El del inventario está preparado y probado, y falta aplicarlo ([Bastionado del servidor](../bastionado.md)) |
| **Bloqueo por intentos** | Tras varios intentos fallidos contra una cuenta, deja de aceptar contraseñas durante 15 minutos, aunque sea la buena |
| **Cadena de suministro** | Todo lo que viene de fuera y acaba dentro: librerías, imágenes base, herramientas. Un ataque ahí cuela algo en una pieza de confianza |
| **Capacidad (de un contenedor)** | Un permiso concreto de root, dado suelto. El contenedor del escáner tiene el de fabricar paquetes de red, que necesita para el ARP |
| **CSP (política de contenido)** | Una cabecera que dice al navegador de dónde puede cargar scripts y estilos. Aquí, solo del propio servidor |
| **CSRF** | Un ataque que hace que el navegador de alguien que ha entrado mande un formulario sin querer. Cada formulario lleva un código que lo impide |
| **CVE** | El número público de un fallo de seguridad conocido. Los exámenes de las imágenes y de las librerías los buscan |
| **Doble factor** | Pedir algo más que la contraseña para entrar, como una llave física o un código. En la aplicación, un código del móvil (TOTP) o uno de recuperación, que cada uno activa en su menú y que Ajustes puede hacer obligatorio ([Doble factor](../guia/doble-factor.md)). Para entrar en el servidor por SSH, aún no |
| **ENS** | El Esquema Nacional de Seguridad: las medidas de seguridad que pide la normativa española a la administración pública y a sus proveedores ([El ENS](06-seguridad.md#el-ens)) |
| **Exámenes de seguridad** | Los que pasa el pipeline antes de publicar: secretos en el código, código inseguro, librerías con fallos o maliciosas, configuración, la aplicación atacada desde fuera ([Los exámenes](06-seguridad.md#los-exámenes)) |
| **Fernet** | El cifrado con el que se guardan en la base las credenciales de los perfiles de acceso y la de la cuenta del dominio |
| **GPG, clave pública y clave privada** | El programa que cifra las copias. Con la clave pública se cifra; solo la privada, con su contraseña, descifra |
| **HSTS** | Una cabecera que dice al navegador que entre siempre por HTTPS. Se enciende en el `.env` |
| **HTTPS y TLS** | La web cifrada. TLS es el cifrado; el certificado demuestra que el servidor es quien dice ser |
| **LDAP, LDAPS y StartTLS** | El protocolo para preguntar al directorio de la organización (el Directorio Activo) por sus cuentas. LDAPS y StartTLS son sus dos formas cifradas; el inventario solo usa esas |
| **RGPD** | El Reglamento General de Protección de Datos. Aplica a los datos de personas que guarda el inventario ([Los datos de personas](04-modelo-de-datos.md#los-datos-de-personas)) |
| **Root y superusuario** | Root es el administrador de un sistema Linux. Superusuario es la cuenta que lo puede todo: en la aplicación, la que puede crear cuentas y cambiar los Ajustes; en PostgreSQL, la que puede hacer cualquier cosa en la base |
| **Solo lectura** | El inventario nunca cambia nada de los equipos de red: solo pregunta ([La red en solo lectura](06-seguridad.md#la-red-en-solo-lectura)) |

## El desarrollo

| Término | Qué es |
|---|---|
| **Asistente de IA** | Claude Code, de Anthropic: escribe el código y las pruebas con las indicaciones del responsable, que decide y revisa ([El asistente de IA](08-desarrollo.md#el-asistente-de-ia)) |
| **Batería de pruebas** | Todas las pruebas automáticas juntas: unas 3.600, que se pasan antes de unir cada cambio |
| **Commit** | Un cambio guardado en el historial del código, con su explicación |
| **Dependabot** | El servicio de GitHub que propone cada mes las librerías, imágenes y herramientas al día |
| **Django** | El marco de Python con el que está hecha la aplicación: da las páginas, los formularios, las cuentas y el acceso a la base |
| **Git, GitHub y repositorio** | Git guarda la historia del código; el repositorio es el código con toda su historia, y GitHub, donde está, privado |
| **GitHub Actions** | El servicio de GitHub que ejecuta el pipeline |
| **Migración** | Un fichero que cambia la estructura de la base (una tabla o un campo nuevos) de forma ordenada, también en una instalación con datos |
| **ORM** | La parte de Django que traduce el código a consultas a la base, siempre con los valores aparte, sin pegarlos al texto de la consulta |
| **Pipeline** | La cadena automática que, con cada cambio, construye las imágenes, pasa las pruebas y los exámenes y, si todo va bien, las publica ([El pipeline](08-desarrollo.md#el-pipeline)) |
| **Prueba automática** | Un trozo de código que comprueba que otro hace lo que debe, sin que nadie lo mire |
| **Python** | El lenguaje en el que está escrita la aplicación |
| **Rama y rama principal** | Una rama es una línea de cambios aparte; cada cambio se hace en la suya y se une a la principal (`main`) cuando está terminado y probado. Lo que se instala sale siempre de la principal |
| **SonarQube Cloud** | Un servicio que examina la calidad y la seguridad del código y guarda su historia |
