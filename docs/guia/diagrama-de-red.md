# Vista de cables

En **Conexiones → Vista de cables** se ve la red física: cada equipo, los cables que lo unen a los demás, con la
velocidad de cada uno, y dónde está cada cosa (agrupado por su ubicación). Cada equipo, cada puerto y cada cable
enlazan a su ficha. Lo abre quien puede ver los enlaces (los dos grupos).

Para ver la red de un vistazo (las ubicaciones con todo lo que tienen, los segmentos y cómo se unen, con más detalle
al acercarse), el [mapa de red](mapa-de-red.md): Conexiones → Mapa de red, o el botón de arriba a la derecha.

## De dónde sale

- **Los cables son los enlaces** (Conexiones → Enlaces): los que lee el SNMP de lo que anuncian los equipos por
  LLDP/CDP, los dados de alta a mano (en la lista o en la pestaña Enlaces de cada equipo) y los importados con la
  plantilla «Enlaces» ([Importar y exportar](importar-y-exportar.md)) y los [enlaces sugeridos](enlaces-sugeridos.md)
  que alguien ha aceptado. Un equipo sale en el dibujo si es un extremo de algún enlace.
- **Las velocidades salen de los puertos** de cada punta (Conexiones → Puertos): las del SNMP o las de la columna
  «Velocidad (Mb/s)» de la plantilla «Puertos». La de un cable es la menor de las de sus dos puertos; un cable sin
  puertos apuntados no tiene velocidad.

Es un mapa vivo: la página se vuelve a leer sola cada 5 minutos, dice a qué hora se leyó y, en cada cable que llega
por LLDP/CDP, cuándo se vio por última vez (en su title y en la lista).

## Cómo se lee

- **Desde el centro de la red.** Cada trozo de la red empieza arriba por el equipo del centro (el que queda al quitar,
  una y otra vez, los equipos con un solo cable), y debajo van, por capas, los que están a uno, dos o más cables de
  él.
- **Las hojas, juntas.** Cuando 3 o más equipos cuelgan solo de un mismo equipo (puntos de acceso, hipervisores...),
  van en una lista bajo él, en columnas de 12, con el puerto de cada punta y la velocidad de su cable. Así cientos de
  puntos de acceso no estiran el dibujo.
- **Por ubicación.** Cada ubicación es un recuadro con su nombre y su ruta («Sede central › CPD › Rack 1»), dentro
  del de la ubicación que la contiene, con sus equipos dentro; los cables entre ubicaciones cruzan de un recuadro a
  otro. Una máquina virtual sin ubicación va en la de su anfitrión. Los equipos sin ubicación van en el recuadro «Sin
  ubicación» (también cuando no tiene ubicación ninguno de la sección).
- **Lo que no cabe a lo ancho, en bandas.** Cuando una capa es demasiado ancha (cientos de switches de acceso bajo el
  mismo núcleo, o en la misma aula), se parte en bandas, una debajo de otra, cada una con lo que cuelga de sus
  equipos: el dibujo sale más o menos cuadrado en vez de en una tira. Los cables que bajan a una banda van juntos, a
  la derecha, por un tronco, y cada uno sale hacia su equipo justo encima de él.
- **El color de cada equipo es el de su estado** (Activa en verde, Apagada en gris...), el mismo que en la lista de
  las máquinas; la leyenda de debajo dice cuántos hay de cada uno. Cada caja dice su nombre, su categoría y su IP, y
  cuántos puertos tiene y cuántos están conectados; su title, el resto (sede, ubicación, modelo...).
- **El icono de cada equipo**, a la izquierda de su caja, como en el
  [mapa de red](mapa-de-red.md#los-iconos-de-cada-máquina): en medio, lo que es (el icono de su categoría) o, si se sabe, el logo de su **plataforma** (Proxmox VE, VMware
  ESXi, Hyper-V, TrueNAS, pfSense, OPNsense, Synology DSM...), y entonces lo que es va arriba a la izquierda; arriba a
  la izquierda, si no hay plataforma, el logo de su **sistema operativo** (Windows, Ubuntu, Debian, Cisco IOS...); y
  arriba a la derecha, el logo de quien lo fabrica o, si no hay logo, sus **iniciales** («APC», «HPE»). En las listas
  de las hojas, solo lo de en medio, y si el logo de su plataforma es un rótulo (VMware, Synology, QNAP), que ahí no
  se leería, el icono de su categoría. Un icono propio de una categoría que no va dibujado sale con el de su tipo.
  La plataforma sale, por este orden, de su clúster (de una máquina física, no retirado), de su sistema operativo,
  de una aplicación desplegada en ella (no retirada), de su software instalado, de un puerto abierto que el escáner
  reconoce (el 8006 de Proxmox, el 902 de VMware, el 2179 de Hyper-V; solo de una física de servidores o aún sin
  categoría) o de una web encontrada en ella y no descartada (su título o su cabecera Server): manda lo primero que
  es la plataforma, no lo que solo la nombra (un cliente, el agente de una virtual, una wiki que habla de ella; ver
  [cómo se sabe la plataforma](mapa-de-red.md#los-iconos-de-cada-máquina)). Su title dice cuál y por qué:
  «Plataforma: Proxmox VE (puerto 8006 abierto)», y también su sistema operativo; cada uno, solo si su cuenta puede
  ver de dónde sale. La tarjeta **«Los iconos»**, debajo de las secciones, trae un ejemplo y lo que va dibujado, con
  cuántos equipos lo llevan (lo de una sección con demasiados equipos para dibujarla, no).
- **El grosor y la etiqueta, según la velocidad**: más fino por debajo de 1G, «1G», «10G» más grueso y «40G o más»
  el que más; un cable sin velocidad, fino y tenue. Los nombres largos de los puertos salen abreviados junto a cada
  punta (GigabitEthernet1/0/1 → Gi1/0/1); el nombre tal como lo da el equipo, en su title y en la lista.
- **El medio**: la fibra en azul, el cobre en gris, lo inalámbrico a trazos y lo virtual punteado.
- **El uplink a 100 Mb/s o menos, en rojo.** Un uplink es un cable entre dos equipos de red (switch, router,
  firewall, punto de acceso...: [Categorías y menú](categorias-y-menu.md)) o con un puerto marcado «Es enlace (a
  mano)». Lo normal ahí es 1G o más: suele ser un cable o un puerto que ha negociado menos. Arriba, un aviso los
  enumera. Un hipervisor o una impresora a 100 Mb/s no se destaca. Si las dos puntas dicen velocidades distintas, lo
  dicen su title y la lista, sin destacarlo.
- **Los puertos caídos**: un cable con un puerto Desconectado o Deshabilitado sale con un trazo tenue y, en la lista,
  «puerto caído».
- **Lo atenuado** (más claro y con el borde a trazos) es un vecino que no entra en lo pedido y se dibuja para ver
  adónde va el cable, con el motivo en su tercera línea: «Otra sede: Oficina norte», «Fuera de Planta 1», «Fuera del
  segmento» o «A más de 2 saltos».

Debajo de cada dibujo, **«La misma red como lista»**: cada enlace con sus dos equipos, sus puertos, la velocidad, el
medio, de dónde llegó y cuándo se vio. Es lo que lee un lector de pantalla y lo que se recorre con el teclado.

## Una sección por sede

Sin filtros, sale una sección por sede, por orden alfabético, y «Sin sede» al final. La sede de cada máquina es la
suya o, si no tiene, la de su ubicación, la de su anfitrión o la de la ubicación de este: la misma que usa el filtro
Sede de las máquinas. Un cable entre dos sedes sale en las dos secciones, con el otro extremo atenuado.

## Los filtros

Se suman: cada uno deja menos. Uno que no vale (una sede que ya no existe, por ejemplo) se dice arriba y el diagrama
sale sin él.

- **Sede**: solo esa sección.
- **Ubicación**: lo de esa ubicación y lo de las que tiene dentro.
- **Segmento**: las máquinas con alguna IP en él (en su VRF, también en sus subsegmentos) y, si tiene VLAN, las que
  tienen un puerto en esa VLAN, de acceso o permitida en un troncal. Si el segmento tiene sede, solo las de esa sede.
- **Alrededor de una máquina**: ella y lo que está a 1, 2, 3 o 4 cables de ella (2, si no se dice). Se abre desde la
  pestaña **«Cables»** de la ficha de cada máquina con algún enlace; ella va arriba y marcada.
- **Con las retiradas**: las máquinas retiradas no salen (arriba se dice cuántos enlaces quedan sin dibujar por
  ellas); con la casilla, salen, y su title lo dice.

La dirección de la página lleva los filtros (`?sede=`, `?ubicacion=`, `?segmento=`, `?maquina=` con `&saltos=`, y
`&retiradas=on`): se puede guardar o mandar.

## Equipos de red sin enlaces

Debajo de los dibujos, la tarjeta **«Equipos de red sin enlaces»** enumera los switches, routers, firewalls y puntos
de acceso que no son extremo de ningún enlace dibujado, con sus puertos: son los que faltan por cablear en el
inventario (o por leer con el SNMP). Sigue los filtros de sede, ubicación y segmento.

## Con muchos equipos

- **Acercar, alejar, ajustar al ancho y tamaño real**, con los botones de encima de cada dibujo, con Ctrl y la rueda
  del ratón o, con el dibujo seleccionado, con las teclas + , - y 0.
- **Arrastrar** el fondo del dibujo con el ratón lo mueve.
- **Buscar en el diagrama**: escribe un nombre (sin importar las mayúsculas); el equipo se centra y se marca. Intro
  otra vez pasa al siguiente que se llama igual.
- Al pasar el ratón por un equipo (o al llegar a él con el teclado), se atenúa todo lo que no está unido a él.
- **Un tope de 1.000 equipos por sección.** Una sección con más no se dibuja: lo dice, pide filtrar por segmento o
  mirar alrededor de una máquina, y abre su lista, que sí sale.
- Al imprimir (desde el navegador), sale el dibujo entero, al ancho de la página, sin los botones.

## Lo que no hace

- **No dibuja cada PC ni cada impresora por su MAC vista**: eso es «Conectada a», en la ficha de cada máquina (el
  switch y el puerto en que se ha visto). Dibujarlos haría ilegible una red de cientos de equipos. Una máquina sale
  en el diagrama si tiene un enlace apuntado.
- No se exporta como imagen ni como PDF: se imprime desde el navegador.

Los datos de ejemplo (`manage.py datos_de_ejemplo`) traen una red para verlo: el núcleo (sw-core) con los dos switches
de planta, uno a 10G por fibra y otro a 100 Mb/s (el uplink en rojo), los tres hipervisores y el cortafuegos en una
lista bajo el núcleo, un punto de acceso en cada planta y sw-norte, en la otra sede, sin enlaces.
