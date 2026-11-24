# SNMP

**En construcción.** La lectura de switches y routers por SNMP ya funciona, pero de momento no guarda nada en el
inventario: sirve para comprobar qué se lee de un equipo. Lo demás (guardar lo leído y leer los equipos solos cada
cierto tiempo) llegará más adelante.

La aplicación solo lee (GET y GETBULK): nunca escribe nada en los equipos.

## Perfiles de acceso

En **Descubrimiento → Perfiles de acceso** se guarda cómo entra la aplicación a leer los equipos: SNMP v2c con su
comunidad, o SNMP v3 con su usuario, su autenticación y su cifrado; el puerto (161), la espera por intento (de 1 a 60
segundos) y los reintentos (hasta 10). Varios equipos comparten un perfil. Los ven los dos grupos; solo la
administración los crea, los cambia, los borra y los prueba.

- **La comunidad y las claves solo se escriben.** Se guardan cifradas y no se vuelven a enseñar: ni en la ficha, ni
  en la lista, ni en el historial (que dice cuándo se escribió cada una, sin su valor), ni en lo exportado. Al
  editar, dejarlas vacías deja las que había.
- **Se cifran con la clave del servidor**, `INVENTARIO_CLAVE_CIFRADO`, en el `.env`. Sin ella no se pueden guardar
  perfiles, y la lista y el formulario lo dicen. La copia de la base no lleva esa clave: guarda una copia del `.env`
  fuera del servidor. Si se pierde o cambia, lo guardado ya no se puede leer: la ficha de cada perfil lo dice y hay
  que volver a escribir sus claves (el resto del inventario no se pierde).
- **Lo que deja de usarse se borra.** Al pasar un perfil a SNMP v3 se borra su comunidad; a v2c, su usuario y lo de
  v3; y la clave de una autenticación o un cifrado que se pone en «Ninguno», también.
- Las API de vCenter/ESXi y de Proxmox se ven en el tipo, pero todavía no se pueden elegir.
- No se importan (las claves no van en un Excel) ni van en el Excel de todo el inventario (exporta_global): en otra
  instalación se crean a mano. Se exportan sin la comunidad ni las claves.

### Probar un perfil

En la ficha de un perfil, **Probar** (solo la administración) lee un equipo con él y enseña su nombre, su
descripción, su fabricante, su modelo, su nº de serie, su versión y cuántos puertos tiene. No guarda nada ni escribe en
el equipo: sirve para saber si el perfil vale para ese equipo antes de usarlo. Se escribe la IP o el nombre del
equipo, y se le mandan la comunidad o las claves del perfil (por eso solo lo puede hacer la administración).

- Se lee con la espera y los reintentos del perfil. La página se corta a los 60 segundos: si con ellos un equipo que
  no responde tardaría más en decirlo (por ejemplo, 30 segundos de espera y 1 reintento), la página lo avisa antes de
  probar. Para probarlo, baja la espera o los reintentos del perfil.
- **La comunidad o las claves van al equipo que escribas, sea cual sea**, en el puerto del perfil: con SNMP v2c la
  comunidad viaja sin cifrar, así que quien escribiera la dirección de un equipo suyo la vería llegar. Escribe solo
  equipos de tu red que conozcas (y, en ellos, la ACL que solo acepta la IP del servidor del inventario).
- Cuando las máquinas tengan su perfil de acceso, solo se podrán elegir las de ese perfil (y no un equipo cualquiera),
  y se leerán con una espera corta propia (3 segundos y 1 reintento), así que el «no responde» llegará siempre.
- Si falla, dice por qué, como abajo en [Si falla](#si-falla): no responde, la clave no es esa, el equipo no conoce ese
  usuario... Si falta la clave de cifrado del servidor, o las claves del perfil no se pueden leer con ella, lo dice y no
  manda nada.

## Probar un switch o un router

Para verlo todo (la tabla de MACs, los vecinos y la tabla ARP, además del sistema y los puertos), sin perfil: en el
servidor, en `/srv/inventario`, desde el contenedor del descubrimiento (que usa la red del servidor):

```
sudo docker compose exec descubrimiento python manage.py snmp 192.0.2.1
```

Con SNMP v2c pide la comunidad. Con SNMP v3:

```
sudo docker compose exec descubrimiento python manage.py snmp 192.0.2.1 --v3 --usuario lector --auth SHA --priv AES
```

y pide las claves de autenticación y de cifrado. La comunidad y las claves se escriben sin que se vean, así no quedan
en el historial de la consola.

| Opción | Para qué |
|---|---|
| `--v3` | SNMP v3. Sin ella, v2c con comunidad |
| `--usuario` | El usuario de SNMP v3 (obligatorio con `--v3`) |
| `--auth` | Autenticación de v3: MD5, SHA, SHA224, SHA256, SHA384 o SHA512 |
| `--priv` | Cifrado de v3: DES, 3DES, AES, AES192 o AES256 |
| `--puerto` | Si no es el 161 |
| `--sin-macs` | Sin la tabla de MACs, que en equipos grandes tarda |
| `--json` | Todo lo leído, en JSON |

El equipo tiene que dejar consultar por SNMP desde la IP del servidor (UDP, puerto 161).

## Qué enseña

- **El sistema**: nombre, descripción, fabricante, modelo, nº de serie, versión, ubicación y cuánto tiempo lleva
  encendido.
- **Los puertos**: su nombre, estado y velocidad, si son de acceso (con su VLAN) o troncales (con sus VLANs), cuántas
  MACs se ven en cada uno y su descripción.
- **La tabla de MACs**: cuántas hay.
- **Los vecinos** que anuncian por LLDP y CDP los equipos de al lado: en qué puerto está cada uno, con su nombre, su
  puerto y su IP. De dónde sale cada cable.
- **La tabla ARP** de un router o un switch de capa 3: cuántas entradas tiene.

Con `--json` sale todo lo leído, también cada MAC con su puerto y su VLAN y cada entrada ARP con su IP y su MAC (qué
IP tiene cada equipo, también en las redes que el escáner no ve por ARP). Si un equipo no tiene alguna de esas
tablas, esa parte sale vacía. Si no se ha podido leer la tabla de MACs de alguna VLAN, sale un aviso al final.

## Lo que hará con lo leído

Cuando el SNMP guarde lo que lee (aún no), lo pondrá en [Conexiones](categorias-y-menu.md) así:

- **La tabla de MACs** pasa a «MACs vistas» (origen SNMP): la que ya estaba (el mismo switch, puerto, MAC y VLAN) solo
  cambia cuándo se vio por última vez, y conserva su origen. El «visto por última vez» de cada puerto donde se ven
  MACs también se pone al día.
- **Los vecinos LLDP/CDP** pasan a «Enlaces». Cada vecino se busca por su nombre (sin mayúsculas, y también por el
  nombre corto: sw-core.example.org = sw-core); si se llama igual que varias máquinas, por la MAC de su chasis y luego
  por su IP de gestión. Si ningún camino da una sola máquina, no se reconoce y va a Equipos descubiertos, aunque esté
  en el inventario: allí se asocia a la buena y desde entonces se reconoce por su MAC.
  - Sin enlace apuntado, se crea uno con origen LLDP/CDP.
  - Si ya había uno al que solo le faltaban puertos, se le rellenan y conserva su origen (el apuntado a mano o por
    plantilla no lo borra la limpieza de 30 días).
  - Si lo apuntado a mano o por plantilla dice otra cosa (otro equipo u otro puerto), gana LLDP/CDP: se cambia, pasa a
    origen LLDP/CDP y queda un aviso en Avisos del escáner. El cambio, como todo lo que hace el SNMP, sale en el
    historial firmado por «SNMP».
  - Si el cable ha cambiado de sitio (el puerto estaba en un enlace de LLDP/CDP con otro equipo, o el vecino sale en
    otro puerto), el enlace se mueve; no se crea otro.
- **Equipos desconocidos**: una MAC que no es de ninguna máquina, vista en un puerto que no es enlace donde «a la vez»
  se ven tantas MACs como dice «MACs por puerto sin avisar» de los Ajustes, o menos, da un aviso (uno por MAC cada 7
  días, como los del escáner) y va a Equipos descubiertos. «A la vez» es lo visto en la última lectura del switch: lo
  de la última hora antes de lo más reciente que se ha visto en él, o de los «minutos entre consultas SNMP» si son
  menos. En un puerto con más MACs (un punto de acceso, un hipervisor, un switch sin gestión) no se avisa.

## Si falla

El error dice qué pasa:

- **No responde: ¿la IP, el puerto, la comunidad o un firewall?** En v2c, una comunidad equivocada no da error: el
  equipo simplemente no contesta.
- **La clave de autenticación no es esa**, **el equipo no conoce ese usuario**, **la clave de cifrado no es esa**,
  **el equipo no admite ese nivel de seguridad**: revisa los datos de SNMP v3 del equipo.
