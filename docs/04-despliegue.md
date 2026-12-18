# 4. Despliegue paso a paso

!!! note "Borrador"
    Capítulo en construcción. Para la chuleta rápida de comandos, consulta el [README principal](https://github.com/Canx/school-llm-cluster/blob/main/README.es.md).

## Antes de empezar

- Elección del servidor central (VM Linux o PC modesto siempre encendido).
- Acceso SSH con clave pública a los equipos candidatos (evitar contraseñas a mano).
- Checklist rápido de respaldo de `.env`, `nodes.json` y `config.yaml`.

## 1. Preparar el servidor central

- Ejecución de `./install.sh` y revisión de lo que genera (`.env`, claves, contenedores).
- Primer acceso al panel `/ui` y comprobación de `./llmctl status`.

## 2. Descubrir y aprovisionar nodos

- Uso de `scan-candidates` para decidir qué PCs merecen entrar y con qué perfil de modelo.
- Diferencia entre aprovisionar un equipo con GPU y uno solo CPU.
- Qué toca exactamente `./llmctl nodes provision` en systemd.

## 3. Distribuir modelos sin saturar Internet

- Descargar una sola vez y replicar por la LAN Gigabit con `./llmctl models distribute`.
- Consejos prácticos: hacerlo fuera de horario pico o por bloques de aulas.

## 4. Primer test de verificación y actualización

- Comprobación con una petición `curl` al endpoint `/v1/chat/completions`.
- Cómo mantener el servidor actualizado (`git pull`, `docker compose pull && docker compose up -d`) sin perder configuración ni base de datos.
