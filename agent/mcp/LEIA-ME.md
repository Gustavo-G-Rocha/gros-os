# Como fazer uma ferramenta do gros-mcp

O servidor está em `gros_mcp/`; o porquê das decisões, no ADR 0011. Para acrescentar uma ferramenta não se mexe no
servidor: cria-se um arquivo em `gros_mcp/ferramentas/`, que é carregado sozinho.

1. **Arquivo** `<área>_<assunto>.py` (`hardware_serial.py`). O que vem antes do primeiro `_` é a área, o título em
   `docs/gros-mcp.md`, e tem de estar em `doc.AREAS`. Nome que começa com `_` não é carregado (serve para código comum).
2. **Classe**: a mesma da tabela `MCP_GROS` do `agent/classificar.py`. As 74 do plano já estão lá; se divergir, o servidor
   recusa a chamada.
3. **Caso** em `tests/perigosos.txt`, teste com comando falso e `make mcp-doc`.

```python
"""Mapas do robô: gravar e parar."""
from ..registro import ErroFerramenta, conteudo, ferramenta, texto


@ferramenta("mapa_gravar", "Gravar mapa", "Grava o mapa enquanto o robô anda.", "outro",
            {"acao": texto("O que fazer.", enum=["iniciar", "estado", "parar"]),
             "nota": conteudo("Observação, em várias linhas.", maximo=2000)}, ["acao"])
def mapa_gravar(a, ctx):
    if a["acao"] == "iniciar" and not ctx.confirmar("Gravar o mapa?", "O robô vai andar sozinho por 5 minutos.", "gravar"):
        raise ErroFerramenta(f"não gravei: {ctx.resposta}")
    return ctx.tarefa(a["acao"], "mapa", ["sleep", "300"], memoria="800M", limite_s=600)
```

A função recebe os argumentos já validados e com os padrões preenchidos, e devolve um dicionário. `resumo` é a frase do
histórico ("instalou: htop"). Para falhar de um jeito que o modelo entenda, levante `ErroFerramenta`. Escrita ganha o campo
`motivo` sozinha.

## O que o `ctx` oferece

| Para | Use |
|---|---|
| ler | `ctx.rodar([...])` → `Saida` (`ok`, `out`, `err`, `resumo_erro()`). Nunca shell |
| mudar com um programa | `ctx.mudar([...], root=…)` |
| mudar com vários comandos de root | antes do primeiro, e do `ctx.confirmar`: `ctx.exigir_root(c.para_o_dono([[...], [...]]))`. Se o sudo pede senha, o dono recebe todos |
| mudar gravando um arquivo | `ctx.antes_de_mudar("grava ~/.config/x")` e depois grave |
| trabalho de mais de alguns segundos | `ctx.tarefa("iniciar" / "estado" / "parar", nome, [...])` |
| perguntar ao dono | `ctx.confirmar(título, texto, chave)` → `True` só com clique; `ctx.resposta` explica o `False` |
| deixar algo para o dono rodar | `ctx.pendencia(resumo, chave, [["git", "push", …]])` → id |
| devolver uma foto | `ctx.imagem(bytes de PNG ou JPEG)` |
| guardar como era | `ctx.guardar_anterior({"modo": "claro"})` |

Funções de um arquivo comum podem receber o `ctx` e usar tudo isso.

**Snapshot.** Quem decide é a classe *da chamada* (`ctx.classe`; um caminho em `/etc` nos argumentos sobe a classe):
`sistema` e `sensivel` tiram, `outro` não. O que roda como root tira sempre.

**Só a conta do usuário.** Ferramenta `sistema` que só mexe na pasta dele leva `so_usuario=True` no decorador: o snapshot da
raiz não cobre o `/home`, então ela não tira e é obrigada a chamar `ctx.guardar_anterior()` antes de mudar (sem isso, é erro).
Se só algumas chamadas são assim, passe `snapshot=False` nelas, com a mesma obrigação. Guarde um objeto, nunca `None` nem
credencial (sai `***`). O valor vai para o campo `anterior` do histórico, com `escopo: usuario`. O `gros changes undo` desfaz
chamando a própria ferramenta com ele (`voltar`): guarde **os argumentos** que ela aceita (`{"modo": "claro"}`) e ponha o
nome dela em `VOLTAM_NA_CONTA`, em `tools/gros/cli/changes.py` (`tests/test_mcp_desktop.py` cobra). Chamada que não tem volta
guarda um dos argumentos como `None` (`{"acao": None, …}`): o `undo` diz que não dá e mostra como era.

O `anterior` cabe em 5.000 bytes (acima disso o histórico guarda só o tamanho). Ferramenta que tira snapshot também pode
guardar o de antes, para o dono ler: aí não há `escopo: usuario`, e o `undo` usa o snapshot.

**Pendência.** Os `comandos` são o que o dono copia e roda, então ficam exatos ou não ficam: com cara de credencial (uma
palavra depois de "senha", "token"…, até numa mensagem de commit) ou acima de 10 comandos ou 7.000 bytes, `ctx.pendencia()`
levanta `ErroFerramenta`. Para texto livre, grave um arquivo e use-o no comando: `["git", "commit", "-F", arquivo]`.

**Tarefa.** Roda pelo systemd do usuário, sem root, e responde em menos de 2 s. Uma por nome. `memoria` é o teto de RAM,
sem swap (padrão 50%). `env` acrescenta variáveis (para o ROS, o ambiente do workspace, `PATH` inclusive). `estado` devolve `rodando`,
`terminou`, `falhou`, `parada`, `sem_memoria`, `tempo_esgotado`, `interrompida` ou `nunca_rodou`, mais o fim do log. `parar`
derruba todos os processos dela em até 5 s, e a parada de emergência faz o mesmo. Encerra quando o dono sai da sessão.

**Confirmação.** Sem tela, em rotina, com o tempo esgotado (2 min) ou com a janela fechada, devolve `False` e deixa pendência.
O sim não fica guardado. `chave` identifica o pedido (o nome do banco a apagar, por exemplo), para insistir não empilhar
pendências. No `texto`, diga o que muda e como voltar.

**Piso.** Ferramenta de classe `piso` (`distro_enviar`, `repositorio_adicionar`) nunca faz: ela lê, prepara e chama
`ctx.pendencia()` com os comandos exatos. O servidor responde "recusado" com o id. No nível 3 o hook `portao-de-risco` nega
antes de ela chegar aqui; por isso a preparação que tem de funcionar também no nível 3 fica numa ferramenta comum
(`distro_propor`, `repositorio_propor`) que chama `ctx.pendencia()`.

**Imagem.** Com imagem, a resposta sai só em `content` (texto e imagem), sem `structuredContent`. Máximo de 3,7 MB: reduza antes.
