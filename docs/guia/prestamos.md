# Préstamos

Un préstamo es una máquina de usuario (un portátil, un PC) o un periférico (una cámara, un micrófono) que se deja a
una persona por un tiempo. Lo prestado sigue siendo de quien era: su responsable no cambia al prestarlo ni al
devolverlo.

Están en el menú **Personas → Préstamos**, con dos atajos: **Por devolver** y **Vencidos**. Los ven los dos grupos;
prestar, cambiar, devolver y borrar, «Uso diario» y la administración (ver [Permisos y cuentas](permisos-y-cuentas.md)).

## Qué se puede prestar

- **Una máquina**, si su categoría se presta: la casilla **Se presta** de la categoría, en Catálogos → Categorías de
  máquina. Si se deja vacía, se prestan las De usuario y no las demás (servidores, comunicaciones y seguridad y dispositivos). Una máquina sin
  categoría no se presta.
- **Un periférico**, si su tipo se presta: **Se presta** del tipo, en Catálogos → Tipos de periférico (por defecto,
  sí).
- **Nada retirado.** Lo averiado sí se puede prestar.

El formulario solo ofrece lo que se puede prestar, y las personas que siguen. «Se presta» se mira al crear el préstamo
o al cambiar lo prestado: si una categoría o un tipo deja de prestarse después (o lo prestado se retira), sus
préstamos se siguen editando y devolviendo, y el formulario avisa de que ya no se presta.

## Una cosa, una vez

Cada préstamo es de una máquina o de un periférico, uno de los dos. Una misma cosa no puede estar en dos préstamos
sin devolver, ni en dos préstamos cuyos periodos se solapan: el periodo va de **Desde** a **Devuelto el**, así que uno
devuelto el día 10 y otro que empieza el 10 no se solapan. El error dice quién la tiene y desde cuándo. Tampoco puede
una persona tener dos préstamos de la misma cosa que empiezan el mismo día: si uno sobra, cámbialo o bórralo.

**Desde** vacío es hoy.

## Los estados

El estado no se escribe: se calcula.

| Estado | Cuándo |
|---|---|
| **En curso** | Sin devolver, y sin devolución prevista o con la devolución prevista para hoy o más adelante |
| **Vencido** | Sin devolver, y la devolución prevista ya pasó |
| **Devuelto** | Tiene **Devuelto el** |

La lista se ordena por el estado y se filtra con **Estado**: «Por devolver» son los en curso y los vencidos.
«Buscar» (y el buscador de arriba) encuentra un préstamo por lo prestado (la máquina: su nombre, sus números de serie y
de inventario, sus IMEI y el número y el ICCID de sus líneas móviles; el periférico: sus números y su modelo), por la
persona (nombre, login, código o correo) y por las notas (ver [Buscar](buscar.md)).

## Por devolver y vencidos

- **Por devolver**: los que no tienen Devuelto el, en curso o vencidos.
- **Vencidos**: los que ya tenían que estar devueltos.

## Devolver

El botón **Devolver**, en la ficha del préstamo y en cada fila de la lista, sale en los que están por devolver a quien
puede cambiar préstamos. Pone **Devuelto el** = hoy (o su Desde, si el préstamo empieza más adelante). No pregunta la
fecha: si fue otro día, edita el préstamo. El préstamo no se borra: queda en la lista como Devuelto y en su
historial.

## Quién lo entregó

**Entregado por** lo pone la aplicación: es la cuenta que da de alta el préstamo. No sale en el formulario, y ni
editarlo ni devolverlo lo cambian. La ficha enseña la persona de esa cuenta (su
[cuenta en el inventario](permisos-y-cuentas.md#la-cuenta-de-cada-persona)) o, si la cuenta no tiene persona, su
nombre de usuario. Si se borra la cuenta, queda vacío.

## En las fichas

Las fichas de cada máquina, periférico y persona tienen la pestaña **Préstamos**, con el número de los que están por
devolver; abre la lista con esos. Los devueltos se ven en esa lista con el filtro Estado, y la tarjeta
**Relacionado** de la ficha los cuenta todos. En una máquina o un periférico, la pestaña solo sale si se presta o si
ya tiene algún préstamo.

## Importar

Los préstamos se cargan con la plantilla **Préstamos** (ver [Importar y exportar](importar-y-exportar.md#préstamos-y-líneas-móviles)):
una fila por préstamo, con la máquina o el periférico, la persona, Desde (vacía, hoy), la devolución prevista y, si ya
se devolvió, Devuelto el. Una fila es el préstamo de su columna ID o, si no la trae, el de lo mismo prestado, la misma
persona y el mismo Desde. Las mismas reglas que en la web: lo que no se presta o está retirado, y dos préstamos de una
misma cosa a la vez, son un error de la fila. **Estado** solo sale al exportar. **Entregado por**, en una hoja suelta,
es quien importa; al importar el Excel entero, la cuenta de la celda si existe. Desde la pestaña Préstamos de una
máquina, un periférico o una persona, el botón Importar ya trae esa máquina, ese periférico o esa persona en todas las
filas.

## Borrar

No se puede borrar una máquina, un periférico ni una persona que tienen préstamos, aunque estén devueltos: se perdería
su historial. La página dice qué préstamos lo impiden. Un préstamo sí se borra, y lo prestado se queda como estaba.
