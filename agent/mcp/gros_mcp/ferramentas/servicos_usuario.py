"""Serviço ou tarefa agendada do dono, a partir de um comando (plano 5.5, `servico_criar`; ADR 0050)."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import time

from .. import executar, portao
from ..registro import ErroFerramenta, booleano, ferramenta, texto
from . import _admin as adm
from . import _comum as c
from .dev import na_conta

MARCA = "# Criado pelo gros-mcp (servico_criar). Para tirar: peça ao Claude, ou apague o arquivo"
NOME = r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$"
SEM_ESCAPE = r"^[^\\]+$"                       # uma barra invertida no fim emendaria a linha seguinte da unidade
AGENDA = r"^[A-Za-z0-9*][A-Za-z0-9*:,./~ -]*$"
SC = ["systemctl", "--user"]


def pasta_das_unidades() -> str:
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd", "user")


def _aspas(palavra: str) -> str:
    """Uma palavra do ExecStart: nem o systemd nem ninguém troca nada dentro dela."""
    return '"' + palavra.replace("\\", "\\\\").replace('"', '\\"').replace("$", "$$").replace("%", "%%") + '"'


def montar(nome: str, exe: str, args: list[str], descricao: str, pasta: str, quando: str, horario: str | None, reiniciar: bool) -> dict:
    """{arquivo: conteúdo}. A marca no ambiente faz a parada de emergência derrubar o serviço, e a condição não o deixa voltar."""
    marca = " ".join(f"{k}={v}" for k, v in executar.marca().items())
    servico = [MARCA, "[Unit]", "Description=" + descricao.replace("%", "%%"), "ConditionPathExists=!/etc/gros/agent.disabled", "",
               "[Service]", "Type=" + ("oneshot" if quando == "horario" else "exec"),
               "ExecStart=" + " ".join(_aspas(x) for x in (exe, *args)),
               "WorkingDirectory=" + pasta.replace("%", "%%"), "Environment=" + marca]
    if reiniciar:
        servico += ["Restart=on-failure", "RestartSec=5"]
    if quando == "no_login":
        servico += ["", "[Install]", "WantedBy=default.target"]
    arquivos = {nome + ".service": "\n".join(servico) + "\n"}
    if quando == "horario":
        arquivos[nome + ".timer"] = "\n".join([MARCA, "[Unit]", "Description=Agenda de " + nome, "", "[Timer]", f"OnCalendar={horario}",
                                               "Persistent=true", "", "[Install]", "WantedBy=timers.target"]) + "\n"
    return arquivos


def _meus(nome: str) -> dict:
    """{arquivo: conteúdo} do que já existe com este nome na pasta do dono. Recusa o que não saiu daqui."""
    achados = {}
    for arq in (nome + ".service", nome + ".timer"):
        p = os.path.join(pasta_das_unidades(), arq)
        if not os.path.lexists(p):
            continue
        t = None if os.path.islink(p) else c.ler(p)
        if not (t or "").startswith(MARCA):
            raise ErroFerramenta(f"recusado: {p} já existe e não fui eu que criei")
        achados[arq] = t
    return achados


def _como_voltar(nome: str, velhos: dict) -> dict:
    """Para o `gros changes undo`: o que não existia sai. O que foi trocado ou removido só se mostra (acao vazia = não há como
    voltar): o comando antigo teria de passar de novo pelo portão, e daqui só há o arquivo pronto."""
    return {"acao": None, "nome": nome, "arquivos": velhos} if velhos else {"acao": "remover", "nome": nome}


def _conferir(ctx, arquivos: dict) -> None:
    """O systemd lê a unidade antes de ela entrar na pasta de verdade."""
    d = tempfile.mkdtemp(prefix="gros-unidade-")
    try:
        for arq, t in arquivos.items():
            with open(os.path.join(d, arq), "w", encoding="utf-8") as f:
                f.write(t)
        r = ctx.rodar(["systemd-analyze", "--user", "verify", *(os.path.join(d, a) for a in arquivos)], timeout=30)
        if not r.ok:
            raise ErroFerramenta(f"o systemd não aceita esta unidade, e nada foi gravado: {r.resumo_erro().replace(d + '/', '')}")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _mandar(ctx, *args: str):
    """systemctl --user que muda algo. Enquanto o systemd relê as unidades (basta outro programa pedir), ele recusa conexão: tenta de novo."""
    for espera in (1, 2, 4, 8, 0):
        r = ctx.mudar([*SC, *args], timeout=60)
        if r.ok or not espera or not re.search(r"connection refused|failed to connect", r.resumo_erro(), re.I):
            return r
        time.sleep(espera)


def _trocar(ctx, nome: str, novos: dict) -> None:
    """Deixa na pasta exatamente `novos` com este nome e avisa o systemd."""
    for arq in (nome + ".service", nome + ".timer"):
        p = os.path.join(pasta_das_unidades(), arq)
        if arq in novos:
            ctx.antes_de_mudar("grava " + p)
            adm.gravar(p, novos[arq])
        elif os.path.lexists(p):
            ctx.antes_de_mudar("apaga " + p)
            os.unlink(p)
    _mandar(ctx, "daemon-reload")


def _desligar(ctx, arquivos: dict) -> None:
    unidades = sorted(arquivos, key=lambda a: a.endswith(".service"))            # o timer primeiro: senão ele acorda o serviço
    if unidades:
        r = _mandar(ctx, "disable", "--now", "--", *unidades)
        if not r.ok:
            raise ErroFerramenta(f"não consegui desligar o que há com este nome: {r.resumo_erro()}")


def _ligar(ctx, arquivos: dict):
    """Liga o que tem hora ou login marcado; o que é só à mão fica parado (None)."""
    unidade = next((u for u in sorted(arquivos, reverse=True) if "[Install]" in arquivos[u]), None)
    return _mandar(ctx, "enable", "--now", "--", unidade) if unidade else None


def _existe_fora_daqui(ctx, nome: str) -> bool:
    for arq in (nome + ".service", nome + ".timer"):
        r = ctx.rodar([*SC, "show", "-p", "LoadState", "--", arq], timeout=15)
        if r.ok and c.chave_valor(r.out).get("LoadState", "not-found") != "not-found":
            return True
    return False


def _estado(ctx, unidade: str) -> dict:
    r = ctx.rodar([*SC, "show", "-p", "ActiveState,SubState,Result,NextElapseUSecRealtime", "--", unidade], timeout=15)
    p = c.chave_valor(r.out)
    return {"unidade": unidade, "ativo": p.get("ActiveState"), "sub": p.get("SubState"), "resultado": p.get("Result"),
            **({"proxima": p["NextElapseUSecRealtime"]} if p.get("NextElapseUSecRealtime") else {})}


def _validar(ctx, a: dict) -> dict:
    for campo in ("comando", "quando"):
        if campo not in a:
            raise ErroFerramenta(f"para criar, diga também: {campo}")
    if (a["quando"] == "horario") != ("horario" in a):
        raise ErroFerramenta("'horario' acompanha quando=horario, e só ele")
    if a["reiniciar"] and a["quando"] == "horario":
        raise ErroFerramenta("tarefa com horário roda e termina: reiniciar é para serviço que fica no ar")
    pasta = os.path.realpath(os.path.expanduser(a.get("pasta") or "~"))
    if not os.path.isdir(pasta):
        raise ErroFerramenta(f"a pasta não existe: {pasta}")
    if re.search(r"[\\\n]", pasta):
        raise ErroFerramenta("o nome da pasta tem barra invertida ou quebra de linha, e a unidade não a aceita")
    exe, *args = a["comando"]
    achado = os.path.expanduser(exe) if "/" in exe else executar.achar(exe) or na_conta(exe)
    if not achado or not os.path.isabs(achado) or not os.access(achado, os.X_OK) or os.path.isdir(achado):
        raise ErroFerramenta(f"não achei o programa {exe}: use um que esteja instalado ou o caminho inteiro de um executável")
    if re.search(r"[\"'\\$%;]", achado):
        raise ErroFerramenta(f"caminho com caractere que o systemd interpreta: {achado}")
    motivo = adm.recusa_do_portao([achado, *args], pasta)
    if motivo:
        raise ErroFerramenta(f"recusado: {motivo}. Um serviço roda sozinho, sem o portão olhar: por aqui só passa trabalho comum. "
                             "Se for isso mesmo, o dono cria pelo terminal.")
    if "horario" in a:
        r = ctx.rodar(["systemd-analyze", "calendar", "--", a["horario"]], timeout=15)
        if not r.ok:
            raise ErroFerramenta(f"o systemd não entende este horário: {r.resumo_erro(2)}. Exemplos: 'daily', 'Mon..Fri 08:30', '*:0/15'")
    return montar(a["nome"], achado, args, a.get("descricao") or a["nome"], pasta, a["quando"], a.get("horario"), a["reiniciar"])


@ferramenta("servico_criar", "Criar serviço do usuário",
            "Transforma um comando em serviço do dono no systemd (sem root): ao entrar na sessão, só à mão ou num horário. Também remove o que "
            "criou. O comando passa pelo portão como no terminal, e só entra o que é trabalho comum (nada de sudo). Refazer com o mesmo nome "
            "troca o anterior. Ver depois: servico_status com escopo=usuario.", "sistema",
            {"acao": texto("O que fazer.", enum=["criar", "remover"], default="criar"),
             "nome": texto("Nome curto (ex.: pasta-do-robo). Não pode começar com gros- nem plasma-.", NOME, minimo=2, maximo=48),
             "comando": {"type": "array", "description": "O programa e os argumentos, um por item. Sem shell: nada de |, > ou $VAR.",
                         "items": texto("Programa ou argumento.", minimo=0, maximo=1000), "minItems": 1, "maxItems": 40},
             "descricao": texto("Uma frase dizendo o que ele faz.", SEM_ESCAPE, maximo=120),
             "pasta": texto("Pasta em que roda (padrão: a pasta pessoal).", SEM_ESCAPE, maximo=300),
             "quando": texto("Quando roda.", enum=["no_login", "manual", "horario"]),
             "horario": texto("Com quando=horario, no formato do systemd: 'daily', 'Mon..Fri 08:30', '*:0/15'.", AGENDA, maximo=80),
             "reiniciar": booleano("Levanta de novo se cair.")},
            ["nome"], so_usuario=True, timeout=120)
def servico_criar(a, ctx):
    nome = a["nome"]
    if re.match(r"(gros|plasma)(-|$)", nome):
        raise ErroFerramenta("recusado: nome reservado para as unidades do GROS e do Plasma")
    velhos = _meus(nome)
    if a["acao"] == "remover":
        if not velhos:
            raise ErroFerramenta(f"não há serviço {nome} criado por aqui")
        ctx.guardar_anterior(_como_voltar(nome, velhos))
        _desligar(ctx, velhos)
        _trocar(ctx, nome, {})
        _mandar(ctx, "reset-failed", nome + ".service")          # se não estava em falha, não há o que limpar
        return {"nome": nome, "removidos": sorted(velhos), "resumo": f"removeu o serviço {nome}"}

    novos = _validar(ctx, a)
    if not velhos and _existe_fora_daqui(ctx, nome):
        raise ErroFerramenta(f"recusado: já existe uma unidade {nome} de um programa instalado; escolha outro nome")
    for arq, t in novos.items():                 # a unidade pronta também passa pelo portão, como se eu a gravasse com o Write
        classe, motivo = portao.classificador()[0]("Write", {"file_path": os.path.join(pasta_das_unidades(), arq), "content": t},
                                                   portao.classificador()[2](home=os.path.expanduser("~"), cwd=os.path.expanduser("~")))
        if classe in ("piso", "negado", "sensivel"):
            raise ErroFerramenta(f"recusado: {motivo}")
    _conferir(ctx, novos)
    ctx.guardar_anterior(_como_voltar(nome, velhos))
    _desligar(ctx, velhos)
    _trocar(ctx, nome, novos)
    principal = nome + (".timer" if a["quando"] == "horario" else ".service")
    r = _ligar(ctx, novos)
    if r is not None and not r.ok:               # nada de unidade quebrada tentando de novo a cada login
        try:
            _desligar(ctx, novos)
        finally:                                 # o systemd pode nem responder: o arquivo ruim sai do mesmo jeito
            _trocar(ctx, nome, velhos)
        _ligar(ctx, velhos)
        raise ErroFerramenta(f"{nome} não ligou, e deixei como era antes: {r.resumo_erro()}")
    if r is not None:
        time.sleep(0.5)                          # o que morre na largada aparece já aqui
    e = _estado(ctx, principal)
    como = {"no_login": "sobe a cada login", "manual": f"liga com: systemctl --user start {nome}", "horario": f"agenda: {a.get('horario')}"}
    return {"nome": nome, "arquivos": [os.path.join(pasta_das_unidades(), x) for x in novos], "estado": e, "quando": como[a["quando"]],
            **({"atencao": "caiu logo depois de ligar: veja o log com servico_status"} if e["ativo"] == "failed" else {}),
            "resumo": f"{'refez' if velhos else 'criou'} o serviço {nome}: {executar.comando_legivel(a['comando'])[:120]}"}
