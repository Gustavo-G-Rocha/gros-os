# serviços da Full e atualização automática num chroot limpo (root; ADR 0025)
.PHONY: fumaca-servicos
fumaca-servicos: deb
	tests/fumaca-servicos.sh
