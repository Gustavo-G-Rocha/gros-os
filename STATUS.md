# STATUS — gros-os

**Atualizado:** 16/11/2026 (2ª leva) · **Versão:** 0.1.0 · **Fases:** 0 quase fechada · 1, 5 e 6 começadas · 4b começada

> **Como continuar:** [`docs/COMO-CONTINUAR.md`](docs/COMO-CONTINUAR.md) — roteiro na ordem, com comandos.

## Onde foi feito

Tudo até aqui foi construído numa **máquina da nuvem** (Ubuntu 24.04, 2 CPUs, 8 GB), não no PC A.
Limites dela, que explicam o que falta:

| Limite | Consequência |
|---|---|
| não alcança `packages.ros.org`, repositórios da Anthropic e da Mozilla, nem o Flathub | a ISO montada lá **não tem ROS, Claude, Firefox nem Flatpaks** |
| sem KVM (VM só por emulação, ~20× mais lenta) | boot da ISO testado; **instalação pelo Calamares não** |
| não entrega arquivo de 2,6 GB | a ISO de teste ficou lá; o zip leva a **receita** que a reconstrói |

## Pronto e testado

| O quê | Prova |
|---|---|
| `distro.conf` como fonte única (nome, versão, cores, fontes) | lido pelo tema, pelo build e pela ISO |
| Tema: esquemas de cor KDE e Konsole claro/escuro, padrões do Plasma, 4 perfis do Konsole | `make tema`; contraste WCAG conferido em teste |
| Portão de risco (classificador determinístico + hook `PreToolUse`) | **482/482** casos · pytest de ponta a ponta |
| Fichas de liberação única · troca de nível à prova de falha | pytest |
| CLI `gros`: `version`, `doctor`, `theme`, `svc`, `install/remove`, `apps`, `snapshot`, `ros`, `agent` | pytest + fumaça |
| **Catálogo completo do plano** em `packages/metapacotes.ini` → 25 metapacotes | **332/332** pacotes do Ubuntu e **41/41** do ROS Lyrical conferidos (`make checar`) |
| 30 pacotes `.deb` (5 de verdade + 25 metapacotes) | `make deb`; `make lint` sem erro |
| Instalação dos pacotes-base num Ubuntu 26.04 limpo | `make fumaca`: tudo certo |
| A **Full inteira** (parte do Ubuntu) se resolve sem conflito | simulação do apt: ~5.100 pacotes, 5,6 GB de download |
| **Receita da ISO** `iso/construir.sh` (BIOS + UEFI/Secure Boot, casper, Calamares) | ISO Lite sem fornecedor montada: 2,6 GB, 1.834 pacotes |
| **Boot da ISO em UEFI** (QEMU/OVMF, emulado) | chegou ao sistema e à sessão gráfica; área de trabalho **não** comprovada — ver "Boot" abaixo |
| `gros-desktop` na prática | na ISO: Plasma 6.6.6 instalado, **snapd ausente**, ModemManager removido, brltty ausente |

Resumo dos testes: travas 482/482 · pytest 33/33 · lintian 0 erros · fumaça 30/30.

### Boot
Teste de 16/11/2026: ISO Lite sem fornecedor, QEMU + OVMF (UEFI), 2 vCPUs, 4 GB, **emulado** (sem KVM).
Capturas em `docs/evidencias/`.

| Etapa | Resultado |
|---|---|
| Firmware UEFI → shim assinado → GRUB assinado → kernel 7.0 | **ok** |
| casper monta o squashfs; systemd sobe | **ok** |
| Idioma pt-BR, teclado ABNT2, fuso de São Paulo, hostname `gros` | **ok** (mensagens e teclado conferidos no console) |
| Usuário ao vivo `gros` e login | **ok** |
| `gros doctor` dentro do sistema | **ok**: zram **ativo**, snapd/ModemManager/brltty ausentes, agente no nível 1 |
| Login automático no SDDM e início da sessão Plasma (Wayland) | **ok** pelo log (`Session started`, `kwin_wayland` rodando) |
| Tela de bloqueio do Plasma | **ok**: desenhada com a fonte Inter, em pt-BR |
| **Área de trabalho do Plasma visível, com o tema do GROS** | **NÃO comprovado**: na emulação o compositor ficou "hanging", a tela ficou preta com cursor por 5 min e bloqueou. Precisa de KVM para fechar. |

Ajustes feitos **depois** deste teste, ainda não re-testados em boot: papel de parede padrão do Plasma
como dependência (a área de trabalho estava sem fundo), bloqueio de tela desligado na sessão ao vivo,
`gros doctor` deixa de acusar "falha de disco" na sessão ao vivo. Pendente: usuário ao vivo fora dos
grupos `dialout`/`video`/`kvm`. A ISO que ficou na nuvem é a de **antes** desses ajustes.

## Escrito, mas NÃO testado (não confie antes de rodar)

| O quê | Por que não foi testado | Onde testar |
|---|---|---|
| Instalador Calamares (`iso/calamares/`): btrfs, subvolumes, bootloader no disco | instalar em VM emulada levaria horas | forja com KVM |
| `gros-primeiro-boot` (liga o snapper no 1º boot em btrfs) | precisa de sistema instalado em btrfs | forja |
| Boot em BIOS e com CPU sem AVX2 (`--cpu IvyBridge`) | tempo de emulação | forja: `lab/testar-iso.sh … bios --cpu IvyBridge` |
| Etapas `repos` (ROS) e `apps` (Flatpak) da ISO | repositórios inalcançáveis | forja ou CI |
| `forja/preparar-forja.sh` | precisa do WSL2 do PC A | PC A |
| `gros apps sync`, `gros theme`, `gros svc`, `gros snapshot` contra o sistema real | precisam de sessão Plasma / systemd vivo / btrfs | VM |
| Desligamento de serviços pelos metapacotes (PostgreSQL, Docker…) | só instalei a Lite | VM com a Full |

## Ainda não existe

`gros sim` · `gros bench` · `gros mode ros` · perfis `lite` medidos · `gros-mcp` · skills · widget do
agente · rotinas · Remote Control · assistente de primeiro boot · repositório APT do GROS ·
`grub-btrfs` · tema de SDDM/Plymouth/GRUB · logo e wallpaper · drivers LD06/LD19 e micro-ROS agent
compilados · `gros-lab` (gestão de VMs) · corpus de arquivos de teste. A lista ordenada, com portões,
está em `docs/COMO-CONTINUAR.md` (2.6).

## Achados que mudam o plano (preciso do seu OK)

1. **Texto sobre o laranja no tema claro**: texto escuro dá 3,71:1 (reprova); branco dá 4,87:1. Deixei branco.
2. **`sudo` sem senha passa por baixo do piso fixo** (um `make` ou script pode chamar `sudo` por dentro).
   Proposta: intermediário do lado do root que reclassifica cada comando. Até decidir, nível 3 só em VM.
3. **Instalação nova nasce no nível 1**; o 3 é ligado no primeiro boot ou por `gros agent level 3`.
4. **FreeCAD não está no Ubuntu 26.04** → vai por Flatpak. Mesma coisa para Qucs-S, JASP, jamovi, Zotero,
   DBeaver, draw.io, Bottles, OrcaSlicer e Thunderbird. Lista completa em `docs/adr/0004-catalogo-de-software.md`.
5. **`grub-btrfs` não existe no archive**: o "boot num snapshot pelo GRUB" depende de empacotarmos.
6. **LiDAR LD06/LD19 e micro-ROS agent não têm release para Lyrical**: precisam ser compilados por nós.
   (Boa notícia: o controlador omnidirecional e os drivers RPLIDAR/RealSense estão liberados.)
7. **Custo da Full**: ~5.100 pacotes do Ubuntu, 5,6 GB de download, antes de ROS e Flatpaks. A ISO Full
   vai passar de 8 GB — não cabe no limite de 2 GB do GitHub Releases (o plano já previa hospedar fora).
8. **Largura do costmap local é número inteiro no Nav2**: o "2,5 × 2,5 m" do perfil `lite` (plano 7.5) não
   existe; fica 3 m ou cai para 2 m. Decide-se medindo.
9. Licença GPL-3+ e e-mail `gustavo-g-r@users.noreply.github.com` nos pacotes são **provisórios**.
10. Logo, ícone e tela de boas-vindas do instalador são **provisórios** (texto "GROS" em âmbar).

## Spikes da Fase 0 (plano 5.15)

| # | Estado | Evidência |
|---|---|---|
| (b) método de build da ISO | **respondido** | ADR 0005: receita própria; ISO montada e inicializada |
| B hooks gerenciados | parcial | docs confirmam `managed-settings.d` e matcher regex; falta rodar com o Claude Code |
| D qual sudo no 26.04 | parcial | `sudo` 1.9.17 e `sudo-rs` 0.2.13, ambos "important"; na ISO entrou o `sudo` clássico como dependência |
| I bypass respeita deny/hooks | aberto | precisa do Claude Code |
| J liberação única | resolvido no desenho | ficha testada; falta com `sudo` real |
| K roda sem AVX2 | aberto | `lab/testar-iso.sh … --cpu IvyBridge` pronto para rodar |
| A, C, E, F, G, H, L, M, N, (a), (c), (d) | abertos | precisam de KVM, do Claude Code logado ou do PC |

## Bloqueado — depende de você
1. Repositório `gros-os` no GitHub (o zip já vem com o histórico do git; é só dar `push`).
2. Forja no PC A: `forja/LEIA-ME.md`.
3. Coleta de hardware dos dois PCs (comandos em `forja/LEIA-ME.md`).
4. Cópia do `PLANO_MESTRE_GROS.md` em `docs/`.
5. Respostas aos achados 1, 2, 3 e 9.

## Como conferir tudo de novo
```
make teste && make lint && sudo make fumaca && sudo make checar
```
