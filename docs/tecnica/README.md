# Documentación técnica

Cómo está hecho el inventario por dentro: de qué piezas se compone, cómo está desplegado, cómo guarda los datos, qué
hace cada parte y cómo lo hace, cómo se protege y cómo se mantiene. Es para quien tiene que entenderlo o decidir sobre
él (dirección, responsables de sistemas y de seguridad) y para quien lo vaya a mantener.

Lo que se hace con el inventario día a día (dar de alta una máquina, importar un Excel, revisar un aviso) está en la
[guía de uso](../guia/README.md), y el bastionado del servidor, con todo detalle, en
[Bastionado del servidor](../bastionado.md). Aquí se cuenta el porqué y el cómo, y se enlaza allí lo demás.

Cada apartado se lee por separado y empieza por lo esencial. Los esquemas están hechos con Mermaid: GitHub los dibuja
solos al abrir cada fichero.

## Cómo está organizada

```mermaid
flowchart LR
    resumen["1 · Resumen<br/>para dirección"]
    subgraph montaje["Cómo está montado"]
        arquitectura["2 · Arquitectura<br/>general"]
        despliegue["3 · Cómo está<br/>desplegado"]
        modelo["4 · Modelo<br/>de datos"]
    end
    subgraph funcionamiento["Cómo funciona"]
        piezas["5 · Qué hace<br/>cada pieza"]
    end
    subgraph garantias["Cómo se protege y se cuida"]
        seguridad["6 · Seguridad"]
        operacion["7 · Operación"]
        desarrollo["8 · Desarrollo<br/>y calidad"]
    end
    limites["9 · Limitaciones y<br/>próximos pasos"]
    glosario["10 · Glosario"]

    resumen --> arquitectura
    arquitectura --> despliegue
    arquitectura --> modelo
    modelo --> piezas
    despliegue --> operacion
    piezas --> seguridad
    seguridad --> desarrollo
    operacion --> limites
    desarrollo --> limites
    limites -.-> glosario

    classDef dir fill:#E8F0FE,stroke:#3B6FD8,color:#0B1F44
    classDef tec fill:#E6F4EA,stroke:#2E7D32,color:#0B2E13
    classDef otro fill:#F1F3F4,stroke:#5F6368,color:#202124
    class resumen,limites dir
    class arquitectura,despliegue,modelo,piezas,seguridad,operacion,desarrollo tec
    class glosario otro
```

Para una explicación de media hora basta con el [resumen](01-resumen.md), el esquema general de la
[arquitectura](02-arquitectura.md#el-esquema-general), las [capas de seguridad](06-seguridad.md#las-capas) y las
[limitaciones](09-limitaciones.md). Para entrar en detalle, el orden de la tabla.

## Los apartados

| Apartado | Qué cuenta |
|---|---|
| [1. Resumen para dirección](01-resumen.md) | Qué es, qué problema resuelve y qué no hace; por qué una aplicación propia; en qué punto está y qué cuesta mantenerla |
| [2. Arquitectura general](02-arquitectura.md) | Las siete piezas (contenedores) y cómo se hablan; qué lleva el navegador; con qué se conecta fuera; por qué está separado así |
| [3. Cómo está desplegado](03-despliegue.md) | El servidor y su carpeta; de dónde salen las imágenes y cómo se comprueban; puertos, secretos, actualización y copias |
| [4. Modelo de datos](04-modelo-de-datos.md) | Las 50 tablas, por áreas y con sus relaciones; las reglas que pone la base de datos; el historial, los campos personalizados y los datos personales |
| [5. Qué hace cada pieza](05-piezas.md) | Once partes de la aplicación, cada una con qué hace, cómo lo hace y dónde está en el código |
| [6. Seguridad](06-seguridad.md) | De qué se protege, las capas, las cuentas y permisos, el cifrado, la red en solo lectura, los exámenes y el ENS |
| [7. Operación](07-operacion.md) | Qué se ejecuta solo y cuándo, qué se hace a mano, cómo se actualiza y se vuelve atrás, cómo se ve que va bien y qué hacer si falla |
| [8. Desarrollo y calidad](08-desarrollo.md) | El código, las pruebas, el pipeline, cómo se trabaja, el uso de un asistente de IA y cómo se mantiene |
| [9. Limitaciones y próximos pasos](09-limitaciones.md) | Lo que no hace o no hace todavía, los riesgos conocidos y el orden de lo siguiente |
| [10. Glosario](10-glosario.md) | Los términos de red, de la aplicación, del servidor, de seguridad y de desarrollo |

## Lo que no está aquí

Ningún dato de ninguna organización: ni nombres, ni direcciones, ni cuentas. Las IPs de los ejemplos son de los
rangos reservados para documentación (192.0.2.0/24 y 198.51.100.0/24). Lo propio de cada instalación (el nombre del
servidor, sus IPs, sus claves) está en su `.env` y en Ajustes, nunca en el repositorio.
