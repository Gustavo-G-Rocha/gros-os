# Meta+T, KRunner, apt sem acordar o PackageKit e a pergunta do SSH, com o KWin e o ksshaskpass de verdade num chroot
# (root + rede; uns 500 pacotes; ADR 0040)
.PHONY: fumaca-sessao
fumaca-sessao: deb
	tests/fumaca-sessao.sh
