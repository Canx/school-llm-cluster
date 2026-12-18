# 5. Casos de uso en el instituto

Montar el clúster es la parte fácil; el valor real aparece cuando el profesorado y el alumnado lo usan en su día a día sin fricción. Todos estos ejemplos comparten exactamente la misma configuración base:

- **Base URL:** `http://<ip-del-servidor>:4000/v1`
- **API Key:** una clave virtual creada en `/ui` (específica para esa aplicación, aula o departamento).
- **Modelo:** el alias público que quieras exponer (p. ej. `qwen-lite` o `qwen4`).

## 1. Chat privado para el centro (Open WebUI / LibreChat)

Para la mayoría del profesorado (y para alumnado que no programa), la mejor puerta de entrada es una interfaz web tipo ChatGPT alojada en el propio servidor.

- **Open WebUI** o **LibreChat** se conectan indicando `OPENAI_API_BASE_URL=http://<ip-del-servidor>:4000/v1` y la API key correspondiente.
- **Separación profesorado / alumnado:** en lugar de dar a todos el mismo acceso, crea grupos o instancias separadas con claves distintas (por ejemplo, alumnado solo con `qwen-lite` y cuota moderada; profesorado con acceso también a `qwen4`).
- **Asistentes preconfigurados (*system prompts*):** puedes preparar *presets* listos para usar: *«Revisor de redacción»*, *«Adaptador a lectura fácil»*, *«Traductor de circulares a inglés/valenciano/francés»* o *«Tutor de matemáticas que da pistas sin dar la solución»*.

## 2. Programación en ESO, Bachillerato y FP

En ciclos formativos (SMR, DAM, DAW, ASIR) y optativas de programación de Bachillerato/ESO, el clúster encaja de maravilla con **VS Code** y extensiones compatibles con OpenAI:

- **Continue**, **Cline** o **Aider**: basta añadir un proveedor `OpenAI-compatible` apuntando a `http://<ip-del-servidor>:4000/v1`.
- **Enfoque didáctico:** funciona mucho mejor configurar el chat como **tutor que explica errores y propone pistas** que dejar autocompletado agresivo que escribe el ejercicio entero por el alumno.
- **Días de examen:** si cada aula de informática tiene su propia API key virtual en `/ui`, cortar el acceso durante una prueba práctica lleva **dos clics** (y volverlo a activar, otros dos), sin tocar el resto del instituto ni apagar el servidor.

## 3. Integración con Moodle / Aules

Al hablar la API estándar de OpenAI, el clúster se puede usar también para agilizar tareas docentes alrededor del aula virtual:

- **Plugins de Moodle** compatibles con endpoints OpenAI propios (resúmenes, generación de borradores de preguntas para cuestionarios, apoyo a la redacción).
- **Asistentes docentes externos conectados al clúster local**, como [**EvaPocket**](https://www.evagrade.com/) *(proyecto hermano para Windows, Linux y Android)*: permite al profesorado consultar entregas, generar rúbricas y preparar retroalimentación de Moodle/Aules directamente contra el clúster del instituto, manteniendo los datos dentro de la red local. Solo hay que configurar un proveedor *OpenAI-compatible* en *Ajustes → IA* con la Base URL, la API key de `/ui` y el nombre del modelo.

## 4. Apoyo a departamentos y tareas administrativas

Son los usos con mayor retorno inmediato porque **ahorran tiempo real** al profesorado sin requerir formación técnica:

- **Rúbricas y criterios de evaluación:** partir de un estándar o criterio LOMLOE y generar una primera tabla de 4 niveles de desempeño para ajustarla a mano.
- **Atención a la diversidad (DUA):** reescribir un enunciado en lectura fácil, dividir una tarea larga en pasos cortos, generar un glosario visual o preparar una versión de refuerzo y otra de ampliación.
- **Circulares y comunicaciones:** redactar avisos claros para familias y traducirlos a los idiomas presentes en el centro.
- **Actas y borradores:** ordenar notas sueltas de una reunión de departamento en un borrador estructurado.

!!! warning "Dos reglas que nunca cambian"
    1. **Revisión humana obligatoria:** la IA propone un borrador; el docente decide y firma.
    2. **Anonimiza por costumbre:** aunque la inferencia sea local, evita pegar nombres completos de alumnado, diagnósticos médicos o DNIs cuando puedes usar iniciales o «Alumno A».

## 5. Automatizaciones y proyectos avanzados

Cuando el clúster ya está rodado, abre la puerta a proyectos interdisciplinares muy potentes (especialmente en FP):

- **RAG con documentación del centro:** un asistente que responde dudas sobre el RRI/NOF, el calendario escolar, las normas de biblioteca o los procedimientos de secretaría (usando colecciones de documentos en Open WebUI o Nextcloud).
- **Flujos automatizados** con **n8n** o scripts de Python usando el cliente oficial `openai` apuntando a tu servidor interno.
- **Proyectos de fin de ciclo:** el alumnado puede construir aplicaciones reales con IA sin que el centro tenga que repartir tarjetas de crédito ni claves de pago.
