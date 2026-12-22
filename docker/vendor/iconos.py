"""
Los dibujos de los mapas de la red (conexiones/simbolos.py): baja de npm los paquetes de Tabler Icons y de Simple Icons
con su versión exacta, comprueba su huella (la «integrity» de npm, la de abajo), copia tal cual los SVG que hacen falta
(y la licencia de Tabler, que pide ir con ellos) a conexiones/static/conexiones/iconos y escribe sus huellas en
huellas.sha256 (las pruebas las comprueban). De Simple Icons solo valen los que no traen otra licencia en su ficha (los
CC0): si uno la trae, no copia nada.

No va en la imagen ni se lanza solo: se usa al añadir una marca o al cambiar de versión (las dos, en
conexiones/simbolos.py, y aquí las huellas de los paquetes). Lo que baja es de fuera: solo se leen sus bytes, sin
descomprimir nada en el disco, y cada SVG pasa por simbolos.lee_svg antes de copiarse.

    python docker/vendor/iconos.py
"""
import base64
import hashlib
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

from conexiones import simbolos  # noqa: E402  (después de poner la raíz en la ruta)

# carpeta -> (paquete de npm, versión, su huella en npm, dónde van sus SVG dentro del paquete)
PAQUETES = {
    'tabler': ('@tabler/icons', simbolos.VERSION_TABLER,
               'sha512-ngGMQcduaI9os/6YY7tcWaJamGBNSwZXdpPtfuqw+zV42//tb1JFMZNqJoFeXnLQU9EwHqX9UfR9vxUodNKZkg==',
               'package/icons/outline/{}.svg'),
    'simple-icons': ('simple-icons', simbolos.VERSION_SIMPLE_ICONS,
                     'sha512-29nOUWjDlGmcPn2IOPbYRsvDDPnQgtI3WHv2Fm/BD4eVe8rtdf+h07v4rAEco0B/jx9H3vsFjPbKZzrbzs/xbQ==',
                     'package/icons/{}.svg'),
}
REGISTRO = 'https://registry.npmjs.org'


def baja(paquete, version, huella):
    base = paquete.rsplit('/', 1)[-1]
    url = f'{REGISTRO}/{paquete}/-/{base}-{version}.tgz'
    with urllib.request.urlopen(url, timeout=120) as respuesta:      # noqa: S310 (una dirección fija, https)
        datos = respuesta.read()
    calculada = 'sha512-' + base64.b64encode(hashlib.sha512(datos).digest()).decode()
    if calculada != huella:
        sys.exit(f'{paquete}@{version}: la huella no es la esperada ({calculada})')
    return tarfile.open(fileobj=io.BytesIO(datos), mode='r:gz')


def lee(tar, ruta):
    miembro = tar.getmember(ruta)
    if not miembro.isfile():
        sys.exit(f'{ruta}: no es un fichero')
    return tar.extractfile(miembro).read()


def main():
    tabler, simple = simbolos.necesarios()
    por_carpeta = {'tabler': [n.removeprefix('ti-') for n in tabler],
                   'simple-icons': [n.removeprefix('si-') for n in simple]}
    huellas = []
    for carpeta, (paquete, version, huella, ruta) in PAQUETES.items():
        tar = baja(paquete, version, huella)
        if carpeta == 'simple-icons':
            fichas = {i.get('slug'): i for i in json.loads(lee(tar, 'package/data/simple-icons.json'))}
            otras = [n for n in por_carpeta[carpeta] if n not in fichas or 'license' in fichas[n]]
            if otras:
                sys.exit(f'Simple Icons: sin ficha o con otra licencia que CC0: {", ".join(otras)}')
        destino = simbolos.CARPETA / carpeta
        destino.mkdir(parents=True, exist_ok=True)
        for viejo in destino.glob('*.svg'):
            if viejo.stem not in por_carpeta[carpeta]:
                viejo.unlink()
        if carpeta == 'tabler':
            # su licencia (MIT) pide que su aviso vaya con las copias: tal cual, junto a ellas
            datos = lee(tar, 'package/LICENSE')
            (destino / 'LICENSE').write_bytes(datos)
            huellas.append(f'{hashlib.sha256(datos).hexdigest()}  {carpeta}/LICENSE')
        for nombre in por_carpeta[carpeta]:
            datos = lee(tar, ruta.format(nombre))
            # solo <svg> con sus atributos de siempre, <title> y <path d>, con comillas dobles: si no, se para aquí
            simbolos.lee_svg(datos.decode('utf-8'))
            (destino / f'{nombre}.svg').write_bytes(datos)
            huellas.append(f'{hashlib.sha256(datos).hexdigest()}  {carpeta}/{nombre}.svg')
    (simbolos.CARPETA / 'huellas.sha256').write_text('\n'.join(sorted(huellas, key=lambda h: h[66:])) + '\n',
                                                     encoding='utf-8')
    print(f'{len(huellas)} ficheros en {simbolos.CARPETA.relative_to(RAIZ)}')


if __name__ == '__main__':
    main()
