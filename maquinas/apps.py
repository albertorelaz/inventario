from django.apps import AppConfig


class MaquinasConfig(AppConfig):
    name = 'maquinas'
    verbose_name = 'Máquinas'

    def ready(self):
        # la plantilla «Categorías de máquina» es la automática, sin mirar las tildes y con «Se presta» según su tipo
        # (importar.py)
        from importacion.reglas import REGLAS

        from .importar import ReglaCategoriaMaquina, ReglaCluster
        REGLAS.setdefault('maquinas.CategoriaMaquina', ReglaCategoriaMaquina)
        # la de los clústeres, con su perfil de acceso, que no va en el Excel (importar.py)
        REGLAS.setdefault('maquinas.Cluster', ReglaCluster)
