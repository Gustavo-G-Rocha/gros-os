# Fumaça das toolchains: olá mundo em cada linguagem, banco, simulador e placa (portão da Fase 5; ADR 0027).
# Root, rede e o chroot base. Um grupo só: sudo make fumaca-toolchains GRUPOS="web banco"
# Os metapacotes pedem os externos e os drivers ROS: 'make externos' e 'make ros-deb' antes, ou GROS_EXTRAS com eles.
.PHONY: fumaca-toolchains
fumaca-toolchains: deb
	tests/fumaca-toolchains.sh $(GRUPOS)
