import json

from django import forms

from .filtros import un_id


class NumeroRedondeado(forms.DecimalField):
    """El número de un campo personalizado (CampoPersonalizado.redondea): los decimales de más se redondean en vez
    de no valer, y las cifras enteras de más no valen. Sin decimal_places, el navegador tampoco los rechaza (step
    «any»)."""

    def to_python(self, value):
        from .models import CampoPersonalizado
        numero = super().to_python(value)
        if numero is None or not numero.is_finite():
            return numero       # validate() dice que no es un número
        return CampoPersonalizado.redondea(numero)


class FormularioBase(forms.ModelForm):
    """
    Formulario de cualquier modelo. GRUPOS reparte los campos en bloques con título:
    [('Equipo físico', ['sede', 'ubicacion', ...], 'fisica')]. El tercer valor, si está, hace que el bloque
    solo se vea cuando el campo "tipo" vale eso (máquinas físicas / virtuales).

    Lleva también los campos personalizados de su tabla (los generales y los de la categoría de la máquina o el tipo
    del periférico), en un bloque propio; sus valores se guardan en campos_extra de la fila.

    Junto a cada desplegable de algo que tiene alta, el botón «+» para crearlo sin salir (crear al vuelo:
    nucleo/crear.py). SIN_CREAR: los campos que no lo llevan. CREAR_CON: lo que su alta toma de otros campos de este
    formulario al abrirse ({'ubicacion': {'sede': 'sede'}}: la ubicación nueva, en la sede elegida). CREAR_FIJO: lo que
    su alta lleva siempre ({'host': {'tipo': 'fisica', 'seccion': 'servidor'}}). CREAR_SOLO: en un desplegable que
    ofrece menos de lo que su alta deja crear, lo único que se puede elegir, para decirlo en la ventana si lo creado no
    vale ({'host': 'un equipo físico de una categoría de tipo Servidor'}).
    """
    GRUPOS = None
    SIN_CREAR = ()
    CREAR_CON = {}
    CREAR_FIJO = {}
    CREAR_SOLO = {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._sin_retirados()
        self._textos_completos()
        # sin VRF en Ajustes no se pregunta (va oculto: si se quitara, Django dejaría de comprobar las restricciones
        # únicas en las que está, como «una IP por VRF»)
        if 'vrf' in self.fields and not self._usa_vrf():
            self.fields['vrf'].widget = forms.HiddenInput()
        if 'comentarios' in self.fields:
            self.fields['comentarios'].widget = forms.Textarea(attrs={'rows': 3})
        # las fechas, con el calendario del navegador
        for campo in self.fields.values():
            if isinstance(campo, forms.DateField):
                campo.widget = forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')
        self._solo_sus_etiquetas()
        self._fabricantes()
        self.extras = self._campos_personalizados()

    def _fabricantes(self):
        """Bajo una MAC ya puesta, su fabricante (por sus primeros dígitos, nucleo/fabricantes.py)."""
        from django.core.exceptions import FieldDoesNotExist

        from .fabricantes import fabricante
        for nombre, campo in self.fields.items():
            try:
                tipo = self._meta.model._meta.get_field(nombre).get_internal_type()
            except FieldDoesNotExist:       # un campo solo del formulario
                continue
            nombre_fabricante = fabricante(self.initial.get(nombre)) if tipo == 'MacField' else ''
            if nombre_fabricante:
                campo.help_text = f'{campo.help_text} Fabricante: {nombre_fabricante}.'.strip()

    def _textos_completos(self):
        """Los desplegables de una tabla cuyo nombre no basta sin lo que lo rodea (una ubicación sin su sede: dos
        «Planta 1» de sedes distintas) enseñan el texto completo de cada opción (su texto_completo()), con lo que
        necesita leído en la misma consulta (LEE_TEXTO_COMPLETO). Un formulario que sabe más (el «Dentro de» de una
        ubicación, con la sede ya elegida) lo cambia después."""
        for campo in self.fields.values():
            modelo = getattr(getattr(campo, 'queryset', None), 'model', None)
            if isinstance(campo, forms.ModelChoiceField) and hasattr(modelo, 'texto_completo'):
                campo.queryset = campo.queryset.select_related(*modelo.LEE_TEXTO_COMPLETO)
                campo.label_from_instance = modelo.texto_completo

    def _solo_sus_etiquetas(self):
        """Cada desplegable de etiquetas enseña solo las de su tabla (Etiqueta.de_la_tabla) y las que ya tiene la
        fila. Es solo lo que se enseña: lo que llega sin desplegable (una importación) puede traer cualquiera que
        exista."""
        from .models import Etiqueta
        tabla = self._meta.model._meta.label
        for nombre, campo in self.fields.items():
            if not isinstance(campo, forms.ModelChoiceField) or getattr(campo.queryset, 'model', None) is not Etiqueta:
                continue
            puestas = self.initial.get(nombre) or []
            puestas = list(puestas) if isinstance(puestas, (list, tuple)) else [puestas]
            if self.is_bound and hasattr(self.data, 'getlist'):
                puestas += self.data.getlist(self.add_prefix(nombre))
            ids = [str(getattr(e, 'pk', e)) for e in puestas]
            opciones = campo.iterator(campo)
            opciones.queryset = Etiqueta.de_la_tabla(tabla, [i for i in ids if un_id(i) is not None])
            campo.widget.choices = opciones

    @staticmethod
    def _usa_vrf():
        from .ajustes import usa_vrf
        return usa_vrf()

    def _valor_inicial(self, nombre):
        """El valor de un campo del modelo: el enviado (con el prefijo del formulario, si lo lleva: el de la ventana de
        crear al vuelo), el inicial o el de la fila."""
        clave = self.add_prefix(nombre)
        if self.is_bound and clave in self.data:
            return self.data.get(clave)
        if nombre in self.initial:
            valor = self.initial[nombre]
            return getattr(valor, 'pk', valor)
        return getattr(self.instance, f'{nombre}_id', None) or getattr(self.instance, nombre, None)

    def hx_vals(self, **valores):
        """El hx-vals de un campo que hace que htmx vuelva a llenar otro (el «Dentro de» de una ubicación al cambiar la
        sede): `valores` y, si el formulario lleva prefijo (el de la ventana de crear al vuelo), ese prefijo, para que
        la vista lea los campos con él (nucleo/htmx.py prefijo_de)."""
        if self.prefix:
            valores['prefijo'] = self.prefix
        return json.dumps(valores)

    def _campos_personalizados(self):
        from .models import Base, CampoPersonalizado
        from .peticion import campos_de
        modelo = self._meta.model
        if not issubclass(modelo, Base) or modelo is CampoPersonalizado:
            return []
        categoria = self._valor_inicial('categoria') if modelo._meta.label == 'maquinas.Maquina' else None
        tipo_periferico = self._valor_inicial('tipo') if modelo._meta.label == 'perifericos.Periferico' else None
        try:
            categoria = int(categoria) if categoria else None
        except (TypeError, ValueError):
            categoria = None
        try:
            tipo_periferico = int(tipo_periferico) if tipo_periferico else None
        except (TypeError, ValueError):
            tipo_periferico = None
        extras = campos_de(modelo, categoria, tipo_periferico)
        guardados = self.instance.campos_extra or {}
        for c in extras:
            campo = c.campo_formulario()
            campo.initial = c.de_guardado(guardados.get(c.clave))
            self.fields[c.nombre_campo] = campo
        return extras

    def _post_clean(self):
        super()._post_clean()
        # los campos personalizados, a campos_extra (los de otras categorías que ya tuviera la fila se quedan)
        if self.extras:
            valores = dict(self.instance.campos_extra or {})
            for c in self.extras:
                if c.nombre_campo in self.cleaned_data:
                    valor = c.a_guardar(self.cleaned_data[c.nombre_campo])
                    if valor is None:
                        valores.pop(c.clave, None)
                    else:
                        valores[c.clave] = valor
            self.instance.campos_extra = valores

    def bloques(self):
        # no se llama «grupos»: en la plantilla, form.grupos es antes el campo «grupos» si el formulario lo tiene (el
        # de los contactos), y el formulario salía vacío
        extras = [self[c.nombre_campo] for c in self.extras]
        nombres_extra = {c.nombre_campo for c in self.extras}
        if not self.GRUPOS:
            salida = [{'titulo': None, 'campos': [c for c in self.visible_fields() if c.name not in nombres_extra],
                       'tipo': ''}]
        else:
            usados, salida = set(nombres_extra), []
            for grupo in self.GRUPOS:
                titulo, nombres = grupo[0], grupo[1]
                campos = [self[n] for n in nombres if n in self.fields and not self[n].is_hidden]
                usados.update(nombres)
                if campos:
                    salida.append({'titulo': titulo, 'campos': campos, 'tipo': grupo[2] if len(grupo) > 2 else ''})
            resto = [c for c in self.visible_fields() if c.name not in usados]
            if resto:
                salida.append({'titulo': 'Otros datos', 'campos': resto, 'tipo': ''})
        if extras:
            salida.append({'titulo': 'Campos personalizados', 'campos': extras, 'tipo': ''})
        return salida

    def _sin_retirados(self):
        """
        Lo retirado no sale en los desplegables de lo nuevo: una sede o una ubicación retiradas (el modelo de destino
        dice cuáles en RETIRADOS, una condición). Lo que la fila ya tiene se sigue ofreciendo, con un aviso, para que
        se pueda cambiar. Un formulario que después cambie el queryset de uno de esos campos tiene que partir del que
        ya tiene (self.fields[...].queryset.select_related(...)), o volvería a ofrecer lo retirado.
        """
        from django.db.models import Q
        for nombre, campo in self.fields.items():
            if not isinstance(campo, forms.ModelChoiceField):      # también los de varios (ModelMultipleChoiceField)
                continue
            modelo = getattr(campo.queryset, 'model', None)
            retirados = getattr(modelo, 'RETIRADOS', None)
            if retirados is None:
                continue
            como = getattr(modelo, 'RETIRADO_COMO', 'está retirada')       # una persona «ya no está»
            actuales = self._actuales(nombre)
            campo.queryset = campo.queryset.filter(~retirados | Q(pk__in=actuales))
            if not isinstance(campo, forms.ModelMultipleChoiceField):
                campo.error_messages = {**campo.error_messages,
                                        'invalid_choice': f'Esa opción no se puede elegir: {como} o no existe.'}
            if actuales:
                ya = [str(o) for o in campo.queryset.model._default_manager.filter(retirados, pk__in=actuales)]
                if ya:
                    aviso = f'Atención: {", ".join(f"«{o}»" for o in ya)} {como}; para lo nuevo ya no se ofrece.'
                    campo.help_text = f'{campo.help_text} {aviso}'.strip()

    def _actuales(self, nombre):
        """Los ids que la fila guardada tiene en un campo que apunta a otra tabla (ninguno si es nueva)."""
        if not self.instance.pk:
            return set()
        try:
            f = self.instance._meta.get_field(nombre)
        except Exception:       # noqa: BLE001  un campo solo del formulario
            return set()
        if f.many_to_many:
            return set(getattr(self.instance, nombre).values_list('pk', flat=True))
        valor = getattr(self.instance, f.attname, None) if f.is_relation else None
        return {valor} if valor is not None else set()
