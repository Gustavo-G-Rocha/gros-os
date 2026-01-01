---
name: gros-versao
description: Prepara uma nova versão da distro GROS (número, notas, testes, checklist). Só o dono chama, com /gros-versao.
disable-model-invocation: true
argument-hint: "[nova versão, ex.: 0.2.0]"
---

# Preparar a versão $ARGUMENTS do GROS

No repositório `~/gros-os`, numa branch `versao/$ARGUMENTS`:

1. Leia `STATUS.md` e `docs/COMO-CONTINUAR.md`. Se algo marcado "não testado" entra nesta versão, liste e pergunte.
2. Troque `versao` no `distro.conf` para `$ARGUMENTS` (só ali: é a fonte única).
3. Rode, nesta ordem, e anote o resultado de cada um: `make teste`, `make lint`, `sudo make fumaca`, `sudo make checar`.
4. Escreva as notas da versão em português: o que entrou, o que mudou de comportamento, o que ainda não está pronto
   e os riscos.
5. Atualize o `STATUS.md` (data, versão, resumo dos testes).
6. Commit pequeno na branch. **Não** crie tag, **não** envie para a `main`, **não** publique no APT: isso é do dono
   (o portão nega).
7. Entregue ao dono: nome da branch, resumo das notas e o checklist do Portão de Instalação Real (plano 9.7) com o
   que falta.
