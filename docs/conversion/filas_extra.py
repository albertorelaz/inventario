"""
Filas inventadas que cubren cada campo que convierten las migraciones que van detrás de las iniciales (comprueba.sh):
se cargan, después de los datos de ejemplo, con el código de las migraciones iniciales (el de antes de convertir):

    python manage.py shell -c "exec(open('docs/conversion/filas_extra.py').read())"

Máquinas en cada estado que desaparece; memoria, disco y CPU en todas sus formas (solo GB, solo MB, los dos iguales y
distintos, en físicas y virtuales); el sistema operativo y el software como texto (también largos, repetidos con otras
mayúsculas y cambiados después, para que su historial los recuerde); «Credenciales admin OK»; nombres y nº de
inventario repetidos (también frente a un periférico); fabricantes, modelos y categorías repetidos con otras
mayúsculas o tildes; virtuales en un clúster que no es el de su anfitrión; asignaciones de personas a máquinas con
cada rol y prioridad, con comentarios y notas; periféricos de cada tipo, con usuario, pulgadas, resolución y
conexiones, retirados con su historial y con números repetidos; y campos personalizados de un tipo de periférico. Lo
que el Excel de inventario no puede llevar (un tipo de periférico que no es de ninguno) lo pone raras.py, después de
exportarlo. Todo inventado.
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.contenttypes.models import ContentType
from django.utils import timezone

from maquinas.models import CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo
from nucleo.models import CampoPersonalizado, Nota
from perifericos.models import Periferico
from personas.models import Asignacion, Contacto, RolContacto


def maquina(nombre, **datos):
    return Maquina.objects.create(nombre=nombre, **datos)


sobremesa = CategoriaMaquina.objects.get(nombre='Sobremesa')
servidor = CategoriaMaquina.objects.get(nombre='Servidor')
hipervisor = CategoriaMaquina.objects.get(nombre='Hipervisor')

# los estados que desaparecen (con y sin comentarios)
for estado in ('planificada', 'preparacion', 'almacen', 'pausada', 'retirandose'):
    maquina(f'CONV-ESTADO-{estado.upper()}', estado=estado, categoria=sobremesa,
            comentarios='Comentario de antes.' if estado in ('almacen', 'pausada') else '')
for estado in ('activa', 'apagada', 'averiada'):
    maquina(f'CONV-ESTADO-{estado.upper()}', estado=estado, categoria=sobremesa)

# memoria, disco y CPU
maquina('CONV-FIS-SOLO-GB', ram_gb=16, disco_gb=512, vcpus=Decimal('8'), categoria=servidor)
maquina('CONV-FIS-SOLO-MB', memoria_mb=4096, disco_mb=250000, categoria=servidor)
maquina('CONV-FIS-IGUALES', ram_gb=8, memoria_mb=8192, disco_gb=100, disco_mb=102400, categoria=servidor)
maquina('CONV-FIS-DISTINTOS', ram_gb=32, memoria_mb=1000, disco_gb=2000, disco_mb=5, categoria=servidor,
        comentarios='Con comentarios de antes.')
maquina('CONV-VM-SOLO-MB', tipo='virtual', memoria_mb=2048, disco_mb=40960, vcpus=Decimal('2.5'))
maquina('CONV-VM-SOLO-GB', tipo='virtual', ram_gb=4, disco_gb=60, vcpus=Decimal('1'))
maquina('CONV-VM-DISTINTOS', tipo='virtual', ram_gb=4, memoria_mb=3000, disco_gb=10, disco_mb=20480)

# el sistema operativo como texto: repetido con otras mayúsculas y espacios, largo, y cambiado (su historial)
maquina('CONV-SO-1', sistema_operativo='Windows 11 Pro', categoria=sobremesa)
maquina('CONV-SO-2', sistema_operativo='windows 11  pro ', categoria=sobremesa)
maquina('CONV-SO-3', sistema_operativo='Windows 11 Pro', categoria=sobremesa)
maquina('CONV-SO-LARGO', sistema_operativo='Sistema de prueba ' + 'x' * 82, categoria=servidor)
cambia = maquina('CONV-SO-CAMBIA', sistema_operativo='Debian GNU/Linux 11', categoria=servidor)
cambia.sistema_operativo = 'Debian GNU/Linux 12'
cambia.save()

# el software como texto (una línea, varias líneas y cambiado: su historial)
maquina('CONV-SW-1', software='IIS 10, .NET Framework 4.8', categoria=servidor)
maquina('CONV-SW-2', software='Ofimática de prueba 2024\nLector de PDF 24\n', categoria=sobremesa,
        comentarios='Ya tenía comentarios.')
sw = maquina('CONV-SW-CAMBIA', software='Base de datos 15', categoria=servidor)
sw.software = 'Base de datos 16'
sw.save()

# «Credenciales admin OK»
maquina('CONV-CREDENCIALES', credenciales_ok=True, usuario_admin='administrador', categoria=servidor)

# nombres y nº de inventario repetidos (sin mayúsculas ni espacios a los lados), también frente a un periférico
maquina('CONV-REPE', categoria=sobremesa, num_inventario='INV-CONV-1')
maquina('conv-repe ', categoria=sobremesa, num_inventario=' inv-conv-1')
maquina('CONV-REPE', categoria=sobremesa, estado='activa', num_inventario='INV-CONV-2')
Maquina.objects.filter(nombre='CONV-REPE', num_inventario='INV-CONV-2').update(
    creado=timezone.now() + timedelta(seconds=5))
maquina('CONV-INV-PERIFERICO', categoria=sobremesa, num_inventario='INV-CONV-PER')

# fabricantes, modelos y categorías repetidos con otras mayúsculas, espacios o tildes
acme = Fabricante.objects.create(nombre='Acme Conversión')
otra_acme = Fabricante.objects.create(nombre='ACME CONVERSIÓN ')
Modelo.objects.create(fabricante=acme, nombre='Modelo X1')
Modelo.objects.create(fabricante=acme, nombre='modelo x1 ')
maquina('CONV-CON-MODELO', modelo=Modelo.objects.create(fabricante=otra_acme, nombre='Otro'), categoria=sobremesa)
kiosco = CategoriaMaquina.objects.create(nombre='Kiosco', tipo='dispositivo')
CategoriaMaquina.objects.create(nombre='kiosco ', tipo='usuario')
CategoriaMaquina.objects.create(nombre='Cámara térmica', tipo='dispositivo')
CategoriaMaquina.objects.create(nombre='camara termica', tipo='dispositivo')
maquina('CONV-KIOSCO', categoria=kiosco)

# virtuales: en un clúster que no es el de su anfitrión, sin clúster, y su anfitrión sin clúster
uno = Cluster.objects.create(nombre='Clúster de conversión A', plataforma='proxmox')
dos = Cluster.objects.create(nombre='Clúster de conversión B', plataforma='vmware')
anfitrion = maquina('CONV-PVE-1', categoria=hipervisor, cluster=uno)
solo = maquina('CONV-PVE-SOLO', categoria=hipervisor)
maquina('CONV-VM-OTRO-CLUSTER', tipo='virtual', host=anfitrion, cluster=dos)
maquina('CONV-VM-SIN-CLUSTER', tipo='virtual', host=anfitrion)
maquina('CONV-VM-ANFITRION-SIN', tipo='virtual', host=solo, cluster=dos)

# asignaciones de personas a máquinas: Usuario principal, varias de Usuario con prioridad, Inactiva, otros roles,
# con comentarios y notas
usuario = RolContacto.objects.get_or_create(nombre='Usuario')[0]
tecnico = RolContacto.objects.create(nombre='Técnico de conversión', descripcion='Un rol inventado')
ana = Contacto.objects.create(nombre='Ana Conversión', login='ana.conversion')
luis = Contacto.objects.create(nombre='Luis Conversión', login='luis.conversion')
eva = Contacto.objects.create(nombre='Eva Conversión', login='eva.conversion')
pc = maquina('CONV-PC-ASIGNADO', categoria=sobremesa)
Asignacion.objects.create(contacto=ana, maquina=pc, rol=usuario, prioridad='secundaria')
Asignacion.objects.create(contacto=luis, maquina=pc, rol=usuario, prioridad='principal',
                          comentarios='El de la mañana')
Asignacion.objects.create(contacto=eva, maquina=pc, rol=tecnico, prioridad='principal', comentarios='Lo mantiene')
pc2 = maquina('CONV-PC-SIN-PRINCIPAL', categoria=sobremesa)
Asignacion.objects.create(contacto=eva, maquina=pc2, rol=usuario, prioridad='inactiva')
Asignacion.objects.create(contacto=ana, maquina=pc2, rol=usuario, prioridad='terciaria')
pc3 = maquina('CONV-PC-SOLO-INACTIVA', categoria=sobremesa)
asig = Asignacion.objects.create(contacto=luis, maquina=pc3, rol=usuario, prioridad='inactiva')
Nota.objects.create(tipo_objeto=ContentType.objects.get_for_model(Asignacion), id_objeto=asig.pk,
                    texto='Nota de la asignación', autor='alguien')

# periféricos: cada tipo, uno que no es de ninguno, usuario, pulgadas, resolución, conexiones, retirado con historial,
# nº repetidos y con espacios
monitor = Periferico.objects.create(tipo='monitor', num_inventario=' MON-CONV-1 ', num_serie=' SER-CONV-1 ',
                                    pulgadas=Decimal('23.8'), resolucion='1920×1080', conexiones=['HDMI', ' DP '],
                                    usuario=ana)
Periferico.objects.create(tipo='camara', num_inventario='mon-conv-1', resolucion='1280×720', conexiones=['USB'],
                          usuario=luis, pulgadas=Decimal('2'))
Periferico.objects.create(tipo='microfono', num_inventario='INV-CONV-PER', conexiones=['USB', 'USB'])
# raras.py le pone un tipo que no es de ninguno
Periferico.objects.create(tipo='otro', num_inventario='PER-CONV-RARO')
retirado = Periferico.objects.create(tipo='monitor', num_inventario='MON-CONV-RET', usuario=eva)
retirado.estado = 'retirado'
retirado.save()
retirado.estado = 'en_uso'
retirado.save()
retirado.estado = 'retirado'
retirado.save()
Periferico.objects.create(tipo='otro', num_inventario='PER-CONV-SIN-HISTORIAL', estado='retirado')

# campos personalizados de un tipo de periférico (y uno de un tipo que no existe)
CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Marco de conversión',
                                  tipo_periferico='monitor')
CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Potencia de conversión',
                                  tipo_periferico='otro')
print('Filas extra cargadas.')
