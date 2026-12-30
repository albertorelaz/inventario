from collections import Counter

from django import forms
from django.db.models import Q
from django.urls import reverse
from django.utils.html import format_html

from aplicaciones.models import LEIDOS, Software, SoftwareInstalado
from nucleo.filtros import un_id
from nucleo.formularios import FormularioBase
from nucleo.selector_icono import SelectorIcono
from red.models import DireccionIP

from . import recursos
from .models import (MAC, SECCIONES, Acceso, CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo, SistemaOperativo,
                     TipoCategoria, TipoMaquina)


def _perfil_solo_de_la_administracion(formulario, usuario):
    """El perfil de acceso de una máquina o de un clúster (con él, la lectura le manda las credenciales del perfil) solo
    lo pone, lo cambia o lo quita quien puede cambiar los perfiles (descubrimiento.probar.PERMISO): a los demás les
    sale sin poder tocarlo (lo enviado no cuenta). Sin usuario (fuera de la web; la importación lo comprueba ella),
    como siempre."""
    from descubrimiento.probar import PERMISO
    if usuario is None or usuario.has_perm(PERMISO) or 'perfil_de_acceso' not in formulario.fields:
        return
    campo = formulario.fields['perfil_de_acceso']
    campo.disabled = True
    # un campo sin poder tocarlo toma su valor de los iniciales: no cuentan los de la URL («Añadir» desde la lista
    # filtrada por un perfil: nucleo/vistas.Nuevo.get_initial), solo el que ya tiene
    formulario.initial['perfil_de_acceso'] = formulario.instance.perfil_de_acceso_id
    campo.help_text = f'{campo.help_text} Solo lo pone o lo cambia quien puede cambiar los perfiles de acceso.'.strip()


# los avisos de un tipo que no casa con la categoría (MaquinaFormulario.avisos): solo si la categoría tiene al menos
# estas máquinas, todas del otro tipo
MIN_PARA_AVISAR = 3
EN_PLURAL = {'fisica': 'equipos físicos', 'virtual': 'máquinas virtuales'}


class MaquinaFormulario(FormularioBase):
    """
    La categoría, según su tipo (De usuario, Servidor, Comunicaciones y seguridad o Dispositivo: la sección del menú
    en la que salen sus máquinas). El tipo va primero y el desplegable Categoría enseña solo las de ese tipo (htmx lo
    vuelve a llenar al cambiarlo); sin tipo, todas, agrupadas por sección. Al abrirlo, el tipo sale de desde dónde se
    abre (seccion: la vista la saca de ?seccion=, ?tipo_categoria= o de la categoría de la lista desde la que se pulsó
    «Añadir»; ?todas=1, ninguno) o, al editar, de su categoría, con un enlace a todas. Al guardar se comprueba: una
    categoría de otro tipo no vale, salvo la que la máquina ya tenía.
    """
    # la memoria y el disco, en GB con decimales (se guardan en MB: recursos.a_mb, × 1024 y redondeo al MB), los mismos
    # en físicas y virtuales
    memoria_gb = forms.DecimalField(label='Memoria (GB)', required=False, min_value=0, max_digits=25,
                                    decimal_places=10, widget=forms.NumberInput(attrs={'step': 'any'}))
    disco_gb = forms.DecimalField(label='Disco (GB)', required=False, min_value=0, max_digits=25, decimal_places=10,
                                  widget=forms.NumberInput(attrs={'step': 'any'}))
    # campo del formulario -> campo del modelo (en MB)
    EN_MB = {'memoria_gb': 'memoria_mb', 'disco_gb': 'disco_mb'}

    # primero el tipo de su categoría (De usuario, Servidor, Comunicaciones y seguridad o Dispositivo): no es un campo
    # de la máquina, sirve para que el desplegable Categoría enseñe solo las de ese tipo; htmx lo vuelve a llenar al
    # cambiarlo (vistas.py)
    tipo_categoria = forms.ChoiceField(label='Tipo', required=False, choices=[('', 'Todos'), *TipoCategoria.choices],
                                       help_text='El de su categoría: el desplegable Categoría enseña solo las de este '
                                                 'tipo.')

    GRUPOS = [
        ('Datos generales', ['tipo_categoria', 'categoria', 'nombre', 'tipo', 'estado', 'fecha_baja', 'descripcion',
                             'criticidad', 'ip_principal', 'etiquetas']),
        ('Quién', ['responsable', 'departamento']),
        # también las virtuales (la sede vacía: la de su ubicación o la de su anfitrión, Maquina.sede_y_origen)
        ('Dónde', ['sede', 'ubicacion']),
        ('Equipo', ['modelo', 'num_serie', 'num_inventario', 'imei', 'imei_2', 'proveedor', 'fecha_compra',
                    'fin_garantia'], 'fisica'),
        ('Recursos', ['cpu', 'memoria_gb', 'disco_gb', 'almacenamiento', 'sistema_operativo']),
        # el clúster, en los hipervisores físicos y en las virtuales sin anfitrión; «Alojada en», solo en las virtuales
        # (lo comprueba Maquina.clean)
        ('Virtualización', ['cluster', 'host']),
        ('Software', ['software']),
        ('Administración', ['usuario_admin', 'entrada_gestor', 'perfil_de_acceso', 'excluir_descubrimiento']),
        ('Comentarios', ['comentarios']),
    ]
    # crear al vuelo (nucleo/crear.py): la IP principal es una de las suyas (se añaden desde su ficha); la ubicación
    # nueva, en la sede elegida; la categoría nueva, del tipo elegido; el anfitrión nuevo, un servidor físico (si no lo
    # es, la ventana no lo guarda)
    SIN_CREAR = ('ip_principal',)
    CON_USUARIO = True          # la vista le dice quién lo usa (nucleo/vistas.Formulario): el perfil y el software
    CREAR_CON = {'ubicacion': {'sede': 'sede'}, 'categoria': {'tipo': 'tipo_categoria'}}
    CREAR_FIJO = {'host': {'tipo': 'fisica', 'seccion': 'servidor'}}
    CREAR_SOLO = {'host': 'un equipo físico de una categoría de tipo Servidor'}

    class Meta:
        model = Maquina
        fields = ['tipo', 'nombre', 'estado', 'fecha_baja', 'categoria', 'descripcion', 'responsable', 'departamento',
                  'criticidad', 'sistema_operativo',
                  'cluster', 'ip_principal', 'sede', 'ubicacion', 'modelo', 'num_serie', 'num_inventario', 'imei',
                  'imei_2', 'proveedor', 'fecha_compra', 'fin_garantia', 'host', 'cpu', 'usuario_admin', 'entrada_gestor',
                  'software', 'almacenamiento', 'perfil_de_acceso', 'excluir_descubrimiento', 'etiquetas',
                  'comentarios']

    def __init__(self, *args, seccion=None, url_todas=None, usuario=None, **kwargs):
        from descubrimiento.probar import destino_por_confirmar
        super().__init__(*args, **kwargs)
        self.usuario = usuario
        # si su destino (su IP principal o su nombre) estaba confirmado antes de que el formulario lo cambie (save)
        self._destino_confirmado = bool(self.instance.pk) and destino_por_confirmar(self.instance) is None
        _perfil_solo_de_la_administracion(self, usuario)
        # partiendo del que ya tiene: sin las retiradas (FormularioBase._sin_retirados), salvo la suya. Solo los equipos
        # físicos de una categoría de tipo Servidor (y el que ya tiene, aunque no lo sea: se puede seguir editando)
        self.fields['host'].queryset = (self.fields['host'].queryset
                                        .filter(Q(tipo='fisica', categoria__tipo='servidor')
                                                | Q(pk=self.instance.host_id or 0))
                                        .order_by('nombre'))
        self.fields['host'].help_text = ('Un equipo físico de una categoría de tipo Servidor (normalmente un '
                                         f'hipervisor). {self.fields["host"].help_text}').strip()
        self._cluster_del_anfitrion()
        self._categorias_de_su_tipo(seccion, url_todas)
        # los perfiles de la API de un hipervisor van en el clúster, y los de Redfish en la gestión remota de los
        # servidores, no en la máquina (Maquina.clean)
        from descubrimiento.models import DE_HIPERVISOR, DE_REDFISH
        perfil = self.fields['perfil_de_acceso']
        perfil.queryset = perfil.queryset.exclude(Q(tipo__in=(*DE_HIPERVISOR, *DE_REDFISH))
                                                  & ~Q(pk=self.instance.perfil_de_acceso_id or 0))
        self.fields['modelo'].queryset = Modelo.objects.select_related('fabricante')
        self._software_a_mano()
        for gb, mb in self.EN_MB.items():
            if gb not in self.initial:
                self.initial[gb] = recursos.en_gb(getattr(self.instance, mb))
            self.fields[gb].help_text = 'Se guarda en MB (× 1024, redondeando al MB).'
        if self.instance.pk:
            self.fields['ip_principal'].queryset = DireccionIP.objects.filter(maquina=self.instance)
        else:
            self.fields['ip_principal'].queryset = DireccionIP.objects.none()
            self.fields['ip_principal'].help_text = 'Se elige después de añadirle IPs.'

    def _software_a_mano(self):
        """El software, del catálogo escrito a mano («Nombre versión»), y marcado lo que apuntó una persona (a mano o
        importado). Lo que apuntó la lectura SNMP o una auditoría (LEIDOS) ni sale marcado ni se toca al guardar
        (_guarda_software): en un servidor son cientos y pasarían del tope de campos de un formulario."""
        suyos = []
        if self.instance.pk:
            suyos = list(SoftwareInstalado.objects.filter(maquina=self.instance)
                         .exclude(origen__in=LEIDOS).values_list('software_id', flat=True))
            if not self.is_bound:
                self.initial['software'] = suyos
        campo = self.fields['software']
        campo.queryset = Software.objects.filter(Q(automatico=False) | Q(pk__in=suyos)).order_by('nombre', 'version')
        campo.help_text = ('Del catálogo escrito a mano (Aplicaciones → Software), lo que apunta una persona: lo que '
                           'se marca queda «A mano», desde hoy, y lo que se desmarca se quita de su software '
                           'instalado. Lo que apuntan la lectura SNMP y las auditorías no sale marcado ni se quita al '
                           'guardar: está en su software instalado (la lista a la que lleva la tarjeta «Software» de '
                           'la ficha).')
        # añadir y quitar software instalado tienen sus permisos, como en su lista y en la importación: sin ninguno de
        # los dos, el campo no se puede tocar; con uno, al guardar solo se hace eso (_guarda_software)
        if self.usuario is not None and not (self.puede_software('add') or self.puede_software('delete')):
            campo.disabled = True
            campo.help_text += ' Para cambiarlo hace falta poder añadir o quitar software instalado.'

    def puede_software(self, accion):
        """¿Puede quien lo usa añadir ('add') o quitar ('delete') software instalado? Sin usuario (fuera de la web),
        sí."""
        return self.usuario is None or self.usuario.has_perm(f'aplicaciones.{accion}_softwareinstalado')

    def _save_m2m(self):
        # el software, aparte (_guarda_software): sin él en cleaned_data, Django no lo toca
        elegidos = self.cleaned_data.pop('software', None)
        try:
            super()._save_m2m()
        finally:
            if elegidos is not None:
                self.cleaned_data['software'] = elegidos
        if elegidos is not None and not self.fields['software'].disabled:
            self._guarda_software({s.pk for s in elegidos})

    def save(self, commit=True):
        maquina = super().save(commit)
        if commit:
            self._confirma_destino(maquina)
        return maquina

    def _confirma_destino(self, maquina):
        """Quien puede cambiar los perfiles deja confirmado el destino al que lleva lo que cambia aquí (la IP principal
        o el nombre), si el de antes lo estaba: uno que cambió otro se confirma aparte, mirándolo (Lecturas SNMP). Al
        poner o cambiar el perfil, Maquina.save ya lo confirma."""
        from descubrimiento.probar import PERMISO, confirma_destino, destino_por_confirmar
        if (self.usuario is not None and self.usuario.has_perm(PERMISO) and self._destino_confirmado
                and destino_por_confirmar(maquina) is not None):
            confirma_destino(maquina)

    def _guarda_software(self, ids):
        """Lo marcado (ids): se quita lo que apuntó una persona y ya no está marcado, y se añade lo que no tenía («A
        mano», desde hoy: lo que pone SoftwareInstalado por defecto), cada uno con su historial. Lo que ya tenía se
        queda como estaba, y lo que apuntaron la lectura SNMP o una auditoría no se toca. Quitar y añadir, cada uno con
        su permiso (puede_software): sin el suyo, no se hace."""
        m = self.instance
        if self.puede_software('delete'):
            (SoftwareInstalado.objects.filter(maquina=m).exclude(origen__in=LEIDOS)
             .exclude(software_id__in=ids).delete())
        if self.puede_software('add'):
            ya = set(SoftwareInstalado.objects.filter(maquina=m, software_id__in=ids)
                     .values_list('software_id', flat=True))
            SoftwareInstalado.objects.bulk_create([SoftwareInstalado(maquina=m, software_id=pk)
                                                   for pk in sorted(ids - ya)], ignore_conflicts=True)

    def tipo_elegido(self, seccion=None):
        """El tipo de categoría del formulario: el enviado; si no, el de desde dónde se abre (seccion, de la vista: ''
        es ninguno, con ?todas=1), el de ?tipo_categoria= o el de su categoría (la que ya tiene al editar o la que trae
        «Añadir» desde la lista de una categoría)."""
        validos = set(TipoCategoria.values)
        if self.is_bound:
            tipo = self.data.get(self.add_prefix('tipo_categoria'))
            return tipo if tipo in validos else ''
        if seccion is not None:
            return seccion if seccion in validos else ''
        tipo = self.initial.get('tipo_categoria')
        if tipo in validos:
            return tipo
        categoria = self._valor_inicial('categoria')
        categoria = getattr(categoria, 'pk', categoria)
        if un_id(categoria) is not None:
            return CategoriaMaquina.objects.filter(pk=categoria).values_list('tipo', flat=True).first() or ''
        return ''

    def _categorias_de_su_tipo(self, seccion=None, url_todas=None):
        """El desplegable Categoría, solo con las del tipo elegido (la que ya tiene sigue), con lo que dice de qué tipo
        son y el enlace a todas (url_todas, de la vista); sin tipo, todas, agrupadas por sección. Al cambiar el tipo,
        htmx pide el desplegable a la vista categorias_del_tipo (vistas.py), como el «Dentro de» de una ubicación."""
        tipo = self.tipo_elegido(seccion)
        self.seccion = tipo or None
        if not self.is_bound:
            self.initial['tipo_categoria'] = tipo
        campo = self.fields['categoria']
        todas = campo.queryset.order_by('nombre')
        if tipo:
            campo.queryset = todas.filter(Q(tipo=tipo) | Q(pk=self.instance.categoria_id or 0))
            nombre = SECCIONES[tipo]
            campo.error_messages['invalid_choice'] = f'Esa categoría no es de «{nombre}».'
            campo.help_text = (format_html('Las de «{}». <a href="{}">Ver todas las categorías</a>', nombre, url_todas)
                               if url_todas else f'Las de «{nombre}».')
        else:
            campo.queryset = todas
            grupos = [(SECCIONES[t], [(c.pk, c.nombre) for c in todas if c.tipo == t]) for t in SECCIONES]
            campo.widget.choices = [('', campo.empty_label), *(g for g in grupos if g[1])]
        self.fields['tipo_categoria'].widget.attrs.update({
            'hx-get': reverse('maquinas:maquina_categorias'), 'hx-trigger': 'change',
            'hx-target': f'#{self["categoria"].auto_id}', 'hx-swap': 'outerHTML',
            'hx-include': f'[name="{self.add_prefix("categoria")}"]',
        })
        if self.prefix:
            self.fields['tipo_categoria'].widget.attrs['hx-vals'] = self.hx_vals()

    def avisos(self):
        """Lo que se guarda pero conviene mirar: el tipo (física o virtual) que no es el de todas las demás máquinas de
        su categoría (una VDI física). Solo avisa: una categoría no dice de qué tipo son sus máquinas, y hay de las dos
        (servidores físicos y virtuales)."""
        m = self.instance
        if not m.categoria_id:
            return []
        tipos = Counter(Maquina.objects.filter(categoria_id=m.categoria_id).exclude(pk=m.pk)
                        .values_list('tipo', flat=True))
        if len(tipos) != 1 or m.tipo in tipos:
            return []
        (otro, n), = tipos.items()
        if n < MIN_PARA_AVISAR:
            return []
        return [f'Las otras {n} máquinas de la categoría «{m.categoria}» son {EN_PLURAL[otro]} y esta es '
                f'{TipoMaquina(m.tipo).label.lower()}: comprueba el tipo o la categoría.']

    def _cluster_del_anfitrion(self):
        """El clúster de una virtual alojada es el de su anfitrión: no se ofrece, lo pone Maquina.save(). Una virtual
        sin anfitrión (en la nube) lo elige."""
        campo = self.fields['cluster']
        if self.instance.pk and self.instance.tipo == 'virtual' and self.instance.host_id:
            host = self.instance.host
            campo.disabled = True
            campo.help_text = (f'El de su anfitrión, «{host}»: cambia con él.' if host.cluster_id
                               else f'Su anfitrión, «{host}», no es de ningún clúster.')
        else:
            campo.help_text = 'En una máquina virtual alojada, el de su anfitrión (se pone solo).'

    def _post_clean(self):
        # los GB del formulario, en MB, antes de que el modelo se valide
        for gb, mb in self.EN_MB.items():
            if gb in self.cleaned_data:
                setattr(self.instance, mb, recursos.a_mb(self.cleaned_data[gb]))
        super()._post_clean()


class MACFormulario(FormularioBase):
    class Meta:
        model = MAC
        fields = ['direccion', 'maquina', 'descripcion', 'comentarios']
        help_texts = {'direccion': 'Como quieras: AA:BB:CC:00:11:22, aa-bb-cc-00-11-22, aabb.cc00.1122...',
                      'descripcion': 'Si la máquina tiene varias tarjetas, cuál es (eth1, iLO, wifi...).'}


class ClusterFormulario(FormularioBase):
    CON_USUARIO = True          # el perfil de acceso, solo quien puede cambiar los perfiles

    class Meta:
        model = Cluster
        fields = ['nombre', 'plataforma', 'estado', 'sede', 'perfil_de_acceso', 'etiquetas', 'comentarios']

    def __init__(self, *args, usuario=None, **kwargs):
        super().__init__(*args, **kwargs)
        # solo los de la API de un hipervisor (y el que ya tiene, aunque no lo sea: se puede seguir editando y
        # Cluster.clean dice por qué no vale)
        from descubrimiento.models import DE_HIPERVISOR
        campo = self.fields['perfil_de_acceso']
        campo.queryset = campo.queryset.filter(Q(tipo__in=DE_HIPERVISOR) | Q(pk=self.instance.perfil_de_acceso_id or 0))
        _perfil_solo_de_la_administracion(self, usuario)


class CategoriaMaquinaFormulario(FormularioBase):
    # una casilla (en la base puede llegar vacía al crearla desde fuera del formulario: save() pone la de su tipo)
    se_presta = forms.BooleanField(label='Se presta', required=False,
                                   help_text=CategoriaMaquina._meta.get_field('se_presta').help_text)

    class Meta:
        model = CategoriaMaquina
        fields = ['nombre', 'tipo', 'se_presta', 'icono_propio', 'descripcion', 'comentarios']
        widgets = {'icono_propio': SelectorIcono()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._se_presta_segun_el_tipo()

    def _se_presta_segun_el_tipo(self):
        """«Se presta» empieza con la de su tipo (Sí en las de usuario) y cambia con él sin recargar la página: htmx pide
        la casilla a la vista se_presta (vistas.py) al cambiar el tipo, como el «Dentro de» de una ubicación. Al
        editar, la que tiene."""
        if not self.is_bound and self.initial.get('se_presta') is None:
            self.initial['se_presta'] = CategoriaMaquina.se_presta_de(self.initial.get('tipo') or self.instance.tipo)
        self.fields['tipo'].widget.attrs.update({
            'hx-get': reverse('maquinas:categoriamaquina_se_presta'), 'hx-trigger': 'change',
            'hx-target': f'#{self["se_presta"].auto_id}', 'hx-swap': 'outerHTML',
        })
        if self.prefix:
            self.fields['tipo'].widget.attrs['hx-vals'] = self.hx_vals()


class FabricanteFormulario(FormularioBase):
    class Meta:
        model = Fabricante
        fields = ['nombre', 'textos', 'web_soporte', 'url_garantia', 'comentarios']


class SistemaOperativoFormulario(FormularioBase):
    class Meta:
        model = SistemaOperativo
        fields = ['nombre', 'familia', 'fabricante', 'version', 'fin_soporte', 'textos', 'comentarios']


class ModeloFormulario(FormularioBase):
    class Meta:
        model = Modelo
        fields = ['fabricante', 'nombre', 'part_number', 'comentarios']




class AccesoFormulario(FormularioBase):
    CREAR_CON = {'ip': {'maquina': 'maquina'}}         # la IP nueva, de la máquina elegida
    CREAR_SOLO = {'ip': 'una IP de una máquina (la del acceso)'}

    class Meta:
        model = Acceso
        fields = ['maquina', 'tipo', 'direccion', 'ip', 'descripcion', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['maquina'].queryset = self.fields['maquina'].queryset.order_by('nombre')     # sin las retiradas
        self._solo_las_ips_de_su_maquina()

    def _solo_las_ips_de_su_maquina(self):
        """El desplegable IP enseña solo las IPs de la máquina elegida (sin máquina, ninguna), y se vuelve a llenar al
        cambiarla sin recargar la página: htmx lo pide a la vista ips_del_acceso (vistas.py), como el «Dentro de» de
        una ubicación. Es solo lo que se enseña: lo que llega lo comprueba el modelo (una IP de su máquina)."""
        campo = self.fields['ip']
        campo.queryset = DireccionIP.objects.filter(maquina__isnull=False).select_related('maquina')
        maquina = self._valor_inicial('maquina')
        maquina = un_id(maquina)
        opciones = campo.iterator(campo)
        opciones.queryset = campo.queryset.filter(maquina_id=maquina) if maquina else campo.queryset.none()
        campo.label_from_instance = lambda ip: str(ip.direccion.ip)
        campo.widget.choices = opciones
        self.fields['maquina'].widget.attrs.update({
            'hx-get': reverse('maquinas:acceso_ips'), 'hx-trigger': 'change',
            'hx-target': f'#{self["ip"].auto_id}', 'hx-swap': 'outerHTML',
            'hx-include': f'[name="{self.add_prefix("ip")}"]',
        })
        if self.prefix:
            self.fields['maquina'].widget.attrs['hx-vals'] = self.hx_vals()
