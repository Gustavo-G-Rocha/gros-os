# o conferidor de abertura (mime/abrir.py) contra um KWin de verdade, sem tela, com programas de mentira (root; rede)
.PHONY: fumaca-abrir
fumaca-abrir: deb
	tests/abrir-chroot.sh
