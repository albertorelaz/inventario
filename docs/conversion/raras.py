"""
Lo que comprueba.sh pone después de exportar el Excel de inventario de antes (exporta_global no lo dejaría pasar): un
periférico y un campo personalizado con un tipo de periférico que no es ninguno de los de la lista (no se puede escribir
desde la web, pero la base lo admite). Las migraciones lo pasan a «Otro», con una nota.

    python manage.py shell -c "exec(open('docs/conversion/raras.py').read())"
"""
from nucleo.models import CampoPersonalizado
from perifericos.models import Periferico

Periferico.objects.filter(num_inventario='PER-CONV-RARO').update(tipo='altavoz')
CampoPersonalizado.objects.filter(nombre='Potencia de conversión').update(tipo_periferico='altavoz')
print('Filas raras puestas.')
