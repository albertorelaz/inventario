# Los dibujos de los mapas de la red

Los usan el mapa de la red y la vista de cables (`conexiones/simbolos.py`): el icono de cada máquina, el logo de su
plataforma o de su sistema operativo y el de su fabricante. Son copias exactas de dos paquetes de npm, con su versión
fijada, y sus huellas (SHA-256) están en `huellas.sha256`. Los baja y los comprueba `docker/vendor/iconos.py`; la
aplicación los sirve ella misma, sin ir a internet.

| Carpeta | De dónde | Versión | Licencia |
|---|---|---|---|
| `tabler/` | Tabler Icons (`@tabler/icons`), los mismos iconos que la fuente que ya lleva la aplicación | 3.55.0 | MIT: su aviso, tal cual, en `tabler/LICENSE` |
| `simple-icons/` | Simple Icons (`simple-icons`) | 16.41.0 | CC0 1.0 (dominio público). Solo los que no traen otra licencia en su ficha |

Las marcas, sus nombres y sus logos son de sus dueños. Aquí solo sirven para reconocer en qué producto funciona cada
máquina y quién la fabrica: no quieren decir que sus dueños tengan relación con esta aplicación ni que la respalden.
Una marca sin un logo con licencia sale con sus iniciales.
