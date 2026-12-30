# Guía de uso

Para las organizaciones que instalan el inventario: cómo se pone en marcha y cómo se usa cada parte. Lo técnico
(Docker, variables de entorno, el pipeline, desarrollar) está en el [README](../../README.md).

Las capturas salen de los datos de ejemplo (`manage.py datos_de_ejemplo`): una organización inventada, con nombres,
MACs y dominios de mentira.

## Para empezar

1. [Instalar: la primera hora](instalar.md). Qué decidir antes de instalar, comprobar la huella de las imágenes,
   cargar los datos con el Excel de inventario y qué hacer nada más arrancar.
2. [Primeros pasos](primeros-pasos.md). La lista de Inicio: sedes, segmentos, personas, máquinas, escáner y cuentas,
   en ese orden y por qué.

## El día a día

- [Las fichas](fichas.md). Qué reúne la ficha de cada cosa (sus datos, las tarjetas con lo que se sabe de ella en
  otras tablas y «Relacionado») y, en detalle, las de la sede y la ubicación (lo que hay en cada sitio), la del grupo
  de personas (sus personas, lo que usa y lo que está a su nombre), la del proveedor (lo que le compramos y lo que
  hay que renovar con él), lo que pasa si falla una aplicación o se para una máquina (a qué aplicaciones y a quién
  afecta) y la de la persona, que es su página de usuario (lo que tiene, de lo que es responsable, lo que tuvo y,
  si se va, «Liberar sus licencias»).
- [Buscar](buscar.md). El buscador de arriba y «Buscar» de cada lista: sin tildes ni mayúsculas, cada palabra en
  algún campo, da igual cómo se separe («zentro gate», «zentro-gate» y «zentrogate» son lo mismo), qué mira cada
  tabla y qué no se busca nunca (los secretos).
- [Categorías y menú](categorias-y-menu.md). Cada organización define sus categorías de máquina (Portátil,
  Hipervisor, Switch...) y el menú sale de ellas.
- [Máquinas](maquinas.md). Sus cuatro estados, las retiradas (fuera de la lista y de los desplegables de lo nuevo),
  la fecha de baja, cuándo se vio cada una por última vez y cómo crear lo que falta en un desplegable (una persona,
  una ubicación) sin salir del formulario.
- [Importar y exportar](importar-y-exportar.md). Plantillas en Excel o CSV, la revisión de cada fila antes de
  guardar, lo exportado, que se puede volver a importar, y el Excel entero en una instalación con datos: fusionar o
  sobrescribir (con su copia cifrada).
- [El escáner](escaner.md). ARP y ping cada 5 minutos (o los de Ajustes), los estados de las IPs, los avisos, los
  puertos abiertos, qué hay en cada uno (y los servicios expuestos sin contraseña) y el escaneo amplio de todos los
  puertos.
- [Equipos descubiertos](equipos-descubiertos.md). La cola de lo que ve la red y no está en el inventario: cómo se
  apunta cada equipo, cómo se revisa (dar de alta, asociar o ignorar), lo que se calcula y cuándo desaparece.
- [Apps encontradas](apps-encontradas.md). Las webs de los puertos abiertos de la red interna: qué lee el escáner de
  cada una (y qué no, también las varias webs de un mismo servidor, por su nombre), cuáles ya están en el inventario y
  cómo se revisan (darlas de alta como aplicación, con su despliegue, o descartarlas).
- [Periféricos](perifericos.md). El nº de inventario (único, también frente a las máquinas), la pantalla y las
  conexiones (campos personalizados), quién tiene cada periférico (responsable, departamento y máquina a la que está
  conectado), su fecha de baja y su última verificación; el formulario con su sede, los filtros (Garantía, «Sin
  verificar en más de 1 año»...) y «Marcar verificados»; los tipos de periférico de cada organización (Monitor,
  Cámara, Micrófono...), con su plural, su icono, su sitio en el menú y si se prestan.
- [Préstamos](prestamos.md). Lo que se deja a una persona por un tiempo (una máquina de usuario o un periférico):
  qué se puede prestar, los estados, «Devolver», quién lo entregó y la pestaña en las fichas.
- [Líneas móviles](lineas-moviles.md). El número y la SIM de cada móvil o router: el formato internacional, los
  estados y la fecha de baja, quién la usa, el coste, el fin de permanencia y dónde se ven.
- [Mapa de red](mapa-de-red.md). Las ubicaciones con todo lo que tienen dentro y cómo se unen, en tres niveles al
  acercarse (de lejos, el resumen de cada ubicación; muy cerca, cada máquina virtual y los cables), cómo resaltar las
  máquinas de una red o dibujar las redes (nivel 3), cómo buscar máquinas en él (todas a la vez, también las virtuales
  y las de un grupo) y cómo se quita una ubicación del mapa.
- [Vista de cables](diagrama-de-red.md). Los equipos y sus cables, con su velocidad y agrupados por ubicación:
  el uplink lento en rojo, los filtros por sede, segmento y alrededor de una máquina, y cómo moverse con cientos de
  equipos.
- [Enlaces sugeridos](enlaces-sugeridos.md). Los cables que seguramente hay y no están apuntados (por la tabla de
  MACs de los switches, la descripción de los puertos o la ubicación), con su porqué y su confianza: crearlos,
  ajustarlos antes o descartarlos.
- [Historial y registro de cambios](historial.md). Quién cambió qué, cuándo y por qué, venga de la web, del
  escáner o de una importación; las notas, y cómo descargarlo todo en Excel o CSV.

## Administrar

- [Ajustes](ajustes.md). Nombre, logo, pie, moneda y separador decimal, enlace al código, catálogos, días de aviso,
  VRF, escáner, escaneo de puertos y el doble factor obligatorio.
- [Exportar a Nagios](nagios.md). La configuración de Nagios con lo que hay en el inventario (Ajustes → Nagios):
  qué se vigila de cada cosa, los grupos, los padres, las claves de SNMP y cómo instalarla.
- [Campos personalizados](campos-personalizados.md). Datos propios en cualquier tabla, sin programar.
- [Permisos y cuentas](permisos-y-cuentas.md). La primera cuenta, los grupos «Solo lectura» y «Uso diario» y el
  superusuario.
- [Doble factor](doble-factor.md). El código del móvil además de la contraseña: activarlo con el código QR, los
  códigos de recuperación, hacerlo obligatorio (Ajustes → Seguridad) y quitárselo a quien pierde el móvil.
- [Entrar con el dominio](ldap.md). Las cuentas del dominio (Directorio Activo u otro LDAP), en Ajustes → Dominio:
  «Probar conexión», «Solo lectura» al entrar y el permiso de edición que das tú.
- [Copias de seguridad](copias.md). La copia diaria, dónde queda y cómo se restaura.
- [La huella de las imágenes](huella-de-las-imagenes.md). Comprobar que el servidor arranca las imágenes que
  construyó y examinó el pipeline, y llevarlas a un servidor sin internet con docker save y docker load.
- [Comprobación de datos y limpieza diaria](comprobacion-de-datos.md). Lo que hay que mirar a mano (notas de la
  migración, proveedores sin uso) y lo que se borra solo cada día.
- [SNMP](snmp.md). Los perfiles de acceso, probar la lectura de un switch o un router, la lectura periódica y la
  página «Lecturas SNMP», y el cortafuegos del servidor (la aplicación solo lee los equipos).
- [La API de los cortafuegos](cortafuegos.md). La tabla ARP (y el sistema y los puertos) de los cortafuegos que no la
  dan por SNMP, por su API XML: la cuenta de solo lectura en el cortafuegos, la huella de su certificado, obtener la
  clave de API y las tres órdenes que lee.
- [Proxmox VE y vCenter](hipervisores.md). Las máquinas virtuales al día solas, por la API de su hipervisor: el token
  o la cuenta de solo lectura, qué lee y qué cambia (el host, el clúster, las vCPU, la memoria, el disco y si está
  Activa o Apagada), las nuevas a la cola de equipos descubiertos y las que ya no están, en los avisos.
- [Gestión remota por Redfish](redfish.md). El nº de serie, el modelo, el nombre y las MAC del servidor de cada iDRAC,
  iLO o BMC, con un usuario de solo lectura: el perfil, ponérselo a las gestiones remotas, confirmar su destino (su IP,
  su producto y la huella de su certificado), cómo se asocia a su máquina y lo que propone para ella.
- [Sondas](sondas.md). Una máquina pequeña con solo Docker en un segmento al que no llega el escáner del servidor:
  lee su red y se la manda al central por HTTPS, que la apunta como si la hubiera leído él. Darla de alta (su token,
  una sola vez), instalarla con una orden, el cortafuegos (de la sonda al 443 del central, nada más), actualizarla,
  revocarla y qué hacer si falla.
- [Switches por SNMPv3](switches.md). Cómo preparar los Juniper EX, los HPE Aruba (ArubaOS-Switch y AOS-CX) y los
  Extreme (EXOS, Enterasys y VOSS) para leerlos por SNMPv3, de solo lectura y solo desde el servidor, con LLDP, y qué
  se lee de cada uno.

## Dónde está cada cosa

| En el menú | Qué hay |
|---|---|
| IPs | Segmentos (con sus IPs, su ocupación y sus avisos), conflictos de IP, puertos abiertos y avisos del escáner (desde ahí, «Lecturas SNMP»: cómo va la lectura SNMP de cada equipo) |
| Conexiones | Los puertos de red de cada equipo (switch, router, firewall...), las MACs que ve cada switch en sus puertos y los enlaces (cables) entre equipos; el [mapa de red](mapa-de-red.md) (las ubicaciones con lo que tienen, los segmentos y cómo se unen, con más detalle al acercarse) y la vista de cables: el diagrama físico de la red con sus velocidades; y los [enlaces sugeridos](enlaces-sugeridos.md): los cables que seguramente hay y no están apuntados |
| Descubrimiento | Equipos descubiertos (lo que ve la red y no está en el inventario; se abre con los pendientes), [apps encontradas](apps-encontradas.md) (las webs de los puertos abiertos, para darlas de alta como aplicaciones; se abre con las que hay que revisar), [servicios expuestos](escaner.md#servicios-expuestos) (los puertos abiertos con algo que cualquiera puede usar sin contraseña) y perfiles de acceso: cómo entra la aplicación a leer los equipos por SNMP o, los cortafuegos y los clústeres de [Proxmox VE y vCenter](hipervisores.md), por su API |
| Máquinas de usuario, Servidores, Comunicaciones y seguridad, Dispositivos | Una opción por cada categoría de máquina (en Comunicaciones y seguridad, los switches, routers, firewalls, puntos de acceso wifi, WAF...) |
| Periféricos | Una opción por cada tipo de periférico (Monitores, Cámaras, Micrófonos, Otros periféricos... los del catálogo) y todos los periféricos |
| Personas | Las personas (por defecto, las que siguen; las que ya no están, con el filtro Activo), sus grupos (uno dentro de otro, cada uno con su responsable: se ven por su ruta, «Informática / Sistemas»), las máquinas que tienen a su cargo y los [préstamos](prestamos.md) (lo que se les deja por un tiempo, una máquina de usuario o un periférico: los que están por devolver y los vencidos tienen su opción) |
| Aplicaciones | Las aplicaciones, en qué servidores está desplegada cada una y el mapa de dependencias (qué necesita cada una). La ficha enseña sus certificados: los que la aplicación usa y el de su URL, que es el no retirado que cubre la máquina de su URL de acceso y caduca más tarde, aunque nadie lo haya marcado; si caduca pronto, avisa (en azul si se renueva solo) y, si ya caducó, en rojo. En Software, el catálogo; el software instalado en cada máquina lleva su origen: A mano, Importación, Automático (lo leído por SNMP en los servidores, con su «Última vez visto»: lo que no está en el catálogo se da de alta en él, y lo que deja de verse se quita pasados los días de Ajustes; ver [SNMP](snmp.md#el-software-instalado-de-los-servidores)) o Auditoría (lo del fichero de una auditoría, que reemplaza en cada máquina al de la anterior; ver [El software de una auditoría](importar-y-exportar.md#el-software-de-una-auditoría)). |
| Licencias, Certificados | Cada uno con lo que está por renovar; las licencias, también a quién o a qué máquina están asignadas (las asignaciones vigentes ocupan puesto; «Liberar» le pone fin hoy sin borrarla, y la ficha de la licencia enseña quién la tuvo antes; dos periodos de la misma licencia y la misma persona o máquina no empiezan el mismo día: si una se liberó por error, cámbiala o bórrala). Una licencia que se renueva sola, mientras no caduca, sale en azul («Caduca pronto · se renueva sola»): no cuenta en las pendientes de Inicio, pero sí en «Por renovar»; lo mismo un certificado de renovación automática («Caduca pronto · renovación automática»). El importe es lo de cada pago y el coste anual lo pasa a un año según la periodicidad (las de pago único no suman); al pie de la lista, la suma de lo filtrado. El nº de serie y la huella SHA-256 de un certificado se pegan como vengan (con «:», espacios o guiones) y se guardan sin separadores; la huella, o si no la tiene, el nombre con la caducidad y el nº de serie, no se repiten. La renovación de un certificado dice a cuál sustituye: al guardarla, el anterior pasa solo a Retirado, y cada ficha enseña «Sustituye a» y «Lo renueva». El Origen (a mano o leído por el escáner) lo pone quien lo da de alta y no se cambia; la lista se filtra por él y por el proveedor. Los de Origen Escáner los da de alta el escaneo de puertos al leer el certificado de los puertos HTTPS, en la máquina de la IP; los autofirmados no se apuntan, y uno escrito a mano solo recibe su huella y la máquina, sin retirarse nunca solo (ver [El escáner](escaner.md#los-certificados-de-los-puertos-https)). Un certificado cubre su nombre (CN) y sus otros nombres (SAN); un comodín vale por una sola parte, como en los navegadores (`*.example.org` cubre `intranet.example.org`, pero no `example.org` ni `a.intranet.example.org`), y una IP solo la cubre un certificado que la lleva |
| Todo el inventario | Equipos físicos y máquinas virtuales de todas las categorías, MACs, accesos, [líneas móviles](lineas-moviles.md) (el número y la SIM de cada móvil o router, quién la usa y su permanencia; por defecto, sin las de baja), clústeres y Virtualización (cada clúster con sus hosts y las virtuales de cada uno) |
| Catálogos | Categorías de máquina, tipos de periférico, fabricantes, proveedores, modelos, sistemas operativos, sedes, ubicaciones, etiquetas, rangos y VRF |
| Administración | Registro de cambios, importar, el software de la auditoría, usuarios y permisos, campos personalizados, Ajustes (con Exportar a Nagios), las [sondas](sondas.md) de los segmentos lejanos y comprobación de datos |

Cada persona ve solo las opciones que le dejan sus permisos. Arriba, el buscador busca en todas las tablas que puede
ver lo mismo que «Buscar» de cada lista (máquinas, IPs, segmentos, personas y grupos, sedes y ubicaciones,
aplicaciones, software, licencias, certificados, periféricos, préstamos, líneas móviles, proveedores, accesos, equipos
descubiertos, MACs, MACs vistas, puertos de red y los catálogos) y, además, las máquinas y las personas por parecido
(«pc042» encuentra OFICINAPC042) y la red que contiene una IP. Si buscas una IP registrada, va directa a su ficha. Qué
mira cada tabla, en [Buscar](buscar.md).
