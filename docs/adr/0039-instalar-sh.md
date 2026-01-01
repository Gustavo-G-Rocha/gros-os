# ADR 0039 — `instalar.sh`: um Kubuntu 26.04 vira GROS com um comando

- **Data:** 22/12/2026 · **Estado:** proposto. A prova em chroot e o que ela não cobre estão no fim; falta a VM.
- Plano mestre 10 (Fase 1). Usa os ADRs 0007 (fornecedores), 0013 (snapshots), 0014 (NVIDIA) e 0018 (repositório APT).

```
sudo ./instalar.sh lite --repo /pasta/do/repositorio            # do "gros distro exportar" ou do tools/repo-apt.sh
sudo ./instalar.sh lite --repo /pasta/do/repositorio --simular  # só mostra o que mudaria
```

## Decisões

1. **Nada sai antes de tudo estar baixado.** A ordem é: conferir, ligar os repositórios, simular, pedir o SIM, baixar,
   snapshot, tirar os snaps, instalar. Rede que cai até o download deixa o Kubuntu como estava, só com o `gros-repos` a
   mais. Rodar de novo completa o que faltou; com tudo pronto, não muda nada.
2. **Fonte.** A pasta é copiada para `/var/cache` (o `_apt` não lê a pasta pessoal, que é 0750). Se veio do `gros distro
   exportar`, a assinatura é conferida, a pessoa compara a chave com a que o outro PC mostrou (ou a diz em `--chave`, que o
   `--sim` exige) e o apt só aceita pacotes assinados por ela. A do `tools/repo-apt.sh` não tem assinatura: entra como
   `Trusted: yes`, com aviso, e é recusada se houver `--chave`. Endereço de rede exige `--sem-assinatura` dito por quem roda. A fonte
   temporária é apagada no fim, dê certo ou não: uma fonte sem assinatura esquecida no sistema seria uma porta aberta.
   No fim, os pacotes da pasta entram no repositório do próprio PC, assinado por ele: é de lá que o GROS se atualiza (ADR 0018).
3. **O plano simulado é conferido antes do SIM.** O script para se o apt quiser tirar kernel, GRUB, rede, SDDM ou
   Plasma; se quiser compilar módulo (`dkms`); ou se alguma versão descer. O `--allow-downgrades` existe por causa do
   Firefox do Ubuntu (`1:1snap1`, "maior" que o da Mozilla), e só ele pode descer.
4. **O `kubuntu-desktop` sai**, porque depende do `modemmanager`. Os programas ficam. Os que ficariam órfãos são marcados
   como instalados à mão: senão um `apt autoremove` levaria meia área de trabalho.
5. **Snaps.** `snap remove` apaga `~/snap/<programa>`, e ali moram os favoritos e as senhas do Firefox. A pasta é
   renomeada para `~/snap-antes-do-gros` antes, e o perfil do Firefox é copiado para `~/.mozilla`, já marcado como o da
   instalação em `/usr/lib/firefox`. Os pacotes do Ubuntu que só abrem snap (`thunderbird`, `chromium-browser`) saem junto.
6. **NVIDIA.** Quem decide é o `gros-gpu-escolher` do próprio GROS, com a lista de placas do driver. Se o driver assinado
   só entrar com `dkms`, fica o livre, com aviso.
7. **Atalhos.** O `/etc/skel` só vale para usuário novo (limite do ADR 0010 §5). O script põe no `kglobalshortcutsrc` da
   pessoa o que falta e guarda uma cópia. Vale o que ela tinha **antes** de os pacotes chegarem: durante a instalação o
   kglobalacceld vê o `gros-modo-ros.desktop` e pode gravar `none`, que não é escolha de ninguém.
8. **Máquina de verdade é recusada** sem `--hardware-real`, por causa da regra 8. A opção existe para depois do portão.
9. **Não mexe** em idioma, teclado, fuso nem tema que a pessoa já escolheu: o assistente de boas-vindas cuida disso no
   primeiro login. O agente nasce no nível 1, pelo `postinst` do `gros-agent`.

## Snapshots num Kubuntu em btrfs

O instalador do Kubuntu cria `@` e `@home`, sem o `@snapshots` do GROS. O snapper põe os snapshots em `/.snapshots`,
um subvolume **dentro** do `@`.

| | Kubuntu convertido | GROS pela ISO |
|---|---|---|
| par antes/depois do apt, `gros snapshot list` e `create` | sim | sim |
| `gros snapshot undo <a>..<b>` | sim | sim |
| `gros snapshot boot <n>` e `undo` de dentro de um snapshot | **não**: recusa e explica | sim |
| desfazer a conversão inteira | sim: `sudo snapper -c root undochange <n>..0` | não se aplica |

Trocar o `@` levaria os snapshots junto, porque eles estão dentro dele: por isso a recusa está certa. O script **não**
cria o `@snapshots` nem mexe no `fstab` de um sistema em uso; quem quer a volta completa instala pela ISO. Antes de mudar
pacotes ele tira o snapshot "antes de virar GROS" (com o snapper, que instala primeiro). Em ext4 não há nada disso, e o
script pede confirmação. O snapshot não traz de volta os snaps nem o que está em `/home`.

## Portão da Fase 1

`lab/vbox/caso-fase1.py --vm NOME --saida PASTA`, com a mídia do `lab/fase1-midia.sh` (um CD virtual: a VM não enxerga
pasta do PC). O Kubuntu 26.04 já traz o `htop`, então o caso instala e desfaz o primeiro de `htop`, `sl`, `hello` que
faltar.

## Prova
