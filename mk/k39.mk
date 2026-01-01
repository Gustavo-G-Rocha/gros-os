# Web e editor da Full (ADR 0047): pnpm, ng, mise, Node-RED, Elixir e a lista do VS Code num Ubuntu 26.04 limpo, com
# usuário novo e sem rede. Root, rede (para instalar) e o chroot base.
.PHONY: fumaca-web
fumaca-web: deb
	python3 tools/externos.py montar mise gros-npm node-red elixir-hex-phoenix
	tests/fumaca-web.sh
