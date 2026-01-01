# ADR 0031: rosdep num Ubuntu 26.04 limpo (root + rede)
.PHONY: fumaca-colcon
fumaca-colcon: deb
	tests/fumaca-colcon.sh
