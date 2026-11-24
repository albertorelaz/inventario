"""
Pruebas de la IP principal: vive en la máquina y se vacía al mover la IP a otra máquina (o dejarla sin
máquina) por cualquier camino: el formulario de la IP, el modelo (la importación y los scripts guardan así) y el
escáner, que enlaza a su máquina una IP en Revisar por su MAC.
"""
from django.db import connection
from django.test.utils import CaptureQueriesContext

from escaner.tests import pasada
from maquinas.models import MAC, Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb, inet, red

from .models import DireccionIP, Segmento


def principal_de(maquina):
    return Maquina.objects.get(pk=maquina.pk).ip_principal_id


class EnElModelo(PruebaWeb):
    """La VM srv-web de los datos de ejemplo tiene de principal su IP 10.20.0.145."""

    def setUp(self):
        super().setUp()
        self.ip = DireccionIP.objects.get(pk=self.d.ip_vm.pk)      # como la lee cualquier camino: de la base

    def test_mover_la_ip_a_otra_maquina(self):
        self.ip.maquina = self.d.pc
        self.ip.save()
        self.assertIsNone(principal_de(self.d.vm))
        self.assertIsNone(principal_de(self.d.pc))           # la nueva no la gana: eso lo dice quien la mueve

    def test_dejarla_sin_maquina(self):
        self.ip.maquina = None
        self.ip.save(update_fields=['maquina', 'modificado'])
        self.assertIsNone(principal_de(self.d.vm))

    def test_sin_moverla_no_cambia_ni_consulta_de_mas(self):
        self.ip.descripcion = 'Web'
        with CaptureQueriesContext(connection) as consultas:
            self.ip.save()
        self.assertEqual(principal_de(self.d.vm), self.ip.pk)
        self.assertFalse([q for q in consultas.captured_queries if 'maquinas_maquina' in q['sql']])

    def test_guardar_otros_campos_no_la_quita(self):
        # la máquina cambia en memoria, pero solo se guardan otros campos: en la base no se mueve
        self.ip.maquina = self.d.pc
        self.ip.save(update_fields=['descripcion'])
        self.assertEqual(principal_de(self.d.vm), self.ip.pk)
        # cuando de verdad se guarda la máquina, sí
        self.ip.save()
        self.assertIsNone(principal_de(self.d.vm))

    def test_una_ip_que_no_se_ha_leido_de_la_base(self):
        # sin saber qué máquina tenía guardada, se comprueba igual
        copia = DireccionIP(pk=self.ip.pk, direccion=self.ip.direccion, maquina=self.d.pc)
        copia.save(update_fields=['maquina', 'modificado'])
        self.assertIsNone(principal_de(self.d.vm))

    def test_queda_en_el_historial_de_la_maquina(self):
        from nucleo.historial import modelo_eventos
        antes = modelo_eventos(Maquina).objects.filter(pgh_obj_id=self.d.vm.pk).count()
        self.ip.maquina = self.d.pc
        self.ip.save()
        ultimo = modelo_eventos(Maquina).objects.filter(pgh_obj_id=self.d.vm.pk).order_by('-pgh_id')
        self.assertEqual(ultimo.count(), antes + 1)
        self.assertIsNone(ultimo.first().ip_principal_id)


class EnElFormulario(PruebaWeb):
    def datos(self, **cambios):
        return {'direccion': '10.20.0.145/23', 'estado': 'asignada', 'maquina': self.d.vm.pk, **cambios}

    def test_mover_la_ip_con_el_formulario(self):
        r = self.client.post(url_de(DireccionIP, 'editar', self.d.ip_vm.pk), self.datos(maquina=self.d.pc.pk))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(DireccionIP.objects.get(pk=self.d.ip_vm.pk).maquina, self.d.pc)
        self.assertIsNone(principal_de(self.d.vm))
        self.assertIsNone(principal_de(self.d.pc))

    def test_mover_la_ip_y_hacerla_principal_de_la_nueva(self):
        self.client.post(url_de(DireccionIP, 'editar', self.d.ip_vm.pk), self.datos(maquina=self.d.pc.pk, principal='on'))
        self.assertIsNone(principal_de(self.d.vm))
        self.assertEqual(principal_de(self.d.pc), self.d.ip_vm.pk)

    def test_quitar_la_casilla_y_marcarla(self):
        self.client.post(url_de(DireccionIP, 'editar', self.d.ip_vm.pk), self.datos())
        self.assertIsNone(principal_de(self.d.vm))
        self.client.post(url_de(DireccionIP, 'editar', self.d.ip_vm.pk), self.datos(principal='on'))
        self.assertEqual(principal_de(self.d.vm), self.d.ip_vm.pk)


class EnElEscaner(PruebaWeb):
    """Una IP en Revisar sin máquina que una máquina tenía de principal (un dato que quedó mal, de un script o de la
    base de datos a mano): al enlazarla el escáner a la dueña de su MAC, la otra la pierde."""

    def test_enlazar_por_la_mac_la_quita_de_la_otra(self):
        Segmento.objects.filter(pk=self.d.segmento.pk).update(escanear=True)
        # la IP de la VM se queda sin máquina sin pasar por save() (el dato que quedó mal)
        DireccionIP.objects.filter(pk=self.d.ip_vm.pk).update(maquina=None, estado='revisar')
        nas = Maquina.objects.create(nombre='nas-01')
        MAC.objects.create(direccion='02:00:00:00:a1:01', maquina=nas)
        pasada(arp={str(red('10.20.0.0/23')): [('10.20.0.145', '02000000A101', '')]})
        ip = DireccionIP.objects.get(pk=self.d.ip_vm.pk)
        self.assertEqual((ip.estado, ip.maquina), ('asignada', nas))
        self.assertIsNone(principal_de(self.d.vm))
        self.assertEqual(str(ip.direccion), str(inet('10.20.0.145/23')))
