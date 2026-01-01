# Navegador do Claude (ADR XXXX-navegador-do-claude): Chrome, Firefox e Claude Code de verdade num Ubuntu 26.04 limpo, com
# tela virtual. Root, rede (para instalar) e o chroot base. CAPTURAS=pasta guarda as telas.
.PHONY: fumaca-navegador
fumaca-navegador: deb
	python3 tools/externos.py montar chrome-devtools-mcp
	tests/fumaca-navegador.sh "$${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}" "$(CAPTURAS)"
