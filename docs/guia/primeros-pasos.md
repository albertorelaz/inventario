# Primeros pasos

Al instalar, Inicio enseña la lista de lo que conviene hacer, en orden. Cada paso se da por hecho solo, mirando los
datos: no hay que marcar nada.

![Inicio con la lista de primeros pasos: seis hechos y uno pendiente](img/inicio.png)

| Paso | Se da por hecho cuando... | Dónde se hace |
|---|---|---|
| El nombre y el logo de tu organización | Ajustes tiene nombre (el logo es opcional) | Administración → Ajustes |
| Las sedes | hay al menos una sede | Catálogos → Sedes |
| Los segmentos de red | hay al menos un segmento | IPs → Segmentos |
| Las personas | hay al menos una persona | Personas → Personas, o su plantilla |
| Las máquinas | hay al menos una máquina | La plantilla de cada categoría |
| El escáner | el escáner ha hecho al menos una pasada buena en algún segmento | En el servidor (ver [El escáner](escaner.md)) |
| Las cuentas de tus compañeros | hay más de una cuenta | Administración → Usuarios y permisos |

Los pasos hechos salen juntos en una línea, tachados; los que faltan, uno por línea con su botón. La lista solo la ve
quien puede cambiar los Ajustes (en la práctica, los superusuarios). Se quita sola cuando está todo hecho. **Ocultar** la quita antes; se vuelve a sacar en Ajustes, con «Primeros pasos en Inicio».

Si has cargado los datos con el Excel de inventario ([Cargar los datos](instalar.md#cargar-los-datos)), las sedes,
los segmentos, las personas y las máquinas ya salen hechos: quedan el nombre de tu organización, el escáner y las
cuentas.

## El orden, y por qué

1. **Las sedes y sus ubicaciones** (CPD, plantas, armarios...). Una ubicación puede estar dentro de otra, hasta 10
   niveles: el Rack 1 dentro del CPD. Su nombre no se repite entre las que están en el mismo sitio (aunque cambien
   las mayúsculas), pero sí en sitios distintos: un «Armario 1» en cada planta. Una que ya tiene algo dentro no cambia
   de sede (lo de dentro se quedaría en la otra). Las plantillas de máquinas y periféricos buscan la ubicación por su
   nombre, así que tienen que existir antes.
2. **Los segmentos**, con sus rangos (Catálogos → Rangos y DHCP): «DHCP dinámico» lo reparte el servidor DHCP (la
   máquina que lo reparte, el router, el cortafuegos o el servidor, se apunta en «Servidor DHCP» cuando ya esté dada
   de alta, o en el mismo Excel que ella); «Reservado» son IPs apartadas para algo, que nunca se proponen como libres.
   Un rango tiene que caer dentro de un segmento ya dado de alta, sin cruzar a otro ni pisar uno de los que tiene
   dentro (en un /16 con sus /24, el rango va dentro de un /24 o fuera de todos). Marca **Escanear** en los que
   quieras vigilar.
3. **Las personas, antes que las máquinas**: así la columna «Responsable» de la hoja «Máquinas» la encuentra al
   importarla. Los departamentos (Personas → Grupos de personas) tienen que existir antes que las personas: uno
   puede estar dentro de otro («Informática / Sistemas»), pero su nombre no se repite en toda la base (para una
   segunda «Secretaría», uno compuesto: «Informática - Secretaría»).
4. **Las máquinas**. Cada categoría tiene su plantilla. Revisa antes las categorías: son las del menú (ver
   [Categorías y menú](categorias-y-menu.md)).
5. **El escáner**. Arranca en el servidor con `COMPOSE_PROFILES=descubrimiento` y recorre cada 5 minutos (o los de
   [Ajustes](ajustes.md#escáner)) los segmentos marcados «Escanear». Con las máquinas ya cargadas, sabe qué MAC espera
   en cada IP.
6. **Las cuentas** de tus compañeros, cada una con su grupo de permisos (ver
   [Permisos y cuentas](permisos-y-cuentas.md)). Con el dominio activado, cada uno entra con su usuario del dominio
   y su cuenta se crea sola, en «Solo lectura»; el permiso de edición se lo das en Ajustes → Dominio. El paso se da
   por hecho cuando entra el primero ([Entrar con el dominio](ldap.md)).

Después vienen las aplicaciones, las licencias, los certificados y los periféricos, cada uno con su plantilla. Todo
lo que se carga de una vez está en [Importar y exportar](importar-y-exportar.md).

## Lo que enseña Inicio

Cada parte sale solo a quien puede ver lo que resume (una cuenta sin grupo todavía no ve nada, y Inicio se lo
dice).

- **Cuatro recuadros**: segmentos, direcciones IP registradas, equipos físicos y máquinas virtuales. Cada uno lleva a
  su lista.
- **Direcciones IP por estado**: la barra de todas las IPs registradas. Cada estado lleva a su lista (qué significa
  cada uno, en [El escáner](escaner.md#los-estados-de-una-ip)).
- **Pendientes**: IPs a revisar, candidatas a liberar, conflictos de IP y licencias y certificados por renovar (los
  que no están retirados y ya han caducado o caducan en los días de aviso de [Ajustes](ajustes.md), 90 por defecto,
  o menos). Los de renovar salen en rojo si alguno ya ha caducado y en naranja si no. Detrás, lo de cada parte del
  inventario, cada línea solo a quien puede ver su lista:
  - **Equipos descubiertos pendientes**: los que el descubrimiento ha visto y nadie ha revisado todavía. Lleva a la
    cola, que sin filtros enseña los pendientes (ver [Equipos descubiertos](equipos-descubiertos.md)).
  - **Software sin soporte instalado**: los programas del catálogo cuyo fin de soporte ya pasó y que siguen
    instalados en alguna máquina sin retirar. Solo la ve quien puede ver el catálogo de software. Lleva a la lista de
    Software con los filtros «Sin soporte: Sí» e «Instalado: Sí».
  - **Garantías de máquinas que caducan pronto** y **Garantías de periféricos que caducan pronto**: las de lo que no
    está retirado y acaba entre hoy y los días de aviso de Ajustes. Las ya vencidas no salen: un equipo viejo fuera
    de garantía es lo normal. Cada una lleva a su lista, filtrada por las garantías que caducan pronto. La lista de
    periféricos enseña también los retirados, así que puede tener alguna fila más que el número de Inicio.
  - **Préstamos vencidos**, en rojo: los que no se han devuelto y tenían la devolución prevista antes de hoy. Uno sin
    devolución prevista no vence nunca. Solo la ve quien puede ver los préstamos, y lleva a su lista con el estado
    «Vencido».
  - **Líneas por renovar**, en naranja: las líneas móviles que no están de baja y cuyo fin de permanencia llega entre
    hoy y los días de aviso de Ajustes. Las que ya lo pasaron no cuentan, porque ya no tienen permanencia. Solo la ve
    quien puede ver las líneas móviles, y lleva a su lista con la permanencia «Por renovar».

  Todas salen aunque sean 0 (en gris): así se ve que no queda nada.
- **Personas que se van con cosas**: las que ya no están o tienen una fecha de baja ya pasada o dentro de los días de
  aviso de Ajustes, y todavía tienen periféricos, préstamos sin devolver, líneas móviles que no están de baja,
  licencias o máquinas de las que son responsables (sin lo retirado), por su fecha de baja. Cada una con lo que
  tiene en números, enlazados a su lista, y su nombre lleva a su ficha, con la tarjeta «Se va» y el botón «Liberar
  sus licencias» ([Las fichas](fichas.md#cuando-alguien-se-va)). Solo la ve quien puede ver personas, y solo
  cuenta lo que esa cuenta puede ver. No sale si no hay ninguna.
- **Segmentos**: cómo los ve el escáner, su ocupación, cuántas IPs libres quedan y cuántas tienen algo pendiente
  (a revisar, candidatas o en conflicto). Los segmentos que agrupan otros (un /16 con sus /24) no salen: cuentan sus
  subsegmentos.
- **Últimos cambios en IPs**, con su motivo.
