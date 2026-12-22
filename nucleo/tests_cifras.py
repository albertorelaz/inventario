"""
Las cifras que llegan de fuera (un parámetro de la dirección, un campo de un formulario, el código del doble factor)
son solo del 0 al 9. str.isdigit() y el \\d de re dan por cifras también «²», «①» o las de otros alfabetos («１２»,
«١٢»), que int(), los id de la base y hmac.compare_digest no aceptan: la petición acababa en un error 500. Se miran
con nucleo.filtros.un_id() (un id), con isascii() delante de isdigit() o con [0-9] en las expresiones.

- en el código (sin las pruebas ni las migraciones): ningún isdigit() sin isascii() en la misma línea y ningún \\d;
- las páginas que leían así un id dan su página o su 404 con «²», no un 500 (el código del doble factor, en
  accesos/tests_doble_factor.py).
"""
import io
import re
import tokenize
from urllib.parse import urlencode

from django.test import SimpleTestCase
from django.urls import reverse

from maquinas.models import Acceso, Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb
from perifericos.models import Periferico
from ubicaciones.models import Ubicacion

from .tests_generico import RAIZ, ficheros

RARAS = ('²', '①', '１２', '١٢')
# «una letra»: [^\W\d_] quita las cifras de las letras (no lee ninguna)
SIN_CIFRAS = '[^\\W\\d_]'


def codigo_python():
    """Las rutas (relativas) de los .py de la aplicación: sin las pruebas ni las migraciones."""
    for relativa in ficheros():
        if (relativa.suffix == '.py' and 'migrations' not in relativa.parts
                and not relativa.name.startswith(('tests', 'pruebas'))):
            yield relativa


def lee_cifras(nombre, texto):
    """[«fichero:línea: qué»] de un .py: los isdigit() sin isascii() en su línea y los \\d de sus textos."""
    encontrado, nombres = [], {}
    for t in tokenize.generate_tokens(io.StringIO(texto).readline):
        tipo = tokenize.tok_name[t.type]
        if t.type == tokenize.NAME:
            nombres.setdefault(t.start[0], set()).add(t.string)
        elif ('STRING' in tipo or 'MIDDLE' in tipo) and re.search(r'\\d', t.string.replace(SIN_CIFRAS, '')):
            encontrado.append(f'{nombre}:{t.start[0]}: \\d en una expresión (usa [0-9])')
    for linea, de_la_linea in sorted(nombres.items()):
        if 'isdigit' in de_la_linea and 'isascii' not in de_la_linea:
            encontrado.append(f'{nombre}:{linea}: isdigit() sin isascii() (usa nucleo.filtros.un_id)')
    return encontrado


class SoloCifrasDel0Al9(SimpleTestCase):
    def test_el_codigo_no_lee_cifras_de_otros_alfabetos(self):
        encontrado = [f for relativa in codigo_python()
                      for f in lee_cifras(relativa, (RAIZ / relativa).read_text(encoding='utf-8'))]
        self.assertEqual(encontrado, [])

    def test_la_prueba_encuentra_lo_que_busca(self):
        texto = ("import re\n\nA = int(x) if x.isdigit() else 0\nB = x.isascii() and x.isdigit()\n"
                 "C = re.compile(r'^\\d+$')\nD = re.compile(r'[0-9]+')\nE = re.compile(r'[^\\W\\d_]')\n"
                 "F = re.compile(rf'\\d{{{n}}}')\n'''str.isdigit() en un texto no cuenta'''\n")
        self.assertEqual([f.split(': ', 1)[0] for f in lee_cifras('x.py', texto)], ['x.py:5', 'x.py:8', 'x.py:3'])


class PaginasConCifrasRaras(PruebaWeb):
    def test_los_id_de_la_direccion(self):
        urls = [
            reverse('ubicaciones:ubicacion_dentro_de'),
            url_de(Ubicacion, 'nuevo'),
            reverse('perifericos:ubicaciones_de_la_sede'),
            url_de(Periferico, 'nuevo'),
            reverse('maquinas:maquina_categorias'),
            url_de(Maquina, 'nuevo'),
            url_de(Acceso, 'nuevo'),
            reverse('aplicaciones:softwareinstalado_nuevo'),
            reverse('nucleo:registro'),
            reverse('nucleo:registro_exportar') + '?formato=csv&',
            reverse('nucleo:registro_notas') + '?formato=csv&',
        ]
        for rara in RARAS:
            consulta = urlencode({'ubicacion': rara, 'padre': rara, 'sede': rara, 'periferico': rara,
                                  'categoria': rara, 'etiquetas': rara, 'maquina': rara, 'software': rara,
                                  'autor': f'u{rara}'})
            for url in urls:
                with self.subTest(url=url, rara=rara):
                    self.abre(url + ('' if url.endswith('&') else '?') + consulta)
            with self.subTest('la lista de periféricos con un tipo así', rara=rara):
                r = self.client.get(url_de(Periferico, 'lista') + '?' + urlencode({'tipo': rara}))
                self.assertIn(r.status_code, (200, 302))
            with self.subTest('marcar verificado un periférico así', rara=rara):
                r = self.client.post(reverse('perifericos:marcar_verificados'), {'periferico': rara})
                self.assertEqual(r.status_code, 404)
        # con las de verdad, como siempre
        servidor = self.d.categorias['Servidor']
        r = self.abre(url_de(Maquina, 'nuevo') + f'?etiquetas={self.d.etiqueta.pk}&categoria={servidor.pk}')
        self.assertEqual(r.context['form'].tipo_elegido(), servidor.tipo)


class NumerosConTope(SimpleTestCase):
    def test_cada_filtro_numerico_tiene_su_tope_de_cifras(self):
        """El NumberFilter que pone django-filter (un DecimalField con un tope de 1e50 y nada más) deja pasar
        «-1e1500000», y pasarlo a int() tarda minutos: todos los filtros numéricos de las listas, con su tope de
        cifras (nucleo.filtros.entero), también los que salen de Meta.fields."""
        import importlib

        import django_filters as df
        from django.apps import apps

        from .filtros import FiltroBase
        for app in apps.get_app_configs():
            if (RAIZ / app.label / 'filtros.py').exists():
                importlib.import_module(f'{app.name}.filtros')
        clases, pendientes = [], [FiltroBase]
        while pendientes:
            clase = pendientes.pop()
            clases.append(clase)
            pendientes += clase.__subclasses__()
        numericos = [(clase.__name__, nombre, filtro) for clase in clases
                     for nombre, filtro in clase.base_filters.items() if isinstance(filtro, df.NumberFilter)]
        self.assertIn('PuertoAbiertoFiltro', {clase for clase, _, _ in numericos})
        for clase, nombre, filtro in numericos:
            with self.subTest(filtro=clase, campo=nombre):
                self.assertIsNotNone(filtro.extra.get('max_digits'))
