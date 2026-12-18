# 3. Arquitectura del clúster

!!! note "Borrador"
    Capítulo en construcción.

## Vista general

```mermaid
flowchart TD
    Clients["Chats (Open WebUI / LibreChat)<br/>VS Code (Continue / Cline)<br/>Moodle / Aules / EvaPocket"]
    Clients -->|"Una sola URL: http://servidor:4000/v1"| Proxy

    subgraph Server["Servidor central (Docker Compose)"]
        Proxy["LiteLLM Proxy<br/>(/ui, API keys, cuotas, /metrics/)"]
        DB["PostgreSQL"]
        Sync["node-sync<br/>(descubrimiento y alta/baja en caliente)"]
        Proxy --- DB
        Sync --> Proxy
    end

    Proxy --> N1["PC Aula 1 (Ollama)<br/>modelo ligero"]
    Proxy --> N2["PC Dep. 2 (Ollama)<br/>modelo grande"]
    Proxy --> N3["PC GPU (Ollama)<br/>modelo grande"]
```

## Papel de cada pieza

- **LiteLLM Proxy:** punto único compatible con OpenAI, enrutado `least-busy`, reintentos automáticos y panel `/ui`.
- **PostgreSQL:** persistencia de claves virtuales, modelos, usuarios y estadísticas de uso.
- **`node-sync`:** detección periódica de equipos encendidos/apagados sin reiniciar el servidor ni cortar chats en curso.
- **Ollama en los nodos:** motor de inferencia local, aislado y con prioridad baja.

## Perfiles de modelo para hardware heterogéneo

- Cómo agrupar equipos lentos y rápidos bajo nombres lógicos (por ejemplo, un alias rápido para consultas breves y uno grande para tareas complejas).

## Qué pasa cuando un nodo cae en mitad de una clase

- Reintentos en LiteLLM, retirada automática y reincorporación al encender el equipo al día siguiente.
