# Plan de diseño: autenticación en nodos Ollama mediante mini-proxy (`Caddy`)

> **Estado:** Propuesta / pendiente de implementación  
> **Objetivo:** Evitar que cualquier equipo de la LAN pueda llamar directamente a Ollama (saltarse LiteLLM, consultar sin cuota, borrar modelos con `DELETE /api/delete` o llenar el disco con `POST /api/pull`), manteniendo el despliegue sencillo, multi-distro (sin exigir Docker en los nodos), reversible y compatible con instalaciones actuales.

---

## 1. Contexto y motivo

Ollama no dispone de autenticación nativa por API key para su servidor local (`OLLAMA_API_KEY` solo autentica contra `ollama.com`). Actualmente `./llmctl nodes provision` expone Ollama en `0.0.0.0:11434`.

Una ventaja importante de `school-llm-cluster` es que `update_nodes_ip.py` ya registra los nodos en LiteLLM como endpoints compatibles con OpenAI:

```python
"litellm_params": {
    "model": f"openai/{ollama_model}",
    "api_base": f"http://{node['ip']}:11434/v1",
    "api_key": "ollama",
    "timeout": REQUEST_TIMEOUT,
}
```

Por tanto, **LiteLLM ya envía la cabecera `Authorization: Bearer <api_key>` de forma nativa** en cada petición a los nodos.

---

## 2. Decisiones de diseño

### 2.1 Proxy elegido: `Caddy` (binario estático único)
- **Máxima compatibilidad entre distros Linux** (Debian, Ubuntu, LliureX, Fedora, Arch, openSUSE…): mismo binario `/usr/local/bin/caddy` (descargado de las releases oficiales según `uname -m`: `amd64` / `arm64`), misma unidad `systemd` y misma ruta de configuración en todas partes.
- **Sin Docker en los nodos** y sin lidiar con diferencias entre `apt`/`dnf`/`pacman`, `www-data` vs `nginx` ni `sites-available` vs `conf.d`.
- **Sin conflictos con puertos 80/443** ni con un `nginx`/`apache` previo del equipo, y con `admin off` para no abrir tampoco el puerto administrativo interno `2019`.
- **Consumo ligero** (~15–20 MB de RAM) y listo si en el futuro se quiere añadir HTTPS interno con una sola línea.

### 2.2 Esquema de puertos (evitar colisión `EADDRINUSE` y respetar firewalls existentes)
En Linux no se puede escuchar simultáneamente en `127.0.0.1:11434` y `0.0.0.0:11434`. Para **no cambiar el puerto externo `11434`** (y no romper reglas de VLAN/firewall existentes ni depender de una IP fija):

- **Ollama** pasa a escuchar solo en loopback: `127.0.0.1:11435`.
- **`Caddy` (`ollama-proxy.service`)** escucha en `:11434`, valida `Authorization: Bearer <OLLAMA_NODE_KEY>` y reenvía a `127.0.0.1:11435`.
- Se añade `/etc/profile.d/ollama.sh` con `export OLLAMA_HOST=127.0.0.1:11435` para que comandos manuales como `ollama ps` u `ollama list` en el nodo sigan funcionando sin pasar variables a mano.

*(Alternativa descartada: dejar Ollama en `127.0.0.1:11434` y poner el proxy en `11435` obligaría a abrir un puerto nuevo en VLANs; escuchar solo en `<LAN_IP>:11434` se rompería si el DHCP cambia la IP del nodo).*

### 2.3 Secreto compartido y compatibilidad hacia atrás
- Nueva variable en `.env` (y `.env.example`):
  ```bash
  # Optional shared Bearer token protecting Ollama nodes behind Caddy.
  # Leave empty for legacy unauthenticated LAN mode.
  OLLAMA_NODE_KEY=
  ```
- `./install.sh` genera automáticamente `OLLAMA_NODE_KEY` en instalaciones nuevas (con `openssl rand -hex 24`).
- Si `OLLAMA_NODE_KEY` está **vacía**, todo funciona exactamente como hoy (retrocompatible).
- Si `OLLAMA_NODE_KEY` está **definida**, `./llmctl nodes provision` activa automáticamente el modo protegido con Caddy y el servidor envía `Authorization: Bearer <OLLAMA_NODE_KEY>` en todas sus peticiones.

### 2.4 Configuración mínima en el nodo

**1. Usuario de sistema dedicado (sin shell ni `sudo`):**
`useradd --system --no-create-home --shell /usr/sbin/nologin ollama-proxy` (idempotente).

**2. `/etc/ollama-proxy/Caddyfile`** (permisos `root:ollama-proxy`, modo `0640` para que usuarios sin privilegios del PC no puedan leer el token):

```caddyfile
{
	admin off
	auto_https off
}

:11434 {
	@authorized header Authorization "Bearer __OLLAMA_NODE_KEY__"

	handle @authorized {
		reverse_proxy 127.0.0.1:11435 {
			header_up Host localhost:11435
			header_up -Authorization
			flush_interval -1
			transport http {
				read_timeout 600s
				write_timeout 600s
			}
		}
	}

	handle {
		header Content-Type application/json
		respond `{"error":"Unauthorized"}` 401
	}
}
```

**3. `/etc/systemd/system/ollama-proxy.service`:**

```ini
[Unit]
Description=Ollama Auth Reverse Proxy (Caddy)
After=network-online.target ollama.service
Wants=network-online.target

[Service]
Type=notify
User=ollama-proxy
Group=ollama-proxy
ExecStart=/usr/local/bin/caddy run --config /etc/ollama-proxy/Caddyfile --adapter caddyfile
ExecReload=/usr/local/bin/caddy reload --config /etc/ollama-proxy/Caddyfile --adapter caddyfile --force
TimeoutStopSec=5s
Restart=on-failure
RestartSec=2s
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true

[Install]
WantedBy=multi-user.target
```

> **Nota sobre seguridad:** como `11434` es un puerto no privilegiado (>1024), `ollama-proxy` no necesita `CAP_NET_BIND_SERVICE` ni `root`. Además, si el nodo tiene firewall (`ufw`/`nftables`), se puede restringir `11434/tcp` a la IP del servidor central como defensa en profundidad.

---

## 3. Cambios necesarios archivo por archivo

### 1. `.env.example` e `install.sh`
- Documentar `OLLAMA_NODE_KEY=` en `.env.example`.
- En `install.sh`, generar un token aleatorio (`openssl rand -hex 24`) para instalaciones nuevas.

### 2. `update_nodes_ip.py`
- Cargar `OLLAMA_NODE_KEY` desde `.env` (con hot-reload en cada ciclo, como el resto de variables).
- Crear un helper `_ollama_headers()` que devuelva `{"Authorization": f"Bearer {OLLAMA_NODE_KEY}"}` cuando esté definido, o `{}` si está vacío.
- Pasar `_ollama_headers()` en todas las llamadas a Ollama:
  - `/api/version` (línea ~321)
  - `/api/tags` (línea ~392)
  - `/api/ps` (línea ~402)
  - Detección en `discover` (línea ~487): usar el helper si hay clave.
- En la construcción de `desired[dep_id]["litellm_params"]` (líneas ~637 y ~656):
  - Cambiar `"api_key": "ollama"` por `"api_key": OLLAMA_NODE_KEY or "ollama"`.
- En la comparación de *deployments* existentes (línea ~751):
  - Incluir `cur_params.get("api_key") != want_params["api_key"]` para que al activar o rotar `OLLAMA_NODE_KEY` se actualicen automáticamente los *deployments* en LiteLLM sin borrarlos a mano.

### 3. `keep_warm_nodes.py`
- Leer `OLLAMA_NODE_KEY` desde `.env` / entorno.
- Añadir la cabecera `Authorization: Bearer <OLLAMA_NODE_KEY>` en `POST /api/generate` (línea ~25) cuando esté definida.

### 4. `llmctl`
- En las llamadas HTTP directas a nodos (`/api/pull`, `/api/delete`, verificación tras `provision`), reutilizar el helper de cabeceras de `update_nodes_ip.py`.
- En `_provision_single_host` (cuando `OLLAMA_NODE_KEY` está configurada, y opcionalmente con flag `--no-auth-proxy` para desactivarlo):
  1. Comprobar si `/usr/local/bin/caddy` existe; si no, descargar la release oficial fijada (p. ej. `CADDY_VERSION=2.x.x`) para `uname -m` (`amd64`/`arm64`) desde GitHub y verificar su SHA-256 antes de instalarlo con `chmod 0755`.
  2. Crear el usuario de sistema `ollama-proxy` si no existe.
  3. Configurar Ollama en `127.0.0.1:11435` dentro del *override* de `systemd` y reiniciar `ollama`.
  4. Escribir `/etc/profile.d/ollama.sh` con `export OLLAMA_HOST=127.0.0.1:11435`.
  5. Escribir `/etc/ollama-proxy/Caddyfile` (`root:ollama-proxy`, `0640`), validar con `caddy validate --config /etc/ollama-proxy/Caddyfile --adapter caddyfile`, escribir `ollama-proxy.service` y hacer `systemctl enable --now ollama-proxy` (o `reload` si ya estaba activo).
  6. Verificar `http://<ip>:11434/api/tags` **sin** token (esperar `401`) y **con** token (esperar `200`).
- Revisar que el *wrapper* de `sudoers` / `rsync` / `ollama pull` local en el nodo pase `OLLAMA_HOST=127.0.0.1:11435` cuando proceda.
- **Rotación de clave:** cambiar `OLLAMA_NODE_KEY` en `.env` y ejecutar `./llmctl nodes provision all --no-pull` + `./llmctl sync`.
- *(Mejora futura opcional: cachear el binario de Caddy en el servidor central y copiarlo por `scp`/`rsync` igual que los modelos si un nodo no tiene salida a GitHub).*

### 5. Documentación (`docs/` y `README*.md`)
- Actualizar `docs/02-hardware-y-red.md`, `docs/04-despliegue.md`, `docs/07-gobernanza-rgpd.md` y `docs/08-problemas.md` (incluir el caso `401` tras rotar `OLLAMA_NODE_KEY`, `ollama-proxy.service` y `127.0.0.1:11435`).
- Añadir mención breve en `README.md` y `README.es.md`.
- *(Después de esto, traducir `docs/` al inglés).*

---

## 4. Plan de pruebas y verificación

### Tests unitarios (`tests/`)
- `_ollama_headers()` devuelve `{}` sin clave y `Bearer <key>` con clave.
- `desired[dep_id]["litellm_params"]["api_key"]` usa `OLLAMA_NODE_KEY` cuando existe y `"ollama"` como respaldo.
- La detección de cambios en `sync` marca un *deployment* para actualizar si cambia `api_key`.
- La plantilla de `Caddyfile` generada incluye `admin off`, `auto_https off`, `flush_interval -1` y valida/escapa correctamente caracteres especiales del token.

### Prueba manual en 1 nodo piloto
1. Definir `OLLAMA_NODE_KEY` en `.env`.
2. Ejecutar `./llmctl nodes provision <ip-piloto> --no-pull`.
3. Comprobar desde otro PC de la LAN:
   - `curl -i http://<ip-piloto>:11434/api/tags` → debe devolver **`401 Unauthorized`**.
   - `curl -i -X DELETE http://<ip-piloto>:11434/api/delete -d '{"name":"qwen3:8b"}'` → debe devolver **`401 Unauthorized`**.
   - `curl -i -H "Authorization: Bearer <KEY>" http://<ip-piloto>:11434/api/tags` → debe devolver **`200 OK`**.
4. Comprobar `ss -tlnp | grep 1143` en el nodo: `11435` solo en `127.0.0.1`, `11434` en `caddy`.
5. Comprobar una petición completa con *streaming* a través de LiteLLM (`http://<servidor>:4000/v1/chat/completions`).
6. Comprobar rotación: cambiar `OLLAMA_NODE_KEY`, reprovisionar con `--no-pull`, ejecutar `./llmctl sync` y verificar que LiteLLM vuelve a responder.

---

## 5. Limitaciones conocidas (fuera de alcance en esta fase)

- **Cifrado en tránsito (HTTPS):** el tráfico entre el servidor LiteLLM y Caddy sigue yendo en HTTP plano dentro de la LAN (el token protege frente a accesos no autorizados y spoofing de IP, no frente a un atacante con capacidad de capturar paquetes en el switch). Si hiciera falta cifrado, Caddy permite activar TLS interno autofirmado en una fase posterior.
- **Usuario sentado físicamente en el propio nodo:** en un PC con terminal abierta, un usuario local podría llamar a `127.0.0.1:11435` (no al `11434` porque no puede leer el `Caddyfile` `0640`). Si el nodo es un PC de alumnado, se puede añadir una regla opcional `iptables -m owner` para restringir `11435` a los usuarios `ollama` y `ollama-proxy`.
- **Nodos Windows:** este plan cubre nodos Linux con `systemd` (aunque Caddy también tiene binario nativo para Windows si se añade soporte en el futuro).
