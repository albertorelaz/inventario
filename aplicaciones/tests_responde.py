"""
Pruebas del «¿Responde?» de un despliegue: Sí si el escáner ve ese puerto abierto (TCP)
en alguna IP de la máquina; No si ya ha visto algo en ella, el puerto es de los que busca y no está abierto (o se
cerró); Sin datos en lo demás. Su columna y su filtro en la lista, el aviso «srv-web:443 no responde» de la ficha de la
aplicación (solo con No), la tarjeta de aplicaciones de la máquina y la exportación (SOLO_EXPORTACION), todo sin
consultas que crezcan con las filas. Todo inventado.
"""
import ipaddress

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from maquinas.models import Maquina
from nucleo.models import Ajustes
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from red.models import DireccionIP, PuertoAbierto

from .models import Aplicacion, Despliegue, Responde, en_los_puertos


def ip(texto):
    return ipaddress.ip_interface(texto)


class ConPuertos(PruebaWeb):
    """El despliegue de ejemplo: WIKI en srv-web (10.20.0.145), puerto 443."""

    def abierto(self, puerto, direccion=None, **campos):
        return PuertoAbierto.objects.create(ip=direccion or self.d.ip_vm, puerto=puerto, **campos)

    def responde(self, despliegue=None):
        return Despliegue.objects.con_responde().get(pk=(despliegue or self.d.despliegue).pk).responde

    def desplegada(self, maquina, puerto, funcion='Backend'):
        return Despliegue.objects.create(aplicacion=self.d.portal, maquina=maquina, funcion=funcion, puerto=puerto)


class Calculo(ConPuertos):
    def test_si_con_el_puerto_abierto(self):
        p = self.abierto(443)                                   # Nuevo: el escáner lo acaba de ver
        self.assertEqual(self.responde(), Responde.SI)
        p.estado = 'confirmado'
        p.save()
        self.assertEqual(self.responde(), Responde.SI)

    def test_si_en_cualquier_ip_de_la_maquina(self):
        otra = DireccionIP.objects.create(direccion=ip('10.20.0.146/23'), maquina=self.d.vm)
        self.abierto(443, otra)
        self.assertEqual(self.responde(), Responde.SI)

    def test_no_si_ya_ha_visto_algo_y_ese_puerto_no(self):
        self.abierto(22)
        self.assertEqual(self.responde(), Responde.NO)

    def test_no_si_se_cerro(self):
        self.abierto(443, estado='cerrado')
        self.assertEqual(self.responde(), Responde.NO)

    def test_sin_datos_sin_puerto(self):
        self.abierto(22)
        sin_puerto = self.desplegada(self.d.vm, None)
        self.assertEqual(self.responde(sin_puerto), Responde.SIN_DATOS)

    def test_sin_datos_sin_ips(self):
        sin_ips = Maquina.objects.create(nombre='srv-sin-ip', tipo='virtual', categoria=self.d.categorias['Servidor'])
        self.abierto(22)                                        # en otra máquina: no cuenta
        self.abierto(443)
        self.assertEqual(self.responde(self.desplegada(sin_ips, 443)), Responde.SIN_DATOS)

    def test_sin_datos_si_nunca_ha_visto_nada(self):
        self.abierto(22, self.d.ip_pc)                          # lo que ve en otra máquina no cuenta
        self.assertEqual(self.responde(), Responde.SIN_DATOS)

    def test_sin_datos_con_un_puerto_que_no_busca(self):
        self.abierto(22)
        self.assertEqual(self.responde(self.desplegada(self.d.vm, 9392)), Responde.SIN_DATOS)   # no es de los comunes
        Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(puertos_escaner='22, 80')
        self.assertEqual(self.responde(), Responde.SIN_DATOS)                                    # 443 ya no lo busca
        self.assertEqual(self.responde(self.desplegada(self.d.vm, 80, 'Frontal')), Responde.NO)
        # el que se ve abierto responde aunque ya no lo busque
        self.abierto(443)
        self.assertEqual(self.responde(), Responde.SI)

    def test_solo_tcp(self):
        self.abierto(443, protocolo='udp')
        self.assertEqual(self.responde(), Responde.SIN_DATOS)   # lo de UDP no cuenta ni como visto
        self.abierto(22)
        self.assertEqual(self.responde(), Responde.NO)

    def test_si_los_puertos_de_ajustes_no_se_entienden(self):
        Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(puertos_escaner='todos')
        self.abierto(22)
        self.assertEqual(self.responde(), Responde.SIN_DATOS)
        self.abierto(443)
        self.assertEqual(self.responde(), Responde.SI)

    def test_sin_con_responde_se_calcula(self):
        self.abierto(22)
        Ajustes.actuales()
        d = Despliegue.objects.get(pk=self.d.despliegue.pk)
        with self.assertNumQueries(2):                          # los Ajustes y el despliegue, una vez
            self.assertEqual((d.valor_responde(), d.responde_texto, d.no_responde()), ('no', 'No', True))

    def test_los_puertos_seguidos_van_en_un_rango(self):
        self.assertIsNone(en_los_puertos('puerto', []))
        q = en_los_puertos('puerto', [1, 2, 3, 4, 7, 9, 10, 443])
        self.assertEqual(sorted(map(str, q.children)), ["('puerto__in', [7, 9, 10, 443])",
                                                         "('puerto__range', (1, 4))"])
        for p in (5, 7, 443, 8443):
            self.desplegada(self.d.vm, p, f'F{p}')
        self.assertEqual(sorted(Despliegue.objects.filter(q).values_list('puerto', flat=True)), [7, 443, 443])


class Avisos(ConPuertos):
    def test_la_ficha_de_la_aplicacion_avisa_solo_con_no(self):
        url = self.d.wiki.get_absolute_url()
        texto = self.abre(url).content.decode()
        self.assertNotIn('no responde', texto)                  # Sin datos: ni aviso ni etiqueta de No
        self.assertIn('sin datos', texto)
        self.abierto(22)
        r = self.abre(url)
        self.assertEqual([str(d.maquina) for d in r.context['no_responden']], ['srv-web'])
        self.assertContains(r, 'srv-web:443 no responde', count=1)
        self.assertContains(r, 'bg-red-lt" title="El escáner busca el puerto 443')
        self.abierto(443)
        r = self.abre(url)
        self.assertEqual(r.context['no_responden'], [])
        self.assertNotContains(r, 'no responde')
        self.assertContains(r, '>responde</span>')

    def test_sin_puerto_no_dice_nada(self):
        self.abierto(22)
        Despliegue.objects.filter(pk=self.d.despliegue.pk).update(puerto=None)
        r = self.abre(self.d.wiki.get_absolute_url())
        self.assertEqual(r.context['no_responden'], [])
        self.assertNotContains(r, 'sin datos')

    def test_la_tarjeta_de_aplicaciones_de_la_maquina(self):
        self.abierto(22)
        r = self.abre(self.d.vm.get_absolute_url())
        self.assertEqual([d.valor_responde() for d in r.context['despliegues']], ['no'])
        self.assertContains(r, '>no responde</span>')

    def test_la_lista_con_su_columna_y_su_filtro(self):
        self.abierto(22)
        self.abierto(8080)
        self.desplegada(self.d.vm, 8080, 'Frontal')
        self.desplegada(self.d.pc, 3389, 'Escritorio')
        lista = reverse('aplicaciones:despliegue_lista')
        r = self.abre(lista)
        self.assertIn('¿Responde?', [c.header for c in r.context['table'].columns])
        self.assertEqual(sorted((d.puerto, d.responde) for d in r.context['table'].data),
                         [(443, 'no'), (3389, 'sin_datos'), (8080, 'si')])
        for valor, puertos in (('si', [8080]), ('no', [443]), ('sin_datos', [3389]), ('', [443, 3389, 8080])):
            with self.subTest(valor):
                r = self.abre(f'{lista}?responde={valor}')
                self.assertEqual(sorted(d.puerto for d in r.context['table'].data), puertos)
        r = self.abre(f'{lista}?sort=responde')
        self.assertEqual([d.responde for d in r.context['table'].data], ['no', 'si', 'sin_datos'])
        # la exportación de lo filtrado (su consulta no lleva la columna: el filtro la calcula)
        csv = self.abre(reverse('aplicaciones:despliegue_exportar') + '?formato=csv&responde=no').content.decode('utf-8-sig')
        self.assertEqual(len(csv.splitlines()), 2)
        self.assertIn('WIKI;srv-web', csv)

    def test_se_exporta_y_no_se_importa(self):
        self.assertEqual(Despliegue.SOLO_EXPORTACION, [('¿Responde?', 'responde_texto')])
        self.abierto(22)
        self.desplegada(self.d.pc, 3389, 'Escritorio')
        Ajustes.actuales()
        with CaptureQueriesContext(connection) as consultas:
            textos = sorted((d.puerto, d.responde_texto)
                            for d in Despliegue.para_exportar(Despliegue.objects.select_related('maquina')))
        self.assertEqual(textos, [(443, 'No'), (3389, 'Sin datos')])
        self.assertEqual(len(consultas), 2)                     # los Ajustes y los despliegues, con todo


class Consultas(ConsultasFijas):
    """Ni la lista, ni su filtro, ni las fichas consultan nada por cada despliegue para saber si responde."""

    def crea(self, desde, cuantas, aplicacion=None, maquina=None):
        """Despliegues en servidores con su IP y lo que ha visto el escáner en ellas (unos sí, otros no): de
        `aplicacion` (o de una cada uno) o todos en `maquina`."""
        d = self.d
        for i in range(desde, desde + cuantas):
            app = aplicacion or Aplicacion.objects.create(nombre=f'APP-R{i}')
            m = maquina or Maquina.objects.create(nombre=f'srv-r{i}', tipo='virtual', categoria=d.categorias['Servidor'])
            direccion = DireccionIP.objects.create(direccion=ip(f'10.20.1.{20 + i}/23'), maquina=m)
            PuertoAbierto.objects.create(ip=direccion, puerto=22)
            if i % 2:
                PuertoAbierto.objects.create(ip=direccion, puerto=8000 + i)
            Despliegue.objects.create(aplicacion=app, maquina=m, funcion='Backend', puerto=8000 + i)

    def test_lista_y_filtro(self):
        lista = reverse('aplicaciones:despliegue_lista')
        self.no_crecen([lista, f'{lista}?responde=no', f'{lista}?sort=responde',
                        reverse('aplicaciones:despliegue_exportar') + '?formato=csv&responde=si'], self.crea)

    def test_ficha_de_una_aplicacion_en_muchas_maquinas(self):
        wiki = self.d.wiki
        self.no_crecen([wiki.get_absolute_url()], lambda desde, cuantas: self.crea(desde, cuantas, aplicacion=wiki))

    def test_ficha_de_una_maquina_con_muchas_aplicaciones(self):
        vm = self.d.vm
        self.no_crecen([vm.get_absolute_url()], lambda desde, cuantas: self.crea(desde, cuantas, maquina=vm))
