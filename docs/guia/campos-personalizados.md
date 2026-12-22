# Campos personalizados

Cada organización apunta cosas distintas: la extensión de cada persona, el modelo de tóner de cada impresora, el
centro de coste de una licencia... Un campo personalizado añade ese dato a una tabla desde la aplicación, sin
programar. Están en Administración → Campos personalizados (lo ven los superusuarios).

![Un campo personalizado de tipo lista, solo para las máquinas de la categoría Impresora](img/campo-personalizado.png)

## Cómo se crea

| Campo | Para qué |
|---|---|
| **Tabla** | En qué tabla va: máquinas, personas, licencias, segmentos, sedes... (cualquiera que tenga su página de lista) |
| **Solo para la categoría** | Opcional, en Máquinas: solo lo llevan las de esa categoría |
| **Solo para el tipo de periférico** | Opcional, en Periféricos: solo lo llevan los de ese tipo, uno del catálogo ([Tipos de periférico](perifericos.md#tipos-de-periférico)) |
| **Nombre** | Lo que sale como columna y en el formulario. No se puede repetir en la misma tabla |
| **Tipo de dato** | Texto, Texto largo, Número, Sí/no, Fecha, Lista de valores, URL o Correo |
| **Valores posibles** | Para «Lista de valores»: uno por línea |
| **Obligatorio** | Hay que rellenarlo al guardar (no vale para Sí/no) |
| **Columna en la lista** | Sale como columna en la página de su tabla |
| **Se puede filtrar** | Sale entre los filtros de la lista: el texto busca lo que contiene; la lista y el Sí/no, uno de sus valores |

El tipo impide valores equivocados: un número tiene que ser un número (como mucho 20 cifras enteras; los decimales
de más de 10 se redondean, también al importar: un 1/3 calculado en el Excel se guarda como 0,3333333333); una fecha,
una fecha; una URL, una URL.

La lista de campos personalizados se filtra por **Tabla**, **Solo para la categoría**, **Solo para el tipo de
periférico** y **Tipo de dato**: por ejemplo, los de Periféricos, o los que solo llevan los monitores. La ficha de una
categoría de máquina o de un tipo de periférico enlaza con la lista de los suyos.

## Dónde sale

- **En el formulario**, en un bloque «Campos personalizados» al final. Los de una categoría salen en las máquinas de
  esa categoría: si das de alta una máquina desde la opción de su categoría, ya salen; si eliges la categoría en el
  propio formulario, guárdala y vuelve a Editar para rellenarlos. Los de un tipo de periférico, igual, en los
  periféricos de ese tipo (desde su opción del menú «Periféricos», ya salen).
- **En la ficha**, con los demás datos.
- **En la lista**, si tiene marcado «Columna en la lista». Los de una categoría o un tipo de periférico, en la lista
  de todas las máquinas (o de todos los periféricos) y en la suya, no en la de otra categoría u otro tipo.
- **En los filtros**, si tiene marcado «Se puede filtrar».
- **En las plantillas de importación**, como una columna más al final, con su lista desplegable si es de tipo lista o
  Sí/no. Si se llama igual que otra columna de la plantilla, la suya lleva «(personalizado)» detrás.
- **En lo que se exporta**, en esa misma columna (ver [Importar y exportar](importar-y-exportar.md)).
- **En el historial**: los valores se guardan en la propia fila, así que cada cambio queda en el
  [historial](historial.md) de esa fila.

## En la plantilla

Los campos personalizados tienen su propia plantilla, «Campos personalizados», que va en el Excel entero delante de
las hojas que los usan.

| Columna | Cómo se escribe |
|---|---|
| **Tabla** (obligatoria) | Por su nombre, como sale en la lista desplegable: «Máquinas», «Periféricos», «Sedes»... Sin mirar mayúsculas ni tildes («perifericos» vale), y también por su clave de siempre («maquinas.Maquina»). Una tabla que no está en la lista es un error de la celda. Al exportar sale por su nombre |
| **Solo para la categoría** | El nombre de una categoría de máquina, que tiene que existir. Solo en Máquinas |
| **Solo para el tipo de periférico** | El nombre de un tipo del catálogo, que tiene que existir. Solo en Periféricos |
| Las demás | Como en el formulario: Nombre (obligatoria), Tipo de dato, Valores posibles (uno por línea), Obligatorio, Columna en la lista, Se puede filtrar y Comentarios |

**Cómo se reconoce cada campo:** por su tabla y su nombre, sin mirar mayúsculas, que es lo que no se puede repetir.
El mismo nombre en otra tabla es otro campo. En «Altas y cambios», una fila con la misma tabla y el mismo nombre es
ese campo aunque traiga otra categoría o otro tipo de periférico: se le cambia (y `(borrar)` lo deja para toda su
tabla). Si el nombre llega con otras mayúsculas, se guarda como viene; las filas siguen teniendo sus valores, porque
la clave interna del campo no cambia.

**Los campos de un tipo en la hoja de los periféricos.** Todos los periféricos van en una sola hoja, «Periféricos»,
con el tipo en su columna (ver [Periféricos](perifericos.md#importar-y-exportar)). Esa hoja lleva una columna por cada
campo personalizado de Periféricos: los generales y los de cada tipo; si dos tipos tienen un campo con el mismo nombre,
su columna lleva el tipo detrás, «Marco (Monitor)». La columna de un campo de un tipo nunca es obligatoria en la
cabecera: el campo solo es obligatorio en las filas nuevas de su tipo, y un valor en la fila de otro tipo es un error
de esa celda («solo es de los de tipo «Monitor»»). Al importar el Excel entero entra tal cual.

## Cambiarlo o borrarlo

- **Cambiar el nombre** no pierde nada: las filas siguen teniendo sus valores.
- Si cambias el tipo o los valores posibles, lo que ya estaba guardado no se convierte: revísalo al editar cada fila.
- **Borrarlo** lo quita del formulario, la ficha, la lista, los filtros y las plantillas.
- Al borrar una categoría de máquina o un tipo de periférico se borran también sus campos personalizados.

## Lo que no hace

Un campo personalizado guarda un dato suelto: no enlaza con otras tablas (por ejemplo, «el switch al que está
conectado» como enlace a otra máquina). Eso hay que programarlo.
