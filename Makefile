.PHONY: tema teste deb lint fumaca tudo limpar checar iso-lite iso-full

tema:
	python3 theme/gerar.py

# suíte de travas + pytest (um processo por arquivo, em paralelo). Um arquivo só: python3 -m pytest -q tests/test_x.py
teste: tema
	python3 agent/classificar.py --suite tests/perigosos.txt
	python3 tests/rodar.py

deb: tema
	tools/build-deb.sh

lint: deb
	lintian --fail-on error --suppress-tags-from-file tests/lintian-ignorar.txt dist/*.deb
	python3 tools/checar-avx.py --gros dist/*.deb
	python3 tools/origens.py --conferir dist/*.deb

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

# snapshots de verdade num disco btrfs em ARQUIVO (loop): primeiro boot, apt, menu do GRUB, volta da raiz.
# Precisa de root, internet e do chroot base (ver tests/btrfs-snapshots.sh). ADR 0013.
snapshots: deb
	tests/btrfs-snapshots.sh

# pontos do agente num btrfs em ARQUIVO: desfazer uma ação sem levar as outras, rm -rf no /home, limpeza (root).
# A parte que precisa de sessão e de tela (polkit, janela da senha) é o tests/ponto-sem-senha.sh, só em máquina descartável.
.PHONY: pontos
pontos: deb
	tests/btrfs-home.sh

# gros-boas-vindas instalado num Ubuntu 26.04 limpo + render offscreen de todas as telas (root; ADR 0015).
# CAPTURAS=docs/evidencias/boas-vindas copia as PNGs para lá.
.PHONY: fumaca-boas-vindas
fumaca-boas-vindas: deb
	tests/fumaca-boas-vindas.sh "$${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}" "$(CAPTURAS)"

# o Plasma de verdade, com a tela virtual do KWin, entra seis vezes e tem de subir inteiro no tema da hora (root; ADR 0052).
# CAPTURAS=pasta guarda as telas.
.PHONY: fumaca-tema
fumaca-tema: deb
	tests/tema-na-entrada-chroot.sh "$${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}" "$(CAPTURAS)"

# repositórios de fornecedor (ADR 0007): chaves contra as publicadas hoje, IDs do Flathub e candidatos
# de cada pacote "fornecedor" num chroot com o gros-repos (root + rede)
checar-fornecedores: deb
	tools/checar-fornecedores.py

# aceitação do gros-repos num Ubuntu 26.04 limpo: gancho da ISO, candidatos, instala firefox e claude-code,
# convivência com VS Code, Claude Desktop e ros2-apt-source (root + rede; ~1 GB de download)
fumaca-fornecedores: deb
	tests/fumaca-fornecedores.sh

.PHONY: checar-fornecedores fumaca-fornecedores

# driver NVIDIA e entradas extras do GRUB num chroot Ubuntu 26.04 com kernel (root; ADR 0014)
.PHONY: hw
hw: deb
	tests/hw-chroot.sh

# Identidade visual (ADR 0008): instala o gros-theme num chroot do Ubuntu 26.04, confere a ativação e
# captura Plymouth, SDDM e GRUB desenhados de verdade; depois monta docs/evidencias/galeria/ para aprovação.
# Precisa de root, debootstrap/chroot base, Xvfb, ImageMagick e PyQt6 (python3-pyqt6.qtquick).
.PHONY: galeria
galeria: deb
	sudo tests/identidade-chroot.sh build/capturas
	python3 theme/galeria.py --capturas build/capturas

# gros-agent instalado num chroot limpo: hooks, registro do root (dono/permissão), units, polkit, remoção (root)
.PHONY: fumaca-agente
fumaca-agente: deb
	tests/fumaca-agente.sh

# gros-mcp: regenera docs/gros-mcp.md a partir do registro de ferramentas (regra 6; ADR 0011)
mcp-doc:
	python3 agent/mcp/gros-mcp --doc > docs/gros-mcp.md

# gros-mcp instalado num Ubuntu 26.04 limpo (chroot), servidor chamado por stdio lá dentro (root)
fumaca-mcp: deb
	tests/fumaca-mcp.sh

.PHONY: mcp-doc fumaca-mcp

# repositório APT do GROS (ADR 0018). Assinado: GROS_APT_CHAVE=<impressão digital> make repo-apt (chave do Gustavo).
repo-apt: deb
	tools/repo-apt.sh

# laboratório: sem assinatura (cliente com [trusted=yes]); saída em build/apt
repo-apt-lab: deb
	tools/repo-apt.sh --sem-assinatura

# teste de verdade num chroot Ubuntu 26.04 limpo, com chave de TESTE e http local (root)
fumaca-repo-apt:
	tests/repo-apt-chroot.sh

.PHONY: repo-apt repo-apt-lab fumaca-repo-apt

# instalar.sh convertendo um Ubuntu 26.04 com os pacotes do Kubuntu, num disco em arquivo (root; horas; ADR 0039)
fumaca-converter: deb
	tests/instalar-chroot.sh

.PHONY: fumaca-converter

# corpus de arquivos (plano 8.3/11): validade + modo sistema num chroot 26.04 (root) e ROS de verdade
corpus: deb
	tests/corpus-chroot.sh

corpus-ros:
	tests/corpus-ros.sh

checar-mime:
	mkdir -p build/corpus
	python3 tools/checar-mime.py estatico --relatorio build/corpus/estatico.md
.PHONY: corpus corpus-ros checar-mime

# drivers ROS sem release para Lyrical (ADR 0017) -> dist/ros/*.deb. Precisa do ROS instalado e de rede
# (só para baixar código e dependências: a compilação roda num namespace sem rede, --isolar-rede).
.PHONY: ros-deb fumaca-ros-deb ponta-a-ponta-ros-deb
ros-deb:
	tools/ros-deb/construir.py --instalar-deps --isolar-rede

# o mesmo num Ubuntu 26.04 limpo, sem ROS nem ferramenta no sistema de fora: é o que serve nas máquinas do GitHub, cujo
# gcc gera x86-64-v3 por padrão (root, rede)
.PHONY: ros-deb-limpo
ros-deb-limpo:
	tools/ros-deb/construir-limpo.sh

# dist/ros/*.deb num Ubuntu 26.04 limpo só com o repositório do ROS: as dependências declaradas bastam? (root, rede)
# O que faltar em dist/ros ela compila antes, como o ros-deb-limpo.
fumaca-ros-deb:
	tools/ros-deb/testar-instalacao.sh

# micro-ROS de ponta a ponta sem placa: cliente XRCE-DDS de verdade por UDP, serial (par de pty) e pseudoterminal
# (sistema com o ROS e o ros-lyrical-micro-ros-agent instalados: construir.py --instalar)
ponta-a-ponta-ros-deb:
	tools/ros-deb/testar-ponta-a-ponta.sh

# a biblioteca Arduino e o programa modelo numa placa simulada (QEMU), falando com o agente (ADR 0049)
.PHONY: placa-micro-ros
placa-micro-ros:
	tools/ros-deb/testar-placa.sh

# Programas de terceiros sem .deb no archive nem Flatpak (ADR 0016): baixa a versão fixada, confere o
# sha256 e monta dist/extras/*.deb (a receita da ISO já pega dist/**/*.deb). Receitas em externos/.
.PHONY: externos lint-externos fumaca-externos
externos:
	python3 tools/externos.py montar

lint-externos: externos
	python3 tools/externos.py lint

# instala dist/extras/*.deb num Ubuntu 26.04 limpo e testa cada programa (root; rode 'make externos' antes)
fumaca-externos:
	tests/fumaca-externos.sh

# compila as receitas "tipo = compilar" do catálogo (pacotes do R) num chroot limpo e põe o .deb em dist/extras (root).
# O QCAD, ainda pendente, só pelo nome: sudo tools/compilar-externos.sh qcad (horas)
.PHONY: compilar-externos
compilar-externos:
	tools/compilar-externos.sh

# alvos de cada parte: um arquivo mk/<parte>.mk por pacote de trabalho (manter na última linha)
-include mk/*.mk
