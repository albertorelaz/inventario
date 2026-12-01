"""
Lo que la comprobación de datos lista de las personas (nucleo/registros.py las encuentra en COMPROBACIONES: cada una
devuelve [(objeto, texto)]; su título, la primera línea de su docstring). Cada una es una sola consulta, haya las filas
que haya, y una fila deja de salir en cuanto se corrige.

Son lo que las referencias de las plantillas (importacion.referencias) no pueden encontrar: la web ya no deja escribirlo,
pero puede estar en la base (lo que se guardó antes de esa regla, o lo cambiado sin pasar por el formulario):
- los logins con espacios, comas o puntos y comas;
- los grupos con «,», «;» o « / » en el nombre;
- las personas sin login, código ni correo que se llaman como otra sin login, o cuyo nombre es el login, el código o
  el correo de otra (no se pueden citar por su nombre).

Lo que se quitó o renombró al hacer el Excel de inventario (el login o el correo que se quedó otra persona, el nombre
de un grupo que solo cambiaba en mayúsculas) lo lista la de nucleo, que busca la nota «… (migración)» en los
Comentarios de cualquier tabla: aquí no se repite.
"""
from django.db.models import OuterRef, Q, Subquery
from django.db.models.functions import Lower, Trim

from .models import BARRA_DE_NIVEL, NO_VA_EN_EL_GRUPO, NO_VA_EN_EL_LOGIN, SEPARA_NIVELES, Contacto, GrupoContactos, _y

SIN_LOGIN = Q(login=None) | Q(login='')


def _sin_articulo(texto):
    """«los espacios» → «espacios»."""
    return texto.split(' ', 1)[1] if texto.startswith(('los ', 'las ')) else texto


def logins_que_la_web_no_admite():
    """Personas con un login que la web no admite

    Su login lleva espacios, comas o puntos y comas: la web no lo deja escribir, pero el Excel de inventario lo carga
    tal cual, porque cambiarlo a ciegas rompería el enlace con su cuenta y con los ficheros que lo usan. En las
    plantillas no se puede citar (las comas y los puntos y comas separan los valores de una celda) y, mientras no se
    corrija, esa persona no se puede volver a guardar desde la web: corrígelo en su ficha (y el usuario de su cuenta
    del inventario, si la tiene) y deja de salir aquí.
    """
    # el docstring sale en la página: la primera línea, de título; el resto, de explicación
    lleva = Q()
    for caracter in NO_VA_EN_EL_LOGIN:
        lleva |= Q(login__contains=caracter)
    salida = []
    for persona in Contacto.objects.filter(lleva).order_by('nombre', 'pk'):
        sobran = [_sin_articulo(texto) for caracter, texto in NO_VA_EN_EL_LOGIN.items() if caracter in persona.login]
        salida.append((persona, f'Su login «{persona.login}» lleva {_y(sobran)}: en las plantillas no se lee bien y '
                                'desde la web no se puede volver a guardar hasta corregirlo (y su cuenta del '
                                'inventario, si la tiene).'))
    return salida


def grupos_con_separadores():
    """Grupos de personas con un separador en el nombre

    Su nombre lleva una coma, un punto y coma o una « / » entre espacios, que en las plantillas separan los grupos de
    una persona o los niveles de una ruta («Informática / Sistemas»): así no se puede citar. Cámbialo por un guion en
    su ficha y deja de salir aquí.
    """
    # la misma regla que GrupoContactos.clean (sobre el nombre sin los espacios de los extremos)
    lleva = Q(nombre_limpio__regex=BARRA_DE_NIVEL.pattern)
    for caracter in NO_VA_EN_EL_GRUPO:
        lleva |= Q(nombre_limpio__contains=caracter)
    salida = []
    for grupo in (GrupoContactos.objects.alias(nombre_limpio=Trim('nombre')).filter(lleva)
                  .order_by('ruta', 'nombre', 'pk')):
        nombre = grupo.nombre.strip()
        sobran = [_sin_articulo(texto) for caracter, texto in NO_VA_EN_EL_GRUPO.items() if caracter in nombre]
        if BARRA_DE_NIVEL.search(nombre):
            sobran.append(f'«{SEPARA_NIVELES.strip()}» entre espacios')
        salida.append((grupo, f'Su nombre «{nombre}» lleva {_y(sobran)}: en las plantillas, «A, B» se lee como dos '
                              f'grupos y «A{SEPARA_NIVELES}B» como una ruta: cámbialo por un guion.'))
    return salida


def personas_que_no_se_pueden_citar():
    """Personas que no se pueden citar en las plantillas

    No tienen login, código ni correo, y otra persona sin login se llama igual (sin mirar mayúsculas), o su nombre es
    el login, el código o el correo de otra: una celda con ese nombre no sabe cuál de las dos es, o encuentra a la
    otra. Ponle un login, un código o un correo en su ficha y deja de salir aquí.
    """
    # la misma regla que importacion.referencias: su clave (el login, el código y el correo) van antes que el
    # paso de las que no tienen login (su nombre, si es la única sin login que se llama así)
    nombre = OuterRef('nombre')
    otras = (Contacto.objects.filter(SIN_LOGIN, nombre__iexact=nombre).exclude(pk=OuterRef('pk')).order_by('pk'))
    con_ese_texto = (Contacto.objects.filter(Q(login__iexact=nombre) | Q(codigo__iexact=nombre)
                                             | Q(correo__iexact=nombre))
                     .exclude(pk=OuterRef('pk')).order_by('pk'))
    salida = []
    for persona in (Contacto.objects.filter(SIN_LOGIN, codigo='', correo='')
                    .annotate(se_llama_como=Subquery(otras.values('nombre')[:1]),
                              es_el_texto_de=Subquery(con_ese_texto.values('nombre')[:1]))
                    .filter(Q(se_llama_como__isnull=False) | Q(es_el_texto_de__isnull=False))
                    .order_by(Lower('nombre'), 'pk')):
        if persona.es_el_texto_de is not None:
            texto = (f'Su nombre es el login, el código o el correo de «{persona.es_el_texto_de}»: una celda con él '
                     'la encuentra a ella. Ponle un login, un código o un correo.')
        else:
            texto = (f'Se llama como «{persona.se_llama_como}», que tampoco tiene login: ponle un login, un código o '
                     'un correo.')
        salida.append((persona, texto))
    return salida


COMPROBACIONES = [logins_que_la_web_no_admite, grupos_con_separadores, personas_que_no_se_pueden_citar]
