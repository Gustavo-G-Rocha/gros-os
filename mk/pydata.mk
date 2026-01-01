# gros-pydata, o kernel do Jupyter e os pacotes do R num Ubuntu 26.04 limpo (root, rede; ADR 0041).
# A parte do R precisa antes de: sudo make compilar-externos
.PHONY: fumaca-pydata
fumaca-pydata: deb
	tests/fumaca-pydata.sh
