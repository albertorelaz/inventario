# Entrar con el dominio

Cada persona puede entrar en el inventario con su usuario y su contraseña del dominio (un Directorio Activo o un
OpenLDAP). Es opcional y se configura en la aplicación, en **Ajustes → Dominio** (un superusuario): sin activarlo,
solo entran las cuentas locales, como hasta ahora.

## Qué hace

- Cada persona entra con su usuario del dominio, sin el dominio (`ana.gil`, no `ana.gil@example.org` ni
  `EXAMPLE\ana.gil`), y su contraseña del dominio.
- Entra cualquiera que el inventario encuentre en el directorio, salvo que lo limites (ver
  [Quién puede entrar](#quién-puede-entrar)).
- La primera vez se crea sola su cuenta en el inventario, en **«Solo lectura»**: lo ve todo y no cambia nada. Lleva
  el nombre, los apellidos y el correo del dominio, y se enlaza con su persona por el login, como cualquier cuenta (ver
  [La cuenta de cada persona](permisos-y-cuentas.md#la-cuenta-de-cada-persona)). En cada entrada se ponen al día el
  nombre y el correo de la cuenta (no los de la persona).
- **El permiso de edición** («Uso diario») lo das tú, en Ajustes → Dominio → **Cuentas del dominio**
  ([abajo](#los-permisos-de-las-cuentas-del-dominio)). El dominio no lo toca después: los grupos del directorio no dan
  ni quitan permisos.
- Las cuentas locales siguen igual, y entran aunque el directorio no responda.
- El inventario solo lee el directorio: nunca escribe en él.

## Antes de activarlo

1. **La cuenta de administrador local, ya creada** ([Instalar](instalar.md#1-la-primera-cuenta)). Mientras no existe
   ninguna cuenta, el dominio no deja entrar a nadie.
2. **Una cuenta de búsqueda de solo lectura.** Es obligatorio: ni la aplicación ni su servidor guardan credenciales
   con permiso de escritura o de administración de otro sistema. Tiene que ser una cuenta **sin permisos de escritura
   en el directorio**, y nunca la de un administrador ni una con permisos delegados:
   - en el Directorio Activo, un usuario normal del dominio, fuera de Admins. del dominio, Operadores de cuentas y de
     cualquier grupo con permisos para cambiar objetos;
   - en OpenLDAP, una entrada a la que las ACL solo dan `read`.
3. **El certificado de la CA**, si el de los servidores del dominio lo firma una CA de la organización: en PEM (el
   texto que empieza por `-----BEGIN CERTIFICATE-----`). Si lo firma una CA pública, no hace falta: valen las del
   sistema.
4. **La salida desde el servidor del inventario hasta los servidores del dominio** (ver
   [El cortafuegos](#el-cortafuegos-del-servidor)).

## Ajustes → Dominio

En **Ajustes**, la tarjeta **Dominio** dice si está activado y lleva a su página. Lo que se escribe en ella:

| Campo | Qué es |
|---|---|
| «Entrar con las cuentas del dominio» | Lo activa. Desactivado, nadie entra con el dominio, y las sesiones abiertas con él se cortan en la página siguiente |
| «Tipo de directorio» | «Directorio Activo» u «OpenLDAP u otro LDAP»: para buscar a cada persona por su usuario |
| «Servidores» | `ldaps://dc1.example.org` (cifrado desde el principio, puerto 636) o `ldap://dc1.example.org` (cifrado con StartTLS, puerto 389); sin `ldaps://` ni `ldap://`, es `ldaps://`. Varios, separados por espacios, todos del mismo tipo y como mucho 4: si uno no responde, se prueba el siguiente. El nombre, el que lleva su certificado |
| «Dónde se buscan las personas» | El DN de la carpeta del directorio, con sus subcarpetas: `dc=example,dc=org` para todo el dominio, u `ou=Personas,dc=example,dc=org` |
| «Cuenta de búsqueda» | La de solo lectura: `lector@example.org` en el Directorio Activo, o su DN. Vacía, se busca sin entrar (si el servidor lo deja) |
| «Contraseña de la cuenta de búsqueda» | Solo se escribe: se guarda cifrada y no se vuelve a enseñar. Vacía, se queda la guardada |
| «Certificado de la CA» | Se pega en PEM, si la CA es de la organización (la página dice a quién es y cuándo caduca). Vacío: las CA públicas del sistema |
| «Filtro de búsqueda» | Opcional: cómo se busca a cada persona; `%(user)s` es el usuario que se escribe al entrar. Vacío: `(sAMAccountName=%(user)s)` en el Directorio Activo y `(uid=%(user)s)` en los demás |

Solo vale una conexión cifrada, y el certificado del servidor se comprueba siempre, con TLS 1.2 o más.

## Quién puede entrar

Entra, en «Solo lectura», cualquiera que esté debajo de «Dónde se buscan las personas» y salga con el «Filtro de
búsqueda». Para que entren solo algunas personas:

- pon en «Dónde se buscan las personas» solo su carpeta, o
- usa un grupo del directorio en el filtro. En el Directorio Activo,
  `(&(sAMAccountName=%(user)s)(memberOf=cn=inventario,ou=Grupos,dc=example,dc=org))` deja entrar solo a los del grupo
  `inventario`; si están en grupos dentro de ese grupo, pon `memberOf:1.2.840.113556.1.4.1941:=` en vez de
  `memberOf=`. En OpenLDAP, lo mismo con `uid`, si el servidor tiene `memberOf` activado.

El grupo solo decide quién entra, no con qué permiso: eso lo das tú en
[Cuentas del dominio](#los-permisos-de-las-cuentas-del-dominio). Quien sale del grupo ya no puede volver a entrar (ver
[Quitar el acceso](#quitar-el-acceso)). **Probar conexión**, con su usuario, dice si lo encuentra con el filtro.

La contraseña de la cuenta de búsqueda se guarda cifrada con la clave de cifrado del servidor
(`INVENTARIO_CLAVE_CIFRADO`, en el `.env`; la pone `actualizar.sh`), como las credenciales SNMP de los perfiles de
acceso. Solo se manda a los servidores, y con el certificado, con los que se guardó: si cambias los servidores o el
certificado, vuelve a escribirla, para guardar y para probar. Así nadie la saca apuntando el dominio a un servidor
suyo. Cada cambio, cada prueba y cada permiso que se da quedan en el registro de la aplicación (quién y qué, nunca la
contraseña).

## Probar conexión

**Probar conexión**, en la misma página, prueba lo escrito sin guardarlo: cada servidor (si conecta, con qué cifrado,
si su certificado vale y si entra la cuenta de búsqueda), si existe dónde se buscan las personas y si encuentra a
alguien con el filtro. Con un usuario en «Usuario del dominio para buscar», también si está en el directorio y qué
pasaría al entrar: si puede, y con qué permiso. Solo lee: no pide la contraseña de nadie, no crea cuentas y no escribe
en el directorio. Empieza con «Todo bien» o con «Algo no va», y cada paso dice qué revisar.

Lo mismo desde el servidor, con lo guardado, en `/srv/inventario`:

```
sudo docker compose exec web python manage.py prueba_ldap
sudo docker compose exec web python manage.py prueba_ldap ana.gil
```

Cada paso sale con `BIEN` o `MAL`. Acaba con «Todo bien.» o con «Algo no va: revisa lo marcado con MAL.» (y sale con
1), y recuerda que la cuenta de búsqueda tiene que ser de solo lectura.

## Los permisos de las cuentas del dominio

En Ajustes → Dominio, **Cuentas del dominio** lista las que entran con el dominio, con su última entrada y su permiso:

- **Dar edición**: pasa a «Uso diario», que añade y cambia el inventario, pero no los ajustes ni las cuentas (ver
  [Permisos y cuentas](permisos-y-cuentas.md)).
- **Dejar en solo lectura**: vuelve a «Solo lectura».

Sus demás grupos de permisos (los que pongas a mano en Administración) no se tocan. Con **Dar de alta una cuenta antes
de que entre** se crea la cuenta de alguien que todavía no ha entrado, ya con su permiso: solo su usuario, sin el
dominio. Cuando entre, entra con ese permiso.

Los permisos se calculan siempre con los grupos del inventario, sin consultar el directorio (tampoco el
descubrimiento ni el proceso de tareas).

## Cómo conviven las cuentas

- Las cuentas locales van primero: entran aunque el directorio no responda.
- El dominio nunca entra en una cuenta con contraseña del inventario ni en un superusuario, y nunca recibe su
  contraseña. Si en el directorio hay un `admin` y en el inventario también, el `admin` del inventario sigue siendo solo
  el local. Con la contraseña mal, esas cuentas solo se buscan en el directorio (con la cuenta de búsqueda, sin su
  contraseña): así la página de entrar es la misma que con cualquier otro usuario, también si el directorio no
  responde, y no dice qué cuentas son locales.
- Los superusuarios son siempre cuentas locales: el dominio no da «Es staff» ni «Es superusuario».
- Para pasar una cuenta local al dominio: en Administración → Usuarios y permisos → Usuarios, abre la cuenta y, en su
  contraseña, **Restablecer contraseña** → «Autenticación basada en contraseña»: **Deshabilitado**. La siguiente
  entrada ya es con la contraseña del dominio, y la cuenta conserva su historial, su persona y sus permisos.

## Quitar el acceso

Quien se quita del directorio (o se deshabilita en él) no puede volver a entrar. La sesión que ya tenía abierta dura
como mucho las 12 horas de siempre, porque no se consulta el directorio en cada página. Para cortarla al momento,
desactiva su cuenta en Administración (la marca **Activo**). Desactivar el dominio en Ajustes corta las sesiones de
todas las cuentas del dominio. Que su persona pase a Activo = No en el inventario no le quita el acceso: eso lo deciden
el dominio o su cuenta.

## La contraseña

La contraseña de las cuentas del dominio se cambia en el dominio: a esas cuentas no les sale «Cambiar mi contraseña».

## El cortafuegos del servidor

Solo el contenedor web habla con los servidores del dominio (el descubrimiento y el proceso de tareas no, porque los
permisos no lo consultan). Hay que dejarle salir por TCP 636 (`ldaps://`) o 389 (`ldap://` con StartTLS), solo hacia
las IP de esos servidores, y que resuelva sus nombres con el DNS interno:

- en el cortafuegos del propio servidor del inventario: si tiene el bastionado del repositorio
  (`docker/servidor/bastionado/`), en `/etc/bastionado/bastionado.conf` pon las IP de esos servidores en
  `SERVIDORES_LDAP` y el puerto en `PUERTOS_LDAP` (636, o 389 con StartTLS), y vuelve a lanzar `aplica_bastionado.sh`.
  Por defecto no deja salir a ningún servidor LDAP;
- en el cortafuegos perimetral, si lo hay entre los dos.

## Si algo falla

- **La página de entrar dice «No se ha podido consultar el directorio»**: el directorio no ha contestado, la conexión
  cifrada no se ha podido hacer o la cuenta de búsqueda no entra. Las cuentas locales siguen entrando. **Probar
  conexión** dice qué revisar, y `sudo docker compose logs web`, el error.
- **El certificado**: el de «Certificado de la CA» tiene que ser el de la CA que firma el certificado de los
  servidores, y el nombre de cada servidor, uno de los de su certificado (con una IP en vez del nombre, casi nunca
  vale).
- **No conecta**: el cortafuegos del servidor ([arriba](#el-cortafuegos-del-servidor)) y el perimetral.
- **«La guardada no se puede leer con la clave de cifrado del servidor»**: ha cambiado `INVENTARIO_CLAVE_CIFRADO` en el
  `.env`. Vuelve a escribir la contraseña de la cuenta de búsqueda y guarda; mientras, nadie entra con el dominio.
- **Una persona no entra y antes sí**: en el Directorio Activo, mira si su cuenta se ha bloqueado por intentos
  fallidos; y con **Probar conexión** y su usuario, qué pasaría al entrar.
- **Entra con el usuario y el dominio**: no se encuentra; se entra solo con el usuario.
