# Buscar

Hay dos sitios para buscar: **el buscador de arriba**, que busca en todas las tablas a la vez, y **«Buscar»** en
cada lista, que busca en la suya. Los dos buscan lo mismo en cada tabla (el buscador de arriba usa el «Buscar» de su
lista) y el de arriba, además, algo más (ver [Lo que el buscador de arriba busca de más](#lo-que-el-buscador-de-arriba-busca-de-más)).

## Cómo se busca

- **Sin tildes ni mayúsculas**: «garcia» encuentra «García».
- **Un trozo vale**: «core» encuentra «SW-CORE-01».
- **Varias palabras**: cada una tiene que estar en alguno de los campos, en cualquier orden: «globex 7010» encuentra la
  máquina del modelo GX-7010 del fabricante Globex. El texto entero también vale tal cual (un teléfono escrito con
  espacios). De un texto muy largo cuentan sus 200 primeros caracteres y, de sus palabras, las 8 primeras (una
  repetida cuenta una vez).
- **Da igual cómo se separe**: espacios, guiones, guiones bajos, puntos y barras no cuentan si lo buscado tiene al menos
  4 letras o cifras. «zentro gate», «zentrogate», «zentro-gate», «Zentro_Gate» y «zentro.gate» encuentran lo mismo: el
  modelo «Zentro Gate 200F» y el «ZentroGate 100E»; «sw core» y «swcore» encuentran «SW-CORE». El espacio que no parte
  la línea (el de lo pegado de una hoja de cálculo) también es un espacio. Esto se mira en los
  campos de texto corto (nombres, modelos, part numbers, números de serie y de inventario, IMEI, descripciones), no en
  las IPs, las MACs, las webs, los correos, los comentarios ni las rutas. El principio de una IP («192.0.2») no se
  busca así: encontraría cifras sueltas en números de serie o de teléfono.
- **IPs y MACs**: las IPs, por su principio («192.0.2»); las MACs, por un trozo escrito de cualquier forma
  («02:00:5e», «02-00-5E», «0200.5e01») de al menos 4 cifras (en las listas de máquinas y de IPs, 6 si va sin
  separadores: «2024» o «cafe» no son una MAC; en el grupo «IPs vistas con esa MAC» de la búsqueda de arriba, 4
  bastan, como en las tablas de MACs: ver abajo); y el **fabricante de una MAC**, por su nombre (ver
  [Máquinas](maquinas.md#la-lista-y-sus-filtros)).
- **IMEI**: también escrito a trozos, con espacios, guiones o puntos («35 123456 789012 3», «123.456»).
- **Nunca se busca en un secreto**: ni las claves de los perfiles de acceso, ni dónde está la clave de una licencia o
  de un certificado. Buscar «caja fuerte» no encuentra la licencia cuya clave está en la caja fuerte.
- **Los comentarios** (texto largo) solo se miran donde la lista ya los miraba: licencias, certificados, periféricos,
  puertos de red, MACs vistas, enlaces y tipos de periférico y de ubicación. En las máquinas y las personas, no: con
  ellos, una palabra corriente sacaría medio inventario.

## Qué mira cada tabla

Lo que encuentra «Buscar» en la lista; el buscador de arriba encuentra lo mismo en esas tablas.

| Tabla | «Buscar» mira |
| --- | --- |
| **Máquinas** | Nombre, descripción, números de serie y de inventario, los dos IMEI, usuario admin, sistema operativo (y su versión), responsable (nombre, login, código y correo), modelo (nombre y part number) y su fabricante, categoría, proveedor, departamento, sede, ubicación (su ruta y su sede), clúster, anfitrión, etiquetas, sus IPs, sus MACs y el fabricante de sus MACs |
| **Direcciones IP** | La dirección, nombre DNS, descripción, nombre de la reserva DHCP, máquina, etiquetas, la MAC vista y la de la reserva (un trozo) y el fabricante de la MAC vista |
| **Segmentos** | La red («192.0.2.» o «192.0.2.0/24»), la VLAN (el número), descripción y etiquetas |
| **Rangos** y **VRF** | Descripción y servidor DHCP; nombre, RD y descripción |
| **Personas** | Nombre, login, código, correo, teléfono, cargo, descripción, empresa, sus grupos y etiquetas |
| **Grupos de personas** | Nombre, descripción, su ruta (los grupos que lo contienen) y etiquetas |
| **Sedes** y **ubicaciones** | Nombre, código, dirección y etiquetas; nombre, su ruta («Edificio B / Planta 1») y etiquetas |
| **Aplicaciones** | Nombre, descripción, URL, proveedor, las máquinas donde está desplegada y etiquetas |
| **Software** | Nombre, versión, fabricante y etiquetas |
| **Licencias** | Producto, fabricante, proveedor, contrato, comentarios y etiquetas (no dónde está la clave) |
| **Certificados** | Nombre (CN), otros nombres (SAN), emisor, nº de serie y huella (con o sin separadores), proveedor, contrato, comentarios y etiquetas (no dónde está la clave privada) |
| **Periféricos** | Números de inventario y de serie, modelo (nombre y part number) y su fabricante, tipo, responsable (nombre, login, código y correo), comentarios, proveedor, la máquina a la que está conectado, departamento, ubicación (su ruta y su sede) y etiquetas |
| **Préstamos** | Lo prestado (la máquina: nombre, números de serie y de inventario, los IMEI y el número y el ICCID de sus líneas; el periférico: sus números y su modelo), la persona (nombre, login, código y correo) y las notas |
| **Líneas móviles** | Número e ICCID (también con espacios, sin el «+» o con «00»), extensión, contrato, tarifa, operador, quien la usa (nombre y login), el dispositivo (nombre e IMEI) y etiquetas |
| **Proveedores** | Nombre, soporte, nº de cliente, web y etiquetas |
| **Accesos** | La URL o dirección, descripción y máquina |
| **Equipos descubiertos** | Nombre, sistema, fabricante y modelo detectados, nº de serie, su IP, su MAC y el fabricante de la MAC |
| **Apps encontradas** | Título, URL (también con su puerto: «192.0.2.10:8080») y adónde redirige, el nombre con el que se leyó (la de un servidor con varias webs en la misma IP), servidor (lo que dice la web de sí misma), su IP (por su principio), el nombre DNS de la IP y el nombre de la máquina. Lo que ha escrito la web sale como texto ([Apps encontradas](apps-encontradas.md)) |
| **MACs** y **MACs vistas** | La MAC, su fabricante, descripción y máquina; la MAC, su fabricante, switch, puerto, comentarios y la máquina dueña de la MAC |
| **Puertos de red** | Puerto, descripción, máquina y comentarios |
| **Catálogos** | Clústeres: nombre y etiquetas. Categorías: nombre y descripción. Fabricantes: nombre y sus otros textos. Modelos: nombre, part number y fabricante. Sistemas operativos: nombre, sus otros textos y versión. Tipos de periférico: nombre, plural y comentarios |

Las demás listas (despliegues, software instalado, asignaciones de licencias, puertos abiertos, enlaces, etiquetas,
tipos de ubicación, perfiles de acceso, campos personalizados, importaciones) tienen su «Buscar», pero no salen en el
buscador de arriba.

## Lo que el buscador de arriba busca de más

- Las **máquinas** y las **personas**, también por parecido en el nombre: «pc042» encuentra OFICINAPC042 y «garcia
  lopez», a «Ana García López». Salen primero las que más se parecen. Las personas que ya no están también salen (lo
  dice su detalle), y las máquinas retiradas también.
- Una **IP registrada** va directa a su ficha; una que no lo está encuentra el segmento que la contiene.
- Una **MAC** encuentra, en su propio grupo («IPs vistas con esa MAC»), las IPs que respondieron con ella (una que
  también se encuentra por su nombre DNS o su descripción sale en los dos grupos). Ahí basta un trozo de 4 cifras
  hexadecimales, también sin separadores, como en las tablas de MACs: «0050» o «cafe» sacan ese grupo con las IPs
  cuya MAC vista las lleva (con «5056», todas las virtuales de VMware), aunque en la lista de IPs no se busquen en la
  MAC.
- Cada tabla sale solo a quien puede verla, con sus 25 primeras filas; «Ver todos en la lista» abre su lista con lo
  mismo en «Buscar».
