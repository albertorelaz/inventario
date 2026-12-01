"""
El software instalado que da el SNMP (HOST-RESOURCES-MIB, hrSWInstalledTable: lectura.SoftwareLeido), contra el
catálogo de software. Es una propuesta: solo se apunta lo que casa con un Software del catálogo, y nunca se crea uno.

casa(textos, catalogo) → {texto: Software}. Se compara sin mayúsculas, tildes ni signos (descubrimiento.catalogo.
normaliza, con los puntos como separadores: «17.2» son las palabras «17» y «2»). Un Software casa con un texto leído si
las palabras de su nombre empiezan el texto y, si tiene versión, las palabras de la versión vienen después, seguidas:
«PostgreSQL» 17 casa con «postgresql-17_17.2-1» y con «PostgreSQL 17.2», y no con «PostgreSQL 16». Si casan
varios, gana el de nombre más largo y, con el mismo nombre, el de versión más larga («PostgreSQL» 17 antes que
«PostgreSQL» sin versión); si empatan, ninguno.

apunta(maquina, leidos, ahora, catalogo=None) → Apuntado: lo que casa, a SoftwareInstalado (aplica.aplica_lectura lo
llama en las máquinas que no son de red):
- lo que no estaba, con origen Automático, desde hoy y su «Última vez visto», firmado «SNMP» en el historial;
- lo automático que ya estaba, solo su «Última vez visto», en bloque y fuera del historial;
- lo apuntado a mano o importado no se toca (sigue con su origen), y lo que deja de verse no se borra: su «Última vez
  visto» dice cuándo se vio.
"""
from dataclasses import dataclass, field

from django.utils import timezone


def palabras(texto):
    """Las palabras de un texto para comparar: sin mayúsculas, tildes ni signos, y los puntos también separan."""
    from descubrimiento.catalogo import normaliza
    return tuple(normaliza(str(texto or '').replace('.', ' ')).split())


def _sigue(trozo, texto, desde):
    """¿Las palabras de trozo están seguidas en texto, en algún sitio a partir de la posición desde?"""
    n = len(trozo)
    return any(texto[i:i + n] == trozo for i in range(desde, len(texto) - n + 1))


def preparado(catalogo=None):
    """El catálogo como [(palabras del nombre, palabras de la versión, Software)], una vez para muchas lecturas.
    catalogo: los Software (sin él, todo el catálogo, en una consulta)."""
    from aplicaciones.models import Software
    if catalogo is None:
        catalogo = Software.objects.all()
    if isinstance(catalogo, list) and all(isinstance(c, tuple) for c in catalogo):
        return catalogo             # ya preparado
    salida = []
    for s in catalogo:
        nombre = palabras(s.nombre)
        if nombre:
            salida.append((nombre, palabras(s.version), s))
    return salida


def uno(texto, catalogo):
    """El Software del catálogo (ya preparado) que casa con un texto leído, o None (ninguno, o empatan)."""
    leido = palabras(texto)
    if not leido:
        return None
    mejores, mejor = [], None
    for nombre, version, software in catalogo:
        if leido[:len(nombre)] != nombre or (version and not _sigue(version, leido, len(nombre))):
            continue
        largo = (len(nombre), len(version))
        if mejor is None or largo > mejor:
            mejores, mejor = [software], largo
        elif largo == mejor:
            mejores.append(software)
    return mejores[0] if len(mejores) == 1 else None


def casa(textos, catalogo=None):
    """{texto leído: Software} de los textos que casan con el catálogo (ver arriba). Nunca crea software."""
    catalogo = preparado(catalogo)
    salida = {}
    for texto in textos:
        software = uno(texto, catalogo)
        if software is not None:
            salida[texto] = software
    return salida


@dataclass
class Apuntado:
    """Lo que ha hecho apunta() con el software leído de una máquina."""
    leidos: int = 0                 # los programas que da el SNMP
    casan: int = 0                  # los Software distintos del catálogo que casan
    nuevos: int = 0                 # apuntados ahora, con origen Automático (también si a la vez se apuntó a mano)
    al_dia: int = 0                 # automáticos que ya estaban: su «Última vez visto»
    de_otro_origen: int = 0         # ya estaban a mano o importados: no se tocan
    instalados: list = field(default_factory=list)      # los SoftwareInstalado nuevos

    def texto(self):
        if not self.leidos:
            return ''
        texto = (f'Software: {self.leidos} programas leídos, {self.casan} del catálogo ({self.nuevos} apuntados y '
                 f'{self.al_dia} puestos al día')
        if self.de_otro_origen:
            texto += f'; {self.de_otro_origen} ya apuntados a mano o importados'
        return texto + ').'


def apunta(maquina, leidos, ahora=None, catalogo=None):
    """El software leído de una máquina (lectura.SoftwareLeido o textos), a su software instalado (ver arriba)."""
    import pghistory

    from aplicaciones.models import OrigenSoftware, SoftwareInstalado

    from conexiones.snmp import AUTOR
    ahora = ahora or timezone.now()
    textos = [getattr(s, 'nombre', s) for s in leidos]
    r = Apuntado(leidos=len(textos))
    if not textos:
        return r
    casados = {s.pk: s for s in casa(textos, catalogo).values()}
    r.casan = len(casados)
    if not casados:
        return r
    ya = dict(SoftwareInstalado.objects.filter(maquina=maquina, software__in=list(casados))
              .values_list('software_id', 'origen'))
    automaticos = [pk for pk, origen in ya.items() if origen == OrigenSoftware.AUTOMATICO]
    r.de_otro_origen = len(ya) - len(automaticos)
    if automaticos:
        # como el «Visto por última vez» de los puertos: no cuenta como cambio (@seguir('ultima_vez'))
        r.al_dia = SoftwareInstalado.objects.filter(maquina=maquina, software__in=automaticos).update(ultima_vez=ahora)
    nuevos = [SoftwareInstalado(maquina=maquina, software=s, origen=OrigenSoftware.AUTOMATICO,
                                desde=timezone.localdate(ahora), ultima_vez=ahora)
              for pk, s in sorted(casados.items()) if pk not in ya]
    if nuevos:
        with pghistory.context(usuario=AUTOR, motivo=f'Leído por SNMP en «{maquina}»'):
            # si a la vez alguien lo apunta a mano, se queda el suyo; el resumen lo cuenta igual entre los apuntados
            # (saber cuántos han entrado de verdad costaría otra consulta por máquina y ronda, para un caso rarísimo)
            r.instalados = SoftwareInstalado.objects.bulk_create(nuevos, ignore_conflicts=True)
        r.nuevos = len(nuevos)
    return r
