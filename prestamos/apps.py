from django.apps import AppConfig


class PrestamosConfig(AppConfig):
    name = 'prestamos'
    verbose_name = 'Préstamos y líneas móviles'

    def ready(self):
        # en las fichas de otras tablas, sin tocar sus modelos ni sus plantillas: la pestaña «Préstamos»
        # de la máquina, el periférico y la persona, y la fila «Móvil» de la persona
        from nucleo.ficha import CAMPOS_DE_FUERA, PESTANAS_DE_FUERA

        from . import fichas
        registra = [(PESTANAS_DE_FUERA, etiqueta, fichas.pestana_prestamos) for etiqueta in fichas.CON_PESTANA]
        registra.append((CAMPOS_DE_FUERA, 'personas.Contacto', fichas.fila_movil))
        for registro, etiqueta, funcion in registra:
            if funcion not in registro[etiqueta]:
                registro[etiqueta].append(funcion)
        # las plantillas «Préstamos» y «Líneas móviles» son las automáticas, con su regla (importar.py)
        from importacion.reglas import REGLAS

        from .importar import ReglaLineaMovil, ReglaPrestamo
        REGLAS.setdefault('prestamos.Prestamo', ReglaPrestamo)
        REGLAS.setdefault('prestamos.LineaMovil', ReglaLineaMovil)
