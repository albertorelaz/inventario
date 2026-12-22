# Cómo se trabaja en este repositorio

## Datos

- **Nunca hay datos reales en el repositorio, en los issues ni en las pull requests**: ni IPs, MACs o nombres de
  equipos de una red de verdad, ni personas, ni la IP o el nombre de un servidor. Los datos viven en la aplicación
  de cada organización.
- Las pruebas y los ejemplos usan datos inventados: redes 10.20.0.0/16 y 192.0.2.0/24, MACs 02:…, dominios
  `example.org`.
- Nada de contraseñas, tokens ni claves en el código, las plantillas o los issues (gitleaks lo revisa en el pipeline).

## Ramas y pull requests

- Se trabaja en una rama y se abre una pull request contra `main`. A `main` solo llega lo que aprueba el
  administrador del repositorio.
- En GitHub, el pipeline solo corre en lo que va a producción (cada push a `main`, «Run workflow» en `main` y el
  examen de cada mes de las imágenes publicadas): las pull requests y las demás ramas no lo lanzan, para no gastar
  minutos de Actions («Run workflow» en otra rama tampoco: todos sus trabajos salen «skipped»). Antes de fusionar una
  (también las de Dependabot), se prueba en el PC con `docker/local/pipeline.sh` (abajo): pruebas, migraciones al día
  y los exámenes de seguridad, con el veredicto en verde. Al fusionarla, el push a `main` lo vuelve a pasar todo en
  GitHub antes de publicar las imágenes; es el único control: `main` no exige comprobaciones en las pull requests.
- Un push a `main` no lanza el pipeline si el mensaje de su último commit (el título **o el cuerpo**) lleva `[skip ci]`,
  `[ci skip]`, `[no ci]`, `[skip actions]` o `[actions skip]`, o la línea `skip-checks: true` al final: solo para lo
  que no tiene que publicar imágenes, y después de probarlo en el PC (el siguiente push sin ninguno lo vuelve a pasar
  todo). Ojo con un squash (el botón «Squash and merge» o `git merge --squash`): su mensaje lleva los de los commits que
  junta, y con ellos sus `[skip ci]`. Antes de un push a `main` que tiene que publicar, esto tiene que dar 0:
  `git log -1 --format=%B | grep -ciE 'skip ci|ci skip|no ci|skip actions|actions skip|skip-checks: ?true'`.
- Una función nueva lleva sus pruebas.

## Lo que necesita el PC

Python 3.15 y un PostgreSQL local (los pasos, en «Desarrollar» del README). python-ldap (llega con django-auth-ldap,
para entrar con las cuentas del dominio) no publica ruedas para Linux y se compila al instalarla: en Debian o Ubuntu,
`sudo apt-get install libldap-dev libsasl2-dev` antes del `pip install`. Las pruebas de LDAP arrancan su propio slapd
en 127.0.0.1 con datos inventados: necesitan `sudo apt-get install slapd ldap-utils`, y sin ellos se saltan. Las que
comprueban con `nagios4 -v` la configuración de Nagios que exporta el inventario necesitan
`sudo apt-get install nagios4-core`, y sin él se saltan.

Una prueba que necesite un directorio usa el de `nucleo/pruebas_ldap.py` (`Directorio`, `hay_slapd()`, `con_ldap()` y
`pon_dominio()`), nunca uno de verdad. El inventario solo lee el directorio: `nucleo/tests_ldap.SoloLectura` falla si
algún código (fuera de las pruebas con ese slapd) escribe en un directorio LDAP. Cómo se configura en una instalación,
en [Entrar con el dominio](guia/ldap.md).

## El pipeline en el PC

Las mismas pruebas y los mismos exámenes que el pipeline de GitHub, sin gastar minutos de Actions (lo que no hace, en
«Probar una pull request o una rama»). Como root, con Docker (en el Debian de WSL,
`docker/local/instalar_docker.sh`):

```
bash docker/local/pipeline.sh            # las tres etapas
bash docker/local/pipeline.sh pruebas    # solo una (o dos): examenes, pruebas, imagenes
```

- **examenes**: los exámenes de seguridad del código (la tabla de abajo, menos los de las imágenes y ZAP). gitleaks
  mira los commits: lo que aún no tiene commit, no.
- **pruebas**: `check --deploy`, las comprobaciones de Django, las migraciones al día y todas las pruebas con
  cobertura (en dos procesos, como en GitHub), con un PostgreSQL de usar y tirar, sobre el código tal cual (también lo
  que aún no tiene commit).
- **imagenes**: construye las imágenes de la aplicación, del proxy y de la base de datos, las revisa con Trivy y
  examina la aplicación arrancada con OWASP ZAP.

Al final, siempre, el «Veredicto de seguridad»: la tabla de los exámenes en pantalla y, en `informes/seguridad/` del
repositorio (fuera de git), `resumen.md`, `informe.html` (se abre con el navegador) y el informe crudo de cada
herramienta. Una etapa que falla no para las demás; sale con error si falla alguna o si el veredicto no deja publicar.
Lee de `docker/seguridad/Dockerfile` las versiones de las herramientas, de PostgreSQL y de Python (las mismas que en
GitHub) y deja `coverage.xml` y las plantillas de importación en `/root/inventario-local/pipeline`. No hace el
análisis de Sonar ni sube las imágenes (eso, solo el push a `main`). Detrás de un proxy, se configura en Docker
(`~/.docker/config.json`, `proxies`): él lo pasa a los contenedores y a las construcciones.

## Probar una pull request o una rama

Como el pipeline de GitHub no corre en las pull requests, antes de fusionar una se prueba en el PC. Se prueba lo que
quedará en `main`, no la rama sola: la rama de la pull request (la de una de Dependabot sale en la pull request,
`dependabot/pip/...`) fusionada con el `main` de ahora. Con una copia del repositorio al día y sin cambios sin commit,
sin moverse de la rama de trabajo:

```
git fetch origin
git switch --detach origin/main
git merge --no-ff -m "Prueba de la fusión" origin/<rama de la pull request>   # un commit suelto, solo para probar
bash docker/local/pipeline.sh                    # las tres etapas (gitleaks ve también los commits de la rama)
git switch -                                     # de vuelta a la rama de antes; la fusión de prueba no queda en ninguna
```

Con «== Bien» (las pruebas, las migraciones y el veredicto de seguridad en verde) se puede fusionar, y en la pull
request se pega la línea «== Bien» con el commit de `main` y el de la rama que se han probado; si no, la tabla del
veredicto y `informes/seguridad/informe.html` dicen qué falla. Es una costumbre, no un control: nada en GitHub lo
exige ni lo comprueba. El control es el pipeline del push a `main`, que lo vuelve a pasar todo antes de publicar; si
sale rojo, `main` no publica hasta el siguiente push en verde.

Lo que `pipeline.sh` no hace y el pipeline de GitHub sí: el análisis de Sonar (y su «quality gate»), subir las
imágenes, y ejecutar el propio `.github/workflows/pipeline.yml`:
`pipeline.sh` no ejecuta los cambios de `.github/workflows` (los de una pull request de acciones solo se ven en el
push a `main`). En las de Dependabot, además:

- las librerías web (`docker/vendor`): la pull request no basta; hay que cambiar también la versión y la huella en el
  `Dockerfile` (la batería falla mientras no coincidan) y probar la interfaz. En los iconos, también las huellas de
  los trozos de su fuente, `docker/vendor/fuentes-iconos.sha256` (uno por grupo de iconos: la construcción falla si
  su hoja de estilos pide otros). Se rehace así (en `v`, el número de la que propone Dependabot):

  ```bash
  v=3.55.0; cdn=https://cdn.jsdelivr.net/npm/@tabler/icons-webfont@$v/dist
  curl -fsSL $cdn/tabler-icons.min.css | grep -o 'fonts/tabler-icons\.[a-z0-9-]*\.woff2' | sort -u |
    while read -r f; do curl -fsSL $cdn/$f | sha256sum | sed "s|-\$|tabler-icons/$f|"; done \
    > docker/vendor/fuentes-iconos.sha256
  ```

  Y los dibujos de los iconos de los mapas, que van en el repositorio (`conexiones/static/conexiones/iconos/`): la
  versión de Tabler Icons en `conexiones/simbolos.py` (`VERSION_TABLER`, la batería falla si no es la del
  `Dockerfile`) y su huella de npm (`integrity`) en `docker/vendor/iconos.py`; después, `python docker/vendor/iconos.py`
  los vuelve a bajar, los comprueba y rehace `huellas.sha256`. Lo mismo para cambiar de versión de Simple Icons o
  añadir un logo (en `simbolos.py`): solo se copian los que no traen otra licencia.
- las acciones del pipeline (`.github/workflows`): `pipeline.sh` no las ejecuta; mirar su nota de versión y, al
  fusionar, que el push a `main` salga en verde;
- las imágenes base y las herramientas de los exámenes: la etapa `imagenes` construye y examina las nuevas.

Cada push a `main` es un pipeline completo (unos 20 minutos de Actions): las de Dependabot del mes (una por ecosistema)
se pueden juntar en una rama del PC (`git merge` de cada una), probar una sola vez y subir a `main` con un solo push.

Para probar una rama propia, lo mismo con `origin/<rama>` (o en la propia rama, con lo que aún no tiene commit: la
etapa `pruebas` lo prueba tal cual). En GitHub, una rama que no es `main` no se prueba: «Run workflow» en ella no
lanza ningún trabajo.

## Los exámenes de seguridad

Se repiten en cada pipeline de GitHub (cada push a `main` y a mano en `main`, después de las pruebas, si han ido
bien) y en `docker/local/pipeline.sh`; el día 1 de cada
mes, aunque no haya cambios, GitHub vuelve a pasar los de las imágenes (Trivy) a las publicadas, las del servidor,
porque los fallos que se publican cambian cada día (abajo, «El examen de cada mes»). Cada uno lo lanza
`docker/seguridad/examenes.sh` en su contenedor, con la versión y la huella de su herramienta
(`docker/seguridad/Dockerfile` y `docker/seguridad/requirements*.txt`, que Dependabot pone al día), y deja su informe
crudo en `informes/seguridad/`. Ninguno impide que corran los demás. Las herramientas de Python van con el Python de
la aplicación, menos guarddog y checkov, que van con el 3.13 (`python-guarddog-checkov`): algunas de las librerías que
piden aún no tienen ruedas para el de la aplicación, y la imagen de Python no trae compilador.

| Examen | Herramienta | Qué mira | Para el pipeline si… |
|---|---|---|---|
| Secretos en el código | gitleaks | Contraseñas, claves y tokens guardados por error, en toda la historia de git | encuentra uno (los falsos positivos revisados van en `.gitleaksignore`) |
| Código Python inseguro | bandit | Prácticas inseguras conocidas en el código de la aplicación (sin las pruebas) | hay alguna de severidad alta |
| Reglas de seguridad | semgrep | Las reglas de Python, Django, OWASP Top 10 y secretos del registro de Semgrep | hay alguna de severidad alta (ERROR) |
| Librerías con fallos conocidos | pip-audit | Las librerías de `requirements.txt` (las de la imagen) contra los fallos publicados en PyPI | tiene uno |
| Librerías con fallos conocidos (OSV) | osv-scanner | Lo mismo con la base OSV, también las de las pruebas y las librerías web (`docker/vendor`) | tiene uno alto o crítico |
| Librerías maliciosas | guarddog | Señales de código malicioso en cada librería de `requirements-dev.txt` (que lleva también todas las de `requirements.txt`) | encuentra una amenaza (`threat-*`) |
| Puertas traseras | prueba propia (`nucleo/puertas_traseras.py`) | Cada sitio del código que abre conexiones, lanza procesos o ejecuta código dinámico, contra la lista revisada `docker/seguridad/puertas-traseras.toml` | aparece uno que no está en la lista (también falla la batería de pruebas) |
| Configuración de las imágenes | Trivy (config) | Los Dockerfile | hay algo alto o crítico |
| Configuración de imágenes y pipeline | checkov | Los Dockerfile y `.github/workflows` con las buenas prácticas CIS | falla una comprobación |
| Buenas prácticas de los Dockerfile | hadolint | Cómo se construyen las imágenes | hay un error |
| Scripts del servidor | shellcheck | Los scripts de `docker/` | hay un error |
| Imágenes de la aplicación, del proxy y de la base | Trivy (imagen) | Todo lo que lleva cada imagen (los paquetes de Alpine y las librerías) | hay algo alto o crítico que ya tiene arreglo |
| Examen dinámico de la web | OWASP ZAP (baseline) | La aplicación arrancada como en producción (sin DEBUG, detrás del proxy con HTTPS), sin atacarla: cabeceras, cookies, cifrado, errores | hay una alerta de riesgo alto |

El paso **«Veredicto de seguridad»** (`docker/seguridad/informe_seguridad.py`, solo con la biblioteca estándar de
Python) lee todos los informes y para el pipeline si hay algo crítico o alto que no esté aceptado, o si un examen no se
ha podido ejecutar (sale «no se ejecutó», en rojo: nunca un verde falso). Lo medio y lo bajo sale en el informe, pero
no para. Sin las pruebas y el veredicto en verde no se publica ninguna imagen. Sonar tiene que haberse ejecutado (sin el
secreto `SONAR_TOKEN` no se publica), pero su «quality gate» solo avisa en el resumen: no frena.

**Dónde se ven los resultados**:

- en GitHub, en la página de cada ejecución (Actions → la ejecución → Summary): la tabla de los exámenes, con la
  herramienta y su versión, qué hace cada uno, lo encontrado por severidad (✅ o ❌), lo aceptado con su motivo, lo que
  la herramienta no ha llegado a mirar (ficheros que no ha podido leer, paquetes que no mira, librerías que no ha
  podido revisar), el commit y la huella de cada imagen;
- en esa misma página, el artefacto **informe-seguridad** (se guarda 90 días): `informe.html` (arriba un panel para
  verlo de un vistazo, con una tarjeta por examen y una barra por imagen; luego la tabla y el detalle de cada hallazgo;
  se abre con cualquier navegador y se imprime), `resumen.md` y los informes crudos de cada
  herramienta (JSON y SARIF);
- en el PC, `informes/seguridad/` del repositorio, después de `docker/local/pipeline.sh`.

**Aceptar un riesgo**: si un hallazgo se revisa y se decide no arreglarlo, se apunta en
`docker/seguridad/aceptados.toml` con su motivo (sale así en el informe). Un punto nuevo de red, procesos o código
dinámico, en `docker/seguridad/puertas-traseras.toml`; un falso positivo de gitleaks, en `.gitleaksignore`; una
librería que no va en la imagen, en `docker/seguridad/osv-scanner.toml`. En las imágenes, lo que aún no tiene arreglo
publicado se cuenta pero no para (no hay versión que lo corrija): se vuelve a mirar en cada ejecución.

**El examen de cada mes**: el día 1 de cada mes de madrugada (y solo con `PUBLICAR_IMAGENES=si`), el pipeline
descarga las tres imágenes publicadas (`latest`, las que usa el servidor) y las revisa con Trivy con los fallos del
día, sin pruebas, sin Sonar, sin construir nada y sin publicar (unos 3 minutos de Actions). Las librerías de Python ya
las vigila Dependabot, cuyas alertas llegan al momento y no gastan minutos; esto mira además el sistema de cada imagen
(Alpine). Si sale algo crítico o alto con arreglo, la ejecución falla y GitHub lo avisa por correo: entonces,
en Actions → Pipeline → «Run workflow» en `main`, el pipeline completo las rehace con los parches de ese día (la versión
lleva el día y el número de la ejecución detrás, para no pisar la del commit), las examina y las publica; después, en el servidor, las líneas
nuevas de `imagenes.sha256` y `actualizar.sh` ([La huella de las imágenes](guia/huella-de-las-imagenes.md)).

## Migraciones

Cada cambio de modelo lleva su migración y, si hace falta, la de los datos: convierte sin perder nada lo que ya
tiene una instalación en marcha.
