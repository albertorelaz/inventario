# Sondas

Una sonda es una máquina pequeña en un segmento al que no llega el [escáner](escaner.md) del servidor: una sede
lejana, una red detrás de un cortafuegos que no deja pasar el ARP ni el ping. Lee la red de ese segmento como la
leería el escáner (quién responde y con qué MAC, los puertos abiertos, [qué hay en cada
uno](escaner.md#qué-hay-en-cada-puerto), los nombres DNS, los certificados y las webs) y se lo manda al servidor
central por HTTPS. El central lo apunta con el mismo código que lo que lee él: las IPs nuevas a «Revisar», las MACs,
los puertos «Nuevo» y «Cerrado», lo que hay en cada puerto y sus [servicios expuestos](escaner.md#servicios-expuestos),
los accesos, los certificados, las [apps encontradas](apps-encontradas.md), la
[cola de equipos descubiertos](equipos-descubiertos.md) y los avisos.
Cada cambio queda en el [historial](historial.md), firmado «Sonda» y su nombre (por ejemplo, «Sonda Almacén»).

Se ven y se dan de alta en **Administración → Sondas**, solo la administración (los superusuarios): ningún grupo ve
esa página ([Permisos y cuentas](permisos-y-cuentas.md)).

## Cómo funciona

- **Una sonda por segmento** (o por sede: lee todos los segmentos que se le asignen y a los que llegue). Cada segmento
  es de una sonda como mucho.
- **Un segmento de una sonda no lo recorre el escáner del servidor**: ni su barrido, ni el escaneo de puertos (ni el
  amplio), ni lo que hay en cada puerto, ni sus certificados, ni sus webs, ni sus conflictos de IP. El servidor no se
  conecta a esas IPs: todo lo lee la sonda. Mientras sea suyo, lo lee ella (también si está revocada: así no se pisan).
  Al quitárselo, o al borrar la sonda, lo vuelve a recorrer el escáner del servidor. La ficha del segmento dice qué
  sonda lo escanea.
- **La sonda habla con el central, nunca al revés.** Cada pasada pide su configuración (sus segmentos, los puertos
  que se miran, cada cuánto, los nombres con los que se piden las webs y la versión que tiene que llevar) y manda lo
  que ha leído. El central no se conecta nunca a la sonda, y la sonda no escucha en ningún puerto.
- **Cada cuánto**: el barrido, cada «Minutos entre pasadas del escáner» de [Ajustes](ajustes.md#escáner) (5 si no se
  cambia); el escaneo de puertos, con la frecuencia del [escaneo de puertos](ajustes.md#escaneo-de-puertos) (cada 3
  horas si no se cambia) y sus mismos puertos, como el del servidor: los de la lista y, en cada IP, los que ya se le
  conocen abiertos (aunque no sean de la lista), para ver si se cierran.
- **Qué hay en cada puerto** lo pregunta la sonda, como el escáner del servidor y con sus mismas reglas: solo saludos y
  preguntas de «¿quién eres?», nunca usuarios ni contraseñas, y a las impresoras y los equipos industriales nada. A un
  puerto nuevo o que se acaba de abrir otra vez, en el momento; a los demás, cada 20 horas como mucho: la
  configuración le dice cuándo se identificó cada uno la última vez, así que la sonda no guarda nada. Con lo que
  reconoce elige, como el servidor, los certificados y las webs que lee (una web en un puerto raro también, un SSH en
  el 8080 no). El central lo apunta en cada puerto con su aviso «S · Servicio expuesto», igual que lo suyo.
- **Qué es cada web** también lo lee la sonda, con las mismas reglas que el servidor: las pistas de su HTML, el
  certificado que enseña, si solo saluda con el TLS de antes (se reintenta una vez con lo de antes, como en el servidor)
  y, de la gestión remota de un servidor (un iDRAC, un iLO), lo que publica sin entrar (la raíz de Redfish y el XML del
  iLO, con sus mismos topes). El informe solo lleva lo que sale de ello, recortado (nunca la página): el central lo
  clasifica, lo asocia a su máquina y da el aviso «C · Cifrado débil» sin conectarse (ver [Apps
  encontradas](apps-encontradas.md#qué-es-cada-una)).
- **El central lo apunta cada minuto**, en el contenedor `descubrimiento` (`manage.py informes_sondas`) y con la
  cuenta de la base del escáner, que solo puede escribir lo que apunta el escáner. La web solo comprueba el informe y
  lo guarda tal cual. Por eso, **sin `COMPOSE_PROFILES=descubrimiento` en el `.env` del central, los informes se quedan
  sin apuntar** («Informes por apuntar» en la lista) y, a los 50, el central deja de aceptar más.
- **Solo lo de sus segmentos.** La configuración solo trae lo de los segmentos de la sonda, y lo que la sonda mande de
  fuera de ellos (una IP o una red que no es suya) no se apunta: se quita y se cuenta en «Datos descartados».
- **La hora es la del central**: lo que manda se apunta con la hora a la que llega, no con la del reloj de la sonda.
- **Lo que no hace**: la escucha de ARP (la del escáner, siempre en marcha) solo la tiene el servidor; las lecturas
  por SNMP y por la API de los cortafuegos y de los hipervisores las hace el servidor, que es el que tiene sus
  credenciales; el [escaneo amplio](escaner.md#el-escaneo-amplio) (todos los puertos) no se hace en sus segmentos, ni
  en la sonda ni desde el servidor: ahí solo se buscan los puertos de la lista y los que ya se conocen abiertos (los
  de un escaneo importado, por ejemplo); y como el escáner, solo IPv4 y la tabla global (un segmento de un VRF no se
  le puede asignar).

## Preparar la máquina

Una máquina virtual (o física) en el segmento, con **Debian 13, 1 vCPU, 1 GB de memoria** y unos 10 GB de disco, con
una tarjeta de red en cada segmento que lea (o con rutas a ellos: entonces, como el escáner, por ping y puertos en vez
de ARP).

**En esa máquina solo hay Docker con su plugin compose.** Todo lo demás va siempre sobre Docker, dentro de la imagen
de la sonda (que es la misma que la del central): la sonda, la repetición de sus pasadas, su actualización y sus
herramientas (arp-scan, fping, ip). No se instala nada más en la máquina: ni paquetes, ni Python, ni nmap, ni
servicios propios, ni temporizadores o cron. El contenedor lleva `restart: unless-stopped`: arranca solo con la
máquina.

Instala Docker Engine y su plugin compose como dice Docker para Debian
([docs.docker.com/engine/install/debian](https://docs.docker.com/engine/install/debian/)). Tienen que responder:

```
docker version
docker compose version
```

El script de instalación no instala Docker ni nada más: si falta Docker o su plugin compose, lo dice y para sin cambiar
nada.

## Darla de alta en el central

1. **Administración → Sondas → Dar de alta.** Su nombre (el que firmará en el historial: «Sonda Almacén»), una
   descripción si quieres y sus segmentos: salen los de la tabla global, IPv4, que no agrupan otros (de uno que agrupa,
   sus subsegmentos) y que no son de otra sonda. Uno sin «Escanear» se le puede asignar, pero no lo recorre.
2. Al guardar, enseña **el token de la sonda, una sola vez**: cópialo. En la base solo queda su huella (con ella no se
   puede sacar el token); si se pierde, «Cambiar el token» da otro.
3. Enseña también la orden de instalación, con la URL de este servidor y la imagen que tiene que llevar la
   sonda (la de su `.env`: `INVENTARIO_IMAGEN` e `INVENTARIO_IMAGEN_ID`).

## La huella del certificado del central

La sonda solo habla con el central si su certificado es el que espera: por su **huella SHA-256** (lo normal) o por la
**autoridad que lo firma** (si el certificado del central lo firma la autoridad de la organización). Nunca se fía sin
más de las autoridades públicas: así nadie en medio puede hacerse pasar por el central y quedarse con el token.

La huella, en el servidor central:

```
sudo openssl x509 -in /srv/inventario/certs/inventario.crt -noout -fingerprint -sha256
```

(o la del candado del navegador, al abrir el inventario). Se escribe como venga: con «:» o sin ellos, en mayúsculas o
en minúsculas. Si se cambia el certificado del central, la huella cambia: hay que ponerla en cada sonda (ver
[Si falla](#si-falla)). Con la autoridad (`--ca`), un certificado nuevo firmado por ella vale sin tocar las sondas.

## Instalarla

1. Copia a la máquina de la sonda los ficheros de `docker/sonda` del repositorio, **de la misma versión que el
   central** (como los de `docker/servidor` al actualizar): `compose.yaml`, `instalar.sh`, `env.ejemplo` y
   `config.env.ejemplo`.
2. En esa carpeta, la orden que enseña «Dar de alta» (con la huella):

   ```
   sudo bash instalar.sh --servidor https://inventario.example.org \
     --huella 'AB:CD:…' --imagen '<INVENTARIO_IMAGEN del central>' --imagen-id '<INVENTARIO_IMAGEN_ID del central>'
   ```

   Con la autoridad en vez de la huella, `--ca autoridad.pem` (el fichero PEM de la autoridad). La sonda va en
   `/srv/sonda` (otra carpeta, con `--carpeta`).
3. El script pide el token: pégalo (no se ve al escribirlo ni queda en el historial de la consola).

Qué hace `instalar.sh`, y nada más:

1. Comprueba que están Docker y su plugin compose. Si falta algo, lo dice y para: no lo instala.
2. Comprueba lo que se le ha dicho (la URL del central, la huella o la autoridad, la imagen fijada por su huella
   del registro y el token) antes de escribir nada.
3. Deja la carpeta: `compose.yaml`, `.env` (la imagen) y `config/.env` (adónde habla, el token y la huella), este
   solo para root (600, en una carpeta 700).
4. `docker compose pull` y `docker compose up -d`.

No llama nunca a apt, a systemctl ni a crontab, ni deja nada fuera de su carpeta.

Para ver que llega al central:

```
cd /srv/sonda && sudo docker compose exec sonda python manage.py sonda --comprobar
```

Dice si llega, si el certificado es el esperado, si acepta el token y qué segmentos lee. En la lista del central, la
sonda pasa de «Aún no se ha conectado» a «Al día» en cuanto se conecta. Su registro:
`cd /srv/sonda && sudo docker compose logs --tail 50`.

### Sin acceso al registro de imágenes

Como en el servidor ([La huella de las imágenes](huella-de-las-imagenes.md)): `docker save` de la imagen del central,
`docker load` en la sonda y, en vez de `--imagen …@sha256:…`, su nombre y `--sin-descargar`:

```
sudo bash instalar.sh --servidor https://inventario.example.org --huella 'AB:CD:…' \
  --imagen <su nombre, sin @sha256:> --imagen-id '<INVENTARIO_IMAGEN_ID del central>' --sin-descargar
```

Antes de arrancarla comprueba que el id de la imagen cargada es el del central; si no, no arranca.

## El cortafuegos

**Una sola regla: de la sonda al central, TCP 443.** El central no se conecta nunca a la sonda y la sonda no escucha
en ningún puerto. Además:

- de la sonda a sus segmentos, lo mismo que el escáner del servidor: ARP, ping, los puertos del escaneo de puertos (y
  los que ya se les conocen abiertos) y, a los que encuentra abiertos, lo que hay en cada uno, sus certificados y sus
  webs;
- de la sonda al DNS, si el central se escribe por su nombre (o con su IP: `--servidor https://192.0.2.20`) y para el
  DNS inverso de las IPs que ve;
- al instalarla y al actualizarla, de la sonda al registro de imágenes (TCP 443), o nada si la imagen llega con
  `docker load`.

**Con el [bastionado](../bastionado.md) del central**, el 443 solo entra desde las redes de los usuarios
(`REDES_USUARIOS` de `/etc/bastionado/bastionado.conf`). Hasta que el bastionado tenga su propia lista para las
sondas, hay que añadir ahí la IP de cada sonda (con /32) y volver a lanzar `aplica_bastionado.sh`; en el cortafuegos
perimetral, la regla de la sonda al central, TCP 443. El bastionado es del servidor central: la máquina de la sonda no
lo lleva (solo tiene Docker, y la sonda no escucha en ningún puerto).

## Actualizar

Cuando se actualiza el central (su `INVENTARIO_IMAGEN` e `INVENTARIO_IMAGEN_ID` cambian), la lista de Sondas enseña
«Otra: actualízala» en las que llevan la de antes, y su registro lo dice en cada pasada. En la máquina de la sonda,
con los ficheros de `docker/sonda` de esa versión:

```
cd /srv/sonda && sudo bash instalar.sh --imagen '<la INVENTARIO_IMAGEN nueva>' --imagen-id '<la INVENTARIO_IMAGEN_ID nueva>'
```

Lo demás (el token, el central y la huella) se queda como estaba. El script descarga la imagen (`docker compose pull`)
y rehace el contenedor (`docker compose up -d`).

No se actualiza sola: para eso el contenedor tendría que poder mandar a Docker, y quien manda a Docker es root en la
máquina. Una sonda con otra versión sigue funcionando mientras el formato de sus informes sea el mismo; si no lo es, el
central los rechaza («Rechazados») hasta que se actualice. **Primero el central y después las sondas**: un central al
día acepta los informes de las sondas que aún no lo están (lo que les falta es opcional), pero uno sin actualizar
rechaza lo que mandan las que ya lo están (lo de qué es cada web).

## Cambiar el token, revocarla y borrarla

En la ficha de la sonda (Administración → Sondas):

- **Cambiar el token**: el de ahora deja de valer en el acto y enseña otro, una sola vez. En la sonda:
  `cd /srv/sonda && sudo bash instalar.sh --token` (pide el nuevo). También vuelve a valer una sonda revocada.
- **Revocar**: su token deja de valer en el acto (el central le contesta como a un token que no existe) y lo que tenga
  por apuntar se descarta. **Sus segmentos siguen siendo suyos**: el escáner del servidor no los recorre hasta que se
  los quites («Editar») o la borres. Es lo que hay que hacer si se pierde o se roba la máquina de la sonda.
- **Borrar**: se borran la sonda y sus informes, y sus segmentos los vuelve a recorrer el escáner del servidor. Lo que
  ya apuntó (las IPs, los puertos, el historial) se queda.

Para pararla en la máquina: `cd /srv/sonda && sudo docker compose down`.

## Lo que se ve en el central

La lista de **Administración → Sondas**, por sonda:

| Columna | Qué es |
|---|---|
| Estado | **Al día**; **Aún no se ha conectado**; **Sin noticias** (nada en 30 minutos: la máquina, la red o el cortafuegos); **Con errores** (un informe que no se ha podido apuntar en los últimos 7 días: su error, en la ficha); **Informes por apuntar** (el descubrimiento del central aún no los ha apuntado); **Revocada** |
| Segmentos | Los que lee |
| Última conexión | Cuándo habló con el central por última vez, y desde qué IP |
| Versión | La imagen que lleva: «La del servidor» o «Otra: actualízala» |
| Último informe | Cuándo llegó el último |
| Por apuntar | Los que aún no ha apuntado el descubrimiento |
| Datos descartados | Lo que ha mandado de fuera de sus segmentos en los últimos 7 días (no se apunta) |
| Rechazados | Informes que no eran del formato (y el motivo del último) |
| Errores | Informes que no se han podido apuntar en los últimos 7 días |

Su ficha enseña además sus últimos 25 informes, con lo que ha apuntado cada uno. Los informes se borran a los 30 días
(la [limpieza diaria](comprobacion-de-datos.md#la-limpieza-diaria)); lo que apuntaron se queda. En la ficha del
segmento, «Lo escanea la sonda …», y en sus pestañas (Histórico, Avisos, Cambios del escáner) lo de la sonda, como lo
del escáner; en el historial, firmado «Sonda» y su nombre.

## Seguridad

- **El token**: 256 bits al azar, que se enseñan una vez y no se guardan (solo su huella SHA-256, que se compara en
  tiempo constante). Sin token, con uno que no vale o con el de una sonda revocada, el central contesta lo mismo (401,
  sin nada más).
- **Lo que acepta el central**: una configuración cada 20 segundos y 12 informes cada 10 minutos por sonda, de 2 MB
  comprimidos como mucho (también lo corta el proxy, con su propio tope de peticiones), en un formato fijo: lo que no
  es del formato se rechaza entero, sin apuntar nada. Solo lo de sus segmentos. Lo que dice que hay en cada puerto,
  con sus campos y sus topes (un riesgo que no existe rechaza el informe), limpio otra vez al llegar, y solo de los
  puertos que el informe trae abiertos.
- **La sonda no tiene nada que robar del central**: ni la base de datos, ni la clave de cifrado, ni credenciales SNMP o
  de API. Solo su token, en `config/.env` (solo para root). Su contenedor no escribe en ningún sitio más que en `/tmp`,
  y solo tiene el permiso de mandar paquetes de red (NET_RAW, para el ARP y el ping).
- **Lo peor que puede hacer una sonda comprometida** (o quien tenga su token) es mandar datos falsos de sus propios
  segmentos: IPs a «Revisar», puertos, lo que hay en ellos, avisos. Nunca de otros segmentos, y nunca cambia lo que solo cambia una persona
  (el escáner nunca borra ni libera una IP). Revócala y revisa su historial (firmado con su nombre).
- **Lo apunta el descubrimiento, con la cuenta del escáner**, que solo puede escribir lo que apunta el escáner: un fallo
  al apuntar un informe no puede tocar el resto del inventario.

## Si falla

Lo que dice la sonda está en su registro (`cd /srv/sonda && sudo docker compose logs --tail 50`) y en
`docker compose exec sonda python manage.py sonda --comprobar`.

| Lo que dice | Qué pasa |
|---|---|
| Falta Docker en esta máquina / Falta el plugin compose de Docker | `instalar.sh` no instala nada: instala Docker con su plugin compose ([Preparar la máquina](#preparar-la-máquina)) y vuelve a lanzarlo |
| el certificado del central no es el esperado | El central tiene otro certificado (renovado) o alguien se hace pasar por él. Comprueba la huella en el central ([La huella del certificado del central](#la-huella-del-certificado-del-central)) y, si es la suya, `sudo bash instalar.sh --huella '<la nueva>'` en la sonda |
| no se puede comprobar el certificado del central con la autoridad de INVENTARIO_SONDA_CA | El certificado del central no lo firma esa autoridad, o no es para el nombre de `--servidor` |
| el central no acepta el token | Revocada, o el token no es el último: «Cambiar el token» en el central y `sudo bash instalar.sh --token` en la sonda |
| no se puede hablar con el central … no responde | El cortafuegos: de la sonda al central, TCP 443 (con el bastionado del central, la IP de la sonda en `REDES_USUARIOS`). También la URL de `--servidor` |
| el central pide que espere (429) | Demasiadas peticiones: la sonda vuelve a probar sola, más tarde |
| el central pide que espere (503) | Tiene demasiados informes sin apuntar: el descubrimiento del central no está en marcha (`COMPOSE_PROFILES=descubrimiento`) |
| Esta sonda no lleva la misma imagen que el central | [Actualizar](#actualizar) |
| «Sin noticias» en la lista | La sonda no habla con el central: la máquina, `sudo docker compose ps` en `/srv/sonda`, su registro y el cortafuegos |
| «Datos descartados» | Ha mandado IPs o redes que no son de sus segmentos: se le han quitado segmentos entre su configuración y su informe (normal, una vez) o su tarjeta de red está en otra red |
| «Rechazados» | Informes que no son del formato: una sonda de otra versión ([Actualizar](#actualizar)) o algo que no es una sonda con su token (revócala) |
| Aviso «La sonda … no ve bien la red …» | Como el del escáner: la tarjeta de la sonda en ese segmento, o que arp-scan no puede leerlo |
