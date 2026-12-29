# 7. Operación

**Casi todo va solo: el escáner, la lectura de los equipos de red, la cola de las importaciones, la limpieza diaria y
la copia diaria. A mano quedan pocas cosas: revisar lo pendiente, actualizar cuando se publica una versión y comprobar
de vez en cuando que las copias se pueden abrir. Si algo se para, la propia aplicación lo enseña.**

Este apartado es para quien cuida la instalación: qué pasa, cuándo y qué mirar. Los pasos con todo detalle están en la
[guía de uso](../guia/README.md), y cómo está montado el servidor, en [Cómo está desplegado](03-despliegue.md).

## Lo que va solo

```mermaid
flowchart LR
    subgraph desc["Contenedor descubrimiento"]
        escucha["Escucha de ARP<br/>siempre"]
        escaner["Escáner<br/>cada 5 minutos"]
        puertos["Puertos, certificados<br/>y webs cada 3 horas"]
    end
    subgraph lect["Contenedor lecturas"]
        snmp["Lectura SNMP y API<br/>cada 60 minutos"]
    end
    subgraph tar["Contenedor tareas"]
        cola["Cola de importaciones<br/>siempre, una cada vez"]
        limpieza["Limpieza diaria<br/>00:00 UTC"]
    end
    subgraph sistema["El propio servidor"]
        copia["Copia diaria<br/>02:30"]
    end
    subgraph github["GitHub"]
        mes["Nuevo examen de<br/>las imágenes publicadas<br/>el día 1 de cada mes"]
    end

    ips["IPs, avisos,<br/>equipos descubiertos<br/>y apps encontradas"]
    red["Puertos, MACs, vecinos<br/>y ARP de los equipos de red"]
    excel["Los Excel grandes,<br/>revisados e importados"]
    viejo["Lo que ya no sirve,<br/>borrado"]
    copias[("Copias cifradas<br/>de 30 días")]
    informe["Informe de seguridad"]

    escucha --> ips
    escaner --> ips
    puertos --> ips
    snmp --> red
    cola --> excel
    limpieza --> viejo
    copia --> copias
    mes --> informe

    classDef auto fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef datos fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef externo fill:#F1F3F4,stroke:#5F6368,color:#202124
    class escucha,escaner,puertos,snmp,cola,limpieza,copia auto
    class ips,red,excel,viejo,copias,informe datos
    class mes externo
```

Los minutos y las horas son los de siempre: los de los escaneos y la lectura SNMP se cambian en Ajustes.

| Qué | Cuándo | Lo lanza | Si falla |
|---|---|---|---|
| Escucha de ARP (lo que anuncian los equipos de los segmentos del servidor) | Siempre | `descubrimiento` | Se vuelve a lanzar sola |
| Escáner: ping y ARP de cada segmento | Cada 5 minutos, en punto (de 1 a 60) | `descubrimiento` | Lo apunta en su registro y la siguiente pasada va a su hora. Si no pasa en tres plazos seguidos, la página del escáner lo dice en rojo |
| Escaneo de puertos, con lo que hay en cada puerto, el certificado de los puertos TLS, el nombre DNS de cada IP y la página de inicio de los puertos web (las apps encontradas) | Cada 3 horas (cada hora, 6 horas, cada día o cada semana) | `descubrimiento` | Igual que el escáner. Si falla la identificación, la lectura de los certificados o la de las webs, los puertos quedan guardados igual |
| Escaneo amplio: todos los puertos TCP, a su ritmo (no en los segmentos de una sonda) | Apagado; si se enciende en Ajustes, cada día, cada semana o cada 30 días (se mira cada hora) | `descubrimiento` | Igual que el de puertos. Como apunta cuándo empezó, uno que se para a medias no vuelve a empezar hasta que vuelva a tocar: se lanza a mano con `puertos --amplio --ya` |
| Los informes de las [sondas](02-arquitectura.md#las-sondas-de-los-segmentos-lejanos): apuntar lo que han leído en sus segmentos | Cada minuto, 20 como mucho cada vez | `descubrimiento` (`informes_sondas`) | Ese informe queda «Error», con el motivo, en la ficha de su sonda; los demás se apuntan igual |
| Las sondas: su barrido y su escaneo de puertos (con lo que hay en cada puerto, sus certificados y sus webs), en sus segmentos | Como el escáner y el escaneo de puertos del servidor (los de Ajustes); lo que hay en cada puerto, cada 20 horas como mucho (uno nuevo o reabierto, en el momento) | Cada sonda, en su máquina (`manage.py sonda`, siempre en marcha: `restart: unless-stopped`) | Lo dice en su registro y vuelve a probar, cada vez más despacio; en el central, «Sin noticias» a los 30 minutos |
| Lectura de los equipos de red, por SNMP o por la API del cortafuegos | Cada 60 minutos (de 5 a 1.440), 8 equipos a la vez y 300 segundos como mucho cada uno | `lecturas` | Ese equipo queda «con error» en Lecturas SNMP, con el motivo; los demás se leen igual |
| Cola de las importaciones grandes, «Sobrescribir» y «Fusionar» | Siempre, una cada vez | `tareas` | Su tarea queda «Ha fallado» o «Interrumpida», sin nada guardado a medias |
| Limpieza diaria | 00:00 UTC | `tareas` (con un candado: nunca van dos a la vez, aunque se lance a mano) | Se deshace solo la que falla; las demás se hacen igual |
| Copia de la base | Cada día a las 02:30; si el servidor estaba apagado, al arrancar | El servidor (`inventario-copia.timer`, de systemd) | Una copia vacía o que no es de PostgreSQL da error y no se guarda |
| Nuevo examen de las imágenes publicadas, con los fallos conocidos ese día | El día 1 de cada mes | El pipeline, en GitHub | El informe lo dice |
| Las versiones nuevas de las librerías | Una vez al mes | Dependabot, en GitHub | Pasan por las mismas pruebas y exámenes que cualquier cambio |

No hay que programar nada con cron ni lanzar nada a mano para que esto ocurra: lo dejan en marcha `compose.yaml` y
`actualizar.sh`. Sin el perfil `descubrimiento` en el `.env` no arrancan ni el escáner ni la lectura SNMP: el
inventario funciona igual, pero solo con lo que se escribe o se importa.

## Lo que se hace a mano

| Cuándo | Qué | Dónde |
|---|---|---|
| Cada día o cada semana | Mirar **«Pendientes» en Inicio**: IPs a revisar, candidatas a liberar, conflictos, equipos descubiertos, apps encontradas, licencias, certificados, garantías y líneas por renovar, préstamos vencidos y software sin soporte. Y los avisos sin revisar del escáner | Inicio y la página del escáner ([El escáner](../guia/escaner.md)) |
| Cuando se publica una versión | Actualizar; y antes, si el examen mensual ha encontrado fallos en las imágenes | [Actualizar y volver atrás](#actualizar-y-volver-atrás) |
| Cada mes | Comprobar que la copia diaria se hace y que alguien se la lleva fuera del servidor | `systemctl list-timers inventario-copia.timer` ([Copias de seguridad](../guia/copias.md)) |
| Recomendado: cada tres meses | Probar que una copia se abre y se carga, en una instalación de prueba | [Restaurar una copia](../guia/copias.md#restaurar-una-copia) |
| De vez en cuando | La comprobación de datos: lo que no cuadra (filas con notas de la migración, proveedores que no usa nada...) | Administración → Comprobación de datos ([guía](../guia/comprobacion-de-datos.md)) |
| Cuando alguien llega o se va | Su cuenta y su grupo. Con el dominio, la cuenta se crea sola con «Solo lectura» y la edición la da la administración | [Permisos y cuentas](../guia/permisos-y-cuentas.md) |
| Al añadir un switch, un router o un cortafuegos | Su perfil de acceso, con «Probar» antes de guardarlo | [SNMP](../guia/snmp.md) y [Cortafuegos](../guia/cortafuegos.md) |
| Antes de que caduque | El certificado HTTPS del servidor: sus dos ficheros en `certs/` y reiniciar el proxy | [Instalar](../guia/instalar.md#antes-de-instalar) |

Los certificados entre el proxy y la aplicación (`certs-internos/`) no se renuevan a mano: cada `actualizar.sh`
renueva los que caducan en menos de 60 días (duran dos años). Si pasara casi ese tiempo sin actualizar, basta con
lanzarlo. Al acabar, el proxy siempre vuelve a leer los suyos (sin cortar nada). Si alguna vez la web da 502 y
`docker compose logs proxy` dice «upstream SSL certificate verify error», lanza `actualizar.sh`: rehace lo que falte
o haya quedado a medias y el proxy los vuelve a leer.

El certificado del propio servidor también avisa en «Certificados por renovar» si está en el inventario: el escaneo
de puertos lo apunta solo cuando el servidor está en un segmento que se escanea.

## Actualizar y volver atrás

Cada versión que publica el pipeline lleva sus imágenes con su huella y los ficheros del servidor de esa misma
versión. Actualizar es poner esas tres cosas en el servidor y lanzar un script; volver atrás, poner las de antes:

```mermaid
flowchart TD
    publicada(["El pipeline publica<br/>una versión"])
    ficheros["1 · Los ficheros de<br/>docker/servidor<br/>de esa versión"]
    lineas["2 · En el .env, sus<br/>líneas INVENTARIO_*<br/>(de imagenes.sha256)"]
    script["3 · actualizar.sh: copia<br/>la base, comprueba la<br/>huella, migra y arranca"]
    huella{"¿La huella es<br/>la del .env?"}
    para["No sigue:<br/>todo como estaba"]
    bien{"¿Va bien?"}
    listo(["Listo"])
    pg{"¿Ha cambiado la versión<br/>de PostgreSQL?"}
    atras1["Ficheros y líneas de antes,<br/>y actualizar.sh: arranca la<br/>base de antes, que no se tocó"]
    atras2["Ficheros y líneas de antes,<br/>y cargar la copia que hizo<br/>actualizar.sh antes de empezar"]

    publicada --> ficheros --> lineas --> script --> huella
    huella -->|"no"| para
    huella -->|"sí"| bien
    bien -->|"sí"| listo
    bien -->|"no"| pg
    pg -->|"sí"| atras1
    pg -->|"no"| atras2

    classDef paso fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef pregunta fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef atras fill:#FFF4E5,stroke:#C77700,color:#3D2400
    classDef mal fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    class ficheros,lineas,script paso
    class huella,bien,pg pregunta
    class atras1,atras2 atras
    class para mal
```

- **Lo que hace `actualizar.sh`**, paso a paso, en [Cómo está desplegado](03-despliegue.md#actualizar); cómo
  prepararlo, en la [guía](../guia/instalar.md#actualizar). Sin internet en el servidor, las imágenes se llevan en un
  fichero y se cargan con `docker load` ([La huella de las imágenes](../guia/huella-de-las-imagenes.md)).
- **La lectura SNMP, en pausa si se quiere**: con `--lecturas-en-pausa` arranca todo menos ella, para ver antes lo
  que hará (`lee_snmp --simular`) y arrancarla después.
- **Las sondas, después**: cada una sigue con su imagen hasta que se vuelve a lanzar su `instalar.sh` con la nueva
  (`--imagen` y `--imagen-id`, las líneas del `.env` del central); la lista de Sondas avisa de las que no la llevan
  ([la guía](../guia/sondas.md#actualizar)).
- **Volver atrás pierde lo hecho después de actualizar**, en los dos casos: por eso conviene decidirlo pronto.
- **Nunca** se vuelve solo a las imágenes de antes con la base ya migrada, ni se deshacen migraciones a mano: el código
  de antes no conoce lo que la base tiene de más, y alguna migración deshecha pierde datos sin avisar
  ([Volver atrás](../guia/instalar.md#volver-atrás)).

## Cómo se ve que va bien

| Dónde | Qué dice |
|---|---|
| La página del **Escáner** | «Escáner funcionando» en verde, o «El escáner no ha pasado en los últimos 15 minutos» en rojo; la última pasada; cómo ve cada segmento y cuándo fue su última pasada buena; los avisos sin revisar |
| **Lecturas SNMP** | Cada switch, router o cortafuegos con su última lectura y la última buena, su estado («con error», «aviso de configuración») y lo que trajo: puertos, MACs, vecinos, ARP |
| **Inicio** | Lo pendiente, con cuántos hay de cada cosa |
| La lista de **importaciones** | Cada importación «Sin importar», «Importada» o «Descartada» y, si va por la cola, cómo va su tarea: «En cola», «En marcha», «Hecha», «Ha fallado» o «Interrumpida» |
| El **registro de cambios** | Todo lo que ha cambiado y quién: una persona, el escáner, una importación o la limpieza diaria |
| En el servidor | `docker compose ps`: cada contenedor en marcha y, la base y la web, «sanos» (con el bastionado, también el proxy y el descubrimiento); `docker compose logs <contenedor>`: lo que ha dicho; `systemctl list-timers inventario-copia.timer`: la última copia y la siguiente |

Con el [bastionado](../bastionado.md), además, los registros del servidor y de los contenedores salen al servidor de
registros de la organización, y el sistema de monitorización puede preguntar al servidor (el ping y el puerto de su
agente).

## Qué hacer si falla

Si la web no abre, por este orden:

```mermaid
flowchart TD
    no(["La web no abre"])
    ps{"sudo docker compose ps<br/>¿todos en marcha<br/>y sanos?"}
    logs["sudo docker compose logs<br/>del que falla: el error<br/>dice qué le pasa"]
    cert{"¿El navegador habla<br/>del certificado?"}
    renovar["Caducado o cambiado:<br/>los dos ficheros de certs/<br/>y reiniciar el proxy"]
    red["La red: que los cortafuegos<br/>dejen llegar al 443 desde<br/>la red de los usuarios"]

    no --> ps
    ps -->|"no"| logs
    ps -->|"sí"| cert
    cert -->|"sí"| renovar
    cert -->|"no"| red

    classDef mal fill:#FDECEA,stroke:#C5221F,color:#3C0A08
    classDef pregunta fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef paso fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    class no mal
    class ps,cert pregunta
    class logs,renovar,red paso
```

Lo demás:

| Lo que se ve | Lo primero que mirar | Qué hacer |
|---|---|---|
| «El escáner no ha pasado...» | `docker compose ps`: ¿está en marcha `descubrimiento`? | `docker compose logs descubrimiento`; si no está, el perfil `descubrimiento` en el `.env` y `actualizar.sh` |
| Un segmento en el que no responde nadie | Cómo lo ve el escáner, en su página | Que los cortafuegos dejen pasar desde el servidor el ping y las conexiones del escaneo ([bastionado](../bastionado.md#1-cortafuegos-perimetral)) |
| Una sonda «Sin noticias» o «Informes por apuntar» | Administración → Sondas; en la sonda, `docker compose logs` | Sin noticias: la máquina de la sonda y el cortafuegos de la sonda al 443 del central. Por apuntar: el descubrimiento del central ([la guía](../guia/sondas.md#si-falla)) |
| Un equipo de red «con error» | El motivo, en Lecturas SNMP; y «Probar» en su perfil de acceso | Las credenciales, la lista de acceso del equipo (que deje la IP del servidor) y los cortafuegos (UDP 161, o el 443 de la API) ([SNMP](../guia/snmp.md)) |
| Una importación con filas con error, o «Interrumpida» | Su página, con cada error y su fila | Corregir el Excel y volver a subirlo. Las filas con error no se guardaron (con el Excel global, ninguna) y las que sí, salen como «ya está» |
| Alguien no puede entrar | ¿Se ha equivocado de contraseña muchas veces? | El bloqueo se quita solo a los 15 minutos. Con el dominio, «Probar conexión» en Ajustes → Dominio |
| No hay copia de anoche | `journalctl -u inventario-copia.service` | Lo que diga; lanzarla otra vez con `systemctl start inventario-copia.service` |
| El disco se llena | `/root/backups` y los volúmenes de Docker | Las copias diarias se borran solas a los 30 días, pero las de antes de actualizar no: borrar las que ya no hagan falta. Tras un cambio de versión de PostgreSQL, `actualizar.sh` dice cómo borrar la base de antes |
| Se ha perdido el `.env` | La copia del `.env` guardada fuera del servidor | Sin ella, la base se carga entera, pero las credenciales de los perfiles de acceso y la de la cuenta del dominio hay que volver a escribirlas: no se pueden descifrar |
| Se ha perdido la clave privada de las copias o su contraseña | — | Las copias hechas con ella ya no se pueden abrir. Crear otra clave y hacer una copia en seguida ([la guía](../guia/copias.md#si-se-pierde-la-clave-o-la-contraseña)) |

Por eso, fuera del servidor tiene que haber siempre tres cosas: **las copias**, **la clave privada de las copias (con
su contraseña aparte)** y **una copia del `.env` y de `certs/`**. Con las tres, un servidor nuevo se monta desde cero
([En un servidor nuevo](../guia/copias.md#en-un-servidor-nuevo)).
