#!/usr/bin/python3 -I
"""Fichas de liberação única do piso fixo (plano 5.4, spike J; ADR 0038).

`gros agent liberar <id>` (agent/pendencias.py; pede a senha do dono) cria uma ficha para UMA ação exata, que vence
em 10 minutos e é gasta no uso. Fica em <DIR>/<uid>/<sha256(ferramenta \\0 alvo)>, conteúdo "<o mesmo sha256> <validade>".

O portão roda como o usuário, sem sudo (no nível 1, e fora do grupo gros-agent, não há sudo sem senha), e precisa
gastar uma ficha que ele não consiga fabricar. Por isso a PASTA é do usuário, que pode apagar o que está nela, e o
ARQUIVO é do root, que ninguém falsifica. O que o usuário ainda poderia tentar, e a conferência que barra:
  renomear a ficha para o nome de outra ação            o sha256 está também no conteúdo
  trocar o arquivo entre abrir e apagar, para sobrar um  o arquivo aberto tem de ficar sem nome nenhum (st_nlink 0)
  montar por cima um FUSE que diz "sou do root"          tem de ser o mesmo sistema de arquivos do DIR
"""
import hashlib
import json
import os
import stat
import sys
import time

# ajuste de teste só fora do pacote: rodando de /usr/lib/gros, as fichas são sempre as do root
PRODUCAO = os.path.realpath(__file__).startswith("/usr/lib/gros/")
DIR = "/run/gros/fichas" if PRODUCAO else os.environ.get("GROS_FICHAS", "/run/gros/fichas")
VALIDADE_S = 600


def alvo(ferramenta: str, entrada) -> str:
    """O texto que identifica a ação inteira: é ele que o dono lê antes de liberar e é dele que sai a ficha. Num
    comando, o comando; numa leitura, o arquivo; no resto (edição, MCP), todos os campos, com o conteúdo."""
    if not isinstance(entrada, dict):
        return str(entrada or "")
    if ferramenta in ("Bash", "Monitor"):
        return str(entrada.get("command") or "")
    if ferramenta in ("Read", "NotebookRead") and isinstance(entrada.get("file_path"), str):
        return entrada["file_path"]
    linhas = []
    for k in sorted(entrada, key=lambda k: (k not in ("file_path", "notebook_path"), k)):
        v = entrada[k]
        k = k if k.isidentifier() else json.dumps(k)
        if not isinstance(v, str):
            linhas.append(f"{k} = {json.dumps(v, sort_keys=True, ensure_ascii=False)}")
        elif "\n" in v:
            linhas += [f"{k}:", *("  | " + linha for linha in v.split("\n"))]
        else:
            linhas.append(f"{k}: {v}")
    return "\n".join(linhas)


def _chave(ferramenta: str, alvo: str) -> str:
    """Texto exato: juntar espaços faria 'x # nota' e 'x #<quebra de linha>nota' valerem a mesma ficha."""
    return hashlib.sha256((ferramenta + "\0" + alvo).encode("utf-8", "surrogatepass")).hexdigest()


def _uid() -> int:
    """De quem é a ficha: quem roda, ou quem chamou o sudo."""
    quem = os.environ.get("SUDO_UID", "")
    return int(quem) if os.geteuid() == 0 and quem.isdigit() else os.getuid()


def criar(ferramenta: str, alvo: str, agora: float | None = None) -> str:
    """Como root. A pasta é do usuário: nada aqui segue link nem reaproveita arquivo que já estava lá."""
    uid, chave = _uid(), _chave(ferramenta, alvo)
    pasta = os.path.join(DIR, str(uid))
    os.makedirs(DIR, mode=0o755, exist_ok=True)
    try:
        os.mkdir(pasta, 0o700)
    except FileExistsError:
        pass
    d = os.open(pasta, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.fstat(d).st_dev != os.stat(DIR).st_dev:
            raise OSError(f"há algo montado em {pasta}")
        os.fchown(d, uid, -1)
        os.fchmod(d, 0o700)
        try:
            os.unlink(chave, dir_fd=d)
        except FileNotFoundError:
            pass
        f = os.open(chave, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=d)
        try:
            os.fchmod(f, 0o644)
            os.write(f, f"{chave} {(agora or time.time()) + VALIDADE_S}\n".encode())
        finally:
            os.close(f)
    finally:
        os.close(d)
    return os.path.join(pasta, chave)


def consumir(ferramenta: str, alvo: str, agora: float | None = None) -> bool:
    """Gasta a ficha desta ação. Só vale a que é do root, está no prazo e sumiu de verdade."""
    chave = _chave(ferramenta, alvo)
    abertos = []
    try:
        base = os.stat(DIR)
        dono = 0 if PRODUCAO else base.st_uid
        d = os.open(os.path.join(DIR, str(_uid())), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        abertos.append(d)
        f = os.open(chave, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=d)
        abertos.append(f)
        antes = os.fstat(f)
        dita, _, validade = os.read(f, 200).decode("ascii").partition(" ")
        os.unlink(chave, dir_fd=d)
        return (stat.S_ISREG(antes.st_mode) and antes.st_uid == dono and antes.st_dev == base.st_dev
                and os.fstat(f).st_nlink == 0 and dita == chave and (agora or time.time()) <= float(validade))
    except (OSError, ValueError):
        return False
    finally:
        for fd in abertos:
            os.close(fd)


def main(a: list[str]) -> int:
    if a == ["criar-da-entrada"]:            # o gros manda por aqui: argumento de sudo fica no journal, e o alvo pode ter segredo
        pedido = json.load(sys.stdin)
        ferramenta, texto = pedido["ferramenta"], pedido["alvo"]
    elif len(a) == 3 and a[0] == "criar":
        ferramenta, texto = a[1], a[2]
    else:
        print("uso: ficha.py criar <ferramenta> <alvo> | criar-da-entrada  (JSON {ferramenta, alvo} na entrada)", file=sys.stderr)
        return 2
    if not (isinstance(ferramenta, str) and isinstance(texto, str) and ferramenta and texto):
        print("ficha.py: ferramenta e alvo são textos, e nenhum pode ser vazio", file=sys.stderr)
        return 2
    print(criar(ferramenta, texto))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
