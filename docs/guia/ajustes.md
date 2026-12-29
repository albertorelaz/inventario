# Ajustes

Administración → Ajustes. Lo que cambia el administrador desde la aplicación, sin tocar el servidor. Solo lo ven
quienes pueden cambiar los Ajustes (los superusuarios). Cada cambio queda en el [registro de cambios](historial.md).

![La página de Ajustes](img/ajustes.png)

Los Ajustes vienen puestos desde la instalación (los crea la propia instalación de la base, con los valores por
defecto de cada uno): no hace falta guardarlos para que valgan. La moneda, los días y los minutos que se dejan vacíos
vuelven a su valor por defecto.

## Catálogos

Arriba, los enlaces a los catálogos de los que se eligen valores en el resto del inventario: **Categorías de
máquina**, **Sistemas operativos**, **Tipos de periférico**, **Ubicaciones** y **Campos personalizados**. Sale cada
uno si la aplicación ya lo tiene como tabla y tu cuenta puede verlo; los mismos están también en el menú (Catálogos y
Administración).

## Dominio

Debajo, la tarjeta **Dominio** dice si se entra con las cuentas del dominio (Directorio Activo u otro LDAP) y lleva a
su página: los servidores, la cuenta de búsqueda de solo lectura, el certificado de la CA, **Probar conexión** y el
permiso de cada cuenta del dominio. Quien entra la primera vez lo hace en «Solo lectura», y el permiso de edición se lo
das tú. No va en el fichero de **Descargar la configuración**. Todo, en [Entrar con el dominio](ldap.md).

## Organización

| Ajuste | Qué hace |
|---|---|
| **Nombre de la organización** | Sale arriba a la izquierda, en el título de cada página y en la de entrar. Vacío: «Inventario» |
| **Subtítulo** | Debajo del nombre. Viene puesto «Red e inventario» |
| **Texto del pie** | Al pie de cada página, junto al nombre (por ejemplo, el departamento) |
| **Logo** | PNG, JPEG o WebP, de 256 KB como mucho (SVG no, que puede llevar código). Se ve sobre fondo oscuro, a 40 píxeles de alto, también en la página de entrar. «Quitar el logo» lo borra |
| **Primeros pasos en Inicio** | La lista de lo que conviene hacer al empezar (ver [Primeros pasos](primeros-pasos.md)). Se quita sola cuando está todo hecho; desmárcala para quitarla antes, o márcala para volver a sacarla |

El logo se guarda en la base de datos: entra en las copias de seguridad sin hacer nada más.

## Formato

Cómo se escriben y se leen los números con decimales y los importes.

| Ajuste | Qué hace |
|---|---|
| **Moneda** | El código ISO de tres letras: EUR (por defecto), USD, GBP, CHF... Es la de los importes de licencias, certificados y líneas móviles. EUR, USD, GBP y JPY salen con su símbolo (`1.250,50 €`, `1,250.50 $`); las demás, con su código (`1.250,50 CHF`) |
| **Separador decimal** | Coma (`1.250,50`, por defecto) o punto (`1,250.50`). Es el de los decimales al importar un CSV o un Excel, el de los CSV que se descargan y el de los importes de las fichas y las listas |

Con la coma, al importar, `1.250` es mil doscientos cincuenta y `1,5` es uno y medio; con el punto, `1.250` es uno con
veinticinco y `1,250` es mil doscientos cincuenta. Un importe se puede escribir con la moneda delante o detrás
(`1.250,50 €`, `CHF 1.250,50`): es como lo escriben las fichas y los CSV, y así se vuelve a importar igual. El Excel
que se descarga lleva números, sin separador: lo pone Excel, según el idioma del ordenador.

## Código fuente

| Ajuste | Qué hace |
|---|---|
| **Enlace al código fuente** | Un icono de GitHub y «Código fuente» al pie de cada página |
| **Dirección del código fuente** | A dónde lleva ese enlace. Viene puesta la del proyecto; si tu organización tiene su propia copia, pon la suya |

## Licencias y certificados

| Ajuste | Qué hace |
|---|---|
| **Días de aviso de lo que caduca** | Una licencia o un certificado que caduca en estos días o menos sale «Caduca pronto», en Pendientes de Inicio y en el filtro «Por renovar» de su lista (que dice los días); una [línea móvil](lineas-moviles.md#por-renovar) cuya permanencia acaba en estos días o menos, en el «Por renovar» de las líneas. Por defecto, 90; de 1 a 3650 |

## Red

| Ajuste | Qué hace |
|---|---|
| **Usa VRF** | Tablas de enrutamiento virtuales, por si dos segmentos repiten las mismas direcciones. Casi ninguna organización las usa. Sin marcar, no sale nada de VRF: ni su página (tampoco escribiendo su dirección: «no encontrada») ni su columna en segmentos, rangos e IPs. Se marca solo al importar un Excel que trae VRFs ([Importar y exportar](importar-y-exportar.md#la-importación-global-y-el-orden-de-las-hojas)) |
| **Días de IP reciente** | Una IP que ha respondido en estos días está en uso (●); si respondió antes, es dudosa (◐). Por defecto, 7; de 1 a 365 |
| **Días sin responder para candidata a liberar** | Una IP asignada que lleva estos días sin responder pasa a «Candidata a liberar» (○). Por defecto, 45; tienen que ser más que los días de IP reciente |

El escáner solo recorre los segmentos sin VRF (la tabla global).

## Escáner

Lo que el escáner y el descubrimiento hacen solos. Vacíos, vuelven a su valor por defecto.

| Ajuste | Qué hace |
|---|---|
| **Minutos entre pasadas del escáner** | Cada cuánto hace el escáner su ping y su ARP (lo lee el contenedor del descubrimiento al programar cada pasada). Los plazos que cuentan pasadas (un segmento que va con retraso, un corte del histórico) se calculan con este valor. Por defecto, 5; de 1 a 60 |
| **Horas sin responder para Apagada** | Una máquina Activa que lleva estas horas sin verse pasa sola a Apagada, y vuelve a Activa cuando se la ve otra vez. Se mira al final de cada pasada del escáner y de cada lectura SNMP, y solo donde el descubrimiento sigue mirando (ver [Activa y Apagada, solas](escaner.md#activa-y-apagada-solas)). Por defecto, 24: un PC que se apaga por la noche no cambia de estado cada tarde |
| **MACs por puerto sin avisar** | Un puerto de switch donde se ven más MACs a la vez (un punto de acceso, un hipervisor, un switch sin gestión) no da avisos de equipo desconocido. Se mira cada vez que se aplica la tabla de MACs leída de un switch. Por defecto, 5 |
| **Días que se guardan los avistamientos** | Cuándo respondió cada IP (su histórico): lo más antiguo se borra. Lo usa la [limpieza diaria](comprobacion-de-datos.md#la-limpieza-diaria), cada día a las 00:00 UTC. Por defecto, 365 |
| **Minutos entre consultas SNMP** | Cada cuánto se leen por SNMP los equipos con perfil de acceso (en los switches y routers, sus puertos, las MACs que ven y sus vecinos): el contenedor `lecturas` (que arranca con el descubrimiento) lanza la [lectura periódica](snmp.md#la-lectura-periódica) cada estos minutos, en punto, y los vuelve a leer cada vez. Para el aviso de equipo desconocido, «a la vez» es lo visto con un margen de estos minutos, y de una hora como mucho. Por defecto, 60; de 5 a 1440 |

Cada uno lo lee lo que lo usa cada vez que se lanza: un cambio vale desde la siguiente pasada, lectura o limpieza, sin
reiniciar nada.

## Escaneo de puertos

| Ajuste | Qué hace |
|---|---|
| **Frecuencia del escaneo de puertos** | Cada hora, Cada 3 horas (la de siempre), Cada 6 horas, Diaria o Semanal. El ping y el ARP siguen con sus pasadas (los minutos entre pasadas del escáner) |
| **Puertos que busca el escáner** | Vacío: unos 260, los más comunes (servicios, gestión, bases de datos, aplicaciones, hipervisores...). O una lista con rangos, separados por comas: `1-1024, 3389, 8006`. Como mucho, 20.000 puertos |
| **Escaneo amplio** | No (la de siempre), Cada día, Cada semana o Cada 30 días. Busca en todos los puertos TCP, no solo en los de arriba, para encontrar lo que se ha publicado en un puerto raro. Va aparte del escaneo de puertos y despacio. No recorre los segmentos de una [sonda](sondas.md) |
| **Puertos del escaneo amplio** | Vacío: todos (1-65535). O una lista con rangos: `1-10000, 27017` |
| **Ritmo del escaneo amplio** | Conexiones por segundo, como mucho, entre todas las IPs: 300 si no dices otro, de 10 a 5000. Con 50 IPs y todos los puertos, a 300 por segundo tarda unas 3 horas. Más rápido acaba antes, pero carga más la red y sus cortafuegos |

Cómo funciona el escaneo de puertos y qué hacer con lo que encuentra: [El escáner](escaner.md#puertos-abiertos). El
escaneo amplio, cuánto tarda y lo que hay que tener en cuenta en el cortafuegos: [El escaneo
amplio](escaner.md#el-escaneo-amplio).

## Software instalado

Lo que hace la lectura SNMP con el software de los servidores (ver [El software instalado de los
servidores](snmp.md#el-software-instalado-de-los-servidores)). Valen desde la siguiente lectura.

| Ajuste | Qué hace |
|---|---|
| **Días sin ver un programa para quitarlo** | Lo que la lectura SNMP apuntó sola en un servidor y ya no ve se quita de él pasados estos días, en una lectura que lee entera su tabla de software. Lo apuntado a mano o importado no se quita nunca, ni lo que tiene comentarios, campos personalizados o notas de una persona. Por defecto, 7; de 1 a 3650 |
| **Programas que no se apuntan** | Uno por línea, sin mirar mayúsculas; `*` vale por cualquier texto (`lib*`, `*-doc`). Se compara con el nombre del programa, sin su versión. Como mucho, 200 líneas de 100 caracteres, y una que es solo `*` no vale. La lectura SNMP no los apunta, aunque estén en el catálogo, y quita de las máquinas los que apuntó ella |

## Seguridad

| Ajuste | Qué hace |
|---|---|
| **Doble factor obligatorio** | Quién tiene que entrar con un código del móvil además de la contraseña: **Nadie: cada uno decide** (por defecto), **Los superusuarios** o **Todos**. Quien lo tiene que usar y aún no lo ha activado, al entrar solo puede activarlo. Sin la clave de cifrado del servidor (`INVENTARIO_CLAVE_CIFRADO`, en el `.env`) no se puede hacer obligatorio. Cada uno puede activarlo aunque no sea obligatorio |

Todo sobre el doble factor, en [Doble factor](doble-factor.md).

## Descargar y cargar la configuración

Abajo, **Descargar la configuración** da un fichero `configuracion.json` con todos estos ajustes (también el formato y
los plazos) y el logo; **Cargar la configuración** los pone desde uno de esos ficheros. Lo que el fichero no trae (uno
hecho antes de que hubiera la moneda o los plazos) se queda como está. Ver [Copias de seguridad](copias.md).

## Exportar a Nagios

Al final, la tarjeta **Nagios** lleva a **Exportar a Nagios**: un .zip con la configuración para vigilar con Nagios
los equipos en uso, las webs de las aplicaciones, los puertos abiertos y los certificados. Todo, en [Exportar a
Nagios](nagios.md).

## Lo que no está en Ajustes

Lo que se configura en el servidor, en el `.env`: los nombres e IPs con los que se entra, la zona horaria, las IPs del
primer acceso, si arranca el escáner... Ver [Variables de entorno](../../README.md#variables-de-entorno).
