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

- [ ] **Systemd RAM guardrail (`MemoryHigh`) for shared teacher PCs**
  - Add `MemoryHigh=<RAM - 6G>` in Ollama's systemd override during `provision` so Linux reclaims memory before a teacher's desktop starts swapping under heavy browser/VM load.

- [ ] **Per-node context length awareness**
  - Store each node's actual `context_length` in `nodes.json` and pass it as `max_input_tokens` to LiteLLM so long prompts are not silently truncated on smaller 16–32 GB nodes.

- [ ] **Faster failover for sudden power-offs**
  - Lower default light health-check interval (e.g. 30s for known nodes while keeping full subnet auto-discovery on a slower cycle) so abruptly powered-off classroom PCs are removed from LiteLLM faster.

- [ ] **Parallel & server-relayed LAN model distribution**
  - Improve `distribute_model.py` to replicate models in parallel (e.g. 3 nodes at a time) via the central server rather than relying on direct node-to-node passwordless SSH.

- [ ] **Cluster diagnostics & pull progress (`./llmctl doctor`)**
  - Add `./llmctl doctor` to check Docker, PostgreSQL, LiteLLM `/ui`, GPU group permissions, and live progress of background `ollama pull` jobs (`/tmp/ollama_pull.log`).

- [ ] **GitHub Actions CI**
  - Run `python3 -m unittest discover -s tests` and `bash -n install.sh` automatically on every push and pull request.

## Non-Goals (by design)

- **Distributed multi-PC layer splitting (e.g. OLOL-style):** fragile and slow over shared school Gigabit LANs where classroom PCs can power off at any time; running full 8B–35B models per node is much more reliable.
- **Replacing LiteLLM with a custom proxy:** LiteLLM already provides the `/ui` admin dashboard, per-department virtual API keys, rate limits, Prometheus metrics, and hybrid cloud fallback out of the box.
