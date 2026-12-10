"""
Crear al vuelo (nucleo/crear.py): el botón «+» junto a los desplegables de los formularios abre el alta de lo que se
elige en él en una ventana (nucleo/ventana.html, inventario.js) y, al guardar, lo deja elegido. Es el alta de siempre:
la misma vista, los mismos permisos y el mismo historial, con los campos con el prefijo «ventana-».
"""
import json

from maquinas.formularios import AccesoFormulario, CategoriaMaquinaFormulario, MaquinaFormulario
from perifericos.formularios import PerifericoFormulario
from ubicaciones.formularios import UbicacionFormulario

from .pruebas import PruebaWeb


class ConPrefijo(PruebaWeb):
    """El formulario de la ventana lleva el prefijo «ventana-»: lee lo enviado con él, y los desplegables que htmx
    vuelve a llenar al cambiar otro mandan el prefijo a su vista."""

    def test_lo_enviado_con_el_prefijo(self):
        sede, categoria = self.d.sede.pk, self.d.categorias['Servidor'].pk
        self.assertEqual(UbicacionFormulario(data={'ventana-sede': str(sede)}, prefix='ventana').sede_elegida(), sede)
        self.assertEqual(UbicacionFormulario(data={'sede': str(sede)}).sede_elegida(), sede)
        # con prefijo, lo que llega sin él no es de este formulario
        self.assertIsNone(UbicacionFormulario(data={'sede': str(sede)}, prefix='ventana').sede_elegida())
        formulario = MaquinaFormulario(data={'ventana-categoria': str(categoria)}, prefix='ventana')
        self.assertEqual(formulario._valor_inicial('categoria'), str(categoria))

    def test_los_desplegables_que_se_vuelven_a_llenar(self):
        # sin prefijo, como siempre
        self.assertEqual(UbicacionFormulario().fields['sede'].widget.attrs['hx-vals'], '{}')
        self.assertNotIn('hx-vals', MaquinaFormulario().fields['tipo_categoria'].widget.attrs)
        # con el de la ventana: el desplegable que se llena es el suyo, y su vista sabe el prefijo
        casos = [(UbicacionFormulario, 'sede', '#id_ventana-padre'),
                 (MaquinaFormulario, 'tipo_categoria', '#id_ventana-categoria'),
                 (CategoriaMaquinaFormulario, 'tipo', '#id_ventana-se_presta'),
                 (PerifericoFormulario, 'sede', '#id_ventana-ubicacion'),
                 (AccesoFormulario, 'maquina', '#id_ventana-ip')]
        for formulario, campo, destino in casos:
            with self.subTest(formulario.__name__):
                attrs = formulario(prefix='ventana').fields[campo].widget.attrs
                self.assertEqual(attrs['hx-target'], destino)
                self.assertEqual(json.loads(attrs['hx-vals'])['prefijo'], 'ventana')
