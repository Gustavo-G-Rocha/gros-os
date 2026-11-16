# ADR 0002 — Como os `.deb` são montados

- **Data:** 16/11/2026 · **Estado:** aceito

## Contexto
Os pacotes `gros-*` são quase todos configuração, scripts e dependências — não há código compilado.
O plano pede um diretório por pacote em `packages/`.

## Decisão
Cada pacote é `packages/<nome>/` com:
- `control` — campos do pacote, sem `Version` nem `Maintainer` (vêm do `distro.conf`);
- `raiz/` — árvore de arquivos exatamente como vai para `/`;
- `conffiles`, `postinst`, `prerm`, `postrm` — opcionais.

`tools/build-deb.sh` copia arquivos gerados (CLI, tema, hooks) para dentro da árvore, gera
`changelog.Debian.gz` e `copyright`, e chama `dpkg-deb --root-owner-group --build`.
Todos os pacotes são `Architecture: all`.

## Por que não debhelper agora
Para pacote só de arquivos, `dpkg-deb` direto é mais curto e mais fácil de a IA auditar.
Quando entrar pacote com compilação (drivers ROS sem `.deb` para Lyrical), esse pacote ganha
`debian/` + `sbuild` próprio; o resto continua assim.

## Consequências
- `lintian` roda sobre o `.deb` final (`make lint`); erros bloqueiam, avisos são triados.
- A versão de todos os pacotes sobe junto, a partir de `distro.conf`.
