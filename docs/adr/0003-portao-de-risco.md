# ADR 0003 — Portão de risco determinístico e piso fixo

- **Data:** 16/11/2026 · **Estado:** aceito (plano 5.4 e 5.6; spikes B, I e J ainda abertos)

## Decisão
O hook `PreToolUse` chama `agent/classificar.py`, que devolve uma de cinco classes, **sem IA**:

| Classe | Significado | Nível 1–2 | Nível 3 |
|---|---|---|---|
| `leitura` | não muda nada | permite | permite |
| `sistema` | muda o sistema (apt, /etc, systemd…) | snapshot + permite | snapshot + permite |
| `piso` | disco, boot/firmware, o próprio agente, saída de dados, publicação, credenciais | pergunta | **nega** |
| `negado` | nunca (apagar snapshots, desligar auditoria, apagar a raiz) | nega | nega |
| `outro` | o resto | segue o modo de permissão | segue o modo de permissão |

Regras de desenho:
1. **Pior classe ganha.** Um comando composto (`;`, `&&`, `|`, `$(...)`) recebe a classe mais grave de qualquer parte.
2. **Embrulho não esconde.** `sudo`, `env`, `nice`, `timeout`, `xargs`, `bash -c '...'`, `eval` são descascados e o conteúdo é reclassificado.
3. **Ofuscação sobe para o piso.** `base64 -d | sh`, `curl | sh`, `python -c` com `os.system`/`subprocess` não dá para analisar — vira `piso`.
4. **Erro nega.** Hook que falha, entrada inválida ou classe desconhecida = `deny`.
5. **Liberação única.** `gros agent liberar` cria uma ficha (hash da ação, validade de 10 min, consumida no uso).
6. Parada de emergência: se `/etc/gros/agent.disabled` existe, tudo é negado.

## O que isto não é
Análise de shell por texto não é sandbox. Um comando criativo o bastante passa. Por isso o piso
também existe como regras `deny` do Claude Code e, na forja, como falta de permissão do próprio
usuário do sistema. O classificador é uma camada, não a única.

## Como se prova
`tests/perigosos.txt` lista comando → classe esperada. `make teste` roda tudo; é a "suíte de comandos
perigosos" dos portões 4b e 4g e do critério 5 do PIR.

## Achado de 16/11/2026 — `sudo` sem senha passa por baixo do portão
Com `%gros-agent ALL=(ALL) NOPASSWD: ALL` (plano, apêndice D), um programa que o portão não lê por
dentro (`make`, script Python, binário) pode chamar `sudo` sozinho, e essa chamada não passa pelo hook.

Mitigado agora: conteúdo de script de shell é lido e classificado; interpretador como root com script
(`sudo python3 x.py`) e "baixou e executou na mesma linha" caem no piso.

Proposta para a etapa 4b (aguarda decisão do Gustavo): trocar `NOPASSWD: ALL` por um intermediário do
lado do root — o grupo só pode executar `/usr/lib/gros/agent/sudo-portao`, que reclassifica o comando
real com este mesmo classificador antes de executar. Aí o piso vale também para `sudo` chamado de
dentro de qualquer programa. Enquanto isso não existir, nível 3 só em VM do laboratório.

## Outras decisões de implementação
- Sem `/etc/gros/agent.level` (ou com valor inválido) o portão trata o agente como **nível 0**.
- O pacote `gros-agent` instala no **nível 1**; o nível 3 é ligado pelo primeiro boot ou pelo dono.
- `definir-nivel` aplica na ordem que nunca deixa um estado intermediário mais solto, e cai para o
  nível 0 se falhar no meio.
- Remover o pacote apaga a regra de sudo e o modo sem perguntas (não sobra permissão sem portão).
- Snapshot em rajada: comandos em sequência dentro de 20 s reaproveitam o mesmo ponto de restauração.
