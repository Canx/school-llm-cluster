# 4. Despliegue paso a paso

Esta página acompaña la instalación comentando las decisiones prácticas y los errores más comunes. Para la chuleta rápida de todos los subcomandos de `./llmctl`, consulta el [README principal](https://github.com/Canx/school-llm-cluster/blob/main/README.es.md).

## Antes de empezar

- **Servidor central:** una VM Linux (Debian/Ubuntu) o un PC modesto siempre encendido con **Docker**, **Docker Compose v2** y **Python 3**. Con 2–4 GB de RAM y 20 GB de disco sobra para el proxy y PostgreSQL *(si además vas a usar la caché central de Ollama para replicar modelos por LAN, reserva espacio suficiente para los modelos que quieras distribuir)*.
- **Dependencia opcional para escaneo/provisión:** instala `paramiko` (`pip install paramiko`) en el servidor si vas a usar `scan-candidates` y `provision` por SSH.
- **Acceso SSH sin contraseña a los nodos:** configura una clave SSH desde el servidor central hacia el usuario administrador (`SSH_USER` en `.env`, por defecto `admin`) con permisos de `sudo` en los equipos Linux del centro. Te ahorrará mucho tiempo y evitará contraseñas escritas a mano.
- **Tres archivos que nunca debes perder:** `.env`, `nodes.json` y `config.yaml` (están en `.gitignore` para no subirse a Git por accidente). Inclúyelos en tu copia de seguridad habitual.

## 1. Instalar el servidor central

Clona el repositorio y lanza el instalador:

```bash
git clone https://github.com/Canx/school-llm-cluster.git
cd school-llm-cluster
./install.sh
```

El script hace cuatro cosas por ti:

1. Genera contraseñas aleatorias seguras en `.env` (`LITELLM_MASTER_KEY`, `UI_PASSWORD`, `POSTGRES_PASSWORD`).
2. Crea los ficheros iniciales a partir de las plantillas `*.example`.
3. Levanta los tres contenedores (`litellm-db`, `litellm` y `node-sync`).
4. Te ofrece escanear la red para buscar equipos candidatos.

Comprueba que el panel responde abriendo `http://<ip-del-servidor>:4000/ui` (usuario `admin`, contraseña en `.env`) y ejecuta `./llmctl status`.

## 2. Escanear y aprovisionar nodos

Primero descubre qué equipos merecen entrar:

```bash
./llmctl nodes scan-candidates
```

Con la tabla delante, elige 2 o 3 equipos para tu piloto y aprovisiónalos:

```bash
# Equipo potente (64 GB / GPU)
./llmctl nodes provision 192.168.1.40 --model qwen4:latest

# Equipos de aula o departamento (16-32 GB / solo CPU)
./llmctl nodes provision 192.168.1.51 192.168.1.52 --model qwen3:8b
```

Qué hace `provision` internamente en cada nodo:

- Instala Ollama (o lo actualiza si añades `--upgrade-ollama`) y configura un *wrapper* de `sudoers` propiedad de root para poder gestionar Ollama y la replicación de forma segura.
- Configura los permisos de GPU cuando detecta gráfica compatible.
- Crea el *override* de `systemd` con `OLLAMA_HOST=0.0.0.0:11434`, `Nice=19`, `IOSchedulingClass=idle`, 1 petición concurrente y descarga tras 5 minutos.
- Calcula el tamaño máximo seguro de contexto según la RAM (reservando 6 GB para el usuario; puedes forzarlo con `--context <N>`).
- Descarga el modelo (salvo que pases `--no-pull`), registra el equipo en `nodes.json` y fuerza la sincronización con LiteLLM.

!!! tip "Si ya tenías PCs con Ollama instalado"
    Puedes incorporarlos directamente sin volver a instalar nada con `./llmctl nodes discover --add`.

## 3. Distribuir modelos sin saturar Internet

Descargar un modelo de 20 GB a la vez en 15 aulas puede tumbar la conexión a Internet del centro durante media mañana. La alternativa limpia es **descargarlo una sola vez y copiarlo por la LAN Gigabit**:

```bash
# 1. (Opcional) Mantener la caché local de Ollama en el servidor central
./llmctl server update-ollama --model qwen4:latest

# 2. Replicar el modelo a los nodos por LAN (rsync con progreso en vivo)
./llmctl models distribute qwen4:latest
```

Si más adelante quieres actualizar un modelo solo en los equipos que ya lo tienen instalado (sin repartirlo a nodos pequeños que no lo usan):

```bash
./llmctl models update qwen4:latest --lan
```

*(Consejo: haz las descargas masivas fuera de horas punta o por bloques de aulas, y si algún nodo tiene problemas con `rsync`, el CLI te mostrará el error y te permitirá caer al `pull` normal de Ollama).*

## 4. Definir perfiles y comprobar el primer chat

Una vez aprovisionados los nodos, define los alias públicos que quieres exponer (por ejemplo, uno grande y uno ligero):

```bash
./llmctl models use qwen4 qwen4:latest qwen4:35b-a3b
./llmctl models add qwen-lite qwen3:8b
./llmctl status
```

Crea una primera **API key virtual** en `http://<ip-del-servidor>:4000/ui` y lanza una prueba rápida desde terminal:

```bash
curl http://<ip-del-servidor>:4000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <TU_API_KEY>" \
  -d '{
    "model": "qwen-lite",
    "messages": [{"role": "user", "content": "Responde solo: OK"}]
  }'
```

Si te devuelve `OK`, tu clúster está listo para conectar clientes.

## 5. Cómo actualizar más adelante

Cuando haya mejoras en el repositorio o nuevas versiones de LiteLLM:

```bash
git pull
docker compose pull && docker compose up -d
```

Tus archivos locales (`.env`, `nodes.json` y `config.yaml`) y la base de datos de PostgreSQL se conservan intactos.
