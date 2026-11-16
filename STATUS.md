# STATUS — gros-os

**Atualizado:** 16/11/2026 · **Versão:** 0.1.0 · **Fase:** 0 (fundação) em andamento, início da 1 e da 4b

## Onde foi feito

Esta primeira leva foi construída numa **área de trabalho na nuvem** (Ubuntu 24.04, 2 CPUs, 8 GB,
**sem KVM e sem Docker funcionando**), não no PC A. Por isso só entrou o que dá para provar sem VM.
Tudo que precisa de VM, vídeo, ROS (`packages.ros.org` não é alcançável dali) ou do PC está na
lista "Bloqueado".

## Pronto e testado

| O quê | Prova |
|---|---|
| `distro.conf` como fonte única (nome, versão, cores, fontes) | lido pelo gerador de tema e pelo build |
| Gerador de tema `theme/gerar.py` → esquemas de cor KDE e Konsole, claro e escuro | `make tema`; INI válido; contraste WCAG conferido em teste |
| Portão de risco: classificador determinístico `agent/classificar.py` | **482/482** casos em `tests/perigosos.txt` |
| Hook `PreToolUse` `agent/hooks/portao-de-risco` (níveis 0–3, emergência, snapshot, erro nega) | pytest, de ponta a ponta com JSON real do hook |
| Fichas de liberação única `agent/ficha.py` (10 min, ação exata, consumida no uso) | pytest |
| Troca de nível `agent/definir-nivel` (falhou no meio → cai para nível 0) | pytest |
| CLI `gros`: `version`, `doctor`, `theme`, `svc`, `install/remove`, `snapshot`, `ros`, `agent` | pytest + fumaça |
| Pacotes `gros-core`, `gros-theme`, `gros-agent` (`.deb`) | `make lint` sem erro |
| Instalação num **Ubuntu 26.04 limpo** (chroot via debootstrap): instala, confere 30 itens, remove, purga | `make fumaca`: "tudo certo" |
| Roteiro da forja no PC A (`forja/`) | escrito; **não executado** |

Resumo dos testes desta data: suíte de travas 482/482 · pytest 32/32 · lintian 0 erros · fumaça 30/30.

## O que a fumaça NÃO prova
Boot, systemd vivo (zram ligando de fato, sysctl aplicado), sessão Plasma, o tema na tela, btrfs/snapper,
e o Claude Code obedecendo ao hook. Isso é VM (plano 9.5.3).

## Achados que mudam o plano (preciso do seu OK)

1. **Texto em cima do laranja no tema claro.** O plano (6.2, regra 3) manda usar texto escuro sobre o
   laranja. Medido: no tema claro (`#B8532B`) o texto escuro dá **3,71:1** — reprova. Branco dá **4,87:1**.
   Deixei um token novo, `texto_sobre_destaque`: escuro no tema escuro, **branco no tema claro**. Vale?
2. **`sudo` sem senha enfraquece o piso fixo.** Com `NOPASSWD: ALL` (apêndice D), qualquer programa que
   o portão não consegue ler por dentro — um `make`, um script Python — pode chamar `sudo` lá dentro e
   passar por baixo. O portão lê o texto do comando, não o que o programa faz depois. Proposta para a
   etapa 4b: em vez de `NOPASSWD: ALL`, o `sudo` do agente passa por um intermediário do lado do root
   que roda o mesmo classificador em cada comando de verdade. Até lá: o nível 3 só roda em VM.
   Já mitigado: script de shell tem o conteúdo lido e classificado; script Python/Node como root e
   "baixou e executou" caem no piso.
3. **Instalação nova nasce no nível 1, não no 3.** O pacote sozinho não liga o controle total; quem
   liga é o assistente de primeiro boot (depois da tela de riscos) ou `gros agent level 3`. Sem arquivo
   de nível, o portão trata o agente como desligado.
4. **Licença.** Pus GPL-3+ nos pacotes como provisório. Diga se quer outra.
5. **Endereço do mantenedor** nos pacotes: usei `gustavo-g-r@users.noreply.github.com`. Troco se quiser.

## Spikes da Fase 0 (plano 5.15)

| # | Estado | Evidência |
|---|---|---|
| B (hooks gerenciados cobrem MCP) | parcial | docs confirmam `/etc/claude-code/managed-settings.d/*.json` e matcher regex para `mcp__gros__.*`; falta rodar com o Claude Code |
| D (qual sudo no 26.04) | parcial | o archive tem `sudo` 1.9.17p2 e `sudo-rs` 0.2.13, os dois prioridade "important"; falta ver qual responde por `/usr/bin/sudo` numa instalação de verdade e que log oferece |
| I (bypass respeita deny/hooks) | aberto | a doc de hooks não diz; precisa de teste com o Claude Code |
| J (liberação única) | resolvido no desenho | ficha com hash da ação + validade, testada; falta o teste com `sudo` real |
| A, C, E, F, G, H, K, L, M, N | abertos | precisam de VM, do Claude Code logado ou do PC |

Confirmado no archive do Ubuntu 26.04: Plasma 6.6.4, snapper, etckeeper, systemd-zram-generator,
earlyoom, fonts-inter, fonts-jetbrains-mono, bubblewrap.

## Bloqueado — depende de você

1. **Repositório `gros-os` no GitHub** (plano 9.4) com acesso de escrita para o Claude. Ainda não existe.
2. **Forja no PC A**: seguir `forja/LEIA-ME.md` (~15 min). Sem isso não há VM nem ROS.
3. **Coleta de hardware** dos dois PCs (comandos em `forja/LEIA-ME.md` e no plano 9.6).
4. Colocar uma cópia do `PLANO_MESTRE_GROS.md` (do Project no claude.ai) em `docs/`.

## Próximos passos (na forja, nesta ordem)

1. Rodar `forja/preparar-forja.sh` → resposta do spike N (KVM aninhado).
2. `gros-lab`: criar a VM `a-normal` com Kubuntu 26.04 → **linha de base medida** (RAM ociosa, boot).
3. Na VM: instalar os três `.deb`, conferir zram/sysctl vivos e os dois temas na tela (primeiras capturas).
4. `gros-ros` + `instalar.sh` → portão da Fase 1 (`gros sim tb3` navega até uma meta).
5. Instalar o Claude Code na VM e rodar a suíte de travas **através dele** (spikes B, I, J) antes de
   qualquer coisa no nível 3.
6. Decidir o achado 2 (sudo) e implementar.

## Como conferir tudo de novo
```
make teste && make lint && sudo make fumaca
```
