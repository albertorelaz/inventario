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
- Cada pull request pasa el pipeline completo: pruebas, migraciones al día y los exámenes de seguridad (abajo).
- Una función nueva lleva sus pruebas.

## El pipeline en el PC

Antes de abrir la pull request, el mismo pipeline en el PC, sin gastar minutos de Actions. Como root, con Docker (en
el Debian de WSL, `docker/local/instalar_docker.sh`):

```
bash docker/local/pipeline.sh            # las tres etapas
bash docker/local/pipeline.sh pruebas    # solo una (o dos): examenes, pruebas, imagenes
```

- **examenes**: los exámenes de seguridad del código (la tabla de abajo, menos los de las imágenes y ZAP). gitleaks
  mira los commits: lo que aún no tiene commit, no.
- **pruebas**: `check --deploy`, las comprobaciones de Django, las migraciones al día y todas las pruebas con
  cobertura, con un PostgreSQL de usar y tirar, sobre el código tal cual (también lo que aún no tiene commit).
- **imagenes**: construye las imágenes de la aplicación, del proxy y de la base de datos, las revisa con Trivy y
  examina la aplicación arrancada con OWASP ZAP.

Al final, siempre, el «Veredicto de seguridad»: la tabla de los exámenes en pantalla y, en `informes/seguridad/` del
repositorio (fuera de git), `resumen.md`, `informe.html` (se abre con el navegador) y el informe crudo de cada
herramienta. Una etapa que falla no para las demás; sale con error si falla alguna o si el veredicto no deja publicar.
Lee de `docker/seguridad/Dockerfile` las versiones de las herramientas, de PostgreSQL y de Python (las mismas que en
GitHub) y deja `coverage.xml` y las plantillas de importación en `/root/inventario-local/pipeline`. No hace el
análisis de Sonar ni sube las imágenes. Detrás de un proxy, se configura en Docker (`~/.docker/config.json`,
`proxies`): él lo pasa a los contenedores y a las construcciones.

## Los exámenes de seguridad

Se repiten en cada pipeline (cada push a `main`, cada pull request, a mano y cada lunes de madrugada, aunque no haya
cambios: los fallos que se publican cambian cada día) y en `docker/local/pipeline.sh`. Cada uno lo lanza
`docker/seguridad/examenes.sh` en su contenedor, con la versión y la huella de su herramienta
(`docker/seguridad/Dockerfile` y `docker/seguridad/requirements*.txt`, que Dependabot pone al día), y deja su informe
crudo en `informes/seguridad/`. Ninguno impide que corran los demás.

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
| Imágenes de la aplicación, del proxy y de la base | Trivy (imagen) | Todo lo que lleva cada imagen (Debian, Alpine y las librerías) | hay algo alto o crítico que ya tiene arreglo |
| Examen dinámico de la web | OWASP ZAP (baseline) | La aplicación arrancada como en producción (sin DEBUG, detrás del proxy con HTTPS), sin atacarla: cabeceras, cookies, cifrado, errores | hay una alerta de riesgo alto |

El paso **«Veredicto de seguridad»** (`docker/seguridad/informe_seguridad.py`, solo con la biblioteca estándar de
Python) lee todos los informes y para el pipeline si hay algo crítico o alto que no esté aceptado, o si un examen no se
ha podido ejecutar (sale «no se ejecutó», en rojo: nunca un verde falso). Lo medio y lo bajo sale en el informe, pero
no para. Sin las pruebas, Sonar y el veredicto en verde no se publica ninguna imagen.

**Dónde se ven los resultados**:

- en GitHub, en la página de cada ejecución (Actions → la ejecución → Summary): la tabla de los exámenes, con la
  herramienta y su versión, qué hace cada uno, lo encontrado por severidad (✅ o ❌), lo aceptado con su motivo, lo que
  la herramienta no ha llegado a mirar (ficheros que no ha podido leer, paquetes que no mira, librerías que no ha
  podido revisar), el commit y la huella de cada imagen;
- en esa misma página, el artefacto **informe-seguridad** (se guarda 90 días): `informe.html` (la tabla y debajo el
  detalle de cada hallazgo; se abre con cualquier navegador y se imprime), `resumen.md` y los informes crudos de cada
  herramienta (JSON y SARIF);
- en el PC, `informes/seguridad/` del repositorio, después de `docker/local/pipeline.sh`.

**Aceptar un riesgo**: si un hallazgo se revisa y se decide no arreglarlo, se apunta en
`docker/seguridad/aceptados.toml` con su motivo (sale así en el informe). Un punto nuevo de red, procesos o código
dinámico, en `docker/seguridad/puertas-traseras.toml`; un falso positivo de gitleaks, en `.gitleaksignore`; una
librería que no va en la imagen, en `docker/seguridad/osv-scanner.toml`. En las imágenes, lo que aún no tiene arreglo
publicado se cuenta pero no para (no hay versión que lo corrija): se vuelve a mirar en cada ejecución.

## Migraciones

Cada cambio de modelo lleva su migración y, si hace falta, la de los datos: convierte sin perder nada lo que ya
tiene una instalación en marcha.
