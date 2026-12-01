"""
Pruebas de la importación de Direcciones IP:
- «Conflicto de IP» lo pone y lo quita el escáner: al importar se ignora (la IP nueva entra Asignada; la que ya está
  no cambia), así que una lista exportada con IPs en conflicto se vuelve a importar tal cual;
- la hoja va después de todas las de máquinas: la IP puede ser de un portátil que se crea en el mismo Excel;
- Principal: si la hoja de la máquina nueva le pone otra IP, gana Direcciones IP (con aviso); dos filas para la misma
  máquina, gana la primera;
- la regla deja el objeto completo también en las filas que ya están (lo que necesita «Altas y cambios»): en «Altas y
  cambios», lo que cambian sus celdas, sin el «Conflicto de IP» que se ignora;
- la Última respuesta (la pone al día el escáner) se exporta y se importa, en la hora de aquí: una IP «Candidata a
  liberar» va y vuelve con desde cuándo no responde, y el escáner no la cambia de estado por llegar importada
  (también por el Excel de todo el inventario: importacion.tests_global, IdaYVuelta).
Las columnas se buscan por su título y solo se suben las que hacen falta (la columna VRF, con «Usa VRF»).
"""
import io
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from escaner.models import EstadoSegmento
from escaner.tests import eventos_de, pasada, servidor
from importacion.models import Importacion
from importacion.plantillas import todas
from importacion.reglas import orden
from importacion.tests import excel_con
from importacion.vistas import TIPO_XLSX
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.models import Ajustes
from nucleo.pruebas import PruebaWeb

from .models import DireccionIP, Segmento


class ConImportar(PruebaWeb):
    def comprueba(self, hojas=None, contenido=None, nombre='ips.xlsx', cambios=False):
        """Sube un Excel (con esas hojas o ese contenido; en «Solo altas» o, con cambios, en «Altas y cambios») y
        devuelve (importación, comprobación)."""
        datos = {'fichero': SimpleUploadedFile(nombre, contenido if contenido is not None else excel_con(hojas),
                                               content_type=TIPO_XLSX)}
        if cambios:
            datos['cambios'] = 'on'
        r = self.client.post(reverse('importacion:subir'), datos)
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000] if r.status_code != 302 else '')
        importacion = Importacion.objects.order_by('-pk').first()
        return importacion, self.abre(r['Location']).context['analisis']

    def filas(self, analisis, hoja='Direcciones IP'):
        return next(h for h in analisis.hojas if h.titulo == hoja).filas

    def importa(self, importacion):
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        self.assertRedirects(r, importacion.get_absolute_url())
        importacion.refresh_from_db()
        return importacion.resultado

    def mensajes(self, fila):
        return fila.errores + fila.avisos

    def usa_vrf(self):
        """«Usa VRF» marcado: sin él, la columna VRF no es de la plantilla (y la hoja se bloquea)."""
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})


class ConflictoSeIgnora(ConImportar):
    AVISO = '«Conflicto de IP» lo pone y lo quita el escáner: se ignora.'

    def test_fila_nueva_entra_asignada(self):
        importacion, analisis = self.comprueba({'Direcciones IP': [
            ['Dirección *', 'Estado'], ['10.20.0.98', 'Conflicto de IP'], ['10.20.0.97', 'conflicto']]})
        filas = self.filas(analisis)
        self.assertEqual([(f.estado, f.errores, f.avisos) for f in filas], [('nueva', [], [self.AVISO])] * 2)
        self.assertEqual(self.importa(importacion)['creadas'], 2)
        self.assertEqual({DireccionIP.objects.get(direccion__host_es=ip).estado for ip in ('10.20.0.98', '10.20.0.97')},
                         {'asignada'})

    def test_la_que_ya_esta_no_cambia(self):
        # en «Solo altas», «Ya está» sin más (lo que ya está no enseña los avisos de lo que haría si fuera nueva)
        hoja = {'Direcciones IP': [['Dirección *', 'Estado'], ['10.20.0.200', 'Conflicto de IP']]}
        importacion, analisis = self.comprueba(hoja)
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.existente, fila.avisos), ('existe', self.d.ip_revisar, []))
        self.importa(importacion)
        self.assertEqual(DireccionIP.objects.get(pk=self.d.ip_revisar.pk).estado, 'revisar')
        # en «Altas y cambios», tampoco: la celda se ignora, con su aviso
        importacion, analisis = self.comprueba(hoja, cambios=True)
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.cambios, fila.avisos), ('existe', [], [self.AVISO]))
        self.importa(importacion)
        self.assertEqual(DireccionIP.objects.get(pk=self.d.ip_revisar.pk).estado, 'revisar')
        # y si la fila cambia otra cosa, cambia solo eso
        importacion, analisis = self.comprueba({'Direcciones IP': [
            ['Dirección *', 'Estado', 'Descripción'], ['10.20.0.200', 'Conflicto de IP', 'La de la impresora']]},
            cambios=True)
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, [str(c) for c in fila.cambios]),
                         ('cambia', ['Descripción: Detectada por el escáner → La de la impresora']))
        self.assertEqual(self.importa(importacion)['cambiadas'], 1)
        ip = DireccionIP.objects.get(pk=self.d.ip_revisar.pk)
        self.assertEqual((ip.estado, ip.descripcion), ('revisar', 'La de la impresora'))

    def test_exportada_y_vuelta_a_importar(self):
        self.usa_vrf()          # los datos de prueba tienen una IP en un VRF (sin la columna, sería otra vez la global)
        DireccionIP.objects.filter(pk=self.d.ip_revisar.pk).update(estado='conflicto')
        r = self.abre(url_de(DireccionIP, 'exportar') + '?formato=xlsx')
        hoja = load_workbook(io.BytesIO(r.content))['Direcciones IP']
        cabeceras = [c.value for c in hoja[1]]
        estados = {fila[cabeceras.index('Dirección *')]: fila[cabeceras.index('Estado')]
                   for fila in hoja.iter_rows(min_row=2, values_only=True)}
        self.assertEqual(estados['10.20.0.200/23'], 'Conflicto de IP')
        importacion, analisis = self.comprueba(contenido=r.content)
        filas = self.filas(analisis)
        self.assertEqual({f.estado for f in filas}, {'existe'})                 # todas «Ya está»
        self.assertEqual(len(filas), DireccionIP.objects.count())
        self.assertEqual(self.importa(importacion)['creadas'], 0)
        self.assertEqual(DireccionIP.objects.get(pk=self.d.ip_revisar.pk).estado, 'conflicto')
        # en «Altas y cambios», también: no cambia nada (la que está en conflicto, con su aviso)
        importacion, analisis = self.comprueba(contenido=r.content, cambios=True)
        filas = self.filas(analisis)
        self.assertEqual({(f.estado, tuple(f.cambios), tuple(f.errores)) for f in filas}, {('existe', (), ())})
        en_conflicto, = [f for f in filas if f.texto == '10.20.0.200']
        self.assertIn(self.AVISO, en_conflicto.avisos)
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas']), (0, 0))
        self.assertEqual(DireccionIP.objects.get(pk=self.d.ip_revisar.pk).estado, 'conflicto')

    def test_la_ayuda_de_la_plantilla(self):
        estado = next(c for p in todas() if p.clave == 'direcciones-ip' for c in p.columnas if c.campo == 'estado')
        self.assertIn('se ignora', estado.ayuda)


class MaquinaDelMismoExcel(ConImportar):
    # la hoja única de máquinas, con la categoría en su columna
    PORTATIL = ['Nombre *', 'Categoría', 'MACs', 'IP principal']

    def test_la_hoja_va_despues_de_todas_las_de_maquinas(self):
        claves = orden()
        maquinas = [p.clave for p in todas() if p.modelo == 'maquinas.Maquina']
        self.assertTrue(maquinas)
        self.assertTrue(all(claves.index(c) < claves.index('direcciones-ip') for c in maquinas))

    def test_ip_de_un_portatil_nuevo(self):
        # la hoja de IPs va primero en el fichero: se lee después de todas formas
        importacion, analisis = self.comprueba({
            'Direcciones IP': [['Dirección *', 'Máquina'], ['10.20.0.152', 'portatil-nuevo-01']],
            'Máquinas': [self.PORTATIL, ['PORTATIL-NUEVO-01', 'Portátil', '', '']],
        })
        self.assertEqual([h.titulo for h in analisis.hojas], ['Máquinas', 'Direcciones IP'])
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('nueva', []))
        self.assertEqual(self.importa(importacion)['creadas'], 2)
        portatil = Maquina.objects.get(nombre='PORTATIL-NUEVO-01')
        self.assertEqual(DireccionIP.objects.get(direccion__host_es='10.20.0.152').maquina, portatil)

    def test_principal_gana_la_hoja_de_ips(self):
        importacion, analisis = self.comprueba({
            'Máquinas': [self.PORTATIL, ['PORTATIL-NUEVO-01', 'Portátil', '02:00:00:00:a1:01', '10.20.0.150'],
                         ['PORTATIL-NUEVO-02', 'Portátil', '', '']],
            'Direcciones IP': [['Dirección *', 'Máquina', 'Principal'],
                               ['10.20.0.151', 'PORTATIL-NUEVO-01', 'Sí'],
                               ['10.20.0.153', 'PORTATIL-NUEVO-02', 'Sí'],      # su hoja no le pone IP: sin aviso
                               ['10.20.0.154', 'portatil-nuevo-02', 'Sí']],     # ya la marca la fila anterior
        })
        filas = self.filas(analisis)
        self.assertEqual([f.estado for f in filas], ['nueva'] * 3)
        self.assertEqual(filas[0].avisos, ['La IP principal de PORTATIL-NUEVO-01 pasa a ser 10.20.0.151 '
                                           '(la hoja de máquinas decía 10.20.0.150).'])
        self.assertEqual(filas[1].avisos, [])
        # con el nombre que le da su hoja
        self.assertEqual(filas[2].avisos, ['La IP principal de PORTATIL-NUEVO-02 ya la marca la fila 3: no se cambia.'])
        self.assertEqual(self.importa(importacion)['creadas'], 5)
        uno, dos = Maquina.objects.get(nombre='PORTATIL-NUEVO-01'), Maquina.objects.get(nombre='PORTATIL-NUEVO-02')
        self.assertEqual(str(uno.ip_principal.direccion.ip), '10.20.0.151')
        # la que puso su hoja sigue siendo suya, pero ya no es la principal
        self.assertEqual(DireccionIP.objects.get(direccion__host_es='10.20.0.150').maquina, uno)
        self.assertEqual(str(dos.ip_principal.direccion.ip), '10.20.0.153')
        self.assertEqual(DireccionIP.objects.get(direccion__host_es='10.20.0.154').maquina, dos)

    def test_la_misma_ip_principal_no_avisa(self):
        # la IP que pone la hoja de la máquina, repetida en la de IPs: es la misma fila dos veces (error, como hoy)
        _, analisis = self.comprueba({
            'Máquinas': [self.PORTATIL, ['PORTATIL-NUEVO-01', 'Portátil', '', '10.20.0.150']],
            'Direcciones IP': [['Dirección *', 'Máquina', 'Principal'], ['10.20.0.150', 'PORTATIL-NUEVO-01', 'Sí']],
        })
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertFalse(any('pasa a ser' in m for m in self.mensajes(fila)))
        self.assertTrue(any('Repetida en el fichero' in m for m in fila.errores))

    def test_una_maquina_que_ya_estaba_no_cambia(self):
        # en «Solo altas», la máquina que ya tiene principal la conserva (como hoy)
        importacion, analisis = self.comprueba({'Direcciones IP': [
            ['Dirección *', 'Máquina', 'Principal'], ['10.20.0.155', 'srv-web', 'Sí'],
            ['10.20.0.156', 'OFICINAPC042', 'Sí'], ['10.20.0.157', 'OFICINAPC042', 'Sí']]})
        filas = self.filas(analisis)
        self.assertEqual(filas[0].avisos, ['srv-web ya tiene IP principal (10.20.0.145): no se cambia.'])
        self.assertEqual(filas[2].avisos, ['La IP principal de OFICINAPC042 ya la marca la fila 3: no se cambia.'])
        self.importa(importacion)
        self.assertEqual(Maquina.objects.get(pk=self.d.vm.pk).ip_principal, self.d.ip_vm)
        self.assertEqual(str(Maquina.objects.get(pk=self.d.pc.pk).ip_principal.direccion.ip), '10.20.0.156')


class LaRegla(ConImportar):
    """Lo que deja la regla en cada fila, también en las que ya están (el motor de «Altas y cambios» lo usa)."""

    def test_objeto_completo_en_la_que_ya_esta(self):
        _, analisis = self.comprueba({'Direcciones IP': [
            ['Dirección *', 'Máquina', 'Descripción', 'Nombre DNS', 'Etiquetas'],
            ['10.20.0.145', 'OFICINAPC042', 'Otra descripción', 'srv-web.example.org', 'Informática']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.existente, fila.por), ('existe', self.d.ip_vm, 'la misma dirección'))
        objeto = fila.datos['objeto']
        self.assertIsInstance(objeto, DireccionIP)
        self.assertIsNone(objeto.pk)
        self.assertEqual((str(objeto.direccion.ip), objeto.maquina, objeto.descripcion, objeto.nombre_dns),
                         ('10.20.0.145', self.d.pc, 'Otra descripción', 'srv-web.example.org'))
        self.assertEqual(fila.datos['etiquetas'], [self.d.etiqueta])

    def test_principal_de_la_que_ya_esta(self):
        """En «Altas y cambios», Principal no cambia una IP que ya está (es de la máquina): si dice otra cosa, se
        avisa; lo demás de la fila, sí."""
        _, analisis = self.comprueba({'Direcciones IP': [['Dirección *', 'Principal'], ['10.20.0.145', 'Sí']]},
                                     cambios=True)
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.avisos, fila.errores), ('existe', [], []))      # ya es la de srv-web
        importacion, analisis = self.comprueba({'Direcciones IP': [
            ['Dirección *', 'Principal', 'Descripción'], ['10.20.0.171', 'Sí', 'El PC de la oficina']]}, cambios=True)
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'cambia')
        self.assertEqual(fila.avisos, ['Principal: el fichero dice «Sí» y no es la IP principal de su máquina; en una IP '
                                       'que ya está no se cambia (se cambia en la ficha de la máquina).'])
        self.assertEqual(self.importa(importacion)['cambiadas'], 1)
        self.assertEqual(DireccionIP.objects.get(pk=self.d.ip_pc.pk).descripcion, 'El PC de la oficina')
        self.assertIsNone(Maquina.objects.get(pk=self.d.pc.pk).ip_principal)

    def test_con_un_vrf_que_no_existe_no_es_la_de_la_tabla_global(self):
        self.usa_vrf()
        _, analisis = self.comprueba({'Direcciones IP': [['Dirección *', 'VRF'], ['10.20.0.145', 'Inventado']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.existente), ('error', None))
        self.assertIn('VRF: no existe el VRF «Inventado»', fila.errores)


class UltimaRespuesta(ConImportar):
    """La columna Última respuesta de la plantilla de IPs: se exporta y se importa, en la hora de aquí."""
    CABECERAS = ['Dirección *', 'Estado', 'Última respuesta', 'Descripción']

    def exportadas(self):
        """{dirección: fila} de la lista de IPs exportada en Excel, y su contenido."""
        r = self.abre(url_de(DireccionIP, 'exportar') + '?formato=xlsx')
        filas = list(load_workbook(io.BytesIO(r.content))['Direcciones IP'].iter_rows(values_only=True))
        return {fila[filas[0].index('Dirección *')]: dict(zip(filas[0], fila)) for fila in filas[1:]}, r.content

    def test_una_candidata_va_y_vuelve_con_su_ultima_respuesta(self):
        self.usa_vrf()          # los datos de prueba tienen una IP en un VRF (sin la columna, sería otra vez la global)
        importacion, analisis = self.comprueba({'Direcciones IP': [
            self.CABECERAS, ['10.20.0.88', 'Candidata a liberar', '15/09/2026 10:30', 'Impresora de la sala 2'],
            ['10.20.0.89', 'Candidata a liberar', '', 'Nunca ha respondido']]})
        self.assertEqual([(f.estado, f.errores) for f in self.filas(analisis)], [('nueva', [])] * 2)
        self.assertEqual(self.importa(importacion)['creadas'], 2)
        ip = DireccionIP.objects.get(direccion__host_es='10.20.0.88')
        # en la hora de aquí, como las demás fechas
        self.assertEqual((ip.estado, ip.ultima_respuesta), ('candidata', timezone.make_aware(datetime(2026, 9, 15, 10, 30))))
        self.assertEqual(f'{timezone.localtime(ip.ultima_respuesta):%d/%m/%Y %H:%M}', '15/09/2026 10:30')
        self.assertIsNone(DireccionIP.objects.get(direccion__host_es='10.20.0.89').ultima_respuesta)
        # se exporta igual y, vuelta a importar, no cambia nada (tampoco la de la que respondió con segundos: va al
        # minuto y dice lo que ya tiene)
        filas, contenido = self.exportadas()
        self.assertEqual((filas['10.20.0.88/23']['Estado'], filas['10.20.0.88/23']['Última respuesta']),
                         ('Candidata a liberar', '15/09/2026 10:30'))
        self.assertIsNone(filas['10.20.0.89/23']['Última respuesta'])
        importacion, analisis = self.comprueba(contenido=contenido, cambios=True)
        self.assertEqual({(f.estado, tuple(f.cambios), tuple(f.errores)) for f in self.filas(analisis)},
                         {('existe', (), ())})
        # en «Altas y cambios», la celda cambia la que ya está
        importacion, analisis = self.comprueba({'Direcciones IP': [
            ['Dirección *', 'Última respuesta'], ['10.20.0.88', '01/09/2026 08:15']]}, cambios=True)
        fila, = self.filas(analisis)
        self.assertEqual([str(c) for c in fila.cambios], ['Última respuesta: 15/09/2026 10:30 → 01/09/2026 08:15'])
        self.assertEqual(self.importa(importacion)['cambiadas'], 1)
        ip.refresh_from_db()
        self.assertEqual((ip.estado, ip.ultima_respuesta), ('candidata', timezone.make_aware(datetime(2026, 9, 1, 8, 15))))

    def test_lo_que_no_vale(self):
        _, analisis = self.comprueba({'Direcciones IP': [
            self.CABECERAS, ['10.20.0.90', 'Candidata a liberar', '01/01/2099 10:00', ''],
            ['10.20.0.91', 'Candidata a liberar', 'ayer', ''], ['10.20.0.92', 'Candidata a liberar', '15/09/2026', '']]})
        futuro, mala, solo_el_dia = self.filas(analisis)
        self.assertIn('Última respuesta: 01/01/2099 10:00 está en el futuro', futuro.errores)
        self.assertEqual(len(mala.errores), 1)
        self.assertTrue(mala.errores[0].startswith('Última respuesta: «ayer» no es una fecha con su hora'), mala.errores)
        # con solo el día, a las 00:00
        self.assertEqual((solo_el_dia.estado, solo_el_dia.datos['objeto'].ultima_respuesta),
                         ('nueva', timezone.make_aware(datetime(2026, 9, 15))))

    def test_la_hora_que_se_repite_va_y_vuelve_igual(self):
        """Al volver al horario de invierno, las 02:30 son dos veces: se exportan con su desfase y vuelven igual (sin
        él, la segunda volvería una hora antes). Las demás, sin desfase. En la revisión, el cambio de una a otra se ve
        (con su desfase a los dos lados)."""
        self.usa_vrf()          # los datos de prueba tienen una IP en un VRF (sin la columna, sería otra vez la global)
        madrid = ZoneInfo('Europe/Madrid')
        momentos = {'10.20.0.93': datetime(2026, 10, 25, 2, 30, tzinfo=madrid),            # la primera (+02:00)
                    '10.20.0.94': datetime(2026, 10, 25, 2, 30, fold=1, tzinfo=madrid),    # la segunda (+01:00)
                    '10.20.0.95': datetime(2026, 9, 15, 8, 30, tzinfo=UTC)}                # una cualquiera
        with self.settings(TIME_ZONE='Europe/Madrid'), timezone.override(madrid):
            for ip, momento in momentos.items():
                DireccionIP.objects.create(direccion=f'{ip}/23', estado='candidata', ultima_respuesta=momento)
            filas, contenido = self.exportadas()
            self.assertEqual([filas[f'{ip}/23']['Última respuesta'] for ip in momentos],
                             ['25/10/2026 02:30 +02:00', '25/10/2026 02:30 +01:00', '15/09/2026 10:30'])
            # vuelta a importar en «Altas y cambios», no cambia nada
            importacion, analisis = self.comprueba(contenido=contenido, cambios=True)
            self.assertEqual({(f.estado, tuple(f.cambios), tuple(f.errores)) for f in self.filas(analisis)},
                             {('existe', (), ())})
            # y en una IP nueva entra el mismo instante
            importacion, analisis = self.comprueba({'Direcciones IP': [
                self.CABECERAS, ['10.20.0.96', 'Candidata a liberar', '25/10/2026 02:30 +01:00', '']]})
            self.importa(importacion)
            # sin el desfase es la primera: en la segunda es un cambio, y la revisión lo dice
            importacion, analisis = self.comprueba({'Direcciones IP': [
                ['Dirección *', 'Última respuesta'], ['10.20.0.94', '25/10/2026 02:30']]}, cambios=True)
            fila, = self.filas(analisis)
            self.assertEqual((fila.estado, [str(c) for c in fila.cambios]),
                             ('cambia', ['Última respuesta: 25/10/2026 02:30 +01:00 → 25/10/2026 02:30 +02:00']))
        self.assertEqual(DireccionIP.objects.get(direccion__host_es='10.20.0.96').ultima_respuesta,
                         datetime(2026, 10, 25, 1, 30, tzinfo=UTC))

    def test_con_su_desfase_o_z(self):
        """ISO 8601 con desfase o con Z, también en minúscula (y el str() de Python, con espacio y fracción de segundo):
        el momento exacto. Con su desfase valen las mismas formas que sin él (dd-mm-aaaa, dd.mm.aaaa, dd/mm/aa). Sin
        desfase, en la hora de aquí; la hora que se salta al pasar al horario de verano no existe: un error."""
        madrid = ZoneInfo('Europe/Madrid')
        with self.settings(TIME_ZONE='Europe/Madrid'), timezone.override(madrid):
            _, analisis = self.comprueba({'Direcciones IP': [
                self.CABECERAS, ['10.20.0.100', 'Candidata a liberar', '2026-09-15T10:30:00+02:00', ''],
                ['10.20.0.101', 'Candidata a liberar', '2026-09-15T08:30:00Z', ''],
                ['10.20.0.102', 'Candidata a liberar', '2026-09-15 08:30:00+00:00', ''],
                ['10.20.0.103', 'Candidata a liberar', '15/09/2026 10:30 +02:00', ''],
                ['10.20.0.107', 'Candidata a liberar', '15/09/26 10:30 +02:00', ''],
                ['10.20.0.108', 'Candidata a liberar', '15-09-2026 10:30 +02:00', ''],
                ['10.20.0.109', 'Candidata a liberar', '15.09.2026 10:30 +02:00', ''],
                ['10.20.0.110', 'Candidata a liberar', '2026-09-15T08:30:00z', ''],
                ['10.20.0.111', 'Candidata a liberar', '15/09/2026 08:30 z', ''],
                ['10.20.0.104', 'Candidata a liberar', '2026-09-15 10:30:00.123456', ''],
                ['10.20.0.105', 'Candidata a liberar', '29/03/2026 02:30', ''],
                ['10.20.0.106', 'Candidata a liberar', '2099-01-01T10:00:00Z', '']]})
            *buenas, fraccion, no_existe, futuro = self.filas(analisis)
            self.assertEqual({(f.estado, f.datos['objeto'].ultima_respuesta) for f in buenas},
                             {('nueva', datetime(2026, 9, 15, 8, 30, tzinfo=UTC))})
            self.assertEqual(fraccion.datos['objeto'].ultima_respuesta,
                             datetime(2026, 9, 15, 8, 30, 0, 123456, tzinfo=UTC))
            self.assertEqual(no_existe.errores, ['Última respuesta: 29/03/2026 02:30 no existe en la hora de aquí: es '
                                                 'la hora que se salta al pasar al horario de verano'])
            self.assertIn('Última respuesta: 01/01/2099 11:00 está en el futuro', futuro.errores)

    def test_la_ayuda_de_la_plantilla(self):
        ips = next(p for p in todas() if p.clave == 'direcciones-ip')
        columna = next(c for c in ips.columnas if c.campo == 'ultima_respuesta')
        self.assertEqual((columna.titulo, columna.formato), ('Última respuesta', 'Fecha y hora (dd/mm/aaaa hh:mm)'))
        self.assertIn('Candidata a liberar', columna.ayuda)
        self.assertIn('2026-09-15T08:30:00Z', columna.ayuda)                       # también con su desfase o Z
        self.assertIn('última respuesta', ips.descripcion)


class CandidataImportadaYElEscaner(TestCase):
    """Una IP «Candidata a liberar» que llega importada con su Última respuesta: el escáner no la cambia de estado por
    eso (mientras no responda, sigue siendo candidata); una Asignada que llega con la suya, igual de vieja, pasa a
    candidata en una pasada buena con el escáner viendo el segmento desde entonces (la cuenta de los días empieza en
    su última respuesta: motor.Pasada._callada)."""

    def test_el_escaner_no_la_cambia_por_llegar_importada(self):
        ahora = timezone.now()
        hace = f'{timezone.localtime(ahora - timedelta(days=60)):%d/%m/%Y %H:%M}'
        with tempfile.TemporaryDirectory() as carpeta:
            fichero = Path(carpeta) / 'inventario.xlsx'
            fichero.write_bytes(excel_con({
                'Segmentos': [['Red *', 'Escanear'], ['10.20.0.0/23', 'Sí']],
                'Direcciones IP': [['Dirección *', 'Estado', 'Última respuesta', 'Descripción'],
                                   ['10.20.0.150', 'Candidata a liberar', hace, 'Impresora retirada'],
                                   ['10.20.0.151', 'Asignada', hace, 'PC de la sala']]}))
            call_command('importa_global', str(fichero), stdout=io.StringIO(), stderr=io.StringIO())
        candidata = DireccionIP.objects.get(direccion__host_es='10.20.0.150')
        importada = candidata.ultima_respuesta
        self.assertEqual((candidata.estado, f'{timezone.localtime(importada):%d/%m/%Y %H:%M}'), ('candidata', hace))
        # el escáner ve el segmento desde hace 60 días y en esta pasada no responde ninguna de las dos
        EstadoSegmento.objects.create(segmento=Segmento.objects.get(), metodo='arp',
                                      ultimo_ok=ahora - timedelta(minutes=5), cobertura_desde=ahora - timedelta(days=60))
        servidor()
        antes = eventos_de(candidata).count()
        pasada(arp={'10.20.0.0/23': [('10.20.0.20', '020000000020', '')]})
        candidata.refresh_from_db()
        self.assertEqual((candidata.estado, candidata.ultima_respuesta), ('candidata', importada))
        self.assertEqual(eventos_de(candidata).count(), antes)          # ni un cambio suyo en el historial
        self.assertEqual(DireccionIP.objects.get(direccion__host_es='10.20.0.151').estado, 'candidata')
