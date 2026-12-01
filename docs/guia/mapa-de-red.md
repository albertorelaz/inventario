# Mapa de red

En **Conexiones → Mapa de red** se ve la red de un vistazo: cada ubicación con todo lo que tiene dentro (hipervisores
y sus máquinas virtuales, NAS, switches, cortafuegos...), los segmentos (los rangos de red: el 10.10.10.0/24, el
192.168.1.0/24...) y cómo se une todo. Se acerca y se aleja como un mapa, y al acercarse se ve más: de lejos, cada
ubicación con su resumen; más cerca, sus máquinas; muy cerca, cada máquina virtual y los cables. Lo abre quien puede
ver los enlaces (los dos grupos), lo mismo que la [vista de cables](diagrama-de-red.md).

Para los cables en detalle (la velocidad de cada uno, los uplinks lentos en rojo, la red alrededor de una máquina),
la **vista de cables**: el botón de arriba a la derecha o Conexiones → Vista de cables.

## Qué sale

- **Las ubicaciones marcadas «Mostrar en el mapa»** (todas, al principio), cada una dentro de su sede y dentro de la
  ubicación que la contiene. Las retiradas, y las de una sede retirada, no salen.
- **Sus máquinas**, menos las retiradas. Las virtuales van dentro de su anfitrión (el hipervisor), aunque digan otra
  ubicación; si su anfitrión no sale, van en su propia ubicación.
- **Los segmentos** en los que tiene una IP alguna máquina del mapa, encima de la sede en la que más máquinas tienen.
  Cada IP es del segmento más pequeño de su VRF que la contiene (un /24 antes que el /16 que lo contiene), como en el
  resto del inventario.
- **Los enlaces** (cables o enlaces virtuales, leídos por LLDP/CDP o apuntados a mano o por plantilla) entre dos
  máquinas del mapa, con sus puertos y su velocidad.
- Las máquinas **sin ubicación** (ni anfitrión con ella) no salen: con la casilla **«Con las máquinas sin
  ubicación»**, van en un recuadro aparte.

## Los tres niveles al acercarse

El nivel cambia solo con el zoom (la rueda del ratón, el pellizco o los botones), y se ve en los botones **Lejos**,
**Medio** y **Cerca** de encima del mapa (pulsar uno lleva a ese nivel). Nada cambia de sitio al pasar de uno a otro:
lo de dentro aparece donde estaba lo que lo resumía.

| Nivel | Cuándo | Qué se ve |
|---|---|---|
| **Lejos** | por debajo del 50 % del tamaño real | Cada ubicación de arriba (la que está directamente en su sede) es un recuadro con su nombre y su resumen: «3 hipervisores · 7 NAS · 1 firewall · 10 MV» (las categorías con más máquinas primero, también lo de las ubicaciones de dentro, y las máquinas virtuales al final). Encima, los segmentos, con su red. Una línea gruesa y discontinua, del color del segmento, une cada ubicación con cada segmento en el que tiene algo (más gruesa cuantas más máquinas). Los cables no salen. |
| **Medio** | del 50 % al 110 % | Dentro de cada ubicación, sus máquinas, cada una con su nombre, su IP principal y su fabricante y modelo. Un hipervisor es un solo nodo, con el recuadro de sus virtuales vacío y «+N MV» en el centro. Varias máquinas de la misma categoría sin cables (siete NAS, veinte sobremesas) van juntas en un nodo «NAS ×7». Los equipos de red (switches, routers, cortafuegos...), las máquinas con cables y las que van solas, cada una en su nodo. Una línea discontinua une cada nodo con los segmentos de sus IPs (la de un grupo o un hipervisor, por todo lo que tiene). |
| **Cerca** | desde el 110 % | Todo abierto: las máquinas virtuales dentro de su hipervisor, cada NAS por separado y los cables (nivel 2), con el nombre del puerto en cada punta y la velocidad en medio. Las líneas a los segmentos siguen, más claras. |

## Nivel 3 y nivel 2

- **Nivel 3 (IP)**: las líneas **discontinuas y del color de su segmento**. Unen una máquina con un segmento en el
  que tiene una IP: lo que se habla por IP. Un router o un cortafuegos con IPs en tres segmentos sale unido a los
  tres: es lo que comunica unos con otros.
- **Nivel 2 (cables)**: las líneas **finas, continuas y grises**, solo de cerca. Unen dos máquinas con un enlace
  (un switch con un hipervisor, dos switches entre sí); las inalámbricas, punteadas.

La leyenda de debajo del mapa lo recuerda, y marca el nivel en el que se está.

## Ver los datos de algo

Pulsa cualquier cosa (una máquina, un grupo, un segmento, una ubicación, una línea) y el panel de la derecha dice
sus datos: de una máquina, su categoría, sus IPs y sus segmentos, su fabricante y modelo, su estado, su ubicación, su
anfitrión o sus máquinas virtuales y cuántos cables tiene; de un grupo, sus máquinas una a una; de un segmento, su
VRF, su VLAN y cuántas máquinas tiene en el mapa. **Abrir la ficha** lleva a la suya (si se puede ver). Las líneas
de lo pulsado se marcan más.

Para moverse: arrastrar el fondo; la rueda o el pellizco para acercar y alejar; los botones de encima (ver todo,
acercar, alejar); con el mapa seleccionado, las teclas + , - y 0 (ver todo) y Esc (cerrar el panel).
**Descargar PNG** guarda el mapa entero como imagen, tal como se ve en ese nivel.

## Los filtros

Se suman: cada uno deja menos. Uno que no vale (una sede que ya no existe, por ejemplo) se dice arriba y el mapa sale
sin él.

- **Sede**: sus ubicaciones.
- **Ubicación**: ella y las que tiene dentro (en el desplegable, solo las que salen en el mapa).
- **Segmento**: las máquinas con alguna IP en él (en su VRF, también en sus subsegmentos) y el anfitrión de las
  virtuales que la tienen; las ubicaciones sin nada de él no salen.
- **Con las máquinas sin ubicación**: también ellas, en su recuadro.

La dirección de la página lleva los filtros (`?sede=`, `?ubicacion=`, `?segmento=`, `&sin_ubicacion=on`): se puede
guardar o mandar.

Es un mapa vivo: se vuelve a leer solo cada 5 minutos sin mover lo que se está mirando, y dice a qué hora se leyó.

## Quitar una ubicación del mapa

En la ficha de la ubicación, **Editar** y desmarca **«Mostrar en el mapa»**. Desde ese momento no salen ni ella ni sus
máquinas; las ubicaciones de dentro que sigan marcadas salen igual, en la de más arriba que salga (o directamente en
la sede). Sirve para lo que no aporta al mapa: un almacén, los despachos con sus PCs.

- La lista de ubicaciones tiene la columna y el filtro **«En el mapa»**; la cifra «ubicaciones que no salen» de
  encima del mapa lleva a las desmarcadas.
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
almacén, que no sale en el mapa.
