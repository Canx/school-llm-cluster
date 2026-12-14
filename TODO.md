# Roadmap & TODO

Planned improvements focused on real-world school and campus deployments.

## Planned Features

- [ ] **Real-world node benchmark (`./llmctl bench`) + automatic routing weights**
  - Run a short prompt against every active Ollama node to measure real **tokens/s** and **time-to-first-token (TTFT)**.
  - Optionally assign LiteLLM routing weights so faster GPU/APU workstations handle more traffic than slower CPU-only PCs.

- [ ] **Graceful node/classroom pause & resume (`./llmctl nodes pause` / `resume`)**
  - Temporarily drain specific nodes or a whole lab (e.g., during exams or heavy VM/video editing classes) via LiteLLM hot-sync without interrupting in-flight requests, and re-enable them with a single command.

- [ ] **School-hours smart warm-up**
  - Extend `keep_warm_nodes.py` / `node-sync` with a configurable active window (e.g., `WARM_SCHEDULE=Mon-Fri 08:00-15:00`) to avoid 20–40s cold-load delays during class hours while freeing RAM outside school hours.

- [ ] **Optional Open WebUI profile in `docker-compose.yml` (`--profile chat`)**
  - Add an opt-in `open-webui` service pre-configured against `http://litellm:4000/v1` so schools can spin up a private ChatGPT-like portal with `docker compose --profile chat up -d`, while keeping the default stack minimal for API-only setups (EvaPocket, VS Code, Moodle, etc.).

- [ ] **Quick guide for Windows Ollama nodes**
  - Document a PowerShell one-liner to expose `OLLAMA_HOST=0.0.0.0:11434` and open the Windows Firewall rule so existing Windows lab PCs can be auto-discovered by `./llmctl nodes discover --add`.

## Non-Goals (by design)

- **Distributed multi-PC layer splitting (e.g. OLOL-style):** fragile and slow over shared school Gigabit LANs where classroom PCs can power off at any time; running full 8B–35B models per node is much more reliable.
- **Replacing LiteLLM with a custom proxy:** LiteLLM already provides the `/ui` admin dashboard, per-department virtual API keys, rate limits, Prometheus metrics, and hybrid cloud fallback out of the box.
