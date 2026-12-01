"""
Los periféricos de los datos de ejemplo (manage.py datos_de_ejemplo, nucleo/ejemplo.py): un monitor por cada PC de
sobremesa, conectado a él y a cargo de la persona de ese puesto (con sus pulgadas, su resolución y sus conexiones, que
son campos personalizados: perifericos.pantalla), comprado al proveedor del ejemplo; una cámara en el almacén; un
micrófono de uso compartido, del departamento de Atención al público y sin responsable; y un monitor viejo ya retirado,
con su fecha de baja. Unos se verificaron hace poco y otros hace más de un año o nunca, para que «Sin verificar en más
de 1 año» enseñe algo. Los tipos son los del catálogo con los que empieza toda instalación (Monitor, Cámara...).
"""
from datetime import timedelta

# el del ejemplo (nucleo/ejemplo.py, licencias_y_certificados, lo vuelve a usar con los mismos datos)
PROVEEDOR = {'tipo': ['distribuidor', 'soporte'], 'web': 'https://proveedor.example.org',
             'soporte': 'soporte@proveedor.example.org', 'num_cliente': 'CLI-0001'}


def crea(ejemplo):
    """Después de las personas y las máquinas del ejemplo (ejemplo.gente, en el orden de sus puestos: la persona n
    tiene el PC-000n)."""
    from maquinas.models import Fabricante, Maquina, Modelo
    from nucleo.models import Proveedor
    from personas.models import GrupoContactos

    from . import pantalla
    from .models import Periferico, TipoPeriferico
    hoy = ejemplo.hoy
    # los de la instalación, por su nombre: si alguno se ha cambiado de nombre o se ha borrado, sus periféricos no se
    # crean (y se dice)
    monitor = TipoPeriferico.objects.filter(nombre__unaccent__iexact='monitor').first()
    camara = TipoPeriferico.objects.filter(nombre__unaccent__iexact='camara').first()
    microfono = TipoPeriferico.objects.filter(nombre__unaccent__iexact='microfono').first()
    if monitor is not None:
        proveedor = Proveedor.objects.get_or_create(nombre='Proveedor de ejemplo', defaults=PROVEEDOR)[0]
        # fabricante y modelo inventados, los de nucleo/ejemplo.py
        soylent = Fabricante.objects.get_or_create(nombre='Soylent')[0]
        modelo = Modelo.objects.get_or_create(fabricante=soylent, nombre='Monitor SL-24')[0]
        campos = pantalla.campos(monitor)      # la pantalla y las conexiones, como las deja la migración
        for pc in Maquina.objects.filter(categoria__nombre='Sobremesa', nombre__startswith='PC-').order_by('nombre'):
            n = int(pc.nombre.removeprefix('PC-'))
            # verificados hace un mes, hace más de un año o nunca
            verificado = (hoy - timedelta(days=30), hoy - timedelta(days=400), None)[n % 3]
            Periferico.objects.create(
                tipo=monitor, modelo=modelo, num_inventario=f'MON-{n:04d}', responsable=ejemplo.gente[n - 1],
                conectado_a=pc, ubicacion=pc.ubicacion, proveedor=proveedor, fecha_compra=pc.fecha_compra,
                fin_garantia=pc.fin_garantia, ultima_verificacion=verificado,
                campos_extra=pantalla.valores(campos, pulgadas='24', resolucion='1920×1080',
                                              conexiones='HDMI, DisplayPort'))
        # uno viejo, ya retirado: entra con su fecha de baja
        Periferico.objects.create(tipo=monitor, modelo=modelo, num_inventario='MON-0900', estado='retirado',
                                  fecha_baja=hoy - timedelta(days=60), ubicacion=ejemplo.almacen, proveedor=proveedor,
                                  ultima_verificacion=hoy - timedelta(days=60),
                                  comentarios='Pantalla con píxeles muertos.')
    if camara is not None:
        Periferico.objects.create(tipo=camara, estado='almacen', num_serie='EJ-CAM-0001', ubicacion=ejemplo.almacen,
                                  ultima_verificacion=hoy - timedelta(days=10))
    if microfono is not None:
        # de uso compartido: del departamento, sin responsable
        departamento = GrupoContactos.objects.filter(nombre='Atención al público').first()
        Periferico.objects.create(tipo=microfono, num_serie='EJ-MIC-0001', departamento=departamento,
                                  ubicacion=ejemplo.plantas[0], comentarios='El del mostrador de atención al público.')
    faltan = [nombre for nombre, tipo in (('Monitor', monitor), ('Cámara', camara), ('Micrófono', microfono))
              if tipo is None]
    no_esta = 'no está' if len(faltan) == 1 else 'no están'
    ejemplo.salida(f'{Periferico.objects.count()} periféricos' + (
        f' (sin los de tipo {" ni ".join(faltan)}: {no_esta} en Catálogos → Tipos de periférico)' if faltan else ''))
