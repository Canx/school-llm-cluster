# 8. Resolución de problemas

Antes de tocar nada, el punto de partida más rápido son siempre estos dos comandos en el servidor central:

```bash
./llmctl status
docker compose logs -f --tail=100 node-sync
```

## El servidor no ve los nodos (red y mDNS)

**Síntoma:** un PC está encendido con Ollama corriendo, pero aparece desconectado en `./llmctl status` o no sale en `discover`.

- **Comprueba desde el servidor que Ollama responde:**
  ```bash
  curl http://<ip-del-nodo>:11434/api/tags
  ```
- **Ollama solo escucha en `localhost`:** por defecto Ollama escucha en `127.0.0.1:11434`. Revisa que su *override* de `systemd` incluya `Environment="OLLAMA_HOST=0.0.0.0:11434"` (o vuelve a ejecutar `./llmctl nodes provision <ip> --no-pull`).
- **Firewall local (`ufw`):** asegúrate de permitir el puerto `11434/tcp` desde la IP del servidor central (no hace falta abrirlo a toda la red).
- **mDNS bloqueado entre VLANs:** si el servidor y el aula están en subredes distintas, `equipo.local` no resolverá. Asigna **reserva DHCP / IP fija** al nodo y añádelo por IP; si usas autodescubrimiento, indica las subredes en `DISCOVER_SUBNET` dentro de `.env` (ej. `10.10.0.0/24,10.20.0.0/24`).

## La GPU no se está usando

**Síntoma:** un equipo con GPU dedicada o APU potente responde igual de lento que una CPU.

- **Comprueba qué está usando Ollama** en el nodo mientras genera una respuesta:
  ```bash
  ollama ps
  ```
  Debería indicar porcentaje en `GPU` (p. ej. `100% GPU`), no `100% CPU`.
- **Permisos de grupo en Linux (especialmente AMD / Intel):** el usuario `ollama` debe pertenecer a los grupos `render` y `video`. Si no, `usermod -aG render,video ollama && systemctl restart ollama`.
- **Drivers / runtime:** verifica `nvidia-smi` (NVIDIA) o `rocminfo` (AMD). Si falta el driver, Ollama cae silenciosamente a CPU.

## El PC del profesor va lento o se llena el disco

- **Revisa el *override* de `systemd`** en el nodo (`/etc/systemd/system/ollama.service.d/`): debe contener `Nice=19`, `IOSchedulingClass=idle` y `OLLAMA_KEEP_ALIVE=5m`.
- **Demasiado contexto en poca RAM:** si el equipo empieza a hacer *swap* en conversaciones largas, reprovisiónalo con un contexto menor (`--context 8192` o `16384`) o muévelo al perfil ligero (`qwen-lite`).
- **Disco lleno tras probar varios modelos:** limpia los que ya no uses con:
  ```bash
  ./llmctl models rm all <modelo-viejo>
  ```

## Respuestas lentas o cortes en la primera petición

- **Carga en frío (*cold start*):** tras 5 minutos sin uso, Ollama libera el modelo de RAM para devolvérsela al profesor. La siguiente petición puede tardar **20–40 segundos** mientras recarga desde disco. Si necesitas respuesta inmediata durante una clase o jornada, mantén el modelo cargado temporalmente con `./llmctl warm --daemon`.
- **Suspensión / hibernación del aula:** si el sistema operativo suspende los PCs tras 15 minutos sin ratón, desaparecerán del clúster aunque parezcan encendidos. Ajusta la política de energía solo en los equipos que quieras mantener disponibles.
- **Corte por *timeout*:** en `.env`, `REQUEST_TIMEOUT` controla cuánto espera LiteLLM (600 s por defecto). Auméntalo si usas modelos grandes en CPU.

## La distribución por LAN (`rsync`) falla

- **Versión antigua de Ollama:** algunos modelos nuevos requieren una versión reciente de Ollama. Actualiza el servidor (`./llmctl server update-ollama`) o el nodo (`./llmctl nodes provision <ip> --upgrade-ollama`).
- **Permisos / `sudoers`:** vuelve a ejecutar `./llmctl nodes provision <ip> --no-pull` para regenerar el *wrapper* de `sudoers` en el nodo.
- **Plan B:** si `rsync` falla en un equipo concreto, `llmctl` muestra el error y permite descargar directamente con el `pull` normal de Ollama (`./llmctl models pull <nodo> <modelo>`).

## Errores habituales en LiteLLM

- **`Model not allowed` / `401`:** la clave virtual creada en `/ui` no tiene permiso para ese alias de modelo o está caducada/revocada.
- **`No healthy deployments` / `503`:** todos los nodos que sirven ese perfil están apagados o no tienen ese modelo instalado. Comprueba `./llmctl status` y `ALLOWED_MODELS` en `.env`, y fuerza una sincronización si acabas de encender un equipo (`./llmctl sync`).
