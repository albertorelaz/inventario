from django.urls import reverse

from nucleo.formularios import FormularioBase
from nucleo.selector_icono import SelectorIcono

from .models import SEPARA_NIVELES, Sede, TipoUbicacion, Ubicacion


class TipoUbicacionFormulario(FormularioBase):
    class Meta:
        model = TipoUbicacion
        fields = ['nombre', 'icono_propio', 'comentarios']
        widgets = {'icono_propio': SelectorIcono()}


class SedeFormulario(FormularioBase):
    class Meta:
        model = Sede
        fields = ['nombre', 'codigo', 'estado', 'direccion', 'zona_horaria', 'responsable', 'etiquetas', 'comentarios']


class UbicacionFormulario(FormularioBase):
    CREAR_CON = {'padre': {'sede': 'sede'}}         # el «Dentro de» nuevo, en la sede elegida

    class Meta:
        model = Ubicacion
        fields = ['sede', 'padre', 'nombre', 'tipo', 'estado', 'en_mapa', 'responsable', 'etiquetas', 'comentarios']
        labels = {'en_mapa': 'Mostrar en el mapa'}
        help_texts = {'padre': 'Sin elegir, está directamente en la sede. En las plantillas va su ruta dentro de la '
                               'sede: «Edificio B / Planta 1».'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._solo_las_de_su_sede()

    def sede_elegida(self):
        """El id de la sede del formulario: la enviada, la inicial o la de la ubicación; si no se dice, la del «Dentro
        de» inicial (al añadir desde la lista de lo que hay dentro de una, que solo pasa esa). None si no se sabe."""
        valor = self._valor_inicial('sede')
        if not valor and not self.is_bound and 'sede' not in self.initial:
            padre = self._valor_inicial('padre')
            if str(padre or '').isdigit():
                valor = Ubicacion.objects.filter(pk=padre).values_list('sede_id', flat=True).first()
                if valor:
                    self.initial['sede'] = valor
        valor = getattr(valor, 'pk', valor)
        return int(valor) if str(valor or '').isdigit() else None

    def _solo_las_de_su_sede(self):
        """«Dentro de» enseña solo las ubicaciones de la sede elegida, con su ruta (la sede ya se ve al lado);
        sin sede, ninguna. Al cambiar la sede se vuelve a llenar sin recargar la página: htmx pide el desplegable a la
        vista dentro_de (vistas.py). Al editar, sin ella misma ni lo que tiene dentro. Es solo lo que se enseña: lo que
        llega (también al importar) lo comprueba el modelo (de la misma sede, sin dar la vuelta)."""
        campo, sede = self.fields['padre'], self.sede_elegida()
        consulta = campo.queryset.none()
        if sede is not None:
            consulta = campo.queryset.filter(sede_id=sede)
            u = self.instance
            if u.pk:
                consulta = consulta.exclude(pk=u.pk)
                if u.sede_id == sede and u.ruta:
                    consulta = consulta.exclude(ruta__startswith=f'{u.ruta}{SEPARA_NIVELES}')
        campo.label_from_instance = str
        opciones = campo.iterator(campo)
        opciones.queryset = consulta
        campo.widget.choices = opciones
        vals = {'ubicacion': self.instance.pk} if self.instance.pk else {}
        self.fields['sede'].widget.attrs.update({
            'hx-get': reverse('ubicaciones:ubicacion_dentro_de'), 'hx-trigger': 'change',
            'hx-target': f'#{self["padre"].auto_id}', 'hx-swap': 'outerHTML',
            'hx-include': f'[name="{self.add_prefix("padre")}"]', 'hx-vals': self.hx_vals(**vals),
        })
