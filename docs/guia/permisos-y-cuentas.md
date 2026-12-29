# Permisos y cuentas

Cada persona entra con su cuenta. Lo que puede hacer lo decide su grupo de permisos o, si es superusuario, puede
hacerlo todo.

## La primera cuenta

Mientras no existe ninguna cuenta, la página de entrar ofrece **Crear la cuenta de administrador**, solo desde las IPs
de `INVENTARIO_PRIMER_ACCESO` (el PC del administrador). Esa cuenta es superusuario. En cuanto existe, la opción
desaparece. También se puede crear por consola, en el servidor:

```
sudo docker compose exec web python manage.py createsuperuser
```

Más en [Instalar](instalar.md#1-la-primera-cuenta).

## Los grupos

La instalación crea dos grupos (y los pone al día en cada actualización, con `manage.py prepara_grupos`):

| | Solo lectura | Uso diario | Superusuario |
|---|---|---|---|
| Ver todo el inventario, exportar y el registro de cambios | Sí | Sí | Sí |
| Máquinas, MACs y direcciones IP: añadir, cambiar y borrar | — | Sí | Sí |
| Personas y departamentos (grupos de personas) | — | Sí | Sí |
| [Préstamos](prestamos.md) de máquinas y periféricos a las personas: prestar, cambiar, devolver y borrar | — | Sí | Sí |
| [Líneas móviles](lineas-moviles.md): añadir, cambiar y borrar (un operador nuevo es un proveedor: lo da de alta la administración) | — | Sí | Sí |
| Aplicaciones y sus despliegues, el software instalado en cada máquina, licencias y sus asignaciones, certificados y periféricos | — | Sí | Sí |
| Importar el [software de una auditoría](importar-y-exportar.md#el-software-de-una-auditoría) (si trae programas que no están en el catálogo, solo la administración) | — | Sí | Sí |
| Puertos de red de cada equipo (switch, router, firewall...) y los enlaces (cables) entre equipos | — | Sí | Sí |
| Marcar avisos y conflictos del escáner como revisados | — | Sí | Sí |
| Equipos descubiertos: revisarlos (darlos de alta, asociarlos o ignorarlos), corregir lo detectado e importar resultados de escaneo (no se añaden a mano; borrarlos, solo la administración) | — | Sí | Sí |
| [Apps encontradas](apps-encontradas.md): revisarlas (darlas de alta como aplicación, descartarlas o volver a mostrarlas) y sus comentarios (no se añaden a mano; borrarlas, solo la administración) | — | Sí | Sí |
| Añadir notas en el historial | — | Sí | Sí |
| Accesos de las máquinas y puertos abiertos | — | — | Sí |
| MACs vistas en los puertos de los switches (las rellenan el SNMP y las plantillas) | — | — | Sí |
| Perfiles de acceso (cómo se lee cada equipo por SNMP): añadir, cambiar, borrar y probar; ponerle a una máquina o a un clúster el suyo, y confirmar adónde se leen | — | — | Sí |
| Segmentos, rangos y VRF | — | — | Sí |
| Fabricantes y modelos de equipo: añadirlos (los que crean de pasada la hoja de máquinas y «Dar de alta» un equipo descubierto) | — | Sí | Sí |
| Catálogos: categorías de máquina, fabricantes y modelos (cambiarlos y borrarlos), sistemas operativos, proveedores, clústeres, sedes, ubicaciones, etiquetas y roles | — | — | Sí |
| Campos personalizados y Ajustes | — | — | Sí |
| Exportar a Nagios (la configuración con toda la red) | — | — | Sí |
| [Sondas](sondas.md) (Administración → Sondas): verlas, darlas de alta, cambiar su token, revocarlas y borrarlas | — | — | Sí |
| Cuentas de usuario | — | — | Sí |

El botón **+** de los formularios, para crear lo que falta sin salir de ellos
([Máquinas](maquinas.md#crear-lo-que-falta-sin-salir-del-formulario)), solo sale a quien puede añadir eso: con «Uso
diario», el de lo que ese grupo puede añadir (una persona, una máquina, un modelo...), pero no el de una sede, una
ubicación o los catálogos. Y aunque alguien llegara a la ventana sin el botón, al guardar se vuelve a comprobar el
permiso.

«Liberar sus licencias» de una persona que se va (en su ficha) lo puede quien puede cambiar las asignaciones de
licencias y ver personas: «Uso diario» y los superusuarios.

El aviso del software sin soporte del fabricante en la ficha de una máquina (el que lleva más tiempo sin soporte,
primero) solo sale a quien puede ver el catálogo del software: los dos grupos y los superusuarios.

Los perfiles de acceso los ven los dos grupos, pero sus comunidades y claves no las enseña ninguna página: solo se
escriben (ver [SNMP](snmp.md#perfiles-de-acceso)). Por lo mismo, el «Perfil de acceso» de una máquina o de un
clúster solo lo pone o lo cambia la administración, y si «Uso diario» le cambia a una máquina con perfil la IP
principal o el nombre, no se le manda nada hasta que la administración lo confirma ([Quién decide adónde van las
claves](snmp.md#quién-decide-adónde-van-las-claves)).

**Importar** lo puede hacer quien puede dar de alta algo del inventario (no hace falta la marca «Es staff»), y cada
fila comprueba los permisos de quien importa: dar de alta lo nuevo y cambiar lo que cambia (en «Altas y cambios»).
Alguien de «Uso diario» puede importar máquinas, pero no segmentos, y le da error una fila que crearía un proveedor
nuevo, un acceso (lo que se escribe en «URL de la aplicación» o «URL de gestión») o un software que no está en el
catálogo (en la plantilla del software de cada máquina); un fabricante o un modelo nuevos sí los crea. «Solo lectura»
no importa nada.

**El [software de una auditoría](importar-y-exportar.md#el-software-de-una-auditoría)** (Administración → Software de
la auditoría) lo importa quien puede importar y además dar de alta, cambiar y quitar el software instalado de las
máquinas: «Uso diario» y los superusuarios. Si el fichero trae programas que no están en el catálogo de software, hace
falta también poder darlos de alta en él, y «Uso diario» no puede: su revisión dice «No se puede importar». Un
fichero solo con programas que ya están en el catálogo sí lo importa. Lo que al acabar se quita del catálogo porque
ya no está en ninguna máquina no lo quita quien importa (no hace falta poder quitar nada del catálogo): lo quita la
limpieza automática, como al acabar una ronda SNMP, y el historial lo firma «Limpieza automática».

Los grupos se pueden cambiar en Administración → Usuarios y permisos → Grupos, o crear otros, pero cada actualización
vuelve a dejar «Solo lectura» y «Uso diario» como están aquí. Si quieres otra combinación, crea un grupo con otro
nombre.

## Crear una cuenta

Con el dominio activado, sus cuentas no se crean a mano: se crean solas la primera vez que la persona entra, en
«Solo lectura» (ver [Entrar con el dominio](#entrar-con-el-dominio)). Lo de abajo es para las cuentas locales.

Administración → Usuarios y permisos → Usuarios → Añadir usuario:

1. El usuario (por ejemplo `nombre.apellido`) y una contraseña provisional. La contraseña tiene que tener al menos 10
   caracteres, no ser solo números, ni muy común, ni parecida al usuario.
2. Guarda. En la página siguiente, el nombre y el correo, y en **Grupos**, uno: «Solo lectura» o «Uso diario».
3. Las marcas:
   - **Activo**: puede entrar. Para quitar el acceso a alguien que se va, desmárcala en vez de borrar la cuenta: su
     nombre sigue saliendo en el historial.
   - **Es staff**: puede entrar en Administración → Usuarios y permisos (donde, sin más permisos, no puede cambiar
     nada). Para importar no hace falta: basta con poder dar de alta lo que se importa.
   - **Es superusuario**: puede hacerlo todo, también crear cuentas y cambiar los Ajustes. Dásela a pocas personas.

Cada persona cambia su contraseña en el menú de su nombre, arriba a la derecha: **Cambiar mi contraseña**. Las cuentas
del dominio la cambian en el dominio. La sesión dura 12 horas. Allí se pide la contraseña de ahora, y cada vez que no
es la buena cuenta como un intento fallido de entrar: con varios seguidos, la cuenta se bloquea un rato, como al
entrar, y no se puede cambiar (así, quien se encuentre una sesión abierta de otro no puede probar contraseñas).

### La cuenta de cada persona

En la ficha de una persona, **Cuenta en el inventario** es su cuenta para entrar en la aplicación. Se enlaza sola
cuando el usuario de la cuenta es el login de la persona (sin mirar mayúsculas): al dar de alta la persona o cambiarle
el login, y al crear la cuenta o cambiarle el usuario. Si hay dos cuentas cuyo usuario solo cambia en mayúsculas, no se
enlaza ninguna. Solo la cambia a mano quien puede cambiar cuentas (los superusuarios): a los demás no les sale en el
formulario, pero la ven en la ficha. Si la quitas a mano, no se vuelve a enlazar sola mientras no cambien el login ni
el usuario.

Con el dominio es igual: la cuenta que se crea en la primera entrada lleva como usuario el del dominio, y se enlaza
con la persona que tiene ese login. En cada entrada, el dominio pone al día el nombre y el correo de la cuenta, no los
de la persona.

## Entrar con el dominio

Si la organización tiene un Directorio Activo o un OpenLDAP, cada persona puede entrar con su usuario y su contraseña
del dominio. Se activa en Ajustes → Dominio. La primera vez entra en «Solo lectura», y el permiso de edición («Uso
diario») se lo das en la misma página, en Cuentas del dominio. Las cuentas locales siguen entrando, y los superusuarios
son siempre locales. Cómo se activa y cómo conviven las dos: [Entrar con el dominio](ldap.md).

## Doble factor

Cada persona puede pedir, además de la contraseña, un código del móvil al entrar: en el menú de su nombre, **Doble
factor**. En Ajustes → Seguridad lo haces obligatorio para los superusuarios o para todos. A quien pierde el móvil y sus
códigos de recuperación se lo quita un superusuario en Usuarios y permisos → Doble factor. Todo, en [Doble
factor](doble-factor.md).

## Quién ve qué en el menú

Cada opción del menú sale solo si la cuenta puede ver esa página. Importar CSV o Excel sale a quien puede dar de alta
algo del inventario; Software de la auditoría, a quien además puede dar de alta, cambiar y quitar el software instalado
de las máquinas (ver arriba); Usuarios y permisos, a quien tiene «Es staff»; Campos personalizados y Ajustes, a quien
puede cambiarlos. La lista de
[Primeros pasos](primeros-pasos.md) de Inicio solo la ve quien puede cambiar los Ajustes.
