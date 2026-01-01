# ADR XXXX — O navegador do Claude

- **Data:** 23/12/2026 · **Estado:** aceito (decisão 9B do Gustavo; o desenho é escolha de rotina delegada)
- Responde ao spike H. Completa os ADRs 0003 (portão), 0007 (repositórios), 0012 (emergência), 0032 (quarentena) e 0047 (npm)

## Decisão

O Claude navega num **Google Chrome** do apt do Google, com perfil só dele, dirigido pelo **Chrome DevTools MCP** (Google,
`chrome-devtools-mcp`, versão fixa em `externos/`). O servidor abre o Chrome e fala com ele por um cano
(`--remote-debugging-pipe`): não existe porta de depuração, nem em 127.0.0.1. Só entra na Full (`gros-claude-navegador`).

| Alternativa | Por que não |
|---|---|
| `claude --chrome` com a extensão da Anthropic | Pede a extensão logada na conta do Claude, passa pela nuvem e usa as contas do navegador em que está. Só se prova com login |
| Playwright MCP | `browser_run_code_unsafe` roda código no próprio servidor, fora do navegador, e o projeto avisa que ele não é barreira de segurança |
| Chromium | No Ubuntu 26.04 só existe como Snap; o do Flathub não se atualiza pelo apt |
| Porta em 127.0.0.1 | Qualquer programa da máquina, e página que engane o navegador, poderia assumir o controle |

## Como fica separado do dono

- **Perfil** em `~/.config/google-chrome/gros-claude`. É dentro da pasta do Chrome de propósito: o portão, o
  `managed-settings` e o backup na nuvem já tratam essa pasta como segredo, então o agente não lê os cookies por fora.
- **Janela** "Navegador do Claude", âmbar (a cor do `distro.conf`), com o clique do Claude marcado na página. Vai por X11
  (XWayland), onde o nome e a classe da janela foram provados; no Wayland puro não foram.
- **Fora do sistema:** o pacote tira do menu os atalhos do Chrome (`dpkg-divert`) e a inscrição dele como navegador padrão,
  também depois de cada atualização. Os links continuam no Firefox.
- **Regras** em `/etc/opt/chrome/policies/managed/gros-navegador.json`: não importa nada de outro navegador, não guarda senha, não
  sincroniza, não aceita extensão e não abre `file://`. Valem para todo Google Chrome da máquina. É um link para
  `/usr/share/gros/agent/navegador-regras.json`, feito pelo `postinst`: um arquivo de `/etc` do pacote sobreviveria ao
  `apt remove`. Quem quiser um Chrome comum roda `gros remove agent-navegador`: as regras saem e os atalhos voltam ao menu.
  Antes, `gros agent navegador desligar`, senão o registro fica no `~/.claude.json` apontando para um programa que saiu.
- **Contas** são abertas pelo dono, em `gros agent navegador abrir`. Só um dos dois usa o perfil por vez: com a janela do dono
  aberta, a ferramenta do Claude responde que o navegador já está em uso.

## Riscos e o que os segura

- **Página é texto que pode dar ordem.** Nada aqui filtra isso. O que segura é o portão no passo seguinte: agir no site é
  `sensivel`, mandar arquivo é `piso`. Conta aberta nesse navegador é conta que uma página maliciosa pode tentar usar: por isso o
  aviso ao abrir.
- **Download** cai na quarentena do leitor. O servidor MCP não abre o Chrome direto: abre o `navegador-chrome`, que regrava a
  pasta no `Preferences` e vira o Chrome, a cada abertura (na primeira ferramenta e depois de cada pausa de 30 min). Regra do
  Chrome (`DownloadDirectory`) não serve: a pasta da quarentena é configurável. Se o dono trocar a pasta com a janela aberta,
  vale a dele até ela fechar.
- **Ferramenta que grava arquivo** (`get_network_request`, `take_snapshot`, `take_screenshot`, `evaluate_script`,
  `screencast_start`, `lighthouse_audit`) escreve onde o agente mandar, dentro da pasta da sessão ou de `/tmp`; o servidor só
  acrescenta a extensão. Quem tem de barrar é o classificador, também nas que só leem.
- **Emergência:** servidor e Chrome levam a marca `GROS_MCP_PROGRAMA=1`, que o `agent/parar` e o `operar.py` já caçam.
- **Configuração trocada por fora:** o servidor leria `~/.config/cd4a/config.json`, que o agente pode escrever; a descoberta está
  desligada, e do ambiente da sessão só passa o que a janela precisa.
- O agente ainda pode abrir **outro** Chrome pelo terminal, com outro perfil. É assunto do classificador.

## Provado

`make fumaca-navegador`, num Ubuntu 26.04 limpo com tela virtual, Chrome 159, Firefox e Claude Code de verdade: instala, registra,
abre página local, lê o título, clica, baixa para a quarentena; nenhuma porta aberta; o perfil do Firefox não é aberto por ninguém;
a emergência fecha tudo em 0,12 a 0,24 s; remover o pacote devolve o Chrome. **Falta** ver no Plasma (XWayland, ícone, menu) e com o
modelo chamando as ferramentas.

## Manter

- O Chrome se atualiza no `apt upgrade`. O servidor MCP, não: troca-se a versão na receita e roda-se `make fumaca-navegador`.
  Ferramenta nova dele pede classe no classificador.
- A chave do Google não vence, mas as subchaves que assinam vencem (a primeira em 29/01/2027). Quando o Google passar para uma
  que a nossa cópia não tem, o apt recusa a fonte: renovar o `gros-google.asc`. O `make checar-fornecedores` avisa.
- ISO pública: o Chrome é proprietário e sai dela, como o Claude Code (ADR 0007).
