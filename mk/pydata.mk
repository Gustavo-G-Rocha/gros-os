# gros-pydata, o kernel do Jupyter e os pacotes do R num Ubuntu 26.04 limpo (root, rede; ADR 0041).
# O que faltar em dist/extras para a parte do R ela mesma compila (tools/compilar-externos.sh).
.PHONY: fumaca-pydata
fumaca-pydata: deb
	tests/fumaca-pydata.sh
