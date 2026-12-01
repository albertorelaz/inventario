# Comprobar la conversión de una base con datos

Las migraciones que van detrás de las iniciales (`maquinas` 0005-0016, `perifericos` 0003-0007, `nucleo` 0003,
`personas` 0003, `importacion` 0002, `escaner` 0003-0004 y `prestamos` 0001-0002) cambian la forma de los datos de una
base que ya los tiene: estados de máquina que desaparecen, memoria y disco en MB, la CPU, el sistema operativo y el
tipo de periférico del catálogo, el software y «Credenciales admin OK» a los comentarios, las asignaciones de personas
a máquinas al responsable, el usuario de un periférico a su responsable, las pulgadas, la resolución y las conexiones a
campos personalizados, los nombres y números repetidos... Cada una dice en su cabecera qué hace y cómo queda lo que
cambia (con una nota «(migración)» en los comentarios, que lista la comprobación de datos).

Esta carpeta lo comprueba de punta a punta, con una base inventada:

1. Con el código de las migraciones iniciales (el que había antes de convertir): `migrate`, `datos_de_ejemplo` y
   [filas_extra.py](filas_extra.py), filas inventadas que cubren cada campo que se convierte (una máquina en cada
   estado que desaparece, memoria y disco en todas sus formas, el sistema operativo y el software como texto, nombres
   repetidos, asignaciones con cada rol y prioridad, periféricos de cada tipo con pulgadas y conexiones, retirados con
   su historial...). Después, el Excel de inventario (`exporta_global`), lo que ese Excel no podría llevar
   ([raras.py](raras.py)) y la foto de toda la base ([foto.py](foto.py)).
2. Con el código de hoy, en la misma base: `migrate`, la foto y el Excel otra vez.
3. [comprueba.py](comprueba.py) compara las dos fotos fila a fila y columna a columna, y los dos Excel celda a celda:
   lo que sigue tiene que valer lo mismo, y lo que se convierte, lo que dice su regla. Sale con 1 y dice qué no cuadra
   si algo se ha perdido o no se ha convertido bien.

```
git worktree add --detach /tmp/codigo-de-antes <commit con las migraciones iniciales>
createdb -h localhost -U inventario inv_conversion          # vacía
export INVENTARIO_BD_CLAVE=...                              # y lo demás de manage.py (README, «Desarrollar»)
bash docs/conversion/comprueba.sh /tmp/codigo-de-antes inv_conversion /tmp/conversion
```

`PYTHON` dice qué Python se usa (por defecto, el del PATH). En `/tmp/conversion` quedan `antes.xlsx`, `despues.xlsx`,
las dos fotos y la salida de `migrate`, con lo que dice cada migración (cuántas máquinas pasan a Activa, qué se
renombra...).

Las migraciones se prueban también una a una en la batería (`maquinas/tests_*.py`, `perifericos/tests_*.py` y
`personas/tests_sin_asignaciones.py`, con `maquinas.pruebas.DesdeLaMigracion`): parten de la migración anterior, con
datos como los dejaba la web entonces, y van hacia delante, hacia atrás y otra vez hacia delante.

## Lo que no vuelve igual, a propósito

- Las asignaciones de personas a máquinas y los roles de contacto desaparecen: la de rol Usuario pasa a Responsable de
  su máquina (la Principal; si no, la más antigua que no sea Inactiva), y las demás personas con ese rol, los
  comentarios de cada asignación y sus notas pasan a la máquina. Un rol sin asignaciones no deja rastro.
- El historial pierde las columnas que ya no existen («Credenciales admin OK», el software como texto): lo que decían
  queda en los comentarios de su máquina.
- Un tipo de periférico que no es de los cuatro de la lista pasa a «Otro», con el de antes en sus comentarios.
- Si ya había un campo personalizado de Periféricos «Pulgadas» (o «Resolución», «Conexiones») que no sirve (otro tipo
  de dato, u otro tipo de periférico), las pulgadas de antes van a uno nuevo, «Pulgadas (de antes)», y el que había
  se queda con su nombre y sus valores. comprueba.py busca cada valor en el campo que ha elegido la migración, y en
  el Excel, en su columna (la del campo que había, antes «Pulgadas (personalizado)», ahora es «Pulgadas»).
