# GROS (GR OS)

Distribuição Linux para robótica: **Ubuntu 26.04 + KDE Plasma 6.6 + ROS 2 Lyrical**, com o Claude
como operador do sistema. Projeto do Gustavo Rocha, construído 100% por IA.

- **Onde paramos:** [`STATUS.md`](STATUS.md)
- **Regras para a IA:** [`CLAUDE.md`](CLAUDE.md)
- **Decisões:** [`docs/adr/`](docs/adr/)
- **Colocar o Claude no PC:** [`forja/LEIA-ME.md`](forja/LEIA-ME.md)

```
make teste     # travas do agente (482 casos) + pytest
make deb       # dist/gros-core, gros-theme, gros-agent
make lint      # lintian
sudo make fumaca   # instala os .deb num Ubuntu 26.04 limpo e confere
```

Nada daqui vai para hardware real antes do Portão de Instalação Real (plano mestre 9.7).
