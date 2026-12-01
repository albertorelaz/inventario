"""
«Altas y cambios» en la hoja «Puertos abiertos» (ReglaPuertoAbierto.revisa_existente): un puerto que ya está es
«Ya está», con los mismos avisos que en «Solo altas», y nunca «Cambia» con lo del fichero. Al importar, un resultado de
escaneo lo pone al día (completa(), porque su fila lo pide con datos['completa']) y una exportación de la lista no lo
toca. En «Altas y cambios», lo que no vale de una fila que ya está es un error (como en las demás hojas) y la segunda
fila del mismo puerto, también; en «Solo altas», no (lo de la columna con errores no se pone). Con datos inventados.
"""
from django.utils import timezone

from escaner.models import Aviso

from . import tests_importar_ips as ips       # por el módulo: con su clase aquí, se volverían a pasar sus pruebas
from . import tests_puertos as puertos
from .models import PuertoAbierto

HOJA = 'Puertos abiertos'


class AltasYCambios(puertos.ConPuertos, ips.ConImportar):
    def filas(self, analisis, hoja=HOJA):
        return super().filas(analisis, hoja)

    def en_los_dos_modos(self, filas):
        """{modo: [(estado, cambios, avisos, errores)]} de las mismas filas, en «Solo altas» y en «Altas y cambios»."""
        return {cambios: [(f.estado, f.cambios or [], f.avisos, f.errores)
                          for f in self.filas(self.comprueba({HOJA: filas}, cambios=cambios)[1])]
                for cambios in (False, True)}

    def test_un_escaneo_lo_pone_al_dia_como_en_solo_altas(self):
        filas = [puertos.ESCANEO,
                 ['10.20.0.145', 443, 'TCP', 'https-nuevo', 'Portal web', 'wiki', 'Visto por un escaneo'],
                 ['10.20.0.145', 8080, '', '', 'Otra', '', '']]
        modos = self.en_los_dos_modos(filas)
        self.assertEqual(modos[True], modos[False])
        self.assertEqual([(estado, cambios) for estado, cambios, *_ in modos[True]], [('existe', [])] * 2)
        self.assertIn('Estaba Cerrado: vuelve a Nuevo, con su aviso de puerto abierto otra vez.', modos[True][1][2])
        antes = timezone.now()
        importacion, analisis = self.comprueba({HOJA: filas}, cambios=True)
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas'], resultado['errores']), (0, 0, 0), resultado)
        p = self.puerto(self.nuevo)
        self.assertGreaterEqual(p.ultima, antes)
        self.assertEqual((p.estado, p.servicio, p.descripcion, p.aplicacion, p.comentarios),
                         ('nuevo', 'https-nuevo', 'Portal web', self.d.wiki, 'Visto por un escaneo'))
        p = self.puerto(self.cerrado)
        self.assertEqual((p.estado, p.descripcion), ('nuevo', self.cerrado.descripcion))     # no se pisa
        self.assertEqual(list(Aviso.objects.filter(tipo='P').values_list('texto', flat=True)),
                         ['Puerto 8080/tcp abierto otra vez en 10.20.0.145 (srv-web) · http-alt.'])

    def test_una_exportacion_no_lo_toca(self):
        filas = [puertos.EXPORTACION + ['Servicio'],
                 ['10.20.0.145', 8080, 'Nuevo', 'Otra descripción', 'http-alt'],
                 ['10.20.0.171', 22, 'Confirmado', '', 'ssh-cambiado']]
        modos = self.en_los_dos_modos(filas)
        self.assertEqual(modos[True], modos[False])
        self.assertEqual([(estado, cambios, errores) for estado, cambios, _, errores in modos[True]],
                         [('existe', [], [])] * 2)
        importacion, _ = self.comprueba({HOJA: filas}, cambios=True)
        self.importa(importacion)
        for p in (self.cerrado, self.confirmado):
            with self.subTest(p.puerto):
                ahora = self.puerto(p)
                self.assertEqual((ahora.estado, ahora.ultima, ahora.descripcion, ahora.servicio),
                                 (p.estado, p.ultima, p.descripcion, p.servicio))
        self.assertFalse(Aviso.objects.filter(tipo='P').exists())

    def test_lo_que_no_vale_y_la_fila_repetida(self):
        filas = [puertos.ESCANEO,
                 ['10.20.0.145', 443, '', '', '', 'Aplicación que no está', ''],
                 ['10.20.0.171', 22, '', 'ssh', '', '', ''],
                 ['10.20.0.171', 22, '', 'ssh', '', '', '']]          # el mismo puerto, otra vez
        modos = self.en_los_dos_modos(filas)
        self.assertEqual([(estado, errores) for estado, _, _, errores in modos[False]], [('existe', [])] * 3)
        (mala, _, mala_errores), (buena, _, buena_errores), (repetida, _, repetida_errores) = [
            (estado, cambios, ' '.join(errores)) for estado, cambios, _, errores in modos[True]]
        self.assertEqual((mala, buena, repetida), ('error', 'existe', 'error'))
        self.assertIn('no hay ninguna aplicación que se llame «Aplicación que no está»', mala_errores)
        self.assertEqual(buena_errores, '')
        self.assertIn('Repetida en el fichero', repetida_errores)
        importacion, _ = self.comprueba({HOJA: filas}, cambios=True)
        antes = self.puerto(self.nuevo).ultima
        self.importa(importacion)
        self.assertEqual(self.puerto(self.nuevo).ultima, antes)           # la fila con error no se importa
        self.assertGreater(self.puerto(self.confirmado).ultima, self.confirmado.ultima)
        self.assertEqual(PuertoAbierto.objects.count(), 3)
