# IA Local para Centros Educativos

Guía práctica y abierta para diseñar, desplegar y aprovechar un **clúster de Inteligencia Artificial local** en un instituto o centro educativo usando [**school-llm-cluster**](https://github.com/Canx/school-llm-cluster) (LiteLLM + Ollama).

!!! info "Si solo quieres instalarlo rápido"
    La instalación en 3 pasos y la referencia de comandos de `./llmctl` están en el [README principal del repositorio](https://github.com/Canx/school-llm-cluster/blob/main/README.es.md). Esta guía cubre el **por qué**, las **decisiones de hardware y red**, los **casos de uso reales en el centro** y el encaje en **RGPD y gobernanza**.

## ¿A quién va dirigida?

- **Coordinadores TIC y responsables de red** que quieren ofrecer IA sin presupuesto extra ni sustos con los equipos del aula.
- **Equipos directivos** que necesitan valorar costes, privacidad, convivencia y encaje en el Plan Digital de Centro.
- **Profesorado de Secundaria, Bachillerato y FP** que busca ejemplos concretos de uso con alumnado y departamentos.

## Índice

1. [Por qué IA local en un centro](01-por-que-ia-local.md) — Privacidad, costes, soberanía y cómo plantearlo a dirección.
2. [Hardware y red real](02-hardware-y-red.md) — CPU, RAM, ancho de banda, GPU, VLANs y convivencia con el aula.
3. [Arquitectura del clúster](03-arquitectura.md) — Cómo encajan LiteLLM, PostgreSQL, `node-sync` y Ollama.
4. [Despliegue paso a paso](04-despliegue.md) — Puesta en marcha comentada, SSH y distribución de modelos por LAN.
5. [Casos de uso en el instituto](05-casos-de-uso.md) — Chat interno, FP, Moodle/Aules y apoyo a departamentos.
6. [Claves, cuotas y nube híbrida](06-gestion-y-nube.md) — Organización en `/ui`, límites de uso y respaldo en la nube.
7. [Gobernanza y RGPD](07-gobernanza-rgpd.md) — Plan Digital, normas de uso, límites con alumnado y privacidad.
8. [Resolución de problemas](08-problemas.md) — Fallos frecuentes en redes y aulas reales, y cómo diagnosticarlos.

---

## Licencia y contribuciones

- El **código** de `school-llm-cluster` se distribuye bajo licencia [MIT](https://github.com/Canx/school-llm-cluster/blob/main/LICENSE).
- El **texto de esta guía** se distribuye bajo licencia **Creative Commons Reconocimiento-NoComercial-CompartirIgual 4.0 Internacional (CC BY-NC-SA 4.0)**.

¿Has detectado un error o quieres aportar la experiencia de tu centro? Abre una *issue* o una *pull request* en [GitHub](https://github.com/Canx/school-llm-cluster).
