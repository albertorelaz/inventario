# Las herramientas de los exámenes de seguridad que van en imágenes de Docker, cada una con su versión y su huella
# (@sha256: siempre la misma imagen, aunque alguien vuelva a subir la etiqueta). ESTE FICHERO NO SE CONSTRUYE: es la
# lista de qué imagen usa cada examen. docker/seguridad/examenes.sh y docker/local/pipeline.sh la leen de aquí (por el
# nombre de detrás de AS), y Dependabot (ecosistema docker) propone en una pull request las versiones más recientes y las
# reconstrucciones. Los exámenes de configuración (Trivy, checkov, hadolint) no lo miran: no es una imagen de verdad.
# Las herramientas que son programas de Python van en requirements*.txt, también con versión y huella.

# secretos guardados por error en el código, en toda la historia de git
FROM ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f AS gitleaks
# fallos conocidos en los paquetes de las imágenes y errores en los Dockerfile
FROM ghcr.io/aquasecurity/trivy:0.76.2@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb AS trivy
# fallos conocidos en las librerías (Python y JavaScript), con la base de datos OSV
FROM ghcr.io/google/osv-scanner:v2.7.1@sha256:a70ffffc2bfd33482953e5d6b64c6fcdb30239717a07b0f0d3ab2859ce3e4cde AS osv-scanner
# buenas prácticas de los Dockerfile
FROM ghcr.io/hadolint/hadolint:v2.15.1@sha256:32dac94127fd60b7b7e3fbfc65e1383b9b5e25c9bfd7b8536de7a539fe68a12d AS hadolint
# examen dinámico pasivo de la aplicación arrancada (OWASP ZAP, «baseline»)
FROM zaproxy/zap-stable:2.17.0@sha256:9624669db72f54d86c4b46a7064518bd9bf79d8c61a4c31befa9923489f328af AS zap
# el Python con el que corren las herramientas de Python (el mismo que el de la imagen de la aplicación)
FROM python:3.13-slim-trixie@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90 AS python
# la base de datos de usar y tirar de las pruebas y del examen dinámico (la misma versión que la de compose.yaml)
FROM postgres:17@sha256:223efeb196329b55b3b9a13db144956411dbc18e727e59f681c3e0aede6475cf AS postgres
