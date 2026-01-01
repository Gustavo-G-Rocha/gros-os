# GROS (ADR 0040): programa sem terminal (VS Code, Kate, Dolphin) pede a senha da chave numa janela.
# shellcheck shell=sh
[ -n "$SSH_ASKPASS" ] || export SSH_ASKPASS=/usr/lib/gros/ssh-askpass
