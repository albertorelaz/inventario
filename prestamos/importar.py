"""
Las plantillas «Préstamos» y «Líneas móviles» son las automáticas (sacadas de su formulario: importacion/automaticas.py),
con una regla propia para lo poco que no sale de él. Las personas, las máquinas, los periféricos y el operador de sus
celdas los busca y los escribe el motor, como en cualquier otra plantilla automática (ReglaFormulario.busca y
exportar.Valores): no hay búsqueda propia. El operador que no existe se crea al importar, con aviso y su permiso
(automaticas.CREA_SI_FALTA).

Préstamos:
- Una fila es el préstamo de su columna ID o, si no la trae, el de lo mismo prestado, la misma persona y el mismo
  Desde (Prestamo.CLAVE_NATURAL, una restricción de la base). Desde vacía es hoy.
- «Estado» se calcula: solo sale al exportar (Prestamo.SOLO_EXPORTACION).
- «Entregado por» es la cuenta que registra el préstamo, y solo en lo nuevo: lo que ya está nunca cambia de
  Entregado por. Al importar el Excel entero (importa_global, Sobrescribir e importa_global --fusionar) se lee la
  celda: la cuenta con ese usuario, si existe; si no, queda vacío, con aviso. En el Fusionar de la web, igual, pero solo
  si quien importa es administrador: si no, cualquiera con permiso de importar podría poner a otra cuenta como quien
  entregó. En lo demás (una hoja o un CSV sueltos) la celda no se lee: es quien importa.
- Una misma cosa no se presta dos veces a la vez en el mismo fichero (como en la base: Prestamo.clean).

Líneas móviles:
- Una fila es la línea de su columna ID o, si no la trae, la de su número (en formato internacional: con espacios es
  el mismo): una fila que no es de baja, la línea con ese número que no está de baja; una de baja, la de baja con ese
  número y esa fecha de baja. Para dar de baja una línea con un fichero, la columna ID de una exportación.
- Puede haber varias líneas de baja con el mismo número y la misma fecha de baja (o las dos sin ella: una que se da de
  alta ya de baja no tiene fecha). En el Excel entero (todo o nada: importa_global, Sobrescribir y Fusionar) cada una
  vuelve como la suya: en una instalación vacía es siempre nueva, y en una con datos cada fila de baja es una de esas
  líneas distinta, la que no ha tomado ya otra fila (ni su columna ID); no son «Repetida en el fichero». En una hoja o
  un CSV sueltos, dos filas de baja iguales siguen siendo repetidas.

ReglaPrestamo y ReglaLineaMovil se registran en importacion.reglas.REGLAS al arrancar la aplicación (apps.py).
"""
from datetime import date

from django.contrib.auth import get_user_model

from importacion import valores as v
from importacion.automaticas import ReglaFormulario

from .lineas import normaliza_numero
from .models import EstadoLinea, LineaMovil


class ReglaPrestamo(ReglaFormulario):
    def __init__(self, analisis, plantilla):
        super().__init__(analisis, plantilla)
        self._cuentas = {}          # usuario -> la cuenta (o None), una vez por hoja
        self._periodos = {}         # (campo, id de lo prestado) -> [(fila, desde, devuelto el, periodo)] de las nuevas

    # ------------------------------------------------------------------ «Entregado por»
    def lee_entregado_por(self):
        """¿Se lee la celda «Entregado por»? En el Excel entero (importa_global y Sobrescribir, grande; importa_global
        --fusionar, sin_topes) y en el de la web (todo o nada) si quien importa es administrador. Con getattr: así vale
        igual cuando la revisión la hace otro proceso."""
        a = self.a
        if getattr(a, 'grande', False) or getattr(a, 'sin_topes', False):
            return True
        usuario = getattr(a, 'usuario', None)
        return bool(getattr(a, 'todo_o_nada', False) and getattr(usuario, 'is_superuser', False))

    def cuenta(self, usuario):
        """La cuenta con ese usuario, o None si aquí no existe."""
        if usuario not in self._cuentas:
            self._cuentas[usuario] = get_user_model()._default_manager.filter(
                **{get_user_model().USERNAME_FIELD: usuario}).first()
        return self._cuentas[usuario]

    def entregado_por(self, escrito):
        """La cuenta que se pone en un préstamo nuevo: la de la celda, si se lee (lee_entregado_por); si no, quien
        importa (vacío si no hay nadie: una orden de manage.py)."""
        if self.lee_entregado_por():
            return self.cuenta(escrito) if escrito else None
        usuario = getattr(self.a, 'usuario', None)
        return usuario if getattr(usuario, 'is_authenticated', False) else None

    # ------------------------------------------------------------------ cada fila
    def datos(self, l):
        datos, pendientes, crear = super().datos(l)
        if self.a.grande and not datos.get('desde'):
            # en el Excel entero una celda vacía se queda vacía, pero Desde no puede estarlo: también es hoy
            datos.pop('desde', None)
        return datos, pendientes, crear

    def existe(self, l, objeto, por):
        if por.startswith('la misma máquina'):
            por = 'lo mismo prestado, la misma persona y el mismo Desde'
        return super().existe(l, objeto, por)

    def comprueba(self, l):
        pendiente = super().comprueba(l)
        prestamo = (l.r.datos or {}).get('objeto')
        if prestamo is not None and prestamo.lo_prestado() is not None:
            l.r.texto = str(prestamo)       # «OFICINAPC042 → lucia.pruebas · Lucía Pruebas» (no su ID)
        nueva = l.r.existente is None and l.por_id is None
        escrito = v.texto(l.fila.datos.get('entregado_por'))
        if nueva and escrito and self.lee_entregado_por() and self.cuenta(escrito) is None:
            l.aviso(f'La cuenta «{escrito}» no existe: «Entregado por» queda vacío.')
        if nueva and not self.a.grande and not l.r.errores:
            self._sin_solapes_en_el_fichero(l, prestamo)
        return pendiente

    def _sin_solapes_en_el_fichero(self, l, prestamo):
        """Lo que mira Prestamo.clean con lo que ya está en la base, entre las filas nuevas de este fichero: una misma
        cosa no se presta dos veces a la vez (uno que acaba el día 10 y otro que empieza el 10 no se solapan)."""
        campo = prestamo._campo_prestado() if prestamo is not None else None
        if campo is None or not prestamo.desde:
            return
        desde, hasta = prestamo.desde, prestamo.devuelto_el
        if hasta is not None and hasta <= desde:
            return                  # un periodo vacío no se solapa con nada
        suyos = self._periodos.setdefault((campo, getattr(prestamo, f'{campo}_id')), [])
        for numero, otro_desde, otro_hasta, periodo in suyos:
            if (otro_hasta is None or otro_hasta > desde) and (hasta is None or otro_desde < hasta):
                cosa = 'esa máquina' if campo == 'maquina' else 'ese periférico'
                l.error(campo, f'{cosa} ya se presta en la fila {numero} de este fichero ({periodo}): los préstamos de '
                               'una misma cosa no se pueden solapar')
                return
        suyos.append((l.r.numero, desde, hasta, prestamo.periodo()))

    def _guarda(self, formulario):
        # solo en lo nuevo: lo que ya está no cambia de Entregado por (tampoco está en el formulario de la web)
        if formulario.instance.pk is None:
            formulario.instance.entregado_por = self.entregado_por(v.texto(formulario.data.get('entregado_por')))
        return super()._guarda(formulario)


class ReglaLineaMovil(ReglaFormulario):
    POR = 'el mismo número'

    def __init__(self, analisis, plantilla):
        super().__init__(analisis, plantilla)
        # se reconoce por su número (ya_esta y unico: con su fecha de baja, si es de baja)
        self.natural = ('numero',) if 'numero' in self.columnas else ()
        self._tomadas = set()       # las líneas que ya es una fila de esta hoja (por su número o por su ID)

    def excel_entero(self):
        """¿Es el Excel entero (todo o nada: importa_global, Sobrescribir, Fusionar)? Con getattr: así vale igual
        cuando la revisión la hace otro proceso."""
        return any(getattr(self.a, n, False) for n in ('grande', 'sin_topes', 'todo_o_nada'))

    @staticmethod
    def clave(datos):
        """(número en formato internacional, de baja, fecha de baja) de lo que dice la fila, o None sin un número que
        valga (ya lo dice el formulario)."""
        try:
            numero = normaliza_numero(v.texto(datos.get('numero')))
        except ValueError:
            return None
        de_baja = datos.get('estado') == EstadoLinea.BAJA
        fecha = None
        if de_baja and datos.get('fecha_baja'):
            try:
                fecha = date.fromisoformat(str(datos.get('fecha_baja')))
            except ValueError:
                return None
        return numero, de_baja, fecha

    def ya_esta(self, formulario, pendientes):
        """Una fila que no es de baja es la línea con ese número que no está de baja; una de baja, la de baja con ese
        número y esa fecha de baja (vacía, la de baja sin fecha)."""
        clave = self.clave(formulario.data) if self.natural else None
        if clave is None:
            return None
        numero, de_baja, fecha = clave
        if not de_baja:
            return LineaMovil.objects.vivas().filter(numero=numero).first()
        if self.a.grande:
            # en una instalación vacía nada de baja está ya: lo que encontrase lo habría creado otra fila de este
            # fichero, y dos de baja iguales son dos líneas
            return None
        de_baja = LineaMovil.objects.filter(numero=numero, estado=EstadoLinea.BAJA, fecha_baja=fecha).order_by('pk')
        if self.excel_entero():
            # cada fila, una línea distinta: ni la que ya es otra fila ni la de un ID de esta hoja
            de_baja = de_baja.exclude(pk__in=self._tomadas | self._de_los_ids())
        return de_baja.first()

    def _de_los_ids(self):
        """Las líneas que nombra la columna ID de alguna fila de esta hoja (lee_ids, antes de revisarlas)."""
        return {objeto.pk for objeto, *_ in getattr(self, '_por_id', {}).values() if objeto is not None}

    def existe(self, l, objeto, por):
        if por.startswith('la misma número'):
            por = self.POR
        ya = super().existe(l, objeto, por)
        if ya and l.r.existente is not None:
            self._tomadas.add(l.r.existente.pk)
        return ya

    def comprueba(self, l):
        pendiente = super().comprueba(l)
        datos = (l.r.datos or {}).get('datos') or {}
        clave = self.clave(datos)
        if clave:
            l.r.texto = clave[0]            # su número (no su ID)
        if (clave and clave[1] and l.r.existente is None and l.por_id is None and not self.a.grande
                and LineaMovil.objects.vivas().filter(numero=clave[0]).exists()):
            # la línea viva con ese número no se da de baja así: esta fila es otra, que ya entra de baja
            l.aviso(f'Hay una línea con el número {clave[0]} que no está de baja: esta fila es otra, ya de baja. Para '
                    'dar de baja aquella, usa la columna ID de una exportación.')
        return pendiente

    def unico(self, l, tipo, valor, que):
        """Repetida en el fichero: el mismo número (en formato internacional) y, si es de baja, la misma fecha de
        baja."""
        if tipo == self.modelo._meta.label:
            clave = self.clave((l.r.datos or {}).get('datos') or {})
            if clave is None:
                return
            numero, de_baja, fecha = clave
            if de_baja and self.excel_entero():
                return              # en el Excel entero, dos de baja iguales son dos líneas (ya_esta)
            valor = numero + ((f' (de baja el {fecha:%d/%m/%Y})' if fecha else ' (de baja)') if de_baja else '')
            que = 'el número'
        return super().unico(l, tipo, valor, que)
