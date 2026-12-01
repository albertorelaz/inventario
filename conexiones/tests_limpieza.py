"""
Pruebas de la limpieza de conexiones (limpiezas.py): a los 30 días sin verlos se borran los puertos que lee el SNMP y
los enlaces de LLDP/CDP; los apuntados a mano o por plantilla, nunca. Un puerto se borra como a mano: su
enlace se queda sin él (y se une con otro igual) y sus MACs vistas, sin puerto.
"""
import io
from datetime import timedelta

from django.core.management import call_command
from django.utils import timezone

from nucleo import registros
from nucleo.historial import eventos

from . import limpiezas, tests_enlaces
from .models import Enlace, MacVista, PuertoRed


class Limpieza(tests_enlaces.ConRed):
    def setUp(self):
        super().setUp()
        self.ahora = timezone.now()
        self.hace = lambda dias: self.ahora - timedelta(days=dias)

    def test_las_de_la_limpieza_diaria(self):
        self.assertEqual(limpiezas.LIMPIEZAS, [limpiezas.enlaces_que_ya_no_se_ven, limpiezas.puertos_que_ya_no_se_ven,
                                               limpiezas.macs_vistas_que_ya_no_se_ven])
        for f in limpiezas.LIMPIEZAS:
            self.assertTrue(f.__doc__.strip().splitlines()[0])
        # nucleo las encuentra solas (nucleo/registros.py) y limpieza_diaria las hace, con las demás
        de_conexiones = [r for r in registros.limpiezas() if r.app == 'Conexiones']
        self.assertEqual([r.funcion for r in de_conexiones], limpiezas.LIMPIEZAS)
        self.assertEqual(de_conexiones[0].titulo, 'Enlaces de LLDP/CDP que no se ven desde hace más de 30 días.')
        PuertoRed.objects.filter(pk=self.core_48.pk).update(visto_por_ultima_vez=self.hace(31))
        salida = io.StringIO()
        call_command('limpieza_diaria', stdout=salida)
        self.assertIn('Puertos de red que el SNMP no ve desde hace más de 30 días', salida.getvalue())
        self.assertFalse(PuertoRed.objects.filter(pk=self.core_48.pk).exists())

    def test_puertos_que_el_snmp_ya_no_ve(self):
        PuertoRed.objects.filter(pk=self.core_48.pk).update(visto_por_ultima_vez=self.hace(31))
        PuertoRed.objects.filter(pk=self.core_47.pk).update(visto_por_ultima_vez=self.hace(29))
        PuertoRed.objects.filter(pk=self.planta_48.pk).update(visto_por_ultima_vez=self.hace(45))
        # el resto, a mano o por plantilla (sin «visto por última vez»): nunca
        self.assertEqual(limpiezas.puertos_que_ya_no_se_ven(self.ahora), 2)
        self.assertFalse(PuertoRed.objects.filter(pk__in=[self.core_48.pk, self.planta_48.pk]).exists())
        self.assertTrue(PuertoRed.objects.filter(pk=self.core_47.pk).exists())
        self.assertEqual(PuertoRed.objects.filter(visto_por_ultima_vez=None).count(), 5)     # 4 de aquí y el de esxi01
        baja = eventos(self.core_48)[0]
        self.assertEqual((baja['accion'], baja['quien'], baja['motivo']),
                         ('Baja', 'Limpieza diaria', 'El SNMP no lo ve desde hace más de 30 días'))
        self.assertEqual(limpiezas.puertos_que_ya_no_se_ven(self.ahora), 0)

    def test_y_sin_perder_su_enlace_ni_sus_macs_vistas(self):
        """El enlace se queda sin el puerto y, si así queda igual que otro, se unen; las MACs vistas, sin puerto."""
        cable = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta, medio='fibra')
        igual = Enlace.objects.create(equipo_a=self.planta, equipo_b=self.core, comentarios='Por la bandeja 2')
        vista = MacVista.objects.create(switch=self.core, puerto=self.core_48, mac='02:00:00:00:12:01', vlan=10)
        PuertoRed.objects.filter(pk=self.core_48.pk).update(visto_por_ultima_vez=self.hace(31))
        self.assertEqual(limpiezas.puertos_que_ya_no_se_ven(self.ahora), 1)
        queda, = Enlace.objects.filter(pk__in=[cable.pk, igual.pk])
        self.assertEqual((queda.pk, queda.puerto_a, queda.medio), (cable.pk, None, 'fibra'))
        self.assertIn('Por la bandeja 2', queda.comentarios)
        vista.refresh_from_db()
        self.assertIsNone(vista.puerto)

    def test_enlaces_de_lldp_que_ya_no_se_ven(self):
        viejo = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                      puerto_b=self.planta_48, origen='lldp', ultima_vez=self.hace(31))
        reciente = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_47, equipo_b=self.planta,
                                         puerto_b=self.planta_12, origen='lldp', ultima_vez=self.hace(29))
        # los de a mano o de plantilla, nunca (aunque tengan una fecha vieja, por ejemplo al unirse con uno de LLDP/CDP)
        a_mano = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_10, equipo_b=self.telefono,
                                       ultima_vez=self.hace(90))
        plantilla = Enlace.objects.create(equipo_a=self.planta, puerto_a=self.planta_5, equipo_b=self.telefono,
                                          origen='plantilla', ultima_vez=self.hace(90))
        sin_fecha = Enlace.objects.create(equipo_a=self.d.esxi, equipo_b=self.core, origen='lldp')
        self.assertEqual(limpiezas.enlaces_que_ya_no_se_ven(self.ahora), 1)
        self.assertEqual(set(Enlace.objects.values_list('pk', flat=True)),
                         {reciente.pk, a_mano.pk, plantilla.pk, sin_fecha.pk})
        self.assertEqual(PuertoRed.objects.filter(pk__in=[self.core_48.pk, self.planta_48.pk]).count(), 2)
        self.assertEqual(eventos(viejo)[0]['quien'], 'Limpieza diaria')

    def test_primero_los_enlaces(self):
        """Un enlace de LLDP/CDP que ya no se ve, con sus puertos tampoco, se borra: no se une con el de a mano que queda
        igual al quitarle los puertos (se quedaría con su origen y ya no se borraría nunca)."""
        lldp = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                     puerto_b=self.planta_48, origen='lldp', ultima_vez=self.hace(31))
        a_mano = Enlace.objects.create(equipo_a=self.core, equipo_b=self.planta, comentarios='Apuntado a mano')
        PuertoRed.objects.filter(pk__in=[self.core_48.pk, self.planta_48.pk]).update(visto_por_ultima_vez=self.hace(31))
        borrados = [f(self.ahora) for f in limpiezas.LIMPIEZAS]
        self.assertEqual(borrados, [1, 2, 0])
        self.assertFalse(Enlace.objects.filter(pk=lldp.pk).exists())
        a_mano.refresh_from_db()
        self.assertEqual(a_mano.comentarios, 'Apuntado a mano')
