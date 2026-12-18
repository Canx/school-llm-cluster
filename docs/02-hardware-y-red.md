# 2. Hardware y red real

!!! note "Borrador"
    Capítulo en construcción.

## Lo que de verdad importa en el hardware del centro

- **VRAM / RAM y ancho de banda de memoria** (el cuello de botella real, más allá de los GHz de la CPU).
- Equipos solo CPU (16–32 GB) vs. APU AMD / GPU dedicada (32–64 GB+).
- Cómo interpretar las categorías que devuelve `./llmctl nodes scan-candidates` (`HIGH`, `MEDIUM`, `CPU MEDIUM`, `CPU LIGHT`, `LOW RAM`).
- Qué gama de modelos esperar en cada perfil (sin atarse a una única versión concreta).

## Por qué NO partimos capas de un modelo entre varios PCs

- Realidad de una LAN Gigabit compartida en un instituto: latencia, tráfico de aula y equipos que se apagan sin avisar.
- Por qué un modelo completo por nodo + balanceo de peticiones es mucho más fiable.

## Convivencia con el profesorado y el alumnado

- Qué ocurre cuando alguien usa el PC mientras sirve inferencia (`Nice=19`, `IOSchedulingClass=idle`, 1 petición simultánea, liberación tras 5 min).
- Margen de seguridad de RAM (6 GB reservados) y disco (10 GB libres).
- Consumo eléctrico, ruido de ventiladores y cuándo merece la pena (o no) activar Wake-on-LAN.

## Requisitos de red y firewalls

- Puertos implicados (LiteLLM `4000`, Ollama `11434`, SSH `22`).
- mDNS (`.local`) vs. IPs estáticas o reservas DHCP.
- Qué pasa si el centro separa profesorado, alumnado y servidores en **VLANs** distintas.
