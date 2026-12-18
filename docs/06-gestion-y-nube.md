# 6. Claves, cuotas y nube híbrida

El panel web de LiteLLM (`http://<ip-del-servidor>:4000/ui`) es lo que convierte un conjunto de PCs con Ollama en un **servicio administrable** para un centro entero.

## Cómo organizar las API keys en `/ui`

La regla más importante es sencilla: **nunca repartas la `LITELLM_MASTER_KEY` ni uses una única clave para todo el instituto.**

En su lugar, crea **claves virtuales** con una nomenclatura clara por departamento, aula o aplicación:

| Ejemplo de clave / alias | Modelos permitidos | Cuota orientativa | Por qué separarla |
| :--- | :--- | :--- | :--- |
| `openwebui-profesorado` | `qwen-lite`, `qwen4` | Holgada | Acceso completo para el claustro. |
| `openwebui-alumnado` | `qwen-lite` | Moderada (RPM) | Evita que el alumnado sature los nodos grandes. |
| `vscode-aula-inf1` | `qwen-lite` | Moderada | Permite desactivarla en bloque durante exámenes. |
| `dep-orientacion` | `qwen4` | Holgada | Aísla su consumo y permite auditar uso. |
| `moodle-evapocket` | `qwen4`, `qwen-lite` | Holgada | Separada para poder rotarla sin romper el chat web. |

Si un alumno sube una clave de aula por accidente a un repositorio público, **la revocas en `/ui` y generas otra en 10 segundos** sin afectar a ningún otro departamento.

## Límites de uso (RPM / TPM) y *timeouts*

- **RPM (peticiones por minuto):** imprescindible en claves de aula. Impide que un script en bucle infinito (o 30 alumnos pulsando *Enviar* a la vez en una prueba) bloquee el clúster entero.
- **TPM (tokens por minuto):** útil si algún usuario pega documentos enormes de golpe.
- **`REQUEST_TIMEOUT`:** en `.env` viene a **600 segundos** por defecto. En PCs solo CPU con modelos grandes es normal que una respuesta larga tarde más que en la nube; no conviene bajarlo demasiado (por ejemplo a 30 s) o cortarás peticiones válidas.
- **Separar modelos por velocidad:** usa `qwen-lite` como opción por defecto en chats interactivos y reserva `qwen4` para tareas donde la calidad justifique esperar unos segundos más.

## Modo híbrido: combinar modelos locales y en la nube

No hace falta elegir entre «100 % local» y «100 % nube». Desde `/ui` (*Models → Add Model*) puedes dar de alta un proveedor externo (Gemini, OpenAI, Anthropic…) **sin tocar la configuración del clúster ni de los clientes**:

1. **Acceso restringido:** asigna el modelo externo **solo** a las claves virtuales autorizadas (por ejemplo, profesorado o dirección), nunca a la clave abierta de alumnado.
2. **Tope de gasto (*Max Budget*):** configura un límite mensual por clave (p. ej. 5 € o 10 €) con reinicio automático para evitar sorpresas en la factura.
3. **Transparencia con el usuario:** ponle un nombre inequívoco (por ejemplo, `cloud-gemini` o `externo-gpt`) para que quien lo elija sepa en todo momento que **esa conversación sí sale a Internet** y que no debe incluir datos personales ni de menores.

## Monitorización básica

No necesitas montar un Grafana gigante para empezar, pero conviene echar un vistazo de vez en cuando:

- **Desde terminal:** `./llmctl status` te muestra de un vistazo qué nodos están encendidos, qué modelo tienen cargado y cuántos *deployments* activos tiene LiteLLM.
- **Desde `/ui`:** pestaña *Usage* para ver qué claves, modelos y franjas horarias concentran la carga (muy útil para justificar si conviene añadir 2 PCs más o pasar un aula a `qwen-lite`).
- **Para centros con Prometheus/Grafana:** LiteLLM expone `/metrics/` (protegido con `Authorization: Bearer <KEY>`), incluyendo métricas como `litellm_in_flight_requests` (peticiones en curso) y `litellm_deployment_state` (estado de cada nodo).
