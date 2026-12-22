# Mapa de red

En **Conexiones → Mapa de red** se ve la red de un vistazo: cada ubicación con todo lo que tiene dentro (hipervisores
y sus máquinas virtuales, NAS, switches, cortafuegos...) y cómo se une todo. Se acerca y se aleja como un mapa, y al
acercarse se ve más: de lejos, cada ubicación con su resumen; más cerca, sus máquinas; muy cerca, cada máquina virtual
y los cables. Las redes (los segmentos: el 10.10.10.0/24, el 192.168.1.0/24...) no se dibujan de entrada: el
desplegable **Redes** resalta las máquinas de una, y la casilla **Ver redes (nivel 3)** las dibuja (ver
[Las redes](#las-redes)). Lo abre quien puede
ver los enlaces (los dos grupos), lo mismo que la [vista de cables](diagrama-de-red.md). Para ver una ubicación o una sede
en el mapa, desde su ficha: **Mapa de red → Ver en el mapa**.

Para los cables en detalle (la velocidad de cada uno, los uplinks lentos en rojo, la red alrededor de una máquina),
la **vista de cables**: el botón de arriba a la derecha o Conexiones → Vista de cables.

Para encontrar una máquina en el mapa (por su nombre, una IP, una MAC, su modelo, su número de serie...), la caja
**Buscar en el mapa**: ver [Buscar en el mapa](#buscar-en-el-mapa).

## Qué sale

- **Las ubicaciones marcadas «Mostrar en el mapa»** (todas, al principio), cada una dentro de su sede y dentro de la
  ubicación que la contiene. Una sin marcar no sale, ni nada de lo que tiene dentro (ver
  [Quitar una ubicación del mapa](#quitar-una-ubicación-del-mapa)). Las retiradas, y las de una sede retirada, no
  salen.
- **Sus máquinas**, menos las retiradas. Las virtuales van dentro de su anfitrión (el hipervisor), aunque digan otra
  ubicación; si su anfitrión no sale (está retirado, o lo deja fuera un filtro), van en su propia ubicación. Pero si su
  anfitrión está en una ubicación que no sale por «Mostrar en el mapa», tampoco salen ellas: van con él.
- **Las redes** (los segmentos) en las que tiene una IP alguna máquina del mapa: en el desplegable **Redes** y, con
  **Ver redes**, encima del mapa. Cada IP es del segmento más pequeño de su VRF que la contiene (un /24 antes que el
  /16 que lo contiene), como en el resto del inventario.
- **Los enlaces** (cables o enlaces virtuales, leídos por LLDP/CDP o apuntados a mano o por plantilla) entre dos
  máquinas del mapa, con sus puertos y su velocidad. Los que van a una máquina que no sale (en una ubicación que no
  sale o que deja fuera un filtro) no se dibujan: el panel de la que sí sale los dice, en **«Cables fuera del
  mapa»**, con la otra máquina y los puertos. Los que van a una retirada, no.
- **Las pasarelas**: las máquinas que unen segmentos, por las que pasa lo que va de un rango a otro: las que tienen
  la **puerta de enlace** de un segmento (la de su ficha, en su VRF) y los equipos de red (switches, routers,
  cortafuegos...) con IPs en dos o más segmentos. Un servidor con dos tarjetas en dos redes no lo es.
- Las máquinas **sin ubicación** (ni anfitrión con ella) no salen: con la casilla **«Con las máquinas sin
  ubicación»**, van en un recuadro aparte.

## Los iconos de cada máquina

Cada máquina sale en un cuadro del color de su tipo (verde las de usuario, azul los servidores, naranja los equipos de
red, morado los dispositivos, celeste las máquinas virtuales) con hasta tres dibujos:

- **En medio, lo que es**: el icono de su categoría, el mismo que en el menú (un PC de sobremesa, un portátil, un
  switch, una impresora...); las virtuales, el de máquina virtual. Si se sabe en qué **plataforma** funciona (Proxmox
  VE, VMware ESXi, Hyper-V, Nutanix, Kubernetes, TrueNAS, Unraid, openmediavault, pfSense, OPNsense, OpenWrt, Synology
  DSM o QNAP QTS), en medio va **su logo**, y lo que es pasa a la insignia de arriba a la izquierda: un PC de sobremesa
  con Proxmox sale con el logo de Proxmox en grande y el icono del PC arriba a la izquierda.
- **Arriba a la izquierda, su sistema operativo** (si no hay plataforma): el logo de Windows, Ubuntu, Debian, Red Hat,
  macOS, Cisco IOS, FortiOS... Sale del sistema operativo de su ficha: de su nombre o, si no se reconoce, de su
  familia (Linux, Windows...). Lo de en medio sigue siendo lo que es: con cien PCs con Windows, el mapa no se llena de
  logos de Windows.
- **Arriba a la derecha, quién la fabrica** (el fabricante de su modelo): su logo (Dell, HP, Lenovo, Cisco,
  Ubiquiti, Synology...) o, si no hay un logo que se pueda usar, sus **iniciales** en un círculo gris («APC», «HPE»).
  Un logo que ya sale no se repite: un NAS de Synology con DSM lleva el logo solo en medio. Los logos que son un
  rótulo (VMware, Lenovo, QNAP...) van en una píldora, más ancha, para que se lean.

Un grupo («NAS ×7») lleva la plataforma, el sistema operativo y el fabricante solo si son los de todas sus máquinas.
Cada logo va con el color de su marca, más claro o más oscuro si hace falta para que se vea en el tema claro y en el
oscuro.

**Cómo se sabe la plataforma.** Con lo que ya está en el inventario (no se pregunta nada a la máquina), por este
orden; manda lo primero que la nombra:

1. su clúster (solo de una máquina física, y si el clúster no está retirado: el hipervisor de un clúster de Proxmox o
   de VMware);
2. su sistema operativo («VMware ESXi 8.0», «pfSense 2.7», «Synology DSM 7.2»);
3. una aplicación desplegada en ella (si la aplicación no está retirada), o el software sobre el que va ese despliegue;
4. su software instalado («proxmox-ve», «Proxmox Backup Server»);
5. un puerto abierto que el escáner reconoce: el 8006 (Proxmox VE), el 902 (VMware) o el 2179 (Hyper-V). Solo de una
   máquina física de servidores (Servidor, Hipervisor... o aún sin categoría): un PC con VMware Workstation también
   abre el 902;
6. una web encontrada en ella: su título o lo que dice su cabecera Server («TrueNAS - nas-01», «pve-api-daemon»).

Cuenta lo que **es** la plataforma, no lo que solo la nombra: un nombre que empieza por ella («Proxmox VE 8.2»,
«proxmox-ve», «VMware ESXi 8.0») o un trozo del título de una web que es ella («pve1 - Proxmox Virtual Environment»,
«NAS01 - Synology NAS»). El de una aplicación, también: «pfSense» cuenta y «Cortafuegos pfSense» no (con ese nombre,
pon pfSense como el software sobre el que va su despliegue). No cuentan los agentes y las herramientas de las
máquinas virtuales (VMware Tools, hyperv-daemons), los clientes y los programas de escritorio (Synology Drive Client,
proxmox-backup-client, VMware Workstation o Horizon), los paquetes de un producto de Proxmox que instalan también los
otros (de Proxmox cuentan proxmox-ve, pve-manager y proxmox-backup-server), ni una web cuyo título solo la menciona
(«Wiki interna - Guía de Proxmox», «Proxmox VE | Wiki.js»; en cambio «TrueNAS - nas-docs» sí es un TrueNAS: «docs»
va dentro del nombre de la máquina). Una virtual solo es un hipervisor (Proxmox VE, ESXi, Hyper-V...) si lo dice su
sistema operativo: el resto de lo que lo nombra es de su anfitrión.

El panel de la máquina dice la plataforma y por qué: «Proxmox VE (puerto 8006 abierto)». Si no es la buena, corrige
el dato del que sale: el sistema operativo de su ficha, su software, el puerto... Si sale de una web, descártala en
**Apps encontradas**: una web descartada ya no cuenta.

Cada uno ve solo lo que puede ver: la plataforma sale solo de lo que deja ver su cuenta (los clústeres, el software
instalado, los despliegues, los puertos, las webs encontradas), y el sistema operativo, solo si puede ver las
máquinas. Sin esos permisos, en el mapa salen el icono de su categoría y el de su fabricante, sin el porqué.

La leyenda de debajo del mapa trae un ejemplo y todo lo que sale en el mapa, por grupos: los iconos de cada
categoría, las plataformas, los sistemas operativos y los fabricantes, cada uno con cuántas máquinas lo llevan. Los
logos van dentro de la aplicación (no se piden a internet) y solo sirven para reconocer cada producto: de dónde salen y
su licencia, en `conexiones/static/conexiones/iconos/LICENCIAS.md`.

## Los tres niveles al acercarse

El nivel cambia solo con el zoom (la rueda del ratón, el pellizco o los botones), y se ve en los botones **Lejos**,
**Medio** y **Cerca** de encima del mapa (pulsar uno lleva a ese nivel). Nada cambia de sitio al pasar de uno a otro:
lo de dentro aparece donde estaba lo que lo resumía.

| Nivel | Cuándo | Qué se ve |
|---|---|---|
| **Lejos** | por debajo del 50 % del tamaño real | Cada ubicación de arriba (la que está directamente en su sede) es un recuadro. Arriba, el símbolo de sus **pasarelas** (el cortafuegos, el router: lo que une redes) y de sus **hipervisores**, con su nombre y su IP (con más de seis hipervisores, uno solo: «12 hipervisores»); debajo, su nombre y su resumen: «3 hipervisores · 7 NAS · 1 firewall · 10 MV» (las categorías con más máquinas primero, también lo de las ubicaciones de dentro, y las máquinas virtuales al final). Los cables no salen. |
| **Medio** | del 50 % al 110 % | Dentro de cada ubicación, sus máquinas, cada una con su nombre, su IP principal y su fabricante y modelo. Un hipervisor es un solo nodo, con «+N MV» debajo. Varias máquinas de la misma categoría sin cables (siete NAS, veinte sobremesas) van juntas en un nodo «NAS ×7». Los equipos de red (switches, routers, cortafuegos...), las máquinas con cables y las que van solas, cada una en su nodo. |
| **Cerca** | desde el 110 % | Todo abierto: las máquinas virtuales dentro de su hipervisor, cada NAS por separado y los cables (nivel 2), con el nombre del puerto en cada punta y la velocidad en medio. En una máquina con más de tres cables, los puertos de sus puntas salen al pulsarla (si no, tapan su nombre). |

## Las redes

Una red (un segmento: un rango de IPs) no es una cosa que esté en un sitio, así que **de entrada no se dibujan**: con
diez redes, sus líneas cruzando el mapa no se entienden. Hay dos maneras de verlas:

- **Redes** (el desplegable de encima del mapa): las redes del mapa, cada una con su color, su descripción y cuántas
  máquinas del mapa tienen una IP en ella («21 máquinas»). Al elegir una **se resaltan las máquinas con una IP en
  ella** (con un halo de su color) y lo demás se atenúa; abajo a la izquierda del mapa lo dice: «Red 10.10.10.0/24 ·
  Servidores — 21 máquinas». En cada nivel, lo que se ve: de cerca, cada máquina; en el medio, la máquina, su grupo
  («NAS ×7») o el «+3 MV» del hipervisor de sus virtuales (el hipervisor no se resalta si él no está en la red); de
  lejos, el símbolo de la pasarela o del hipervisor y el recuadro de cada ubicación en la que tiene algo. **Ninguna**
  (o la × del aviso) lo quita. La red elegida va en la dirección de la página (`?red=`), como los filtros: se puede
  guardar o mandar. En el panel de una máquina, sus redes son enlaces: pulsar una la resalta.
- **Ver redes (nivel 3)** (la casilla de encima del mapa, sin marcar de entrada; el navegador la recuerda): dibuja
  cada red como una píldora **«Red 10.10.10.0/24»** (en el medio y de cerca, con su descripción y su VLAN), en una
  franja encima de todo el mapa, cada una sobre sus máquinas y sin pisar a otra ni los nombres de las sedes. Sus
  líneas (**nivel 3**, lo que se habla por IP) son finas, discontinuas y del color de su red: de lejos, de cada
  pasarela (un router o un cortafuegos con IPs en tres redes sale unido a las tres: es lo que las comunica) y, más
  claras, de cada ubicación con algo más en ella; en el medio, de cada equipo de red y cada pasarela y una por
  ubicación (con cientos de máquinas, una por máquina sería una maraña); de cerca, de cada máquina.
  - En el medio y de cerca, las píldoras suelen quedar fuera de la pantalla (están encima de todo el mapa), así que
    **cada línea lleva el nombre de su red** en una etiqueta de su color: encima de la máquina de la que sale o, si
    sale de una ubicación (en el medio), dentro de su recuadro, arriba a la derecha, que es de donde sale. De lo que
    está en más de tres redes (un cortafuegos, por ejemplo), los nombres salen al pulsarlo.
  - Con muchas redes, de lejos no se dibujan: con todo el mapa en una pantalla normal, su nombre no se leería. Lo dice
    un aviso abajo a la izquierda, y salen al acercarse (Medio o Cerca). Para ver dónde está una, **Redes**.
  - Se puede combinar con **Redes**: de la elegida se dibujan sus líneas; de las demás, sus líneas no y sus píldoras,
    atenuadas.

El filtro **Segmento** es otra cosa: deja en el mapa solo las máquinas con una IP en esa red (y vuelve a leer el
mapa); **Redes** las resalta sin quitar nada.

Los **cables** (nivel 2) son las líneas **finas, continuas y grises**, solo de cerca. Unen dos máquinas con un
enlace (un switch con un hipervisor, dos switches entre sí); las inalámbricas, punteadas.

La leyenda de debajo del mapa lo recuerda (lo de las redes dibujadas, solo con **Ver redes**), y marca el nivel en el
que se está.

## Ver los datos de algo

Pulsa cualquier cosa (una máquina, un grupo, una ubicación, una línea y, con **Ver redes**, una red) y el panel de la
derecha dice sus datos: de una máquina, su categoría, sus IPs y sus redes (cada una, un enlace que la resalta), su
plataforma y por qué (ver [Los iconos de cada máquina](#los-iconos-de-cada-máquina)), su sistema operativo, su
fabricante y modelo, su número de serie y sus MACs (a quien puede verlos), su estado, su ubicación, su anfitrión o sus
máquinas virtuales, qué redes une (si es una pasarela), cuántos cables tiene y los que van a máquinas fuera del mapa;
de un grupo, sus máquinas una a una; de una red, su VRF, su VLAN, cuántas máquinas tiene en el mapa y el enlace que
las resalta. **Abrir la ficha** lleva a la
suya (si se puede ver). Las líneas de lo pulsado se marcan más.

Para moverse: arrastrar el fondo; la rueda o el pellizco para acercar y alejar; los botones de encima (ver todo,
acercar, alejar); con el mapa seleccionado, las teclas + , - y 0 (ver todo) y Esc (cerrar el panel; con el panel
cerrado, quitar la búsqueda). **Descargar PNG** guarda el mapa entero como imagen, tal como se ve en ese nivel, de
hasta 8000 píxeles de lado (si el navegador no puede con tanto, como el de un teléfono, más pequeña).

## Buscar en el mapa

La caja **Buscar en el mapa** (debajo de los botones del mapa) busca máquinas por su nombre, una IP, una MAC, su
modelo, su fabricante, su número de serie o su categoría. Al pulsar **Intro**:

1. El mapa se aleja hasta verse entero (de lejos, si es grande). Siempre igual, desde el nivel en el que se esté:
   buscar otra vez lo mismo deja el mapa como estaba.
2. **Todas las que coinciden se ven a la vez**, con un halo amarillo, y lo demás se atenúa: no hay que ir de una en
   una.
3. Las que en ese nivel no se dibujan **salen aparte**, con su icono, su nombre y su IP, del mismo tamaño en la
   pantalla que lo demás de lejos: una máquina virtual (con el icono de máquina virtual), pegada al símbolo de su
   hipervisor; una de un grupo («NAS ×7»), suelta; las demás, en su ubicación, las de cada ubicación juntas y por
   nombre. También un hipervisor o una pasarela cuyo símbolo de lejos es tan pequeño que su nombre no se lee (en un
   mapa con muchas ubicaciones), pegado a su símbolo. De lejos, cada ubicación con algo hallado lleva un marco
   amarillo. **Se colocan en lo que se ve**, sin pisarse, sin tapar lo hallado y nunca debajo de la nota ni del
   panel: si no caben en su sitio, van al lado, con una línea fina hasta su hipervisor o su ubicación; si son muchas,
   solo con su nombre (sin la IP); y si son tantas que ni así caben (cientos), solo su icono, y la nota lo dice: «Son
   muchas para ver sus nombres: acércate o afina la búsqueda» (al acercarse, las que se ven vuelven a salir con su
   nombre). Si ni así caben (en un teléfono, o con muchos cientos), con un icono más pequeño; y si tampoco, las que
   no caben no salen, y la nota dice cuántas: «Son muchas para verlas todas: 40 no caben en la pantalla; acércate o
   afina la búsqueda» (al acercarse, salen). Al cambiar el tamaño del mapa (la ventana, o al girar el teléfono), se
   vuelven a colocar. **Al acercarse o alejarse**, mientras se mueve el zoom crecen o menguan con el mapa, y se
   vuelven a colocar para ese zoom cuando se para un momento (si cambia de nivel, en seguida). Solo salen las
   halladas: lo demás se ve como siempre, menos el texto atenuado que queda debajo de una de ellas (el resumen de
   una ubicación, el nombre de un grupo), que no se ve mientras dura la búsqueda.
4. **Pulsar una** acerca el mapa a ella, en el nivel en el que se ve (una virtual, de cerca, dentro de su hipervisor;
   un hipervisor, en el medio), y abre su panel.
5. Abajo a la izquierda (debajo del aviso de las redes que de lejos no caben, si lo hay), cuántas hay en el mapa y,
   si coinciden otras que **no salen en el mapa**, cuántas y cuáles (las 30 primeras por nombre), cada una con el
   enlace a su ficha y por qué: «ubicación oculta «Almacén»» (sin «Mostrar en el mapa» ella o una de arriba; una
   virtual va con su anfitrión: «…, la de su anfitrión»), «fuera de los filtros», «sin ubicación» (sin la casilla
   que las pide), «retirada», «ubicación retirada» o «sede retirada».

**Esc** (en la caja, o en el mapa con el panel cerrado) o la **×** la quitan, y el mapa vuelve a ser el de siempre,
sin moverse. Al volver a leerse el mapa (cada pocos minutos o al cambiar un filtro), la búsqueda sigue: se vuelve a
aplicar con lo leído.

Cómo busca:

- Sin tildes ni mayúsculas y **sin separadores**: «forti gate», «fortigate» y «Forti-Gate» encuentran FortiGate.
- Con **varias palabras, todas**, cada una en cualquiera de los campos: «globex nas», los NAS de Globex.
- Las **IPs**, todas las de cada máquina (no solo la principal): una **IP entera** («10.10.10.2») encuentra esa y
  ninguna más (no la 10.10.10.20); las **IPs, por su principio**, con un trozo: «10.10.10.», todo ese rango, y
  «10.10», todas las que empiezan así; «10.10.10.0/24», las IPs de esa red. Un número con puntos solo se busca en las
  IPs (así «10.1» no encuentra «PC-0101»); uno de hasta tres cifras («192»), en las IPs y en los textos.
- Las **MACs, escritas de cualquier forma** (00:11:22:33:44:55, 0011.2233.4455, 00-11-22-33-44-55 o sin separadores)
  y también por un trozo: con separadores, desde 4 cifras («44:55»); sin ellos, desde 6 («334455»).
- Las MACs y el número de serie, solo a quien puede verlos (las MACs, con permiso para ver las MACs; el número de
  serie, para ver las máquinas), aquí y en el panel.

Busca en los datos del mapa que ya tiene el navegador, sin preguntar al servidor; solo lo que no sale en el mapa se
pregunta aparte (llega un instante después). En un mapa de unas 575 máquinas (medido con Chromium), el mapa ya resaltado
se ve en una o dos décimas de segundo, también con cientos de halladas (con 180 a 256, entre 0,1 y 0,15 s), y la
primera búsqueda tras abrir el mapa, en unas dos décimas: lo que más tarda es volver a pintar el mapa atenuado. Con una
búsqueda puesta, al acercarse o alejarse lo sacado se mueve y cambia de tamaño sin volver a ponerse: cuando el zoom
se para, el mapa se vuelve a pintar en unas cinco centésimas (de 0,045 a 0,09 s; sin búsqueda, unas tres). Con la
rueda, eso se hace una vez, cuando el zoom lleva un momento parado, y no a cada paso.

**Con «Redes»**: no se mezclan los dos resaltados. Buscar quita la red resaltada (y `?red=` de la dirección), y elegir
una red en **Redes** (o en el panel de una máquina) quita la búsqueda. Marcar **Ver redes** con una búsqueda no la
quita: las redes y sus líneas salen atenuadas, como lo demás que no coincide.

## Los filtros

Se suman: cada uno deja menos. Uno que no vale (una sede que ya no existe, por ejemplo) se dice arriba y el mapa sale
sin él.

- **Sede**: sus ubicaciones.
- **Ubicación**: ella y las que tiene dentro (en el desplegable, solo las que salen en el mapa: ni las sin marcar ni
  las que están dentro de una sin marcar).
- **Segmento**: las máquinas con alguna IP en él (en su VRF, también en sus subsegmentos) y el anfitrión de las
  virtuales que la tienen; las ubicaciones sin nada de él no salen. Para verlas sin quitar lo demás, **Redes**.
- **Con las máquinas sin ubicación**: también ellas, en su recuadro.

La dirección de la página lleva los filtros (`?sede=`, `?ubicacion=`, `?segmento=`, `&sin_ubicacion=on`) y la red
resaltada (`&red=`): se puede guardar o mandar.

Es un mapa vivo: se vuelve a leer solo cada 5 minutos sin mover lo que se está mirando, y dice a qué hora se leyó.

## Quitar una ubicación del mapa

En la ficha de la ubicación, **Editar** y desmarca **«Mostrar en el mapa»**. Desde ese momento no sale **nada de lo
que tiene dentro**: ni ella ni sus máquinas, ni las ubicaciones de dentro (a cualquier profundidad) ni sus máquinas,
aunque estén marcadas. Para quitar un edificio entero basta con desmarcar el edificio. Sirve para lo que no aporta al
mapa: un almacén, los despachos con sus PCs.

- Las de dentro **guardan su marca**: no cambia nada en ellas. Al volver a marcar la de arriba, cada una sale o no
  según la suya (si dentro del edificio había un almacén desmarcado, sigue sin salir).
- Las máquinas virtuales van con su anfitrión: las de un hipervisor que está en una ubicación que no sale tampoco
  salen, aunque digan estar en una que sí.
- En la ficha de una ubicación de dentro, la fila **Mapa de red** dice por qué no sale: «está dentro de «Edificio B»,
  que tiene «Mostrar en el mapa» sin marcar», con el enlace a esa (la más cercana de las de arriba sin marcar).
- La lista de ubicaciones tiene la columna y el filtro **«En el mapa»** (la marca de cada una). La cifra «ubicaciones
  que no salen» de encima del mapa cuenta también las de dentro de una desmarcada, y lleva a las desmarcadas, que son
  las que hay que volver a marcar.
- En las plantillas y en el Excel de inventario es la columna **«En el mapa»** (Sí o No; vacía, Sí).
- El cambio queda en el historial de la ubicación, como cualquier otro.

## Con cientos de máquinas

El mapa se dibuja en el navegador con Cytoscape.js (va con la aplicación, no se descarga de internet). Los datos se
leen con las mismas pocas consultas sean cuantas sean las máquinas, y dónde va cada cosa se calcula una sola vez en el
servidor: al acercarse y alejarse solo se enseña y se oculta lo de cada nivel, después de que el zoom se pare un
momento. Con 500 máquinas y 50 segmentos se mueve con soltura; resaltar una red solo cambia lo que se ve, y tarda
lo que tarda el navegador en volver a dibujar el mapa, como al cambiar de nivel. Si aun así hay demasiado, filtra por
sede o desmarca «Mostrar en el mapa» en las ubicaciones que no hacen falta. Lo que el buscador necesita además (las MACs
y el número de serie de cada máquina) son unos 45 bytes por máquina (unos 26 KB con 570 máquinas; comprimido, menos de
4 KB); lo que tarda buscar, en [Buscar en el mapa](#buscar-en-el-mapa).

Los datos de ejemplo (`manage.py datos_de_ejemplo`) traen un mapa para verlo: el CPD con tres hipervisores y sus diez
máquinas virtuales, siete NAS («NAS ×7» en el nivel medio), el switch del núcleo con sus cables y el cortafuegos, que
une las redes de servidores, puestos, dispositivos y gestión; las dos plantas con sus puestos; la oficina norte, con
su red; y el almacén, con dos impresoras de reserva, que no sale en el mapa.
