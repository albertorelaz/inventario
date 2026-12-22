"""
La plantilla «Grupos de personas» es la automática (sacada de su formulario: importacion/automaticas.py), con su
«Dentro de» escrito como ruta (grupos.py): la del grupo que lo contiene, desde el de más arriba («Informática /
Sistemas»), o solo su nombre, que no se repite en toda la base. La exportación lo escribe por su ruta
(importacion/exportar.py), así que lo exportado se vuelve a importar.

- Ya está en el inventario si coinciden su «Dentro de» y su nombre (GrupoContactos.CLAVE_NATURAL). Otro que se llama
  igual en otro sitio es un error de la fila, que dice dónde está: el nombre no se repite en toda la base.
- Lo que crea una fila anterior del mismo fichero se cita por su ruta o por su nombre (y las de la plantilla Personas,
  si su hoja va después, igual: grupos.busca).
- Repetida en el fichero: el mismo nombre, aunque esté dentro de otro. Si ya hay otro que se llama igual en otro sitio
  (en el inventario o más arriba en el fichero), el error propone un nombre compuesto con el del grupo que lo contiene
  («Informática - Secretaría»: models.nombre_compuesto).

ReglaGrupo se registra en importacion.reglas.REGLAS al arrancar la aplicación (apps.py).
"""
from importacion import valores as v
from importacion.automaticas import ReglaFormulario
from nucleo.filtros import un_id

from . import grupos
from .models import SEPARA_NIVELES, GrupoContactos, nombre_compuesto


class ReglaGrupo(ReglaFormulario):
    def __init__(self, analisis, plantilla):
        super().__init__(analisis, plantilla)
        self._rutas = {}            # la ruta de los ya guardados, por su id (las filas repiten los mismos)
        self._donde = {}            # la ruta de la primera fila con cada nombre (por su clave): dónde está

    def ruta(self, pk):
        if pk not in self._rutas:
            self._rutas[pk] = GrupoContactos.objects.filter(pk=pk).values_list('ruta', flat=True).first() or ''
        return self._rutas[pk]

    def convierte(self, nombre, campo, bruto, pendientes, datos=None, crear=None):
        """«Dentro de», por su ruta o su nombre (grupos.busca), también entre los que crean las filas de antes."""
        if nombre != 'padre':
            return super().convierte(nombre, campo, bruto, pendientes, datos, crear)
        try:
            encontrado = grupos.busca(v.texto(bruto), self.a.pendientes, campo.queryset)
        except grupos.Ambiguo as e:
            raise v.Invalido(str(e)) from None
        except grupos.NoEncontrado as e:
            raise v.Invalido(f'{e} (ni lo crea una fila de más arriba)') from None
        if isinstance(encontrado, GrupoContactos):
            return str(encontrado.pk)
        # lo crea una fila de antes: se busca al crear, por su nombre (como lo escribe esa fila)
        pendientes[nombre] = (grupos.TIPO, encontrado.nombre)
        return ''

    def ruta_de_la_fila(self, datos, pendientes):
        """La ruta del grupo de la fila (como lo citan las de después), o None si no tiene nombre."""
        nombre = ' '.join(str(datos.get('nombre') or '').split())
        if not nombre:
            return None
        if 'padre' in pendientes:
            apuntado = self.a.pendientes[grupos.TIPO].get(v.clave(pendientes['padre'][1])) or {}
            arriba = apuntado.get('ruta') or pendientes['padre'][1]
        elif (padre := un_id(datos.get('padre'))) is not None:
            arriba = self.ruta(padre)
        else:
            arriba = ''
        return f'{arriba}{SEPARA_NIVELES}{nombre}' if arriba else nombre

    def datos(self, l):
        datos, pendientes, crear = super().datos(l)
        l.ruta = self.ruta_de_la_fila(datos, pendientes)
        return datos, pendientes, crear

    def comprueba(self, l):
        pendiente = super().comprueba(l)
        ruta = getattr(l, 'ruta', None)
        if ruta:
            l.r.texto = ruta            # su ruta: dónde está
            if isinstance(l.r.datos, dict) and pendiente:
                l.r.datos['ruta'], l.r.datos['nombre_apuntado'] = ruta, pendiente[1]
        return pendiente

    def revisa(self, hoja, fila):
        """Lo nuevo se apunta por su nombre (Regla.revisa) y también por su ruta, con ella (grupos.busca)."""
        r = super().revisa(hoja, fila)
        datos = r.datos if isinstance(r.datos, dict) else {}
        if r.estado == 'nueva' and datos.get('nombre_apuntado') and datos.get('ruta'):
            apuntados = self.a.pendientes[grupos.TIPO]
            apuntado = apuntados.get(v.clave(datos['nombre_apuntado']))
            if apuntado is not None:
                apuntado['ruta'] = datos['ruta']
                apuntados.setdefault(v.clave(datos['ruta']), apuntado)
        return r

    def unico(self, l, tipo, valor, que):
        """Repetida en el fichero: el mismo nombre (no se repite en toda la base, aunque esté dentro de otro); si está
        en otro sitio que la primera, con el nombre compuesto que se le puede poner."""
        if tipo != grupos.TIPO:
            return super().unico(l, tipo, valor, que)
        nombre = ' '.join(v.texto(l.fila.datos.get('nombre')).split())
        ruta = getattr(l, 'ruta', None) or nombre
        k = (tipo, v.clave(nombre))
        primera = self._donde.setdefault(k, ruta)
        de_arriba = ruta.rpartition(SEPARA_NIVELES)[0].rpartition(SEPARA_NIVELES)[2]
        if nombre and k in self.a.vistos and de_arriba and v.clave(primera) != v.clave(ruta):
            l.error(None, f'Repetida en el fichero: el nombre «{nombre}» ya está en la {self.a.vistos[k]}, en otro '
                          'sitio (no se repite en toda la base, aunque esté dentro de otro grupo): si es otro grupo, '
                          f'ponle uno compuesto, como «{nombre_compuesto(de_arriba, nombre)}».')
            return
        super().unico(l, tipo, nombre, 'el nombre')
