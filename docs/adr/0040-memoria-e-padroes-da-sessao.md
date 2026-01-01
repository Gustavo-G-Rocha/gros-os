# ADR 0040 — Faltou RAM e a sessão fica; padrões da sessão Plasma e SSH com clique

- **Data:** 22/12/2026 · **Estado:** aceito; falta a VM (regra 5 não se aplica: não mexe em boot, disco nem travas, mas
  RAM, tempo de login e teclado de verdade só se medem lá) · plano 5.4, 6.6, 6.7, 7.1, 7.2 e 7.7

## 1. Falta de RAM: systemd-oomd vigiando só os programas
O Ubuntu, com o `systemd-oomd` instalado, vigia a sessão inteira (`user@.service`): KWin e plasmashell ficam entre os
candidatos. No GROS quem pede vigia são a `app.slice` e a `background.slice` do usuário, por pressão (50%) e por swap. O
Plasma mora na `session.slice` e o SDDM na `system.slice`: não são candidatos. Tudo em drop-ins do `gros-desktop`.

- `plasma-*.service`: `ManagedOOMPreference=omit`, para o caso de alguém voltar a vigiar a sessão; `OOMScoreAdjust=100`
  contra 200 dos programas, se quem agir for o kernel; `OOMPolicy=continue`, porque com o padrão um filho morto encerraria o KWin.
- Konsole: `OOMPolicy=continue`. Se o kernel matar um programa, as outras abas ficam.
- Limite do swap em 80%. O zram enche antes de a RAM parecer esgotada, mas o oomd só age com RAM **e** swap acima do limite.

Medido numa VM do GitHub (Ubuntu 26.04, 8 GB, zram de 4 GB, Plasma 6.6.7, script em `git show d8a6579:tests/sessao-maquina.sh`):

| Programa guloso num Konsole | Limite | Morto depois de | Swap usado no corte |
|---|---|---|---|
| dado aleatório, sem freio | 80% | 12,5 s, com 6,9 GB | 81% |
| comprime 2:1, sem freio | 80% | 16,7 s, com 8,2 GB | 82% |
| comprime 2:1, 300 MB/s | 80% | 33,4 s, com 8,4 GB | 82% |
| dado aleatório, sem freio | 90% | 10,1 s, com 7,1 GB | subiu de 92% a 98%, com quatro ordens de corte |

Morreu **só a aba**, não o Konsole: o Konsole 25.12 põe cada aba num grupo próprio (`tab(PID).scope`), e o oomd corta o
grupo menor. KWin e Xwayland ficaram no mesmo PID. O plasmashell daquela máquina reiniciava sozinho, com aviso de pasta de
configuração sem permissão de escrita, então o PID dele não serviu de prova: fica para o `caso-memoria.py` (k38) na VM.
O earlyoom ficou de fora: o oomd serviu, e ele escolhe por processo, sem saber o que é da sessão.

Não coberto: na sessão "GROS Sim" o Konsole é filho do KWin e o mesmo grupo tem os dois, então vigiar ali derrubaria a
sessão; quem age é o kernel. O mesmo vale para serviço do sistema (banco, Docker).

`gros doctor` ganhou a linha "falta de RAM" (`doctor_memoria.py`).

## 2. Discover
`plasma-discover` com Flatpak. O backend de snap e o notificador vêm como Recommends dele: entram no `Conflicts`, o único
jeito que vale também na primeira instalação. Medido, o notificador custaria 11 MB em todo login e acordaria o PackageKit
(33 MB). Quem avisa de correção de segurança é a atualização automática do ADR 0025.

O PackageKit traz um gancho que o acorda no fim de **todo** apt. O `gros-desktop` desvia esse arquivo (`dpkg-divert`) e põe
outro, que só avisa se ele já estiver de pé. Descartados: `#clear` no `apt.conf.d` (apagaria também o gancho do etckeeper) e
`ExecCondition` no serviço (o D-Bus fica esperando a ativação e cada apt demorou 7 s).

## 3. KRunner, KWin e Meta+T
- `krunnerrc` lista só o que **sai**. Ligados: programas, Configurações, calculadora, unidades, lugares, pastas e
  endereços, recentes, comando, janelas, sessão e energia. Plugin novo segue ligado, o `claude:` do ADR 0043 inclusive. Vale
  também para a busca do menu, que usa a mesma lista.
- `kwinrc`: saíram `LatencyPolicy` e `contrastEnabled`; nenhuma das duas existe no KWin 6.6.
- Meta+T abre o Konsole; o editor de ladrilhos do KWin fica sem tecla. No `/etc/skel`, pelo motivo do ADR 0010 §5: vale para
  usuário novo.

## 4. Splash: um só, o do tema
O `ksplashrc` do `gros-desktop` dizia "sem splash" e nunca valeu: já no primeiro login o Plasma grava o splash do tema em
`~/.config/kdedefaults`, que vence o `/etc/xdg`. O arquivo morto saiu e ficou o simples, que é o do plano 7.2. O
`caso-sessao.py` mede o login com e sem; se o splash custar mais de 1 s ele reprova, e aí o splash sai do tema
(`theme/identidade.py`: a pasta `contents/splash` e o `[ksplashrc]`).

## 5. SSH: um clique por uso
`AddKeysToAgent confirm` em `/etc/ssh/ssh_config.d/50-gros.conf`. No 1º uso você digita a senha da chave; nos seguintes, o
`ssh-agent` abre uma janela. Quem ele chama é `/usr/lib/gros/ssh-askpass`, que passa a pergunta ao `ksshaskpass` com três cuidados:

- **O agente não responde por você:** o caminho está na unidade do `ssh-agent`, e `systemctl --user set-environment
  SSH_ASKPASS=…` não o troca; a janela é Wayland nativa mesmo em Modo ROS, porque no XWayland um `xdotool` clicaria nela.
- **A senha da chave não vai para a carteira:** o `ksshaskpass` devolveria sozinho a senha guardada no KWallet, sem clique.
  Só ela é pedida pelo `kdialog`; senha de git por https segue no `ksshaskpass`.
- **Sem tela, nega.**

Limite: chave **sem senha** é lida direto do disco, e aí não há clique que segure. Um processo com a sua conta também pode
trocar a unidade do `ssh-agent`; barrar isso é do classificador.

## Refazer
`sudo make fumaca-sessao` (KWin, KRunner, apt e SSH num chroot) e, na VM, `lab/vbox/caso-sessao.py` e o `caso-memoria.py` do k38.

