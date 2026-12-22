"""
La lectura de los clústeres de virtualización por la API de su hipervisor, solo para leer: Proxmox VE (proxmox.py, con
un token de API) y VMware vCenter (vcenter.py, con un usuario y su contraseña). Un ESXi suelto no tiene esa API: solo
se lee a través de su vCenter.

- acceso.py: cómo se entra (Acceso, con el secreto fuera de su repr), los errores (ErrorHipervisor) y lo que se fía de
  lo que llega: JSON estricto, con tope de tamaño, y textos limpios y cortados.
- lectura.py: lo leído, igual para las dos (Lectura: los hosts y las máquinas virtuales, con su CPU, su memoria, su
  disco, sus MACs y si está encendida).
- aplica.py: lo leído, al inventario (los hosts, a sus máquinas físicas; cada virtual, a la suya; las nuevas, a la
  cola de equipos descubiertos), firmado en el historial; o, simulando, lo que cambiaría.
- ronda.py: los clústeres con un perfil de acceso de hipervisor, en la misma ronda que la lectura SNMP (manage.py
  lee_snmp).

Todo lo que sale pasa por escaner/api_https.py: HTTPS con el certificado comprobado (la cadena del sistema o la huella
SHA-256 del perfil), sin seguir redirecciones, con espera, plazo y tope de tamaño.
"""
