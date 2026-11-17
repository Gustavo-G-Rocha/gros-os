# gros-os — regras para a IA trabalhar neste repositório

GROS (GR OS) é uma distro Linux para robótica: Ubuntu 26.04 "Resolute" + KDE Plasma 6.6 + ROS 2 Lyrical,
com o Claude como operador do sistema. O plano completo é o `PLANO_MESTRE_GROS.md` do Project "GROS"
no claude.ai (o vigente); uma cópia deve ficar em `docs/PLANO_MESTRE_GROS.md` — se não estiver lá,
peça ao Gustavo antes de tomar decisão de arquitetura.

O dono é o Gustavo. Ele não lê código: decide, aprova telas e testa por checklist.
Fale com ele em português do Brasil, informal e direto.

## Toda sessão
1. Comece lendo `STATUS.md`. Termine atualizando `STATUS.md`.
2. Rode `make teste` antes de dizer que algo está pronto.
3. Decisão relevante vira ADR curto em `docs/adr/`.

## Regras fixas (plano mestre 9.2)
1. Nada entra na `main` sem a CI verde.
2. Tema nunca é editado à mão: muda-se o token em `distro.conf` e roda `make tema`.
3. Nenhuma otimização fica sem número do `gros bench` antes/depois.
4. Segredos: o Gustavo cria e cola. A IA não manipula credenciais.
5. Mudança em boot, disco, instalador ou travas do agente só está pronta depois de teste em VM do laboratório.
6. Ferramenta nova do `gros-mcp` nasce com esquema, teste e classificação de risco.
7. Commits pequenos, mensagens em português.
8. **Nada do GROS vai para hardware real antes do Portão de Instalação Real (plano 9.7).**
9. A IA nunca escreve em disco, partição ou pendrive reais. Gravar pendrive é ação do Gustavo.
10. Nenhum pacote `gros-*` compilado com `-march=native` nem `x86-64-v3` (o note B não tem AVX2).

## Mapa
| Pasta | O que tem |
|---|---|
| `distro.conf` | fonte única: nome, versão, cores, fontes |
| `packages/<nome>/` | um diretório por `.deb`: `control` + árvore `raiz/` + scripts de manutenção |
| `packages/metapacotes.ini` | **tudo que vem instalado** (seção 8 do plano); vira os metapacotes `gros-*` |
| `tools/checar-pacotes.py` | confere cada nome no archive do Ubuntu 26.04 e no rosdistro |
| `iso/` | receita da ISO (`construir.sh`), instalador Calamares, menu de boot |
| `docs/COMO-CONTINUAR.md` | roteiro do que falta, na ordem |
| `tools/gros/gros` | CLI do sistema (Python, sem dependência fora da stdlib) |
| `tools/build-deb.sh` | monta os `.deb` em `dist/` |
| `theme/gerar.py` | tokens → esquemas de cor KDE/Konsole + relatório de contraste |
| `agent/classificar.py` | classificador determinístico do portão de risco (sem IA) |
| `agent/hooks/` | hooks do Claude Code (PreToolUse etc.) |
| `tests/` | pytest + `fumaca-chroot.sh` (instala os `.deb` num Ubuntu 26.04 limpo) |
| `forja/` | preparação do ambiente de construção no PC A (WSL2) |
| `lab/` | laboratório: `testar-iso.sh` (boot em VM com capturas), `lab.conf` |

## Comandos
```
make tema      # regenera theme/saida/ a partir do distro.conf
make teste     # pytest (classificador, hook, tema, CLI)
make deb       # monta dist/*.deb
make lint      # lintian nos .deb
make fumaca    # instala os .deb num chroot Ubuntu 26.04 limpo (precisa de root)
make checar    # todo pacote citado existe? (root + chroot base)
sudo iso/construir.sh lite|full   # monta a ISO (ver iso/LEIA-ME.md)
```

## Travas do agente — cuidado redobrado
`agent/classificar.py` e `tests/perigosos.txt` são o piso fixo de segurança (plano 5.4/5.6).
Qualquer mudança ali exige: caso novo no arquivo, suíte verde, e descrição no PR do que passou a ser
permitido ou negado. Na dúvida, o classificador nega.
