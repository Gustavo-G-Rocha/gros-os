"""Pedaços comuns às ferramentas de administração: gravar arquivo (meu ou do root), pasta do dono e a opinião do portão sobre um comando."""
from __future__ import annotations

import os
import tempfile

from .. import auditoria, portao  # noqa: F401 — o portao põe a pasta do agente no sys.path
from ..registro import ErroFerramenta


def estado(*partes: str) -> str:
    """Caminho no estado do agente (~/.local/state/gros/agent), onde o portão não deixa o Bash do agente escrever."""
    return os.path.join(auditoria.registro.estado_usuario(), *partes)


def gravar(caminho: str, texto: str | bytes, modo: int = 0o644) -> None:
    """Troca o arquivo inteiro de uma vez."""
    os.makedirs(os.path.dirname(caminho), mode=0o700, exist_ok=True)
    dados = texto.encode() if isinstance(texto, str) else texto
    fd, novo = tempfile.mkstemp(dir=os.path.dirname(caminho), prefix=".gros-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(dados)
        os.chmod(novo, modo)
        os.replace(novo, caminho)
    except OSError:
        os.unlink(novo)
        raise


def gravar_como_root(ctx, caminho: str, texto: str, para_o_dono: str) -> None:
    """Põe `texto` em `caminho` como root e confere o que ficou."""
    ctx.exigir_root(para_o_dono)
    passagem = estado("passagem", os.path.basename(caminho))
    gravar(passagem, texto)
    try:
        r = ctx.mudar(["install", "-D", "-m", "0644", "--", passagem, caminho], root=True, timeout=20)
    finally:
        os.unlink(passagem)
    if not r.ok:
        raise ErroFerramenta(f"não consegui gravar {caminho}: {r.resumo_erro()}")
    with open(caminho, encoding="utf-8") as f:
        if f.read() != texto:
            raise ErroFerramenta(f"{caminho} não ficou como pedi: confira antes de usar")


def recusa_do_portao(argv: list[str], pasta: str) -> str | None:
    """Por que o portão não deixaria este comando rodar sozinho, sem ninguém olhando; None = pode. É o que vai para uma unidade ou um
    contêiner: ali o portão não vê mais nada, então só passa o que é trabalho comum."""
    import shlex

    import classificar
    import ganchos
    linha = {"command": shlex.join(argv)}
    classe, motivo = ganchos.classificar_chamada("Bash", linha, pasta)
    if classificar.PESO[classe] > classificar.PESO["outro"]:
        return motivo
    ctx = classificar.Ctx(home=os.path.expanduser("~"), cwd=pasta, ler=ganchos.ler_script)
    if classificar.abre_outra_sessao("Bash", linha, ctx):
        return "abre outra sessão do Claude, fora do seu controle"
    return None


def pasta_do_dono(caminho: str, criar: bool = False) -> str:
    """O caminho de verdade de uma pasta de projeto dentro da pasta pessoal. Recusa a pessoal inteira, pasta escondida e a que
    guarda credencial."""
    import classificar
    casa = os.path.realpath(os.path.expanduser("~"))
    p = os.path.realpath(os.path.join(casa, os.path.expanduser(caminho)))
    dentro = os.path.relpath(p, casa)
    if p == casa or dentro.startswith("..") or any(x.startswith(".") for x in dentro.split(os.sep)):
        raise ErroFerramenta(f"recusado: use uma pasta de projeto dentro da sua pasta pessoal, não {p}")
    ctx = classificar.Ctx(home=casa, cwd=p)
    if classificar.eh_segredo(p, ctx) or classificar.contem_segredo(p, ctx):
        raise ErroFerramenta(f"recusado: {p} guarda credencial")
    if criar:
        os.makedirs(p, mode=0o755, exist_ok=True)
    if not os.path.isdir(p):
        raise ErroFerramenta(f"a pasta não existe: {p}")
    return p


def usuario() -> str:
    """O nome da conta no Linux, conferido: vira nome de usuário de banco."""
    import pwd
    import re
    nome = pwd.getpwuid(os.getuid()).pw_name
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", nome):
        raise ErroFerramenta(f"o nome da sua conta ({nome}) não serve como usuário de banco")
    return nome
