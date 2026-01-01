# ADR 0050 — gros-mcp: rede, serviços do dono, rotinas, repositórios e ambiente de desenvolvimento

- **Data:** 22/12/2026 · **Estado:** aceito (escolhas de rotina delegadas)
- Plano mestre 5.5 · completa os ADRs 0011, 0015, 0038 e 0047

## Decisão

1. **Serviço do dono (`servico_criar`).** O portão vê o comando uma vez, na criação; depois o systemd o roda sozinho. Por isso só
   entra o que o portão trata como trabalho comum: nada de `sudo`, de abrir outro Claude ou de mexer no que ele barra. A unidade
   leva a marca que a parada de emergência procura e não liga enquanto ela durar. Depois de `gros agent start`, volta no próximo
   login. Só troca ou apaga arquivo que tem a marca dela na primeira linha.
2. **Rotinas (`agente_rotina`).** Pausar pede o clique do dono em qualquer nível (ADR 0015); retomar e mudar a hora, não. A hora é
   um drop-in que tira da janela as tentativas anteriores a ela; as de fora da janela ficam, porque são elas que recuperam a
   noite em que o PC estava desligado. Hora fora da janela é recusada: a rotina não rodaria.
3. **Teste de rede (`rede_teste`).** Só os endereços da lista no código, sem campo para outro: endereço livre seria um jeito de
   mandar dado para fora. O `packages.ros.org` vai por http porque o certificado dele não vale para esse nome, e é assim que o
   apt o usa.
4. **Mudança de rede (`rede_configurar`).** Roda dentro do ponto de volta do próprio NetworkManager (`CheckpointCreate`, 100 s). Se a
   internet cair, ela desfaz; se o servidor morrer no meio, o NetworkManager desfaz sozinho. Consequência: desligar a conexão que
   traz a internet sempre volta. Porta só abre com o clique, em qualquer nível, e para a rede local; só fecha a regra que ela
   mesma abriu. Senha de Wi-Fi não passa por aqui.
5. **Repositório de terceiro.** `repositorio_adicionar` é piso, e o piso recusa antes de ajudar no nível 3. Quem prepara é
   `repositorio_propor`, de classe comum: baixa a chave por https, compara a impressão digital, faz o apt de verdade ler a fonte
   numa pasta isolada e deixa a pendência. O comando do dono confere a soma dos três arquivos antes de instalar: mexer neles
   depois da conferência não adianta. A fonte entra com `Signed-By` e prioridade -1, menos os pacotes pedidos. Sem assinatura
   não há `trusted=yes` que passe.
6. **Bancos (`dev_banco`).** Sem senha: o usuário do banco tem o nome da conta e entra pelo soquete (peer e auth_socket). Não é
   superusuário. Só apaga o que está em `bancos.json`, com o clique.
7. **Contêiner (`dev_container`): podman direto, e não o distrobox do plano.** O distrobox monta a pasta pessoal inteira, com as
   credenciais. Aqui entra uma pasta só, e a imagem oficial do ROS é presa pelo digest.
8. **Versão por projeto (`dev_versao_instalar`).** O mise do ADR 0047, só com as linguagens que ele baixa prontas: nome livre
   poderia ser um plugin, que é código de terceiro rodando na instalação.

Os arquivos têm outros nomes que os da ordem de serviço (`rede_acoes.py`, `dev_banco.py`…) porque a área da ferramenta sai do
começo do nome do arquivo.

## Limites conhecidos

- O portão confere o comando do serviço, e não o que o programa vier a ser: um script do dono pode mudar depois de criado.
- O apt fixa prioridade pelo servidor: repositório novo num servidor que já atende outra fonte é recusado.
- Digest não se atualiza sozinho: imagem nova do ROS é uma mudança em `dev_container.py`.
- IPv6 fixo não tem campo; o dono o faz nas configurações do Plasma.

## Provas

`tests/test_mcp_admin.py` (programas de mentira; apt, gpg e `systemd-analyze` de verdade), `tests/admin-systemd-usuario.sh` (systemd de
usuário e internet de verdade) e `tests/admin-chroot.sh` (NetworkManager, PostgreSQL e MySQL de verdade).
