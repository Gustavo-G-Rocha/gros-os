"""Contêiner com outra versão do ROS, sem root e com pasta própria (plano 5.5, `dev_container`; ADR 0050).

O distrobox do plano monta a pasta pessoal inteira dentro do contêiner, com as credenciais do dono. Aqui é o podman direto, com uma
pasta só. A imagem é a oficial do Docker Hub, presa pelo resumo (digest): ninguém troca o conteúdo sem este arquivo mudar.
"""
from __future__ import annotations

import json

from .. import executar
from ..registro import ErroFerramenta, booleano, ferramenta, texto
from . import _admin as adm

# docker.io/library/ros, etiquetas humble-ros-base e jazzy-ros-base em 22/12/2026
IMAGENS = {"humble": "docker.io/library/ros@sha256:c9216ad36f6d7c69994cb192df28f6d325766dc2e0851f0c2809f438d7e5c221",
           "jazzy": "docker.io/library/ros@sha256:72ddfbf080e5aa3f12270626523dbfd8f38a2becb494ef19d40850196bf33adb"}
ETIQUETA = "org.gros.criado-por=gros-mcp"
PASTA = "~/conteineres"


def _todos(ctx) -> list[dict]:
    r = ctx.rodar(["podman", "ps", "--all", "--filter", "label=" + ETIQUETA, "--format", "json"], timeout=30)
    if r.ausente:
        raise ErroFerramenta("falta o podman: instale com pacote_instalar")
    if not r.ok:
        raise ErroFerramenta(f"podman falhou: {r.resumo_erro()}")
    try:
        lidos = json.loads(r.out or "[]") or []
    except ValueError:
        raise ErroFerramenta("não entendi a resposta do podman") from None
    return [{"nome": (x.get("Names") or ["?"])[0].removeprefix("gros-"), "estado": x.get("State"), "ros": (x.get("Labels") or {}).get("org.gros.ros"),
             "pasta": (x.get("Labels") or {}).get("org.gros.pasta")} for x in lidos]


def _achar(ctx, nome: str) -> dict | None:
    return next((x for x in _todos(ctx) if x["nome"] == nome), None)


def _entrar(nome: str) -> str:
    return f"podman exec -it gros-{nome} /ros_entrypoint.sh bash"


@ferramenta("dev_container", "Contêiner do ROS",
            "Contêiner com ROS Humble ou Jazzy, sem root, que só enxerga uma pasta: criar (baixa uns 300 MB; volta na hora, acompanhe com "
            "acao=estado), listar, iniciar, parar e apagar (com o clique do dono).", "sistema",
            {"acao": texto("O que fazer.", enum=["criar", "estado", "listar", "iniciar", "parar", "apagar"]),
             "nome": texto("Nome curto (todas menos listar).", r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$", maximo=24),
             "ros": texto("Versão do ROS (em criar).", enum=sorted(IMAGENS), default="humble"),
             "caminho": texto("Pasta que ele enxerga, em /trabalho (padrão: ~/conteineres/<nome>).", r"^[^-]", maximo=300),
             "rede_do_pc": booleano("Usa a rede do PC em vez de uma própria: preciso para conversar com os nós ROS de fora.")},
            ["acao"], so_usuario=True, timeout=60, rede=True)
def dev_container(a, ctx):
    acao = a["acao"]
    if acao == "listar":
        return {"conteineres": [{**x, "entrar": _entrar(x["nome"])} for x in _todos(ctx)], "imagens": sorted(IMAGENS)}
    if "nome" not in a:
        raise ErroFerramenta("diga o nome do contêiner")
    nome, este = a["nome"], _achar(ctx, a["nome"])
    tarefa = "conteiner-" + nome
    if acao == "estado":
        return {**ctx.tarefa("estado", tarefa), "conteiner": este, **({"entrar": _entrar(nome)} if este else {})}
    if acao == "criar":
        if este:
            raise ErroFerramenta(f"já existe um contêiner {nome}")
        pasta = adm.pasta_do_dono(a.get("caminho") or f"{PASTA}/{nome}", criar="caminho" not in a)
        if ":" in pasta:
            raise ErroFerramenta("o podman não aceita dois-pontos no nome da pasta")
        cmd = ["podman", "create", "--name", "gros-" + nome, "--hostname", nome, "--label", ETIQUETA, "--label", "org.gros.ros=" + a["ros"],
               "--label", "org.gros.pasta=" + pasta, "--userns=keep-id", "--security-opt=no-new-privileges", "--volume", pasta + ":/trabalho",
               "--workdir", "/trabalho", *[f"--env={k}={v}" for k, v in executar.marca().items()],      # a parada de emergência alcança
               *(["--network=host", "--ipc=host"] if a["rede_do_pc"] else []), IMAGENS[a["ros"]], "sleep", "infinity"]
        motivo = adm.recusa_do_portao(cmd, pasta)
        if motivo:
            raise ErroFerramenta(f"recusado: {motivo}")
        ctx.guardar_anterior({"acao": "apagar", "nome": nome})
        return {**ctx.tarefa("iniciar", tarefa, cmd, memoria="2G", limite_s=3600), "pasta": pasta, "entrar": _entrar(nome),
                "proximo": f"quando a tarefa terminar: acao=iniciar, e então entrar. Instalar lá dentro: podman exec -u root gros-{nome} apt-get install …", "resumo": f"criando o contêiner {nome} (ROS {a['ros']})"}
    if acao in ("parar", "apagar") and ctx.tarefa("estado", tarefa)["rodando"]:          # ainda baixando: senão ele nasceria depois
        ctx.guardar_anterior({"acao": None, "nome": nome, "estado": "baixando"})
        ctx.tarefa("parar", tarefa)
        este = _achar(ctx, nome)                                                        # pode ter ficado pronto nesse meio
        if este is None:
            return {"nome": nome, "resumo": f"desistiu de criar o contêiner {nome}: parou o download"}
    if este is None:
        raise ErroFerramenta(f"não há contêiner {nome} criado por aqui")
    if acao == "apagar" and not ctx.confirmar(
            f"Apagar o contêiner {nome}?", f"Some o que foi instalado dentro dele. A pasta {este['pasta']} fica.\nMotivo: {a.get('motivo') or 'não disse'}", nome):
        raise ErroFerramenta(f"não apaguei: {ctx.resposta}")
    volta = {"iniciar": "parar", "parar": "iniciar"}.get(acao)                 # apagado não volta: só se mostra o que era
    ctx.guardar_anterior({"acao": volta, "nome": nome} if volta else {"acao": None, **este})
    r = ctx.mudar(["podman", *{"iniciar": ["start"], "parar": ["stop", "-t", "5"], "apagar": ["rm", "--force", "-t", "5"]}[acao], "gros-" + nome], timeout=60)
    if not r.ok:
        raise ErroFerramenta(f"podman falhou: {r.resumo_erro()}")
    como = {"iniciar": "ligou", "parar": "parou", "apagar": "apagou"}[acao]
    return {"nome": nome, "resumo": f"{como} o contêiner {nome}", **({"entrar": _entrar(nome)} if acao == "iniciar" else {})}
