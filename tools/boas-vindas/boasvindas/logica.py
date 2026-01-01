"""Escolhas do usuário -> ações. Preferências, marca de "já rodou" e execução. Sem Qt.

Cada passo vira uma lista de `Acao`. Só três tipos:
  rodar        comando que o assistente roda e espera (git config, gros ros, pkexec do nível…)
  terminal     abre um terminal para o USUÁRIO agir (gh auth login, claude, rclone config, gros install)
  preferencia  só grava em ~/.config/gros/preferencias.conf

O assistente nunca vê credencial: login é sempre `terminal`, e o estado de login só é conferido pela
existência do arquivo (ambiente.gh_logado / claude_logado).
"""
from __future__ import annotations

import configparser
import os
import re
import secrets
import subprocess
import time
from dataclasses import dataclass, field

from . import ambiente

NAO_IMPLEMENTADO = 3        # código de saída do gros para "ainda não foi construído"
PKEXEC_CANCELADO = (126, 127)


# ------------------------------------------------------------------ arquivos do usuário

def pasta_gros() -> str:
    return os.path.join(ambiente.pasta_config(), "gros")


def arquivo_marca() -> str:
    return os.path.join(pasta_gros(), "boas-vindas.feito")


def arquivo_preferencias() -> str:
    return os.path.join(pasta_gros(), "preferencias.conf")


def ja_rodou() -> bool:
    return os.path.exists(arquivo_marca())


def marcar_feito(motivo: str = "concluído") -> None:
    os.makedirs(pasta_gros(), exist_ok=True)
    with open(arquivo_marca(), "w", encoding="utf-8") as f:
        f.write(f"# o assistente de boas-vindas não abre mais sozinho. Para abrir: gros-boas-vindas\n"
                f"{motivo} em {time.strftime('%Y-%m-%d %H:%M:%S')}\n")


def deve_abrir_no_login(raiz: str = "/") -> str | None:
    """O que o autostart abre: 'ao-vivo', 'assistente' ou None (nada)."""
    if ambiente.ao_vivo(raiz):
        return "ao-vivo"
    if ja_rodou():
        return None
    return "assistente"


def gravar_preferencias(secoes: dict[str, dict[str, str]]) -> None:
    """Mescla no preferencias.conf (outras ferramentas do GROS leem daqui; ADR 0015)."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(arquivo_preferencias(), encoding="utf-8")
    for sec, valores in secoes.items():
        if not cp.has_section(sec):
            cp.add_section(sec)
        for k, v in valores.items():
            cp[sec][k] = str(v)
    os.makedirs(pasta_gros(), exist_ok=True)
    tmp = arquivo_preferencias() + ".novo"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("# Escolhas do assistente de boas-vindas (gros-boas-vindas). Pode editar à mão.\n")
        cp.write(f)
    os.replace(tmp, arquivo_preferencias())


def ler_preferencias() -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(arquivo_preferencias(), encoding="utf-8")
    return cp


# ------------------------------------------------------------------ o aviso único do nível

def avisar_nivel(s: Situacao, rodar=subprocess.run) -> bool:
    """O assistente saiu sem ser concluído (ou nem abriu): uma notificação, uma vez só, diz em que nível o Claude está e
    onde mudar. Fica na tela até alguém fechar."""
    from . import textos
    marca = os.path.join(pasta_gros(), "nivel.avisado")
    if ja_rodou() or os.path.exists(marca) or not (s.agente and s.dono):
        return False
    texto = textos.AVISO_NIVEL.format(faz=textos.NIVEIS[s.nivel][2]) + (" " + textos.AVISO_REMOTO if s.remote and s.nivel else "")
    try:
        r = rodar(["notify-send", "-a", textos.TITULO_JANELA, "-i", "dialog-information", "-u", "critical",
                   textos.AVISO_NIVEL_TITULO.format(n=s.nivel, nome=textos.NIVEIS[s.nivel][0].lower()), texto],
                  capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            return False
        os.makedirs(pasta_gros(), exist_ok=True)
        with open(marca, "w", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S\n"))
    except (OSError, subprocess.SubprocessError):
        return False                                    # sem marca: tenta de novo na próxima vez
    return True


# ------------------------------------------------------------------ escolhas e validação

def sortear_dominio() -> int:
    """1..101: no Linux, domínios acima de 101 colidem com as portas efêmeras (documentação do ROS 2).
    O 0 fica de fora porque é o padrão de todo mundo."""
    return secrets.randbelow(101) + 1


RE_EMAIL = re.compile(r"^[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[^@\s<>\"',;.]{2,}$")


def email_valido(e: str) -> bool:
    return bool(RE_EMAIL.match(e.strip()))


def nome_valido(n: str) -> bool:
    n = n.strip()
    return 0 < len(n) <= 200 and not any(c in n for c in "<>\n\r\0")


@dataclass
class Escolhas:
    tema: str = "auto"              # escuro | claro | auto (padrão do GROS: troca dia/noite, ADR 0008)
    perfil: str = "normal"          # normal | fraca
    git_nome: str = ""
    git_email: str = ""
    nivel: int = 3                  # plano 5.4: padrão 3
    aceite_nivel3: bool = False     # só conta para SUBIR ao 3; a máquina que nasceu nele não pede aceite (decisão 2B)
    remote: bool = True             # ligado de fábrica (decisão 8B)
    rotinas: bool = True
    ros_dominio: int = field(default_factory=sortear_dominio)
    ros_alcance: str = "local"      # local | lan
    backup: str = "depois"          # depois | disco | nuvem
    backup_destino: str = ""


def falta_aceite(e: Escolhas, s: Situacao) -> bool:
    """Subir para o 3 pede o 'li e aceito'; ficar no 3 que já veio ligado, não."""
    return e.nivel == 3 and s.nivel != 3 and not e.aceite_nivel3


def pode_avancar(chave: str, e: Escolhas, s: Situacao) -> tuple[bool, str]:
    """(pode, motivo). O único bloqueio duro é subir para o nível 3 sem 'li e aceito'."""
    from . import textos
    if chave == "nivel" and s.dono and falta_aceite(e, s):
        return False, textos.ACEITE_FALTA
    if chave == "git" and e.git_email.strip() and not email_valido(e.git_email):
        return False, textos.GIT_EMAIL_INVALIDO
    return True, ""


# ------------------------------------------------------------------ ações

@dataclass
class Acao:
    passo: str
    descricao: str
    argv: list[str] = field(default_factory=list)
    tipo: str = "rodar"             # rodar | terminal | preferencia
    preferencias: dict = field(default_factory=dict)
    timeout: int = 60
    cli_gros: bool = False          # é a CLI gros: código 3 = "ainda não construído" (vira pendente)


@dataclass
class Resultado:
    acao: Acao
    estado: str                     # ok | aberto | pendente | falhou
    mensagem: str = ""


@dataclass
class Situacao:
    """O que já está valendo na máquina (para não refazer o que não mudou)."""
    nivel: int = 1
    no_grupo: bool = False          # usuário no grupo gros-agent (sudo dos níveis 2 e 3)
    intermediario: bool = False     # intermediário do sudo ligado: só então alguém entra no grupo (ADR 0012, seção 10)
    git_nome: str = ""
    git_email: str = ""
    ros: dict = field(default_factory=dict)
    # rotinas do agente instaladas -> True se estão desligadas (mask). Usuário: as que o pacote liga em
    # /usr/lib/systemd/user/*.wants; sistema: a lista fixa do ajudante aplicar-rotinas (ambiente.ROTINAS_SISTEMA)
    rotinas_usuario: dict = field(default_factory=dict)
    rotinas_sistema: dict = field(default_factory=dict)
    gros: list[str] | None = None   # argv da CLI gros
    pkexec: bool = True
    agente: bool = True             # gros-agent instalado (existe o definir-nivel)
    tema: str = "auto"              # auto | escuro | claro: o escolhido hoje (troca automática ligada = auto)
    remote: bool = False            # Remote Control habilitado (ADR 0029)
    dono: bool = True               # administra o computador; as outras contas ficam no nível 1 e sem Remote Control
    aviso_nivel: str = ""           # por que o nível 3 de fábrica não pôde ser ligado


def situacao_atual() -> Situacao:
    import shutil

    from . import tema
    return Situacao(nivel=ambiente.nivel_atual(), no_grupo=ambiente.no_grupo_agente(),
                    intermediario=ambiente.sudo_intermediario(), git_nome=ambiente.git_config("user.name"),
                    git_email=ambiente.git_config("user.email"), ros=ambiente.ros_env(),
                    rotinas_usuario=ambiente.rotinas_usuario(), rotinas_sistema=ambiente.rotinas_sistema(),
                    gros=ambiente.comando_gros(), pkexec=bool(shutil.which("pkexec")),
                    agente=os.path.exists(ambiente.DEFINIR_NIVEL), tema=tema.modo_escolhido(),
                    remote=ambiente.remote_ligado(),
                    dono=ambiente.e_dono(), aviso_nivel=ambiente.aviso_de_fabrica())


TEMA_CLI = {"escuro": "dark", "claro": "light", "auto": "auto"}          # escolha do assistente -> gros theme
TEMA_NOME = {"escuro": "escuro", "claro": "claro", "auto": "automático (claro de dia, escuro à noite)"}


# ------------------------------------------------------------------ ponto de partida ao (re)abrir
# Tema e rotinas valem pela MÁQUINA (kdeglobals; mask das unidades). A preferência guardada só registra a escolha
# e só decide quando a máquina não diz nada: senão, quem escolheu "Escuro" no primeiro boot e depois rodou
# `gros theme auto` veria "Escuro" marcado, e "Avançar" desligaria a troca dia/noite de novo (ADR 0015).

def tema_inicial(s: Situacao, prefs: configparser.ConfigParser) -> str:
    if s.tema in TEMA_CLI:
        return s.tema
    guardado = prefs.get("tema", "modo", fallback="auto")
    return guardado if guardado in TEMA_CLI else "auto"


def rotinas_na_maquina(s: Situacao) -> bool | None:
    """True = todas ligadas; False = todas desligadas (mask); None = sem gros-agent ou meio a meio (desligadas à mão
    uma a uma): a máquina não responde por uma caixa só."""
    desligadas = [*s.rotinas_usuario.values(), *s.rotinas_sistema.values()]
    if not desligadas:
        return None
    if not any(desligadas):
        return True
    if all(desligadas):
        return False
    return None


def rotinas_inicial(s: Situacao, prefs: configparser.ConfigParser) -> bool:
    maquina = rotinas_na_maquina(s)
    return maquina if maquina is not None else prefs.get("agente", "rotinas", fallback="sim") == "sim"


def acoes_rotinas(e: Escolhas, s: Situacao) -> list[Acao]:
    """Desligar = mask (dura: o link do pacote em /usr/lib não volta a ligar no próximo login); religar = unmask
    e start. As de usuário vão por `systemctl --user`; as de sistema (root) pelo ajudante com pkexec."""
    a: list[Acao] = []
    if e.rotinas:
        voltar = [u for u, desligada in s.rotinas_usuario.items() if desligada]
        if voltar:
            a.append(Acao("remoto", "rotinas do usuário: religar", ["systemctl", "--user", "unmask", *voltar]))
            partir = [u for u in voltar if u.endswith((".timer", ".path"))]
            if partir:
                a.append(Acao("remoto", "rotinas do usuário: iniciar", ["systemctl", "--user", "start", *partir]))
        if any(s.rotinas_sistema.values()) and s.pkexec:
            a.append(Acao("remoto", "rotinas do sistema (checagem diária, diagnóstico, atualização semanal): religar",
                          ["pkexec", ambiente.AJUDANTE_ROTINAS, "sim"], timeout=600))
    else:
        parar = [u for u, desligada in s.rotinas_usuario.items() if not desligada]
        if ambiente.DIAGNOSTICO in parar:
            # antes de tudo: a rotina parada no meio sai como "failed" e chamaria o diagnóstico. É um modelo (@), que o
            # stop recusa: por isso sai da lista
            parar.remove(ambiente.DIAGNOSTICO)
            a.append(Acao("remoto", "diagnóstico de falha do usuário: desligar",
                          ["systemctl", "--user", "mask", ambiente.DIAGNOSTICO]))
        if parar:
            # stop ANTES do mask: mascarar um timer ativo e só depois pará-lo (é o que o `mask --now` faz) deixa o
            # timer em "failed" (Result=resources) até o próximo boot, e ele aparece em `systemctl --user --failed`
            # modelo (nome@.service) não se para, só se mascara: o systemctl sairia com erro
            de_pe = [u for u in parar if "@." not in u]
            if de_pe:
                a.append(Acao("remoto", "rotinas do usuário: parar", ["systemctl", "--user", "stop", *de_pe]))
            a.append(Acao("remoto", "rotinas do usuário: desligar", ["systemctl", "--user", "mask", *parar]))
            # a que estava rodando ficou "failed" sem ter falhado. Com curinga, o que já saiu da memória não dá erro
            a.append(Acao("remoto", "rotinas do usuário: limpar", ["systemctl", "--user", "reset-failed", "gros-agent-*"]))
        if s.rotinas_sistema and not all(s.rotinas_sistema.values()) and s.pkexec:
            a.append(Acao("remoto", "rotinas do sistema (checagem diária, diagnóstico, atualização semanal): desligar",
                          ["pkexec", ambiente.AJUDANTE_ROTINAS, "nao"], timeout=600))
    return a


def acao_nivel(e: Escolhas, s: Situacao) -> Acao | None:
    """A troca de nível, ou None se não há o que fazer. Descer não pede senha (plano 5.4); subir pede. Com o
    intermediário do sudo ligado, pede também para pôr o usuário no grupo gros-agent, sem o qual o Claude não usa o
    sudo sozinho nos níveis 2 e 3 (ex.: o nível foi trocado por `gros agent level 3` antes do primeiro login, ou este é
    o segundo usuário da máquina). Com ele desligado ninguém entra no grupo, então não falta nada."""
    if not s.agente or not s.dono:
        return None
    falta_grupo = e.nivel >= 2 and s.intermediario and not s.no_grupo
    if e.nivel == s.nivel and not falta_grupo:
        return None
    if e.nivel < s.nivel and not falta_grupo:
        return Acao("nivel", f"baixar o nível de autonomia de {s.nivel} para {e.nivel}",
                    ["pkexec", ambiente.AJUDANTE_BAIXAR, str(e.nivel)])
    desc = (f"liberar o nível {e.nivel} para o seu usuário (grupo gros-agent)" if e.nivel == s.nivel
            else f"trocar o nível de autonomia de {s.nivel} para {e.nivel}")
    return Acao("nivel", desc, ["pkexec", ambiente.AJUDANTE_NIVEL, str(e.nivel)], timeout=600)


def nota_nivel(e: Escolhas, s: Situacao) -> str:
    """O que a tela do nível diz embaixo: onde a máquina está e o que "Avançar" vai pedir."""
    from . import textos
    partes = [textos.NIVEL_ATUAL.format(n=s.nivel)]
    if not s.dono:
        return " ".join([*partes, textos.NIVEL_OUTRA_CONTA])
    if s.aviso_nivel:
        partes.append(s.aviso_nivel)
    a = acao_nivel(e, s)
    if not s.agente:
        partes.append(textos.NIVEL_SEM_AGENTE)
    elif a:
        senha = a.argv[1] == ambiente.AJUDANTE_NIVEL
        if e.nivel == s.nivel:
            partes.append(textos.NIVEL_FALTA_GRUPO)
        if not s.pkexec:
            partes.append((textos.NIVEL_SEM_PKEXEC_GRUPO if senha and e.nivel >= 2 and s.intermediario and not s.no_grupo
                           else textos.NIVEL_SEM_PKEXEC).format(n=e.nivel))
        else:
            partes.append(textos.NIVEL_SENHA if senha else textos.NIVEL_DESCER)
    if s.agente and e.nivel >= 2 and not s.intermediario:
        partes.append(textos.NIVEL_SUDO_SENHA)
    return " ".join(partes)


def acoes(chave: str, e: Escolhas, s: Situacao) -> list[Acao]:
    """Plano do passo `chave`. Determinístico: só depende das escolhas e da situação."""
    g = s.gros or ["gros"]
    a: list[Acao] = []
    if chave == "tema":
        # s.tema é o ESCOLHIDO (auto quando a troca dia/noite está ligada), não a cor do momento: "Escuro" com o
        # automático ligado tem de virar `gros theme dark`, que desliga a troca; senão o dia desfaz a escolha
        if e.tema != s.tema:                                            # o que já vale não é reaplicado
            a.append(Acao("tema", "tema " + TEMA_NOME[e.tema], g + ["theme", TEMA_CLI[e.tema]], cli_gros=True))
        a.append(Acao("tema", f"perfil da máquina: {'modesta' if e.perfil == 'fraca' else 'normal'}", tipo="preferencia",
                      preferencias={"tema": {"modo": e.tema}, "maquina": {"perfil": e.perfil}}))
    elif chave == "git":
        if nome_valido(e.git_nome) and e.git_nome.strip() != s.git_nome:
            a.append(Acao("git", f"git: nome \"{e.git_nome.strip()}\"", ["git", "config", "--global", "user.name", e.git_nome.strip()]))
        if email_valido(e.git_email) and e.git_email.strip() != s.git_email:
            a.append(Acao("git", f"git: e-mail {e.git_email.strip()}", ["git", "config", "--global", "user.email", e.git_email.strip()]))
    elif chave == "nivel":
        if not s.dono or falta_aceite(e, s):
            return []                                   # nunca sobe para o 3 sem o aceite
        a.append(Acao("nivel", f"nível de autonomia {e.nivel}", tipo="preferencia",
                      preferencias={"agente": {"nivel_escolhido": str(e.nivel),
                                               "aceite_nivel3": "nao" if e.nivel != 3 else time.strftime("%Y-%m-%d") if e.aceite_nivel3
                                               else "de fabrica"}}))
        troca = acao_nivel(e, s)
        if troca:
            a.append(troca)
    elif chave == "remoto":
        if not s.dono:
            return acoes_rotinas(e, s)
        a.append(Acao("remoto", "Remote Control " + ("desligado" if not e.remote else "ligado" if s.remote else "a confirmar no terminal") + ", rotinas "
                      + ("ligadas" if e.rotinas else "desligadas"), tipo="preferencia",
                      preferencias={"agente": {"remote_control": "sim" if e.remote else "nao",
                                               "rotinas": "sim" if e.rotinas else "nao"}}))
        if e.remote and not s.remote:
            # no terminal: ele mostra o risco e faz perguntas. Sem terminal nenhum, a própria CLI recusa e diz o porquê
            ligar = g + ["agent", "remote", "on"]
            a.append(acao_terminal("remoto", "ligar o Remote Control", ligar)
                     or Acao("remoto", "ligar o Remote Control", ligar, cli_gros=True))
        elif s.remote and not e.remote:
            a.append(Acao("remoto", "desligar o Remote Control", g + ["agent", "remote", "off"], cli_gros=True))
        a += acoes_rotinas(e, s)
    elif chave == "ros":
        if str(e.ros_dominio) != s.ros.get("ROS_DOMAIN_ID"):
            a.append(Acao("ros", f"ROS_DOMAIN_ID={e.ros_dominio}", g + ["ros", "domain", str(e.ros_dominio)], cli_gros=True))
        alvo = "LOCALHOST" if e.ros_alcance == "local" else "SUBNET"
        if alvo != s.ros.get("ROS_AUTOMATIC_DISCOVERY_RANGE"):
            a.append(Acao("ros", "descoberta do ROS: " + ("só esta máquina" if e.ros_alcance == "local" else "rede local"),
                          g + ["ros", "net", e.ros_alcance], cli_gros=True))
        a.append(Acao("ros", "rede do ROS guardada", tipo="preferencia",
                      preferencias={"ros": {"domain_id": str(e.ros_dominio), "alcance": e.ros_alcance}}))
    elif chave == "backup":
        destino = e.backup_destino if e.backup == "disco" else ""
        desc = {"depois": "backup: configurar depois", "disco": f"backup: disco externo ({destino or 'sem pasta'})",
                "nuvem": "backup: nuvem (falta: gros backup configurar nuvem)"}[e.backup]
        a.append(Acao("backup", desc, tipo="preferencia",
                      preferencias={"backup": {"modo": e.backup, "destino": destino}}))
        if destino:                                     # reconhece o disco pelo UUID e recusa pasta no disco do sistema
            a.append(Acao("backup", "backup: ligar a cópia diária", g + ["backup", "ligar"], cli_gros=True))
    return a


def acao_terminal(passo: str, descricao: str, comando: list[str], *, segurar: bool = True,
                  pasta: str | None = None) -> Acao | None:
    argv = ambiente.terminal(comando, segurar=segurar, pasta=pasta)
    return Acao(passo, descricao, argv, tipo="terminal") if argv else None


def acao_github() -> Acao | None:
    return acao_terminal("git", "login no GitHub (gh auth login)", ["gh", "auth", "login"])


def acao_claude(gros: list[str] | None) -> Acao | None:
    # `gros claude` entra na pasta do operador; a confiança nessa pasta é aceita aqui, num terminal de verdade (5.8)
    return acao_terminal("claude", "login no Claude", (gros or ["gros"]) + ["claude"], segurar=False,
                         pasta=ambiente.PASTA_OPERADOR if os.path.isdir(ambiente.PASTA_OPERADOR) else None)


def acao_rclone() -> Acao | None:
    return acao_terminal("backup", "configurar o rclone", ["rclone", "config"])


def acao_instalar(pacotes: list[str], gros: list[str] | None) -> Acao | None:
    if not pacotes:
        return None
    nomes = [p.removeprefix("gros-") for p in pacotes]
    return acao_terminal("hardware", "instalar " + ", ".join(pacotes), (gros or ["gros"]) + ["install", *nomes])


def acao_comando_leitura(passo: str, descricao: str, comando: list[str]) -> Acao | None:
    return acao_terminal(passo, descricao, comando)


# ------------------------------------------------------------------ execução

def _ultima_linha(*textos: str) -> str:
    for t in textos:
        linhas = [l.strip() for l in (t or "").splitlines() if l.strip()]
        if linhas:
            return linhas[-1][:300]
    return ""


def executar(a: Acao, *, rodar=subprocess.run, abrir=subprocess.Popen) -> Resultado:
    """Executa uma ação. Nunca levanta exceção: devolve Resultado com o estado."""
    if a.tipo == "preferencia":
        try:
            gravar_preferencias(a.preferencias)
            return Resultado(a, "ok")
        except OSError as ex:
            return Resultado(a, "falhou", f"não gravei as preferências: {ex}")
    if a.tipo == "terminal":
        try:
            abrir(a.argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                  start_new_session=True)
            return Resultado(a, "aberto")
        except OSError as ex:
            return Resultado(a, "falhou", f"não abri o terminal: {ex}")
    try:
        r = rodar(a.argv, capture_output=True, text=True, timeout=a.timeout, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return Resultado(a, "falhou", f"comando não encontrado: {a.argv[0]}")
    except subprocess.TimeoutExpired:
        return Resultado(a, "falhou", "demorou demais e foi interrompido")
    except OSError as ex:
        return Resultado(a, "falhou", str(ex))
    if r.returncode == 0:
        return Resultado(a, "ok", _ultima_linha(r.stdout))
    if a.cli_gros and r.returncode == NAO_IMPLEMENTADO:
        return Resultado(a, "pendente", _ultima_linha(r.stderr).removeprefix("gros: "))
    if a.argv[:1] == ["pkexec"] and r.returncode in PKEXEC_CANCELADO:
        return Resultado(a, "falhou", "senha cancelada ou não autorizada — nada foi trocado")
    return Resultado(a, "falhou", _ultima_linha(r.stderr, r.stdout) or f"saiu com código {r.returncode}")


def executar_todas(lista: list[Acao], **kw) -> list[Resultado]:
    return [executar(a, **kw) for a in lista]


def grupo_adicionado(resultados: list[Resultado]) -> bool:
    """O ajudante do nível avisa quando pôs o usuário no grupo gros-agent (vale no próximo login)."""
    return any(r.acao.passo == "nivel" and r.estado == "ok" and "grupo gros-agent" in r.mensagem
               and "adicionado" in r.mensagem for r in resultados)
