"""
Los préstamos y las líneas móviles de los datos de ejemplo (manage.py datos_de_ejemplo; nucleo/ejemplo.py los carga
después de las máquinas y las personas). No crea máquinas ni personas: usa las que ya ha creado, buscadas por consulta
(un portátil, un sobremesa que se presta, la cámara del almacén y el cortafuegos), así que si los datos de ejemplo de
las máquinas cambian sigue valiendo, y lo que no encuentra se lo salta.

- Préstamos: un portátil vencido, otro en curso, la cámara del almacén en curso y uno devuelto el mes pasado. Sin
  «Entregado por»: los carga manage.py, no una cuenta.
- Líneas: números de los reservados para la ficción (+44 7700 900xxx) e ICCID con su dígito de control, del operador
  «Operador Ejemplo»: una con su coste y su permanencia, una eSIM por renovar (su permanencia acaba dentro de los días
  de aviso de Ajustes), la SIM de datos del cortafuegos (sin persona) y una de baja.
"""
from datetime import timedelta
from decimal import Decimal


def crea(ejemplo):
    """ejemplo: el nucleo.ejemplo.Ejemplo que se está cargando (su hoy, su gente y su salida)."""
    prestamos = _prestamos(ejemplo)
    lineas = _lineas(ejemplo)
    ejemplo.salida(f'{prestamos} préstamos y {lineas} líneas móviles')


def _prestamos(ejemplo):
    from maquinas.models import Maquina
    from perifericos.models import Periferico

    from .models import Prestamo
    from .se_presta import maquinas_que_se_prestan, perifericos_que_se_prestan
    hoy, gente = ejemplo.hoy, ejemplo.gente
    se_prestan = maquinas_que_se_prestan(Maquina.objects.all()).order_by('nombre')
    portatiles = list(se_prestan.filter(categoria__nombre='Portátil')[:2])
    sobremesa = se_prestan.filter(categoria__nombre='Sobremesa').order_by('-nombre').first()
    camara = perifericos_que_se_prestan(Periferico.objects.filter(num_serie='EJ-CAM-0001')).first()
    # (lo prestado, a quién, desde hace, devolución prevista dentro de, devuelto hace)
    casos = []
    if portatiles:
        casos.append((portatiles[0], gente[5], 40, -10, None, 'Para teletrabajar mientras se repara su equipo'))
    if len(portatiles) > 1:
        casos.append((portatiles[1], gente[6], 5, 25, None, 'Formación fuera de la oficina'))
    if camara is not None:
        casos.append((camara, gente[2], 3, None, None, 'Videollamadas de la semana'))
    if sobremesa is not None:
        casos.append((sobremesa, gente[9], 60, -35, 32, ''))
    for cosa, persona, desde, prevista, devuelto, notas in casos:
        campo = 'maquina' if isinstance(cosa, Maquina) else 'periferico'
        Prestamo.objects.create(**{campo: cosa}, persona=persona, desde=hoy - timedelta(days=desde),
                                devolucion_prevista=None if prevista is None else hoy + timedelta(days=prevista),
                                devuelto_el=None if devuelto is None else hoy - timedelta(days=devuelto), notas=notas)
    return len(casos)


def _lineas(ejemplo):
    from maquinas.models import Maquina
    from nucleo.caducidad import dias_aviso
    from nucleo.models import Proveedor

    from .lineas import con_digito_de_control
    from .models import LineaMovil
    if LineaMovil.objects.exists():         # no se mezclan con las que ya hubiera
        return 0
    hoy, gente = ejemplo.hoy, ejemplo.gente
    operador, _ = Proveedor.objects.get_or_create(nombre='Operador Ejemplo', defaults={
        'tipo': ['operador'], 'soporte': 'empresas@operador.example.org'})
    cortafuegos = Maquina.objects.filter(nombre='fw01').first()
    lineas = [
        dict(numero='+447700900101', persona=gente[0], tarifa='Voz y datos 20 GB', coste_mensual=Decimal('12.50'),
             fecha_alta=hoy - timedelta(days=400), fin_permanencia=hoy + timedelta(days=330), contrato='MOV-2025-001',
             extension='7101'),
        dict(numero='+447700900102', persona=gente[1], tipo_sim='esim', tarifa='Voz y datos 20 GB',
             coste_mensual=Decimal('12.50'), fecha_alta=hoy - timedelta(days=700),
             fin_permanencia=hoy + timedelta(days=max(1, dias_aviso() // 2)), contrato='MOV-2024-017'),
        dict(numero='+447700900103', persona=gente[3], estado='baja', tarifa='Voz 5 GB',
             fecha_alta=hoy - timedelta(days=900), fecha_baja=hoy - timedelta(days=60),
             comentarios='Se dio de baja al cambiar de puesto.'),
    ]
    if cortafuegos is not None:
        lineas.append(dict(numero='+447700900150', dispositivo=cortafuegos, tarifa='Datos 50 GB (respaldo)',
                           coste_mensual=Decimal('9'), fecha_alta=hoy - timedelta(days=200),
                           comentarios='SIM de datos del router de respaldo.'))
    for n, datos in enumerate(lineas, start=1):
        iccid = '' if datos.get('tipo_sim') == 'esim' else con_digito_de_control(f'89447700000000{n:04d}')
        LineaMovil.objects.create(operador=operador, iccid=iccid, **datos)
    return len(lineas)
