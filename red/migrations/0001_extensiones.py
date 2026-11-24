"""
Extensiones y tipos de PostgreSQL que necesita el inventario. Va antes que las tablas de red:

- btree_gist: para que una restricción de exclusión combine "mismo VRF" (=) con "se solapa" (&&).
- pg_trgm:    búsqueda por parecido ("pc042" encuentra OFICINAPC042).
- unaccent:   búsqueda sin tildes ("socrates" encuentra SÓCRATES).
- inetrange:  tipo rango de direcciones IP, para que dos rangos del mismo VRF no se puedan solapar.

Las tres extensiones son "de confianza" en PostgreSQL 13+: las puede crear el dueño de la base sin ser superusuario.
"""
from django.contrib.postgres.operations import BtreeGistExtension, TrigramExtension, UnaccentExtension
from django.db import migrations


class Migration(migrations.Migration):
    initial = True
    dependencies = []

    operations = [
        BtreeGistExtension(),
        TrigramExtension(),
        UnaccentExtension(),
        migrations.RunSQL(
            sql="DO $$ BEGIN CREATE TYPE inetrange AS RANGE (subtype = inet); "
                "EXCEPTION WHEN duplicate_object THEN NULL; END $$;",
            reverse_sql='DROP TYPE IF EXISTS inetrange;',
        ),
    ]
