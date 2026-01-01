# ADR 0001 — Base, desktop e canais de instalação

- **Data:** 16/11/2026 · **Estado:** aceito (decisões do plano mestre v3, seções 3.1–3.5)

- **Atualização de 22/12/2026:** RViz e Gazebo abrem por XWayland (ADR 0010); falta ver numa VM com Plasma. ROS mais
  antigo (Humble, Jazzy) no GROS só em contêiner: decisão nº 28 de `docs/DECISOES.md`.

## Decisão
- Base **Ubuntu 26.04 LTS "Resolute"** (ROS 2 Lyrical é Tier 1 nela, com `.deb`).
- Desktop **KDE Plasma 6.6** sobre os pacotes do Kubuntu; sessão Wayland, X11 instalada como reserva.
- Kernel da Canonical, sem kernel próprio (Secure Boot e atualização de segurança de graça).
- **Sem snap.** Ordem de canais: archive Ubuntu → apt do fornecedor → nosso APT → Flatpak → AppImage.

## Consequências
- `gros-core` fixa `snapd` com prioridade negativa em `/etc/apt/preferences.d/`.
- Wayland × RViz/Gazebo continua em aberto até o spike (a) da Fase 0, que precisa de VM com vídeo.
