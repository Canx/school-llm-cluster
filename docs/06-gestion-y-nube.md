# 6. Claves, cuotas y nube híbrida

!!! note "Borrador"
    Capítulo en construcción.

## Cómo organizar las API keys en `/ui`

- Por departamento, por aula, por aplicación (Open WebUI, VS Code, Moodle) o por proyecto.
- Por qué conviene **no** repartir nunca la clave maestra ni una única clave compartida para todo el centro.
- Rotación rápida y revocación si una clave se filtra (por ejemplo, en un repo de un alumno).

## Límites de uso (RPM / TPM) y presupuesto

- Cómo evitar que un bucle o una práctica de 30 alumnos sature el clúster.
- Separar modelos rápidos (para aulas) de modelos pesados (para profesorado o tareas batch).

## Modo híbrido: combinar modelos locales y en la nube

- Cuándo tiene sentido añadir un proveedor externo (Gemini, OpenAI, Anthropic…) desde `/ui`.
- Cómo restringir el acceso a modelos de pago solo a ciertas claves y con tope de gasto mensual.
- Regla de privacidad: avisar claramente al usuario cuando elige un modelo externo frente a uno local.

## Monitorización básica

- Qué mirar en `/ui` y en el endpoint `/metrics/` de Prometheus (peticiones en curso, estado de nodos, latencias).
