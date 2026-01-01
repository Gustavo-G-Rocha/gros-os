<img src="docs/logo.svg" width="112" alt="Logo do GROS: o rosto de uma onça">

# GROS (GR OS)

Distribuição Linux para robótica: **Ubuntu 26.04 + KDE Plasma 6.6 + ROS 2 Lyrical**, com o Claude
como operador do sistema. Projeto do Gustavo Rocha, construído 100% por IA.

| Para saber | Leia |
|---|---|
| onde paramos | [`STATUS.md`](STATUS.md) |
| o que vem agora | [`docs/COMO-CONTINUAR.md`](docs/COMO-CONTINUAR.md) |
| o que espera resposta do Gustavo | [`docs/DECISOES.md`](docs/DECISOES.md) |
| quanto falta para instalar num PC de verdade | [`docs/portoes.md`](docs/portoes.md) |
| por que cada coisa é como é | [`docs/adr/`](docs/adr/) |
| como a ISO é montada | [`iso/LEIA-ME.md`](iso/LEIA-ME.md) |
| onde tudo é compilado e testado | [`forja/LEIA-ME.md`](forja/LEIA-ME.md) |
| as regras para a IA | [`CLAUDE.md`](CLAUDE.md) |

Rodam num Linux, que no nosso caso é a forja:

```
make teste                   # travas do agente e testes do repositório
make deb                     # monta os pacotes em dist/
make lint                    # confere os pacotes com o lintian
sudo make fumaca             # instala os pacotes-base num Ubuntu 26.04 limpo e confere
sudo make checar             # todo programa citado existe nos repositórios?
sudo iso/construir.sh lite   # monta a ISO
```

Além da ISO, um Kubuntu 26.04 já instalado vira GROS com um comando (hoje, só em máquina virtual):

```
make deb && tools/repo-apt.sh --saida /pasta/apt    # na forja; leve a pasta e este git para a VM. Num PC com GROS: gros distro exportar, que mostra a chave a conferir
sudo ./instalar.sh lite --repo /pasta/apt --simular                    # mostra o que mudaria; sem --simular, converte
```

O que ele muda, o que não tem volta e por quê: [`docs/adr/0039-instalar-sh.md`](docs/adr/0039-instalar-sh.md).

Nada daqui vai para hardware real antes do Portão de Instalação Real (plano mestre 9.7).
