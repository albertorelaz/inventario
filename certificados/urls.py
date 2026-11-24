from nucleo.rutas import rutas

from . import filtros, formularios, tablas, vistas
from .models import Certificado

app_name = 'certificados'

# los certificados van en la raíz (/certificados/, /certificados/3/)
urlpatterns = rutas(Certificado, tablas.CertificadoTabla, filtros.CertificadoFiltro, formularios.CertificadoFormulario,
                    ficha=vistas.CertificadoFicha)
