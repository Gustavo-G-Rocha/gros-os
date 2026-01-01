# k34-distro-dentro-do-gros: A própria distro no GROS: de um ajuste local a uma branch testada e um PR esperando o seu OK (portão 4f)

- Prioridade 1 · uso da forja: pesado · prova em VM: não
- Depende de: k00-terreno, k13-mcp-base
- Arquivos principais: agent/mcp/gros_mcp/ferramentas/distro.py e distro_obra.py (novo); tools/build-deb.sh (mapa de origens); tools/gros/cli/distro.py (novo); tools/conteiner/ (novo); packages/metapacotes.ini (gros-extra-distro); agent/skills/gros-levar-pra-distro/SKILL.md; agent/agents/empacotador.md e revisor.md; tests/test_mcp_distro.py (novo); docs/adr/0037-distro-dentro-do-gros.md (novo)
- Lacunas que fecha: agente-niveis/5.1-evoluir, mcp/5.5-distro-fonte, mcp/5.5-distro-propor, mcp/5.5-distro-construir, mcp/5.5-distro-testar, mcp/5.5-distro-enviar, hooks-skills-ui/5.7-levar-pra-distro, rotinas-e-distro/5.11-distro-fonte, rotinas-e-distro/5.11-distro-propor-construir-testar, rotinas-e-distro/5.11-distro-enviar, rotinas-e-distro/5.11-gros-os-na-maquina, instalador-e-riscos/10-4f-ferramentas-distro

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k34 -b wp/k34-distro noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, docs/gros-mcp.md, os ADRs 0002, 0011 e 0018 e o plano (docs/PLANO_MESTRE_GROS.md) 5.5 (A própria distro), 5.7 e 5.11. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k34 make teste`; contêiner na fila de vagas). Sem push de verdade, sem token: o repositório no GitHub é do Gustavo. Não edite STATUS.md, o plano nem o classificador (k01): use a classe de MCP_GROS e entregue um parágrafo para o STATUS. ADR: 0037.
DEPENDE do k13 (ctx.tarefa, ctx.confirmar) e do k00 (tools/build-deb.sh).

CONTEXTO. O critério 1 do Portão exige o 4f: um ajuste feito por conversa vira PR aprovado e chega por `apt upgrade` em outra VM. A parte do GitHub espera o Gustavo; as ferramentas podem ficar prontas e provadas com um repositório local.
1. MAPA. tools/build-deb.sh grava em cada .deb /usr/share/gros/origens/<pacote>.tsv: arquivo instalado e arquivo de origem no gros-os (raiz/, cópia do build-deb, montar e montar.d; para tema, 'token em distro.conf'; para metapacote, a seção do metapacotes.ini). Teste: todo arquivo de todo gros-* tem origem.
2. distro_fonte (leitura): caminho para pacote dono (dpkg -S, conffile e link inclusive), se foi alterado aqui (dpkg --verify) e a origem.
3. `gros distro preparar|status` (tools/gros/cli/distro.py): clona o gros-os em ~/gros-os do endereço que estiver no distro.conf e instala as ferramentas por um metapacote sob demanda (gros-extra-distro). Sem endereço ou sem login do gh, explica o que falta.
4. distro_propor (arquivos ou id de mudança, assunto, motivo): confere ~/gros-os limpo, cria a branch ajuste/<assunto>, aplica a mudança no arquivo de origem, roda make teste e faz o commit em português; recusa a main e recusa mexer nas travas sem dizer ao dono.
5. distro_construir: .deb num contêiner limpo (podman sem root, Ubuntu 26.04 fixado por digest, dependências iguais às da CI), como tarefa de segundo plano; devolve sha256 e erros do lintian. distro_testar: instala noutro contêiner e roda a fumaça; instalar nesta máquina só se pedido, com snapshot.
6. distro_enviar é piso, então só prepara: exige testes verdes e o parecer do subagente revisor para AQUELE diff (guarde o sha256 do diff), escreve título e texto e deixa pendência com o comando exato (push só da branch e `gh pr create`); quem roda é o dono, por `gros agent liberar`. Nunca main, tag ou APT.
7. SKILL gros-levar-pra-distro e subagentes empacotador e revisor com o fluxo novo.
PROVA SEM GITHUB: repositório nu local como remoto e um `gh` falso que anota. No fim, `make mcp-doc`; docs/gros-mcp.md é gerado: em conflito, regenere. NÃO mexa no servidor (k13) nem no workflow (k40).

## Prova

Na forja, de ponta a ponta com remoto local: mudar /etc/xdg/kwinrc, distro_fonte acha o pacote e o arquivo, propor cria a branch com testes verdes, construir e testar passam no contêiner, enviar sem parecer é recusado e com parecer vira pendência com o comando certo. O portão 4f fecha quando o GitHub existir.
