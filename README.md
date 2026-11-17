# GROS (GR OS)

Distribuição Linux para robótica: **Ubuntu 26.04 + KDE Plasma 6.6 + ROS 2 Lyrical**, com o Claude
como operador do sistema. Projeto do Gustavo Rocha, construído 100% por IA.

- **Onde paramos:** [`STATUS.md`](STATUS.md)
- **Como continuar (roteiro com comandos):** [`docs/COMO-CONTINUAR.md`](docs/COMO-CONTINUAR.md)
- **ISO:** [`iso/LEIA-ME.md`](iso/LEIA-ME.md)
- **Regras para a IA:** [`CLAUDE.md`](CLAUDE.md)
- **Decisões:** [`docs/adr/`](docs/adr/)
- **Colocar o Claude no PC:** [`forja/LEIA-ME.md`](forja/LEIA-ME.md)

```
make teste     # travas do agente (482 casos) + pytest
make deb       # 30 pacotes em dist/ (5 de verdade + 25 metapacotes)
make lint      # lintian
sudo make fumaca   # instala os pacotes-base num Ubuntu 26.04 limpo e confere
sudo make checar   # todo pacote citado existe no Ubuntu 26.04 e no ROS Lyrical?
sudo iso/construir.sh lite   # monta a ISO
```

Nada daqui vai para hardware real antes do Portão de Instalação Real (plano mestre 9.7).
