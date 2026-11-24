"""
Quién importa («quien puede añadir (y cambiar) la entidad»), sin la marca «Es staff»:
- la página Importar y sus plantillas, quien puede dar de alta alguna tabla que se importa;
- el botón «Importar» de una lista, quien puede dar de alta esa tabla;
- cada fila, el permiso de lo que hace: dar de alta (add_, o el permiso_alta de su regla) las nuevas y cambiar
  (change_) las que cambian en «Altas y cambios» (Regla.revisa).
Qué importaciones ve cada uno no cambia: las suyas; un superusuario, todas (vistas.visibles).
"""
from django.apps import apps


def _regla(modelo):
    from .automaticas import PROPIAS, ReglaFormulario
    from .reglas import REGLAS
    return REGLAS.get(modelo) or PROPIAS.get(modelo, ReglaFormulario)


def permiso_alta(modelo):
    """El permiso que piden las filas nuevas de una tabla (app.Modelo): el permiso_alta de su regla escrita o el de
    añadir de la tabla."""
    propio = _regla(modelo).permiso_alta
    if propio:
        return propio
    m = apps.get_model(modelo)._meta
    return f'{m.app_label}.add_{m.model_name}'


def permiso_cambio(modelo):
    """El permiso que piden las filas que cambian algo que ya está (en «Altas y cambios»)."""
    m = apps.get_model(modelo)._meta
    return f'{m.app_label}.change_{m.model_name}'


def importables():
    """Las tablas (app.Modelo) que tienen plantilla: las escritas a mano, las máquinas (una por categoría) y cada
    página de lista (la automática), sin las que dicen NO_SE_IMPORTA. Sin consultar la base: lo pide el menú en cada
    página."""
    from .automaticas import etiqueta, paginas
    from .plantillas import PLANTILLAS
    todas = {*(p.modelo for p in PLANTILLAS), 'maquinas.Maquina', *(etiqueta(m) for m in paginas())}
    return {m for m in todas if not getattr(apps.get_model(m), 'NO_SE_IMPORTA', False)}


def puede_importar(usuario, modelo=None):
    """¿Puede importar? Sin modelo: alguna tabla (la página Importar); con modelo (app.Modelo): esa (el botón de su
    lista), si tiene plantilla (plantillas.se_importa)."""
    from .plantillas import se_importa
    if not getattr(usuario, 'is_authenticated', False):
        return False
    if modelo:
        return se_importa(modelo) and usuario.has_perm(permiso_alta(modelo))
    return any(usuario.has_perm(permiso_alta(m)) for m in sorted(importables()))
