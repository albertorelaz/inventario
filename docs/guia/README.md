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

- [Categorías y menú](categorias-y-menu.md). Cada organización define sus categorías de máquina (Portátil,
  Hipervisor, Switch...) y el menú sale de ellas.
- [Importar y exportar](importar-y-exportar.md). Plantillas en Excel o CSV, la revisión de cada fila antes de
  guardar, lo exportado, que se puede volver a importar, y el Excel entero en una instalación con datos: fusionar o
  sobrescribir (con su copia cifrada).
- [El escáner](escaner.md). ARP y ping cada 5 minutos (o los de Ajustes), los estados de las IPs, los avisos y los
  puertos abiertos.
- [Equipos descubiertos](equipos-descubiertos.md). La cola de lo que ve la red y no está en el inventario: cómo se
  apunta cada equipo, cómo se revisa (dar de alta, asociar o ignorar), lo que se calcula y cuándo desaparece.
- [Historial y registro de cambios](historial.md). Quién cambió qué, cuándo y por qué, venga de la web, del
  escáner o de una importación; las notas, y cómo descargarlo todo en Excel o CSV.

## Administrar

- [Ajustes](ajustes.md). Nombre, logo, pie, moneda y separador decimal, enlace al código, catálogos, días de aviso,
  VRF, escáner y escaneo de puertos.
- [Campos personalizados](campos-personalizados.md). Datos propios en cualquier tabla, sin programar.
- [Permisos y cuentas](permisos-y-cuentas.md). La primera cuenta, los grupos «Solo lectura» y «Uso diario» y el
  superusuario.
- [Copias de seguridad](copias.md). La copia diaria, dónde queda y cómo se restaura.
- [La huella de las imágenes](huella-de-las-imagenes.md). Comprobar que el servidor arranca las imágenes que
  construyó y examinó el pipeline, y llevarlas a un servidor sin internet con docker save y docker load.
- [Comprobación de datos y limpieza diaria](comprobacion-de-datos.md). Lo que hay que mirar a mano (notas de la
  migración, proveedores sin uso) y lo que se borra solo cada día.
- [SNMP](snmp.md). Los perfiles de acceso y probar la lectura de un switch o un router (lo demás está en
  construcción).

## Dónde está cada cosa

| En el menú | Qué hay |
|---|---|
| IPs | Segmentos (con sus IPs, su ocupación y sus avisos), conflictos de IP, puertos abiertos y avisos del escáner |
| Conexiones | Los puertos de red de cada equipo (switch, router, firewall...), las MACs que ve cada switch en sus puertos y los enlaces (cables) entre equipos |
| Descubrimiento | Equipos descubiertos (lo que ve la red y no está en el inventario; se abre con los pendientes) y perfiles de acceso: cómo entra la aplicación a leer los equipos por SNMP |
| Máquinas de usuario, Servidores, Dispositivos | Una opción por cada categoría de máquina |
| Periféricos | Monitores, cámaras, micrófonos y otros |
| Personas | Las personas (por defecto, las que siguen; las que ya no están, con el filtro Activo), sus grupos (uno dentro de otro, cada uno con su responsable: se ven por su ruta, «Informática / Sistemas») y a qué máquinas están asignadas |
| Aplicaciones | Las aplicaciones, en qué servidores está desplegada cada una y el mapa de dependencias (qué necesita cada una). La ficha enseña sus certificados: los que la aplicación usa y el de su URL, que es el no retirado que cubre la máquina de su URL de acceso y caduca más tarde, aunque nadie lo haya marcado; si caduca pronto, avisa (en azul si se renueva solo) y, si ya caducó, en rojo |
| Licencias, Certificados | Cada uno con lo que está por renovar; las licencias, también a quién o a qué máquina están asignadas (las asignaciones vigentes ocupan puesto; «Liberar» le pone fin hoy sin borrarla, y la ficha de la licencia enseña quién la tuvo antes; dos periodos de la misma licencia y la misma persona o máquina no empiezan el mismo día: si una se liberó por error, cámbiala o bórrala). Una licencia que se renueva sola, mientras no caduca, sale en azul («Caduca pronto · se renueva sola»): no cuenta en las pendientes de Inicio, pero sí en «Por renovar»; lo mismo un certificado de renovación automática («Caduca pronto · renovación automática»). El importe es lo de cada pago y el coste anual lo pasa a un año según la periodicidad (las de pago único no suman); al pie de la lista, la suma de lo filtrado. El nº de serie y la huella SHA-256 de un certificado se pegan como vengan (con «:», espacios o guiones) y se guardan sin separadores; la huella, o si no la tiene, el nombre con la caducidad y el nº de serie, no se repiten. La renovación de un certificado dice a cuál sustituye: al guardarla, el anterior pasa solo a Retirado, y cada ficha enseña «Sustituye a» y «Lo renueva». El Origen (a mano o leído por el escáner) lo pone quien lo da de alta y no se cambia; la lista se filtra por él y por el proveedor. Un certificado cubre su nombre (CN) y sus otros nombres (SAN); un comodín vale por una sola parte, como en los navegadores (`*.example.org` cubre `intranet.example.org`, pero no `example.org` ni `a.intranet.example.org`), y una IP solo la cubre un certificado que la lleva |
| Todo el inventario | Equipos físicos y máquinas virtuales de todas las categorías, MACs, accesos, clústeres y Virtualización (cada clúster con sus hosts y las virtuales de cada uno) |
| Catálogos | Categorías de máquina, fabricantes, proveedores, modelos, sedes, ubicaciones, etiquetas, roles, rangos y VRF |
| Administración | Registro de cambios, importar, usuarios y permisos, campos personalizados, Ajustes y comprobación de datos |

Cada persona ve solo las opciones que le dejan sus permisos. Arriba, el buscador encuentra máquinas (por parecido:
«pc042» encuentra OFICINAPC042), IPs (por su principio), la red que contiene una IP, MACs escritas de cualquier forma,
licencias, certificados, periféricos, proveedores (también por su nº de cliente), sedes, ubicaciones, categorías y
clústeres. Si buscas una IP registrada, va
directa a su ficha. Las personas y las aplicaciones se buscan en su propia página.
