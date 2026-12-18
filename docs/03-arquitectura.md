# 3. Arquitectura del clúster

## Vista general

El proyecto separa el **cerebro** (un único servidor o VM Linux siempre encendido) de los **músculos** (los ordenadores del centro que ejecutan Ollama cuando están encendidos):

```mermaid
flowchart TD
    Clients["Chats (Open WebUI / LibreChat)<br/>VS Code (Continue / Cline / Aider)<br/>Moodle / Aules / EvaPocket"]
    Clients -->|"Una sola URL: http://servidor:4000/v1"| Proxy

    subgraph Server["Servidor central (Docker Compose)"]
        Proxy["LiteLLM Proxy<br/>/v1 · /ui · /metrics/"]
        DB["PostgreSQL 16"]
        Sync["node-sync<br/>(ciclo automático cada 2 min)"]
        Proxy --- DB
        Sync -->|"Alta / baja en caliente"| Proxy
    end

    Proxy --> N1["PC Aula 1 (Ollama)<br/>perfil ligero"]
    Proxy --> N2["PC Dep. 2 (Ollama)<br/>perfil grande"]
    Proxy --> N3["PC GPU (Ollama)<br/>perfil grande"]
```

## Papel de cada pieza

### 1. LiteLLM Proxy (`litellm`)
Es el único punto que ven los clientes y habla el estándar de la API de OpenAI. Gracias a ello:

- Cualquier aplicación existente funciona sin escribir conectores a medida.
- Ofrece el panel web **`/ui`** para crear claves virtuales, equipos, cuotas y consultar estadísticas.
- Reparte las peticiones con la estrategia **`least-busy`** (envía cada consulta al nodo con menos carga en ese instante).
- Expone métricas Prometheus en **`/metrics/`** (`litellm_in_flight_requests`, `litellm_deployment_state`).
- Permite añadir modelos externos en la nube junto a los locales sin tocar nada en los ordenadores del aula.

### 2. PostgreSQL 16 (`litellm-db`)
Guarda el estado persistente del panel `/ui`: claves virtuales, usuarios, equipos, permisos por modelo, registros de uso y *deployments* sincronizados.

### 3. `node-sync`
Es el servicio que adapta LiteLLM a la realidad cambiante de un instituto. Cada `SYNC_INTERVAL` segundos (**120 s por defecto**):

1. Recarga automáticamente `.env` (no hace falta reiniciar contenedores al ajustar variables).
2. Comprueba qué nodos registrados en `nodes.json` están encendidos y qué modelos tienen cargados.
3. Si activas `AUTO_DISCOVER=true`, busca también nuevos nodos Ollama en las subredes configuradas.
4. Actualiza los *deployments* activos en LiteLLM **en caliente**, sin reiniciar el proxy ni cortar las conversaciones que ya están en curso.

### 4. Nodos de inferencia (Ollama)
Son equipos Linux normales del centro con Ollama escuchando en la red local (`0.0.0.0:11434`) y limitado por `systemd` para no estorbar al usuario.

### 5. `./llmctl`
Es la herramienta de línea de comandos desde la que gestionas todo: escanear candidatos, aprovisionar nodos, distribuir modelos por LAN, definir perfiles y ver el estado global (`./llmctl status`).

## Perfiles de modelo para hardware heterogéneo

En un centro rara vez todos los ordenadores son iguales. En lugar de obligar a los clientes a conocer nombres técnicos exactos, puedes agrupar varios tags de Ollama bajo un **alias público** mediante `ALLOWED_MODELS` en `.env` (o con `./llmctl models use` / `add` / `drop`):

```bash
# Ejemplo en .env: dos perfiles según potencia del nodo
ALLOWED_MODELS=qwen4=qwen4:latest|qwen4:35b-a3b,qwen-lite=qwen3:8b|qwen2.5:7b
```

Así:

- Un equipo potente de 64 GB con `qwen4:latest` sirve peticiones dirigidas a **`qwen4`**.
- Un PC de departamento de 16 GB con `qwen3:8b` sirve peticiones dirigidas a **`qwen-lite`**.
- Los usuarios eligen simplemente entre el modelo rápido y el modelo avanzado, sin saber ni qué PC concreto les responde.

## Qué pasa cuando un nodo cae en mitad de una clase

1. **Durante la petición:** si un PC se apaga justo mientras procesa una consulta, LiteLLM reintenta automáticamente en otro nodo disponible (`num_retries: 3`).
2. **En el siguiente ciclo de `node-sync`:** al detectar que el nodo no responde, lo retira del balanceo en caliente. El resto de usuarios ni se entera.
3. **Al día siguiente:** cuando alguien vuelve a encender ese PC en el aula, `node-sync` lo detecta de nuevo y lo reincorpora automáticamente al clúster.
