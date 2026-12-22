"""
La lectura SNMP periódica (escaner/snmp/ronda.py): lee todos los equipos con un perfil de acceso de SNMP (y los
cortafuegos con uno de su API) y guarda lo leído (sus puertos, sus vecinos, su tabla de MACs, su tabla ARP...) y el
estado de cada uno (la página «Lecturas SNMP»). Antes, en la misma ronda, los clústeres con un perfil de la API de
Proxmox VE o de vCenter (escaner/hipervisores/ronda.py): sus hosts y sus máquinas virtuales. La lanza el contenedor
lecturas cada «Minutos entre consultas SNMP» de Ajustes (manage.py lecturas_snmp); también se puede lanzar a mano, en
ese contenedor o en el de la web (los dos llevan la clave de cifrado de las credenciales de los perfiles; el
descubrimiento, no):

    docker compose exec lecturas python manage.py lee_snmp
    docker compose exec lecturas python manage.py lee_snmp --equipo sw-planta1 --simular
    docker compose exec lecturas python manage.py lee_snmp --cluster "Proxmox CPD" --simular

Con --equipo solo se lee esa máquina, y con --cluster solo ese clúster (con los dos, los dos); sin ninguno, todo.

Dice lo leído de cada equipo y sus errores: los de la configuración (sin perfil, credenciales o clave de API que no
valen, un tipo de perfil que no se puede usar: ronda.de_configuracion), como avisos («AVISO: ...»); los demás (no
responde, no acaba a tiempo...), como errores. Los equipos que fallan no hacen fallar la orden (acaba con el código
0, con ellos en la salida y en la página «Lecturas SNMP»): solo un fallo de la propia ronda (sin base, un error de la
aplicación) acaba con error. Una lectura que guarda cada vez: antes de empezar toma el candado ronda.CANDADO de la base
(pg_try_advisory_lock) y, si otra ya lo tiene (la periódica, o una a mano), lo dice y sale sin error (código 0), sin
leer nada. Con --simular no guarda nada: no lo toma. Simulando, de cada equipo dice lo que cambiaría en su máquina
(sistema operativo, modelo, nº de serie y memoria, con lo de antes y lo de después) y lo que se daría de alta en los
catálogos (en los servidores, también el software que se apuntaría, se daría de alta en el catálogo o se quitaría);
sin --equipo, la puerta de enlace y la VLAN que cambiarían en cada segmento y qué equipos cuentan para ellas (los que
enrutan: red/snmp.py) y, al final, lo que se daría de alta o se quitaría en el catálogo de software: para verlo antes
de la primera ronda.

De cada clúster dice lo leído (sus hosts y sus virtuales), lo que ha cambiado en el inventario (o, con --simular, lo
que cambiaría: el anfitrión, el clúster, las vCPU, la memoria, el disco o si está Activa o Apagada de cada máquina) y
sus avisos (los hosts que no están en el inventario, las virtuales que ya no se ven...).

Cada equipo va en una sola línea: un salto de línea u otro carácter de control en lo que dice el equipo (en un aviso,
en el texto de un error) sale escrito como en Python («\\n», «\\x1b»: ronda.Equipo.texto), y no parte la línea ni
llega a la terminal o al syslog como si lo hubiera escrito la aplicación. Los nombres de los puertos del aviso de un
MLT ya llegan como se guardan, sin saltos de línea ni espacios de más (lectura.como_se_guarda).
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from escaner.hipervisores import ronda as ronda_clusteres
from escaner.snmp import ronda

YA_EN_MARCHA = 'Ya hay una lectura SNMP en marcha en otro proceso: no se lanza otra.'
# un equipo suelto no dice si hay otro router en el mismo segmento: las puertas de enlace son de la ronda entera
SIN_PUERTAS = ('Puertas de enlace: con --equipo no se simulan (son de la ronda entera, con todos los equipos); para '
               'verlas, sin --equipo.')


class Command(BaseCommand):
    help = ('Lee por SNMP (o por la API de un cortafuegos) los equipos con perfil de acceso, y por la API de Proxmox '
            'VE o de vCenter los clústeres con perfil, y guarda lo leído (solo lee: nunca escribe en los equipos).')

    def add_arguments(self, parser):
        parser.add_argument('--equipo', metavar='NOMBRE',
                            help='Solo esa máquina (por su nombre). No borra el estado de las demás.')
        parser.add_argument('--cluster', metavar='NOMBRE',
                            help='Solo ese clúster (por su nombre), por la API de su hipervisor. No borra el estado de '
                                 'los demás.')
        parser.add_argument('--simular', action='store_true',
                            help='Lee y no guarda nada: dice lo que cambiaría en cada máquina (también su software) '
                                 'y lo que se daría de alta o se quitaría en los catálogos.')

    def handle(self, equipo=None, cluster=None, simular=False, **opciones):
        if simular:
            self.todo(equipo, cluster, simular)
            return
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_lock(%s)', [ronda.CANDADO])
            tomado = cursor.fetchone()[0]
        if not tomado:
            self.stdout.write(YA_EN_MARCHA)
            return
        try:
            self.todo(equipo, cluster, simular)
        finally:
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_unlock(%s)', [ronda.CANDADO])

    def todo(self, equipo, cluster, simular):
        """Los clústeres (salvo con solo --equipo) y después las máquinas (salvo con solo --cluster): así el Visto por
        última vez y Activa o Apagada del final de la ronda de las máquinas (vivas.al_dia) ya cuentan con lo que la API
        del hipervisor ha visto encendido."""
        if cluster or not equipo:
            self.clusteres(cluster, simular)
        if equipo or not cluster:
            self.lee(equipo, simular)
        elif not simular:
            from escaner.vivas import al_dia
            vivas = al_dia()
            if vivas.texto():
                self.stdout.write(vivas.texto())
                for linea in vivas.lineas():
                    self.stdout.write(linea)

    def clusteres(self, nombre, simular):
        """Los clústeres por la API de su hipervisor (todos, o el de ese nombre)."""
        clusteres = None
        if nombre:
            clusteres = list(ronda_clusteres.que_leer().filter(nombre__iexact=nombre.strip()))
            if not clusteres:
                raise CommandError(f'«{nombre}» no se lee por la API de un hipervisor: no hay un clúster con ese '
                                   'nombre que tenga un perfil de acceso de la API de Proxmox VE o de vCenter y no '
                                   'esté retirado.')
        elif not ronda_clusteres.que_leer().exists():
            if not simular:
                ronda_clusteres.Ronda().ejecuta()       # solo borra el estado de los que ya no se leen
            return
        leidos = ronda_clusteres.Ronda(simular=simular).ejecuta(clusteres=clusteres)
        for x in leidos:
            linea = x.texto()
            if x.error and x.configuracion:
                self.stdout.write(self.style.WARNING(f'AVISO: {linea}'))
            else:
                self.stdout.write(self.style.ERROR(linea) if x.error else linea)
            for detalle in x.lineas():
                self.stdout.write(detalle)
        avisos = sum(1 for x in leidos if x.error and x.configuracion)
        malos = sum(1 for x in leidos if x.error) - avisos
        n = len(leidos)
        cierre = f'{n} clúster{"es" if n != 1 else ""} leído{"s" if n != 1 else ""}'
        partes = ([f'{malos} con error'] if malos else []) + (
            [f'{avisos} con un aviso de configuración'] if avisos else [])
        cierre += f', {" y ".join(partes)}' if partes else ', sin errores'
        cierre += ' (simulado: no se ha guardado nada).' if simular else '.'
        self.stdout.write(cierre)

    def lee(self, equipo, simular):
        maquinas = None
        if equipo:
            maquinas = list(ronda.que_leer().filter(nombre__iexact=equipo.strip()))
            if not maquinas:
                raise CommandError(f'«{equipo}» no se lee por SNMP ni por API: no hay una máquina con ese nombre que '
                                   'tenga un perfil de acceso de SNMP o de API, no esté excluida del descubrimiento y '
                                   'no esté retirada.')
        elif not ronda.que_leer().exists():
            self.stdout.write('Ninguna máquina tiene un perfil de acceso de SNMP ni de API: no hay nada que leer.')
            # sin equipos: solo borra el estado de los que ya no se leen y quita del catálogo lo que se ha quedado sin
            # máquina
            la_ronda = ronda.Ronda(simular=simular)
            la_ronda.ejecuta()
            self.catalogo(la_ronda)
            return
        la_ronda = ronda.Ronda(simular=simular)
        equipos = la_ronda.ejecuta(maquinas=maquinas)
        for e in equipos:
            linea = e.texto()
            if e.error and e.configuracion:
                self.stdout.write(self.style.WARNING(f'AVISO: {linea}'))
            else:
                self.stdout.write(self.style.ERROR(linea) if e.error else linea)
        if la_ronda.puertas is not None:
            for linea in la_ronda.puertas.lineas():
                self.stdout.write(linea)
        elif simular:
            self.stdout.write(SIN_PUERTAS)
        self.catalogo(la_ronda)
        if la_ronda.vivas is not None and la_ronda.vivas.texto():
            self.stdout.write(la_ronda.vivas.texto())
            for linea in la_ronda.vivas.lineas():
                self.stdout.write(linea)
        # los equipos que fallan no hacen fallar la orden (ni «La pasada de snmp ha fallado» en lecturas_snmp): cada
        # uno tiene su línea arriba y su estado en Lecturas SNMP
        avisos = sum(1 for e in equipos if e.error and e.configuracion)
        malos = sum(1 for e in equipos if e.error) - avisos
        cierre = f'{len(equipos)} equipo{"s" if len(equipos) != 1 else ""} leído{"s" if len(equipos) != 1 else ""}'
        partes = ([f'{malos} con error'] if malos else []) + (
            [f'{avisos} con un aviso de configuración'] if avisos else [])
        cierre += f', {" y ".join(partes)}' if partes else ', sin errores'
        cierre += ' (simulado: no se ha guardado nada).' if simular else '.'
        self.stdout.write(cierre)

    def catalogo(self, la_ronda):
        """Lo dado de alta y lo quitado en el catálogo de software (simulando, lo que se haría), si hay algo."""
        if la_ronda.catalogo is not None and la_ronda.catalogo.texto():
            self.stdout.write(ronda.una_linea(la_ronda.catalogo.texto()))
