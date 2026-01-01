"""Pedaços comuns às ferramentas de desktop: sessão gráfica, pastas do usuário e linhas dos arquivos do KDE."""
from __future__ import annotations

import os
import re
import sys
import tempfile

from .. import auditoria, config, portao  # noqa: F401 — o portao põe a pasta do agente no sys.path
from ..registro import ErroFerramenta

AUSENTE = "__GROS_AUSENTE__"            # o que o kreadconfig6 devolve quando ninguém definiu a chave


def exigir_sessao(o_que: str) -> None:
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        raise ErroFerramenta(f"{o_que}: não há sessão gráfica neste processo. Abra o Claude dentro do Plasma")


def sem_rotina(o_que: str) -> None:
    if auditoria.rotina():
        raise ErroFerramenta(f"{o_que}: em rotina não há ninguém na frente da tela para ver isso acontecer")


def _pasta_xdg(variavel: str, padrao: str) -> str:
    v = os.environ.get(variavel) or ""
    return v if os.path.isabs(v) else os.path.expanduser(padrao)


def pasta_config() -> str:
    return _pasta_xdg("XDG_CONFIG_HOME", "~/.config")


def pasta_dados() -> str:
    return _pasta_xdg("XDG_DATA_HOME", "~/.local/share")


def pastas_de_dados() -> list[str]:
    """Da que ganha para a que perde, com as do Flatpak, que a sessão do Plasma põe no XDG_DATA_DIRS."""
    outras = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    outras += ["/usr/local/share", "/usr/share", "/var/lib/flatpak/exports/share",
               os.path.expanduser("~/.local/share/flatpak/exports/share")]
    return list(dict.fromkeys([pasta_dados(), *(p.rstrip("/") for p in outras if os.path.isabs(p))]))


def ajudante(nome: str) -> list[str]:
    """argv de um programa desta pasta (começa com "_"), que roda à parte porque precisa de mais que a biblioteca padrão."""
    return [sys.executable or "/usr/bin/python3", "-I",
            config.var("GROS_AJUDANTE_" + nome.upper(), os.path.join(os.path.dirname(os.path.realpath(__file__)), f"_{nome}.py"))]


def escrita_permitida(caminho: str) -> None:
    """O arquivo do usuário, com os links resolvidos, passa pela mesma régua de caminhos do portão."""
    import classificar as c
    ctx = c.Ctx(home=os.path.expanduser("~"), cwd=os.getcwd())
    for p in {caminho, os.path.realpath(caminho)}:
        classe, motivo = c.classe_escrita(c.normalizar(p, ctx), ctx)
        if c.PESO[classe] >= c.PESO["sistema"]:
            raise ErroFerramenta(f"não mexo neste arquivo: {motivo}")


def guardar(ctx, anterior: dict) -> None:
    """guardar_anterior() com o que a própria ferramenta aceita de volta (é o que o `gros changes undo` faz). O histórico
    corta texto grande e esconde credencial: valor que não volta inteiro não pode ser trocado."""
    if auditoria.limpo(anterior, 2000) != anterior:
        raise ErroFerramenta("o valor de agora não cabe no histórico (grande demais, ou parece credencial), e sem ele não daria "
                             "para desfazer. Nada foi alterado: o dono muda nas Configurações do sistema")
    ctx.guardar_anterior(anterior)


def gravar(caminho: str, texto: str) -> None:
    """Arquivo inteiro ou nada. Num link, grava no alvo dele."""
    caminho = os.path.realpath(caminho)
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=os.path.dirname(caminho), prefix=".gros-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(texto)
        if os.path.exists(caminho):
            os.chmod(temp, os.stat(caminho).st_mode & 0o777)
        os.replace(temp, caminho)
    except BaseException:
        os.unlink(temp)
        raise


# ---------------------------------------------------------------- linhas de um arquivo do KDE (ou do mimeapps.list)

def _linhas_da_chave(linhas: list[str], grupo: list[str], chave: str) -> list[int]:
    cabecalho, atual, achadas = "".join(f"[{g}]" for g in grupo), None, []
    for i, linha in enumerate(linhas):
        s = linha.strip()
        if s.startswith("["):
            atual = s
        elif atual == cabecalho and re.sub(r"\[\$\w+\]$", "", s.partition("=")[0].strip()) == chave:     # Chave[$d] não tem "="
            achadas.append(i)
    return achadas


def _ler_linhas(caminho: str) -> list[str]:
    try:
        with open(caminho, encoding="utf-8", errors="surrogateescape", newline="") as f:
            return f.read().splitlines(keepends=True)
    except FileNotFoundError:
        return []
    except OSError as e:
        raise ErroFerramenta(f"não consegui ler {caminho}: {e.strerror}") from None


def valores(caminho: str, grupo: list[str], chave: str) -> list[str]:
    linhas = _ler_linhas(caminho)
    return [linhas[i].partition("=")[2].strip() for i in _linhas_da_chave(linhas, grupo, chave)]


def no_arquivo(caminho: str, grupo: list[str], chave: str) -> bool:
    """A chave está no arquivo do usuário, ou o valor vem do padrão do sistema?"""
    return bool(valores(caminho, grupo, chave))


def tirar_linha(caminho: str, grupo: list[str], chave: str) -> None:
    """Volta ao padrão do sistema. O `kwriteconfig6 --delete` não serve: grava "Chave[$d]", que esconde o padrão."""
    linhas = _ler_linhas(caminho)
    fora = set(_linhas_da_chave(linhas, grupo, chave))
    if fora:
        gravar(caminho, "".join(l for i, l in enumerate(linhas) if i not in fora))
