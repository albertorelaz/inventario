"""
Exportar a Nagios: la configuración de Nagios Core 4 (vale también para Naemon) con lo que hay en el inventario, en un
.zip. Solo lee la base y escribe texto: no se conecta a nada, no lanza nada y no lee las claves de los perfiles de
acceso (las de SNMP van como macros $USERn$ que se ponen en el resource.cfg de Nagios).

- inventario.py: qué se exporta (los equipos, sus servicios, los grupos y lo que se queda fuera).
- eleccion.py: lo que se ha quitado en «Elegir qué va a Nagios» (solo lo quitado: lo nuevo va solo).
- padres.py: por dónde llega Nagios a cada equipo (sus «padres»), sin ciclos.
- escapa.py: los nombres y los textos tal y como los entiende Nagios.
- escribe.py: los .cfg, el LEEME.txt y el .zip.
- tablas.py: las plantillas, las órdenes, los puertos y los grupos fijos.
- vistas.py: la página en Ajustes y la descarga.
- ventana.py: «Elegir qué va a Nagios» (las máquinas y sus puertos, las comprobaciones, las URL y los certificados).
"""

# para exportar: cambiar los Ajustes y ver todo lo que el fichero cuenta de la red
PERMISOS = ('nucleo.change_ajustes', 'maquinas.view_maquina', 'red.view_direccionip', 'red.view_puertoabierto',
            'aplicaciones.view_aplicacion', 'aplicaciones.view_despliegue', 'certificados.view_certificado',
            'conexiones.view_enlace', 'conexiones.view_macvista', 'descubrimiento.view_perfilacceso')
