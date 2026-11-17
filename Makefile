.PHONY: tema teste deb lint fumaca tudo limpar checar iso-lite iso-full

tema:
	python3 theme/gerar.py

teste: tema
	python3 agent/classificar.py --suite tests/perigosos.txt
	python3 -m pytest -q tests

deb: tema
	tools/build-deb.sh

lint: deb
	lintian --fail-on error --suppress-tags-from-file tests/lintian-ignorar.txt dist/*.deb

# instala os .deb num Ubuntu 26.04 limpo (chroot). Precisa de root e de debootstrap.
fumaca: deb
	tests/fumaca-chroot.sh

tudo: teste lint

limpar:
	rm -rf dist build theme/saida .pytest_cache tests/__pycache__ agent/__pycache__

# confere que todo pacote citado existe no archive do Ubuntu 26.04 e no rosdistro (precisa de root + chroot base)
checar:
	tools/checar-pacotes.py

# ISO (root; ver iso/LEIA-ME.md). GROS_SEM_FORNECEDOR=1 monta sem ROS/Claude/Firefox.
iso-lite: deb
	iso/construir.sh lite

iso-full: deb
	iso/construir.sh full
