# `gros install` num Ubuntu 26.04 limpo com os pacotes do GROS só em disco (ADR 0024). Root e internet.
# Um grupo só: GRUPOS="embedded" (ver tests/fumaca-instalar.sh)
.PHONY: fumaca-instalar
fumaca-instalar: deb
	tests/fumaca-instalar.sh $(GRUPOS)
