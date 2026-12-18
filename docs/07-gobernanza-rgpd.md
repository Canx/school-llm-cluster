# 7. Gobernanza y RGPD

!!! note "Aviso"
    Este capítulo recoge buenas prácticas técnicas y organizativas orientadas a centros educativos. No sustituye el criterio del Delegado de Protección de Datos (DPD) de tu Administración educativa ni las instrucciones específicas de tu Consejería/Conselleria.

## Qué cambia al ejecutar la IA en local

Desde el punto de vista de protección de datos, pasar de una cuenta gratuita en la nube a un clúster local elimina de golpe los tres riesgos más delicados:

- **No hay cesión a terceros ni transferencias internacionales:** los *prompts* y respuestas no salen de la red interna del centro.
- **No se entrenan modelos externos** con exámenes, trabajos ni entregas del alumnado.
- **No exige crear cuentas de menores** en empresas privadas ni aceptar condiciones de uso comerciales.

## Qué *sí* sigue aplicando aunque sea local

Que los datos estén dentro del instituto **no significa barra libre**. Conviene cuidar cuatro puntos básicos:

1. **Minimización de datos:** aunque la red sea local, evita introducir datos personales identificativos o especialmente protegidos (informes médicos, dictámenes completos, nombres y apellidos) cuando no son necesarios para la tarea.
2. **Seguridad del servidor y de la base de datos:** protege el acceso SSH al servidor central, guarda `.env` con permisos restrictivos (`chmod 600 .env`) y restringe el puerto `11434` de Ollama para que solo responda al servidor LiteLLM.
3. **Logs e historiales:** tanto LiteLLM como interfaces tipo Open WebUI pueden guardar registros de peticiones o historiales de chat. Revisa qué se almacena, quién tiene rol de administrador y define un **plazo de retención / borrado periódico** (por ejemplo, al final de cada trimestre o curso).
4. **Separación clara en modo híbrido:** si habilitas algún modelo externo en la nube, comunícalo explícitamente y prohíbe introducir datos de alumnado o documentos internos en ese modelo.

## Encaje en el Plan Digital de Centro (PDC) y NOF/RRI

No hace falta redactar un reglamento de 40 páginas; un anexo breve y claro en el Plan Digital de Centro suele bastar:

- **Finalidad:** herramienta de apoyo pedagógico y organizativo para la comunidad educativa.
- **Alcance:** quién puede usarlo (profesorado, etapas/ciclos autorizados) y qué aplicaciones oficiales están conectadas.
- **Responsable técnico:** quién administra las claves virtuales, las actualizaciones y la retirada de acceso.
- **Revisión anual:** valorar al final de curso si se amplía, se ajusta o se retira según el uso real.

## Normas sencillas para el aula

Para que el uso con alumnado funcione bien desde el principio, suelen bastar cuatro reglas fáciles de recordar:

- **Transparencia:** el alumnado debe indicar cuándo ha usado apoyo de IA en una entrega (y para qué: lluvia de ideas, corrección de estilo, explicación de un error).
- **Uso con intención pedagógica:** no es un buscador infalible ni un sustituto del estudio; hay que contrastar siempre lo que responde.
- **Integridad académica y evaluación:** no confíes en «detectores de IA» (tienen muchos falsos positivos). Combina entregas con defensa oral breve, trabajo guiado en aula o pruebas prácticas con la API key del aula desactivada.
- **No subir datos de otras personas:** prohibido introducir textos privados, calificaciones o información de compañeros o profesorado.
