from django import forms
from django.core.exceptions import ValidationError

from nucleo.formularios import FormularioBase

from .models import VRF, DireccionIP, EstadoPuerto, Protocolo, PuertoAbierto, Rango, Segmento

# un segmento de un VRF se puede marcar «Escanear» (por si algún día lo ve), pero no se escanea: se guarda y se avisa
AVISO_ESCANEAR_VRF = ('El escáner solo ve la tabla global: un segmento de un VRF no se escanea aunque esté marcado '
                      '«Escanear».')


class SegmentoFormulario(FormularioBase):
    class Meta:
        model = Segmento
        fields = ['red', 'vrf', 'estado', 'descripcion', 'puerta_enlace', 'vlan', 'escanear', 'sede', 'en_menu',
                  'etiquetas', 'comentarios']
        help_texts = {'red': 'Por ejemplo 10.20.0.0/23.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self._usa_vrf() and 'escanear' in self.fields:
            self.fields['escanear'].help_text += ' Con VRF no se escanea: el escáner solo ve la tabla global.'

    def avisos(self):
        """Lo que se guarda pero conviene saber (lo enseñan la página al guardar y la revisión de una importación)."""
        datos = getattr(self, 'cleaned_data', None) or {}
        return [AVISO_ESCANEAR_VRF] if datos.get('vrf') and datos.get('escanear') else []


# «En el menú» al dar de alta un segmento en la web: vacío al crear = Sí, salvo si contiene otros segmentos
MENU_AUTOMATICO = 'Automático (Sí; No si contiene otros segmentos)'


class SegmentoNuevoFormulario(SegmentoFormulario):
    """El alta en la web: «En el menú» es un desplegable Automático / Sí / No (una casilla no puede quedar «vacía»).
    Automático = Sí, o No si ya hay segmentos dentro de su red (en su VRF). Al editar, y al importar, la casilla."""
    en_menu = forms.ChoiceField(label='En el menú', required=False, initial='',
                                choices=[('', MENU_AUTOMATICO), ('si', 'Sí'), ('no', 'No')],
                                help_text='Sale en el menú, bajo «Segmentos» (con cientos de segmentos, solo los que se '
                                          'usan). Automático: los que agrupan otros (un /16 con sus /24) no salen.')

    def clean(self):
        datos = super().clean()
        eleccion = datos.get('en_menu')
        if eleccion in ('si', 'no'):
            datos['en_menu'] = eleccion == 'si'
        else:
            try:
                red = Segmento._meta.get_field('red').to_python(datos.get('red'))
            except ValidationError:
                red = None      # no es una red («²», «abc»): lo dice la validación de la fila, sin buscar con ella
            dentro = red is not None and Segmento.objects.filter(
                red__dentro_de_estricto=str(red), vrf=datos.get('vrf')).exists()
            datos['en_menu'] = not dentro
        # también en la fila: si el campo no llega en el POST, el formulario dejaría el valor por defecto del modelo
        self.instance.en_menu = datos['en_menu']
        return datos


class RangoFormulario(FormularioBase):
    class Meta:
        model = Rango
        fields = ['inicio', 'fin', 'vrf', 'uso', 'servidor_dhcp', 'descripcion', 'comentarios']


class VRFFormulario(FormularioBase):
    class Meta:
        model = VRF
        fields = ['nombre', 'rd', 'descripcion', 'comentarios']


class DireccionIPFormulario(FormularioBase):
    GRUPOS = [
        ('Dirección', ['direccion', 'vrf', 'estado']),
        ('Dónde está', ['maquina', 'principal', 'nombre_dns', 'descripcion']),
        ('Reserva DHCP', ['reserva_nombre', 'reserva_mac']),
        ('Comentarios', ['etiquetas', 'comentarios']),
    ]
    principal = forms.BooleanField(label='IP principal de su máquina', required=False,
                                   help_text='La que sale en la lista de máquinas.')

    class Meta:
        model = DireccionIP
        fields = ['direccion', 'vrf', 'estado', 'maquina', 'nombre_dns', 'descripcion', 'reserva_nombre', 'reserva_mac',
                  'etiquetas', 'comentarios']
        help_texts = {'nombre_dns': 'Lo pone al día el escaneo de puertos (DNS inverso): si el DNS da otro nombre, '
                                    'sustituye a este.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # «Conflicto de IP» lo pone y lo quita el escáner
        if self.instance.estado != 'conflicto':
            self.fields['estado'].choices = [c for c in self.fields['estado'].choices if c[0] != 'conflicto']
        maquina = self.instance.maquina if self.instance.pk and self.instance.maquina_id else None
        self.fields['principal'].initial = bool(maquina and maquina.ip_principal_id == self.instance.pk)

    def clean(self):
        datos = super().clean()
        if datos.get('principal') and not datos.get('maquina'):
            self.add_error('principal', 'Para ser la principal tiene que tener máquina.')
        return datos

    def save(self, commit=True):
        ip = super().save(commit=commit)
        if commit:
            self.guarda_principal(ip)
        return ip

    def guarda_principal(self, ip):
        """La principal de su máquina se escribe en la máquina (si la IP cambia de máquina, la anterior la pierde al
        guardar la IP: DireccionIP.save())."""
        if ip.maquina_id:
            maquina = ip.maquina
            if self.cleaned_data.get('principal') and maquina.ip_principal_id != ip.pk:
                maquina.ip_principal = ip
                maquina.save(update_fields=['ip_principal', 'modificado'])
            elif not self.cleaned_data.get('principal') and maquina.ip_principal_id == ip.pk:
                maquina.ip_principal = None
                maquina.save(update_fields=['ip_principal', 'modificado'])


class PuertoAbiertoFormulario(FormularioBase):
    """
    Lo rellena el escáner: una persona dice qué hay (descripción, aplicación, comentarios), corrige el servicio
    si el escáner lo supuso mal y pasa un puerto Nuevo a Confirmado. La IP, el puerto y el protocolo se ven pero no se
    cambian (no son campos del modelo en el formulario: lo que llegue por POST no se guarda), y un puerto Confirmado o
    Cerrado ya no cambia de estado a mano. No hay alta a mano (red/urls.py).
    """
    ip = forms.CharField(label='Dirección IP', disabled=True, required=False)
    puerto = forms.IntegerField(label='Puerto', disabled=True, required=False)
    protocolo = forms.ChoiceField(label='Protocolo', choices=Protocolo.choices, disabled=True, required=False)
    field_order = ['ip', 'puerto', 'protocolo']

    class Meta:
        model = PuertoAbierto
        fields = ['servicio', 'estado', 'descripcion', 'aplicacion', 'comentarios']
        help_texts = {'servicio': 'Lo pone el escáner (lo que suele haber en ese puerto); corrígelo si no es eso.',
                      'estado': 'Confírmalo cuando sepas qué es: su aviso de puerto nuevo se da por visto.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        p = self.instance
        if p.pk:
            self.initial.update(ip=str(p.ip), puerto=p.puerto, protocolo=p.protocolo)
        # solo Nuevo → Confirmado: en Confirmado y Cerrado el estado no sale (lo cambia el escáner)
        if p.estado == EstadoPuerto.NUEVO:
            self.fields['estado'].choices = [(EstadoPuerto.NUEVO, EstadoPuerto.NUEVO.label),
                                             (EstadoPuerto.CONFIRMADO, EstadoPuerto.CONFIRMADO.label)]
        else:
            del self.fields['estado']
