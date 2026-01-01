# k36-sudo-intermediario: Intermediário do sudo pronto, e ligado nos níveis 2 e 3 depois da prova em VM: o piso vale também para o sudo de dentro de um programa (critério 5, spike D)

- Prioridade 1 · uso da forja: leve · prova em VM: sim
- Depende de: k02-portao-e-liberacao, k13-mcp-base, k21-perfis-do-claude
- Arquivos principais: agent/sudo-portao; agent/bin/sudo; agent/definir-nivel; agent/hooks/portao-de-risco (só a reescrita do sudo); agent/mcp/gros_mcp/executar.py; agent/hooks/auditoria (etckeeper); tests/test_sudo_portao.py (novo); tests/fumaca-agente.d/sudo.sh (novo); docs/adr/0046-intermediario-do-sudo.md (novo)
- Lacunas que fecha: agente-niveis/5.4-sudo-intermediario, laboratorio-e-testes/9.7-5-piso-dentro-de-programas, instalador-e-riscos/10-4b-sudo-por-baixo-do-piso, rotinas-e-distro/5.15-D-sudo-log-e-auditd, instalador-e-riscos/17-D-log-do-sudo

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k36 -b wp/k36-sudo-intermediario noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, os ADRs 0003 (achado do sudo) e 0012 (seção 7) e o plano (docs/PLANO_MESTRE_GROS.md) 5.4, 5.12 e 5.15 (C e D). A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k36 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. ADR: 0046.
DEPENDE de k02, k13 e k21, que mexem nos mesmos arquivos antes.

CONTEXTO. Nos níveis 2 e 3 o grupo gros-agent tem sudo sem senha para tudo. O portão lê o comando que o Claude pede, mas um `sudo dd` chamado de dentro de um make passa por baixo. O ADR 0003 diz que, enquanto isso existir, o nível 3 só roda em VM: é condição para o Portão. O protótipo agent/sudo-portao existe, desligado, e quebra se ligar. Decisão 1 do docs/DECISOES.md = A, delegada pelo Gustavo em 22/12/2026: ele passa a vir ligado nos níveis 2 e 3, depois da prova em VM.
1. CAMINHOS INTERNOS. Com ele ligado, as chamadas do próprio GROS morrem: apagar a ficha (ficha.py apagar é piso), criar snapshot, commit do etckeeper e o apt do gros-mcp (agent/mcp/gros_mcp/executar.py). Dê a cada uma um verbo interno do sudo-portao, com argumento fechado (hash de 64 hexadecimais, descrição limitada), nunca comando livre.
2. QUEM CHAMA. O portão reescreve `sudo X` de primeiro nível para o intermediário (updatedInput; confira na documentação oficial de hooks) e tools/gros/cli/claude.py põe /usr/lib/gros/agent/bin na frente do PATH da sessão. Sem o atalho, o sudo direto pede senha e falha: é o comportamento seguro. Em portao-de-risco mexa só nesse trecho; a função de snapshot é do k18.
3. SUDO E SUDO-RS. Prove nos dois (o 26.04 traz ambos): qual é o ativo (`readlink -f /usr/bin/sudo`), `sudo -n`, `sudo -k comando`, a regra NOPASSWD com caminho e argumentos, e SUDO_UID.
4. MEDIR. Lista de 30 ações legítimas de administração (instalar, serviço, regra udev, firewall, sysctl, journalctl, chown em projeto) nos níveis 2 e 3: quais passam a falhar e por quê; conserte as que são falha do intermediário.
5. SPIKE D. Que log cada sudo oferece (log_output, log_subcmds, journal)? Decida entre ligar o log, auditd com uma regra pequena (execve com euid 0 cujo login é de pessoa) ou aceitar hooks e journal, com o volume medido. Entregue a linha para docs/spikes.md (k24).
6. LIGAR. O interruptor continua sendo o arquivo /etc/gros/sudo-intermediario. Num commit separado, o ÚLTIMO do ramo, `gros agent level 2` e `level 3` passam a criá-lo (`gros agent level 0|1` o tira) e fica um jeito documentado de desligar, que é do dono: num terminal e com senha. A sessão principal junta esse commit só depois da VM. Atualize os ADRs 0003, 0012 e 0015 e escreva em duas frases, para docs/DECISOES.md, o que muda para o Gustavo e como voltar.
NÃO FAÇA: nada antes desse último commit pode ligar o intermediário.

## Prova

No chroot, com sudo e com sudo-rs, intermediário ligado: `sudo dd` dentro de um make é negado e vira pendência; instalar pelo Bash e pelo gros-mcp funciona, com snapshot, commit do etckeeper e ficha de uso único; tabela das 30 ações. Desligado, a regra do sudo é byte a byte a de hoje. Regra 5: repetir na VM em nível 3 com um disco virtual de sobra.
