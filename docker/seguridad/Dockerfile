# Las herramientas de los exámenes de seguridad que van en imágenes de Docker, cada una con su versión y su huella
# (@sha256: siempre la misma imagen, aunque alguien vuelva a subir la etiqueta). ESTE FICHERO NO SE CONSTRUYE: es la
# lista de qué imagen usa cada examen. docker/seguridad/examenes.sh y docker/local/pipeline.sh la leen de aquí (por el
# nombre de detrás de AS), y Dependabot (ecosistema docker) propone en una pull request las versiones más recientes y las
# reconstrucciones. Los exámenes de configuración (Trivy, checkov, hadolint) no lo miran: no es una imagen de verdad.
# Las herramientas que son programas de Python van en requirements*.txt, también con versión y huella.

# secretos guardados por error en el código, en toda la historia de git
FROM ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f AS gitleaks
# fallos conocidos en los paquetes de las imágenes y errores en los Dockerfile
FROM ghcr.io/aquasecurity/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36 AS trivy
# fallos conocidos en las librerías (Python y JavaScript), con la base de datos OSV
FROM ghcr.io/google/osv-scanner:v2.7.1@sha256:a70ffffc2bfd33482953e5d6b64c6fcdb30239717a07b0f0d3ab2859ce3e4cde AS osv-scanner
# buenas prácticas de los Dockerfile
FROM ghcr.io/hadolint/hadolint:v2.16.1@sha256:e34c5043282e5d76212d5aff8e0cf002fb9348d6ccf19bd487b4a4675a16ff6d AS hadolint
# examen dinámico pasivo de la aplicación arrancada (OWASP ZAP, «baseline»)
FROM zaproxy/zap-stable:2.17.1@sha256:d0fa70b1d435b883ed66ab97f8b50a5406dc75e9fbaeef80a8884293c8f9437c AS zap
# el Python de las pruebas, de la prueba de puertas traseras y de las herramientas de Python (la misma versión que el
# de la imagen de la aplicación, pero sobre Debian: apt trae lo que compilan y arrancan las pruebas), menos guarddog
# y checkov
FROM python:3.15-slim-trixie@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS python
# el de guarddog y checkov: algunas de las librerías que piden aún no tienen ruedas para el de arriba, y la imagen slim
# no tiene compilador (guarddog 3.2 pide pygit2 <1.19 y yara-python 4, con ruedas hasta 3.13; checkov 3.4 pide
# aiodns <4, que pide pycares <5, con ruedas hasta 3.14). Cuando las tengan, vuelven al de arriba, regenerando sus
# requirements*.txt con él
FROM python:3.13-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS python-guarddog-checkov
# la base de datos de usar y tirar de las pruebas y del examen dinámico: la versión de compose.yaml, la misma de la que
# parte la imagen de la base (docker/db, sobre Alpine)
FROM postgres:19-alpine3.25@sha256:ccbaa9d38cdd48ded82d58c008539b7548dc854a5691aa1807f07f64d4104f54 AS postgres
