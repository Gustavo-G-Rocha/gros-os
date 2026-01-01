# ADR 0004 — Catálogo de software: uma lista, conferida por máquina

- **Data:** 16/11/2026 · **Estado:** aceito

- **Atualização de 22/12/2026:** itens que estavam sem saída já têm uma: `grub-btrfs` no ADR 0013, programas sem
  `.deb` no 0016, LD06/LD19 e micro-ROS no 0017, repositórios de fornecedor no 0007 e `python-control`, qcc e
  metRology no 0041.

## Decisão
Tudo que o GROS traz instalado (plano mestre, seção 8) está em **um arquivo**: `packages/metapacotes.ini`.
`tools/gerar-metapacotes.py` transforma cada seção num `.deb`; `tools/checar-pacotes.py` confere que
cada nome existe — no archive do Ubuntu 26.04 (por `apt-cache` num chroot `resolute`) e, para o ROS,
no `distribution.yaml` oficial do rosdistro. Nome que não existe quebra o `make checar`.

Cada programa entra por um canal, nesta ordem (ADR 0001): archive → apt do fornecedor → nosso APT →
Flatpak. Flatpaks e ferramentas `pipx` são listados pelo metapacote e instalados por `gros apps sync`.

## O que a conferência de 16/11/2026 mostrou

Conferidos: **332/332** pacotes do archive e **41/41** do ROS 2 Lyrical. A Full inteira (parte do
Ubuntu) se resolve sem conflito: ~5.100 pacotes, 5,6 GB de download.

Diferenças em relação ao que o plano supunha:

| Programa | O que o plano dizia | O que existe de fato | Canal adotado |
|---|---|---|---|
| **FreeCAD** | no archive | **não tem candidato** no Ubuntu 26.04 | Flatpak |
| Firefox, Thunderbird | `.deb` | no archive são só atalhos para snap | Firefox: apt da Mozilla (pendente) · Thunderbird: Flatpak |
| Qucs-S, Logisim-evolution | instalados | não existem no archive (só o Logisim antigo) | Flatpak |
| JASP, jamovi, Zotero, DBeaver, draw.io, Bottles, OrcaSlicer | — | não existem no archive | Flatpak |
| RStudio, Quarto, ProjectLibre, DuckDB, Typst, Digital, QCAD, Arduino IDE 2 | instalados | sem `.deb` no archive nem Flatpak confiável conferido | nosso APT: binário oficial do fornecedor, versão e sha256 fixos (`externos/`, ADR 0016); QCAD compilado do código-fonte — **pendente** |
| `uv`, PlatformIO | instalados | não existem no archive | `pipx` |
| `python3-control`, qcc, metRology | instalados | não existem no archive | ambiente `/opt/gros/pydata` e CRAN — pendente |
| OpenFOAM, Elmer, SageMath, Julia, HDFView | sob demanda | sem candidato no archive | repositório do projeto — pendente |
| **grub-btrfs** | parte do rollback | **não existe** no archive | empacotar nós mesmos — pendente |
| Controlador omnidirecional (`omni_wheel_drive_controller`) | "a confirmar em Lyrical" | **liberado** (ros2_controllers 6.10.1) | apt do ROS |
| LiDAR LD06/LD19 (`ldlidar_stl_ros2`), `micro_ros_agent` | drivers prontos | **sem release** para Lyrical | compilar e publicar — pendente |
| RPLIDAR (`rplidar_driver`), RealSense, usb_cam (sem `.deb`, ADR 0007), rosbridge, foxglove, Nav2 1.5.3, slam_toolbox 2.10.0 | prontos | liberados | apt do ROS |
| ROS 2 | `.deb` | nada de ROS no archive do Ubuntu; só em `packages.ros.org` | apt do ROS |
| KDE Plasma | 6.6 | 6.6.6 no archive | archive |
| `sudo` | "qual vem?" (spike D) | `sudo` 1.9.17 **e** `sudo-rs` 0.2.13, ambos "important" | — |

## Não conferido (a máquina desta conferência não alcança)
Os 15 IDs de Flatpak, `ros-dev-tools`, e os repositórios da Anthropic e da Mozilla. `make checar` na
forja fecha isso.
**Fechado em 22/11/2026** na forja pelo ADR 0007 (`make checar-fornecedores`): 15/15 IDs no Flathub,
`ros-dev-tools` com candidato do ROS, Anthropic, Mozilla e Microsoft com chave e candidato conferidos.

## Consequências
- Acrescentar ou tirar um programa é editar uma linha e rodar `make checar`.
- "Instalado ≠ rodando": o metapacote que traz um serviço (PostgreSQL, MySQL, Docker, Mosquitto) o
  desliga na primeira instalação (campo `desligar`).
- `GROS_SEM_FORNECEDOR=1` rebaixa os pacotes de fornecedor para "Suggests", para montar em rede restrita.
