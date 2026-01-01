# gros-archive-keyring

A chave **pública** que assina o repositório APT do GROS e a fonte deb822 que aponta para ele (ADR 0018).

| Arquivo | Para quê |
|---|---|
| `chave-publica.asc` | **ainda não existe.** O Gustavo exporta (`gpg --armor --export <impressão digital>`) e coloca aqui. Sem ele o pacote não é montado e o build avisa. |
| `control.modelo` | vira o `control` só quando a chave existe (um `control` aqui faria o `tools/build-deb.sh` montar o pacote sempre) |
| `preparar` | gancho chamado pelo `tools/gerar-metapacotes.py`: cria `build/meta/gros-archive-keyring/` ou avisa |
| `chave.py` | confere a chave (só pública; **exatamente as impressões digitais fixadas** em `distro.conf [apt] impressao_digital`; ed25519/ed448 ou RSA ≥ 3072; não vencida) e gera a fonte a partir de `distro.conf [apt]` |
| `postinst` / `postrm` | ligam e tiram o link `/etc/apt/sources.list.d/gros.sources` → `/usr/share/gros/apt/gros.sources` |

No sistema instalado: `/usr/share/keyrings/gros-archive-keyring.gpg` (binária: serve ao apt e ao `gpgv`) e a fonte
com `Signed-By` só nesta chave. Enquanto `distro.conf [apt] ligado = nao`, a fonte vem com `Enabled: no`, e o sistema
que a recebeu assim não ganha a versão ligada pelo apt: instale o `.deb` novo à mão (ADR 0018).

A impressão digital vem do Gustavo, por fora do arquivo (é ela que diz se o arquivo é o dele). Com o campo vazio nenhuma
chave é aceita: o build para se a `chave-publica.asc` existir. O gancho da ISO e o `tools/repo-apt.sh` conferem de novo.

Desligar à mão num sistema: troque o link por um arquivo comum com `Enabled: no` (o pacote não mexe em arquivo que
não é dele; apagar só o link não basta, a próxima atualização o recria).

O `postinst` não liga a fonte se o mesmo repositório (endereço + suíte) já está ativo em outra fonte do apt.

Conferir: `python3 packages/gros-archive-keyring/chave.py fonte .` mostra a fonte que o pacote levaria.
Teste de ponta a ponta (chave de teste, chroot, http local): `sudo make fumaca-repo-apt`.

**Nunca** coloque aqui a chave privada: o build recusa e o `make teste` falha se ela aparecer no git.
