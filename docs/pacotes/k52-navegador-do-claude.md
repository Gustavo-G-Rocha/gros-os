# k52-navegador-do-claude: um navegador da família do Chrome só para o Claude dirigir

- Prioridade 2 · prova em VM: sim (da sessão principal)
- Arquivos: packages/metapacotes.ini ([gros-claude] ou novo); packages/gros-repos (fornecedor, se for o caso); agent/; docs/spikes.md (spike H); ADR novo (número com a sessão principal: use XXXX)

## Tarefa

Decisão 9B: o Claude pode dirigir um navegador da família do Chrome instalado só para isso. O Firefox do dono fica fora.

1. Confira na documentação atual do Claude Code (`code.claude.com/docs`) o que ele aceita no Linux hoje: `claude --chrome` e a extensão, quais navegadores, e a alternativa por MCP
   (Chrome DevTools MCP ou Playwright MCP) com um Chromium próprio. Escolha pela ordem: funciona no Ubuntu 26.04 sem Snap; atualiza sozinho pelo apt; **perfil separado**, sem as contas do
   dono; o dono vê a janela trabalhando. Registre a escolha e o que foi descartado.
2. O perfil é próprio, numa pasta só dele, com nome e cor de janela que deixam claro que é o Claude ("Navegador do Claude"), e não vira navegador padrão nem recebe links do sistema. Nada de
   importar senha, cookie ou histórico do Firefox.
3. **Risco:** página da internet é texto que pode mandar o agente fazer coisas. O que o agente faz depois de ler página continua passando pelo portão. Porta de depuração só em cano ou
   em 127.0.0.1 com porta sorteada, nunca aberta na rede. Baixar arquivo cai na quarentena do leitor, como qualquer download. Logar em site é o dono quem faz.
4. `gros agent navegador` (ou o que couber no que já existe): abrir, fechar, apagar o perfil. Na parada de emergência ele fecha junto.
5. As ferramentas que dirigem o navegador entram no classificador? O `agent/classificar.py` é do k47: não mexa nele. Escreva em `para_outros_pacotes` a lista de ferramentas com a
   classe de risco de cada uma (navegar, clicar, digitar, baixar, rodar JavaScript); quem junta é a sessão principal.
6. O pacote entra na Full.

## Prova

Num Ubuntu limpo: instala, abre numa tela virtual, o servidor MCP escolhido abre uma página local, lê o título, clica e fecha; o perfil do Firefox não foi tocado; nada escuta fora do
127.0.0.1; a emergência fecha em menos de 2 s.
