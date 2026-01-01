# Marca do instalador (Calamares)

Os arquivos desta pasta **não ficam no git**: são gerados dos tokens do `distro.conf` por
`theme/gerar.py` (saída em `theme/saida/calamares/branding/gros/`) e o gancho
`iso/ganchos/vivo-50-identidade.sh` copia na hora de montar a ISO, para `/etc/calamares/branding/gros/`:

| Arquivo | O que é |
|---|---|
| `branding.desc` | nome, versão e cores da barra lateral (tokens do tema escuro) |
| `show.qml` | slides mostrados enquanto o sistema é copiado (modelo em `theme/modelos/calamares/`) |
| `stylesheet.qss` | legendas do gráfico de partições e rótulos EFI/GPT legíveis no tema escuro |
| `logo.png`, `icon.png` | a onça (ADR 0053): sem placa na barra lateral, com placa no ícone da janela |
| `welcome.png` | a onça e o nome, na tela de boas-vindas e no primeiro slide |

Para ver como ficam: `make tema` e abra `theme/saida/calamares/branding/gros/`.
