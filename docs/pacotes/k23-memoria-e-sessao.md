# k23-memoria-e-sessao: Faltou RAM e a sessão sobrevive; Discover, KRunner, splash, Meta+T e chave SSH com confirmação

- Prioridade 1 · uso da forja: leve · prova em VM: sim
- Depende de: nada nesta lista
- Arquivos principais: packages/gros-desktop/control; packages/gros-desktop/raiz/etc/xdg/ (krunnerrc novo, kwinrc, ksplashrc); packages/gros-desktop/raiz/etc/skel/.config/kglobalshortcutsrc; packages/gros-desktop/raiz/etc/systemd/ (protetor de memória, novo); packages/gros-desktop/raiz/etc/ssh/ssh_config.d/50-gros.conf (novo); tools/gros/cli/doctor_memoria.py (novo); tests/test_sessao_plasma.py; docs/adr/0040-memoria-e-padroes-da-sessao.md (novo)
- Lacunas que fecha: ros-desempenho/7.1-oomd, ros-desempenho/7.1-notificador-discover, base-e-pacotes/3.5-discover-flatpak, ros-desempenho/7.2-padroes-na-sessao-real (consertos), ros-desempenho/7.2-krunner-minimo, agente-niveis/5.4-ssh-com-confirmacao, identidade/6.6-atalho-meta-t, identidade/6.7-splash-contradicao

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k23 -b wp/k23-memoria-e-sessao noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, os ADRs 0008, 0010 e 0019 e o plano (docs/PLANO_MESTRE_GROS.md) 5.4 (item 2 do que reduz o risco), 6.6, 7.1, 7.2 e 7.7. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k23 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. ADR: 0040.
PRÉ-REQUISITO: fx-identidade e fx-modo-ros juntos.

1. FALTA DE RAM. A meta 7.7 é nunca perder a sessão por memória, e não há proteção nenhuma. Comece pelo systemd-oomd e troque pelo earlyoom só se o teste mostrar que ele não serve. Dados: o Plasma 6.6 avisa na tela quando uma unidade termina com oom-kill; o systemd-oomd mata o grupo inteiro (o Konsole com todas as abas), mas o k20 vai rodar o colcon num escopo próprio, o que favorece o oomd. Ajuste o limite pensando no zram, que enche antes de a RAM parecer esgotada; plasmashell, kwin_wayland, Xwayland e sddm nunca podem ser o alvo. Pacote nas dependências do gros-desktop, unidade ligada e linha no doctor (módulo novo tools/gros/cli/doctor_memoria.py, por CHECAGENS_EXTRAS).
2. DISCOVER. plasma-discover com o backend de Flatpak e sem o de snap, notificador fora do login e PackageKit só quando alguém abre o Discover. O ADR 0019 deixou o .deb abrindo no Ark por causa do notificador: com ele fora do login, diga ao k27 se o Discover pode voltar a ser o padrão.
3. PADRÕES DE SESSÃO. krunnerrc só com o útil: programas, configurações, calculadora e unidades, lugares e recentes, comando, janelas e sessão (tire os nomes dos plugins do pacote instalado, não de memória). A chave LatencyPolicy do kwinrc não existe mais no KWin 6.6: tire. O ksplashrc do gros-desktop diz 'sem splash' e o tema global diz 'splash simples', que é o que o plano pede: deixe um só, meça o tempo de login com e sem, e corrija o ADR 0008. Meta+T abre o Konsole (hoje é o editor de ladrilhos do KWin), no mesmo kglobalshortcutsrc do /etc/skel que já trata o Meta+R.
4. SSH. Arquivo em ssh_config.d com `AddKeysToAgent confirm` e ksshaskpass na sessão Plasma, para cada uso de chave pedir um clique. O agente não pode responder por você; teste que cancelar nega.
5. NÚMEROS (regra 3): RAM ociosa e tempo até o desktop antes e depois, com `free` e `systemd-analyze`, ou com o `gros bench --ocioso` do k08 quando chegar.
DIVISÃO DE ARQUIVOS: packages/gros-desktop/control é seu; o postinst e o control do gros-core são do k07; konsolerc e abrir-gui são do k16; layout e widgets são do k30.

## Prova

pytest dos arquivos de configuração e do atalho. Na VM a-fraco: um programa que pede 8 GB num Konsole é morto em segundos com plasmashell e kwin no mesmo PID; KRunner acha programa e não acorda o PackageKit; Meta+T abre o Konsole com usuário novo; `ssh` pede o clique; números antes e depois no ADR.
