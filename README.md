🌐 **English** | [Español](README.es.md)

# school-llm-cluster — Local AI Cluster for Schools & Campuses (LiteLLM + Ollama)

Turnkey solution ready to deploy on a school server that turns available classroom, lab, or department PCs into a **private, zero-cost, centralized Artificial Intelligence service**, fully compatible with the standard OpenAI API.

📖 **Looking for the full guide?** Read the [open handbook for schools (Spanish)](https://canx.github.io/school-llm-cluster/) (or browse [`docs/`](docs/index.md)) covering hardware, networking, classroom use cases, GDPR, and operations.

---

## Why run a LiteLLM cluster in a school?

Most schools already have dozens of PCs with 16, 32, or 64 GB of RAM (or GPUs/APUs) sitting idle for much of the day. With this project you can pool them behind **a single internal URL** (`http://<your-server>:4000/v1`) and provide AI to the entire school community without per-seat subscriptions or sending data off-campus:

- **Privacy & GDPR/FERPA compliance**: student chats, exams, curriculum adaptations, and code **never leave the school's local network**.
- **Zero token cost**: repurpose existing school hardware instead of paying recurring API or user licenses.
- **One URL for every tool**: because it speaks the standard OpenAI API, you can connect:
  - Self-hosted school chat portals (e.g. Open WebUI, LibreChat, or internal web apps).
  - OpenAI-compatible teaching assistants for Moodle, such as [**EvaPocket**](https://www.evagrade.com/en.html) (Windows, Linux & Android).
  - Coding extensions for CS / vocational training labs (Continue, Cline, Aider in VS Code).
  - Moodle plugins, Nextcloud, automation workflows, or department assistants.
- **Web admin dashboard (`/ui`)**: issue separate virtual API keys per department, classroom, or app, enforce rate limits, and view usage analytics.
- **Elastic, zero-downtime scaling**: when classroom PCs are turned on, they join the load balancer hot; when they are powered off, they drop out automatically **without interrupting active chats** on other nodes.
- **Hybrid cloud support**: if you ever want to add an external cloud model (Gemini, OpenAI, Anthropic…) alongside local models, you can register it from `/ui` without touching client or cluster configuration.

```text
  School Chats / Open WebUI / EvaPocket (Moodle) / VS Code
                        │
                        ▼  (Single URL: http://<server>:4000/v1)
        ┌───────────────────────────────┐
        │   LiteLLM Proxy + PostgreSQL  │  ← /ui dashboard, keys, limits, /metrics/
        │   + node-sync service (auto)  │  ← Detects joins/leaves every 2 min live
        └───────────────────────────────┘
             │          │          │
             ▼          ▼          ▼
        [Lab PC 1] [Dept PC 2] [GPU PC]    ← Ollama nodes on the local network
        (8B model) (35B model)(35B model)
```

---

## Built to coexist with everyday school use

- **Never gets in the way of teachers using the PC**: when provisioning a machine with `./llmctl nodes provision`, Ollama is configured with lowest CPU and I/O priority (`Nice=19`, `IOSchedulingClass=idle`), 1 concurrent request per PC, context size tailored to its RAM, and automatic memory unload after 5 minutes idle.
- **RAM and disk safeguards**: before pulling a model, the system reserves 6 GB of RAM for the OS and browser and requires 10 GB of extra free disk space.
- **Heterogeneous hardware (multiple model profiles)**: serve a large model (e.g. `qwen4`) on 64 GB / GPU workstations and a lightweight model (e.g. `qwen-lite` with `qwen3:8b`) on 16–32 GB department or classroom PCs.
- **No `crontab` or manual server scripts**: everything runs inside Docker Compose (PostgreSQL + LiteLLM + `node-sync`).

---

## Requirements

**On the central server** (any modest PC or Linux VM works):
- Debian/Ubuntu (or any Linux) with **Docker** and **Docker Compose v2**.
- **Python 3** (standard library only for daily use).
- *(Optional)* `pip install paramiko` only if you plan to use the SSH hardware scanner (`scan-candidates`) and remote installer (`provision`).

**On inference nodes** (the PCs running the models):
- Linux machines on the same LAN (recommended ≥ 16 GB RAM for lightweight 4B–8B models, or ≥ 32–64 GB / dedicated GPU or AMD Radeon APU for larger models).

---

## Quick start in 3 steps

### Step 1. Install the central server
```bash
git clone https://github.com/Canx/school-llm-cluster.git
cd school-llm-cluster
./install.sh
```
The installer automatically generates strong secrets in `.env`, creates the base config files, starts the 3 containers (`litellm-db`, `litellm`, and `node-sync`), and offers to scan your LAN.

### Step 2. Discover and onboard school PCs

**Find which school PCs are suitable for Ollama:**
```bash
./llmctl nodes scan-candidates
```
Scans the subnet over SSH, benchmarks RAM, **memory bandwidth**, CPU (`AVX2`/`AVX512`), and GPU (NVIDIA / AMD / Intel), and classifies what model tier each machine can run (`HIGH`, `MEDIUM`, `CPU MEDIUM 7B-8B`, `CPU LIGHT 3B-4B`, or `LOW RAM`).

To install and configure Ollama remotely on the chosen PCs (adds them to `nodes.json` and activates them in LiteLLM immediately):
```bash
# Example on a high-memory / GPU workstation (64 GB / GPU)
./llmctl nodes provision 192.168.1.40 --model qwen4:latest

# Example on 16-32 GB classroom PCs (Intel / CPU)
./llmctl nodes provision 192.168.1.51 192.168.1.52 --model qwen3:8b
```

**If you already have PCs running Ollama on the network:**
```bash
./llmctl nodes discover --add
```
Automatically detects each node's IP, `.local` hostname, and MAC address (for Wake-on-LAN), saves them to `nodes.json`, and activates them in LiteLLM immediately.

### Step 3. Verify everything is running
```bash
./llmctl status
```
Displays a table showing which nodes are online, which model is loaded in memory, and how many active deployments LiteLLM has registered.

---

## Connecting school applications

Connect any OpenAI-compatible client using:
- **Base URL**: `http://<server-ip>:4000/v1`
- **API Key**: create a virtual key in the web UI `http://<server-ip>:4000/ui` (user `admin`, password in `.env`).
- **Model**: the configured public model alias (e.g. `qwen4` or `qwen-lite`).

| Endpoint | Purpose |
| :--- | :--- |
| `/v1/chat/completions` | OpenAI-compatible API for chats and apps |
| `/ui` | Web admin dashboard (keys, users, rate limits, external models) |
| `/model/info` | Currently active nodes and models |
| `/metrics/` | Prometheus metrics (`litellm_in_flight_requests`, `litellm_deployment_state`) with `Authorization: Bearer <KEY>` header |

### Ready-to-connect client examples

- **School web chat (Open WebUI / LibreChat)**: set `OPENAI_API_BASE_URL=http://<server-ip>:4000/v1` and an API key created in `/ui`.
- **CS / coding classes (VS Code + Continue / Cline / Aider)**: add an `OpenAI-compatible` provider pointing to `http://<server-ip>:4000/v1`.
- **Moodle tracking & grading ([EvaPocket](https://www.evagrade.com/en.html))** *(sister project for Windows, Linux & Android)*: lets teachers check submissions, generate rubrics, and grade Moodle assignments directly against the school's local cluster with 100% GDPR privacy. Just add an **OpenAI-compatible** provider in *Settings → AI* with Base URL `http://<server-ip>:4000/v1`, an API key from `/ui`, and the model alias.

---

## Daily management with `./llmctl`

All cluster operations are handled through a single CLI:

```bash
# Overall cluster and LiteLLM status
./llmctl status

# Node management
./llmctl nodes list                                   # list nodes registered in nodes.json
./llmctl nodes discover --add                         # detect Ollama nodes on LAN and add them
./llmctl nodes scan-candidates [--subnet 10.0.0.0/24] # benchmark candidate PCs over SSH
./llmctl nodes provision <ip|node|all...> [--model <model>] [--no-pull] [--upgrade-ollama] [--context <N>]  # install/upgrade/configure Ollama + GPU + max safe context
./llmctl nodes add lab1-pc1 --mdns lab1-pc1.local --mac aa:bb:cc:dd:ee:ff
./llmctl nodes rm lab1-pc1

# Model management (supports multiple profiles for mixed hardware)
./llmctl models list
./llmctl models use qwen4 qwen4:latest qwen4:35b-a3b  # expose only qwen4
./llmctl models add qwen-lite qwen3:8b qwen2.5:7b     # add lightweight profile for 16-32 GB PCs
./llmctl models drop qwen-lite                        # remove profile without deleting files on PCs
./llmctl models use --all                             # expose all installed models
./llmctl models distribute qwen4:latest               # download once from the Internet and copy over LAN
./llmctl models update [qwen4:latest] [--lan]         # update installed model(s) only on nodes that already have them
./llmctl models pull all qwen3:8b [--only-installed]  # pull a model on all active nodes (or only where installed)
./llmctl models rm all qwen3.6:latest                 # delete old models to free disk space

# Utilities
./llmctl server update-ollama [--model qwen4:latest]  # install/update local-only Ollama cache on central server for fast LAN rsync
./llmctl sync                                         # force an immediate hot sync
./llmctl wake all                                     # wake nodes via Wake-on-LAN
./llmctl warm --daemon                                # keep the model warm in memory
docker compose logs -f node-sync                      # follow the auto-sync service logs
```

---

## FAQ

**What happens if a classroom PC is turned off in the middle of a class?**
LiteLLM automatically retries the request on another available node (`num_retries: 3`, `routing_strategy: "least-busy"`), and on the next `node-sync` cycle (every 2 minutes by default) removes it from the pool without restarting the server or interrupting other users.

**Does the system automatically wake up teachers' PCs?**
No by default (`SYNC_WOL=false` in `.env`). Wake-on-LAN packets are only sent when you explicitly run `./llmctl wake <node>` or set `SYNC_WOL=true`.

**How do I update the server later without losing my configuration?**
Run `git pull` followed by `docker compose pull && docker compose up -d`. Your local files (`.env`, `nodes.json`, `config.yaml`) and PostgreSQL database remain intact.

---

## Key files

```text
├── docker-compose.yml      # Full stack: LiteLLM + PostgreSQL 16 + node-sync
├── install.sh              # Quick installer with automatic secret generation
├── llmctl                  # Unified CLI to manage nodes, hardware, and models
├── .env.example            # Environment variables template
├── nodes.example.json      # Ollama nodes template
├── config.example.yaml     # Base LiteLLM config (least-busy + Prometheus)
├── update_nodes_ip.py      # LAN discovery and hot-sync engine
├── distribute_model.py     # Gigabit LAN model replication (single Internet download)
└── keep_warm_nodes.py      # Periodic warm-up to avoid cold-load delays
```
