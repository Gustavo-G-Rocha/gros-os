# partes da receita da ISO num Ubuntu 26.04 limpo, sem montar a ISO (root, rede; ADR 0023). Um grupo só:
# sudo tests/fumaca-iso.sh ensaio|flatpak|chaves
.PHONY: fumaca-iso
fumaca-iso: deb
	tests/fumaca-iso.sh
