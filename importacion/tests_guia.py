"""
Lo que la guía de uso (docs/guia/permisos-y-cuentas.md) promete de la importación: cada fila pide los permisos de
todo lo que crea, igual que en la web.
"""
from maquinas.models import Acceso, Maquina
from nucleo.pruebas import PruebaWeb

# las ayudas de sus pruebas, por el módulo: con la clase Importar aquí, se volverían a pasar todas sus pruebas
from . import tests as pruebas


class PermisosDeCadaFila(PruebaWeb):
    sube, comprueba, filas, huella, importa = (pruebas.Importar.sube, pruebas.Importar.comprueba,
                                               pruebas.Importar.filas, pruebas.Importar.huella,
                                               pruebas.Importar.importa)

    def test_la_url_de_una_maquina_pide_el_permiso_de_los_accesos(self):
        # «Uso diario» da de alta máquinas, pero no accesos (en la web tampoco puede)
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        importacion, analisis = self.comprueba(hojas := {
            'Servidor': [['Nombre *', 'URL de la aplicación'],
                         ['srv-guia-sin-url', ''],
                         ['srv-guia-con-url', 'https://srv-guia.example.org']],
            'Firewall': [['Nombre *', 'URL de gestión'], ['fw-guia', 'https://10.20.0.5']],
        })
        sin_url, con_url = self.filas(analisis, 'Servidor')
        firewall, = self.filas(analisis, 'Firewall')
        self.assertEqual((sin_url.estado, sin_url.errores), ('nueva', []))
        self.assertEqual(con_url.errores, ['No tienes permiso para añadir accesos («URL de la aplicación»).'])
        self.assertEqual(firewall.errores, ['No tienes permiso para añadir accesos («URL de gestión»).'])
        self.importa(self.comprueba(pruebas.sin_las_malas(hojas, analisis))[0])
        self.assertEqual(list(Maquina.objects.filter(nombre__contains='-guia').values_list('nombre', flat=True)),
                         ['srv-guia-sin-url'])
        self.assertFalse(Acceso.objects.filter(direccion__in=['https://srv-guia.example.org', 'https://10.20.0.5'])
                         .exists())

    def test_con_el_permiso_la_url_se_guarda(self):
        self.client.force_login(self.admin)
        importacion, analisis = self.comprueba({'Firewall': [['Nombre *', 'URL de gestión'],
                                                             ['fw-guia', 'https://10.20.0.5']]})
        self.assertEqual(self.filas(analisis, 'Firewall')[0].estado, 'nueva')
        self.importa(importacion)
        self.assertEqual(list(Maquina.objects.get(nombre='fw-guia').accesos.values_list('direccion', flat=True)),
                         ['https://10.20.0.5'])
