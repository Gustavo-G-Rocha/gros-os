# Proposta: trava do Claude que constrói o GROS

**Estado: só proposta.** Nada foi ligado. Quem decide e instala é o Gustavo (decisões 50 e 51 do
[`DECISOES.md`](../DECISOES.md)). O Claude não cria nem muda nada em `.claude/`.

## O que ela faz

Hoje o Claude que constrói o GROS roda na sua conta do Windows, e o que o segura é o `CLAUDE.md`: uma instrução, não uma
trava. O arquivo [`claude-settings-construcao.json`](claude-settings-construcao.json) faz o Claude Code **recusar**, sem
perguntar:

| Grupo | O que recusa | De onde vem |
|---|---|---|
| Disco no Linux | `dd`, `mkfs`, `parted`, `wipefs`, `sgdisk` | plano, apêndice J |
| Contêiner com poder total | `podman` e `docker` com `--privileged` | plano, apêndice J |
| Disco e boot no Windows | `diskpart`, `format`, `bcdedit` e `manage-bde`, digitados direto ou por `cmd /c`, e os comandos do PowerShell que formatam, limpam, iniciam ou mudam partição | equivalente do Windows |
| VM ligada a disco de verdade | `VBoxManage` com disco físico | regra 9 do `CLAUDE.md` |
| Seus segredos | ler `.ssh`, `.gnupg`, `.env`, o login do Claude e o do GitHub | plano, apêndice J, com os caminhos do Windows |

Vale só para o Claude aberto dentro da pasta `gros-os` e, depois do passo 5 abaixo, das cópias de trabalho dela. O Claude
em outros projetos não muda.

## O que ela não faz

É um cinto, não um muro. A documentação do Claude Code diz que essas regras olham o texto do comando e não são uma
fronteira de segurança:

- não pega um comando escondido dentro de outro programa, como um script em Python ou um `bash -c`;
- não pega o programa chamado pelo caminho completo (`C:\Windows\System32\format.com`) nem, no Bash, escrito em
  maiúsculas (`FORMAT D:`). No PowerShell, maiúscula e minúscula dão na mesma;
- a regra de leitura vale para as ferramentas de arquivo do Claude e para comandos comuns como `cat`. Um programa que abra
  o arquivo por conta própria passa;
- não testamos no Claude Code ainda: só conferimos, imitando a regra de comparação que a documentação descreve, que os
  comandos da tabela acima são recusados e que os do dia a dia passam. O teste de verdade está logo abaixo.

Por isso a decisão 51 existe: numa **conta do Windows só para a construção**, sem ser administrador, é o próprio Windows
que impede de ler os seus arquivos e de mexer em disco.

## Como ligar (é você quem faz)

1. Feche as sessões do Claude abertas nesta pasta.
2. No PowerShell, dentro da pasta `gros-os`. Se já existir um `.claude\settings.json`, **pare**: copiar por cima apagaria o
   que está lá.
   ```powershell
   Test-Path .claude\settings.json      # tem de responder False
   New-Item -ItemType Directory -Force .claude
   Copy-Item docs\propostas\claude-settings-construcao.json .claude\settings.json
   ```
3. Abra o Claude e digite `/permissions`. As regras têm de aparecer na lista do que é negado.
4. Teste com algo que não faz mal: peça "rode `manage-bde -status`". Ele tem de responder que foi negado.
5. Para valer também nas cópias de trabalho dos agentes, peça ao Claude para registrar o arquivo no git.

Para desligar, apague `.claude\settings.json`.

## O que pode atrapalhar

- A trava não atrapalha a forja: a chave de teste do laboratório fica em `D:/gros-lab/chaves`, fora de `.ssh`.
- Quando você precisar mesmo de um desses comandos (ver o BitLocker, por exemplo), rode você no PowerShell.
