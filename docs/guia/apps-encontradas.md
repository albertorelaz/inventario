# Apps encontradas

En **Descubrimiento → Apps encontradas** están las webs (páginas HTTP y HTTPS) que el escáner encuentra en los puertos
abiertos de la red interna: paneles de gestión, aplicaciones internas, la página de inicio de un equipo... Sirve para
saber qué aplicaciones web hay y darlas de alta en el inventario como **aplicaciones**. Nada entra solo: una persona
revisa cada una. La página se abre con las que hay que revisar («Por revisar» marcado en el filtro **Estado**).

## Qué lee

Justo después de cada escaneo de puertos (cada 3 horas por defecto: [Ajustes](ajustes.md)), el escáner pide la página
de inicio de los puertos web que acaba de ver abiertos (ver [El escáner](escaner.md#las-webs-de-los-puertos-abiertos)):

- **Solo la red interna**: las mismas IPs que el escaneo de puertos (las registradas de los segmentos con «Escanear»;
  nunca las de las máquinas excluidas del descubrimiento) y solo los puertos web que ha visto abiertos, también al
  seguir una redirección. Nada de internet.
- **Los puertos web**: los de un servicio web (http, https y los demás que se abren con el navegador) y unos números
  que suelen ser una web (81 a 85, 444, 7443, 8001, 8002, 8082, 8083, 8090, 8181, 10443, los de las consolas de
  gestión de servidores...). No los de bases de datos, impresoras, correo ni APIs. En los puertos TLS (443, 8443...)
  se pide por HTTPS; en los demás, por HTTP.
- **Pocas peticiones**: «/» (la página de inicio), como la pediría un navegador con `http://192.0.2.10:8080/`, con un
  nombre de programa que dice que es el inventario. Con el cambio de esquema y las redirecciones (abajo), 5 como mucho
  por puerto. Nunca manda cookies, usuarios ni contraseñas, ni pasa por un proxy.
- **Con límites**: 5 segundos por paso (conectar, el saludo TLS, cada lectura), 20 segundos para todo lo de un puerto
  y, de la página, 256 KB como mucho (el título va al principio). 20 webs a la vez.
- **Si responde lo contrario** (un HTTPS que contesta que hay que entrar por HTTP, o al revés), se prueba el otro una
  vez.
- **Redirecciones**: si la web manda a otra página de la misma IP (de http a https, a otra ruta o a otro de los
  puertos web que acaba de ver abiertos en ella), se sigue, 3 veces como mucho. Si manda a otra máquina
  (`https://sso.example.org/...`) o a otro puerto de la IP (uno cerrado, o el 9100 de una impresora, que imprime lo
  que le llega), se apunta en «Redirige a» y no se sigue: no se le manda nada.
- **En HTTPS** no se comprueba el certificado (los de la red interna suelen ser propios o autofirmados) y se pide a la
  IP. Si su certificado está en Certificados (lo apunta el escaneo de puertos justo antes), sale con su caducidad.
- **Una vez al día**: una web que se leyó bien no se vuelve a leer hasta pasadas 20 horas; una que falló, 2 horas.
  Entre medias solo se pone al día cuándo se vio su puerto abierto.

De cada una apunta: el **código HTTP** (200, 302, 401...), la **URL** de la última respuesta (sin lo que va detrás de
«?», que puede llevar una sesión), el **título** de la página, lo que dice de su **servidor**, el **tipo de
contenido**, adónde **redirige** si no se sigue, el **certificado**, el **último error** y la primera y la última
vez que se vio. Si una lectura falla, se queda lo de la última que salió bien, con el error.

## Lo que no hace

- No sale a internet ni lee otras IPs que las del escaneo de puertos. De cada IP lee solo los puertos web que ha
  visto abiertos, también al seguir una redirección.
- No entra en ninguna web: no rellena formularios, no sigue enlaces, no ejecuta su código ni guarda la página; del
  HTML solo busca el título.
- No cambia nada del inventario por su cuenta: solo apunta lo leído en esta lista.

Lo que llega de la red lo ha escrito cualquiera: se guarda limpio y recortado (el título, como mucho 200 caracteres) y
se enseña siempre como texto. Solo la URL de la web es un enlace, y solo si es `http://` o `https://`: se abre en otra
pestaña, sin decirle a la web de dónde vienes. «Redirige a» no es un enlace.

## La lista

Cada fila es un puerto: el título (sin título, «Sin título»), la URL, la máquina de la IP, el puerto, el código HTTP,
el servidor, el certificado con su caducidad, cuándo se vio por última vez y el estado. Con **Columnas** se añaden la
IP, la primera vez vista, el tipo de contenido y el último error.

El **Estado** no es solo el de la revisión: dice también si la web ya está en el inventario.

| Estado | Qué es |
|---|---|
| **Por revisar** | Nueva, responde como web y no está en el inventario. Es lo que se abre por defecto y lo que cuenta Inicio |
| **Ya en el inventario** | Nueva, pero ya hay una aplicación que va a ella (abajo): sale con el enlace a esa aplicación |
| **Sin web** | Nueva, pero su puerto nunca ha respondido como web (el último error dice por qué) |
| **Dada de alta** | Se dio de alta como aplicación: sale con el enlace a ella |
| **Descartada** | Alguien dijo que no es una aplicación (o no interesa) |

Se pueden marcar varios estados a la vez; sin ninguno marcado, salen todas. Los demás filtros: **Buscar** (el título,
la URL, el servidor, adónde redirige, la IP, su nombre DNS y el nombre de la máquina), **Máquina** y **Código HTTP**
(2xx, 3xx, 4xx, 5xx o sin respuesta).

### Ya en el inventario

Una web está ya en el inventario si alguna aplicación va a ella:

- tiene un **despliegue** en la máquina de su IP con su puerto;
- su **puerto abierto** dice de qué aplicación es (Puertos abiertos → Aplicación);
- o su **URL de acceso** va a ella: a su IP, o a un nombre de la máquina de su IP (el nombre DNS de una de sus IPs o
  el de la máquina; en una IP sin máquina, su nombre DNS), con su puerto. Sin puerto en la URL, el 80 en `http://` y
  el 443 en `https://` (sin ninguno de los dos delante, cualquiera de ellos). Un nombre corto vale por el largo que
  empieza por él: `https://intranet` y `https://intranet.example.org` van a la misma máquina.

Si la web manda a otro puerto de su misma máquina, cuenta también ese puerto: el del final, si el escáner ha seguido
la redirección (de `http://192.0.2.10/` a `https://192.0.2.10/`), y el de «Redirige a», si va a su IP o a un nombre
de su máquina (`https://intranet.example.org/`). La que solo lleva a la web de una aplicación no queda por revisar.
Esto no se guarda: se calcula al abrir la lista, así que en cuanto se añade el despliegue o la URL de la aplicación,
la web deja de estar por revisar.

## Cómo se revisa

En la ficha de cada una están el estado, las aplicaciones del inventario que van a ella (y por qué) y los botones.
Solo ellos cambian el estado y quién la revisó y cuándo; **Editar** solo cambia los comentarios.

- **Dar de alta como aplicación**: abre el formulario de una aplicación nueva, relleno con lo leído:
  - el **nombre**, el título de la página; sin título, el nombre DNS de la IP (o la IP) con el puerto si no es el de
    siempre (`intranet:8080`). Si ya hay una aplicación que se llama así, el título lleva eso detrás, entre paréntesis
    («Intranet (intranet:8080)»);
  - la **URL de acceso**, la de la web o, si manda a su misma máquina (a su IP o a un nombre suyo), la de «Redirige
    a»; con el nombre DNS de la IP en vez de la IP, si lo tiene;
  - si la IP es de una máquina, **su despliegue en ella**: Producción, con la función «Frontal web» y el puerto de esa
    URL. Se puede cambiar todo antes de guardar.

  Si ya está en el inventario, lo dice arriba: dala de alta solo si es otra aplicación. Al guardar se crean la
  aplicación y su despliegue, y la web queda **Dada de alta**, con el enlace a ella; en la ficha de la aplicación,
  «Relacionado» enseña las webs que se dieron de alta como ella. Es todo o nada: si algo no se puede guardar (otra
  aplicación con ese nombre, por ejemplo), no se crea nada. Si la IP no es de ninguna máquina, solo se crea la
  aplicación: añade su despliegue cuando la IP tenga máquina.
- **Descartar**: no es una aplicación (la página por defecto de un equipo, por ejemplo) o no interesa. Sigue en la
  lista con el estado Descartada, por si hay que deshacerlo. Una «Sin web» no se descarta ni se da de alta: no tiene
  nada que revisar.
- **Volver a mostrar**: una descartada vuelve a estar nueva, sin su revisión (el historial la guarda). Una descartada
  también se puede dar de alta directamente.

Si se borra la aplicación con la que se dio de alta, la web vuelve a estar nueva (Por revisar, si nada más del
inventario va a ella) y su ficha dice que se dio de alta como una aplicación que luego se borró.

## Dónde más sale

- **Inicio**: la línea «Apps encontradas por revisar» de Pendientes, con el enlace a la lista.
- **La ficha de la máquina**: la tarjeta «Apps encontradas», con las webs de sus IPs (todas menos las «Sin web»), cada
  una con su estado, y el enlace a la lista con esas mismas.
- **La ficha del puerto abierto, del certificado y del despliegue**: en «Relacionado».
- **El buscador de arriba**, solo a quien puede ver las apps encontradas: las encuentra por lo mismo que **Buscar** de
  la lista (el título, la URL, adónde redirige, el servidor, la IP, su nombre DNS y el nombre de la máquina; ver
  [Buscar](buscar.md)), de todos los estados. Cada una sale con su estado, el de la lista (Por revisar, Ya en el
  inventario, Sin web, Dada de alta o Descartada) y, debajo, su URL, adónde redirige, la máquina y el servidor, como
  texto.

## Cuándo desaparece

La limpieza diaria borra las nuevas cuyo puerto no se ve abierto desde hace 30 días y las descartadas que no se ven
desde hace 180. Las dadas de alta no las borra: dicen de dónde salió cada aplicación. Si el puerto vuelve a abrirse,
el escáner la vuelve a apuntar, como nueva. Al borrar una dirección IP, sus puertos abiertos se borran con ella, y sus
apps encontradas también.

## Quién puede

Las ven los dos grupos. «Uso diario» las revisa (descartar, volver a mostrar y los comentarios) y las da de alta, que
pide además poder crear aplicaciones y despliegues (los dos, en «Uso diario»); no las borra. La administración,
también. No hay «Añadir»: la lista la llena el escáner.

## Exportar

**Exportar** de la lista da lo leído y la revisión, con el estado de la tabla de arriba, en Excel o CSV. No se vuelve
a importar ni va en el Excel de todo el inventario: la vuelve a llenar el escáner.
