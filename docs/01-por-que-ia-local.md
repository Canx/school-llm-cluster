# 1. Por qué IA local en un centro

## El problema actual en los institutos

En casi cualquier instituto hoy ocurren tres cosas a la vez:

1. **Uso disperso e invisible:** buena parte del profesorado y del alumnado ya usa ChatGPT, Gemini o Claude a diario, cada uno desde su cuenta personal gratuita.
2. **Fricción con la privacidad y el RGPD:** en cuanto alguien quiere corregir un borrador de examen, adaptar una actividad para un alumno con NEAE o revisar una entrega real, aparecen las dudas legítimas sobre si esos datos pueden salir a servidores de terceros.
3. **Presupuesto incompatible con licencias por usuario:** pagar 20 €/mes por docente (y ni hablar de cientos de alumnos) es inviable en un centro público.

Mientras tanto, ese mismo instituto suele tener **decenas de ordenadores de 16, 32 o incluso 64 GB de RAM** en aulas de informática, departamentos, talleres de FP o seminarios que pasan la mayor parte de la jornada escolar al 5 % de uso.

## Qué resuelve (y qué no) un clúster local

Conviene ser honesto desde el primer día, tanto contigo mismo como con el claustro:

| Qué sí hace muy bien | Qué no sustituye |
| :--- | :--- |
| **Privacidad en LAN:** las conversaciones, exámenes, adaptaciones y código no salen de la red del centro. | **Modelos frontera gigantes:** un modelo local de 8B–35B no iguala siempre a los mejores modelos de pago en razonamiento extremo o investigación compleja. |
| **Coste cero en tokens:** aprovechas hardware ya amortizado, sin facturas mensuales variables. | **Milagros en hardware antiguo:** un PC de 8 GB de RAM y 10 años no va a mover un modelo moderno con soltura. |
| **Una sola puerta de entrada:** cualquier herramienta compatible con OpenAI (chat web, VS Code, Moodle, EvaPocket) se conecta a la misma URL interna. | **Criterio docente:** una IA local sigue pudiendo equivocarse o inventar datos (*alucinaciones*); la revisión humana sigue siendo obligatoria. |
| **Control real:** claves virtuales por departamento o aula, límites de peticiones y posibilidad de cortar el acceso en un examen. | **Infraestructura crítica 24/7:** si los nodos son PCs de aulas que se apagan por la tarde, el servicio es elástico y acompaña el horario del centro. |

!!! tip "No es todo o nada"
    Si en momentos puntuales un departamento necesita un modelo en la nube (Gemini, OpenAI, Anthropic…), puedes añadirlo desde el mismo panel `/ui` y restringirlo a ciertas claves con tope de gasto. Lo vemos en [Claves, cuotas y nube híbrida](06-gestion-y-nube.md).

## Cómo plantearlo al equipo directivo

A un equipo directivo rara vez le convencen los detalles de Docker o de Ollama; le convencen el **riesgo bajo**, el **coste cero** y el **control**. Un buen planteamiento cabe en media página:

- **Coste directo:** 0 € en licencias y 0 € en compra inicial (se reutiliza un servidor o máquina virtual Linux existente y PCs que ya están en el centro).
- **Reversibilidad total:** no se formatea ningún equipo ni se sustituye el sistema operativo; si el piloto no convence, se detiene el servicio y el aula queda exactamente igual.
- **Privacidad por diseño:** los datos no salen de la red local del centro, ni se usan para entrenar modelos externos, ni requieren que el alumnado se cree cuentas en empresas privadas.
- **Impacto mínimo en el trabajo diario:** los equipos colaboradores ejecutan los modelos con la prioridad más baja del sistema (`Nice=19` y disco en modo `idle`), reservan 6 GB de RAM para el profesor y liberan memoria a los 5 minutos de inactividad.

### Empieza con un piloto pequeño

No intentes desplegar el clúster en 40 ordenadores la primera semana. Una receta que funciona mucho mejor:

1. **Semana 1:** levanta el servidor central y añade **2 o 3 equipos** de un departamento o de tu propia aula.
2. **Semana 2:** conecta un primer caso de uso real (por ejemplo, Open WebUI para un par de compañeros de confianza o VS Code en un grupo de FP).
3. **Semana 3–4:** revisa tiempos de respuesta, si algún PC ha notado lentitud y qué modelo resulta más cómodo.
4. **A partir de ahí:** incorpora más aulas poco a poco y abre claves virtuales al resto de departamentos.
