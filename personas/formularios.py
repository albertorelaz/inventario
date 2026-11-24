from maquinas.models import Maquina
from nucleo.formularios import FormularioBase

from . import cuentas
from .models import ROL_USUARIO, SEPARA_NIVELES, Asignacion, Contacto, GrupoContactos, RolContacto


class ContactoFormulario(FormularioBase):
    GRUPOS = [
        ('Persona', ['nombre', 'login', 'codigo', 'correo', 'telefono', 'cargo']),
        ('De dónde es y dónde trabaja', ['tipo', 'empresa', 'sede', 'ubicacion']),
        ('Alta y baja', ['fecha_alta', 'activo', 'fecha_baja']),
        ('Cuenta en el inventario', ['cuenta']),
        ('Grupos, etiquetas y comentarios', ['descripcion', 'grupos', 'etiquetas', 'comentarios']),
    ]

    class Meta:
        model = Contacto
        fields = ['nombre', 'login', 'codigo', 'correo', 'telefono', 'cargo', 'tipo', 'empresa', 'sede', 'ubicacion',
                  'fecha_alta', 'activo', 'fecha_baja', 'cuenta', 'descripcion', 'grupos', 'etiquetas', 'comentarios']

    def __init__(self, *args, usuario=None, **kwargs):
        """usuario: quien lo usa (vistas.ConQuienLoUsa). La cuenta en el inventario solo le sale a quien gestiona las
        cuentas, con las que no son de otra persona; sin usuario (fuera de la web), tampoco."""
        super().__init__(*args, **kwargs)
        if not cuentas.puede_cambiarla(usuario):
            del self.fields['cuenta']
        else:
            self.fields['cuenta'].queryset = cuentas.libres(self.instance)
            self.fields['cuenta'].label_from_instance = cuentas.texto

    def _post_clean(self):
        super()._post_clean()
        # si la ha cambiado (también si la ha quitado), no se enlaza sola al guardar
        self.instance.cuenta_a_mano = 'cuenta' in self.fields and 'cuenta' in self.changed_data


class GrupoContactosFormulario(FormularioBase):
    class Meta:
        model = GrupoContactos
        fields = ['nombre', 'padre', 'responsable', 'descripcion', 'etiquetas', 'comentarios']
        help_texts = {'padre': 'Sin elegir, no está dentro de ninguno. En las plantillas va su ruta: «Informática / '
                               'Sistemas» (o solo su nombre, que no se repite).'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._sin_el_ni_lo_de_dentro()

    def _sin_el_ni_lo_de_dentro(self):
        """Al editar, «Dentro de» no ofrece el propio grupo ni lo que tiene dentro (cada opción, con su ruta). Es solo lo
        que se enseña: lo que llega (también al importar) lo comprueba el modelo (sin dar la vuelta)."""
        grupo, campo = self.instance, self.fields['padre']
        if not grupo.pk:
            return
        consulta = campo.queryset.exclude(pk=grupo.pk)
        if grupo.ruta:
            consulta = consulta.exclude(ruta__startswith=f'{grupo.ruta}{SEPARA_NIVELES}')
        opciones = campo.iterator(campo)
        opciones.queryset = consulta
        campo.widget.choices = opciones


class RolContactoFormulario(FormularioBase):
    class Meta:
        model = RolContacto
        fields = ['nombre', 'descripcion', 'comentarios']


class AsignacionFormulario(FormularioBase):
    class Meta:
        model = Asignacion
        fields = ['maquina', 'contacto', 'rol', 'prioridad', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['maquina'].queryset = Maquina.objects.order_by('nombre')
        # del que ya tiene: sin las personas que ya no están (FormularioBase._sin_retirados)
        self.fields['contacto'].queryset = self.fields['contacto'].queryset.order_by('login', 'nombre')
        if not self.instance.pk and not self.initial.get('rol'):
            usuario = RolContacto.objects.filter(nombre=ROL_USUARIO).first()
            if usuario:
                self.initial['rol'] = usuario.pk
