# 8. Resolución de problemas

!!! note "Borrador"
    Capítulo en construcción.

## El servidor no ve los nodos (red y mDNS)

- Comprobar `node-sync` con `docker compose logs -f node-sync`.
- mDNS (`.local`) bloqueado entre subredes o VLANs: cuándo pasar a IP fija / reserva DHCP.
- Firewall local (`ufw`) y puerto `11434` en Ollama (`OLLAMA_HOST=0.0.0.0:11434`).

## La GPU no se está usando

- Permisos de grupo (`render`, `video`) para el usuario `ollama`.
- Comprobar si el modelo está corriendo en GPU o en CPU (`ollama ps`).

## El PC del profesor va lento o se llena el disco

- Revisar el override de systemd (`Nice`, `IOSchedulingClass`, `OLLAMA_KEEP_ALIVE`).
- Ajustar el tamaño de contexto (`--context`) o bajar el nodo a un perfil de modelo más ligero.
- Limpiar modelos antiguos con `./llmctl models rm`.

## Respuestas lentas o cortes en la primera petición

- Carga en frío (*cold start*) tras los 5 minutos de inactividad y cuándo usar `./llmctl warm`.
- PCs que suspenden o hibernan automáticamente tras unos minutos sin teclado/ratón.

## Errores habituales en LiteLLM

- Clave virtual sin permiso para el modelo solicitado.
- Todos los nodos de un perfil apagados al mismo tiempo.
