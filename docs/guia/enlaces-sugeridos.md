# Enlaces sugeridos

En **Conexiones → Enlaces sugeridos** salen los cables que seguramente hay y no están apuntados: un PC y un switch
sin gestionar en el mismo aula, una máquina que la tabla de MACs de un switch ve sola en un puerto, un puerto cuya
descripción nombra un equipo... Cada sugerencia dice a qué equipo y a qué puerto iría, por qué y lo segura que es.
Nada se apunta solo: quien puede crear enlaces (el grupo «Uso diario» y los administradores) la crea, la ajusta antes
o la descarta. Los de «Solo lectura» la ven, sin botones.

También salen en la ficha de cada máquina (la tarjeta «Enlaces sugeridos», si tiene alguna, con los mismos botones)
y en Inicio, en «Pendientes» («Enlaces sugeridos por revisar»).

## Por qué sale cada una

| Motivo | Cuándo | Confianza |
|---|---|---|
| Tabla de MACs | Un switch ve la MAC de la máquina en un puerto que no es enlace y ninguna de otra máquina del inventario. | Alta. Media si en ese puerto también se ven MACs que no son de nadie: puede haber un teléfono o un switch pequeño en medio. |
| Descripción del puerto | La descripción de un puerto (la que tiene en el equipo) nombra la máquina: «pc-aula3-01 (profesor)», o el nombre corto de «srv-web.example.org». Los nombres de menos de 3 letras y los que llevan dos máquinas no se buscan. | Alta. Media si la nombran varios puertos o si el puerto nombra varias máquinas. |
| Varias máquinas en un puerto | Un switch ve en un mismo puerto las MACs de varias máquinas: hay algo en medio. Si una de ellas es un switch, ese switch va a ese puerto. Si no, y la mayoría están en una ubicación con un switch sin tabla de MACs, ese switch va a ese puerto y las máquinas de esa ubicación, a él. | Media. Baja si en esa ubicación hay varios switches así (entonces solo sale el cable del puerto, uno por switch). |
| Misma ubicación | La máquina no se ve en ninguna tabla de MACs y está en la misma ubicación que un switch sin tabla de MACs. | Media si es el único switch así de la ubicación. Baja si hay varios, o si no hay ninguno y está en la ubicación de encima. |

Un mismo cable que sale por varios motivos es una sola sugerencia, con todos sus porqués y la confianza del mejor.

- **Un switch sin tabla de MACs** es uno de categoría Switch (o con su icono) del que no se ha leído ninguna tabla de
  MACs: sin gestionar, o que no se lee por [SNMP](snmp.md). Los que sí tienen tabla no se sugieren por la ubicación:
  si la máquina estuviera enchufada en uno, se vería.
- **De cada MAC cuenta lo que se ve hoy**: la vista más reciente en un puerto que no es enlace, como «Conectada a» en
  la ficha. La tabla ARP de un router no cuenta: dice su puerto, no el del switch.
- **No salen** las máquinas retiradas ni las virtuales (no van con cable), dos equipos que ya tienen un enlace entre
  ellos, un puerto que ya está en un enlace ni lo descartado. Por la ubicación o detrás de un switch, tampoco las
  máquinas que ya tienen algún enlace: ya se sabe dónde van.

Para que salgan más y mejores: apunta la ubicación de las máquinas y de los switches, las MACs de las máquinas y los
switches sin gestionar (aunque no tengan IP), y pon descripciones a los puertos en los equipos.

## Qué se hace con cada una

- **Crear**: da de alta el enlace tal cual (la máquina, el equipo y su puerto, si se sabe), con origen «Sugerencia
  aceptada». Como uno a mano, no se borra solo. En su historial queda quién lo creó y por qué motivo.
- **Ajustar**: abre el formulario de un enlace nuevo ya relleno, para cambiar algo antes (el puerto de la máquina, el
  medio). Lo que se guarda así es un enlace a mano.
- **Descartar**: no vuelve a salir por ese motivo. Si más adelante sale por otro (su MAC se ve en ese puerto, cuando
  antes solo estaban en la misma ubicación), vuelve. «Volver a sacarlas», arriba, quita todos los descartes.

Con las casillas se crean o se descartan varias a la vez («Crear los marcados», «Descartar los marcados»). Antes de
crear cada una se vuelve a comprobar: si otra persona ya ha creado ese enlace o su puerto ya está en otro, no se crea
y se dice por qué.

Los filtros de arriba eligen por nombre de la máquina o del switch, por confianza y por motivo. Salen las 300
primeras; con más, hay que filtrar.
