# 2. Hardware y red real

## Lo que de verdad importa en el hardware del centro

Cuando alguien prueba un LLM local por primera vez suele mirar los gigahercios del procesador. En la práctica, **el cuello de botella casi siempre es otro**:

1. **Cantidad de RAM / VRAM:** decide **qué tamaño de modelo cabe** en memoria (conviene dejar margen para el sistema operativo, el navegador y la ventana de contexto).
2. **Ancho de banda de memoria:** decide **a qué velocidad escribe** (tokens por segundo). Una GPU dedicada o una APU moderna con memoria rápida es varias veces más veloz que un PC solo CPU con RAM en un solo canal (*single-channel*).
3. **Instrucciones de CPU (si no hay GPU):** `AVX2` o `AVX512` marcan una diferencia notable en equipos Intel/AMD sin gráfica dedicada.
4. **Espacio libre en disco:** un modelo de 8B ocupa ~5 GB y uno de 30B–35B puede rondar los 20 GB. El aprovisionador exige al menos **10 GB libres extra** antes de descargar nada.

### Cómo leer `./llmctl nodes scan-candidates`

En lugar de ir aula por aula mirando pegatinas, `scan-candidates` entra por SSH en los equipos de la subred, mide RAM, ancho de banda de memoria, CPU y GPU (NVIDIA, AMD o Intel) y los clasifica en perfiles prácticos:

| Categoría | Qué hardware suele haber detrás | Qué gama de modelos encaja mejor |
| :--- | :--- | :--- |
| **`HIGH`** | GPU dedicada con VRAM holgada o workstation/APU potente (64 GB+). | Modelos grandes (p. ej. 27B–35B) con contexto amplio. |
| **`MEDIUM`** | GPU de gama media o APU/CPU rápida con 32–64 GB. | Modelos medianos o grandes con contexto moderado. |
| **`CPU MEDIUM 7B-8B`** | PCs de aula o departamento con 16–32 GB de RAM y `AVX2`. | Modelos ligeros de 7B–8B (muy válidos para consultas rápidas, redacción y apoyo). |
| **`CPU LIGHT 3B-4B`** | Equipos modestos o con menos ancho de banda. | Modelos pequeños de 3B–4B (resúmenes cortos, clasificación, pruebas). |
| **`LOW RAM`** | Menos de ~16 GB disponibles. | Mejor **no** añadirlos al clúster para no perjudicar al usuario. |

!!! note "Evita casarte con un solo nombre de modelo"
    Los modelos evolucionan cada pocos meses. Piensa siempre en **dos o tres perfiles lógicos** (por ejemplo, *rápido/ligero* para PCs de 16–32 GB y *grande* para equipos potentes) y actualiza el modelo concreto por debajo cuando salga uno mejor.

## Por qué NO partimos capas de un modelo entre varios PCs

Una pregunta habitual es: *«Si tengo diez PCs de 8 GB, ¿puedo juntarlos para cargar un modelo de 70B repartido entre todos?»*.

En un instituto real la respuesta práctica es **no**:

- **La red Gigabit se convierte en un embudo:** cada token generado requiere sincronizar activaciones entre todos los equipos participantes. En una LAN compartida con tráfico de aulas, la velocidad cae a cifras inutilizables.
- **Fragilidad operativa:** si un alumno o profesor apaga *uno solo* de esos PCs al sonar el timbre, se cae el modelo entero para todo el centro.

Por eso `school-llm-cluster` apuesta por el diseño contrario: **cada nodo carga un modelo completo que quepa en su propia memoria**, y el servidor central **balancea las peticiones simultáneas** entre los nodos disponibles. Con 5 PCs de 8B no tienes un modelo de 40B, pero sí puedes atender **5 chats a la vez sin colas**, y si uno se apaga los otros 4 siguen trabajando.

## Convivencia con el profesorado y el alumnado

La condición número uno para que el clúster sobreviva en un centro es que **nadie note que está ahí** mientras da clase.

Al aprovisionar un equipo con `./llmctl nodes provision`, Ollama se configura mediante un *override* de `systemd` con varias medidas de cortesía:

- **Prioridad mínima de CPU (`Nice=19`):** el navegador, LibreOffice, el proyector o un IDE tienen prioridad absoluta.
- **Prioridad mínima de disco (`IOSchedulingClass=idle`):** cargar un modelo desde SSD/HDD no congela las aplicaciones del usuario.
- **1 petición simultánea por nodo:** evita saturar la RAM del equipo con varios contextos paralelos.
- **Reserva de RAM y disco:** calcula el contexto seguro dejando **6 GB de RAM libres** para el sistema operativo y el escritorio del profesor, y exige **10 GB libres** extra en disco.
- **Descarga automática de memoria:** tras **5 minutos** sin recibir peticiones, Ollama libera el modelo de RAM/VRAM.

!!! warning "Consumo eléctrico y Wake-on-LAN"
    Por defecto `SYNC_WOL=false` en `.env`: el servidor **no** enciende ordenadores apagados. Es lo más sensato en un instituto para evitar despertar PCs de departamentos o aulas vacías. Solo actívalo si tienes un grupo de equipos dedicados para ello, o lanza `./llmctl wake <nodo>` puntualmente.

## Requisitos de red y firewalls

### Puertos implicados

| Puerto | Protocolo | Dirección | Para qué sirve |
| :--- | :--- | :--- | :--- |
| **`4000`** | TCP | Clientes → Servidor central | API `/v1` de LiteLLM y panel web `/ui`. |
| **`11434`** | TCP | Servidor central → Nodos Ollama | Inferencia y comprobaciones de salud. |
| **`22`** | TCP | Servidor central → Nodos Ollama | Escaneo (`scan-candidates`), aprovisionamiento (`provision`) y replicación `rsync` por LAN. |

!!! info "Seguridad de red"
    El puerto **`11434`** de Ollama **no lleva autenticación** propia. Procura que solo sea accesible desde el servidor central (o la subred de administración), y expón únicamente el puerto **`4000`** de LiteLLM hacia los clientes, donde sí existen claves virtuales y cuotas.

### mDNS (`.local`) frente a IPs fijas y VLANs

- **Si todo está en la misma subred:** mDNS (`equipo.local`) permite que `node-sync` siga encontrando un nodo aunque el DHCP le cambie la IP.
- **Si el centro separa VLANs** (por ejemplo, servidores en una VLAN, aulas en otra y profesorado en otra): el tráfico multicast mDNS no cruza routers por defecto. En ese caso, configura **reservas DHCP / IPs estáticas** para los nodos, asegura la ruta TCP al `11434` desde el servidor central y registra las IPs directamente (además, puedes definir `DISCOVER_SUBNET` en `.env` con varias subredes CIDR separadas por comas).
