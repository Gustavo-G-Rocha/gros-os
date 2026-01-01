# Contrato com o Claude Code de verdade, sem login (ADR 0021; root + internet; ~20 min com 4 núcleos). Grava
# docs/evidencias/contrato-claude-code.md. CLAUDE=2.1.360-1 testa uma versão antes de aprovar.
.PHONY: contrato
contrato: deb
	tests/contrato-claude-code.sh $(CLAUDE)
