"""
Los certificados con los que hablan, dentro del servidor, el proxy (nginx) y la aplicación (gunicorn): TLS 1.3 de uno
a otro, la aplicación enseña el suyo y el proxy lo comprueba, y el proxy enseña el suyo y la aplicación no atiende a
nadie que no lo traiga (ni el servidor ni los demás contenedores, tampoco el del descubrimiento). Los firma una
autoridad propia de cada instalación, que se crea aquí la primera vez y no sale de su carpeta.

La carpeta (certs-internos/ junto a compose.yaml; la crea actualizar.sh con manage.py certificados_internos):
    ca.crt  ca.key            la autoridad: su clave es solo de root y no se monta en ningún contenedor
    web/    web.crt web.key   el de la aplicación (web, con su clave para el usuario 10001 de la imagen) y una copia
            ca.crt            de ca.crt, para comprobar el del proxy (compose.yaml lo monta en /certs-internos)
    proxy/  proxy.crt         el del proxy (su clave, para el grupo 101 de nginx, como la de certs/) y otra copia de
            proxy.key ca.crt  ca.crt, para comprobar el de la aplicación (en /etc/nginx/certs-internos)

Se puede lanzar las veces que haga falta: deja lo que vale y solo hace de nuevo lo que falta, lo que no se puede leer,
lo que no es de la autoridad de la carpeta y lo que caduca pronto (la autoridad, si le quedan menos de HOJA_DIAS:
entonces también los dos certificados, que ya no son suyos). No toca el certificado HTTPS de certs/.
"""
import datetime as dt
import ipaddress
import os
import tempfile
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

# la autoridad, unos 10 años; los certificados, 2 (cada actualizar.sh renueva los que caducan en menos de 60 días)
CA_DIAS = 3650
HOJA_DIAS = 730
MARGEN_DIAS = 60
# los usuarios de las imágenes: la aplicación (Dockerfile) y nginx (docker/proxy/Dockerfile)
USUARIO_WEB = 10001
GRUPO_PROXY = 101
SERVIDOR, CLIENTE = ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH
# lo que lleva cada certificado: los nombres (web, para el proxy; 127.0.0.1, para la comprobación de salud de
# compose.yaml, que entra desde el propio contenedor con este mismo certificado como cliente) y para qué vale
HOJAS = {
    'web': ([x509.DNSName('web'), x509.IPAddress(ipaddress.ip_address('127.0.0.1'))], [SERVIDOR, CLIENTE]),
    'proxy': ([x509.DNSName('proxy')], [CLIENTE]),
}
NOMBRE_CA = 'Autoridad interna del inventario'


def _ahora():
    return dt.datetime.now(dt.UTC)


def _nombre(texto):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, texto)])


def _lee_certificado(ruta):
    try:
        return x509.load_pem_x509_certificate(ruta.read_bytes())
    except (OSError, ValueError):
        return None


def _lee_clave(ruta):
    try:
        clave = serialization.load_pem_private_key(ruta.read_bytes(), password=None)
    except (OSError, ValueError, TypeError):
        return None
    return clave if isinstance(clave, ec.EllipticCurvePrivateKey) else None


def _pareja(certificado, clave):
    """El certificado es el de esa clave (si se cortó a medias una renovación, no lo es)."""
    return clave is not None and certificado.public_key() == clave.public_key()


def _usos(certificado):
    try:
        return list(certificado.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
    except x509.ExtensionNotFound:
        return []


def _nombres(certificado):
    try:
        return list(certificado.extensions.get_extension_for_class(x509.SubjectAlternativeName).value)
    except x509.ExtensionNotFound:
        return []


def ca_vale(certificado, clave, ahora=None):
    """La autoridad de la carpeta se queda si su clave es la suya, es una autoridad, ya vale y le quedan al menos
    HOJA_DIAS (un certificado nuevo cabe entero en su vida)."""
    ahora = ahora or _ahora()
    if certificado is None or not _pareja(certificado, clave):
        return False
    try:
        es_ca = certificado.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    except x509.ExtensionNotFound:
        return False
    return (es_ca and certificado.not_valid_before_utc <= ahora
            and certificado.not_valid_after_utc - ahora > dt.timedelta(days=HOJA_DIAS))


def hoja_vale(nombre, certificado, clave, ca, ahora=None):
    """El certificado de web o del proxy se queda si es el de su clave, lo firmó la autoridad de la carpeta, ya vale,
    no caduca en menos de MARGEN_DIAS y lleva los nombres y usos de HOJAS (si una versión los cambia, se hace de
    nuevo)."""
    ahora = ahora or _ahora()
    if certificado is None or not _pareja(certificado, clave):
        return False
    try:
        certificado.verify_directly_issued_by(ca)
    except (ValueError, TypeError, InvalidSignature):
        return False
    nombres, usos = HOJAS[nombre]
    return (certificado.not_valid_before_utc <= ahora
            and certificado.not_valid_after_utc - ahora > dt.timedelta(days=MARGEN_DIAS)
            and _nombres(certificado) == nombres and _usos(certificado) == usos)


def nueva_ca(ahora=None):
    ahora = ahora or _ahora()
    clave = ec.generate_private_key(ec.SECP256R1())
    certificado = (
        x509.CertificateBuilder()
        .subject_name(_nombre(NOMBRE_CA)).issuer_name(_nombre(NOMBRE_CA))
        .public_key(clave.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(ahora - dt.timedelta(minutes=5)).not_valid_after(ahora + dt.timedelta(days=CA_DIAS))
        # solo firma certificados, y no otras autoridades
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
                                     encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(clave.public_key()), critical=False)
        .sign(clave, hashes.SHA256())
    )
    return certificado, clave


def nueva_hoja(nombre, ca, clave_ca, ahora=None):
    ahora = ahora or _ahora()
    nombres, usos = HOJAS[nombre]
    clave = ec.generate_private_key(ec.SECP256R1())
    # nunca más allá de la autoridad que lo firma
    hasta = min(ahora + dt.timedelta(days=HOJA_DIAS), ca.not_valid_after_utc)
    certificado = (
        x509.CertificateBuilder()
        .subject_name(_nombre(nombre)).issuer_name(ca.subject)
        .public_key(clave.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(ahora - dt.timedelta(minutes=5)).not_valid_after(hasta)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                     crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage(usos), critical=False)
        .add_extension(x509.SubjectAlternativeName(nombres), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(clave.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.public_key()), critical=False)
        .sign(clave_ca, hashes.SHA256())
    )
    return certificado, clave


def _pem(certificado):
    return certificado.public_bytes(serialization.Encoding.PEM)


def _pem_clave(clave):
    return clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption())


def _escribe(ruta, datos, modo, usuario=0, grupo=0):
    """De una vez: en un temporal de la misma carpeta (solo para su dueño) que sustituye al fichero. Un corte a medias
    deja el de antes. El temporal ya lleva su dueño y sus permisos: la web y el proxy, en marcha, pueden leer el fichero
    desde el primer momento (con los de mkstemp, una clave nueva sería solo de root hasta el final)."""
    descriptor, temporal = tempfile.mkstemp(dir=ruta.parent, prefix=f'.{ruta.name}.')
    try:
        with os.fdopen(descriptor, 'wb') as fichero:
            fichero.write(datos)
            fichero.flush()
            os.fsync(fichero.fileno())
            if os.geteuid() == 0:
                os.fchown(fichero.fileno(), usuario, grupo)
            os.fchmod(fichero.fileno(), modo)
        os.replace(temporal, ruta)
    except BaseException:
        Path(temporal).unlink(missing_ok=True)
        raise


def _permisos(ruta, modo, usuario=0, grupo=0):
    """Dueño (si se lanza como root: en el servidor, actualizar.sh) y permisos, cada vez: también si alguien los
    cambió a mano."""
    if os.geteuid() == 0:
        os.chown(ruta, usuario, grupo)
    os.chmod(ruta, modo)


def prepara(carpeta, ahora=None):
    """Deja la carpeta al día. Devuelve {nombre: (nuevo, caduca)} de la autoridad, web y proxy: nuevo si se ha hecho
    ahora (o, en web y proxy, si ha cambiado algo de lo que leen)."""
    ahora = ahora or _ahora()
    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    _permisos(carpeta, 0o700)
    salida = {}
    ca, clave_ca = _lee_certificado(carpeta / 'ca.crt'), _lee_clave(carpeta / 'ca.key')
    nueva = not ca_vale(ca, clave_ca, ahora)
    if nueva:
        ca, clave_ca = nueva_ca(ahora)
        # primero la clave: si se corta entre las dos, la próxima vez no hacen pareja y se hace otra
        _escribe(carpeta / 'ca.key', _pem_clave(clave_ca), 0o600)
        _escribe(carpeta / 'ca.crt', _pem(ca), 0o644)
    _permisos(carpeta / 'ca.key', 0o600)
    _permisos(carpeta / 'ca.crt', 0o644)
    salida['autoridad'] = (nueva, ca.not_valid_after_utc)
    # la clave de web, solo para el usuario de la aplicación; la del proxy, para el grupo de nginx (como certs/)
    for nombre, usuario, grupo, modo in (('web', USUARIO_WEB, 0, 0o400), ('proxy', 0, GRUPO_PROXY, 0o440)):
        sub = carpeta / nombre
        sub.mkdir(exist_ok=True)
        _permisos(sub, 0o755)
        crt, key = sub / f'{nombre}.crt', sub / f'{nombre}.key'
        certificado, clave = _lee_certificado(crt), _lee_clave(key)
        nuevo = not hoja_vale(nombre, certificado, clave, ca, ahora)
        if nuevo:
            certificado, clave = nueva_hoja(nombre, ca, clave_ca, ahora)
            _escribe(key, _pem_clave(clave), modo, usuario, grupo)
            _escribe(crt, _pem(certificado), 0o644)
        if not (sub / 'ca.crt').is_file() or (sub / 'ca.crt').read_bytes() != _pem(ca):
            _escribe(sub / 'ca.crt', _pem(ca), 0o644)
            nuevo = True
        _permisos(key, modo, usuario, grupo)
        _permisos(crt, 0o644)
        _permisos(sub / 'ca.crt', 0o644)
        salida[nombre] = (nuevo, certificado.not_valid_after_utc)
    return salida
