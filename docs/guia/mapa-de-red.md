# Mapa de red

En **Conexiones → Mapa de red** se ve la red de un vistazo: cada ubicación con todo lo que tiene dentro (hipervisores
y sus máquinas virtuales, NAS, switches, cortafuegos...), los segmentos (los rangos de red: el 10.10.10.0/24, el
192.168.1.0/24...) y cómo se une todo. Se acerca y se aleja como un mapa, y al acercarse se ve más: de lejos, cada
ubicación con su resumen; más cerca, sus máquinas; muy cerca, cada máquina virtual y los cables. Lo abre quien puede
ver los enlaces (los dos grupos), lo mismo que la [vista de cables](diagrama-de-red.md). Para ver una ubicación o una sede
en el mapa, desde su ficha: **Mapa de red → Ver en el mapa**.

Para los cables en detalle (la velocidad de cada uno, los uplinks lentos en rojo, la red alrededor de una máquina),
la **vista de cables**: el botón de arriba a la derecha o Conexiones → Vista de cables.

## Qué sale

- **Las ubicaciones marcadas «Mostrar en el mapa»** (todas, al principio), cada una dentro de su sede y dentro de la
  ubicación que la contiene. Una sin marcar no sale, ni nada de lo que tiene dentro (ver
  [Quitar una ubicación del mapa](#quitar-una-ubicación-del-mapa)). Las retiradas, y las de una sede retirada, no
  salen.
- **Sus máquinas**, menos las retiradas. Las virtuales van dentro de su anfitrión (el hipervisor), aunque digan otra
  ubicación; si su anfitrión no sale (está retirado, o lo deja fuera un filtro), van en su propia ubicación. Pero si su
  anfitrión está en una ubicación que no sale por «Mostrar en el mapa», tampoco salen ellas: van con él.
- **Los segmentos** en los que tiene una IP alguna máquina del mapa, encima de la sede en la que más máquinas tienen.
  Cada IP es del segmento más pequeño de su VRF que la contiene (un /24 antes que el /16 que lo contiene), como en el
  resto del inventario.
- **Los enlaces** (cables o enlaces virtuales, leídos por LLDP/CDP o apuntados a mano o por plantilla) entre dos
  máquinas del mapa, con sus puertos y su velocidad. Los que van a una máquina que no sale (en una ubicación que no
  sale o que deja fuera un filtro) no se dibujan: el panel de la que sí sale los dice, en **«Cables fuera del
  mapa»**, con la otra máquina y los puertos. Los que van a una retirada, no.
- **Las pasarelas**: las máquinas que unen segmentos, por las que pasa lo que va de un rango a otro: las que tienen
  la **puerta de enlace** de un segmento (la de su ficha, en su VRF) y los equipos de red (switches, routers,
  cortafuegos...) con IPs en dos o más segmentos. Un servidor con dos tarjetas en dos redes no lo es.
- Las máquinas **sin ubicación** (ni anfitrión con ella) no salen: con la casilla **«Con las máquinas sin
  ubicación»**, van en un recuadro aparte.

## Los tres niveles al acercarse

El nivel cambia solo con el zoom (la rueda del ratón, el pellizco o los botones), y se ve en los botones **Lejos**,
**Medio** y **Cerca** de encima del mapa (pulsar uno lleva a ese nivel). Nada cambia de sitio al pasar de uno a otro:
lo de dentro aparece donde estaba lo que lo resumía.

| Nivel | Cuándo | Qué se ve |
|---|---|---|
| **Lejos** | por debajo del 50 % del tamaño real | Cada ubicación de arriba (la que está directamente en su sede) es un recuadro. Arriba, el símbolo de sus **pasarelas** (el cortafuegos, el router) y de sus **hipervisores**, con su nombre y su IP (con más de seis hipervisores, uno solo: «12 hipervisores»); debajo, su nombre y su resumen: «3 hipervisores · 7 NAS · 1 firewall · 10 MV» (las categorías con más máquinas primero, también lo de las ubicaciones de dentro, y las máquinas virtuales al final). Encima, los segmentos, con su red. Una línea gruesa y discontinua, del color del segmento, une cada pasarela con cada segmento en el que está; otra más fina y más clara, cada ubicación con cada segmento en el que tiene algo más (más gruesa cuantas más máquinas). Los cables no salen. |
| **Medio** | del 50 % al 110 % | Dentro de cada ubicación, sus máquinas, cada una con su nombre, su IP principal y su fabricante y modelo. Un hipervisor es un solo nodo, con «+N MV» debajo. Varias máquinas de la misma categoría sin cables (siete NAS, veinte sobremesas) van juntas en un nodo «NAS ×7». Los equipos de red (switches, routers, cortafuegos...), las máquinas con cables y las que van solas, cada una en su nodo. Cada equipo de red y cada pasarela, con una línea discontinua a cada segmento de sus IPs; lo demás de una ubicación, con una sola por segmento, desde su recuadro (con cientos de máquinas, una por máquina sería una maraña). |
| **Cerca** | desde el 110 % | Todo abierto: las máquinas virtuales dentro de su hipervisor, cada NAS por separado, las líneas de cada máquina a sus segmentos (más claras) y los cables (nivel 2), con el nombre del puerto en cada punta y la velocidad en medio. En una máquina con más de tres cables, los puertos de sus puntas salen al pulsarla (si no, tapan su nombre). |

## Nivel 3 y nivel 2

- **Nivel 3 (IP)**: las líneas **discontinuas y del color de su segmento**. Unen una máquina con un segmento en el
  que tiene una IP: lo que se habla por IP. Un router o un cortafuegos con IPs en tres segmentos sale unido a los
  tres: es lo que comunica unos con otros, y por eso se ve ya de lejos.
- **Nivel 2 (cables)**: las líneas **finas, continuas y grises**, solo de cerca. Unen dos máquinas con un enlace
  (un switch con un hipervisor, dos switches entre sí); las inalámbricas, punteadas.

La leyenda de debajo del mapa lo recuerda, y marca el nivel en el que se está.

## Ver los datos de algo

Pulsa cualquier cosa (una máquina, un grupo, un segmento, una ubicación, una línea) y el panel de la derecha dice
sus datos: de una máquina, su categoría, sus IPs y sus segmentos, su fabricante y modelo, su estado, su ubicación, su
anfitrión o sus máquinas virtuales, qué segmentos une (si es una pasarela), cuántos cables tiene y los que van
a máquinas fuera del mapa; de un grupo, sus máquinas una a una; de un segmento, su
VRF, su VLAN y cuántas máquinas tiene en el mapa. **Abrir la ficha** lleva a la suya (si se puede ver). Las líneas
de lo pulsado se marcan más.

Para moverse: arrastrar el fondo; la rueda o el pellizco para acercar y alejar; los botones de encima (ver todo,
acercar, alejar); con el mapa seleccionado, las teclas + , - y 0 (ver todo) y Esc (cerrar el panel).
**Descargar PNG** guarda el mapa entero como imagen, tal como se ve en ese nivel.

## Los filtros

Se suman: cada uno deja menos. Uno que no vale (una sede que ya no existe, por ejemplo) se dice arriba y el mapa sale
sin él.

- **Sede**: sus ubicaciones.
- **Ubicación**: ella y las que tiene dentro (en el desplegable, solo las que salen en el mapa: ni las sin marcar ni
  las que están dentro de una sin marcar).
- **Segmento**: las máquinas con alguna IP en él (en su VRF, también en sus subsegmentos) y el anfitrión de las
  virtuales que la tienen; las ubicaciones sin nada de él no salen.
- **Con las máquinas sin ubicación**: también ellas, en su recuadro.

La dirección de la página lleva los filtros (`?sede=`, `?ubicacion=`, `?segmento=`, `&sin_ubicacion=on`): se puede
guardar o mandar.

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
momento. Con 500 máquinas y 50 segmentos se mueve con soltura. Si aun así hay demasiado, filtra por sede o desmarca
«Mostrar en el mapa» en las ubicaciones que no hacen falta.

Los datos de ejemplo (`manage.py datos_de_ejemplo`) traen un mapa para verlo: el CPD con tres hipervisores y sus diez
máquinas virtuales, siete NAS («NAS ×7» en el nivel medio), el switch del núcleo con sus cables y el cortafuegos, que
une los segmentos de servidores, puestos y dispositivos; las dos plantas con sus puestos; la oficina norte; y el
almacén, con dos impresoras de reserva, que no sale en el mapa.
