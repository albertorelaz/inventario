"""
La plantilla «Ubicaciones» es la automática (sacada de su formulario: importacion/automaticas.py), con su «Dentro de»
escrito como ruta (rutas.py): la de la ubicación que la contiene, dentro de la sede de la fila («Edificio B /
Planta 1»), o «Sede · ruta». La exportación lo escribe igual (importacion/exportar.py), así que lo exportado se vuelve
a importar.

- Ya está en el inventario si coinciden su sede, su «Dentro de» y su nombre (Ubicacion.CLAVE_NATURAL), también la
  que entró tal cual dentro de una de otra sede (dentro_de_otra_sede).
- Lo que crea una fila anterior del mismo fichero se apunta por su sede y su ruta, no por su nombre: dos «Armario 1»
  nuevos de plantas distintas no chocan, y una fila de después lo cita por su ruta («Edificio B / Planta 1»).
- Repetida en el fichero: la misma sede y la misma ruta.

ReglaUbicacion se registra en importacion.reglas.REGLAS al arrancar la aplicación (apps.py).
"""
from importacion import valores as v
from importacion.automaticas import ReglaFormulario, etiqueta
from nucleo.filtros import un_id

from . import rutas
from .models import SEPARA_NIVELES, SEPARA_SEDE, Sede, Ubicacion

TIPO = etiqueta(Ubicacion)      # como se apuntan las que crea el fichero (automaticas.tipo_pendiente)


class ReglaUbicacion(ReglaFormulario):
    def __init__(self, analisis, plantilla):
        super().__init__(analisis, plantilla)
        self._sedes, self._rutas = {}, {}       # lo ya leído, por su id (las filas repiten las mismas)
        self._nombre = ''                       # el nombre que escribe la fila que se lee

    def sede(self, datos):
        """La sede ya guardada que lleva la fila (None si no lleva o es una que crea el fichero)."""
        pk = str((datos or {}).get('sede') or '')
        if un_id(pk) is None:
            return None
        if pk not in self._sedes:
            self._sedes[pk] = Sede.objects.filter(pk=pk).first()
        return self._sedes[pk]

    def nombre_sede(self, datos, pendientes):
        """El nombre de la sede de la fila: la que crea una hoja anterior o la que ya está ('' si no se sabe)."""
        if 'sede' in pendientes:
            return pendientes['sede'][1]
        sede = self.sede(datos)
        return sede.nombre if sede is not None else ''

    def ruta(self, pk):
        if pk not in self._rutas:
            self._rutas[pk] = Ubicacion.objects.filter(pk=pk).values_list('ruta', flat=True).first() or ''
        return self._rutas[pk]

    @staticmethod
    def clave(nombre_sede, escrita):
        """Cómo se busca entre las que crea el fichero una ubicación escrita en una fila de esa sede (su ruta, o
        «Sede · ruta» de la misma sede)."""
        de_sede, ruta = rutas.separa(escrita)
        if not de_sede or v.clave(de_sede) != v.clave(nombre_sede):
            ruta = rutas.limpia(escrita)
        return v.clave(f'{nombre_sede}{SEPARA_SEDE}{ruta}')

    def convierte(self, nombre, campo, bruto, pendientes, datos=None, crear=None):
        """«Dentro de», por su ruta en la sede de la fila (rutas.busca) o entre las que crean las filas de antes."""
        if nombre != 'padre':
            return super().convierte(nombre, campo, bruto, pendientes, datos, crear)
        escrita, no_hay = rutas.limpia(v.texto(bruto)), None
        nombre_sede = self.nombre_sede(datos, pendientes)
        if 'sede' not in pendientes:            # en una sede que crea el fichero aún no hay nada
            # importa_global: lo que un Excel de inventario ya trae dentro de una de otra sede entra igual (lo carga
            # tal cual): se exporta con la sede de la otra delante
            sede = None if self.a.grande and rutas.separa(escrita)[0] else self.sede(datos)
            try:
                return str(rutas.busca(escrita, sede, campo.queryset).pk)
            except rutas.Ambigua as e:
                raise v.Invalido(str(e)) from None
            except rutas.NoEncontrada as e:
                no_hay = str(e)
                if (ya := self.dentro_de_otra_sede(escrita, sede, campo.queryset)) is not None:
                    return str(ya.pk)
        creada = self.a.pendientes[TIPO].get(self.clave(nombre_sede, escrita)) if nombre_sede else None
        if creada:
            # se busca al crear, por su sede y su ruta (como la escribe la fila que la crea)
            pendientes[nombre] = (TIPO, creada['nombre'])
            return ''
        raise v.Invalido(no_hay or f'no hay ninguna «{escrita}» en la sede «{nombre_sede}» (ni la crea una fila de '
                                   'más arriba)')

    def dentro_de_otra_sede(self, escrita, sede, consulta):
        """La ubicación que ya está dentro de una de otra sede (lo que entró tal cual con importa_global desde un Excel
        de inventario que ya la traía así) se reconoce con su «Dentro de» escrito «Sede · ruta», como lo exporta,
        también sin su ID (al fusionar el Excel de inventario de otra instalación, sin sus ID): la que contiene a la que
        ya está en la sede de la fila y se llama como ella. Si la fila no cambia nada, «Ya está»; en «Altas y cambios»,
        si cambia algo, el formulario dice que tiene que ser de la misma sede, como en la web. Lo nuevo, no: tiene que
        estar dentro de una de su sede. None si no es eso."""
        if sede is None or not rutas.separa(escrita)[0]:
            return None
        try:
            padre = rutas.busca(escrita, None, consulta)
        except (rutas.NoEncontrada, rutas.Ambigua):
            return None
        nombre = self._nombre        # el de la fila (se lee después del «Dentro de»)
        if (padre is None or padre.sede_id == sede.pk or not nombre
                or not Ubicacion.objects.filter(sede=sede, padre=padre, nombre__iexact=nombre).exists()):
            return None
        return padre

    def datos(self, l):
        self._nombre = v.texto(l.fila.datos.get('nombre'))
        datos, pendientes, crear = super().datos(l)
        l.escrita = self.escrita(datos, pendientes)
        return datos, pendientes, crear

    def escrita(self, datos, pendientes):
        """«Sede · ruta» de la ubicación de la fila (como la citan las filas de después), o None si le falta la sede o
        el nombre."""
        nombre = ' '.join(str(datos.get('nombre') or '').split())
        nombre_sede = self.nombre_sede(datos, pendientes)
        if not nombre or not nombre_sede:
            return None
        if 'padre' in pendientes:
            arriba = rutas.separa(pendientes['padre'][1])[1]
        elif (padre := un_id(datos.get('padre'))) is not None:
            arriba = self.ruta(padre)
        else:
            arriba = ''
        return f'{nombre_sede}{SEPARA_SEDE}{arriba}{SEPARA_NIVELES if arriba else ""}{nombre}'

    def comprueba(self, l):
        pendiente = super().comprueba(l)
        escrita = getattr(l, 'escrita', None)
        if escrita:
            l.r.texto = rutas.separa(escrita)[1]        # su ruta: dos «Armario 1» se distinguen
            if pendiente:
                pendiente = (pendiente[0], escrita)
        return pendiente

    def unico(self, l, tipo, valor, que):
        """Repetida en el fichero: la misma sede y la misma ruta."""
        escrita = getattr(l, 'escrita', None)
        super().unico(l, tipo, escrita if tipo == TIPO and escrita else valor, que)

    def busca(self, modelo, texto, queryset=None):
        """Una ubicación, por su ruta (al crear, la que creó una fila de antes: «Sede · ruta»)."""
        if modelo is not Ubicacion:
            return super().busca(modelo, texto, queryset)
        try:
            return rutas.busca(texto, consulta=queryset)
        except rutas.NoEncontrada:
            return None
        except rutas.Ambigua as e:
            raise v.Invalido(str(e)) from None
