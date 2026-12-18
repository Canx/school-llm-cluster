🌐 [English](README.md) | **Español**

# school-llm-cluster — IA Local para Centros Educativos (LiteLLM + Ollama)

Solución lista para desplegar en un servidor del centro que convierte los ordenadores disponibles de aulas, departamentos o seminarios en un **servicio de Inteligencia Artificial privado, gratuito y centralizado**, compatible con la API estándar de OpenAI.

📖 **¿Buscas la guía completa?** Consulta el [manual abierto para centros educativos](https://canx.github.io/school-llm-cluster/) (o [en este repositorio](docs/index.md)) sobre hardware, red, casos de uso, RGPD y mantenimiento.

---

## ¿Por qué montar un servidor LiteLLM en un centro?

Muchos centros ya tienen decenas de ordenadores con 16, 32 o 64 GB de RAM (o alguna GPU/APU) que pasan gran parte del día infrautilizados. Con este proyecto puedes agruparlos bajo **una única dirección interna** (`http://<tu-servidor>:4000/v1`) y ofrecer IA a toda la comunidad educativa sin depender de suscripciones ni enviar datos fuera del centro:

- **Privacidad y RGPD**: las conversaciones, exámenes, adaptaciones curriculares o código del alumnado **no salen de la red local del instituto**.
- **Coste cero en tokens**: aprovechas el hardware que ya tiene el centro en lugar de pagar licencias por usuario.
- **Una sola URL para todas las herramientas**: al hablar el estándar de OpenAI, puedes conectar directamente:
  - Portales o chats propios del centro (p. ej. Open WebUI, LibreChat o plataformas internas).
  - Asistentes docentes para Moodle/Aules compatibles con la API de OpenAI, como [**EvaPocket**](https://www.evagrade.com/) (Windows, Linux y Android).
  - Extensiones de programación en ciclos de FP (Continue, Cline, Aider en VS Code).
  - Plugins de Moodle, Nextcloud, flujos de automatización o asistentes para departamentos.
- **Control desde panel web (`/ui`)**: crea API keys independientes por departamento, aula o aplicación, limita peticiones por minuto y consulta estadísticas de uso.
- **Escala de forma elástica y sin cortes**: cuando se encienden los equipos de un aula, se incorporan automáticamente al balanceo en caliente; cuando se apagan, salen solos **sin interrumpir los chats que estén en curso** en otros equipos.
- **Combinable con modelos en la nube**: si en algún momento quieres añadir un modelo externo (Gemini, OpenAI, Anthropic…) junto a los locales, puedes darlo de alta desde `/ui` sin tocar la configuración de los clientes ni del clúster.

```text
  Chats del centro / Open WebUI / EvaPocket (Moodle) / VS Code
                        │
                        ▼  (1 única URL: http://<servidor>:4000/v1)
        ┌───────────────────────────────┐
        │   LiteLLM Proxy + PostgreSQL  │  ← Panel /ui, claves, límites, /metrics/
        │   + servicio node-sync (auto) │  ← Detecta altas/bajas cada 2 min sin cortes
        └───────────────────────────────┘
             │          │          │
             ▼          ▼          ▼
        [PC Aula 1] [PC Dep. 2] [PC GPU]   ← Equipos con Ollama en la red local
        (modelo 8B) (modelo 35B)(modelo 35B)
```

---

## Pensado para convivir con el día a día del centro

- **No molesta al profesorado que esté usando el equipo**: al aprovisionar un PC con `./llmctl nodes provision`, Ollama se configura con prioridad mínima de CPU y disco (`Nice=19`, `IOSchedulingClass=idle`), 1 petición simultánea por PC, contexto adaptado a su RAM y liberación automática de memoria tras 5 minutos sin uso.
- **Protección de RAM y disco**: antes de descargar un modelo, el sistema reserva 6 GB de RAM para el sistema operativo y navegador del profesor y exige 10 GB libres extra en disco.
- **Hardware heterogéneo (varios perfiles de modelo)**: puedes servir un modelo grande (p. ej. `qwen4`) en los equipos potentes de 64 GB / GPU y un modelo ligero (p. ej. `qwen-lite` con `qwen3:8b`) en los equipos de 16–32 GB de departamentos o conserjería.
- **Sin `crontab` ni tareas manuales en el servidor**: todo corre en Docker Compose (PostgreSQL + LiteLLM + `node-sync`).

---

## Requisitos

**En el servidor central** (vale un PC modesto o una VM Linux):
- Debian/Ubuntu (o cualquier Linux) con **Docker** y **Docker Compose v2**.
- **Python 3** (solo biblioteca estándar para el uso diario).
- *(Opcional)* `pip install paramiko` únicamente si vas a usar el escáner SSH (`scan-candidates`) y el instalador remoto (`provision`).

**En los nodos de inferencia** (los PCs que ejecutan los modelos):
- Equipos Linux en la misma red local (recomendado ≥ 16 GB de RAM para modelos ligeros 4B–8B, o ≥ 32–64 GB / GPU dedicada o APU AMD Radeon para modelos grandes).

---

## Puesta en marcha en 3 pasos

### Paso 1. Instalar el servidor central
```bash
git clone https://github.com/Canx/school-llm-cluster.git
cd school-llm-cluster
./install.sh
```
El instalador genera automáticamente contraseñas seguras en `.env`, crea los ficheros base, levanta los 3 contenedores (`litellm-db`, `litellm` y `node-sync`) y te ofrece escanear la red.

### Paso 2. Encontrar e incorporar equipos del centro

**Busca qué PCs del centro sirven para instalar Ollama:**
```bash
./llmctl nodes scan-candidates
```
Escanea la subred por SSH, mide RAM, **ancho de banda de memoria**, CPU (`AVX2`/`AVX512`) y GPU (NVIDIA / AMD / Intel), y te indica qué gama de modelos soporta cada equipo (`HIGH`, `MEDIUM`, `CPU MEDIUM 7B-8B`, `CPU LIGHT 3B-4B` o `LOW RAM`).

Para instalar y configurar Ollama automáticamente en los equipos que elijas (los añade a `nodes.json` y los activa en LiteLLM al instante):
```bash
# Ejemplo en un equipo potente (64 GB / GPU)
./llmctl nodes provision 192.168.1.40 --model qwen4:latest

# Ejemplo en equipos de 16-32 GB (Intel / CPU)
./llmctl nodes provision 192.168.1.51 192.168.1.52 --model qwen3:8b
```

**Si ya tienes PCs con Ollama instalado en red:**
```bash
./llmctl nodes discover --add
```
Detecta automáticamente su IP, su nombre `.local` y su MAC (para Wake-on-LAN), los guarda en `nodes.json` y los activa en LiteLLM al instante.

### Paso 3. Comprobar que todo funciona
```bash
./llmctl status
```
Verás en una tabla qué nodos están encendidos, qué modelo tienen cargado en memoria y cuántos deployments tiene activos LiteLLM.

---

## Conexión de aplicaciones del centro

Conecta cualquier cliente compatible con OpenAI usando:
- **Base URL**: `http://<ip-del-servidor>:4000/v1`
- **API Key**: crea una clave virtual en el panel web `http://<ip-del-servidor>:4000/ui` (usuario `admin`, contraseña en `.env`).
- **Modelo**: el nombre público configurado (p. ej. `qwen4` o `qwen-lite`).

| Endpoint | Uso |
| :--- | :--- |
| `/v1/chat/completions` | API compatible con OpenAI para chats y apps |
| `/ui` | Panel web de administración (claves, usuarios, cuotas, modelos externos) |
| `/model/info` | Nodos y modelos activos en este momento |
| `/metrics/` | Métricas Prometheus (`litellm_in_flight_requests`, `litellm_deployment_state`) con cabecera `Authorization: Bearer <KEY>` |

### Ejemplos de clientes listos para conectar

- **Chat web del centro (Open WebUI / LibreChat)**: configura `OPENAI_API_BASE_URL=http://<ip-del-servidor>:4000/v1` y una API Key generada en `/ui`.
- **Programación en FP (VS Code + Continue / Cline / Aider)**: añade un proveedor `OpenAI-compatible` apuntando a `http://<ip-del-servidor>:4000/v1`.
- **Seguimiento y corrección en Moodle ([EvaPocket](https://www.evagrade.com/))** *(proyecto hermano para Windows, Linux y Android)*: permite al profesorado consultar entregas, generar rúbricas y corregir tareas de Moodle/Aules directamente contra el clúster local del centro con privacidad 100% RGPD. Solo hay que configurar un proveedor **OpenAI-compatible** en *Ajustes → IA* con la Base URL `http://<ip-del-servidor>:4000/v1`, la API Key del panel `/ui` y el nombre del modelo.

---

## Gestión diaria con `./llmctl`

Toda la administración del clúster se hace desde un único comando:

```bash
# Estado general del clúster y de LiteLLM
./llmctl status

# Gestión de nodos
./llmctl nodes list                                   # ver nodos registrados en nodes.json
./llmctl nodes discover --add                         # detectar nodos Ollama en la LAN y añadirlos
./llmctl nodes scan-candidates [--subnet 10.0.0.0/24] # evaluar hardware de PCs por SSH
./llmctl nodes provision <ip|nodo|all...> [--model <modelo>] [--no-pull] [--upgrade-ollama] [--context <N>]  # instalar/actualizar/reconfigurar Ollama + GPU + contexto máximo seguro
./llmctl nodes add aula1-pc1 --mdns aula1-pc1.local --mac aa:bb:cc:dd:ee:ff
./llmctl nodes rm aula1-pc1

# Gestión de modelos (soporta varios perfiles para hardware mixto)
./llmctl models list
./llmctl models use qwen4 qwen4:latest qwen4:35b-a3b  # exponer solo qwen4
./llmctl models add qwen-lite qwen3:8b qwen2.5:7b     # añadir perfil ligero para PCs de 16-32 GB
./llmctl models drop qwen-lite                        # retirar perfil sin borrarlo de los PCs
./llmctl models use --all                             # exponer todos los modelos instalados
./llmctl models distribute qwen4:latest               # descargar 1 vez de Internet y copiar por LAN
./llmctl models update [qwen4:latest] [--lan]         # actualizar modelos solo en nodos que ya los tienen
./llmctl models pull all qwen3:8b [--only-installed]  # descargar en todos los nodos activos (o solo donde exista)
./llmctl models rm all qwen3.6:latest                 # borrar modelos viejos y liberar disco

# Utilidades
./llmctl server update-ollama [--model qwen4:latest]  # instalar/actualizar caché local de Ollama en el servidor para rsync por LAN
./llmctl sync                                         # forzar sincronización inmediata en caliente
./llmctl wake all                                     # despertar nodos por Wake-on-LAN
./llmctl warm --daemon                                # mantener el modelo caliente en memoria
docker compose logs -f node-sync                      # ver registro del sincronizador automático
```

---

## Preguntas frecuentes

**¿Qué pasa si se apaga un PC de un aula en mitad de una clase?**
LiteLLM reintenta automáticamente la petición en otro nodo disponible (`num_retries: 3`, `routing_strategy: "least-busy"`) y en el siguiente ciclo de `node-sync` (cada 2 minutos por defecto) lo retira del balanceo sin reiniciar el servidor ni cortar a los demás usuarios.

**¿El sistema despierta solos los ordenadores de los profesores?**
No por defecto (`SYNC_WOL=false` en `.env`). Solo se envían paquetes Wake-on-LAN si ejecutas `./llmctl wake <nodo>` a mano o si activas explícitamente `SYNC_WOL=true`.

**¿Cómo actualizo el servidor más adelante sin perder mi configuración?**
Ejecuta `git pull` seguido de `docker compose pull && docker compose up -d`. Tus archivos locales (`.env`, `nodes.json` y `config.yaml`) y la base de datos de PostgreSQL se conservan intactos.

---

## Archivos principales

```text
├── docker-compose.yml      # Stack completo: LiteLLM + PostgreSQL 16 + node-sync
├── install.sh              # Instalador rápido con generación automática de claves
├── llmctl                  # CLI unificado para gestionar nodos, hardware y modelos
├── .env.example            # Plantilla de variables de entorno
├── nodes.example.json      # Plantilla de nodos Ollama
├── config.example.yaml     # Configuración base de LiteLLM (least-busy + Prometheus)
├── update_nodes_ip.py      # Motor de descubrimiento LAN y sincronización en caliente
├── distribute_model.py     # Replicación de modelos por LAN Gigabit (1 descarga de Internet)
└── keep_warm_nodes.py      # Warm-up periódico para evitar cargas en frío
```
