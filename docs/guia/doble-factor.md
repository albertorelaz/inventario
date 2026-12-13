# Doble factor

Con el doble factor, para entrar no basta la contraseña: después hay que escribir un código de 6 cifras que cambia
cada 30 segundos en una aplicación de autenticación del móvil. Quien sabe tu contraseña no puede entrar sin tu móvil.
Vale igual para las cuentas del dominio: la contraseña es la del dominio y el código, el del inventario.

Sirve cualquier aplicación de autenticación del móvil, de Android o de iPhone (las habituales son gratuitas): todas
entienden estos códigos (TOTP, de 6 cifras y 30 segundos).

## Activarlo

1. En el menú de tu nombre, arriba a la derecha: **Doble factor**.
2. En la aplicación del móvil, añade una cuenta y escanea el código QR de la página. Si no puedes escanearlo, escribe a
   mano la clave que sale debajo (una cuenta «basada en tiempo»). En el móvil sale como «Inventario» y tu usuario.
3. Escribe el código que sale en el móvil y pulsa **Activar**.
4. Salen tus 10 **códigos de recuperación**. Guárdalos ahora (en papel, o en tu gestor de contraseñas): no se vuelven
   a enseñar. Cada uno vale una sola vez para entrar sin el móvil.

Si la página dice que falta la clave de cifrado del servidor, aún no se puede activar: avisa a quien administra el
servidor (la pone `actualizar.sh`).

El código QR es solo de esa sesión del navegador: si vuelves a la página, sale el mismo, pero si la abres en otro
navegador (o sales y vuelves a entrar) sale otro, y el de antes ya no vale. Así nadie más puede apuntarse la clave de
tu móvil antes de que lo actives.

## Entrar

Escribe tu usuario y tu contraseña como siempre. Después, la página pide el código: escribe el que sale ahora en el
móvil. Tienes 5 minutos; si pasan, vuelve a empezar.

- Cada código vale una sola vez: si acabas de usar uno, espera al siguiente (como mucho, 30 segundos).
- Vale el código de ahora y el de justo antes o después, por si el reloj del móvil va un poco adelantado o atrasado.
  Si nunca vale, pon el móvil en hora automática.
- Un código mal cuenta como un intento fallido de entrar: con 5 seguidos, tu usuario queda bloqueado 15 minutos desde
  ese equipo, como con la contraseña.

## Sin el móvil

En la página del código, escribe uno de tus códigos de recuperación en vez del código del móvil (con o sin guiones).
Entras, ese código ya no vale y la aplicación te dice cuántos te quedan.

Si has perdido el móvil, después de entrar ve a **Doble factor**: quítalo (con otro código de recuperación) y vuelve a
activarlo con el móvil nuevo. Si no tienes ni el móvil ni los códigos, pide a un superusuario que te lo quite (abajo).

## Otros códigos de recuperación y quitarlo

En **Doble factor**, con un código del móvil (o uno de recuperación):

- **Hacer otros**: salen 10 códigos nuevos y los de antes dejan de valer. Hazlo si te quedan pocos o si alguien ha
  podido verlos.
- **Quitar**: desde entonces entras solo con la contraseña. Si es obligatorio para tu cuenta, tienes que activarlo
  otra vez antes de seguir: así se cambia de móvil.

## Obligatorio

La administración puede hacerlo obligatorio en Ajustes → Seguridad, **Doble factor obligatorio**: para nadie (cada uno
decide), para los superusuarios o para todos. Quien tiene que usarlo y aún no lo ha activado, al entrar solo puede ir a
**Doble factor** a activarlo (o salir). Ver [Ajustes](ajustes.md#seguridad).

## Quitárselo a alguien (superusuarios)

A quien ha perdido el móvil y sus códigos:

- En la aplicación: Usuarios y permisos (el admin de Django) → **Doble factor**. Marca su cuenta y bórrala (o ábrela y
  pulsa **Eliminar**). Al entrar, ya solo le pide la contraseña y puede volver a activarlo. Solo lo ven y lo quitan los
  superusuarios; nunca enseña la clave del móvil ni los códigos.
- Si no puede entrar ningún superusuario (el único ha perdido el móvil y los códigos), en el servidor:

  ```
  cd /srv/inventario
  docker compose exec web python manage.py quita_doble_factor <usuario>
  ```

Las dos maneras quedan en el registro de la aplicación, con quién lo quitó.

## La clave de cifrado del servidor

La clave de cada móvil se guarda cifrada con la clave de cifrado del servidor (`INVENTARIO_CLAVE_CIFRADO`, en el
`.env`), como las comunidades SNMP. La copia de la base no la lleva. Si se pierde o cambia, los códigos del móvil dejan
de valer: se entra con un código de recuperación (no dependen de esa clave) y se vuelve a activar. Quien no tenga
códigos necesita que un superusuario se lo quite.
