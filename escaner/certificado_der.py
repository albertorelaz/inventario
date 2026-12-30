"""
Un certificado en DER que llega de la red (el que enseña un puerto TLS: escaner/certificados.py, nombres.py,
huellas_web.py y servicios.py), leído con cryptography sin que se queje ni falle por lo que no cumple el RFC 5280 pero
se ve en la red: un nº de serie que no es positivo (cero o negativo, el de algunos equipos y de algunas CA hechas a
mano). De ese cryptography avisa al cargarlo (CryptographyDeprecationWarning) y dice que dejará de cargarlo: entonces
ese certificado no saldría en Certificados, ni sus nombres, ni lo que dice de qué es la web.

Así que carga() lo carga desde una copia con un nº de serie que sí es positivo, con el mismo largo, y serie() da el de
verdad, leído del DER que ha llegado. Todo lo demás es lo suyo, leído por cryptography: el certificado no se comprueba
(no se confía en él: solo se lee), así que la firma de la copia, que ya no casa, no cambia nada. La huella se saca
siempre del DER que ha llegado, no de la copia.

Del DER solo se lee la cabecera del principio (RFC 5280, 4.1): Certificate ::= SEQUENCE { tbsCertificate SEQUENCE {
[0] version OPTIONAL, serialNumber INTEGER, ... }, ... }. Lo que no se entiende se deja tal cual, para que cryptography
diga lo que diga de ello. Sin Django: lo usa también la sonda remota.
"""
SECUENCIA, VERSION, ENTERO = 0x30, 0xA0, 0x02


def _cabecera(der, i):
    """(etiqueta, dónde empieza el contenido, su largo) de lo que empieza en der[i], o None si no se entiende."""
    if i + 2 > len(der):
        return None
    etiqueta, largo, inicio = der[i], der[i + 1], i + 2
    if largo & 0x80:
        n = largo & 0x7F
        if not 1 <= n <= 4 or inicio + n > len(der):
            return None
        largo, inicio = int.from_bytes(der[inicio:inicio + n], 'big'), inicio + n
    if inicio + largo > len(der):
        return None
    return etiqueta, inicio, largo


def _donde_serie(der):
    """(inicio, fin) del contenido de su nº de serie (los bytes del entero), o None si no se encuentra."""
    i = 0
    for _ in ('Certificate', 'tbsCertificate'):
        cabecera = _cabecera(der, i)
        if cabecera is None or cabecera[0] != SECUENCIA:
            return None
        i = cabecera[1]
    cabecera = _cabecera(der, i)
    if cabecera is not None and cabecera[0] == VERSION:
        i = cabecera[1] + cabecera[2]
        cabecera = _cabecera(der, i)
    if cabecera is None or cabecera[0] != ENTERO or cabecera[2] == 0:
        return None
    return cabecera[1], cabecera[1] + cabecera[2]


def serie(der):
    """El nº de serie de un certificado en DER, tal cual (también uno cero o negativo), o None si no se encuentra."""
    der = bytes(der or b'')
    donde = _donde_serie(der)
    return None if donde is None else int.from_bytes(der[donde[0]:donde[1]], 'big', signed=True)


def serie_hex(der):
    """El nº de serie en hexadecimal, en mayúsculas ('' si no se encuentra): el de uno positivo, sin ceros delante
    (como siempre); el de uno que no lo es, sus bytes tal cual («00», «FF»: como lo enseñan los navegadores)."""
    der = bytes(der or b'')
    donde = _donde_serie(der)
    if donde is None:
        return ''
    contenido = der[donde[0]:donde[1]]
    n = int.from_bytes(contenido, 'big', signed=True)
    return format(n, 'X') if n > 0 else contenido.hex().upper()


def carga(der):
    """El cryptography.x509.Certificate de un certificado en DER que llega de la red: como
    x509.load_der_x509_certificate (ValueError si no se entiende), pero el de uno con un nº de serie que no es positivo
    sale de una copia con uno que sí (1 y ceros detrás, del mismo largo; ver el principio del módulo): su
    serial_number no es el suyo (ese, serie())."""
    from cryptography import x509
    der = bytes(der)
    donde = _donde_serie(der)
    if donde is not None:
        inicio, fin = donde
        if int.from_bytes(der[inicio:fin], 'big', signed=True) <= 0:
            der = der[:inicio] + b'\x01' + b'\x00' * (fin - inicio - 1) + der[fin:]
    return x509.load_der_x509_certificate(der)
