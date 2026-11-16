# Forja — colocar o Claude dentro do PC A

A forja é uma distro WSL2 separada, que não enxerga o `C:\` nem roda programas do Windows.
É lá que o Claude constrói e testa o GROS em VM e contêiner (plano mestre 9.5.1).
Isto é feito **uma vez**, por você. São ~15 minutos.

> Estes passos ainda não foram executados no seu PC. Se algum comando reclamar, copie a mensagem
> para o Claude em vez de insistir.

## 1. Antes (PowerShell como administrador)

Cole e me mande o resultado — é a coleta de hardware da seção 9.6 do plano:

```powershell
Get-CimInstance Win32_Processor | Select Name,NumberOfCores,NumberOfLogicalProcessors
Get-CimInstance Win32_VideoController | Select Name,AdapterRAM
(Get-ComputerInfo).OsName, (Get-ComputerInfo).OsBuildNumber
manage-bde -status
wsl --version
```

## 2. Limites do WSL2

Copie `forja/wslconfig` para `C:\Users\<você>\.wslconfig` (o nome do arquivo começa com ponto).
Ele garante que o WSL2 nunca passe de 10 GB de RAM e liga a virtualização aninhada.
`processors=6` assume um i5 de 6 núcleos/12 threads — ajusto quando você mandar o passo 1.

## 3. Criar a distro

```powershell
wsl --update
wsl --install Ubuntu-26.04 --name GROS-Forja
```

Ele pede um nome de usuário e uma senha: use um usuário só da forja (sugestão: `forja`).
Se o seu WSL não aceitar `--name`, ou não listar `Ubuntu-26.04` em `wsl --list --online`, pare e me avise.

## 4. Isolar a forja do Windows

Dentro da forja (`wsl -d GROS-Forja`):

```bash
sudo tee /etc/wsl.conf >/dev/null <<'EOF'
[automount]
enabled=false
[interop]
enabled=false
appendWindowsPath=false
[boot]
systemd=true
EOF
```

De volta ao PowerShell: `wsl --shutdown`, e entre de novo com `wsl -d GROS-Forja`.

## 5. Trazer o repositório e preparar

Depois que o repositório `gros-os` existir no GitHub (passo que só você faz — plano 9.4):

```bash
cd ~ && git clone https://github.com/<sua-conta>/gros-os.git && cd gros-os
bash forja/preparar-forja.sh
```

Sem GitHub ainda? No Explorador do Windows, abra `\\wsl.localhost\GROS-Forja\home\<usuário>\` e
extraia ali o `gros-os-0.1.0.tar.gz` que o Claude te entregou; depois rode o `preparar-forja.sh`.

O script instala as ferramentas, cria `~/gros-lab` e diz se o KVM aninhado funciona (spike N).

## 6. Claude Code na forja

Instale pelo guia oficial (https://code.claude.com/docs/en/setup.md), rode `claude` dentro de
`~/gros-os`, faça login e diga: **"continue do STATUS.md"**.

Credencial da forja: um token do GitHub de escopo mínimo, **só** para o repositório `gros-os`.
Nada de chave SSH pessoal nem token da organização da empresa.
