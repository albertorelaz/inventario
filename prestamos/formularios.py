import re

from django import forms
from django.core.validators import MaxLengthValidator
from django.db.models import Q

from nucleo.formularios import FormularioBase

from .lineas import normaliza_numero
from .models import LineaMovil, Prestamo
from .se_presta import condicion_maquinas, condicion_perifericos


class PrestamoFormulario(FormularioBase):
    GRUPOS = [
        ('Qué se presta: una máquina o un periférico, uno de los dos', ['maquina', 'periferico']),
        ('A quién y cuándo', ['persona', 'desde', 'devolucion_prevista', 'devuelto_el', 'notas']),
        ('Comentarios', ['comentarios']),
    ]
    # lo prestado: (campo, la condición de lo que se presta, cómo se dice que está retirado)
    SE_PRESTA = (('maquina', condicion_maquinas, 'retirada'), ('periferico', condicion_perifericos, 'retirado'))
    # la máquina nueva, de las categorías de usuario (las que se prestan); lo que no se presta, la ventana no lo guarda
    CREAR_FIJO = {'maquina': {'seccion': 'usuario'}}
    CREAR_SOLO = {'maquina': 'una máquina de una categoría que se presta',
                  'periferico': 'un periférico de un tipo que se presta'}
    # «Entregado por» es la cuenta que registra el préstamo: en la web no se ve ni se cambia (el modelo la tiene
    # editable=False y __init__ la quita), pero es una columna de la plantilla «Préstamos» (importar.py), de texto y
    # sin lista desplegable: la plantilla no publica las cuentas
    entregado_por = forms.CharField(
        label='Entregado por', required=False, max_length=150,
        help_text='El usuario de la cuenta que registró el préstamo. Lo pone la aplicación: en una hoja o un CSV '
                  'sueltos no se lee (es quien importa); al importar el Excel entero, sí.')

    class Meta:
        model = Prestamo
        fields = ['maquina', 'periferico', 'persona', 'desde', 'devolucion_prevista', 'devuelto_el', 'notas',
                  'comentarios']
        # en la plantilla (al importar, una celda vacía es hoy); en la web empieza con hoy y __init__ lo quita
        help_texts = {'desde': 'Vacía: hoy.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields.pop('entregado_por', None)
        if 'desde' in self.fields:
            self.fields['desde'].help_text = ''
        # partiendo del que ya tienen: solo lo que se presta y las personas que siguen (_sin_retirados), salvo lo suyo
        self.fields['maquina'].queryset = self.fields['maquina'].queryset.order_by('nombre')
        perifericos = self.fields['periferico'].queryset
        # lo que pinta el nombre de cada uno (su tipo, cuando sea un enlace a su catálogo, y su modelo)
        lee = ['modelo__fabricante', *(['tipo'] if perifericos.model._meta.get_field('tipo').is_relation else [])]
        self.fields['periferico'].queryset = perifericos.select_related(*lee).order_by('tipo', 'num_inventario',
                                                                                      'num_serie', 'pk')

    def _sin_retirados(self):
        """Lo de FormularioBase (sin lo retirado ni las personas que ya no están) y, en lo prestado, solo lo que se
        presta (se_presta.py). Lo que la fila ya tiene se sigue ofreciendo, con un aviso, para poder editar y
        devolver un préstamo de algo que después dejó de prestarse."""
        super()._sin_retirados()
        for nombre, condicion, retirado in self.SE_PRESTA:
            campo = self.fields.get(nombre)
            if campo is None:
                continue
            se_presta = condicion()
            actuales = self._actuales(nombre)
            campo.queryset = campo.queryset.filter(se_presta | Q(pk__in=actuales))
            campo.error_messages = {**campo.error_messages, 'invalid_choice':
                                    f'Esa opción no se puede elegir: no se presta, está {retirado} o no existe.'}
            if actuales:
                ya = campo.queryset.model._default_manager.filter(pk__in=actuales).exclude(se_presta)
                retirados = getattr(campo.queryset.model, 'RETIRADOS', None)
                if retirados is not None:
                    ya = ya.exclude(retirados)          # de lo retirado ya avisa FormularioBase
                ya = [str(o) for o in ya]
                if ya:
                    aviso = (f'Atención: {", ".join(f"«{o}»" for o in ya)} ya no se presta; para un préstamo nuevo no '
                             'se ofrece.')
                    campo.help_text = f'{campo.help_text} {aviso}'.strip()


# las columnas de la plantilla salen de base_fields, en su orden: «Entregado por» (declarado, va al final) delante de
# los comentarios
PrestamoFormulario.base_fields = {n: PrestamoFormulario.base_fields[n] for n in (
    'maquina', 'periferico', 'persona', 'desde', 'devolucion_prevista', 'devuelto_el', 'notas', 'entregado_por',
    'comentarios')}


class LineaMovilFormulario(FormularioBase):
    GRUPOS = [
        ('Línea', ['numero', 'iccid', 'tipo_sim', 'estado', 'extension']),
        ('Quién la usa', ['persona', 'dispositivo']),
        ('Contrato', ['operador', 'tarifa', 'coste_mensual', 'contrato', 'fecha_alta', 'fin_permanencia',
                      'fecha_baja']),
        ('Etiquetas y comentarios', ['etiquetas', 'comentarios']),
    ]
    # el número y el ICCID se escriben como vengan (con espacios, guiones, «(0)»...) y se guardan sin ellos: su campo
    # admite más de lo que se guarda
    ESCRITO_COMO_VENGA = {'numero': 40, 'iccid': 40}

    class Meta:
        model = LineaMovil
        # en el orden de las columnas de su plantilla (en la web, el de GRUPOS)
        fields = ['numero', 'iccid', 'tipo_sim', 'operador', 'tarifa', 'estado', 'dispositivo', 'persona', 'extension',
                  'fecha_alta', 'fecha_baja', 'fin_permanencia', 'coste_mensual', 'contrato', 'etiquetas',
                  'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre, maximo in self.ESCRITO_COMO_VENGA.items():
            campo = self.fields.get(nombre)
            if campo is None:
                continue
            campo.max_length = maximo
            campo.validators = [v for v in campo.validators if not isinstance(v, MaxLengthValidator)]
            campo.validators.append(MaxLengthValidator(maximo))
            campo.widget.attrs['maxlength'] = str(maximo)
        # partiendo del que ya tienen: sin las máquinas retiradas ni las personas que ya no están
        # (FormularioBase._sin_retirados), salvo lo suyo
        if 'persona' in self.fields:
            self.fields['persona'].queryset = self.fields['persona'].queryset.order_by('login', 'nombre')
        if 'dispositivo' in self.fields:
            self.fields['dispositivo'].queryset = self.fields['dispositivo'].queryset.order_by('nombre')

    def clean_numero(self):
        """En formato internacional y sin espacios: así lo que se guarda, y lo que compara una plantilla con lo que
        ya hay, es siempre igual."""
        numero = self.cleaned_data.get('numero')
        if not numero:
            return numero
        try:
            return normaliza_numero(numero)
        except ValueError as e:
            raise forms.ValidationError(str(e)) from None

    def clean_iccid(self):
        """Sin espacios (en la SIM viene en grupos de cuatro); que sean 19 o 20 cifras lo mira el modelo."""
        return re.sub(r'\s', '', self.cleaned_data.get('iccid') or '')
