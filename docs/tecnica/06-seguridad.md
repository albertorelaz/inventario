# 6. Seguridad

**El inventario guarda el mapa de la red: qué hay, dónde está, cómo se conecta y qué versiones lleva. Para un atacante
es el plano para moverse por ella, y por eso la seguridad está pensada en capas: si una falla, la siguiente sigue
parando.** Además, la aplicación nunca cambia nada en los equipos que lee, nada se publica sin pasar más de diez
exámenes de seguridad, y la base de datos apunta quién cambia qué.

Aquí está lo que hace la aplicación y cómo se construye. El servidor (su cortafuegos, SSH, la auditoría, las
actualizaciones), con todo detalle y cómo comprobarlo, está en [Bastionado del servidor](../bastionado.md). **El
bastionado está preparado y probado, pero todavía no está aplicado en el servidor**: es lo primero de
[lo que falta](#lo-que-falta), y aquí se dice en cada sitio lo que depende de él.

## Qué se protege y de qué

| Qué se protege | Por qué importa |
|---|---|
| El mapa de la red | Segmentos, IPs, MACs, qué hay en cada puerto, puertos abiertos, versiones y certificados: lo más valioso para quien quiera moverse por la red |
| Los datos de personas | Nombre, usuario, correo, teléfono, cargo y departamento, y qué tiene asignado cada una (RGPD) |
| Los secretos del servidor | La clave que firma las sesiones, la de la base, la que cifra las credenciales, la clave privada del certificado HTTPS y las de los certificados entre el proxy y la aplicación |
| Las credenciales de los perfiles de acceso | Las de SNMP, las de la API de los cortafuegos y los hipervisores y las de Redfish: cifradas, nunca se enseñan, y de solo lectura |
| Las copias de la base | Todo el inventario: van cifradas y la clave para abrirlas no está en el servidor |

| Amenaza | Qué la para |
|---|---|
| Alguien de la red prueba contraseñas | La aplicación solo se publica en el 443 (el 80 solo redirige); 10 intentos por minuto en el proxy y bloqueo por usuario e IP en la aplicación |
| Una contraseña robada | Con el doble factor, no basta para entrar; sin él, puede lo que su grupo, nada más, y cada cambio queda en el historial con su nombre |
| Un contenedor o un proceso del servidor que habla con la aplicación saltándose el proxy | La aplicación solo atiende a quien enseñe un certificado de la autoridad interna (TLS mutuo, TLS 1.3), y ese certificado solo lo tienen el proxy y la redirección (la misma imagen y configuración); además, solo se fía de la IP y del HTTPS que dice el proxy |
| Un fallo en el proxy | El proxy no tiene los secretos ni la contraseña de la base; con el bastionado, además, no llega a la base ni sale a internet |
| Un fallo en la aplicación o en una librería | Contenedor sin root, de solo lectura y sin permisos; entra en la base con su propia cuenta, sin superusuario, y lo que deja en la base no lo ejecuta el superusuario; las librerías se examinan en cada publicación; con el bastionado, sin salida a internet |
| Una librería o una imagen cambiadas (cadena de suministro) | Todo va fijado por su huella y se comprueba al construir y al instalar; la lista de las huellas de las imágenes va firmada por el pipeline |
| Un texto del inventario que acaba en la configuración de Nagios | Los textos y las URL que van a los .cfg no llevan nada que la shell interprete, así que un nombre de máquina no puede lanzar una orden en el servidor de Nagios. Las claves de SNMP no van en el .zip; en el servidor de Nagios se ven con ps mientras se hace la comprobación, y el LEEME.txt lo dice ([Exportar a Nagios](../guia/nagios.md)) |
| El robo de una copia | Va cifrada; sin la clave privada, que solo lee root, y su contraseña, que no se guarda en el servidor, no se abre |
| Una sonda robada o tomada, o su token | La sonda no tiene base, ni la clave de cifrado, ni credenciales: solo su token, con el que solo se pide la configuración de sus segmentos y se mandan informes de ellos, que comprueba la web y apunta el descubrimiento con la cuenta del escáner. Se revoca en el acto ([Las sondas](#las-sondas)) |

El análisis completo, contenedor a contenedor y con lo que no se puede evitar, en el
[modelo de amenazas](../bastionado.md#modelo-de-amenazas).

## Las capas

Lo que tiene que atravesar una petición hasta llegar a los datos:

```mermaid
flowchart LR
    usuario(["Navegador<br/>en la red de usuarios"])
    subgraph perimetro["1 · Cortafuegos perimetral"]
        subgraph servidor["2 · Servidor: su cortafuegos, SSH solo con clave, auditoría"]
            subgraph contenedores["3 · Docker: sin root, solo lectura, con topes"]
                proxy["4 · Proxy<br/>HTTPS, cabeceras y<br/>10 intentos por minuto"]
                web["5 · Aplicación<br/>sesión, bloqueo, permisos,<br/>CSRF y política de contenido"]
                db[("6 · PostgreSQL<br/>reglas e historial")]
            end
        end
    end
    usuario -->|"solo el 443"| proxy
    proxy --> web --> db

    classDef persona fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef borde fill:#F3E8FD,stroke:#7B3FC4,color:#2A0F4A
    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class usuario persona
    class proxy borde
    class web app
    class db datos
    style perimetro stroke-dasharray:6 4
    style servidor stroke-dasharray:6 4
```

Con línea discontinua, las capas que pone el bastionado, todavía por aplicar.

| Capa | Qué hace | Hoy | Dónde |
|---|---|---|---|
| 1 · Cortafuegos perimetral | Solo deja llegar al servidor la web desde la red de usuarios, SSH desde la de administración y, a los segmentos que se escanean, solo lo que usa el escáner | Las reglas están preparadas; las pone quien administra el cortafuegos | La red de la organización ([bastionado](../bastionado.md#1-cortafuegos-perimetral)) |
| 2 · El servidor | Su propio cortafuegos (también para lo que sale: el servidor no sale a internet), SSH solo con clave, sudo con contraseña, auditoría, comprobación de ficheros del sistema y registros fuera del servidor | Preparado y probado, **por aplicar** | [Bastionado](../bastionado.md#las-capas) |
| 3 · Los contenedores | Sin root (salvo el escáner, que necesita root y un permiso de red para el ARP), con el disco de solo lectura, sin poder ganar privilegios, con tope de procesos y solo con los secretos que necesita | En marcha. El bastionado añade topes de memoria, la base sin ningún permiso y dos redes: el proxy ya no llega a la base | [Arquitectura](02-arquitectura.md#qué-lleva-cada-contenedor) |
| 4 · El proxy | HTTPS con TLS 1.2 o 1.3 y solo cifrados modernos, sin enseñar su versión; 10 intentos de entrar por minuto y por IP; ficheros de 20 MB como mucho; y hacia la aplicación, TLS 1.3 con su certificado | En marcha | `docker/proxy/nginx.conf` |
| 5 · La aplicación | Cada página pide entrar y su permiso; bloqueo por intentos; sesión con tope; formularios con token CSRF; política de contenido que no deja ejecutar ningún script que no sea de la propia aplicación | En marcha | `nucleo/`, `accesos/` |
| 6 · La base de datos | Las reglas que no se saltan ni la importación ni el escáner; el historial de cada cambio, escrito por la propia base, que solo se puede leer y ampliar; la aplicación y el escáner entran cada uno con su cuenta, ninguna superusuario, y el escáner solo con lo que necesita; sin publicar fuera del servidor | En marcha | [Modelo de datos](04-modelo-de-datos.md#las-reglas-que-pone-la-propia-base-de-datos) |

Lo que la aplicación hace en el navegador, en concreto:

- **Política de contenido** (Content-Security-Policy) en todas las respuestas: el navegador solo carga scripts,
  estilos, imágenes y fuentes de la propia aplicación, no deja meter las páginas en un marco de otra web ni mandar
  formularios a otra web. No hay ningún script dentro del HTML: si algún día se colara HTML en una página, su script no
  se ejecutaría.
- **Nada en la caché**: lo que ve quien ha entrado (listas, fichas, descargas) no se guarda en el navegador. En un puesto
  compartido, el siguiente no lo ve con «Atrás».
- **Cookies** solo por HTTPS, la de la sesión sin acceso desde JavaScript, y la sesión caduca a los 60 minutos sin usarla,
  al cerrar el navegador y, siempre, a las 12 horas. Las caducadas las borra de la base la limpieza diaria
  (accesos/limpiezas.py): no se quedan en ella ni en las copias.
- **Ninguna redirección a otra web**: los enlaces de «volver» solo llevan a páginas de la propia aplicación.
- **La IP de quien se conecta** solo se toma de la cabecera del proxy si la petición viene del proxy: quien llegara
  directo a la aplicación no podría hacerse pasar por otra IP.

## Las cuentas y los permisos

Cómo se entra, el bloqueo por intentos, las cuentas del dominio y los grupos están en
[Qué hace cada pieza](05-piezas.md#11-cuentas-y-entrada). Lo que importa para la seguridad:

- **Una cuenta por persona** (también las del dominio, que se crean solas con «Solo lectura»), y los permisos por
  grupo: «Solo lectura», «Uso diario» y la administración, que son pocos superusuarios. Una cuenta sin grupo no ve
  nada.
- **Cada página dice quién la ve**, y una prueba automática lo comprueba con cada grupo, página a página: una página
  nueva sin clasificar hace fallar las pruebas.
- **Contraseñas**: con Argon2, de 10 caracteres como mínimo, que no se parezcan al usuario, no sean de las más comunes
  ni solo números. Las del dominio no las guarda el inventario: las comprueba el directorio.
- **Doble factor**: además de la contraseña, un código de 6 cifras de una aplicación del móvil (TOTP), o uno de los 10
  códigos de recuperación, que solo se enseñan una vez y se guardan como huella. Vale también para las cuentas del
  dominio. Tras la contraseña buena aún no se entra: la sesión solo guarda quién es, 5 minutos. Un código malo cuenta
  como un intento fallido (el mismo bloqueo), también el que se escribe dentro para hacer otros códigos o quitarlo, y
  cada código vale una sola vez. El alta a medias es solo de la sesión que la empezó: otra sesión de la cuenta no ve su
  clave. El admin de Django no deja entrar solo con la contraseña: /admin/login/ manda a la página de entrar del
  inventario. A quien pierde el móvil se lo quita un superusuario, y queda apuntado.
- **Lo que queda apuntado**: cada cambio, con su cuenta, en el historial; cada entrada, buena o mala, con la IP y el
  navegador; y al entrar, cada uno ve cuándo fue su último acceso y los intentos fallidos desde entonces.
- **Ninguna página enseña una credencial**: ni las de los perfiles de acceso ni la de la cuenta de búsqueda del
  dominio, que solo se escriben.
- **Adónde van las credenciales de un perfil lo decide la administración.** Quien no puede ver sus claves tampoco
  puede mandarlas a un equipo suyo para leerlas (la comunidad de SNMP v2c viaja en claro; con v3, lo que viaja permite
  atacar las claves sin conexión): el perfil de una máquina o de un clúster solo lo pone, lo cambia o lo quita quien
  puede cambiar los perfiles (el formulario no deja a los demás, ni con lo que trae la URL de «Añadir» ni en
  «Dar de alta» un equipo descubierto, y la importación lo comprueba fila a fila), y cada máquina guarda su **destino
  confirmado** (su IP principal o su nombre, como lo dejó la administración). Si cambia sin ella (quien edita las
  máquinas o las IPs, el escáner, una importación), ni la lectura periódica ni «Probar» le mandan nada, la
  exportación a Nagios la deja sin su servicio SNMP, y cambiarle el perfil no lo confirma: hasta que alguien de la
  administración lo confirma en Lecturas SNMP, solo el destino que vio, y queda en
  el historial y en el registro de la aplicación ([la guía](../guia/snmp.md#quién-decide-adónde-van-las-claves)). Los
  cortafuegos de la API sin la huella de su certificado, además, solo en su IP principal de la red de dentro. Los
  clústeres que se leen por la API de Proxmox VE o vCenter no guardan un destino: van al servidor, el puerto y la
  huella de su propio perfil, que solo edita la administración (con otro servidor o de otro tipo, con una huella del
  certificado nueva o sin ninguna, el secreto se vuelve a escribir: el guardado no se manda a otro sitio ni a otro
  certificado), y nada de lo que cambian los demás en el clúster o en sus máquinas lo cambia; el perfil de un
  hipervisor no va en una máquina (la leería en su IP principal o su nombre). Al conectar, antes de mandar nada, se
  mira además la IP a la que lleva de verdad el servidor del perfil (un nombre lo resuelve el DNS): ni la del propio
  servidor ni una que no es de un equipo, y una pública solo con la huella en el perfil (abajo, «Adónde van las
  credenciales de una API»). Lo comprueban la ronda, «Probar» y `lee_snmp --cluster` por igual
  (escaner/hipervisores/ronda.prepara, descubrimiento/probar.prueba_hipervisor y, al conectar,
  escaner/api_https.Destino.comprueba_ip). Las gestiones remotas que se leen por Redfish guardan cada una su destino
  confirmado por la administración, con la huella de su certificado (abajo).
- **La aplicación entra en la base con su propia cuenta**, `aplicacion`, que no es superusuario: no puede crear bases
  ni cuentas, ni ejecutar órdenes en el contenedor de la base, ni cambiar su configuración, ni saltarse los permisos.
  Es la dueña de la base del inventario, así que las migraciones siguen cambiando las tablas. El superusuario de la
  base, `inventario`, se queda para el mantenimiento (la copia diaria, el paso de versión de PostgreSQL, vaciar la base
  para restaurar), desde dentro del contenedor de la base, y su contraseña no llega a los contenedores de la
  aplicación. Lo que la aplicación deja en la base no lo ejecuta el superusuario: los scripts consultan solo con lo de
  PostgreSQL (`search_path`), quitan lo que se haya puesto para la base y que la cuenta sea de otra, y los datos, al
  restaurar una copia y al pasar de versión, los carga la propia cuenta ([Despliegue](03-despliegue.md)).
- **El escáner entra con otra cuenta**, `escaner`, con su propia contraseña, que no es dueña de nada. Es el contenedor
  que va como root, en la red del servidor y leyendo lo que llega de la red: si alguien lo tomara, solo podría leer lo
  de la red y del inventario de equipos (nada de cuentas, sesiones, personas ni credenciales, ni cifradas) y escribir
  lo que apunta el escáner: sus avisos, lo que ve, los puertos abiertos (con lo que hay en cada uno), cuándo fue
  el último escaneo de puertos y el último amplio, de las apps encontradas solo lo que lee de
  cada web (no si está descartada o dada de alta) y cuándo ha pedido cada nombre nuevo de un puerto y, en las
  máquinas, solo el estado y cuándo se vieron. No puede
  borrar inventario ni cambiar los nombres o las notas. Esos permisos los da la aplicación al migrar
  (`nucleo/cuentas_bd.py`), y las pruebas del escáner se pasan otra vez con su cuenta, así que una tabla que le falte
  se ve antes de llegar al servidor.
- **El historial solo se puede leer y ampliar.** Sus tablas son de una tercera cuenta, `historial`, que no entra en la
  base. La aplicación y el escáner pueden leerlo y añadirle (cada cambio lo apunta la propia base), pero no cambiar ni
  borrar lo que ya está, ni vaciar o tirar sus tablas: ni un fallo de la aplicación ni alguien que la tomara puede
  borrar el rastro de lo que ha hecho. Del contexto de cada cambio (quién y por qué) se puede completar lo de la última
  hora, que es lo que hace la aplicación al guardar; lo de antes, ya no. Para migrar, el historial vuelve un momento a
  la aplicación (una columna nueva en lo que se sigue es una columna nueva en su tabla) y después vuelve a `historial`.

## El cifrado

```mermaid
flowchart LR
    navegador(["Navegador"])
    proxy["Proxy"]
    web["Aplicación"]
    db[("PostgreSQL")]
    copia[("Copia diaria")]
    directorio["Directorio<br/>del dominio"]
    lecturas["Lectura SNMP"]
    switches["Switches<br/>y routers"]
    cortafuegos["Cortafuegos"]

    navegador -->|"HTTPS: TLS 1.2 o 1.3"| proxy
    proxy -->|"HTTPS: TLS 1.3, con<br/>certificado de los dos"| web
    web -->|"red interna de Docker"| db
    web -->|"LDAPS o StartTLS,<br/>comprobando su certificado"| directorio
    lecturas -->|"SNMP v3 con cifrado<br/>(o v2c, sin cifrar)"| switches
    lecturas -->|"HTTPS, con su certificado<br/>o su huella"| cortafuegos
    db -->|"cifrada con GPG"| copia

    classDef persona fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef externo fill:#F1F3F4,stroke:#5F6368,color:#202124
    class navegador persona
    class proxy,web,lecturas app
    class db,copia datos
    class directorio,switches,cortafuegos externo
```

| Qué | Cómo se protege |
|---|---|
| Lo que viaja entre el navegador y el servidor | HTTPS con TLS 1.2 o 1.3, solo con intercambio de claves efímero y cifrado autenticado; HSTS, que se enciende en el `.env` cuando el certificado es de una CA en la que confían los navegadores |
| Lo que viaja entre el proxy y la aplicación | TLS 1.3 con certificados de una autoridad propia de cada instalación (certs-internos/, los hace y renueva actualizar.sh, y el proxy los vuelve a leer al acabar): el proxy comprueba el de la aplicación y enseña el suyo, y la aplicación no atiende a nadie sin un certificado de esa autoridad (solo lo tienen el proxy y la redirección), tampoco al servidor ni a los demás contenedores |
| Las contraseñas de las cuentas locales | Argon2: no se guardan, se guarda una huella que no se puede deshacer |
| Las credenciales de los perfiles de acceso y la de la cuenta de búsqueda del dominio | Cifradas en la base (Fernet: AES con su firma), con una clave derivada de la del `.env`. La copia de la base no lleva esa clave |
| La clave del doble factor de cada cuenta | Cifrada como las credenciales de los perfiles (Fernet, con la clave del `.env`). De los códigos de recuperación solo se guarda su huella (SHA-256 con sal) |
| Las copias de la base | Cifradas con GPG con una clave pública; la privada, para abrirlas, solo la lee root y pide una contraseña que no se guarda en el servidor |
| La conexión con el directorio | Siempre cifrada (LDAPS o StartTLS), con TLS 1.2 o más y comprobando el certificado del servidor |
| La API de los cortafuegos | HTTPS, comprobando su certificado o, si es autofirmado, su huella SHA-256; la clave va en una cabecera, nunca en la dirección |
| La API de Proxmox VE y de vCenter | Lo mismo: HTTPS con su certificado o su huella; antes de mandar nada, la IP a la que se ha llegado no puede ser del propio servidor ni una que no es de un equipo, y una pública solo con la huella en el perfil |
| SNMP | v3 con autenticación y cifrado (authPriv), lo recomendado; v2c también se puede usar, pero su comunidad viaja sin cifrar |
| Las claves de las licencias y las claves privadas de los certificados | No se guardan: el inventario solo apunta dónde están |

Entre el proxy y la aplicación también va cifrado, aunque no sale del servidor: ni el contenedor del escáner, que ve la
red del servidor, ni los demás contenedores pueden leer ese tráfico ni hablar con la aplicación saltándose el proxy (sin
el certificado del proxy, que solo tienen el proxy y la redirección, la misma imagen con la misma configuración, la
aplicación corta en el saludo). La clave de la autoridad que firma los certificados solo la lee root y no la ve ningún
contenedor.

## La red en solo lectura

**La aplicación pregunta, nunca cambia nada.** Esto es lo que sale del servidor hacia la red, y lo que no sale nunca:

```mermaid
flowchart LR
    subgraph inventario["El servidor del inventario"]
        escaner["Escáner"]
        lecturas["Lectura SNMP"]
        web["Aplicación web"]
    end
    subgraph lared["La red"]
        equipos["Los equipos de<br/>los segmentos"]
        gestion["Switches, routers<br/>y cortafuegos"]
        directorio["Directorio<br/>del dominio"]
    end
    escaner -->|"ARP, ping, DNS inverso,<br/>abrir y cerrar conexiones<br/>TCP, saludar a cada servicio,<br/>leer un certificado,<br/>pedir «/» a una web"| equipos
    lecturas -->|"SNMP: solo GET,<br/>GETNEXT y GETBULK.<br/>API: tres<br/>consultas fijas"| gestion
    web -->|"«Probar» un perfil:<br/>lo mismo"| gestion
    web -->|"comprobar un usuario<br/>y su contraseña"| directorio
    inventario --x|"nunca: SNMP SET, entrar por<br/>SSH o Telnet, contraseñas<br/>(ni las de fábrica), cambios<br/>de configuración, escribir<br/>en el directorio"| lared

    classDef app fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef externo fill:#F1F3F4,stroke:#5F6368,color:#202124
    class escaner,lecturas,web app
    class equipos,gestion,directorio externo
    linkStyle 4 stroke:#C5221F,stroke-width:2px,color:#C5221F
```

No es una promesa: está asegurado de cinco maneras, una encima de otra.

1. **El código no sabe escribir.** El cliente SNMP de la aplicación solo tiene las tres operaciones de leer; la de
   escribir (SET) no existe. A la API de los cortafuegos solo se le mandan tres consultas fijas (el sistema, las
   interfaces y la tabla ARP).
2. **Una prueba lo vigila.** Una prueba automática falla si cualquier fichero del repositorio manda un SET de SNMP o
   llama a `snmpset`.
3. **Las puertas traseras, inventariadas.** Otra prueba lee el código (sin ejecutarlo) y apunta cada sitio que puede
   abrir una conexión de red, lanzar un proceso o ejecutar código que no está escrito en el propio fichero. Cada uno
   está en una lista revisada, con su motivo; uno nuevo sin revisar hace fallar el pipeline.
4. **Las credenciales son de solo lectura.** Las guías crean en cada equipo un usuario SNMP para el inventario de solo
   lectura (una vista de lectura, v3 authPriv) que solo vale desde la IP del servidor, y en el dominio una cuenta de
   búsqueda de solo lectura. Con ellas no se puede cambiar nada, aunque se usaran desde otro programa.
5. **El cortafuegos del servidor** (con el bastionado) solo deja salir hacia la red lo que usan el escáner y la lectura
   SNMP, y nada hacia internet.

Un caso aparte es **la clave de API de un cortafuegos**: el cortafuegos no permite una clave «de solo lectura», y con
ella se podría pedir cualquier operación. Por eso va en una cuenta propia con el mínimo de permisos
([la guía](../guia/cortafuegos.md#en-el-cortafuegos-una-cuenta-solo-para-esto)), cifrada como las demás y solo en el
contenedor que la necesita.

**Adónde van las credenciales de una API** (la de los cortafuegos, la de Proxmox VE y la de vCenter). Lo decide solo
la administración, en el perfil, y se comprueba al conectar, no solo al guardar:

- **El certificado, siempre.** Sin huella en el perfil, con las autoridades del sistema; con ella, solo el de esa
  huella. Si no se puede comprobar, no se manda nada y el error dice la huella que presenta, para compararla.
- **La IP a la que se llega de verdad.** En Proxmox VE y vCenter, después de conectar y antes de mandar nada, se mira
  la IP del otro lado: si es de bucle local (el propio servidor), sin especificar, de enlace local, de multidifusión
  o reservada, no se manda nada, aunque el nombre del perfil lleve ahí por un DNS que ha cambiado. Si es una IP
  pública, solo con la huella del certificado en el perfil (como un cortafuegos sin huella, que solo se lee en una IP
  de la red de dentro): para una IP pública, cualquiera puede tener un certificado de una autoridad de confianza. Las
  pruebas, con sus servidores de mentira en 127.0.0.1, lo permiten con una función que solo usan ellas (y una prueba
  comprueba que nada de la aplicación la llama).
- **Lo guardado no va a otro sitio sin volver a escribirlo.** Al cambiar el servidor o el tipo del perfil, al añadir
  una huella o al quitarlas todas, el secreto de Proxmox VE o la contraseña de vCenter hay que volver a escribirlos; la
  clave de API de un cortafuegos, sin escribirla otra vez, se borra (y se avisa: se vuelve a obtener con la huella
  nueva). Quitar una huella de varias o cambiar el puerto no lo pide.

**Redfish** (la gestión remota de los servidores: [la guía](../guia/redfish.md)) va más allá, porque un perfil sirve
para muchas gestiones remotas y cada una tiene su certificado (normalmente autofirmado):

- **Solo a un destino confirmado por una persona.** Cada gestión remota guarda el suyo (GestionRedfish: IP y puerto,
  y la huella SHA-256 del certificado), que confirma la administración en su ficha viendo su IP, su producto y esa
  huella; solo se confirma lo que vio (si ha cambiado, no). Sin él, con otra IP o puerto o con otro perfil, no se le
  manda nada. El certificado se compara con la huella confirmada justo después del saludo TLS y antes de mandar nada
  (api_https.Sesion); si es otro, se apunta su huella (para enseñarla) y hay que volver a confirmarlo.
- **Nunca por HTTP, ni con TLS de antes, ni a una sonda.** Las que solo responden por HTTP o solo saludan con TLS 1.0
  o 1.1 (las marcadas con cifrado débil) no se pueden asignar ni leer, y con TLS 1.2 como mínimo una de esas no tiene
  saludo, así que no se le manda nada. Tampoco a las de los segmentos de las sondas (el central no se conecta ahí y
  las sondas no llevan credenciales) ni a las de una VRF.
- **Solo GET, sin sesiones**: la autenticación básica va en cada petición (no queda ninguna sesión abierta en la
  gestión remota), solo a rutas de Redfish de la misma gestión remota (un enlace a otro equipo, una URL entera o con
  «..» no se sigue; tampoco una redirección), por la misma conexión, con topes de tamaño, de miembros, de peticiones y
  de tiempo. Un 401 o un 403 no se reintenta: hasta que cambia el perfil o se pide «Leer ahora».
- **La contraseña solo se descifra en el contenedor `lecturas`** (escaner/ronda_redfish.py; una prueba comprueba que
  nada más llama a `acceso_redfish`). La web no tiene «Probar» de Redfish: «Leer ahora» solo lo pide. Nunca sale en
  un error, el historial, lo exportado ni las páginas (el `repr` del acceso no la enseña), y la cuenta de la base del
  escáner no lee la tabla de las gestiones por Redfish.

Las pruebas (escaner/tests_redfish.py) lo comprueban contra una gestión remota de mentira en 127.0.0.1, con TLS y un
certificado hecho en la prueba: sin confirmar, con otro certificado, por HTTP o con TLS 1.0 no le llega ninguna
petición; un enlace a otro servidor de mentira no le llega; todo son GET con la autenticación básica; y los topes
paran la lectura.

**Las webs de la red** ([Apps encontradas](../guia/apps-encontradas.md)) se leen con lo mínimo: un GET de «/» a los
puertos web que el escáner acaba de ver abiertos, y las redirecciones a la misma IP y a uno de esos puertos (3 como
mucho; a otro puerto, uno cerrado o el de una impresora, no se conecta). La petición la escribe el propio escáner:
sin cookies, usuarios, contraseñas ni cabeceras de autenticación, y sin proxy aunque el contenedor tuviera uno. Cada
paso espera 5 segundos como mucho y de la página se leen 256 KB como mucho. El certificado
del HTTPS no se comprueba, porque no se manda nada que proteger: solo se apunta su huella, para enlazarlo con el que ya
está en el inventario. Para ver las varias webs de un mismo servidor, cada puerto se pide también con los nombres que
se le conocen (del inventario y de su certificado), en el SNI y en Host: la conexión va siempre a la misma IP, el
nombre no se busca en el DNS, y cada nombre se comprueba antes de usarlo (lo que trae un certificado lo ha escrito
cualquiera: nada de caracteres de control, invisibles o que parezcan una IP, 253 como mucho), con un tope de unos 10
nuevos por puerto en cada pasada, por turnos (de un certificado, sus 200 primeros nombres), 30 por IP y 1000 por
pasada, y 4 a la vez por IP. A un equipo solo se le mandan los nombres que el inventario pone en él (los suyos y las
URLs de las aplicaciones desplegadas en él) y los de su propio certificado: nunca los de otra máquina ni los de una
aplicación sin desplegar, y un comodín del certificado (`*.example.org`) no se completa con ninguno, así que un equipo
que lo enseñe no se entera de los nombres de las demás webs. Y una web leída con un nombre solo cuenta como ya en el
inventario si esa aplicación está desplegada en esa máquina: una copia en otro equipo, con el mismo nombre en su
certificado, sigue por revisar. Lo que responde una web lo decide quien la controla, así que no es de fiar: se guarda
limpio y recortado (el título, el servidor, adónde redirige), sale siempre escapado, solo se enlaza si es http o https
(en otra pestaña y con `rel="noopener noreferrer"`), y el HTML de la página no se guarda, ni se ejecuta ni se muestra.
Lo mismo un certificado: sus nombres y su emisor se guardan sin caracteres de control ni invisibles, y uno que la base
no admite se salta sin parar la lectura de los demás.

**Qué es cada web** (`escaner/huellas_web.py`) sale de lo ya leído, sin pedir nada más: el título, el servidor, el
certificado, unas pistas de los primeros 16 KB del HTML después del título (de él solo se guardan claves cortas de una
lista fija, nunca el texto) y lo que vio el escaneo de puertos. Las reglas son una tabla de expresiones fijas, sin nada
que venga de la red: lo que escribe una web solo puede hacer que se clasifique mal (por eso la confianza, y nada entra
solo en el inventario por ello salvo una asociación por un nº de serie que tiene una sola máquina, que una persona
puede deshacer y no se repite). **La gestión remota de un servidor** (un iDRAC, un iLO) recibe además, solo si ya se
ha clasificado así, uno o dos GET a raíces que su fabricante documenta como públicas: `/redfish/v1/` (DMTF Redfish,
DSP0266: la raíz del servicio es lo único que se sirve sin autenticar, «para identificar el equipo») y, en un iLO,
`/xmldata?item=all` (HPE: «XML Reply», los datos para identificarlo, abierta por defecto y que se puede cerrar en el
iLO). Con lo mismo que lo demás (sin cookies, usuarios ni cabeceras de sesión; nunca un POST), 64 KB de cada una, 10 s
para todo, solo a la IP (no a la leída por un nombre) y nunca a un puerto de `NO_SE_TOCAN`. Lo que responde se lee
como datos: JSON con su tope, y XML sin DTD ni entidades (uno que las lleve no se lee). En los segmentos de una sonda
lo hace la sonda, y al informe solo van unos pocos textos con su tope (`sondas/esquema.py`).

**El TLS de antes** (`escaner/saludo_tls.py`): si el saludo de hoy no sale por lo que pide el equipo (solo TLS 1.0, un
cifrado o una clave DH que ya no se aceptan), las webs, los certificados y la identificación del puerto prueban una vez
más, en otra conexión, con un saludo que acepta lo de antes (`@SECLEVEL=0`, TLS 1.0 como mínimo, renegociación de
antes). No es menos seguro que el primero: ninguno de los dos comprueba el certificado ni confía en nada de lo que
recibe, y dentro solo va lo que ya se manda (el GET de «/», o nada para leer un certificado). Lo que cambia es que un
tercero en la red podría leer o cambiar esa conexión, que no lleva nada secreto. No se prueba si el primero falla por
no ser TLS o porque pide un certificado de cliente, ni en las lecturas con credenciales (las APIs de los cortafuegos y
los hipervisores, que comprueban su certificado). Lo que se ve así queda marcado «cifrado débil» con el aviso C: es
algo que arreglar en el equipo.

**Qué hay en cada puerto** ([la guía](../guia/escaner.md#qué-hay-en-cada-puerto)) se sabe con lo que cualquier
programa manda al conectar: escuchar el saludo, el primer paso de cada protocolo (el CPing de AJP, la cabecera de
AMQP, la petición de conexión de RDP, el SSLRequest de PostgreSQL...) y las preguntas de «¿quién eres?» que no
cambian nada (PING, version, isMaster, buildInfo, srvr, un GET de «/»). Nunca usuarios ni contraseñas, tampoco las de
fábrica: «sin contraseña» quiere decir que el servicio contesta a esas preguntas sin pedirla (Redis a PING, MongoDB a
la lista de bases solo con sus nombres, MQTT a un CONNECT sin usuario, que se cierra enseguida con DISCONNECT), no
que se haya probado ninguna. A las impresoras y a los protocolos industriales (`NO_SE_TOCAN`) no se les manda nada, y
a SMB, LDAP o Kerberos solo el saludo TLS y el GET. Con límites: 3 s por operación, 16 KB leídos por conexión, 25 s
por puerto, 20 puertos a la vez y 4 de cada IP, cada 20 horas como mucho. Lo que contesta lo escribe quien controla el
equipo: se lee con topes (de un BSON o una tabla de AMQP que dice medir más de lo que llega, lo que llega), se guarda
sin caracteres de control ni invisibles y recortado, y sale escapado. Lo que llega de otra máquina (una sonda) se
comprueba con su formato (sus campos, de su tipo y con su tope; un riesgo que no existe rechaza el informe) y se vuelve
a limpiar al recibirlo y al apuntarlo (`Identificado.de_dict`); solo de los puertos que su informe trae abiertos. El
escaneo amplio, que prueba todos los puertos, tiene su ritmo (300 conexiones por segundo, si no se cambia en Ajustes)
para no cargar la red ni sus cortafuegos.

## Las sondas

Una [sonda](02-arquitectura.md#las-sondas-de-los-segmentos-lejanos) es una máquina fuera del servidor que habla con
la aplicación. Lo que se ha hecho para que no sea una puerta de entrada:

- **Solo la sonda al central, por el proxy.** La sonda no escucha en ningún puerto y el central no se conecta nunca a
  ella; la única regla del cortafuegos es de la sonda al 443 del central. La API va por el proxy, como el resto, con
  su propia `location` (`/sondas/api/`): 30 peticiones por minuto por IP y 2 MB por petición como mucho.
- **La sonda comprueba al central antes de mandar nada**: su certificado, por la huella que se le da al instalarla o
  por la autoridad que lo firma; nunca solo con las autoridades públicas. Con otro certificado no manda el token.
- **Un token por sonda**, de 256 bits al azar (`sondas/tokens.py`): se enseña una vez, al darla de alta o al cambiarlo,
  y en la base solo queda su huella SHA-256 (con un token tan largo y al azar no hace falta un hash lento), que se
  busca por su índice y se compara otra vez en tiempo constante. Sin token, con uno que no vale o con el de una sonda
  revocada, la respuesta es la misma (401 sin nada más). Revocarla vale en el acto, y lo que tenga por apuntar se
  descarta. La API no usa la sesión ni las cookies, así que no pide el token CSRF (es lo único de la aplicación que no
  lo pide, y una prueba lo comprueba).
- **Lo que llega no es de fiar**, aunque traiga un token bueno: una configuración cada 20 segundos y 12 informes cada
  10 minutos por sonda (429), 50 sin apuntar como mucho (503), JSON comprimido con gzip de 2 MB como mucho y 16 MB sin
  comprimir (se deja de descomprimir al pasar del tope), sin claves repetidas, ni NaN, ni más anidado que el formato,
  y cada valor de su tipo y con su tope (`sondas/esquema.py`). Lo que no es del formato rechaza el informe entero, sin
  apuntar nada y sin repetir lo recibido en la respuesta ni en el registro.
- **Una sonda solo ve y solo toca lo suyo.** Su configuración solo trae lo de sus segmentos (ni credenciales, ni nada
  de otros segmentos), y de lo que manda, lo que no es de sus segmentos se quita y se cuenta («Datos descartados»): al
  recibirlo y otra vez al apuntarlo, con los segmentos de ese momento.
- **La ingesta va partida por privilegios.** La web, que tiene los secretos, solo comprueba y guarda el informe tal
  cual; lo apunta el descubrimiento con la cuenta `escaner` (que en las sondas solo puede leerlas, sin su token, y
  cambiar el estado de sus informes), con el mismo código que lo que lee el escáner: una sonda tomada puede lo mismo
  que un equipo que mintiera al escáner en sus segmentos (IPs a «Revisar», puertos, lo que hay en ellos, avisos), y
  nada más. Todo queda firmado «Sonda <nombre>» en el historial.
- **El central no se conecta a los segmentos de una sonda**: ni su escaneo de puertos (tampoco a los que ya se
  conocen abiertos), ni el amplio, ni para saber qué hay en cada puerto, ni para leer sus certificados o sus webs
  (tampoco lo que se lee sin entrar de la gestión remota de un servidor). Lo
  hace la sonda en su red, con las mismas reglas que el escáner (sin credenciales; a las impresoras y los equipos
  industriales, nada), y el central lo apunta del informe. Una prueba lo comprueba con los sockets
  (`sondas/tests_aplica.py`, `ElCentralNoSeConecta`).
- **En la sonda, lo mínimo**: solo Docker en la máquina, y un contenedor con el disco de solo lectura, sin
  capacidades salvo NET_RAW, sin ganar privilegios y sin base, clave de cifrado ni credenciales; su token, en un
  fichero solo para root. La imagen es la del central, fijada por la misma huella del registro.

Lo que no cubre: una sonda es tan de fiar como lo que ve en su red (como el escáner), y el bastionado del central
todavía no tiene una lista propia para las IPs de las sondas (van en `REDES_USUARIOS`; ver
[Limitaciones](09-limitaciones.md)).

## Los exámenes

Nada llega al servidor sin pasar por el pipeline, que prueba, examina y solo entonces publica las imágenes:

```mermaid
flowchart LR
    cambio(["Un cambio<br/>llega a main"])
    pruebas["1 · Unas 3.600 pruebas,<br/>los ajustes de producción<br/>de Django y Sonar"]
    codigo["2 · Exámenes del código:<br/>secretos, código inseguro,<br/>librerías con fallos o<br/>maliciosas, puertas<br/>traseras, configuración"]
    imagenes["3 · Construye las tres<br/>imágenes y busca en<br/>ellas fallos conocidos"]
    zap["4 · Arranca la aplicación<br/>y la ataca con OWASP ZAP"]
    veredicto{"5 · ¿Algo crítico o alto<br/>sin aceptar, o un examen<br/>que no se ha podido hacer?"}
    no["No se publica"]
    publica["6 · Publica las imágenes<br/>con su huella y su lista<br/>de componentes (SBOM)"]
    mes(["El día 1<br/>de cada mes"])
    otra["Vuelve a examinar las<br/>imágenes publicadas con<br/>los fallos del día"]

    cambio --> pruebas --> codigo --> imagenes --> zap --> veredicto
    veredicto -->|"sí"| no
    veredicto -->|"no"| publica
    mes --> otra

    classDef paso fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef pregunta fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef mal fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    classDef reloj fill:#FFF4E5,stroke:#C77700,color:#3D2400
    class pruebas,codigo,imagenes,zap,publica,otra paso
    class veredicto pregunta
    class no mal
    class cambio,mes reloj
```

| Examen | Qué busca |
|---|---|
| gitleaks | Contraseñas, claves o tokens escritos en el código o en su historia |
| bandit y semgrep | Código Python inseguro y las reglas de seguridad de Django y del OWASP Top 10 |
| pip-audit y osv-scanner | Librerías con fallos de seguridad conocidos |
| guarddog | Librerías maliciosas (paquetes que roban datos o instalan algo al instalarse) |
| Puertas traseras (prueba propia) | Cualquier sitio nuevo del código que abra conexiones, lance procesos o ejecute código escondido |
| Trivy y checkov | La configuración de las imágenes, de `compose.yaml` y del pipeline; y los fallos conocidos de cada imagen construida |
| hadolint y shellcheck | Malas prácticas en los Dockerfile y en los scripts del servidor |
| OWASP ZAP | La aplicación arrancada como en producción, examinada desde fuera, como lo haría un atacante |
| SonarQube Cloud | Calidad y seguridad del código, con su historia |

- **El veredicto es automático.** Un último paso lee todos los informes y no deja publicar si hay algo crítico o alto
  sin aceptar, o si un examen no se ha podido hacer. Lo aceptado está en una lista (`docker/seguridad/aceptados.toml`),
  cada cosa con su motivo. El informe completo queda 90 días en cada ejecución.
- **La cadena de suministro, fijada.** Las librerías de Python van con su versión exacta y la huella de cada fichero, y
  la imagen no las instala si no coinciden; las imágenes base y las acciones del pipeline, por su huella. Dependabot
  propone las nuevas una vez al mes, y pasan por los mismos exámenes.
- **Lo instalado es lo examinado.** Se publican las mismas imágenes que se han examinado, con su huella, y el servidor
  comprueba esa huella al instalarlas ([La huella de cada imagen](03-despliegue.md#la-huella-de-cada-imagen)). El
  pipeline firma la lista de las huellas (`imagenes.sha256`) con una clave guardada como secreto en GitHub y, con la
  clave pública en el servidor, `actualizar.sh` no arranca nada si la firma no es buena o si los ids del `.env` no
  son los firmados ([La firma de las huellas](../guia/huella-de-las-imagenes.md#la-firma-de-las-huellas)). La firma
  protege de los cambios después de publicar, no de quien puede escribir en el repositorio: cualquier workflow del
  repositorio puede usar ese secreto.
- **También en el PC.** Antes de unir una rama, se pasan las mismas pruebas y los mismos exámenes en local
  (`docker/local/pipeline.sh`).

Además de los exámenes, la propia batería de pruebas tiene pruebas de seguridad: que cada página pide su permiso con
cada grupo, los tokens CSRF, las redirecciones, las cabeceras, la configuración TLS del proxy, que las credenciales SNMP
no salen nunca en una respuesta ni en un error, y que las librerías e imágenes siguen fijadas por su huella.

## El ENS

El Esquema Nacional de Seguridad (RD 311/2022) pide medidas según la categoría del sistema. La tabla completa, medida a
medida, está en el [bastionado](../bastionado.md#correspondencia-con-el-ens-rd-3112022-anexo-ii); estas son las que
cubre la propia aplicación:

| Medida | Cómo la cubre la aplicación |
|---|---|
| op.acc.1 Identificación | Una cuenta por persona, también con el dominio |
| op.acc.2 y op.acc.4 Acceso y mínimo privilegio | Grupos «Solo lectura» y «Uso diario»; cada página pide su permiso; contenedores sin root; la aplicación entra en la base sin superusuario; SNMP y LDAP de solo lectura |
| op.acc.6 Autenticación | Argon2, contraseñas de 10 caracteres o más, bloqueo por intentos, tope de sesión, aviso del último acceso y doble factor en la aplicación (un código del móvil o uno de recuperación; Ajustes lo puede hacer obligatorio para los superusuarios o para todos). Doble factor para entrar en el servidor: [falta](#lo-que-falta) |
| op.exp.8 Registro de la actividad | El historial de cada cambio, escrito por la propia base, y el registro de entradas |
| op.exp.10 Protección de claves | Credenciales cifradas, el `.env` solo para root, la clave privada de las copias con contraseña y una copia fuera del servidor |
| mp.com.2 Confidencialidad | HTTPS, LDAPS y SNMP v3 con cifrado |
| mp.info.1 Datos personales | Solo los necesarios ([los datos de personas](04-modelo-de-datos.md#los-datos-de-personas)), con control de acceso |
| mp.info.6 Copias de seguridad | Diarias y cifradas ([las copias](03-despliegue.md#las-copias-de-seguridad)) |
| mp.s.2 Aplicaciones web | Proxy con TLS, cabeceras de seguridad, límite de intentos y los exámenes del pipeline |
| mp.sw.2 Aceptación y puesta en servicio | Nada se publica sin pasar las pruebas y los exámenes |

La categoría del sistema y la declaración de aplicabilidad las decide el responsable de seguridad: esta tabla es la
base para hacerla.

## Lo que falta

Lo que más mejoraría la seguridad, por orden, y por qué no está hecho todavía:

1. **Aplicar el bastionado en el servidor.** Está escrito, probado y con su guía paso a paso, y el cortafuegos del
   servidor se deshace solo si un cambio corta la conexión. Falta aplicarlo con quien administra el servidor y, en el
   cortafuegos perimetral, con quien lo administra. Es lo que pone las capas 1 y 2, los topes de memoria, las dos redes
   de los contenedores y la base sin ningún permiso.
2. **Doble factor para entrar en el servidor** (llaves físicas para SSH). El de la aplicación ya está: cada uno lo
   activa en su menú, Ajustes → Seguridad lo puede hacer obligatorio y un código malo cuenta como un intento fallido.
3. **Poner la clave de la firma de las huellas**: el pipeline ya firma `imagenes.sha256` y el servidor ya comprueba
   esa firma antes de arrancar; falta que quien administra el repositorio cree la clave (el secreto `FIRMA_IMAGENES`)
   y ponga la pública en el servidor. Para que solo `main` pueda usar la clave haría falta guardarla en un entorno de
   GitHub limitado a `main` (en un repositorio privado, según el plan). La atestación firmada de cada imagen sigue
   publicándose solo si el repositorio es público.

Con el detalle técnico, en el [bastionado](../bastionado.md#pendiente) y en
[Limitaciones y próximos pasos](09-limitaciones.md).
