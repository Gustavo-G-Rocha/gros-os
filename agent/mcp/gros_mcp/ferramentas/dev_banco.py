"""Banco de desenvolvimento no PostgreSQL ou no MySQL (plano 5.5, `dev_banco`; ADR 0050).

Sem senha em lugar nenhum: o usuário do banco tem o nome da conta do Linux e entra pelo soquete, onde o próprio sistema diz quem é
(peer no PostgreSQL, auth_socket no MySQL). Quem liga e desliga o serviço é o `gros svc`. Só apaga o banco que está em bancos.json, a
lista do que saiu daqui, e com o clique do dono.
"""
from __future__ import annotations

import json
import time

from ..registro import ErroFerramenta, ferramenta, texto
from . import _admin as adm
from . import _comum as c

RESERVADOS = {"postgres", "template0", "template1", "mysql", "sys", "information_schema", "performance_schema"}
SOQUETE = {"postgres": "/var/run/postgresql", "mysql": "/var/run/mysqld/mysqld.sock"}
PROGRAMA = {"postgres": "psql", "mysql": "mysql"}
ESPERA_S = 20


def _lista() -> list[dict]:
    try:
        d = json.loads(c.ler(adm.estado("bancos.json")) or "[]")
        return [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []
    except ValueError:
        return []


def _guardar(bancos: list[dict]) -> None:
    adm.gravar(adm.estado("bancos.json"), json.dumps(bancos, ensure_ascii=False), 0o600)


def _psql(sql: str) -> list[str]:
    return ["runuser", "-u", "postgres", "--", "psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-c", sql]


def _mysql(sql: str) -> list[str]:
    return ["mysql", "--no-defaults", "-u", "root", "-N", "-B", "-e", sql]


def _perguntar(ctx, motor: str, sql: str):
    return ctx.rodar((_psql if motor == "postgres" else _mysql)(sql), root=True, timeout=20)


def _bancos_do_motor(ctx, motor: str) -> set[str] | None:
    """Os que existem de verdade; None = o motor está parado."""
    r = _perguntar(ctx, motor, "SELECT datname FROM pg_database" if motor == "postgres" else "SHOW DATABASES")
    return set(r.out.split()) if r.ok else None


def _fazer(ctx, args: list[str]) -> None:
    r = ctx.mudar(args, root=True, timeout=60)
    if not r.ok:
        raise ErroFerramenta(f"não deu certo: {r.resumo_erro()}")


def _ligar(ctx, motor: str) -> set[str]:
    existem = _bancos_do_motor(ctx, motor)
    if existem is None:
        _fazer(ctx, ["gros", "svc", "start", motor])
        fim = time.monotonic() + ESPERA_S
        while (existem := _bancos_do_motor(ctx, motor)) is None:
            if time.monotonic() > fim:
                raise ErroFerramenta(f"o {motor} não respondeu em {ESPERA_S} s: veja o log com servico_status")
            time.sleep(1)
    return existem


def url(motor: str, usuario: str, nome: str) -> str:
    if motor == "postgres":
        return f"postgresql://{usuario}@/{nome}?host={SOQUETE[motor]}"
    return f"mysql://{usuario}@localhost/{nome}?unix_socket={SOQUETE[motor]}"


def _para_criar(motor: str, nome: str, dono: str) -> list[list[str]]:
    """No PostgreSQL, o primeiro cria o usuário, que pode já existir."""
    if motor == "postgres":
        return [["runuser", "-u", "postgres", "--", "createuser", "--no-superuser", "--no-createdb", "--no-createrole", dono],
                ["runuser", "-u", "postgres", "--", "createdb", "-O", dono, nome]]
    no_grant = nome.replace("_", "\\_")                      # no GRANT o "_" é curinga: sem isto valeria para outros bancos
    return [_mysql(f"CREATE USER IF NOT EXISTS '{dono}'@'localhost' IDENTIFIED WITH auth_socket; "
                   f"CREATE DATABASE `{nome}` CHARACTER SET utf8mb4; GRANT ALL ON `{no_grant}`.* TO '{dono}'@'localhost'")]


def _para_apagar(motor: str, nome: str) -> list[str]:
    return ["runuser", "-u", "postgres", "--", "dropdb", nome] if motor == "postgres" else _mysql(f"DROP DATABASE `{nome}`")


def _para_o_dono(acao: str, motor: str, nome: str | None, dono: str) -> str:
    ligar = f"gros svc start {motor}"
    if acao == "criar":                                  # ";": usuário que já existe não pode impedir o banco
        return "; ".join([ligar, *(c.para_o_dono([x]) for x in _para_criar(motor, nome, dono))])
    return {"listar": f"gros svc status {motor}", "desligar": f"gros svc stop {motor}", "ligar": ligar}.get(acao) \
        or f"{ligar} && {c.para_o_dono([_para_apagar(motor, nome)])}"


def _criar(ctx, motor: str, nome: str, dono: str) -> None:
    comandos = _para_criar(motor, nome, dono)
    if motor == "postgres" and _perguntar(ctx, motor, f"SELECT 1 FROM pg_roles WHERE rolname = '{dono}'").out.strip():
        comandos = comandos[1:]
    for x in comandos:
        _fazer(ctx, x)


@ferramenta("dev_banco", "Banco de desenvolvimento",
            "PostgreSQL e MySQL desta máquina: ligar, desligar, criar um banco (devolve a URL de conexão, sem senha: entra pelo soquete com a conta "
            "do Linux), listar e apagar os que foram criados por aqui (com o clique do dono).", "sistema",
            {"acao": texto("O que fazer.", enum=["ligar", "desligar", "criar", "listar", "apagar"]),
             "motor": texto("Qual banco.", enum=["postgres", "mysql"], default="postgres"),
             "nome": texto("criar e apagar: nome do banco (letras minúsculas, números e _).", r"^[a-z][a-z0-9_]*$", maximo=50)},
            ["acao"], timeout=120)
def dev_banco(a, ctx):
    acao, motor = a["acao"], a["motor"]
    nome = a.get("nome")
    if acao in ("criar", "apagar") and (not nome or nome in RESERVADOS):
        raise ErroFerramenta("diga o nome do banco" if not nome else f"{nome} é do próprio {motor}: escolha outro nome")
    if ctx.rodar([PROGRAMA[motor], "--version"], timeout=10).ausente:
        raise ErroFerramenta(f"o {motor} não está instalado: instale o gros-dev-db com pacote_instalar")
    meus, este, dono = _lista(), {"motor": motor, "nome": nome}, adm.usuario()
    if acao == "apagar" and este not in meus:
        raise ErroFerramenta(f"o banco {nome} não foi criado por aqui: só o dono apaga")
    ctx.exigir_root(_para_o_dono(acao, motor, nome, dono))
    if acao == "desligar":
        _fazer(ctx, ["gros", "svc", "stop", motor])
        return {"motor": motor, "ligado": False, "resumo": f"desligou o {motor}"}
    if acao == "listar":
        existem = _bancos_do_motor(ctx, motor)
        return {"motor": motor, "ligado": existem is not None, "bancos": [
            {**b, "existe": None if existem is None else b["nome"] in existem, "url": url(motor, dono, b["nome"])}
            for b in meus if b.get("motor") == motor]}
    existem = _ligar(ctx, motor)
    if acao == "ligar":
        return {"motor": motor, "ligado": True, "soquete": SOQUETE[motor], "resumo": f"ligou o {motor} (até o próximo boot)"}
    if acao == "criar":
        if nome in existem:
            raise ErroFerramenta(f"já existe um banco {nome}")
        _criar(ctx, motor, nome, dono)
        _guardar([b for b in meus if b != este] + [este])
        return {**este, "usuario": dono, "url": url(motor, dono, nome), "resumo": f"criou o banco {nome} no {motor}"}
    if nome in existem:
        if not ctx.confirmar(f"Apagar o banco {nome} do {motor}?", "Todas as tabelas e os dados dele somem, e não tem volta.\n"
                             f"Motivo: {a.get('motivo') or 'não disse'}", f"{motor}/{nome}"):
            raise ErroFerramenta(f"não apaguei: {ctx.resposta}")
        _fazer(ctx, _para_apagar(motor, nome))
    _guardar([b for b in meus if b != este])
    return {**este, "resumo": f"apagou o banco {nome} do {motor}" if nome in existem else f"{nome} já não existia: saiu só da lista"}
