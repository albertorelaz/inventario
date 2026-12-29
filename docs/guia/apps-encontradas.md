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
- **Los puertos web**: los de un servicio web (http, https y los demás que se abren con el navegador), unos números
  que suelen ser una web (81 a 85, 444, 7443, 8001, 8002, 8082, 8083, 8090, 8181, 10443, los de las consolas de
  gestión de servidores...) y **cualquier puerto que habla HTTP**, sea cual sea su número: el escaneo de puertos
  pregunta antes a cada puerto qué es (ver [Qué hay en cada puerto](escaner.md#qué-hay-en-cada-puerto)), así que una
  web en el 31337 o la de un Jenkins en el 8081 también sale aquí. No los de bases de datos, impresoras ni correo, ni
  uno de los que suelen ser una web en el que contesta otra cosa (un SSH en el 8080). En los puertos TLS (443,
  8443... y los que «Habla TLS») se pide por HTTPS; en los demás, por HTTP.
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
- **En HTTPS** no se comprueba el certificado (los de la red interna suelen ser propios o autofirmados). Si su
  certificado está en Certificados (lo apunta el escaneo de puertos justo antes), sale con su caducidad.
- **A la IP y por sus nombres**: primero se pide a la IP y después con los nombres que se conocen de ese puerto, por
  si el servidor tiene varias webs en la misma IP (abajo, [Varias webs en la misma IP](#varias-webs-en-la-misma-ip)).
- **Una vez al día**: una web que se leyó bien no se vuelve a leer hasta pasadas 20 horas; una que falló, 2 horas.
  Entre medias, de la pedida a la IP solo se pone al día cuándo se vio su puerto abierto (la leída por un nombre se ve
  solo cuando se lee y enseña algo suyo: abajo).

De cada una apunta: el **código HTTP** (200, 302, 401...), la **URL** de la última respuesta (sin lo que va detrás de
«?», que puede llevar una sesión), el **título** de la página, lo que dice de su **servidor**, el **tipo de
contenido**, adónde **redirige** si no se sigue, el **certificado**, el **último error** y la primera y la última
vez que se vio. Si una lectura falla, se queda lo de la última que salió bien, con el error.

## Varias webs en la misma IP

Un servidor puede tener varias webs en la misma IP y el mismo puerto: `intranet.example.org` y `wiki.example.org` en
`192.0.2.10:443`, por ejemplo, detrás de un proxy inverso. A quien pide la IP le enseña solo una, la que tiene por
defecto; cada una de las demás, solo a quien la pide por su nombre. Por eso, además de a la IP, el escáner pide cada
puerto web con los nombres que conoce de él:

- **Los del inventario**, solo los que el inventario pone en esa IP: el nombre DNS de la IP, el de su máquina si es un
  nombre completo (con algún punto: un nombre como `srv-web` no se pide) y los de la URL de acceso de las aplicaciones
  desplegadas en esa máquina o que van a uno de esos nombres (o a su forma corta: `https://srv41` en la de
  `srv41.example.org`; no al revés, porque `web` no dice de qué dominio es). A un equipo nunca se le mandan los nombres
  de otra máquina ni los de una aplicación que no está desplegada en ninguna.
- **Los de su certificado**: el que enseña ese puerto a quien pide la IP (su nombre y sus otros nombres). Un nombre con
  comodín (`*.example.org`) no se pide ni se completa con otros: los que cubre de esa IP ya van en los del inventario.
- **Los de las webs que ya se han encontrado por su nombre** en ese puerto, para volver a leerlas.

Cómo los pide:

- **Siempre a la misma IP**: el nombre no se busca en el DNS ni sirve para ir a otra parte. Solo va en la petición: en
  el saludo TLS (lo que se llama SNI, para que el servidor elija la web y su certificado) y en la cabecera Host, como
  un navegador que abre `https://intranet.example.org/` cuando ese nombre es esa IP.
- **Con las mismas reglas** que a la IP: los mismos límites, lo mismo que se manda y las mismas redirecciones. Una que
  va al mismo nombre (o a la IP) se sigue; una que va a otro nombre se apunta y no se sigue.
- **Solo nombres que valen**: lo que trae un certificado lo ha escrito cualquiera. No se pide lo que no es un nombre
  normal: con caracteres raros o invisibles, espacios, partes vacías, demasiado largo, que parece una IP, `localhost`...
  Los nombres con otras letras (`bücher.example.org`) se piden como lo hace un navegador (`xn--bcher-kva.example.org`).
- **Pocos, y por turnos**: de cada puerto, las webs ya encontradas por su nombre y, de los nuevos, 10 como mucho cada
  vez: primero los de las aplicaciones desplegadas en ese puerto, y después los demás del inventario y los del
  certificado (estos, mientras el puerto tenga menos de 10; las descartadas no cuentan) por turnos: primero los que no
  se han pedido nunca y luego los que hace más que no se piden. Así, si no caben todos, en unas pocas lecturas se
  prueban todos. De un certificado se miran sus 200 primeros nombres. En cada escaneo, 30 lecturas por nombre a una
  misma IP y 1000 en total (primero las de las webs ya encontradas), y 4 a la vez a una misma IP. Lo que se queda
  fuera lo cuenta el resultado del escaneo.
- **Cuándo**: los nombres nuevos se prueban cuando se lee la web de la IP (si responde como web, o si no saluda sin
  nombre: hay servidores que sin nombre cortan). Una web ya encontrada por su nombre se vuelve a leer como las demás:
  a las 20 horas si se leyó bien (también si enseñaba lo mismo que la de la IP), a las 2 si falló.

**Una fila más solo si es otra web**: la leída por un nombre tiene su fila si responde y enseña algo distinto de la de
la IP en ese mismo puerto (otro título, otro código, otra página, otro servidor, otro certificado...). Se compara con
la de la IP leída en el mismo escaneo o, si esa no toca (cada una se lee con su tiempo) o ahora no responde, con lo
último que se leyó bien de ella. Si da lo mismo que la de la IP, no responde o acaba en otro puerto (de `http://` a
`https://`, que ya se lee por su cuenta), no se apunta: así un servidor con una sola web no llena la lista con una
fila por cada nombre suyo. La fila lleva el nombre en su URL y su ficha dice con qué nombre se leyó. Si una que ya
tiene su fila deja de enseñar algo suyo (el servidor ya no tiene esa web y enseña la de por defecto), se queda lo de
antes, con el porqué en el último error, y no cuenta como vista: si sigue así, la limpieza la borra (abajo, [Cuándo
desaparece](#cuándo-desaparece)).

**Su certificado**: el escaneo de puertos lee también el certificado de cada nombre (ver [El
escáner](escaner.md#los-certificados-de-los-puertos-https)) y cada web sale con el suyo. El mismo certificado leído
con varios nombres se apunta una vez.

## Lo que no hace

- No sale a internet ni lee otras IPs que las del escaneo de puertos. De cada IP lee solo los puertos web que ha
  visto abiertos, también al seguir una redirección.
- No busca nombres en el DNS: los nombres con los que pide una web solo van en la petición, a la misma IP. Tampoco
  adivina nombres: solo prueba los que ya conocen el inventario o el certificado.
- No entra en ninguna web: no rellena formularios, no sigue enlaces, no ejecuta su código ni guarda la página; del
  HTML solo busca el título.
- No cambia nada del inventario por su cuenta: solo apunta lo leído en esta lista.
- No avisa de nada: lo que está expuesto sin contraseña (la API de Docker, un Elasticsearch...) lo avisa el escaneo
  de puertos con el aviso S, y está en [Servicios expuestos](escaner.md#servicios-expuestos).

Lo que llega de la red lo ha escrito cualquiera: se guarda limpio y recortado (el título, como mucho 200 caracteres) y
se enseña siempre como texto. Solo la URL de la web es un enlace, y solo si es `http://` o `https://`: se abre en otra
pestaña, sin decirle a la web de dónde vienes. «Redirige a» no es un enlace.

## La lista

Cada fila es una web: la de un puerto pedida a la IP y, en un servidor con varias webs, una más por cada nombre que
enseña otra (arriba). Con el título (sin título, «Sin título»), la URL (la leída por un nombre, con ese nombre), la
máquina de la IP, el puerto, el código HTTP, el servidor, el certificado con su caducidad, cuándo se vio por última
vez y el estado. Con **Columnas** se añaden el **Nombre** con el que se leyó (vacío, la de la IP), la IP, la primera
vez vista, el tipo de contenido y el último error.

El **Estado** no es solo el de la revisión: dice también si la web ya está en el inventario.

| Estado | Qué es |
|---|---|
| **Por revisar** | Nueva, responde como web y no está en el inventario. Es lo que se abre por defecto y lo que cuenta Inicio |
| **Ya en el inventario** | Nueva, pero ya hay una aplicación que va a ella (abajo): sale con el enlace a esa aplicación |
| **Sin web** | Nueva, pero su puerto nunca ha respondido como web (el último error dice por qué) |
| **Dada de alta** | Se dio de alta como aplicación: sale con el enlace a ella |
| **Descartada** | Alguien dijo que no es una aplicación (o no interesa) |

Se pueden marcar varios estados a la vez; sin ninguno marcado, salen todas. Los demás filtros: **Buscar** (el título,
la URL, el nombre con el que se leyó, el servidor, adónde redirige, la IP, su nombre DNS y el nombre de la máquina),
**Máquina** y **Código HTTP** (2xx, 3xx, 4xx, 5xx o sin respuesta).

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

Lo de arriba es de la web pedida a la IP. Una **leída por su nombre** es una de las varias webs que puede haber en ese
puerto, y un despliegue o el puerto abierto no dicen cuál de ellas es. Así que está en el inventario solo si la **URL
de acceso** de una aplicación va a ese nombre y a su puerto (o al de «Redirige a» si manda a su mismo nombre o a su
máquina) **y** el inventario pone esa aplicación en su máquina: está **desplegada en ella** (en cualquier puerto) o el
nombre de la URL es uno de los de su máquina (el nombre DNS de una de sus IPs o el de la máquina; en una IP sin
máquina, su nombre DNS). Entonces el nombre corto vale por el largo. Su nombre puede venir del certificado, que lo ha
escrito cualquiera, y una copia de una aplicación en otro equipo no es esa aplicación: si la aplicación está
desplegada en otra máquina, o en ninguna, la web sigue por revisar, y su ficha lo dice («La URL de acceso de «A» va a
este nombre, pero no está desplegada en «proxy01»…»).

**Detrás de un proxy inverso**: si `a.example.org` es la aplicación A, desplegada en el servidor que hay detrás
(`srv-web`, puerto 8080), y el proxy (`proxy01`) la sirve en su 443 con ese nombre, el escáner la lee en la IP del
proxy. Para que esa web cuente como ya en el inventario, añade a la aplicación A también su **despliegue en el proxy**
(`proxy01`, puerto 443, con la función «Proxy inverso», por ejemplo). El aviso de la ficha lleva a eso.

Y la **pedida a la IP** de un puerto con webs leídas por su nombre no cuenta con las aplicaciones de esas (con la que
se dio de alta cada una y las que van a ellas por su URL): son otras webs de ese puerto, no la que enseña a la IP. Así,
dar de alta una leída por su nombre, que crea su despliegue en la máquina y ese puerto, no saca de «Por revisar» la
web por defecto del servidor. Salvo una: la leída por el nombre al que manda la de la IP (su «Redirige a» o la URL del
final, a ese nombre y a uno de sus puertos). La web de la IP que solo redirige a `https://wiki.example.org/` lleva a
esa, así que cuenta con lo suyo: su despliegue, y las aplicaciones de la leída por ese nombre («redirige a su URL de
acceso»).

## Cómo se revisa

En la ficha de cada una están el estado, las aplicaciones del inventario que van a ella (y por qué) y los botones.
Solo ellos cambian el estado y quién la revisó y cuándo; **Editar** solo cambia los comentarios.

- **Dar de alta como aplicación**: abre el formulario de una aplicación nueva, relleno con lo leído:
  - el **nombre**, el título de la página; sin título, el nombre con el que se leyó o, la de la IP, el nombre DNS de
    la IP (o la IP), con el puerto si no es el de siempre (`intranet:8080`). Si ya hay una aplicación que se llama así,
    el título lleva eso detrás, entre paréntesis («Intranet (intranet:8080)»);
  - la **URL de acceso**, la de la web o, si manda a su misma máquina (a su IP o a un nombre suyo), la de «Redirige
    a»; si va a la IP, con el nombre con el que se leyó la web o, la de la IP, con su nombre DNS, si lo tiene;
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
  una con su estado (y su nombre, la leída por un nombre), y el enlace a la lista con esas mismas.
- **La ficha del puerto abierto, del certificado y del despliegue**: en «Relacionado».
- **El buscador de arriba**, solo a quien puede ver las apps encontradas: las encuentra por lo mismo que **Buscar** de
  la lista (el título, la URL, el nombre con el que se leyó, adónde redirige, el servidor, la IP, su nombre DNS y el
  nombre de la máquina; ver [Buscar](buscar.md)), de todos los estados. Cada una sale con su estado, el de la lista
  (Por revisar, Ya en el inventario, Sin web, Dada de alta o Descartada) y, debajo, su URL, adónde redirige, la
  máquina y el servidor, como texto.

## Cuándo desaparece

La limpieza diaria borra las nuevas que no se ven desde hace 30 días y las descartadas que no se ven desde hace 180.
La pedida a la IP se ve cada vez que su puerto se ve abierto; la leída por un nombre, solo cuando se lee y enseña algo
suyo (arriba). Las dadas de alta no las borra: dicen de dónde salió cada aplicación. Si el puerto vuelve a abrirse (o
el nombre vuelve a enseñar su web), el escáner la vuelve a apuntar, como nueva. Al borrar una dirección IP, sus
puertos abiertos se borran con ella, y sus apps encontradas también.

## Quién puede

Las ven los dos grupos. «Uso diario» las revisa (descartar, volver a mostrar y los comentarios) y las da de alta, que
pide además poder crear aplicaciones y despliegues (los dos, en «Uso diario»); no las borra. La administración,
también. No hay «Añadir»: la lista la llena el escáner.

## Exportar

**Exportar** de la lista da lo leído y la revisión (con el nombre con el que se leyó cada una), con el estado de la
tabla de arriba, en Excel o CSV. No se vuelve
a importar ni va en el Excel de todo el inventario: la vuelve a llenar el escáner.
