# Entrar con LDAP

Con LDAP, cada persona entra en el inventario con su usuario y su contraseña de la red (un Directorio Activo o un
OpenLDAP). Es opcional: sin activarlo, solo entran las cuentas locales, como hasta ahora.

## Qué hace

- Cada persona entra con su usuario de la red, sin el dominio (`ana.gil`, no `ana.gil@example.org` ni
  `EXAMPLE\ana.gil`), y su contraseña de la red.
- La primera vez se crea sola su cuenta en el inventario, con el nombre, los apellidos y el correo de la red, y se
  enlaza con su persona por el login, como cualquier cuenta (ver
  [La cuenta de cada persona](permisos-y-cuentas.md#la-cuenta-de-cada-persona)). En cada entrada se ponen al día el
  nombre y el correo de la cuenta (no los de la persona).
- Tiene los grupos de permisos que diga `INVENTARIO_LDAP_GRUPOS` según los grupos de la red en los que está. Solo
  entra quien está en alguno de esos grupos de la red.
- Las cuentas locales siguen igual, y entran aunque el servidor LDAP no responda.
- El inventario solo lee el directorio: nunca escribe en él.

## Antes de activarlo

1. **La cuenta de administrador local, ya creada** ([Instalar](instalar.md#1-la-primera-cuenta)). Mientras no existe
   ninguna cuenta, LDAP no deja entrar a nadie.
2. **Una cuenta de búsqueda de solo lectura.** Es obligatorio: ni la aplicación ni su servidor guardan credenciales
   con permiso de escritura o de administración de otro sistema. Tiene que ser una cuenta **sin permisos de escritura
   en el directorio**, y nunca la de un administrador ni una con permisos delegados:
   - en el Directorio Activo, un usuario normal del dominio, fuera de Admins. del dominio, Operadores de cuentas y de
     cualquier grupo con permisos para cambiar objetos;
   - en OpenLDAP, una entrada a la que las ACL solo dan `read`.

   Su contraseña va en el `.env` (`INVENTARIO_LDAP_CLAVE`), como la de la base: es la de esa cuenta de solo lectura, y
   ninguna página la enseña. Sin espacios al principio ni al final: se quitan.
3. **Los grupos de la red** que darán cada grupo de permisos: por ejemplo, `inventario-uso` para «Uso diario» e
   `inventario-lectura` para «Solo lectura». Para que entre todo el directorio en «Solo lectura», el grupo general de
   la red.
4. **El certificado de la CA**, si el del servidor LDAP lo firma una CA de la organización: en PEM, en
   `/srv/inventario/ldap/ca.pem`, legible por todos (`sudo chmod 644 /srv/inventario/ldap/ca.pem`). Dentro de los
   contenedores es `/etc/inventario/ldap/ca.pem`. Si lo firma una CA pública, no hace falta: valen las del sistema.
5. **La salida desde el servidor del inventario hasta el servidor LDAP** (ver
   [El cortafuegos](#el-cortafuegos-del-servidor)).

## Las variables

Van en el `.env` (permisos 600); en `env.ejemplo` están comentadas. Después, `sudo bash /srv/inventario/actualizar.sh`.

| Variable | Qué es |
|---|---|
| `INVENTARIO_LDAP` | `1` lo activa |
| `INVENTARIO_LDAP_SERVIDOR` | `ldaps://servidor`, o `ldap://servidor` con `INVENTARIO_LDAP_STARTTLS=1`; varios, separados por espacios. El nombre, el de su certificado |
| `INVENTARIO_LDAP_STARTTLS` | `1` solo con `ldap://` |
| `INVENTARIO_LDAP_CA` | `/etc/inventario/ldap/ca.pem` si la CA es de la organización; vacía, las del sistema |
| `INVENTARIO_LDAP_CUENTA`, `INVENTARIO_LDAP_CLAVE` | La cuenta de búsqueda, de solo lectura, y su contraseña. Sin ellas, se busca sin entrar (si el servidor lo deja) |
| `INVENTARIO_LDAP_BASE` | Dónde se buscan las personas |
| `INVENTARIO_LDAP_FILTRO` | Cómo se busca a cada una; `%(user)s` es el usuario que se escribe al entrar. Vacía: `(sAMAccountName=%(user)s)` en el Directorio Activo y `(uid=%(user)s)` en los demás |
| `INVENTARIO_LDAP_TIPO_GRUPOS` | `active-directory` (por defecto), `groupOfNames`, `groupOfUniqueNames` o `posixGroup`. Los tres primeros siguen los grupos dentro de grupos |
| `INVENTARIO_LDAP_BASE_GRUPOS` | Dónde se buscan los grupos; vacía, en `INVENTARIO_LDAP_BASE` |
| `INVENTARIO_LDAP_GRUPOS` | `Grupo del inventario: DN del grupo de la red`, separados por `\|`. Un grupo del inventario puede ir dos veces, con dos grupos de la red |

Solo vale una conexión cifrada, y el certificado del servidor se comprueba siempre. Si algo está mal, ni la web ni el
descubrimiento ni el proceso de tareas ni `manage.py` arrancan: dicen qué variable corregir («INVENTARIO_LDAP=1: …»),
y `actualizar.sh` se para en las migraciones con ese mensaje.

Un Directorio Activo, con LDAPS y la CA de la organización:

```
INVENTARIO_LDAP=1
INVENTARIO_LDAP_SERVIDOR=ldaps://dc1.example.org ldaps://dc2.example.org
INVENTARIO_LDAP_CA=/etc/inventario/ldap/ca.pem
INVENTARIO_LDAP_CUENTA=cn=inventario-lector,ou=Servicios,dc=example,dc=org
INVENTARIO_LDAP_CLAVE=la-de-la-cuenta-de-solo-lectura
INVENTARIO_LDAP_BASE=ou=Personas,dc=example,dc=org
INVENTARIO_LDAP_TIPO_GRUPOS=active-directory
INVENTARIO_LDAP_BASE_GRUPOS=ou=Grupos,dc=example,dc=org
INVENTARIO_LDAP_GRUPOS=Uso diario: cn=inventario-uso,ou=Grupos,dc=example,dc=org | Solo lectura: cn=inventario-lectura,ou=Grupos,dc=example,dc=org
```

Un OpenLDAP, con StartTLS:

```
INVENTARIO_LDAP=1
INVENTARIO_LDAP_SERVIDOR=ldap://ldap.example.org
INVENTARIO_LDAP_STARTTLS=1
INVENTARIO_LDAP_CA=/etc/inventario/ldap/ca.pem
INVENTARIO_LDAP_CUENTA=cn=inventario-lector,ou=Servicios,dc=example,dc=org
INVENTARIO_LDAP_CLAVE=la-de-la-cuenta-de-solo-lectura
INVENTARIO_LDAP_BASE=ou=Personas,dc=example,dc=org
INVENTARIO_LDAP_TIPO_GRUPOS=groupOfNames
INVENTARIO_LDAP_BASE_GRUPOS=ou=Grupos,dc=example,dc=org
INVENTARIO_LDAP_GRUPOS=Uso diario: cn=inventario-uso,ou=Grupos,dc=example,dc=org | Solo lectura: cn=inventario-lectura,ou=Grupos,dc=example,dc=org
```

## Comprobar

En el servidor, en `/srv/inventario`:

```
sudo docker compose exec web python manage.py prueba_ldap
sudo docker compose exec web python manage.py prueba_ldap ana.gil
```

La primera comprueba la conexión, el cifrado, la cuenta de búsqueda y cada grupo de `INVENTARIO_LDAP_GRUPOS` (que
exista en el inventario y en el directorio, y que sea del tipo de `INVENTARIO_LDAP_TIPO_GRUPOS`); acaba con «Todo en
orden.» o con lo que hay que revisar. La segunda dice qué pasaría si entrase esa persona: su DN, su nombre y su
correo, sus grupos de la red, los grupos del inventario que tendría, su cuenta en el inventario y «Puede entrar: sí» o
«Puede entrar: no» con el porqué. Ninguna de las dos crea ni cambia cuentas, ni escribe en el directorio, y las dos
recuerdan que la cuenta de búsqueda tiene que ser de solo lectura.

## Cómo conviven las cuentas

- Las cuentas locales van primero: entran aunque el servidor LDAP no responda.
- LDAP nunca entra en una cuenta con contraseña del inventario ni en un superusuario, y nunca recibe su contraseña.
  Si en el directorio hay un `admin` y en el inventario también, el `admin` del inventario sigue siendo solo el
  local. Con la contraseña mal, esas cuentas solo se buscan en el directorio (con la cuenta de búsqueda, sin su
  contraseña): así la página de entrar es la misma que con cualquier otro usuario, también si el directorio no
  responde, y no dice qué cuentas son locales.
- Los superusuarios son siempre cuentas locales: LDAP no da «Es staff» ni «Es superusuario».
- Para pasar una cuenta local a la red: en Administración → Usuarios y permisos → Usuarios, abre la cuenta y, en su
  contraseña, **Restablecer contraseña** → «Autenticación basada en contraseña»: **Deshabilitado**. La siguiente
  entrada ya es con la contraseña de la red, y la cuenta conserva su historial y su persona.

## Los grupos

- Los grupos de `INVENTARIO_LDAP_GRUPOS` los manda la red: en cada entrada se ponen y se quitan según los grupos de la
  red en los que está la persona.
- Los demás grupos de permisos se ponen a mano en Administración, y LDAP no los toca.
- Un grupo de la lista que no existe en el inventario no se crea: sale un aviso en el registro de la web y en
  `prueba_ldap`.
- Los permisos se calculan siempre con los grupos del inventario, sin consultar el directorio (tampoco el
  descubrimiento ni el proceso de tareas).

## Quitar el acceso

Quien se quita del directorio o de los grupos de la lista no puede volver a entrar. La sesión que ya tenía abierta
dura como mucho las 12 horas de siempre, porque no se consulta el directorio en cada página. Para cortarla al momento,
desactiva su cuenta en Administración (la marca **Activo**). Que su persona pase a Activo = No en el inventario no le
quita el acceso: eso lo deciden la red o su cuenta.

## La contraseña

La contraseña de las cuentas de la red se cambia en la red: a esas cuentas no les sale «Cambiar mi contraseña».

## El cortafuegos del servidor

Solo el contenedor web habla con el servidor LDAP (el descubrimiento y el proceso de tareas no, porque los permisos
no lo consultan). Hay que dejarle salir por TCP 636 (`ldaps://`) o 389 (`ldap://` con StartTLS), solo hacia las IP de
los servidores de `INVENTARIO_LDAP_SERVIDOR`, y que resuelva sus nombres con el DNS interno:

- en el cortafuegos del propio servidor del inventario: si tiene el bastionado del repositorio
  (`docker/servidor/bastionado/`), en `/etc/bastionado/bastionado.conf` pon las IP de esos servidores en
  `SERVIDORES_LDAP` y el puerto en `PUERTOS_LDAP` (636, o 389 con StartTLS), y vuelve a lanzar `aplica_bastionado.sh`.
  Por defecto no deja salir a ningún servidor LDAP;
- en el cortafuegos perimetral, si lo hay entre los dos.

## Si algo falla

- **La página de entrar dice «No se ha podido consultar el directorio»**: el servidor LDAP no ha contestado o la
  conexión cifrada no se ha podido hacer. Las cuentas locales siguen entrando. `sudo docker compose logs web` dice el
  error, y `prueba_ldap` qué revisar.
- **El certificado**: la CA de `INVENTARIO_LDAP_CA` tiene que ser la que firma el certificado del servidor, y el nombre
  de `INVENTARIO_LDAP_SERVIDOR`, uno de los del certificado (con una IP en vez del nombre, casi nunca vale).
- **No conecta**: el cortafuegos del servidor ([arriba](#el-cortafuegos-del-servidor)) y el perimetral.
- **Una persona no entra y antes sí**: en el Directorio Activo, mira si su cuenta se ha bloqueado por intentos
  fallidos; y con `prueba_ldap su.usuario`, si sigue en los grupos.
- **Entra con el usuario y el dominio**: no se encuentra; se entra solo con el usuario.
- **web, descubrimiento o tareas no arrancan** con «INVENTARIO_LDAP=1: … INVENTARIO_LDAP_CA»: el fichero no está en la
  carpeta `ldap/` de `/srv/inventario`, se llama de otra forma o no se puede leer (`chmod 644`), o no está en PEM.
  Cualquier otro «INVENTARIO_LDAP=1: …» nombra la variable que hay que corregir.
