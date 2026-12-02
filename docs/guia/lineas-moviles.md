# Líneas móviles

Cada línea de teléfono o de datos con su SIM: la de un móvil de la organización o la SIM de datos de un router de
respaldo. La línea no va atada al móvil: el número puede pasar a otro y la SIM se puede cambiar.

Están en el menú **Todo el inventario → Líneas móviles**. Las ven los dos grupos; añadirlas, cambiarlas y borrarlas,
«Uso diario» y la administración (ver [Permisos y cuentas](permisos-y-cuentas.md)).

## El número y la SIM

- **Número**: en formato internacional, con el prefijo del país: `+44 7700 900123`. Se escribe como venga, con
  espacios, puntos, guiones o paréntesis (`0044` delante vale por `+44`, y el `(0)` de `+44 (0)7700 900123` se
  quita), y se guarda sin espacios: `+447700900123`. Son de 8 a 15 cifras. Sin el prefijo del país es un error: la
  aplicación no puede saber de qué país es.
- **ICCID**: el nº de serie de la SIM, 19 o 20 cifras. Se puede pegar con los espacios con los que viene impreso en
  la tarjeta. No se comprueba el dígito de control: algunos operadores lo imprimen sin él.
- **Tipo de SIM**: Física (por defecto) o eSIM.
- **Extensión corta**: el número corto interno, si lo hay.

Un número solo puede estar en una línea que no está de baja, y una SIM (su ICCID), igual. Las de baja se quedan con su
número para su historial, y el número se puede dar de alta otra vez en una línea nueva.

## Los estados y la fecha de baja

| Estado | Cuándo |
|---|---|
| **Activa** | Por defecto |
| **Suspendida** | Contratada, pero sin servicio por un tiempo: la de un móvil perdido, por ejemplo |
| **Baja** | Ya no está contratada |

Al pasar una línea a Baja, la **fecha de baja** se pone sola (hoy) si está vacía; al volver de Baja a otro estado, se
vacía (la de antes queda en el historial). A una línea que se da de alta ya de baja no se le pone ninguna fecha que no
se escriba. La fecha de baja no puede ser antes de la de alta.

La lista no enseña las de baja: se ven con el filtro **Estado** (Baja, o Todas).

## Quién la usa

- **Dispositivo**: el móvil (o el router) en el que está, una máquina del inventario. Las máquinas retiradas no se
  ofrecen.
- **Persona**: quién la usa. Si se deja vacía y la línea tiene dispositivo, al guardarla se pone la responsable del
  dispositivo, si sigue en la organización. Una persona ya puesta no cambia sola, aunque cambie el dispositivo.

Si se borra el dispositivo o la persona, la línea se queda sin ellos.

## Contrato, coste y permanencia

- **Operador**: la compañía de la línea, un proveedor (Catálogos → Proveedores). Un proveedor que es el operador de
  alguna línea no se puede borrar. Un operador nuevo es un proveedor nuevo: lo da de alta la administración.
- **Tarifa** y **Contrato** (el nº de contrato o de expediente): texto libre.
- **Coste mensual**: en la moneda de [Ajustes](ajustes.md), con su separador decimal (`25,90 €`), igual en la lista,
  en la ficha y en lo que se descarga.
- **Fin de permanencia**: cuándo acaba el compromiso con el operador. La lista dice cuánto falta.

### Por renovar

El filtro **Permanencia → Por renovar** enseña las líneas que no están de baja y cuya permanencia acaba de hoy a los
**días de aviso** de Ajustes (90 por defecto; el filtro dice cuántos). En la lista, lo que falta de esas sale en
naranja. Una línea cuya permanencia ya acabó no sale: ya no tiene permanencia que renovar.

## Dónde se ven

- **La ficha de la persona**: la fila **Móvil**, detrás de Teléfono, con los números de las líneas que usa y no están
  de baja, cada uno con su extensión y enlazado a su línea. El campo Teléfono no cambia: es el fijo o la extensión.
- **Las fichas de la máquina, de la persona y del operador**: la tarjeta **Relacionado** cuenta sus líneas, también
  las de baja, y abre la lista con todas.
- **El buscador** de arriba, como «Buscar» de la lista, encuentra una línea por su número (también escrito con
  espacios, sin el «+» o con «00» delante), su ICCID, su extensión, su contrato, su tarifa, su operador, quien la usa o
  el nombre o el IMEI de su dispositivo, y enseña quién la usa y en qué equipo está. Un préstamo se encuentra también
  por el número y el ICCID de las líneas de la máquina prestada (ver [Buscar](buscar.md)).

## Importar

Las líneas se cargan con la plantilla **Líneas móviles** (ver [Importar y exportar](importar-y-exportar.md#préstamos-y-líneas-móviles)).
Una fila es la línea de su columna ID o, si no la trae, la de su número: una fila que no es de baja, la línea con ese
número que no está de baja; una de baja, la de baja con ese número y esa fecha de baja. **Para dar de baja una línea
con un fichero**, exporta la lista, cambia su Estado a Baja y súbela en «Altas y cambios» con su columna ID (la fecha
de baja se pone sola, como en la web). El operador que no existe se crea al importar, con un aviso, si quien importa
puede dar de alta proveedores. El coste, con el separador decimal de Ajustes y con la moneda o sin ella. Desde la
lista de las líneas de un dispositivo o de una persona, el botón Importar ya trae ese dispositivo o esa persona.

## Borrar

Una línea se borra sin más: lo que tenía queda en el [registro de cambios](historial.md).
