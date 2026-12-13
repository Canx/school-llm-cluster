# LiteLLM + Clúster Dinámico de Nodos Ollama (para Centros Educativos)

Servidor proxy compatible con la **API de OpenAI** basado en [LiteLLM](https://docs.litellm.ai/) + PostgreSQL, diseñado para aprovechar PCs de aulas o departamentos con [Ollama](https://ollama.com/) en red local como nodos de inferencia compartidos.

## Características principales

- **Instalación en un comando (`./install.sh`)**: genera claves seguras automáticamente, crea los archivos de configuración y levanta todo el stack en Docker Compose (PostgreSQL + LiteLLM + servicio `node-sync`, sin necesidad de `crontab`).
- **Autodescubrimiento de nodos en LAN (`./llmctl nodes discover`)**:
  - Escanea en paralelo las subredes físicas locales (ignorando bridges Docker) en busca de equipos con Ollama en el puerto `11434`.
  - Verifica `/api/tags`, resuelve automáticamente su hostname `.local` (mDNS) y su dirección MAC (ARP, lista para WoL), y los añade a `nodes.json` con `--add`.
  - Opcionalmente, activando `AUTO_DISCOVER=true` en `.env`, el servicio `node-sync` incorpora automáticamente cualquier equipo nuevo del centro en cuanto arranque Ollama.
- **Sincronización dinámica en caliente (`update_nodes_ip.py`)**:
  - Localiza cada nodo en paralelo por IP fija, mDNS (`.local` vía Avahi) o tabla ARP por MAC.
  - Envía **Wake-on-LAN (WoL)** a los nodos apagados.
  - Añade y elimina deployments en LiteLLM en tiempo real mediante la API (`/model/new` y `/model/delete`, con `STORE_MODEL_IN_DB=True`), **sin reiniciar el contenedor ni cortar sesiones activas** y respetando cualquier modelo añadido manualmente desde `/ui`.
  - Sin dependencias externas: solo requiere `python3` de la biblioteca estándar.
- **Detección e instalación en nodos potenciales (`scan-candidates` y `provision`)**:
  - `./llmctl nodes scan-candidates` escanea equipos por SSH en la LAN, inspecciona RAM y GPU (NVIDIA / AMD / Intel) y clasifica cada equipo por gama (**ALTO** 27B–35B, **MEDIO** 12B–14B, **LIGERO** 4B–8B).
  - `./llmctl nodes provision <ip...> [--model ...]` instala Ollama, detecta automáticamente si necesita Vulkan (AMD) o no (NVIDIA/Intel/CPU), configura `systemd`, los añade a `nodes.json` y sincroniza LiteLLM en caliente.
- **Soporte multimodelo para hardware mixto**: puedes exponer modelos grandes en nodos potentes (`qwen4`) y modelos ligeros en PCs de 16–32 GB (`qwen-lite`) con `./llmctl models add`.
- **CLI unificado (`./llmctl`)**: consulta estado en vivo (`status`), añade/quita nodos (`nodes`), cambia el modelo activo (`models use`), distribuye por LAN (`models distribute`) o borra modelos antiguos en todos los PCs (`models rm`).
- **Balanceo inteligente**: estrategia `least-busy` con `cooldown_time: 30` y reintentos automáticos entre nodos.
- **Métricas Prometheus (`/metrics/`)**: listo para monitorizar peticiones en curso (`litellm_in_flight_requests`) y estado de cada nodo (`litellm_deployment_state`).
- **Herramientas de clúster incluidas**:
  - `setup_ollama_nodes.py`: instala y configura Ollama + Vulkan + contexto largo vía SSH en los nodos.
  - `distribute_model.py`: descarga un modelo una sola vez de Internet y lo replica por LAN Gigabit al resto de nodos.
  - `pull_model.py`: descarga un modelo en uno o todos los nodos activos.
  - `keep_warm_nodes.py`: mantiene el modelo cargado en RAM/VRAM para evitar cargas en frío.

---

## Requisitos

En el servidor central:
- Linux (Debian/Ubuntu) con **Docker** y **Docker Compose v2**.
- **Python 3** (`avahi-utils` recomendado si usas nombres `.local`).
- *(Opcional)* `pip install paramiko` solo si vas a usar `setup_ollama_nodes.py` para aprovisionar nodos por SSH.

En los nodos de inferencia:
- PCs en la misma red local ejecutando **Ollama** escuchando en el puerto `11434` (`OLLAMA_HOST=0.0.0.0:11434`).

---

## Instalación rápida

1. Clona el repositorio y ejecuta el instalador:

   ```bash
   git clone https://github.com/Canx/llm-server.git
   cd llm-server
   ./install.sh
   ```

2. Autodescubre los nodos Ollama de tu red (o edita `nodes.json` manualmente):

   ```bash
   ./llmctl nodes discover --add
   ```

   También puedes editar `nodes.json` a mano (puedes usar `ip`, `mdns`, `mac` o combinarlos):

   ```json
   [
     { "name": "aula1-pc1", "mdns": "aula1-pc1.local", "mac": "00:11:22:33:44:55" },
     { "name": "servidor-gpu", "ip": "192.168.1.50" }
   ]
   ```

3. Ajusta `.env` si quieres cambiar el modelo expuesto (`MODEL_NAME` y `OLLAMA_TARGET_MODELS`), el puerto (`LITELLM_PORT`) o la dirección de broadcast WoL (`BROADCAST_IP`).
   - Si dejas `OLLAMA_TARGET_MODELS` vacío, LiteLLM expondrá **todos** los modelos instalados en los nodos activos.
   - Si indicas tags (por ejemplo `OLLAMA_TARGET_MODELS=qwen4:latest,qwen4:35b-a3b`), solo se expondrá `MODEL_NAME` (`qwen4`) en los nodos que lo tengan instalado.

4. Comprueba el estado y lanza la primera sincronización:

   ```bash
   ./llmctl sync
   ./llmctl status
   ```

---

## Endpoints útiles

Sustituye `<MASTER_KEY>` por el valor de `LITELLM_MASTER_KEY` en tu `.env`:

| Endpoint | Descripción |
| :--- | :--- |
| `http://<servidor>:4000/v1` | Endpoint compatible con OpenAI (`/v1/chat/completions`, `/v1/models`) |
| `http://<servidor>:4000/ui` | Panel web de LiteLLM (gestión de API keys virtuales, usuarios y límites) |
| `http://<servidor>:4000/model/info` | Lista de deployments activos y sus `api_base` |
| `http://<servidor>:4000/metrics/` | Métricas Prometheus (requiere `Authorization: Bearer <MASTER_KEY>` y barra final `/`) |

Prueba rápida:

```bash
curl -H "Authorization: Bearer <MASTER_KEY>" http://localhost:4000/model/info
```

---

## Uso diario con `llmctl`

```bash
# Ver tabla en vivo de nodos (ON/OFF, IP, VRAM cargada, modelos) y estado de LiteLLM
./llmctl status

# Sincronizar nodos activos en caliente (sin reiniciar LiteLLM)
./llmctl sync

# Despertar nodos por Wake-on-LAN
./llmctl wake all

# Gestionar nodos en nodes.json
./llmctl nodes list
./llmctl nodes discover                               # escanear LAN buscando nodos Ollama
./llmctl nodes discover --add                         # añadir los encontrados y sincronizar
./llmctl nodes discover --subnet 192.168.1.0/24 --add # escanear una subred concreta
./llmctl nodes scan-candidates --min-ram 32           # buscar PCs en LAN aptos (RAM/GPU) sin Ollama
./llmctl nodes provision 192.168.1.40 192.168.1.41    # instalar Ollama + GPU y añadir al clúster
./llmctl nodes add aula2-pc1 --mdns aula2-pc1.local --mac aa:bb:cc:dd:ee:ff
./llmctl nodes rm aula2-pc1

# Gestionar modelos del clúster (soporta varios perfiles para nodos grandes y ligeros)
./llmctl models list
./llmctl models use qwen4 qwen4:latest qwen4:35b-a3b   # exponer solo qwen4
./llmctl models add qwen-lite qwen3:8b qwen2.5:7b      # añadir perfil ligero para nodos de 16-32 GB
./llmctl models drop qwen-lite                         # retirar perfil sin borrarlo de Ollama
./llmctl models use --all                              # exponer todos los modelos instalados
./llmctl models distribute qwen4:latest                # descargar 1 vez y replicar por LAN
./llmctl models pull all qwen4:latest                  # descargar vía API Ollama
./llmctl models rm all qwen3.6:latest                  # liberar disco borrando modelos antiguos

# Mantener el modelo cargado en RAM/VRAM
./llmctl warm --daemon

# Aprovisionar Ollama + Vulkan + systemd override en los nodos (requiere paramiko)
python3 setup_ollama_nodes.py
```

---

## Estructura del repositorio

```text
├── docker-compose.yml      # LiteLLM + PostgreSQL 16 + node-sync (sin crontab)
├── install.sh              # Instalador interactivo
├── llmctl                  # CLI unificado de gestión de nodos y modelos
├── .env.example            # Plantilla de configuración y secretos
├── nodes.example.json      # Plantilla de nodos Ollama
├── config.example.yaml     # Plantilla base de configuración de LiteLLM
├── update_nodes_ip.py      # Descubrimiento paralelo + WoL + sincronización en caliente
├── setup_ollama_nodes.py   # Aprovisionamiento SSH de nodos Ollama
├── distribute_model.py     # Replicación de modelos por LAN
├── pull_model.py           # Descarga remota de modelos en nodos
└── keep_warm_nodes.py      # Warm-up periódico de modelos
```

> **Nota de seguridad**: `.env`, `nodes.json` y `config.yaml` están en `.gitignore` para evitar subir claves o datos internos de tu red a Git.
