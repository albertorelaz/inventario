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
| **Solo para el tipo de periférico** | Opcional, en Periféricos: solo monitores, cámaras, micrófonos u otros |
| **Nombre** | Lo que sale como columna y en el formulario. No se puede repetir en la misma tabla |
| **Tipo de dato** | Texto, Texto largo, Número, Sí/no, Fecha, Lista de valores, URL o Correo |
| **Valores posibles** | Para «Lista de valores»: uno por línea |
| **Obligatorio** | Hay que rellenarlo al guardar (no vale para Sí/no) |
| **Columna en la lista** | Sale como columna en la página de su tabla |
| **Se puede filtrar** | Sale entre los filtros de la lista: el texto busca lo que contiene; la lista y el Sí/no, uno de sus valores |

El tipo impide valores equivocados: un número tiene que ser un número; una fecha, una fecha; una URL, una URL.

## Dónde sale

- **En el formulario**, en un bloque «Campos personalizados» al final. Los de una categoría salen en las máquinas de
  esa categoría: si das de alta una máquina desde la opción de su categoría, ya salen; si eliges la categoría en el
  propio formulario, guárdala y vuelve a Editar para rellenarlos.
- **En la ficha**, con los demás datos.
- **En la lista**, si tiene marcado «Columna en la lista».
- **En los filtros**, si tiene marcado «Se puede filtrar».
- **En las plantillas de importación**, como una columna más al final, con su lista desplegable si es de tipo lista o
  Sí/no. Si se llama igual que otra columna de la plantilla, la suya lleva «(personalizado)» detrás.
- **En lo que se exporta**, en esa misma columna (ver [Importar y exportar](importar-y-exportar.md)).
- **En el historial**: los valores se guardan en la propia fila, así que cada cambio queda en el
  [historial](historial.md) de esa fila.

## Cambiarlo o borrarlo

- **Cambiar el nombre** no pierde nada: las filas siguen teniendo sus valores.
- Si cambias el tipo o los valores posibles, lo que ya estaba guardado no se convierte: revísalo al editar cada fila.
- **Borrarlo** lo quita del formulario, la ficha, la lista, los filtros y las plantillas.
- Al borrar una categoría de máquina se borran también sus campos personalizados.

## Lo que no hace

Un campo personalizado guarda un dato suelto: no enlaza con otras tablas (por ejemplo, «el switch al que está
conectado» como enlace a otra máquina). Eso hay que programarlo.
