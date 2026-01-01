"""A própria distro: versão do GROS, pacotes gros-* e de onde vem cada arquivo (plano 5.5, "A própria distro"). Leitura."""
from __future__ import annotations

import os

from .. import portao
from ..registro import ErroFerramenta, ferramenta, texto
from . import _comum as c
from . import _origens as o
from .pacotes import apt_policy


@ferramenta("distro_info", "Sobre o GROS",
            "Versão do GROS e da base, pacotes gros-* instalados e quais têm versão mais nova no repositório, "
            "edição (Lite/Full) e nível do agente.", "leitura")
def distro_info(a, ctx):
    d = c.distro()
    r = ctx.rodar(["dpkg-query", "-W", "-f=${Package}\t${Version}\t${db:Status-Abbrev}\n", "gros-*"], timeout=15)
    pacotes = []
    for linha in r.out.splitlines():
        p = linha.split("\t")
        if len(p) == 3 and p[2].startswith("ii"):
            pacotes.append({"nome": p[0], "versao": p[1]})
    pol = apt_policy(ctx, [p["nome"] for p in pacotes])
    atrasados = [{"nome": p["nome"], "instalado": p["versao"], "disponivel": pol[p["nome"]]["candidato"]}
                 for p in pacotes if (pol.get(p["nome"]) or {}).get("candidato") not in (None, p["versao"])]
    nomes = {p["nome"] for p in pacotes}
    edicao = "full" if "gros-full" in nomes else "lite" if "gros-lite" in nomes else None
    osr = c.os_release()
    return {"gros": {"nome": d.get("nome", "GROS"), "versao": d.get("versao"), "base": d.get("base"),
                     "codinome_base": d.get("codinome_base"), "ros": d.get("ros")},
            "sistema": osr.get("PRETTY_NAME"), "edicao": edicao, "pacotes_gros": pacotes,
            "atualizacoes_gros": atrasados, "agente": {"nivel": portao.nivel(), "emergencia": portao.emergencia()},
            "fonte": "~/gros-os (repositório da distro)"}


@ferramenta("distro_fonte", "De onde vem este arquivo",
            "Diz de que pacote é um arquivo ou configuração desta máquina, se foi alterado aqui e, quando é do GROS, qual "
            "arquivo do repositório gros-os (~/gros-os) o gera. Para uma configuração da pasta pessoal, diz também qual é o "
            "padrão do sistema por trás dela.", "leitura",
            {"caminho": texto("Caminho completo, ex.: /etc/xdg/kwinrc ou ~/.config/kwinrc.", r"^(/|~/)", maximo=500)}, ["caminho"])
def distro_fonte(a, ctx):
    pedido = os.path.normpath(os.path.expanduser(a["caminho"]))
    if os.path.isdir(pedido) and not os.path.islink(pedido):
        raise ErroFerramenta(f"{pedido} é uma pasta: diga um arquivo")
    config_do_usuario = os.path.join(os.path.expanduser("~"), ".config") + "/"
    if pedido.startswith(config_do_usuario):
        padrao = "/etc/xdg/" + pedido[len(config_do_usuario):]
        skel = "/etc/skel/.config/" + pedido[len(config_do_usuario):]
        achados = [distro_fonte({"caminho": p}, ctx) for p in (padrao, skel) if o.dono(ctx, p)[1]]
        return {"caminho": pedido, "pacote": None, "padrao_do_sistema": achados,
                "onde_mexer": "este arquivo é só da sua conta. Para valer em toda máquina, leve o valor para o padrão do sistema "
                + ("acima" if achados else f"({padrao}), que nenhum pacote instala ainda")}
    caminho, pacote = o.dono(ctx, pedido)
    r = {"caminho": pedido, "pacote": pacote, **({"arquivo_do_pacote": caminho} if caminho != pedido else {})}
    if pacote is None:
        if not os.path.lexists(pedido):
            raise ErroFerramenta(f"{pedido} não existe e nenhum pacote instalado o conhece")
        return {**r, "onde_mexer": "nenhum pacote instala este arquivo: ele só existe nesta máquina. Para levar, escolha o pacote "
                "gros-* que cuida do assunto e passe em 'pacote' no distro_propor"}
    r["situacao"] = o.situacao(ctx, pacote, caminho)
    achado = o.origem(pacote, caminho)
    if achado:
        return {**r, "origem": achado[0], "tipo": achado[1], "onde_mexer": o.ONDE_MEXER.get(achado[1], achado[1])}
    if pacote.startswith("gros-"):
        return {**r, "origem": None, "onde_mexer": f"o {pacote} instalado não traz o mapa de origens: procure em externos/{pacote}/ "
                f"ou packages/{pacote}/ no repositório"}
    return {**r, "onde_mexer": f"é do {pacote}, que não é do GROS. Para mudar em toda máquina, um pacote gros-* tem de pôr a "
            "configuração por cima (arquivo próprio, pasta .d ou /etc/xdg), nunca trocar o arquivo dele"}
