# ADR 0002 — Como os `.deb` são montados

- **Data:** 16/11/2026 · **Estado:** aceito

- **Atualização de 22/12/2026:** já existe pacote com compilação. Os drivers ROS usam `bloom` e chroot em vez de
  `sbuild` (ADR 0017), e os programas de terceiros têm receita própria (ADR 0016). O resto continua como está aqui.

## Contexto
Os pacotes `gros-*` são quase todos configuração, scripts e dependências — não há código compilado.
O plano pede um diretório por pacote em `packages/`.

## Decisão
Cada pacote é `packages/<nome>/` com:
- `control` — campos do pacote, sem `Version` nem `Maintainer` (vêm do `distro.conf`);
- `raiz/` — árvore de arquivos exatamente como vai para `/`;
- `conffiles`, `postinst`, `prerm`, `postrm` — opcionais.

`tools/build-deb.sh` copia arquivos gerados (CLI, tema, hooks) para dentro da árvore, gera
`changelog.Debian.gz` e `copyright`, e chama `dpkg-deb --root-owner-group --build`.
Todos os pacotes são `Architecture: all`.

## Por que não debhelper agora
Para pacote só de arquivos, `dpkg-deb` direto é mais curto e mais fácil de a IA auditar.
Quando entrar pacote com compilação (drivers ROS sem `.deb` para Lyrical), esse pacote ganha
`debian/` + `sbuild` próprio; o resto continua assim.

## Consequências
- `lintian` roda sobre o `.deb` final (`make lint`); erros bloqueiam, avisos são triados.
- A versão de todos os pacotes sobe junto, a partir de `distro.conf`.

## Adendo (22/12/2026, k00) — pontos de extensão
Vários pacotes de trabalho editavam os mesmos arquivos ao mesmo tempo. Cada parte agora entra por um arquivo dela:

| Para acrescentar | Crie | Quem carrega |
|---|---|---|
| arquivo gerado num `.deb` que já existe | `packages/<nome>/montar.d/<parte>.sh <dir-do-pacote> <raiz-do-repo>` | `tools/build-deb.sh`, depois do `montar`, em ordem de nome |
| conferência na `fumaca-agente` | `tests/fumaca-agente.d/<parte>.sh` | `tests/fumaca-agente.sh`, antes da remoção |
| alvo do `make` | `mk/<parte>.mk` | última linha do `Makefile` |
| `gros dev <assunto> <ação>` | `tools/gros/cli/_dev_<assunto>.py` com `registrar(sub, gros)` | `cli/dev.py`; sem nenhum assunto, o `gros dev` não existe |
| ação ou estado do agente | `agent/{pendencias,gasto,remoto}.py` (levado ao `.deb` por um `montar.d`) | `cli/agente.py` chama `cli(acao, valor)`, que devolve o código de saída (menos em `gasto`); `operar.py` soma `estado()` (dict, só chaves novas) e `linhas()` |

No `gros`, os comandos `theme`, `svc`, `install/remove/apps`, `snapshot`, `ros`, `agent` e `claude/ask` ("da casa")
também viraram módulos de `cli/`. Diferente dos outros, são carregados na importação, e os nomes públicos deles
aparecem no módulo principal: `gros.ros_variaveis`, `gros.SNAP_DIR` e companhia continuam valendo para os outros
módulos e para os testes. O principal guarda as utilidades, `version`, `doctor` e o carregador. Módulo quebrado some
com aviso e não derruba o resto.

Consequência: trocar um nome em `gros.X` (teste) só alcança o código que o lê por `gros.X`. O `snapshot.py` faz isso
com todos os seus; nos outros módulos, só os nomes do principal.
