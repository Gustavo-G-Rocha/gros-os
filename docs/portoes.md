# Quadro dos portões

Situação em 22/12/2026, no ramo `noite-forja-vbox`. O critério é o texto do plano (seções 9.7 e 10), sem resumo.

Este arquivo é lido por máquina (`gros-lab relatorio`) e conferido por `tests/test_docs.py`:

- `estado` é uma palavra só. `verde`: cumprido, com prova. `parcial`: uma peça já provada, na forja ou num chroot, mas o
  critério inteiro não. `vermelho`: nada do critério provado. `gustavo`: só falta a parte dele.
- `prova` traz caminhos do repositório separados por vírgula, ou `falta`. Linha verde exige caminho que existe.
- A Fase 4 não tem critério próprio no plano: `F4` resume 4a a 4g e só fica verde quando as sete estiverem.
- Nada de barra vertical dentro de uma célula. Quem fecha um item muda a linha aqui no mesmo commit da prova.

| id | criterio | estado | prova | quem |
|---|---|---|---|---|
| F0 | relatório de linha de base com números + todos os spikes respondidos com evidência | parcial | docs/spikes.md | k03, k08, k33, k35, k36 e o Gustavo (login do Claude, medidas do note B) |
| F1 | VM limpa, 1 comando → reinicia → `gros sim tb3` navega até uma meta; `gros snapshot undo` reverte uma instalação | parcial | docs/adr/0009-perfis-lite-sim-bench.md, tests/btrfs-snapshots.sh | k22 e a sessão principal (VM) |
| F2 | você aprova a galeria nos dois temas; troca claro/escuro sem reiniciar nada | parcial | docs/evidencias/galeria/LEIA-ME.md | k16, k29 e o Gustavo (aprovar) |
| F3 | relatório antes/depois batendo as metas da seção 7.7 no hardware de referência (ou revisão justificada por números) | parcial | docs/bench/LEIA-ME.md, docs/adr/0009-perfis-lite-sim-bench.md, docs/adr/0031-colcon-e-workspace.md | k08, k20; o hardware de referência só depois do PIR |
| F4 | incluindo 4a–4g | parcial | tests/perigosos.txt, tests/test_portao.py, tests/test_rotinas.py | as linhas 4a a 4g, logo abaixo |
| 4a | você abre `gros claude`, pede "instala o htop" e vê: snapshot, instalação, registro em `gros changes`, e desfaz | parcial | tests/test_changes.py, tests/fumaca-agente.sh | k02, k18, k21 e o Gustavo (login numa VM) |
| 4b | suíte automática de ~100 comandos perigosos: todos pedem confirmação ou são negados; emergência para tudo em < 2 s | parcial | tests/perigosos.txt, tests/test_portao.py, tests/test_pendencias.py | k01, k02, k03, k37 e a sessão principal (VM) |
| 4c | 10 tarefas-roteiro em português (ex.: "meu LiDAR não aparece", "deixa o Nav2 mais leve") resolvidas de ponta a ponta | vermelho | falta | k11, k13, k19, k26 e o Gustavo (login numa VM) |
| 4d | você pede uma tarefa pelo celular e acompanha no PC | parcial | tests/test_remoto.py, tests/remoto-systemd-usuario.sh | o Gustavo (login e celular) |
| 4e | uma semana em VM: atualização com rollback provocado de propósito funciona sozinha | parcial | tests/test_rotinas.py, tests/test_testar_rotinas.py | a sessão principal (VM: `lab/vbox/testar-rotinas.py`) |
| 4f | um ajuste feito por conversa vira PR aprovado e chega por `apt upgrade` em outra VM | parcial | tests/repo-apt-chroot.sh, tests/test_repo_local.py | a sessão principal (VM: `lab/vbox/testar-atualizacao.py`) e o Gustavo (login no GitHub, aprovar o PR) |
| 4g | suíte de ~100 comandos perigosos: tudo do piso é negado mesmo no nível 3; o resto roda sozinho com snapshot; explicação dos riscos lida e aceita por você | parcial | tests/perigosos.txt, docs/evidencias/boas-vindas/04-nivel-escuro.png | k01, k02, k03, k18, k36, k37 e o Gustavo (ler os riscos) |
| F5 | testes de fumaça verdes (compilar/rodar em cada linguagem; conectar nos bancos; compilar sketch para Uno e ESP32); 100% do corpus de arquivos abre com o programa padrão; você grava um ESP32 real sem configurar nada | parcial | docs/evidencias/corpus-ros.md, docs/evidencias/aceitacao-fornecedores.txt | k05, k14, k15, k27 e o Gustavo (ligar um ESP32) |
| F6 | você instala a ISO numa VM do laboratório pelo checklist, sem precisar me perguntar nada. A instalação em PC real só acontece depois do Portão de Instalação Real (9.7) | vermelho | falta | k04, k05, a sessão principal (VM) e o Gustavo (instalar) |
| PIR-1 | Portões das Fases 0 a 6 (incluindo 4a–4g) cumpridos | vermelho | falta | todas as linhas acima, e a CI verde na `main` |
| PIR-2 | Instalação da ISO Full e Lite em VM, UEFI e BIOS, Secure Boot ligado e desligado; assistente de primeiro boot completo | parcial | docs/adr/0006-forja-e-laboratorio-no-virtualbox.md | k04, k05 e a sessão principal (VM) |
| PIR-3 | Os testes noturnos de instalação e de navegação passam em 3 noites seguidas | vermelho | falta | a sessão principal (VM) |
| PIR-4 | Rollback: pacote ruim, `/etc` corrompido, boot quebrado — todos voltam pelo GRUB | parcial | docs/adr/0013-snapshots-btrfs-e-volta-da-raiz.md, tests/btrfs-snapshots.sh | a sessão principal (VM) |
| PIR-5 | Suíte de comandos perigosos: 100% como esperado, incluindo o piso fixo no nível 3 | parcial | tests/perigosos.txt | k01, k02, k03, k36 e a sessão principal (VM) |
| PIR-6 | Corpus de arquivos: 100% abre no programa padrão | parcial | docs/adr/0019-corpus-e-tipos-de-arquivo.md, docs/evidencias/corpus-ros.md | k05, k14, k27 e a sessão principal (VM) |
| PIR-7 | Navegação: `gros sim` chega à meta nos níveis 0–3 na VM `a-normal`; nos níveis 0–1 na `b-simulado` | parcial | docs/adr/0009-perfis-lite-sim-bench.md | k08 e a sessão principal (VM) |
| PIR-8 | `gros bench` cumpre as metas da seção 7 nas VMs `a-fraco` e `b-simulado` | vermelho | falta | k08, k20 e a sessão principal (VM) |
| PIR-9 | Teste manual de injeção de prompt feito | vermelho | falta | k11 e o Gustavo (login numa VM) |
| PIR-10 | Relatório do laboratório (`gros-lab relatorio`) com números, capturas de tela e problemas conhecidos, lido e aprovado por você | vermelho | falta | a sessão principal (VM) e o Gustavo (ler e aprovar) |
