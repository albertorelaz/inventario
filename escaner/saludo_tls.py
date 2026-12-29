"""
El saludo TLS de lo que lee el escáner (las webs, escaner/webs.py; los certificados, escaner/sondas.certificado; la
identificación de servicios, escaner/servicios.py), en el servidor central y en la sonda: primero como un navegador de
hoy (moderno: TLS 1.2 o más, los cifrados de siempre de OpenSSL) y, solo si ese saludo no sale por lo que pide el otro
lado (un TLS 1.0, una clave DH pequeña, un certificado con una firma o una clave que ya no se aceptan, una
renegociación de antes), una vez más con lo de antes (antiguo: desde TLS 1.0, con cualquier cifrado, @SECLEVEL=0).

Por qué no es peligroso: no se comprueba el certificado ni su nombre (no se confía en nada de lo que llega), no se
manda nada que no pueda ver cualquiera (un GET sin cookies ni credenciales, o solo el saludo) y lo que se lee es lo que
enseña a cualquiera que se conecte. Lo débil es la conexión: alguien en medio podría leer o cambiar lo que viaja, y lo
que viaja es esa página pública. El equipo queda marcado «Cifrado débil» (con el protocolo y el cifrado), que es lo que
hay que arreglar en él.

Sin Django: lo usa también la sonda remota.
"""
import ssl

# lo que dice OpenSSL cuando lo que contesta no es TLS (o no contesta nada): ahí no hay saludo que repetir
NO_ES_TLS = ('WRONG_VERSION_NUMBER', 'PACKET_LENGTH_TOO_LONG', 'RECORD_LENGTH_MISMATCH', 'UNEXPECTED_EOF',
             'RECORD_LAYER_FAILURE', 'HTTP_REQUEST', 'UNEXPECTED_RECORD', 'EOF')
# ni cuando pide un certificado de cliente (no se manda ninguno, con ningún saludo)
PIDE_CERTIFICADO = ('CERTIFICATE_REQUIRED', 'PEER_DID_NOT_RETURN_A_CERTIFICATE')
LARGO = 100         # el texto de cifrado_de


def _sin_comprobar(contexto, alpn):
    contexto.check_hostname = False
    contexto.verify_mode = ssl.CERT_NONE
    if alpn:
        contexto.set_alpn_protocols(['http/1.1'])
    return contexto


def moderno(alpn=False):
    """El de siempre: TLS 1.2 o más, sin comprobar el certificado ni su nombre (no se le manda nada que no pueda ver
    cualquiera y solo se lee lo que enseña). alpn: que hable HTTP/1.1 (las webs)."""
    return _sin_comprobar(ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), alpn)


def antiguo(alpn=False):
    """El de un equipo viejo: desde TLS 1.0 (lo más bajo que deje OpenSSL), cualquier cifrado (@SECLEVEL=0: también
    una clave DH pequeña o un certificado con SHA-1) y la renegociación de antes. Solo para leer, después de que el
    moderno no salga (vale_el_antiguo)."""
    contexto = _sin_comprobar(ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), alpn)
    try:
        contexto.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
        contexto.set_ciphers('ALL:@SECLEVEL=0')
    except (ValueError, ssl.SSLError):
        pass
    contexto.options |= getattr(ssl, 'OP_LEGACY_SERVER_CONNECT', 0)
    return contexto


def vale_el_antiguo(error):
    """¿Se repite el saludo con el antiguo? Solo si el moderno no ha salido por algo del TLS (ssl.SSLError) que no es
    que lo de enfrente no hable TLS ni que pida un certificado de cliente. Un tiempo de espera, una conexión rechazada o
    cortada, no: eso no lo arregla otro saludo."""
    if not isinstance(error, ssl.SSLError) or isinstance(error, (ssl.SSLZeroReturnError, ssl.SSLEOFError)):
        return False
    razon = str(error.reason or error).upper()
    return not any(n in razon for n in (*NO_ES_TLS, *PIDE_CERTIFICADO))


def cifrado_de(tls):
    """«TLSv1 · ECDHE-RSA-AES256-SHA»: el protocolo y el cifrado de una conexión TLS ya saludada ('' si no se sabe)."""
    try:
        protocolo = tls.version() or ''
        cifrado = (tls.cipher() or ('',))[0] or ''
    except (OSError, ValueError, AttributeError):
        return ''
    texto = ' · '.join(p for p in (str(protocolo), str(cifrado)) if p)
    return ''.join(c for c in texto if c.isprintable())[:LARGO]
