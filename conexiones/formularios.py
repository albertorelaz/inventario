from django import forms
from django.core.exceptions import ValidationError

from nucleo.formularios import FormularioBase

from .models import Enlace, MacVista, PuertoRed


class PuertoRedFormulario(FormularioBase):
    """Lo rellena el SNMP en los equipos que lo tienen; en los demás, se apunta a mano."""
    GRUPOS = [
        ('Puerto', ['maquina', 'puerto', 'descripcion', 'estado', 'velocidad', 'es_enlace_manual']),
        ('VLANs', ['modo', 'vlan_acceso', 'vlans_permitidas']),
        ('Comentarios', ['comentarios']),
    ]

    class Meta:
        model = PuertoRed
        fields = ['maquina', 'puerto', 'descripcion', 'estado', 'velocidad', 'es_enlace_manual', 'modo', 'vlan_acceso',
                  'vlans_permitidas', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['maquina'].queryset = self.fields['maquina'].queryset.order_by('nombre')

    def clean_maquina(self):
        """Un puerto con enlace o con MACs vistas no se pasa a otra máquina (mezclaría los datos de dos
        equipos): se da de alta en la otra."""
        maquina, puerto = self.cleaned_data.get('maquina'), self.instance
        if not puerto.pk or maquina is None or maquina.pk == puerto.maquina_id:
            return maquina
        tiene = puerto.lo_que_no_se_mueve()
        if tiene:
            raise ValidationError(f'No se puede pasar a otra máquina: tiene {tiene} de «{puerto.maquina}». '
                                  'Da de alta el puerto en la otra máquina.')
        return maquina


class SelectPuerto(forms.Select):
    """Los puertos de un desplegable con su máquina (data-de): en la página solo salen los del equipo elegido
    (inventario.js, data-inv-depende)."""

    def __init__(self, depende, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.attrs['data-inv-depende'] = depende

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcion = super().create_option(name, value, label, selected, index, subindex, attrs)
        instancia = getattr(value, 'instance', None)
        if instancia is not None:
            opcion['attrs']['data-de'] = instancia.maquina_id
        return opcion


def puertos_de(formulario, campo, equipo):
    """El desplegable de un puerto, con los de todos los equipos (la página enseña solo los de `equipo`; que sea uno
    suyo lo comprueba el modelo, con un error que lo dice)."""
    f = formulario.fields[campo]
    f.widget = SelectPuerto(equipo)
    f.widget.is_required = f.required
    f.queryset = PuertoRed.objects.select_related('maquina').order_by('maquina__nombre', 'puerto')   # y sus opciones


class MacVistaFormulario(FormularioBase):
    """Una MAC suelta leída en la consola de un switch sin SNMP (las demás llegan por plantilla o por SNMP)."""

    class Meta:
        model = MacVista
        fields = ['switch', 'puerto', 'mac', 'vlan', 'comentarios']
        help_texts = {'mac': 'Como quieras: AA:BB:CC:00:11:22, aa-bb-cc-00-11-22, aabb.cc00.1122...'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['switch'].queryset = self.fields['switch'].queryset.order_by('nombre')
        puertos_de(self, 'puerto', 'switch')


class EnlaceFormulario(FormularioBase):
    """Lo que no anuncia LLDP/CDP (un cortafuegos sin LLDP, el router del operador): los puertos de cada lado, de su
    equipo."""
    GRUPOS = [
        ('Equipo A', ['equipo_a', 'puerto_a']),
        ('Equipo B', ['equipo_b', 'puerto_b']),
        ('Enlace', ['medio']),
        ('Comentarios', ['comentarios']),
    ]

    class Meta:
        model = Enlace
        fields = ['equipo_a', 'puerto_a', 'equipo_b', 'puerto_b', 'medio', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for letra in ('a', 'b'):
            self.fields[f'equipo_{letra}'].queryset = self.fields[f'equipo_{letra}'].queryset.order_by('nombre')
            puertos_de(self, f'puerto_{letra}', f'equipo_{letra}')
