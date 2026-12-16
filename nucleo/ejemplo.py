"""
Datos de ejemplo para probar el inventario recién instalado (manage.py datos_de_ejemplo): una organización
inventada con dos sedes, sus segmentos, un clúster de Proxmox con sus servidores virtuales, NAS, puestos de trabajo,
switches, impresoras, personas, aplicaciones, licencias, certificados y periféricos, y algo de lo que encuentra el
escáner. Todo es inventado: los nombres, las MACs (de las que no son de ningún fabricante, 02:...) y los dominios
(example.org). Siempre sale lo mismo (azar con semilla fija).
"""
import ipaddress
import random
from datetime import timedelta

import pghistory
from django.utils import timezone

import perifericos.ejemplo

NOMBRES = ['Lucía', 'Hugo', 'Martina', 'Mateo', 'Sofía', 'Leo', 'Julia', 'Daniel', 'Paula', 'Álvaro', 'Valeria',
           'Pablo', 'Emma', 'Manuel', 'Carla', 'Adrián', 'Noa', 'Íñigo', 'Alba', 'Mario', 'Irene', 'Jorge']
APELLIDOS = ['Ejemplo', 'Prueba', 'Demo', 'Muestra', 'Modelo', 'Ensayo', 'Patrón', 'Maqueta', 'Boceto', 'Borrador']
GRUPOS = ['Informática', 'Administración', 'Secretaría', 'Atención al público']

# lo que se carga: si ya hay algo de esto, no se carga nada (no se mezclan personas o máquinas inventadas con las de
# verdad, ni choca un nombre que ya existe). Los fabricantes y los roles se reutilizan (get_or_create).
MODELOS = ('ubicaciones.Sede', 'ubicaciones.Ubicacion', 'nucleo.Etiqueta', 'red.Segmento', 'red.Rango',
           'red.DireccionIP', 'personas.GrupoContactos', 'personas.Contacto', 'maquinas.Modelo', 'maquinas.Cluster',
           'maquinas.Maquina', 'maquinas.MAC', 'perifericos.Periferico', 'aplicaciones.Aplicacion',
           'licencias.Licencia', 'certificados.Certificado')
# las categorías que usa, de las que trae la instalación (se pueden cambiar de nombre)
CATEGORIAS = ('Hipervisor', 'Servidor', 'Switch', 'Firewall', 'Punto de acceso wifi', 'WAF', 'Impresora', 'Portátil',
              'Sobremesa', 'NAS')


def por_que_no():
    """Por qué no se pueden cargar en esta base ('' si se puede)."""
    from django.apps import apps
    from maquinas.models import CategoriaMaquina
    con_datos = [str(apps.get_model(m)._meta.verbose_name_plural) for m in MODELOS
                 if apps.get_model(m).objects.exists()]
    if con_datos:
        return (f'La base ya tiene datos ({", ".join(con_datos)}): los de ejemplo solo se cargan en una instalación '
                'vacía.')
    faltan = [c for c in CATEGORIAS if not CategoriaMaquina.objects.filter(nombre=c).exists()]
    if faltan:
        return (f'Faltan categorías de máquina de las que trae la instalación: {", ".join(faltan)} (¿les has '
                'cambiado el nombre?). Los datos de ejemplo las usan.')
    return ''


def _red(texto):
    return ipaddress.ip_network(texto)


def _inet(ip, red):
    return ipaddress.ip_interface(f'{ip}/{_red(red).prefixlen}')


class Ejemplo:
    def __init__(self, salida=print):
        self.azar = random.Random(2026)
        self.salida = salida
        self.ahora = timezone.now()
        self.hoy = timezone.localdate()
        self._mac = 0

    def mac(self):
        self._mac += 1
        return '02:00:5e:{:02x}:{:02x}:{:02x}'.format(*self._mac.to_bytes(3, 'big'))

    def crea(self):
        with pghistory.context(usuario='Datos de ejemplo', motivo='Datos de ejemplo'):
            self.ubicaciones()
            self.red()
            self.personas()
            self.maquinas()
            perifericos.ejemplo.crea(self)
            from conexiones import ejemplo as conexiones    # e-diag: los puertos y enlaces (el diagrama)
            conexiones.crea(self)
            self.aplicaciones()
            self.licencias_y_certificados()
            self.escaner()
            from prestamos import ejemplo as prestamos      # c-pre: préstamos y líneas móviles
            prestamos.crea(self)
            from descubrimiento import ejemplo as descubrimiento     # red-auto: la cola de equipos descubiertos
            descubrimiento.crea(self)

    # ------------------------------------------------------------------ sedes
    def ubicaciones(self):
        from nucleo.models import Ajustes, Etiqueta
        from ubicaciones.models import Sede, Ubicacion
        ajustes = Ajustes.actuales()
        if not ajustes.nombre:
            ajustes.nombre = 'Organización de Ejemplo'
            ajustes.save()
        self.central = Sede.objects.create(nombre='Sede central', direccion='Calle del Ejemplo 1, 00000 Ciudad')
        self.norte = Sede.objects.create(nombre='Oficina norte', direccion='Avenida de la Prueba 22, 00000 Ciudad')
        self.cpd = Ubicacion.objects.create(sede=self.central, nombre='CPD')
        self.rack = Ubicacion.objects.create(sede=self.central, nombre='Rack 1', padre=self.cpd)
        self.rack_2 = Ubicacion.objects.create(sede=self.central, nombre='Rack 2', padre=self.cpd)
        self.plantas = [Ubicacion.objects.create(sede=self.central, nombre=f'Planta {n}') for n in (1, 2)]
        self.oficina_norte = Ubicacion.objects.create(sede=self.norte, nombre='Planta baja')
        # el almacén no sale en el mapa de la red (lo que hay en él no está conectado)
        self.almacen = Ubicacion.objects.create(sede=self.central, nombre='Almacén', en_mapa=False)
        self.critico = Etiqueta.objects.create(nombre='Crítico', color='d63939')
        self.salida('Sedes y ubicaciones')

    # ------------------------------------------------------------------ red
    def red(self):
        from red.models import Rango, Segmento
        Segmento.objects.create(red=_red('10.10.0.0/16'), descripcion='Toda la sede central', sede=self.central,
                                en_menu=False)
        def escaneado(red, descripcion, vlan, sede, enlace):
            # los que recorre el escáner (los de escaner() dicen que ya ha pasado por ellos)
            return Segmento.objects.create(red=_red(red), descripcion=descripcion, vlan=vlan, sede=sede,
                                           escanear=True, puerta_enlace=_inet(enlace, red))
        self.servidores = escaneado('10.10.10.0/24', 'Servidores', 10, self.central, '10.10.10.1')
        self.puestos = escaneado('10.10.20.0/23', 'Puestos de trabajo', 20, self.central, '10.10.20.1')
        self.dispositivos = escaneado('10.10.30.0/24', 'Impresoras y dispositivos', 30, self.central, '10.10.30.1')
        self.gestion = escaneado('10.10.99.0/24', 'Gestión de la red', 99, self.central, '10.10.99.1')
        self.red_norte = escaneado('10.20.0.0/24', 'Oficina norte', 20, self.norte, '10.20.0.1')
        # la de invitados no (sus IPs no son de nadie del inventario): así se ve uno «Sin escanear»
        Segmento.objects.create(red=_red('172.16.50.0/24'), descripcion='Invitados (wifi)', vlan=50, sede=self.central)
        Rango.objects.create(inicio=_inet('10.10.21.100', '10.10.20.0/23'), fin=_inet('10.10.21.250', '10.10.20.0/23'),
                             uso='dhcp', descripcion='DHCP de los puestos')
        Rango.objects.create(inicio=_inet('10.20.0.100', '10.20.0.0/24'), fin=_inet('10.20.0.200', '10.20.0.0/24'),
                             uso='dhcp', descripcion='DHCP de la oficina norte')
        Rango.objects.create(inicio=_inet('10.10.10.200', '10.10.10.0/24'), fin=_inet('10.10.10.220', '10.10.10.0/24'),
                             uso='reservado', descripcion='Para el próximo clúster')
        self.siguiente = {s.pk: 10 for s in (self.servidores, self.puestos, self.dispositivos, self.gestion,
                                             self.red_norte)}
        self.salida('Segmentos y rangos')

    def ip(self, maquina, segmento, estado='asignada', principal=True, visto=True):
        from maquinas.models import MAC
        from red.models import DireccionIP
        red = segmento.red
        direccion = red.network_address + self.siguiente[segmento.pk]
        self.siguiente[segmento.pk] += 1
        mac = maquina.macs.first() or MAC.objects.create(direccion=self.mac(), maquina=maquina)
        ip = DireccionIP.objects.create(
            direccion=_inet(direccion, red), maquina=maquina, estado=estado, nombre_dns=maquina.nombre.lower(),
            mac_vista=str(mac.direccion) if visto else None, visto_por='arp' if visto else '',
            ultima_respuesta=self.ahora - timedelta(minutes=self.azar.randint(1, 50)) if visto else None)
        if principal:
            maquina.ip_principal = ip
            maquina.save(update_fields=['ip_principal'])
        return ip

    def puerta_de_enlace(self, maquina, segmento):
        """La IP de la puerta de enlace de un segmento, de esa máquina (no la principal)."""
        from red.models import DireccionIP
        return DireccionIP.objects.create(direccion=segmento.puerta_enlace, maquina=maquina,
                                          nombre_dns=f'{maquina.nombre.lower()}-{segmento.vlan}')

    # ------------------------------------------------------------------ personas
    def personas(self):
        from personas.models import Contacto, GrupoContactos
        grupos = [GrupoContactos.objects.create(nombre=g) for g in GRUPOS]
        self.gente = []
        for n, nombre in enumerate(NOMBRES):
            apellido = APELLIDOS[n % len(APELLIDOS)]
            login = f'{nombre.lower()}.{apellido.lower()}'.translate(str.maketrans('áéíóúñ', 'aeioun'))
            c = Contacto.objects.create(nombre=f'{nombre} {apellido}', login=login, correo=f'{login}@example.org',
                                        cargo='Técnico/a de sistemas' if n < 3 else '')
            c.grupos.add(grupos[0] if n < 3 else grupos[1 + n % 3])
            self.gente.append(c)
        self.salida(f'{len(self.gente)} personas')

    # ------------------------------------------------------------------ máquinas
    def maquinas(self):
        from maquinas.models import Acceso, CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo, SistemaOperativo
        from personas.models import GrupoContactos
        from red.models import Rango
        cat = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        # fabricantes y modelos inventados: ninguna marca de verdad en los datos de ejemplo
        fab = {n: Fabricante.objects.get_or_create(nombre=n)[0]
               for n in ('Globex', 'Initech', 'Soylent', 'Umbrella Redes', 'Hooli Print')}
        mod = {
            'servidor': Modelo.objects.create(fabricante=fab['Globex'], nombre='Servidor GX-650'),
            'pc': Modelo.objects.create(fabricante=fab['Initech'], nombre='Sobremesa IN-800'),
            'portatil': Modelo.objects.create(fabricante=fab['Soylent'], nombre='Portátil SL-14'),
            'switch': Modelo.objects.create(fabricante=fab['Umbrella Redes'], nombre='Switch UR-48G'),
            'ap': Modelo.objects.create(fabricante=fab['Umbrella Redes'], nombre='Punto de acceso UR-W6'),
            'impresora': Modelo.objects.create(fabricante=fab['Hooli Print'], nombre='Multifunción MF-890'),
            'nas': Modelo.objects.create(fabricante=fab['Globex'], nombre='Almacenamiento GX-NAS8'),
        }
        # el catálogo de sistemas operativos, con su nombre real, y lo que detecta de cada uno el descubrimiento
        so = {nombre: SistemaOperativo.objects.create(nombre=nombre, familia=familia, version=version, textos=textos)
              for nombre, familia, version, textos in (
                  ('Proxmox VE 9', 'hipervisor', '9', 'Proxmox Virtual Environment 9'),
                  ('Windows Server 2025', 'windows', '2025', 'Microsoft Windows Server 2025'),
                  ('Windows Server 2022', 'windows', '2022', 'Microsoft Windows Server 2022'),
                  ('Windows 11 Pro', 'windows', '11', 'Microsoft Windows 11 Pro'),
                  ('Debian 13', 'linux', '13', 'Debian GNU/Linux 13'),
                  ('Ubuntu 24.04', 'linux', '24.04', 'Ubuntu 24.04 LTS'))}
        compra = self.hoy - timedelta(days=900)
        cluster = Cluster.objects.create(nombre='Proxmox CPD', plataforma='proxmox', sede=self.central)
        hosts = []
        for n in (1, 2, 3):
            h = Maquina.objects.create(nombre=f'pve0{n}', categoria=cat['Hipervisor'], cluster=cluster,
                                       sede=self.central, ubicacion=self.rack, modelo=mod['servidor'],
                                       num_serie=f'EJ-SRV-000{n}', memoria_mb=512 * 1024, disco_mb=7680 * 1024, criticidad='critica',
                                       sistema_operativo=so['Proxmox VE 9'], fecha_compra=compra,
                                       fin_garantia=compra + timedelta(days=5 * 365))
            self.ip(h, self.servidores)
            Acceso.objects.create(maquina=h, tipo='web', direccion=f'https://pve0{n}.example.org:8006')
            Acceso.objects.create(maquina=h, tipo='gestion', direccion=f'https://idrac-pve0{n}.example.org')
            hosts.append(h)
        hosts[0].etiquetas.add(self.critico)
        virtuales = [('srv-dc01', 'Windows Server 2025', 'critica'), ('srv-dc02', 'Windows Server 2025', 'critica'),
                     ('srv-ficheros', 'Windows Server 2025', 'alta'), ('srv-web01', 'Debian 13', 'alta'),
                     ('srv-bd01', 'Debian 13', 'critica'), ('srv-copias', 'Debian 13', 'alta'),
                     ('srv-correo', 'Debian 13', 'alta'), ('srv-monitor', 'Ubuntu 24.04', 'media'),
                     ('srv-impresion', 'Windows Server 2022', 'baja'), ('srv-pruebas', 'Debian 13', 'baja')]
        self.vms = {}
        for n, (nombre, sistema, criticidad) in enumerate(virtuales):
            vm = Maquina.objects.create(nombre=nombre, tipo='virtual', categoria=cat['Servidor'], cluster=cluster,
                                        host=hosts[n % 3], sistema_operativo=so[sistema],
                                        cpu=self.azar.choice((2, 4, 8)),
                                        memoria_mb=self.azar.choice((4096, 8192, 16384)), disco_mb=102400,
                                        criticidad=criticidad, usuario_admin='administrador',
                                        estado='apagada' if nombre == 'srv-pruebas' else 'activa')
            self.ip(vm, self.servidores, visto=nombre != 'srv-pruebas')
            self.vms[nombre] = vm
        # comunicaciones y seguridad: switches, cortafuegos (también el de las aplicaciones web) y wifi
        for nombre, categoria, modelo, ubicacion in [
                ('sw-core', 'Switch', 'switch', self.rack), ('sw-planta1', 'Switch', 'switch', self.plantas[0]),
                ('sw-planta2', 'Switch', 'switch', self.plantas[1]), ('fw01', 'Firewall', None, self.rack),
                ('waf01', 'WAF', None, self.rack),
                ('ap-planta1', 'Punto de acceso wifi', 'ap', self.plantas[0]),
                ('ap-planta2', 'Punto de acceso wifi', 'ap', self.plantas[1])]:
            m = Maquina.objects.create(nombre=nombre, categoria=cat[categoria], sede=self.central, ubicacion=ubicacion,
                                       modelo=mod[modelo] if modelo else None,
                                       num_serie=f'EJ-RED-{self.azar.randint(1000, 9999)}-{nombre.upper()}')
            self.ip(m, self.gestion)
            Acceso.objects.create(maquina=m, tipo='ssh', direccion=f'{nombre}.example.org')
            if nombre == 'fw01':        # el cortafuegos reparte el DHCP de los puestos
                for rango in Rango.objects.filter(descripcion='DHCP de los puestos'):
                    rango.servidor_dhcp = m
                    rango.save()
                # y une los segmentos: la puerta de enlace de los servidores, los puestos y los dispositivos
                for segmento in (self.servidores, self.puestos, self.dispositivos):
                    self.puerta_de_enlace(m, segmento)
        # los NAS de las copias, en el rack 2 del CPD: en el mapa de la red, uno («NAS ×7») hasta acercarse
        for n in range(1, 8):
            nas = Maquina.objects.create(nombre=f'nas0{n}', categoria=cat['NAS'], sede=self.central,
                                         ubicacion=self.rack_2, modelo=mod['nas'], num_serie=f'EJ-NAS-000{n}')
            self.ip(nas, self.servidores)
        sw_norte = Maquina.objects.create(nombre='sw-norte', categoria=cat['Switch'], sede=self.norte,
                                          ubicacion=self.oficina_norte, modelo=mod['switch'])
        self.ip(sw_norte, self.red_norte)
        for n, planta in enumerate(self.plantas, start=1):
            # de uso compartido: su responsable es un departamento
            imp = Maquina.objects.create(nombre=f'IMP-PLANTA{n}', categoria=cat['Impresora'], sede=self.central,
                                         ubicacion=planta, modelo=mod['impresora'],
                                         departamento=GrupoContactos.objects.filter(nombre='Atención al público').first())
            self.ip(imp, self.dispositivos)
            Acceso.objects.create(maquina=imp, tipo='web', direccion=f'http://imp-planta{n}.example.org')
        # dos de reserva en el almacén, que no sale en el mapa de la red: no salen en él
        for n in (1, 2):
            Maquina.objects.create(nombre=f'IMP-RESERVA{n}', categoria=cat['Impresora'], sede=self.central,
                                   ubicacion=self.almacen, modelo=mod['impresora'], estado='apagada',
                                   num_serie=f'EJ-IMP-RES-{n}')
        # puestos: sobremesas en la sede central, portátiles para quien sale, unos pocos en la oficina norte
        for n, persona in enumerate(self.gente, start=1):
            portatil = n % 4 == 0
            norte = n > len(self.gente) - 4
            pc = Maquina.objects.create(
                nombre=f'{"PORT" if portatil else "PC"}-{n:04d}', categoria=cat['Portátil' if portatil else 'Sobremesa'],
                sede=self.norte if norte else self.central,
                ubicacion=self.oficina_norte if norte else self.plantas[n % 2], modelo=mod['portatil' if portatil else 'pc'],
                num_serie=f'EJ-PC-{n:05d}', num_inventario=f'INV-{n:04d}',
                sistema_operativo=so['Windows 11 Pro'],
                fecha_compra=compra + timedelta(days=30 * (n % 12)),
                fin_garantia=compra + timedelta(days=30 * (n % 12) + 3 * 365), memoria_mb=16 * 1024, disco_mb=512 * 1024,
                responsable=persona)
            if n % 5 != 0:      # algunos, apagados: sin IP vista ahora
                self.ip(pc, self.red_norte if norte else self.puestos, principal=True)
        self.salida(f'{Maquina.objects.count()} máquinas')

    # ------------------------------------------------------------------ aplicaciones
    def aplicaciones(self):
        from aplicaciones.models import Aplicacion, Despliegue
        informatica = self.gente[0]
        apps = {}
        for nombre, criticidad, url, maquinas in [
                ('Intranet', 'media', 'https://intranet.example.org', [('srv-web01', 'Frontal web', 443),
                                                                       ('srv-bd01', 'Base de datos', 5432)]),
                ('Correo', 'alta', 'https://correo.example.org', [('srv-correo', 'Backend', 443)]),
                ('Gestión de expedientes', 'alta', 'https://expedientes.example.org',
                 [('srv-web01', 'Frontal web', 8443), ('srv-bd01', 'Base de datos', 5432)]),
                ('Copias de seguridad', 'alta', '', [('srv-copias', 'Backend', 9392)]),
                ('Monitorización', 'media', 'https://monitor.example.org', [('srv-monitor', 'Frontal web', 443)]),
                ('Directorio activo', 'alta', '', [('srv-dc01', 'Backend', 389), ('srv-dc02', 'Backend', 389)])]:
            app = Aplicacion.objects.create(nombre=nombre, criticidad=criticidad, url=url, responsable=informatica)
            for maquina, funcion, puerto in maquinas:
                Despliegue.objects.create(aplicacion=app, maquina=self.vms[maquina], funcion=funcion, puerto=puerto)
            apps[nombre] = app
        apps['Gestión de expedientes'].depende_de.add(apps['Directorio activo'])
        apps['Intranet'].depende_de.add(apps['Directorio activo'])
        self.apps = apps
        self.salida(f'{len(apps)} aplicaciones')

    # ------------------------------------------------------------------ licencias y certificados
    def licencias_y_certificados(self):
        from certificados.models import Certificado
        from licencias.models import AsignacionLicencia, Licencia
        from maquinas.models import Maquina
        from nucleo.models import Proveedor
        # quién vende y da soporte (se reutilizan si ya están, como los fabricantes)
        proveedor, _ = Proveedor.objects.get_or_create(nombre='Proveedor de ejemplo', defaults={
            'tipo': ['distribuidor', 'soporte'], 'web': 'https://proveedor.example.org',
            'soporte': 'soporte@proveedor.example.org', 'num_cliente': 'CLI-0001'})
        Proveedor.objects.get_or_create(nombre='Telefonía de Ejemplo', defaults={
            'tipo': ['operador'], 'soporte': 'empresas@telefonia.example.org'})
        ofimatica = Licencia.objects.create(producto='Suite ofimática Empresa', puestos=25, proveedor=proveedor,
                                       inicio=self.hoy - timedelta(days=325), caducidad=self.hoy + timedelta(days=40),
                                       responsable=self.gente[0], contrato='EJ-2026-001')
        for persona in self.gente:
            AsignacionLicencia.objects.create(licencia=ofimatica, contacto=persona)
        antivirus = Licencia.objects.create(producto='Antivirus corporativo', puestos=40,
                                            caducidad=self.hoy - timedelta(days=5), contrato='EJ-2025-014')
        for pc in Maquina.objects.filter(categoria__tipo='usuario'):
            AsignacionLicencia.objects.create(licencia=antivirus, maquina=pc)
        copias = Licencia.objects.create(producto='Copias de seguridad (10 servidores)', puestos=10,
                                         caducidad=self.hoy + timedelta(days=200))
        for vm in self.vms.values():
            AsignacionLicencia.objects.create(licencia=copias, maquina=vm)
        Licencia.objects.create(producto='Sistema de servidor (3 hosts)', tipo='perpetua', puestos=3)
        intranet = Certificado.objects.create(nombre_comun='intranet.example.org', emisor='CA de ejemplo',
                                              caducidad=self.hoy + timedelta(days=20))
        intranet.maquinas.add(self.vms['srv-web01'])
        intranet.aplicaciones.add(self.apps['Intranet'])
        correo = Certificado.objects.create(nombre_comun='correo.example.org', emisor='CA de ejemplo',
                                            otros_nombres=['webmail.example.org'],
                                            caducidad=self.hoy + timedelta(days=210))
        correo.maquinas.add(self.vms['srv-correo'])
        correo.aplicaciones.add(self.apps['Correo'])
        self.salida('Licencias y certificados')

    # ------------------------------------------------------------------ escáner
    def escaner(self):
        from escaner.models import Aviso, EstadoSegmento
        from red.models import DireccionIP
        # lo que el escáner ha visto y nadie ha revisado aún
        desconocida = DireccionIP.objects.create(direccion=_inet('10.10.20.77', '10.10.20.0/23'), estado='revisar',
                                                 mac_vista='02:00:5e:ff:00:77', visto_por='arp',
                                                 ultima_respuesta=self.ahora - timedelta(minutes=3),
                                                 descripcion='Detectada por el escáner')
        Aviso.objects.create(tipo='B', ip=str(desconocida.direccion.ip), mac='02:00:5e:ff:00:77',
                             texto=f'Responde {desconocida.direccion.ip} y no estaba registrada.')
        DireccionIP.objects.create(direccion=_inet('10.10.30.99', '10.10.30.0/24'), estado='candidata',
                                   reserva_nombre='IMP-ANTIGUA', reserva_mac='02:00:5e:ff:00:99',
                                   ultima_respuesta=self.ahora - timedelta(days=75),
                                   descripcion='No responde desde hace más de dos meses')
        # la última pasada: responden las IPs que se han visto en la última hora (las de ip(..., visto=True))
        for segmento in (self.servidores, self.puestos, self.dispositivos, self.gestion, self.red_norte):
            n = segmento.ips().filter(ultima_respuesta__gte=self.ahora - timedelta(hours=1)).count()
            EstadoSegmento.objects.create(segmento=segmento, metodo='arp', respuestas=n, media=n,
                                          ultimo_ok=self.ahora, ultimo_intento=self.ahora,
                                          cobertura_desde=self.ahora - timedelta(days=45))
        self.salida('Estado del escáner y avisos')
