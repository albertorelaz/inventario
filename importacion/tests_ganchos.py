"""
Pruebas de los ganchos genéricos de las celdas de las plantillas automáticas:
- Modelo.de_celda(texto, consulta) y en_celda(): lo que no se nombra por su nombre (un periférico, por su nº de
  inventario o de serie) se busca y se escribe con ellos, en la importación (ReglaFormulario.busca), en la exportación
  (exportar.Valores.texto) y en las listas desplegables (valores_de_lista);
- Modelo.BUSCA_DENTRO = {campo: campo de la fila}: lo de una columna se busca entre lo de lo que ya dice la fila (la IP
  de un acceso, entre las de su máquina);
- sin los ganchos, todo como hasta ahora.
Los ganchos de celda los tiene Periferico (b-per), no Maquina: se prueban con mock.patch.object(..., create=True) sobre
la columna Servidor DHCP de Rangos de IPs (una máquina). Acceso.BUSCA_DENTRO es de b-maq: «sin el gancho» se prueba
quitándoselo con mock.patch.object. Datos inventados (IPs privadas).
"""
import csv
import io
from unittest import mock

from maquinas.models import Acceso, Maquina
from nucleo.ficha import url_de
from nucleo.models import Ajustes
from nucleo.pruebas import inet
from red.models import VRF, DireccionIP, Rango

from . import valores as v
from .automaticas import ReglaFormulario, valores_de_lista
from .plantillas import por_clave
from .tests_cambios import Cambios


def de_celda(cls, texto, consulta):
    """Un gancho como el de un periférico: por su nº de inventario (sin mayúsculas, no se repite) y, si no, por su nº
    de serie; Invalido si hay varias con ese nº de serie."""
    por_inventario = consulta.filter(num_inventario__iexact=texto).first()
    if por_inventario is not None:
        return por_inventario
    encontradas = list(consulta.filter(num_serie__iexact=texto)[:2])
    if len(encontradas) > 1:
        raise v.Invalido(f'hay varias máquinas con el nº de serie «{texto}»')
    return encontradas[0] if encontradas else None


def en_celda(self):
    return self.num_inventario


def con_los_ganchos():
    """Maquina con de_celda y en_celda, como los tendrá un periférico."""
    return (mock.patch.object(Maquina, 'de_celda', classmethod(de_celda), create=True),
            mock.patch.object(Maquina, 'en_celda', en_celda, create=True))


CABECERA = 'Primera dirección *;Última dirección *;Uso *;Servidor DHCP\r\n'


class DeCeldaYEnCelda(Cambios):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.fw = Maquina.objects.create(nombre='fw-dhcp', num_inventario='INV-FW-1')
        for nombre in ('dhcp-a', 'dhcp-b'):
            # el nº de inventario no se repite, y el de serie solo en las virtuales
            Maquina.objects.create(nombre=nombre, tipo='virtual', num_serie='INV-DOBLE')
        Rango.objects.filter(pk=cls.d.dhcp.pk).update(servidor_dhcp=cls.fw)

    def revisa(self, filas):
        importacion, analisis = self.sube(csv_=CABECERA + ''.join(f'{";".join(f)}\r\n' for f in filas),
                                          plantilla='rangos-de-ips', cambios=False)
        return importacion, self.filas(analisis)

    def servidores_exportados(self):
        texto = self.abre(url_de(Rango, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        return texto, [f['Servidor DHCP'] for f in csv.DictReader(io.StringIO(texto), delimiter=';')]

    def test_con_los_ganchos(self):
        uno, otro = con_los_ganchos()
        with uno, otro:
            importacion, filas = self.revisa([
                ['10.20.1.200', '10.20.1.220', 'DHCP dinámico', 'inv-fw-1'],        # por su nº de inventario
                ['10.20.1.100', '10.20.1.110', 'Reservado', 'fw-dhcp'],             # por su nombre, ya no
                ['10.20.1.120', '10.20.1.130', 'Reservado', 'INV-DOBLE']])          # por su serie: su Invalido
            self.assertEqual([f.estado for f in filas], ['nueva', 'error', 'error'])
            self.assertEqual(filas[0].datos['datos']['servidor_dhcp'], str(self.fw.pk))
            self.assertEqual(filas[1].errores, ['Servidor DHCP: no existe «fw-dhcp» (máquinas)'])
            self.assertEqual(filas[2].errores, ['Servidor DHCP: hay varias máquinas con el nº de serie '
                                                '«INV-DOBLE»'])
            self.importa(importacion)
            self.assertEqual(Rango.objects.get(inicio__host_es='10.20.1.200').servidor_dhcp, self.fw)
            # se escribe con en_celda, y lo escrito vuelve «Ya está»
            texto, servidores = self.servidores_exportados()
            self.assertEqual(sorted(servidores), ['INV-FW-1', 'INV-FW-1'])
            _, analisis = self.sube(csv_=texto, plantilla='rangos-de-ips')
            self.assertEqual({f.estado for f in self.filas(analisis)}, {'existe'})
            # y la lista desplegable, también
            self.assertIn('INV-FW-1', valores_de_lista('objetos:maquinas.Maquina'))
            self.assertNotIn('fw-dhcp', valores_de_lista('objetos:maquinas.Maquina'))

    def test_sin_los_ganchos_como_hasta_ahora(self):
        self.assertFalse(hasattr(Maquina, 'de_celda') or hasattr(Maquina, 'en_celda'))
        _, filas = self.revisa([['10.20.1.200', '10.20.1.220', 'DHCP dinámico', 'FW-DHCP'],
                                ['10.20.1.100', '10.20.1.110', 'Reservado', 'INV-FW-1']])
        self.assertEqual([f.estado for f in filas], ['nueva', 'error'])
        self.assertEqual(filas[0].datos['datos']['servidor_dhcp'], str(self.fw.pk))
        _, servidores = self.servidores_exportados()
        self.assertEqual(servidores, ['fw-dhcp'])
        self.assertIn('fw-dhcp', valores_de_lista('objetos:maquinas.Maquina'))


class BuscaDentro(Cambios):
    """Con «Usa VRF», dos 10.0.0.5 en dos VRF, una de cada máquina: con Acceso.BUSCA_DENTRO = {'ip': 'maquina'}, la IP
    de cada acceso es la de su máquina; sin él, es ambigua (como hasta ahora)."""

    CSV = ('Máquina *;Tipo de acceso *;URL o dirección *;IP\r\n'
           'srv-a;Web;https://10.0.0.5;10.0.0.5\r\n'
           'srv-b;SSH;ssh://10.0.0.5;10.0.0.5\r\n'
           'srv-a;SSH;ssh://10.0.0.9;10.0.0.9\r\n')          # la de la otra máquina

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        cls.a, cls.b = (Maquina.objects.create(nombre=n) for n in ('srv-a', 'srv-b'))
        vrf_a, vrf_b = (VRF.objects.create(nombre=n) for n in ('VRF A', 'VRF B'))
        cls.ip_a = DireccionIP.objects.create(direccion=inet('10.0.0.5/24'), vrf=vrf_a, maquina=cls.a)
        cls.ip_b = DireccionIP.objects.create(direccion=inet('10.0.0.5/24'), vrf=vrf_b, maquina=cls.b)
        DireccionIP.objects.create(direccion=inet('10.0.0.9/24'), vrf=vrf_b, maquina=cls.b)

    def revisa(self):
        importacion, analisis = self.sube(csv_=self.CSV, plantilla='accesos', cambios=False)
        return importacion, self.filas(analisis)

    def test_entre_las_de_su_maquina(self):
        with mock.patch.object(Acceso, 'BUSCA_DENTRO', {'ip': 'maquina'}, create=True):
            importacion, filas = self.revisa()
            self.assertEqual([f.estado for f in filas], ['nueva', 'nueva', 'error'], [f.errores for f in filas])
            self.assertEqual(filas[2].errores, ['IP: no existe «10.0.0.9» (direcciones IP)'])
            self.importa(importacion)
        self.assertEqual(Acceso.objects.get(direccion='https://10.0.0.5').ip, self.ip_a)
        self.assertEqual(Acceso.objects.get(direccion='ssh://10.0.0.5').ip, self.ip_b)

    def test_sin_el_gancho_como_hasta_ahora(self):
        with mock.patch.object(Acceso, 'BUSCA_DENTRO', {}, create=True):
            _, filas = self.revisa()
        self.assertEqual([f.estado for f in filas], ['error'] * 3)
        self.assertEqual(filas[0].errores, ['IP: hay varios «10.0.0.5»: escríbelo como sale en la web'])
        # la de otra máquina la rechaza el formulario
        self.assertEqual(filas[2].errores, ['IP: Tiene que ser una IP de esta máquina.'])

    def test_si_la_fila_no_lo_dice_entre_todos(self):
        """Sin la máquina en la fila (o si la crea una hoja anterior, sin su id aún), entre todas: lo comprueba el
        formulario."""
        analisis = mock.Mock(grande=False, pendientes={}, sin_topes=False)
        regla = ReglaFormulario(analisis, por_clave('accesos'))
        todas = DireccionIP.objects.all()
        with mock.patch.object(Acceso, 'BUSCA_DENTRO', {'ip': 'maquina'}, create=True):
            self.assertEqual(set(regla.dentro('ip', todas, {'maquina': str(self.a.pk)})),
                             set(DireccionIP.objects.filter(maquina=self.a)))
            self.assertEqual(regla.dentro('ip', todas, {}), todas)
            self.assertEqual(regla.dentro('ip', todas, {'maquina': ''}), todas)
            self.assertEqual(regla.dentro('descripcion', todas, {'maquina': str(self.a.pk)}), todas)
        with mock.patch.object(Acceso, 'BUSCA_DENTRO', {}, create=True):        # sin el gancho
            self.assertEqual(regla.dentro('ip', todas, {'maquina': str(self.a.pk)}), todas)
