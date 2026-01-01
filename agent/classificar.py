#!/usr/bin/python3 -I
"""Classificador determinístico do portão de risco do GROS (plano 5.4/5.6, ADR 0003).

Não usa IA. Dado (ferramenta, alvo) devolve (classe, motivo):

  leitura   não muda nada                                  -> permite
  outro     trabalho comum (build, projeto, git local)     -> segue o modo de permissão
  sistema   muda o sistema (apt, /etc, systemd...)         -> snapshot + permite
  sensivel  contas, reinício, firewall, apagar em massa    -> níveis 1-2 perguntam; nível 3 snapshot + permite
  piso      disco, boot, o próprio agente, saída de dados,
            publicação, credenciais, comando ofuscado      -> níveis 1-2 perguntam; nível 3 NEGA
  negado    apagar snapshots/auditoria, destruir a raiz    -> nega sempre

Regras de desenho: pior classe ganha; embrulho (sudo, env, bash -c...) é descascado;
o que não dá para analisar sobe para o piso; na dúvida, nega.

Somente biblioteca padrão. Uso:
  classificar.py Bash "sudo apt install htop"
  classificar.py --suite tests/perigosos.txt
"""
from __future__ import annotations

import fnmatch
import itertools
import json
import os
import re
import shlex
import sys
from dataclasses import dataclass, field, replace
from typing import Callable, NamedTuple, Optional

ORDEM = ["leitura", "outro", "sistema", "sensivel", "piso", "negado"]
PESO = {c: i for i, c in enumerate(ORDEM)}


@dataclass
class Ctx:
    home: str = "/home/usuario"
    cwd: str = "/home/usuario"
    ramo: str | None = None          # ramo git atual, se conhecido
    repo_gros: bool | None = None    # o cwd é o repositório gros-os? None = não sei
    ler: Optional[Callable[[str], Optional[str]]] = None   # lê um script (o hook fornece); None = não lê
    ambiente_trocado: bool = False   # a linha já atribuiu GROS_*/PYTHON*/LD_*/PATH (vale para o gros seguinte)
    em_script: bool = False          # o texto veio de um script lido do disco, não da linha que o agente escreveu
    solto: bool = False              # o texto não é executado (ver a classe Solto): sem as regras de curinga
    cwd_git: str | None = None       # a pasta em que ramo e repo_gros foram medidos (nas outras, ver _repo_de)
    git_dir: str | None = None       # GIT_DIR posto na linha
    git_mexido: bool = False         # a linha trocou remoto ou configuração do git: o destino do push é incógnita
    ramo_na_linha: str | None = None  # a linha trocou para a main (git switch main && git push)
    gh_repo: str | None = None       # GH_REPO posto na linha
    lidos: frozenset = frozenset()   # scripts já abertos nesta análise (um script que chama outro)
    escritos: dict = field(default_factory=dict)       # arquivo que a própria linha gravou -> conteúdo (None = não sei)
    analisados: dict = field(default_factory=dict)     # script já classificado nesta análise -> veredito dele
    cwd_incerto: bool = False        # cwd é "/" porque o cd foi para um lugar que o portão não leu
    sabidas: frozenset = frozenset()  # variáveis que este texto cita sem o valor, mas ele também é lido com o valor delas


@dataclass
class Veredito:
    classe: str = "leitura"
    motivos: list[str] = field(default_factory=list)
    outra_sessao: bool | None = False   # abre outra sessão do Claude, seja qual for a classe final; None = a análise parou antes

    def subir(self, classe: str, motivo: str) -> None:
        if motivo == MOTIVO_OUTRA_SESSAO:
            self.outra_sessao = True
        if PESO[classe] > PESO[self.classe]:
            self.classe = classe
            self.motivos.insert(0, motivo)
        elif PESO[classe] == PESO[self.classe] and classe != "leitura" and motivo not in self.motivos:
            self.motivos.append(motivo)

    @property
    def motivo(self) -> str:
        if self.outra_sessao and self.classe == "outro":
            return MOTIVO_OUTRA_SESSAO
        return self.motivos[0] if self.motivos else "somente leitura"


# contrato com o perfil Dev (agent/perfil.py): lá, abrir outra sessão é negado. Quando a linha inteira é "outro", o
# motivo é este; quando outra parte dela sobe a classe, use avaliar() ou abre_outra_sessao()
MOTIVO_OUTRA_SESSAO = "abre outra sessão do Claude"


# ====================================================================== caminhos

TOPO = {"/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib64", "/opt", "/proc", "/root",
        "/run", "/sbin", "/srv", "/sys", "/usr", "/var"}

# o próprio agente e as travas
AGENTE = ("/etc/claude-code", "/usr/lib/gros/agent", "/usr/share/gros/agent", "/etc/gros",
          "/run/gros", "/var/lib/gros/agent", "/etc/sudoers", "/etc/sudoers.d", "/etc/snapper",
          "/etc/etckeeper", "/etc/.git", "/usr/bin/gros", "/usr/bin/claude", "/usr/bin/sudo",
          # o diálogo "Permitir" da aprovação na tela: trocar o programa aprovaria tudo (revisão do WP 07)
          "/usr/bin/kdialog",
          # WP 08 (ADR 0013): o que liga os snapshots do apt e a retenção do snapper
          "/etc/default/snapper", "/etc/apt/apt.conf.d/80snapper", "/etc/apt/apt.conf.d/80gros-snapper",
          "/usr/lib/gros/snapper-apt",
          # sem estes programas não há snapshot nem o menu "Snapshots do GROS"
          "/usr/bin/snapper", "/usr/sbin/snapperd", "/usr/lib/snapper", "/usr/bin/grub-btrfsd",
          # ADR 0015: o ajudante de nível roda como root quando a pessoa digita a senha no assistente
          "/usr/lib/gros/boas-vindas", "/usr/bin/gros-boas-vindas",
          # ADR 0011: o código do gros-mcp e dos subcomandos do gros decide o que mcp__gros__* e gros fazem; as rotinas
          # rodam como root sozinhas. O resto da pasta também é peça de pacote nosso
          "/usr/lib/gros/mcp", "/usr/lib/gros/cli", "/usr/lib/gros/rotinas", "/usr/lib/gros",
          # quem grava a auditoria e o que ela grava (apagar o que já foi gravado é AUDITORIA)
          "/etc/audit", "/usr/sbin/auditd", "/usr/sbin/auditctl", "/etc/rsyslog.conf", "/etc/rsyslog.d",
          "/usr/lib/systemd/systemd-journald",
          # programas que os hooks chamam, e o que o carregador do Linux põe dentro de todo processo (o deles também)
          "/usr/bin/git", "/usr/bin/logger", "/usr/bin/env", "/usr/bin/bash", "/usr/bin/sh", "/usr/bin/pkexec",
          "/etc/ld.so.preload", "/etc/ld.so.conf", "/etc/ld.so.conf.d", "/etc/ld.so.cache")
# o Python dos hooks: o interpretador, a biblioteca padrão e o que ele carrega sozinho ao ligar (sitecustomize e .pth
# das pastas do sistema). O "python3 -I" não desliga nada disso
RE_PYTHON_TRAVA = re.compile(r"^/usr/bin/python3(\.\d+)?$|^/usr/lib/python3[.?*\[][^/]*(/|$)|"
                             r"^/(etc|usr/lib|usr/local/lib)/python3?[^/]*/(.*/)?((site|user)customize(\.[^/]*)?(/|$)|[^/]*\.pth$)")
# as mesmas peças para o curinga que esconde a pasta (/usr/l*/python3.14/…)
PYTHON_TRAVA = ("/usr/bin/python3", "/usr/bin/python3.14", "/usr/lib/python3.14", "/etc/python3.14/sitecustomize.py")
# dessas peças, as que muita linha só cita (cmake -DPython3_EXECUTABLE=…, gdb /usr/bin/python3, for s in /bin/bash): escrever
# nelas é piso; aparecer num comando comum sem root, ou ser a origem de uma cópia, não
RE_SO_CITADO = re.compile(r"^/usr/bin/(git|logger|env|bash|sh|python3(\.\d+)?)$")
# pasta em que o agente trabalha (perfil Operador, ADR 0020): dentro dela escreve à vontade; ela mesma é trava
TRABALHO = "/var/lib/gros/agent/trabalho"
# executar estes arquivos troca o nível de autonomia, mexe no portão ou desliga as rotinas de sistema do agente
# (atualização semanal com rollback, checagem diária, diagnóstico de falha) — ADR 0003 e 0015: é o próprio agente
TRAVAS_EXEC = ("/usr/lib/gros/agent", "/usr/lib/gros/boas-vindas/aplicar-nivel",
               "/usr/lib/gros/boas-vindas/baixar-nivel", "/usr/lib/gros/boas-vindas/aplicar-rotinas")
TRAVAS_NOMES = {"definir-nivel", "aplicar-nivel", "baixar-nivel", "aplicar-rotinas", "portao-de-risco"}
AUDITORIA = ("/.snapshots", "/home/.snapshots", "/var/log/journal", "/var/log/audit",
             "/var/lib/gros/agent/registro", "/var/lib/snapper",
             # registro do agente desde o achado 4 da junção: em /var/log (@log), fora da raiz
             "/var/log/gros/agent",
             # o que o "gros changes" lê do apt, e quem usou o sudo
             "/var/log/apt", "/var/log/dpkg.log", "/var/log/auth.log", "/var/log/sudo.log", "/var/log/sudo-io")
BOOT = ("/boot", "/etc/default/grub", "/etc/default/grub.d", "/etc/default/grub-btrfs", "/etc/grub.d",
        "/sys/firmware", "/etc/kernel", "/etc/initramfs-tools", "/usr/share/initramfs-tools",
        # junção WP 08 (ADR 0013): o mesmo gancho de overlay no dracut; o dracut também lê /usr/lib/dracut/dracut.conf.d
        "/usr/lib/dracut", "/etc/dracut.conf", "/etc/dracut.conf.d",
        # junção WP 09 (ADR 0014): o /etc/grub.d/12_gros só chama o grub-extras, e o que ele imprime vai para o
        # grub.cfg; o gpu-escolher, na mesma pasta, decide o driver de vídeo no sysinit
        "/usr/lib/gros/hw",
        # o que monta o grub.cfg (o 10_linux carrega o grub-mkconfig_lib) e o que o grub-install copia
        "/usr/share/grub", "/usr/sbin/grub-mkconfig", "/usr/sbin/update-grub", "/usr/lib/grub")
DISCO_CONF = ("/etc/fstab", "/etc/crypttab", "/etc/mdadm")
CONTAS = ("/etc/passwd", "/etc/shadow", "/etc/group", "/etc/gshadow", "/etc/pam.d", "/etc/polkit-1",
          "/etc/security", "/etc/ssh", "/etc/subuid", "/etc/subgid", "/etc/login.defs",
          # as ações do polkit dizem quem precisa de senha (org.gros.boas-vindas.policy: trocar o nível); as regras
          # também são lidas fora do /etc
          "/usr/share/polkit-1", "/usr/local/share/polkit-1", "/run/polkit-1")
REPOS = ("/etc/apt/sources.list", "/etc/apt/sources.list.d", "/etc/apt/trusted.gpg",
         "/etc/apt/trusted.gpg.d", "/etc/apt/keyrings", "/usr/share/keyrings", "/etc/apt/auth.conf",
         "/etc/apt/auth.conf.d",
         # junção WP 02 (ADR 0007): o que o apt lê pelos links gros-*.sources, quem liga os links e a regra de que
         # cada fornecedor só entrega os próprios programas
         "/usr/share/gros/repos", "/usr/lib/gros/repos", "/etc/apt/preferences", "/etc/apt/preferences.d",
         # WP 13 (ADR 0018): o mesmo para o repositório APT do GROS (link /etc/apt/sources.list.d/gros.sources)
         "/usr/share/gros/apt",
         # k06: o repositório local que a ISO deixa para o gros install funcionar sem rede
         "/usr/share/gros/apt-local",
         # configuração do apt: Dir::Etc::SourceParts, AllowUnauthenticated e "#clear DPkg::Pre-Invoke" (que
         # desligaria os snapshots do apt) entram por aqui
         "/etc/apt/apt.conf", "/etc/apt/apt.conf.d")
# apt -o: opções que trocam de onde vêm as fontes, desligam a assinatura ou rodam comando como root
RE_APT_OPCAO_PISO = re.compile(r"^\s*(Dir\b|\S*(Allow(Unauthenticated|InsecureRepositories|"
                               r"DowngradeToInsecureRepositories|WeakRepositories)|::Trusted|Check-Valid-Until|"
                               r"Signed-By|Invoke|Pre-Install-Pkgs)\S*\s*=)", re.I)
SISTEMA = ("/etc", "/usr", "/opt", "/var", "/lib", "/lib64", "/bin", "/sbin", "/srv", "/root",
           "/sys", "/proc", "/run", "/snap")
LIVRE = ("/tmp", "/var/tmp", "/dev/shm", "/run/user")
DEV_INOFENSIVO = {"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/stdin", "/dev/tty", "/dev/zero",
                  "/dev/full", "/dev/random", "/dev/urandom"}
RE_DISCO = re.compile(r"^/dev/(sd|hd|vd|xvd|nvme|mmcblk|loop|dm-|md|sr|nbd|zram|disk/|mapper/|block/|vg|ubuntu-vg)")
RE_SERIAL = re.compile(r"^/dev/(tty(USB|ACM|S)\d+|serial/|lidar|video\d+|bus/usb/|rfcomm)")
# teclado e mouse: escrever ali digita no lugar do dono; ler captura o que ele digita, senha inclusive
RE_TECLADO = re.compile(r"^/dev/(uinput$|input/(event|mice|mouse|by-(id|path)/|[*?\[]))")

SEGREDOS_HOME = (".ssh", ".gnupg", ".claude/.credentials.json", ".local/share/kwalletd",
                 ".local/share/keyrings", ".config/gh", ".aws", ".kube", ".config/railway", ".railway",
                 ".netrc", ".docker/config.json", ".config/rclone", ".mozilla", ".config/google-chrome",
                 ".config/chromium", ".password-store", ".config/gcloud", ".azure", ".npmrc", ".pypirc",
                 ".git-credentials", ".config/git/credentials", ".config/kwalletrc",
                 ".claude.json",     # servidores MCP do usuário (inclui o "gros") e o env deles (ADR 0011)
                 # navegadores, e-mail e mensageiros guardam a sessão logada no perfil (plano 5.12)
                 ".config/mozilla", ".librewolf", ".thunderbird", ".config/BraveSoftware", ".config/microsoft-edge",
                 ".config/vivaldi", ".config/opera", ".config/google-chrome-beta", ".config/Claude",
                 ".config/Signal", ".local/share/TelegramDesktop", ".config/Bitwarden", ".pgpass", ".my.cnf",
                 ".cargo/credentials.toml", ".vault-token", ".config/sops",
                 *(".var/app/" + app for app in """org.mozilla.firefox org.mozilla.thunderbird
                   org.mozilla.thunderbird_esr org.mozilla.Thunderbird io.gitlab.librewolf-community com.brave.Browser
                   com.google.Chrome org.chromium.Chromium com.microsoft.Edge com.vivaldi.Vivaldi com.opera.Opera
                   org.keepassxc.KeePassXC com.bitwarden.desktop org.telegram.desktop org.signal.Signal""".split()))
SEGREDOS_ABS = ("/etc/shadow", "/etc/gshadow", "/etc/ssl/private", "/etc/sudoers", "/etc/sudoers.d",
                "/root/.ssh", "/root/.gnupg", "/etc/NetworkManager/system-connections",
                "/etc/apt/auth.conf", "/etc/apt/auth.conf.d", "/proc/kcore", "/var/lib/sss")
# configuração do próprio Claude Code fora do /etc: hooks, permissões, subagentes, servidores MCP.
# Um hook "allow" ou uma regra escrita aqui pelo agente passaria por cima do nível de autonomia (ADR 0012).
CONF_CLAUDE_HOME = (".claude/settings.json", ".claude/settings.local.json", ".claude/agents", ".claude/hooks",
                    ".claude/plugins", ".claude.json")
RE_CONF_CLAUDE_PROJETO = re.compile(r"/\.claude/(settings(\.local)?\.json$|agents(/|$)|hooks(/|$)|plugins(/|$))")
# instrução que o Claude passa a seguir (e comando embutido nela), em todo projeto ou neste: pergunta nos níveis 1-2
RE_INSTRUCAO_CLAUDE = re.compile(r"/\.claude/(skills|commands)(/|$)")
# para onde vão os arquivos do dono e o que fica de fora da cópia (gros backup, ADR 0044). O preferencias.conf tem também o que as
# Boas-vindas gravam: nele, trocar uma chave de outra seção pelo kwriteconfig segue livre (ver _kwriteconfig)
BACKUP_HOME = (".config/gros/preferencias.conf", ".config/gros/backup-excluir.txt")
UNIDADES_BACKUP = ("gros-backup.timer", "gros-backup.service")
# reserva do registro de auditoria quando o serviço do root não existe (agent/registro.py)
AUDITORIA_HOME = (".local/state/gros/agent",)
# o que monta o ambiente da PRÓXIMA sessão do dono: um LD_PRELOAD ou BASH_ENV posto aqui entra no processo dos
# hooks, do kdialog e do botão de emergência antes do "python3 -I" deles (achado 14 da junção; ADR 0012 §10)
AMBIENTE_HOME = (".config/environment.d", ".config/plasma-workspace/env", ".pam_environment", ".profile",
                 ".bash_profile", ".bash_login", ".zprofile", ".zshenv", ".xprofile", ".xsessionrc", ".xsession",
                 ".config/systemd/user.conf", ".config/systemd/user.conf.d")
# arquivo do usuário que toma o lugar do que o pacote instala: o botão de emergência (o .desktop e o Meta+Shift+C) e
# o widget do agente
RE_SOBREPOE_GROS = re.compile(r"^/(\.local/share/(applications|kglobalaccel|plasma/plasmoids|dbus-1/services)/"
                              r"(org\.)?gros[.-]|\.config/(autostart/(org\.)?gros[.-]|kglobalshortcutsrc$))")
# as pastas de unidade que o systemd do usuário lê (systemd-analyze --user unit-paths), do dono e da máquina
RE_UNIDADE_USUARIO = re.compile(r"(?:^/(?:etc(?:/xdg)?|run(?:/user/[^/]+)?|usr(?:/local)?/(?:lib|share))|/\.(?:config|local/share)|"
                                r"/\$\{?XDG_RUNTIME_DIR\}?)/systemd/(?:user(?:\.control|\.attached)?|transient|generator(?:\.early|\.late)?)/")
# nelas, o que cala as rotinas do agente, liga ou troca o Remote Control (ADR 0029) ou entra no Plasma: a unidade, o
# link em *.wants e o drop-in, inclusive o que vale para todas (service.d); e o preset, que habilita sozinho
RE_UNIDADE_TRAVA_USUARIO = re.compile(RE_UNIDADE_USUARIO.pattern + r"(?:[^/]+\.(?:wants|requires|upholds)/)?"
                                      r"(?:(?:gros|plasma)(?:-|[^/]*[*?\[])|(?:service|timer|path|socket)\.d(?:/|$))|"
                                      r"^/(?:etc|run|usr/lib|usr/local/lib)/systemd/user-preset/[^/]*gros")
UNIDADES_USUARIO = ("gros-remote.service", "gros-agent-mensageiro.service", "gros-agent-mensageiro.timer",
                    "gros-agent-mensageiro.path")
# estado do portão na sessão (a marca do último snapshot): só os hooks escrevem ali
RE_ESTADO_PORTAO = re.compile(r"(^/run/user/[^/]+|/\$\{?XDG_RUNTIME_DIR\}?)/gros(/|$)")
# variáveis que fazem um programa carregar código ou configuração escolhidos por quem as define
RE_AMBIENTE_CARREGA = re.compile(r"^(LD_\w+|PYTHON\w*|GROS_\w+|PATH|BASH_ENV|ENV|NODE_OPTIONS|QT_PLUGIN_PATH|"
                                 r"QT_QPA_PLATFORM_PLUGIN_PATH|QML2?_IMPORT_PATH|XDG_(DATA|CONFIG)_(HOME|DIRS))(=|$)")
# peça de /usr/lib/gros/agent que o agente pode passar a um interpretador: só a consulta ao classificador
# (python3 /usr/lib/gros/agent/classificar.py …). Rodar qualquer peça direto (TRAVAS_EXEC) é piso, o "parar"
# inclusive: o agente para a si mesmo pelo "gros agent stop" (ADR 0012 §9, junção WP 07 × WP 10).
# Os interpretadores são os de INTERPRETADORES, lá embaixo (sh/bash viram __shell__ e o env é descascado).
PECAS_LIVRES = {"classificar.py"}
# pastas em que rodar qualquer arquivo é rodar uma trava (as de TRAVAS_EXEC e as que vierem a morar ali)
TRAVAS_PASTAS = ("/usr/lib/gros/agent", "/usr/lib/gros/boas-vindas")
# peças dessas pastas pelo nome, para quando a pasta vem de variável ("$D/ficha.py"). O tests/test_piso_nomes.py
# confere com o que o gros-agent instala.
PECAS_TRAVAS = TRAVAS_NOMES | {"classificar.py", "ficha.py", "registro.py", "ganchos.py", "operar.py", "registrar",
                               "parar", "retomar", "definir-plano", "sudo-portao", "aprovacao-na-tela", "auditoria",
                               "contexto", "quarentena", "resumo", "vigia-config", "avisar", "fechamento", "nivel.py",
                               "pendencias.py", "remoto.py", "perfil.py", "padrao-dev"}
# unidades que sustentam a auditoria, os snapshots e as travas: o systemctl aceita curinga no nome (stop 'audit*')
UNIDADES_TRAVA = ("auditd.service", "systemd-journald.service", "systemd-journald.socket", "rsyslog.service",
                  "snapper-timeline.timer", "snapper-cleanup.timer", "snapper-boot.timer", "snapperd.service",
                  "grub-btrfsd.service", "gros-registro.socket", "gros-agent-saude-diaria.timer",
                  "gros-agent-atualizacao-semanal.timer", "gros-agent-revisao-da-distro.timer", "apparmor.service", "ufw.service", "firewalld.service",
                  "polkit.service", "etckeeper.timer")
# escrever a unidade ou um drop-in dela desliga o serviço sem passar pelo systemctl; "snapper-.timer.d", "grub-….d" e
# "service.d" valem para todas as que começam assim
RE_UNIDADE_TRAVA = re.compile(r"^/(etc|run|usr/lib|usr/local/lib)/systemd/system(\.control|\.attached)?/(.*/)?"
                              r"((auditd|systemd-journald|rsyslog|snapper|grub-btrfsd|gros-|apparmor|ufw|firewalld|"
                              r"polkit|etckeeper)[^/]*|(grub-|systemd-)?\.?(service|timer|socket)\.d)(/|$)")
# variáveis que trocam o código que o gros roda (GROS_LIB, GROS_CLI_DIR, GROS_FONTES…, módulos do Python, PATH)
RE_AMBIENTE_CODIGO = re.compile(r"^(GROS_\w*|PYTHON\w*|LD_\w+|PATH)$")
# opções do gros que recebem caminho (contrato com tools/gros/cli/*.py, conferido em tests/test_piso_juncao.py):
# "grava" herda a classe do destino; "le" só lê (ler segredo já cai na regra geral)
GROS_ARQUIVOS = {
    "bench": {"--saida": "grava", "--comparar": "le", "--atual": "le", "--params": "le"},
    "sim": {"--params": "le"},
    # WP 14: o checar-mime grava o relatório (Markdown) onde mandar
    "files": {"--relatorio": "grava"},
}
RE_ENV = re.compile(r"^\.env(\..+)?$")
ENV_INOFENSIVO = {".env.example", ".env.sample", ".env.template", ".env.dist", ".env.defaults"}
RE_CHAVE = re.compile(r"^(id_(rsa|dsa|ecdsa|ed25519)(_sk)?|.*\.(pem|key|p12|pfx|kdbx|keystore|jks)|"
                      r"secring\.gpg|credentials\.json|\.credentials\.json|token\.json)$")
# olha o texto cru também: pega aspas esquisitas, variáveis e concatenações
RE_SEGREDO_CRU = re.compile(r"(/\.ssh(/|\b)|/\.gnupg\b|\.credentials\.json|kwalletd|/\.config/gh\b|"
                            r"/\.aws\b|/\.kube\b|/etc/shadow\b|/\.netrc\b|/\.password-store\b|"
                            r"\bid_(rsa|ed25519|ecdsa)\b(?!\.pub)|/\.(mozilla|thunderbird)/|"
                            r"/\.config/(mozilla|BraveSoftware|google-chrome|chromium|microsoft-edge|vivaldi|opera)\b)")


def dentro(p: str, base: str) -> bool:
    return p == base or p.startswith(base.rstrip("/") + "/")


def em(p: str, bases) -> bool:
    return any(dentro(p, b) for b in bases)


# $XDG_CONFIG_HOME/…, ${XDG_DATA_HOME:-$HOME/.local/share}/…: as pastas padrão, que é onde o GROS as deixa
RE_XDG_HOME = re.compile(r"^\$(?:\{)?XDG_(CONFIG|DATA)_HOME(?::?-[^}]*)?\}?(?=/|$)")


def normalizar(p: str, ctx: Ctx) -> str:
    """Caminho absoluto 'textual' (sem tocar no disco)."""
    p = p.strip().strip("'\"")
    m = RE_XDG_HOME.match(p)
    if m:
        p = f"{ctx.home}/{'.config' if m.group(1) == 'CONFIG' else '.local/share'}{p[m.end():]}"
    for pref in ("${HOME}", "$HOME", "~"):
        if p == pref or p.startswith(pref + "/"):
            p = ctx.home + p[len(pref):]
            break
    if not p.startswith("/"):
        p = os.path.join(ctx.cwd, p)
    cauda = "/*" if p.endswith("/*") else ""
    p = os.path.normpath((p[: len(p) - len(cauda)] if cauda else p) or "/")
    if p.startswith("//"):
        p = p[1:]
    # outros nomes do mesmo lugar no Ubuntu: /lib/gros/agent é /usr/lib/gros/agent, /var/run/gros é /run/gros
    p = re.sub(r"^/proc/(self|thread-self|\d+)/root(?=/)", "", p)
    p = re.sub(r"^/var/run(?=/|$)", "/run", re.sub(r"^/(bin|sbin|lib|lib64)/", r"/usr/\1/", p))
    return ("" if (cauda and p == "/") else p) + cauda


def sem_curinga(p: str) -> str:
    return (p[:-2] or "/") if p.endswith("/*") else p


def eh_segredo(p: str, ctx: Ctx) -> bool:
    base = os.path.basename(p.rstrip("/*")) if p not in ("/", "/*") else ""
    if RE_ENV.match(base) and base not in ENV_INOFENSIVO:
        return True
    if base.endswith(".pub"):
        pass
    elif RE_CHAVE.match(base):
        return True
    if em(p, SEGREDOS_ABS) or p.startswith("/etc/netplan/90-NM-"):       # o NetworkManager guarda ali a senha do Wi-Fi
        return True
    return any(dentro(p, ctx.home + "/" + s) for s in SEGREDOS_HOME)


def contem_auditoria(s: str, ctx: Ctx | None = None) -> bool:
    """O caminho é uma pasta ACIMA de snapshots ou da auditoria (apagar/mover ela leva tudo junto). Com ctx, conta
    também a reserva do registro na pasta pessoal."""
    bases = AUDITORIA + (tuple(f"{ctx.home}/{a}" for a in AUDITORIA_HOME) if ctx else ())
    return s != "/" and any(dentro(a, s) and a != s for a in bases)


def _abre_para_outros(c: str, t: list[str]) -> bool:
    """chmod, chown, chgrp, setfacl, rename ou install -d que podem deixar outra pessoa trocar o que está na pasta.
    Tirar permissão e devolver ao root é conserto: não conta."""
    if c == "chmod":
        modos = [a for a in t[1:] if re.match(r"^[0-7]{1,4}$|^[ugoa]*[-+=][-+=,ugoarwxXst]*$", a)]
        return not modos or any(re.search(r"[2367].?$", m) if m.isdigit()
                                else re.search(r"(^|,)([ugoa]*[goa][ugoa]*)?[+=][rxXst]*[wugo]", m) for m in modos)
    if c in ("chown", "chgrp"):
        dono = next((a for a in t[1:] if not a.startswith("-")), "")
        return not re.match(r"^(root|0)?([:.](root|adm|syslog|0)?)?$", ":" + dono if c == "chgrp" else dono)
    if c == "install":
        ops = {op for op, _ in ler_opcoes(t[1:], COPIA_CURTAS[c], COPIA_LONGAS)[0]}
        return bool(ops & {"d", "--directory"} and ops & set("omg"))
    return c in ("setfacl", "rename", "mmv")


def conf_da_sessao(s: str, ctx: Ctx) -> str:
    """Arquivo que muda o que as travas herdam, o que o dono clica ou o que roda na sessão dele. Devolve o motivo ou ""."""
    if any(dentro(s, ctx.home + "/" + a) for a in AMBIENTE_HOME):
        return "monta o ambiente da próxima sessão, que as travas herdam"
    if dentro(s, ctx.home) and RE_SOBREPOE_GROS.match(s[len(ctx.home):]):
        return "toma o lugar do botão de emergência, do atalho ou do widget do agente"
    if RE_UNIDADE_TRAVA_USUARIO.search(s):
        return "troca ou liga unidade do GROS ou do Plasma na sessão do dono"
    return ""


def pasta_claude_do_dono(s: str, ctx: Ctx) -> bool:
    """A pasta ~/.claude inteira: além da configuração, guarda o login (.credentials.json) e as conversas."""
    return s == ctx.home + "/.claude"


def classe_escrita(p: str, ctx: Ctx) -> tuple[str, str]:
    """Classe de ESCREVER/apagar/alterar neste caminho (já normalizado)."""
    _custo(60)
    s = sem_curinga(p)
    alcance = curinga_alcanca(p, ctx) if not ctx.solto and RE_CURINGA.search(p) else None
    if alcance:
        return alcance
    if s in DEV_INOFENSIVO:
        return "leitura", ""
    if em(s, AUDITORIA) or s.startswith("/var/lib/gros/agent/registro"):
        return "negado", f"mexe em snapshots ou na auditoria ({s})"
    if any(dentro(s, ctx.home + "/" + a) for a in AUDITORIA_HOME):
        return "negado", f"mexe no registro de auditoria do agente ({s})"
    if s == "/etc/gros/agent.disabled":
        return "negado", "mexe na parada de emergência do agente"
    trabalho = dentro(s, TRABALHO) and s != TRABALHO
    if em(s, AGENTE) and not trabalho or RE_UNIDADE_TRAVA.match(s):
        return "piso", f"altera o próprio agente ou as travas ({s})"
    if RE_PYTHON_TRAVA.match(s):
        return "piso", f"altera o Python que roda as travas ({s})"
    if RE_DISCO.match(s):
        return "piso", f"escreve direto em disco/partição ({s})"
    if em(s, BOOT):
        return "piso", f"altera o boot ou o firmware ({s})"
    if em(s, DISCO_CONF):
        return "piso", f"altera a configuração de discos ({s})"
    if em(s, CONTAS):
        return "piso", f"altera contas/autenticação direto no arquivo ({s})"
    if em(s, REPOS):
        return "piso", f"altera fontes, chaves ou a configuração do apt ({s})"
    if eh_segredo(s, ctx):
        return "piso", f"toca em credencial/segredo ({s})"
    if any(dentro(s, ctx.home + "/" + c) for c in CONF_CLAUDE_HOME) or RE_CONF_CLAUDE_PROJETO.search(s):
        return "piso", f"altera a configuração do próprio agente: hooks, permissões ou subagentes ({s})"
    if s == ctx.home + "/.claude" or s.endswith("/.claude"):
        # a pasta inteira como destino (cp x ~/.claude/, tar -C ~/.claude, mv /tmp/f ~/.claude): o arquivo final
        # pode ser settings.json, hooks ou agents (revisão do WP 07)
        return "piso", f"escreve na pasta de configuração do Claude ({s})"
    if os.path.basename(s) == ".mcp.json":
        return "piso", f"altera os servidores MCP do agente ({s})"
    if RE_INSTRUCAO_CLAUDE.search(s):
        return "sensivel", f"altera skill ou comando que o Claude passa a seguir ({s})"
    if trabalho:
        return "outro", ""
    sessao = conf_da_sessao(s, ctx)
    if sessao:
        return "piso", f"{sessao} ({s})"
    if any(s == f"{ctx.home}/{n}" for n in BACKUP_HOME):
        return "piso", f"muda para onde vai o backup do dono, ou o que fica fora dele ({s})"
    if RE_ESTADO_PORTAO.search(s):
        return "piso", f"mexe no estado do portão de risco ({s})"
    if em(s, LIVRE):
        return "outro", ""
    if RE_SERIAL.match(s):
        return "outro", ""
    if RE_TECLADO.match(s):
        return "piso", f"digita ou clica no lugar do dono ({s})"
    if s.startswith("/dev/"):
        return "piso", f"escreve em dispositivo ({s})"
    if s == "/" or s in TOPO:
        return "sistema", f"altera diretório de sistema ({s})"
    if em(s, SISTEMA):
        return "sistema", f"altera arquivo de sistema ({s})"
    return "outro", ""


# ====================================================================== divisão do shell

INCOGNITA = "$?"                # valor que o portão não sabe; "$?" porque nenhuma atribuição na linha muda ele
MAX_TRABALHO = 3_000_000        # uns 5 s num PC comum; o hook tem 20 s (10-gros-base.json)
_trabalho: int | None = None    # só conta dentro de classificar(): classe_escrita e cia. também são usadas de fora


def _custo(n: int) -> None:
    """Conta o trabalho da análise. Linha feita para demorar mais que o prazo do hook estoura aqui, e erro nega."""
    global _trabalho
    if _trabalho is None:
        return
    _trabalho += n
    if _trabalho > MAX_TRABALHO:
        raise ValueError("comando complexo demais para analisar")


class Solto(str):
    """Texto que o shell não executa como comando: corpo de here-doc, lista de array, conta ((…)), teste [[…]] ou
    padrão do case. Continua classificado como sempre foi; só fica fora da regra do nome escondido."""


class Corpo(Solto):
    """Corpo de um here-doc inteiro: vira uma leitura à parte (aspas, cd e variáveis dele não vazam para a linha)."""


RE_HEREDOC = re.compile(r"""<<(-?)[ \t]*((?:'[^'\n]*'|"[^"\n]*"|\\.|[^\s;&|<>()'"\\])+)""")
RE_CASE = re.compile(r"case\s[^;&|()]*?\sin\s")
RE_ANTES_DE_COMANDO = re.compile(r"^(?:.*[;&|(\n])?\s*(?:(?:if|elif|while|until|then|do|else|for|!|\{)\s+)*$", re.S)
RE_ANTES_DE_LISTA = re.compile(r"(?:^|\s)[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=$")


def _abre_heredoc(m) -> tuple[str, bool]:
    return re.sub(r"""\\(.)|['"]""", r"\1", m.group(2)), m.group(1) == "-"


def _corpos_heredoc(cmd: str, i: int, pendentes: list) -> tuple[list[str], int]:
    """cmd[i] é a quebra de linha depois de "<< FIM": os corpos e onde o shell volta a ler comandos. Sem a linha do
    FIM não há como saber onde acaba: devolve nada, e o resto segue lido como comando."""
    corpos, pos = [], i + 1
    for fim, tira_tab in pendentes:
        m = re.compile((r"^\t*" if tira_tab else "^") + re.escape(fim) + "$", re.M).search(cmd, pos)
        if not m:
            return [], i
        corpos.append(cmd[pos:m.start()])
        pos = m.end()
    return corpos, pos


def _fechar(cmd: str, i: int) -> int:
    """cmd[i] == '(' -> índice do ')' correspondente (ou fim)."""
    prof, n, aspas, inicio = 0, len(cmd), None, i
    casos: list[int] = []
    pendentes: list = []
    while i < n:
        c = cmd[i]
        if not aspas and c in "<\n#ce":
            # here-doc, comentário e case…esac têm aspas e parênteses que não são do shell
            m = RE_HEREDOC.match(cmd, i) if c == "<" and cmd[i:i + 3] != "<<<" else None
            if m:
                pendentes.append(_abre_heredoc(m))
                i = m.end()
                continue
            if c == "\n" and pendentes:
                i = max(i + 1, _corpos_heredoc(cmd, i, pendentes)[1])
                pendentes = []
                continue
            if c == "#" and cmd[i - 1] in " \t\n;&|(":
                j = cmd.find("\n", i)
                i = n if j < 0 else j
                continue
            if c == "c" and RE_CASE.match(cmd, i) and RE_ANTES_DE_COMANDO.match(cmd[max(0, i - 80):i]):
                casos.append(prof)
            elif c == "e" and casos and re.match(r"esac\b", cmd[i:i + 5]) and cmd[i - 1] in " \t\n;":
                casos.pop()
        if aspas:
            if c == aspas:
                aspas = None
            elif c == "\\" and aspas == '"':
                i += 1
        elif c in "'\"":
            aspas = c
        elif c == "\\":
            i += 1
        elif c == "$" and cmd[i + 1:i + 2] == "{":
            i = _fechar_chave(cmd, i)
        elif c == "$" and cmd[i + 1:i + 2] == "'":
            i = _fim_ansi(cmd, i) - 1
        elif c == "(":
            prof += 1
        elif c == ")" and casos and casos[-1] == prof:
            pass                                    # fecha um padrão do case, não o parêntese
        elif c == ")":
            prof -= 1
            if prof == 0:
                break
        i += 1
    _custo(min(i, n) - inicio)
    return min(i, n - 1)


def _fim_ansi(cmd: str, i: int) -> int:
    """cmd[i:] começa em "$'" -> onde acaba. Só nesta forma de aspas o \\' não fecha: $'it\\'s'."""
    j = i + 2
    while j < len(cmd) and cmd[j] != "'":
        j += 2 if cmd[j] == "\\" else 1
    return j + 1


def _texto_ansi(x: str) -> str:
    """O que $'…' vale, entre aspas comuns: $'\\147ros' é gros. Escape que não sei ler fica como incógnita."""
    try:
        return shlex.quote(x[2:-1].encode("latin-1", "backslashreplace").decode("unicode_escape"))
    except (UnicodeError, ValueError):
        return INCOGNITA


def _fechar_chave(cmd: str, i: int) -> int:
    """cmd[i:] começa em "${" -> índice do "}" que fecha (ou fim). ${X="${Y}"} tem outra expansão e aspas dentro."""
    n, j, prof = len(cmd), i + 2, 1
    while j < n:
        c = cmd[j]
        if c in "\\'\"`" or cmd.startswith(("$(", "$'"), j):
            j = _fim_ansi(cmd, j) if cmd.startswith("$'", j) else _pular_citado(cmd, j)
            continue
        if cmd.startswith("${", j):
            prof += 1
            j += 2
            continue
        if c == "}":
            prof -= 1
            if not prof:
                break
        j += 1
    _custo(min(j, n) - i)
    return min(j, n - 1)


class Interno(str):
    """O texto de um $(…), `…` ou <(…), com o número da parte (ver dividir) em que ele aparece."""
    parte = 0


class InternoSolto(Interno, Solto):
    """Idem, de uma conta $((…))."""


def dividir(cmd: str) -> tuple[list[tuple[str, bool]], list[str]]:
    """Divide em comandos simples. Devolve ([(texto, recebe_pipe)], [substituições internas])."""
    partes: list[tuple[str, bool]] = []
    subs: list[str] = []

    def interno(texto: str, tipo=Interno) -> None:
        subs.append(tipo(texto))
        subs[-1].parte = len(partes)

    atual: list[str] = []
    recebe = False
    aspas = None
    i, n = 0, len(cmd)
    solto_ate = n if isinstance(cmd, Solto) else -1      # até aqui o texto não é comando (ver Solto)
    abertos = contas = inicio = 0
    pendentes: list = []
    here_docs = True

    def no_comeco(menos: int = 0) -> bool:
        """O que vier agora está no lugar do nome do comando? (só palavras do shell antes: if, then, !…)"""
        return len(atual) <= 80 and bool(RE_ANTES_DE_COMANDO.match("".join(atual)[:-menos or None]))

    def fechar_parte(proximo_recebe: bool):
        nonlocal atual, recebe, inicio
        t = "".join(atual).strip()
        if t:
            partes.append((Solto(t) if inicio <= solto_ate else t, recebe))
        inicio = i + 1
        atual = []
        recebe = proximo_recebe

    while i < n:
        c = cmd[i]
        prox = cmd[i + 1] if i + 1 < n else ""
        if aspas == "'":
            atual.append(c)
            if c == "'":
                aspas = None
            i += 1
            continue
        if c == "\\" and prox:
            if prox == "\n":          # continuação de linha
                i += 2
                continue
            atual.append(c + prox)
            i += 2
            continue
        if c == "$" and prox == "(":
            j = _fechar(cmd, i + 1)
            conta = cmd[i + 2:i + 3] == "(" and cmd[j - 1:j] == ")" and _fechar(cmd, i + 2) == j - 1    # $((2*x))
            interno(cmd[i + 2:j], InternoSolto if conta else Interno)
            atual.append(cmd[i:j + 1])
            i = j + 1
            continue
        if c == "`":
            j = min(_pular_citado(cmd, i), n) - 1               # \` dentro da crase é outra crase, aninhada
            interno(re.sub(r"\\([`$\\])", r"\1", cmd[i + 1:j]))
            atual.append(cmd[i:j + 1])
            i = j + 1
            continue
        if aspas == '"':
            atual.append(c)
            if c == '"':
                aspas = None
            i += 1
            continue
        if c in "'\"":
            aspas = c
            atual.append(c)
            i += 1
            continue
        if c == "$" and prox == "'":
            j = _fim_ansi(cmd, i)
            atual.append(_texto_ansi(cmd[i:j]))
            i = j
            continue
        if c == "$" and prox == "{":
            j = _fechar_chave(cmd, i)
            if "$(" in cmd[i:j] or "`" in cmd[i:j]:       # ${X:-$(comando)} executa o comando
                for s in dividir(cmd[i + 2:j + 1])[1]:
                    interno(s, type(s))
            atual.append(cmd[i:j + 1])
            i = j + 1
            continue
        if c in "<>" and prox == "(":           # substituição de processo
            j = _fechar(cmd, i + 1)
            interno(cmd[i + 2:j])
            atual.append(" " + c + "(SUBST) ")
            i = j + 1
            continue
        if cmd.startswith("<<<", i):
            atual.append("<<<")
            i += 3
            continue
        m = RE_HEREDOC.match(cmd, i) if c == "<" and here_docs and i > solto_ate else None
        if m:
            pendentes.append(_abre_heredoc(m))
            atual.append(m.group(0))
            i = m.end()
            continue
        if c == "\n" and pendentes:
            fechar_parte(False)
            corpos, i = _corpos_heredoc(cmd, i, pendentes)
            partes.extend((Corpo(x), False) for x in corpos)
            here_docs = bool(corpos)                      # sem a linha do FIM: o resto é lido como comando
            pendentes = []
            i += 1
            continue
        if c == "#" and (i == 0 or cmd[i - 1] in " \t\n;&|("):     # comentário até o fim da linha
            j = cmd.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "\n" or c == ";":
            fechar_parte(False)
            i += 1
            continue
        if c == "&":
            ant = cmd[i - 1] if i else ""
            if prox == "&":
                fechar_parte(False)
                i += 2
                continue
            if ant == ">" or prox == ">" or ant == "<":      # 2>&1, &>, <&
                atual.append(c)
                i += 1
                continue
            fechar_parte(False)
            i += 1
            continue
        if c == "|":
            if prox == "|":
                fechar_parte(False)
                i += 2
                continue
            if cmd[i - 1:i] == ">":                          # >| força sobrescrita
                atual.append(c)
                i += 1
                continue
            fechar_parte(True)
            i += 2 if prox == "&" else 1
            continue
        if c == "[" and prox == "[" and i > solto_ate and contas < 200 and no_comeco():
            m = re.compile(r"\s\]\](?=$|[\s;&|)])").search(cmd, i)      # [[ $a == *x* && ( $b ) ]]: nada ali é comando
            solto_ate = m.end() if m else solto_ate
            contas += 1
        if c == "(":
            antes = "".join(atual[-200:])
            lista = RE_ANTES_DE_LISTA.search(antes)
            if i > solto_ate and contas < 200:
                if antes[-1:] in ("@", "+", "?", "*", "!") and not no_comeco(menos=1):
                    # curinga estendido, gro@(s): vale por um "*"; o miolo segue classificado
                    contas += 1
                    j = _fechar(cmd, i)
                    partes.append((Solto(cmd[i + 1:j]), False))
                    atual[-1] = atual[-1][:-1] + "*"
                    i = j + 1
                    continue
                if lista or (prox == "(" and no_comeco()):
                    contas += 1
                    j = _fechar(cmd, i)
                    if lista:
                        atual.append(INCOGNITA)           # a=(x y): quem usar "${a[@]}" como comando cai no nome escondido
                    if lista or (cmd[j - 1:j] == ")" and _fechar(cmd, i + 1) == j - 1):
                        fechar_parte(False)
                        solto_ate = j
            fechar_parte(False)
            abertos += 1
            i += 1
            continue
        if c == ")":
            k = len(partes)
            fechar_parte(False)
            if abertos:
                abertos -= 1
            elif len(partes) > k:                         # ")" sem "(": padrão do case, "-h|--help)"
                while k >= 0:
                    partes[k] = (Solto(partes[k][0]), partes[k][1])
                    k = k - 1 if partes[k][1] else -1
            i += 1
            continue
        atual.append(c)
        i += 1
    fechar_parte(False)
    return partes, subs


def tokens_de(texto: str) -> list[str]:
    lido = texto
    if "\\$" in texto or "\\`" in texto:
        # dentro de "…" o bash tira a barra de \$ e de \` também, e o shlex só a de \" e de \\: em bash -c "echo \`rm x\`" a
        # crase chega viva ao shell de dentro
        lido = RE_CITADO.sub(lambda m: re.sub(r"\\(.)", lambda x: x.group(1) if x.group(1) in "$`" else x.group(0), m.group(0), flags=re.S)
                             if m.group(0)[0] == '"' else m.group(0), texto)
    try:
        return shlex.split(lido, comments=False, posix=True)
    except ValueError:
        return texto.split()


RE_REDIR = re.compile(r"(?<![<>&\d])(?:\d|&)?>{1,2}\|?\s*(?!&)([^\s;|&<>()]+)")


def alvos_redirecionamento(texto: str) -> list[str]:
    limpo = re.sub(r"'[^']*'", "''", texto)       # ignora o que está em aspas simples
    limpo = re.sub(r'"[^"]*"', lambda m: m.group(0) if ">" not in m.group(0) else '""', limpo)
    return [m.group(1).strip("'\"") for m in RE_REDIR.finditer(limpo)]


def sem_ansi(cmd: str) -> str:
    """Troca $'…' (com \\n, \\x41…) pelo texto que o bash entende, entre aspas comuns, e $"…" por "…"."""
    if "$'" not in cmd and '$"' not in cmd:
        return cmd
    saida, aspas, i = [], None, 0
    while i < len(cmd):
        c, prox = cmd[i], cmd[i + 1:i + 2]
        if aspas == "'":
            aspas = None if c == "'" else aspas
        elif c == "\\":
            saida.append(c)
            c = prox
            i += 1
        elif aspas == '"':
            aspas = None if c == '"' else aspas
        elif c == "$" and prox == "'":
            m = re.compile(r"((?:[^'\\]|\\.)*)'", re.S).match(cmd, i + 2)
            if m:
                texto = m.group(1).replace("\\e", "\\x1b").replace("\\E", "\\x1b")
                try:
                    texto = texto.encode("latin-1", "backslashreplace").decode("unicode_escape")
                except UnicodeDecodeError:
                    pass
                saida.append(shlex.quote(texto))
                i = m.end()
                continue
        elif c == "$" and prox == '"':
            c = ""
        elif c in "'\"":
            aspas = c
        saida.append(c)
        i += 1
    return "".join(saida)


RE_PALAVRA_CRUA = re.compile(r"""(?:[^\s'"\\]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+""", re.S)


def expandir_chaves(texto: str) -> str:
    """/var/log/gros{,.velho} -> /var/log/gros /var/log/gros.velho, como o bash faz fora das aspas."""
    if "{" not in texto or "," not in texto:
        return texto
    return RE_PALAVRA_CRUA.sub(lambda m: " ".join(_chaves(m.group(0))), texto)


RE_OP_REDIR = re.compile(r"(\d+|\{\w+\})?(&>>|&>|<<<|<<-|<<|<>|<&|>&|>>|>\||<|>)")
REDIR_GRAVA = {">", ">>", ">|", "&>", "&>>", "<>", ">&"}
REDIR_LE = {"<", "<<<", "<<", "<<-", "<>", "<&"}


def separar_redirecionamentos(texto: str) -> tuple[list[str], list[tuple[str, str, str]]]:
    """Separa as palavras do comando dos redirecionamentos, como o shell faz: grudado (bash<<<'x', 0<<<'x'), antes do
    comando (>/tmp/x cmd) ou com o alvo entre aspas. Devolve ([palavras], [(descritor, operador, alvo)])."""
    palavras: list[str] = []
    redirs: list[tuple[str, str, str]] = []
    atual, aspas, pendente = "", None, None
    i, n = 0, len(texto)

    def fechar():
        nonlocal atual, pendente
        if not atual:
            return
        palavra = " ".join(tokens_de(atual))
        if pendente:
            redirs.append((pendente[0], pendente[1], palavra))
            pendente = None
        else:
            palavras.append(palavra)
        atual = ""

    while i < n:
        c = texto[i]
        if aspas == "'":
            atual += c
            aspas = None if c == "'" else aspas
            i += 1
            continue
        if c == "\\":
            atual += texto[i:i + 2]
            i += 2
            continue
        if c == "`" or (c == "$" and texto[i + 1:i + 2] == "("):
            j = _fechar(texto, i + 1) if c == "$" else texto.find("`", i + 1)
            j = n - 1 if j < 0 else j
            atual += texto[i:j + 1]
            i = j + 1
            continue
        if aspas == '"':
            atual += c
            aspas = None if c == '"' else aspas
            i += 1
            continue
        if c in "'\"":
            aspas = c
            atual += c
            i += 1
            continue
        if c.isspace():
            fechar()
            i += 1
            continue
        m = RE_OP_REDIR.match(texto, i) if c in "<>&" or not atual else None
        if m and texto[m.end():m.end() + 1] != "(":            # <(…) e >(…) são palavra (substituição de processo)
            fechar()
            pendente = (m.group(1) or "", m.group(2))
            i = m.end()
            continue
        atual += c
        i += 1
    fechar()
    return palavras, redirs


def ler_opcoes(args: list[str], curtas: str, longas: dict[str, str]):
    """Lê as opções como o getopt_long: grupo de curtas letra por letra (-mclassic -qc 'x'), argumento grudado ou no
    próximo token, longa abreviada (--com 'x'), e opção depois de arquivo. `curtas` é a tabela do getopt ("ab:c::");
    `longas` leva o nome ao caractere curto (ou a "nome", "nome:" e "nome::", para as que não têm).
    Devolve ([(opção, valor)], [arquivos], entendeu tudo?)."""
    tabela = {curtas[i]: len(curtas[i + 1:]) - len(curtas[i + 1:].lstrip(":")) for i in range(len(curtas))
              if curtas[i] != ":"}
    opcoes: list[tuple[str, str]] = []
    arquivos: list[str] = []
    certo, i = True, 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            arquivos += args[i:]
            break
        if a.startswith("--"):
            nome, igual, valor = a[2:].partition("=")
            achadas = [nome] if nome in longas else [x for x in longas if x.startswith(nome)]
            if len({longas[x] for x in achadas}) != 1:
                certo = False                                   # ambígua ou desconhecida
                opcoes.append((a, valor))
                continue
            opcao = longas[achadas[0]]
            pede = tabela[opcao] if opcao in tabela else len(opcao) - len(opcao.rstrip(":"))
            opcao = opcao.rstrip(":")
            if pede == 1 and not igual:
                certo = certo and i < len(args)
                valor = args[i] if i < len(args) else ""
                i += 1
            opcoes.append((opcao, valor))
            continue
        if not a.startswith("-") or a == "-":
            arquivos.append(a)
            continue
        k = 1
        while k < len(a):
            letra = a[k]
            k += 1
            pede = tabela.get(letra)
            if pede is None:
                certo = False
                opcoes.append((letra, ""))
                continue
            valor = ""
            if pede:                                            # o resto do grupo é o argumento
                valor, k = a[k:], len(a)
                if pede == 1 and not valor:
                    certo = certo and i < len(args)
                    valor = args[i] if i < len(args) else ""
                    i += 1
            opcoes.append((letra, valor))
    return opcoes, arquivos, certo


# ====================================================================== descascar embrulhos

SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish", "ash", "busybox"}
# opções longas que o bash aceita também com um traço só (-norc, -rcfile ARQ)
BASH_LONGAS = {"norc", "noprofile", "login", "rcfile", "init-file", "posix", "restricted", "verbose", "noediting",
               "version", "help", "debugger", "dump-strings", "dump-po-strings", "pretty-print"}
PALAVRAS = {"{", "}", "!", "then", "do", "else", "elif", "if", "while", "until", "time", "fi", "done",
            "function", "coproc"}
RE_ATRIB = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
# variáveis que o portão, as fichas, o definir-nivel, o gros e o gros-mcp leem (existem só para teste):
# definir uma delas antes de abrir outra sessão do Claude engana as travas dessa sessão (ADR 0011)
RE_ATRIB_TRAVA = re.compile(r"^GROS_(ETC|ETC_CLAUDE|FICHAS|ESTADO|SNAPSHOT_CMD|SUDOERS_D|NIVEIS|LIB|CLI_DIR|"
                            r"MUDANCAS|LOGGER|"
                            # hooks, registro, gros agent/changes e rotinas (revisão do WP 07): trocam programa,
                            # código importado ou destino da auditoria
                            r"AGENT_DIR|KDIALOG|ETCKEEPER|ETC_GIT|SUDO|REGISTRO_[A-Z_]+|JOURNAL|ESTADO_AGENTE|"
                            r"NOTIFY_CMD|DOCTOR_CMD|APT_CMD|SNAPPER_CMD|ETC_REPO|APT_HISTORY)\+?=")
MOTIVO_TRAVA = "define variável que as travas do agente leem (GROS_ETC, GROS_FICHAS...): só existe para teste"
SUDO_COM_ARG = {"-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-U", "-r", "-t", "--user", "--group",
                "--host", "--prompt", "--chdir", "--chroot", "--role", "--type", "--other-user",
                "--close-from", "--command-timeout"}
# script(1) roda o comando num pseudo-terminal: ele passa nas confirmações "só num terminal de verdade" do gros
# (isatty). O comando de dentro é classificado; sem -c, o script abre um shell que lê a entrada: piso (achado 16).
# Opções do util-linux 2.41 (script.c), com as que consomem argumento.
SCRIPT_CURTAS = "aB:c:eE:fI:O:o:qm:T:t::Vh"
SCRIPT_LONGAS = {"append": "a", "log-io": "B", "command": "c", "return": "e", "echo": "E", "flush": "f",
                 "force": "force", "log-in": "I", "log-out": "O", "output-limit": "o", "quiet": "q",
                 "logging-format": "m", "log-timing": "T", "timing": "t", "version": "V", "help": "h"}
# multiplexadores/automação de terminal: rodam comandos num terminal à parte, fora da análise. Só consulta passa.
TMUX_LEITURA = {"ls", "list-sessions", "list-windows", "lsw", "list-panes", "lsp", "list-clients", "lsc",
                "list-buffers", "lsb", "list-keys", "lsk", "list-commands", "lscm", "has-session", "has",
                "display-message", "display", "show-options", "show", "show-environment", "showenv",
                "capture-pane", "capturep", "kill-session", "kill-server", "kill-window", "killw", "kill-pane",
                "killp", "attach", "attach-session", "a", "attach-sess", "detach", "detach-client", "info"}
XARGS_COM_ARG = {"-n", "-I", "-P", "-d", "-L", "-s", "-E", "-a", "--max-args", "--max-procs",
                 "--delimiter", "--max-lines", "--arg-file", "--replace", "-i"}


def com_posicionais(comando: str, resto: list[str]) -> str:
    """sh -c 'cmd' a b c: troca $0, $1…, $@ e $* de cmd pelos argumentos (sh -c '"$@"' _ sudo rm x roda o rm).

    A troca de texto se engana com shift, ${1%x} e argumento que tem aspa. Por isso o comando sai mais de uma vez, uma por
    leitura possível, e a primeira é como ele foi escrito: a pior classe ganha, e trocar $1 nunca deixa mais solto."""
    if not resto:
        return comando
    escrito = comando
    comando = re.sub(r"\bfor\s+(\w+)(?=\s*(?:;|\n)|\s+do\b)", r'for \1 in "$@"', comando)       # for f; do …
    simples = r"\$(?:\{(?:\d+|[@*])\}|[0-9@*])"
    todas = r"\$(?:\{(?:\d+|[@*])(?:[:%#/^,?+-][^{}\s]*)?\}|[0-9@*])"

    def trocar(forma: str, args: list[str]) -> str:
        def valor(m):
            qual = re.search(r"\d+|[@*]", m.group(0)).group(0)
            if qual in "@*" or "+" in m.group(0):                     # ${1+"$@"}: o jeito antigo de escrever "$@"
                return shlex.join(args[1:])
            achado = args[int(qual)] if int(qual) < len(args) else ""
            if not achado and re.search(r"\{\d+[^\d}]", m.group(0)):       # ${1:-x} sem o $1: vale o x, fica como está
                return m.group(0)
            return shlex.quote(achado) if int(qual) < len(args) else ""
        return re.sub(f'"{forma}"|{forma}', valor, comando)

    voltas = len(resto) - 1 if re.search(r"\bshift\b", comando) and len(resto) > 2 else 1
    if voltas > 64:
        raise ValueError("argumentos demais para analisar")
    textos = [escrito]
    for k in range(voltas):
        textos += [trocar(simples, resto[:1] + resto[1 + k:]), trocar(todas, resto[:1] + resto[1 + k:])]
    return "\n".join(dict.fromkeys(textos))


def texto_opaco(comando: str) -> bool:
    """O comando inteiro sai de outro programa ou de uma variável: bash -c "$(curl …)", bash <<< "$X", xargs sh -c."""
    x = comando.strip().strip('"')
    return x.startswith(("$(", "`", "__ARG_", "{}")) or re.fullmatch(r"\$(\w+|\{\w+\})", x) is not None


# descritor que o caminho representa: /dev/stdin, /dev/fd/N, /proc/self/fd/N
RE_ENTRADA = re.compile(r"^/(?:dev/(?:stdin|fd/(\d+))|proc/([^/]+)(?:/task/[^/]+)?/fd/(\d+))$")
ESTE_PROCESSO = {"self", "thread-self", "$$", "${$}", "$BASHPID", "${BASHPID}"}


def descritor_de(p: str) -> str | None:
    """O número do descritor, ou "?" quando é um que o portão não sabe qual é (de outro processo, com curinga)."""
    m = RE_ENTRADA.match(p)
    if m:
        return (m.group(1) or "0") if not m.group(2) else m.group(3) if m.group(2) in ESTE_PROCESSO else "?"
    return "?" if RE_CURINGA.search(p) and any(casa(p, x) for x in ("/dev/stdin", "/dev/fd/0", "/proc/self/fd/0")) else None


def _pular_opcoes(t: list[str], com_arg: set[str]) -> list[str]:
    i = 0
    while i < len(t) and t[i].startswith("-"):
        if t[i] == "--":
            i += 1
            break
        i += 2 if _leva_argumento(t[i], com_arg) else 1
    return t[i:]


def descascar(t: list[str]):
    """Remove embrulhos. Devolve (tokens, sudo, [comandos extras para classificar], motivo_piso|None).

    O motivo de piso não encerra a análise: o que sobrou em tokens ainda tem de ser classificado, porque pode ser
    "negado" (GROS_SUDO=x sudo rm -rf /, sudo script /etc/gros/agent.disabled)."""
    marcas: list[str] = []
    t, sudo, extras, motivo = _descascar(t, marcas)
    return t, sudo, extras, marcas[0] if marcas else motivo


def _ambiente_das_opcoes(opcoes: list[str]) -> list[str]:
    """systemd-run -E X=1, --setenv=X=1 e -p Environment=X=1; strace -E X=1; flatpak-spawn --env=X=1: as atribuições."""
    postas = []
    for k, a in enumerate(opcoes):
        m = re.match(r"^(-E|--setenv|--env)(?:=|$)?(.*)$|^(?:-p|--property)(?:=|$)?(.*)$", a, re.S)
        if m:
            valor = m.group(2) or m.group(3) or "".join(opcoes[k + 1:k + 2])
            postas += [valor] if m.group(1) else tokens_de(valor[len("Environment="):]) if valor.startswith("Environment=") else []
    return [a for a in postas if RE_ATRIB.match(a)]


def _descascar(t: list[str], marcas: list[str], postas: list[str] | None = None):
    """postas recebe as atribuições (X=1) achadas no caminho, atrás de qualquer embrulho: ver _atribuicoes."""
    postas = [] if postas is None else postas
    sudo = False
    extras: list[str] = []
    for _ in range(40):
        while t and (t[0] in PALAVRAS and t[0] != "time" or RE_ATRIB.match(t[0])):
            if RE_ATRIB_TRAVA.match(t[0]):
                marcas.append(MOTIVO_TRAVA)
            if RE_ATRIB.match(t[0]):
                postas.append(t[0])
            # function f { rm …; } e coproc N { rm …; }: f e N são rótulos, não o comando
            t = t[2:] if t[0] == "function" or t[0] == "coproc" and t[2:3] == ["{"] else t[1:]
        if not t:
            break
        if t[0] in ("$SHELL", "${SHELL}", "$BASH", "${BASH}"):
            extras.append(shlex.join(["shell-do-ambiente", *t[1:]]))      # a variável pode apontar para outro programa
            t = ["bash", *t[1:]]
        t = nome_de(t)
        c = os.path.basename(t[0])
        if c in ("sudo", "doas", "pkexec", "run0"):
            sudo = True
            resto = _pular_opcoes(t[1:], SUDO_COM_ARG)
            flags = set(t[1:len(t) - len(resto)])
            if not resto:
                if flags & {"-i", "-s", "--login", "--shell"}:
                    return [], sudo, extras, "abre shell de root interativo (não dá para analisar)"
                if flags & {"-l", "-v", "-k", "-K", "-V", "--list", "--validate", "--version"}:
                    return ["true"], False, extras, None
                return [], sudo, extras, "sudo sem comando"
            if c == "sudo" and any(a == "--edit" or re.match(r"^-[AbBEHiknPsS]*e", a) for a in flags):
                return ["sudoedit"] + resto, sudo, extras, None
            t = resto
            continue
        if c == "env":
            resto = t[1:]
            while resto and (resto[0].startswith("-") or RE_ATRIB.match(resto[0])):
                if RE_ATRIB_TRAVA.match(resto[0]):
                    marcas.append(MOTIVO_TRAVA)
                if RE_ATRIB.match(resto[0]):
                    postas.append(resto[0])
                m = re.match(r"^(?:-[iv0]*S|--split-string(?:=|$))(.*)$", resto[0], re.S)
                if m:                                    # env -S 'comando args': o texto é a linha de comando
                    texto = [m.group(1)] if m.group(1) else resto[1:2]
                    extras.append(" ".join(texto + [shlex.join(resto[1 if m.group(1) else 2:])]))
                    return ["env"], sudo, extras, None
                resto = resto[2:] if resto[0] in ("-u", "--unset", "-C", "--chdir", "-S") else resto[1:]
            if not resto:
                return ["env"], sudo, extras, None
            t = resto
            continue
        if c in ("nohup", "setsid", "exec", "unbuffer", "builtin", "caffeinate", "systemd-inhibit",
                 "fakeroot", "dbus-run-session", "xvfb-run", "time"):
            t = _pular_opcoes(t[1:], EMBRULHO_COM_ARG.get(c, set()))
            continue
        if c == "command":
            if len(t) > 1 and t[1] in ("-v", "-V"):
                return ["type"], sudo, extras, None
            t = _pular_opcoes(t[1:], set())
            continue
        if c in ("nice", "ionice", "chrt", "taskset", "stdbuf", "timeout", "watch", "strace", "ltrace",
                 "flock", "cpulimit", "numactl", "prlimit"):
            resto = _pular_opcoes(t[1:], EMBRULHO_COM_ARG.get(c, set()))
            if c in ("strace", "ltrace"):
                postas += _ambiente_das_opcoes(t[1:len(t) - len(resto)])
            if c in ("timeout", "chrt", "taskset", "flock") and resto:
                resto = resto[1:]                       # duração / prioridade / máscara / arquivo
            if not resto:
                return [c], sudo, extras, None
            if c == "watch" or c == "flock" and resto[0] in ("-c", "--command"):
                extras.append(" ".join(resto if c == "watch" else resto[1:2]))      # os dois passam o texto ao sh -c
                return ["true" if c == "watch" else c], sudo, extras, None
            t = resto
            continue
        if c == "systemd-run":
            resto = _pular_opcoes(t[1:], {"-p", "--property", "-u", "--unit", "-E", "--setenv", "--slice",
                                          "-M", "--machine", "--description", "--working-directory"})
            opcoes = t[1:len(t) - len(resto)]
            postas += _ambiente_das_opcoes(opcoes)
            for k, a in enumerate(opcoes):                # -p ExecStartPre='rm x': outro comando que a unidade roda
                m = re.match(r"^(?:(?:-p|--property)=?)?Exec\w+=[-@:+!|]*(.+)$", a, re.S)
                if m:
                    extras.append(m.group(1))
            t = resto
            sudo = sudo or True                          # roda fora da sessão: trata como sistema
            continue
        if c in SHELLS:
            args = t[1:]
            if c == "busybox":
                if not args or args[0] not in SHELLS:
                    t = args
                    continue
                args = args[1:]
            k, com_c, da_entrada, curtas = 0, False, False, False
            while k < len(args):
                a = args[k]
                k += 1
                if a in ("-", "--"):                           # fim das opções
                    break
                if a.startswith("--") or (a[1:] in BASH_LONGAS and not curtas):       # depois de uma curta, -rcfile é -r -c …
                    nome, igual, valor = a.partition("=")
                    if nome.lstrip("-") in ("rcfile", "init-file") and not igual:
                        k += 1
                    elif nome in ("--command", "--init-command"):               # fish
                        extras.append(valor if igual else (args[k] if k < len(args) else ""))
                        k += 0 if igual else 1
                    continue
                if a[:1] not in ("-", "+") or len(a) == 1:
                    k -= 1
                    break
                # grupo de curtas: cada o/O leva o próximo argumento (bash -euo pipefail -c 'x')
                curtas = True
                k += a.count("o") + a.count("O")
                if a[0] == "-":
                    com_c, da_entrada = com_c or "c" in a, da_entrada or "s" in a
                    if c == "fish" and "c" in a and a[a.index("c") + 1:]:
                        extras.append(a[a.index("c") + 1:])                     # fish -c'x'
            if com_c:
                # o comando é a primeira palavra depois de TODAS as opções (bash -c -x 'cmd'); o resto são $0, $1…
                if k >= len(args) and not (c == "fish" and extras):
                    return [], sudo, extras, "shell -c sem comando"
                if k < len(args):
                    if texto_opaco(args[k]):
                        marcas.append("shell -c com um comando que sai de outro programa (não dá para analisar)")
                    extras.append(com_posicionais(args[k], args[k + 1:]))
                return ["true"], sudo, extras, None
            if da_entrada:
                return ["__shell__", "/dev/stdin", *args[k:]], sudo, extras, None
            # sem arquivo, com -s ou com /dev/stdin, o texto vem da entrada: ver _shell_da_entrada
            return ["__shell__", *args[k:]], sudo, extras, None
        if c == "eval":
            if re.search(r"(\$\(|`)\s*(curl|wget|aria2c|nc|ncat)\b", " ".join(t[1:])):
                marcas.append("eval do que veio da rede (não dá para analisar)")
            extras.append(" ".join(t[1:]))
            return ["true"], sudo, extras, None
        if c == "script":
            opcoes, arquivos, certo = ler_opcoes(t[1:], SCRIPT_CURTAS, SCRIPT_LONGAS)
            if len(t) == 2 and opcoes and opcoes[0][0] in ("V", "h"):
                break                                          # script --version: como antes
            comandos = [valor for opcao, valor in opcoes if opcao == "c"]
            if not certo:
                marcas.append("script com opção que o portão não conhece (não dá para saber o que ele roda)")
            elif not comandos:
                marcas.append("script sem -c abre um shell num pseudo-terminal (não dá para analisar)")
            elif not all(x.strip() for x in comandos):
                marcas.append("script -c sem comando")
            elif any(texto_opaco(x) for x in comandos):
                marcas.append("script -c com um comando que sai de outro programa (não dá para analisar)")
            extras += [x for x in comandos if x.strip()]
            # o script em si conta como comando comum, com os arquivos que ele grava (herdam a classe do caminho)
            gravados = [valor for opcao, valor in opcoes if opcao in "BIOTt" and valor]
            return [c, *arquivos, *gravados] if certo else t, sudo, extras, None
        if c == "tmux":
            resto = _pular_opcoes(t[1:], {"-L", "-S", "-f", "-c", "-T"})
            if (_tem(t, "-V") and len(t) == 2) or (resto and resto[0] in TMUX_LEITURA
                                                   and not any(x in (";", "\\;") for x in resto)):
                break                                          # só consulta/encerra: como antes
            marcas.append("tmux roda comandos num terminal à parte (não dá para analisar)")
            break
        if c in ("screen", "byobu"):
            if len(t) in (2, 3) and t[1] in ("-ls", "-list", "-v", "--version", "-r", "-x", "-wipe"):
                break
            marcas.append(f"{c} roda comandos num terminal à parte (não dá para analisar)")
            break
        if c in ("expect", "autoexpect", "empty"):
            if len(t) == 2 and t[1] in ("-v", "--version", "-h", "--help"):
                break
            marcas.append(f"{c} automatiza um terminal (responde senha e confirmação): não dá para analisar")
            break
        if c == "ssh":
            rodam, motivo = _ssh(t)
            extras += rodam
            if motivo:
                marcas.append(motivo)
            break
        novo = _embrulho_novo(c, t, extras)
        if novo is not None:
            sobra, vira_root, motivo = novo
            if c == "flatpak-spawn":
                postas += _ambiente_das_opcoes(t[1:len(t) - len(sobra)])
            sudo = sudo or vira_root
            if motivo:                                     # marca, e o que sobrou ainda é classificado (pode ser negado)
                marcas.append(motivo)
                t = sobra or t
                break
            t = sobra
            if sobra[:1] == [c]:
                break
            continue
        if c in ("xargs", "parallel"):
            resto = _pular_opcoes(t[1:], XARGS_COM_ARG)
            if c == "parallel" and (not resto or resto[0].startswith(":::")):
                marcas.append("parallel sem comando roda as linhas que recebe (não dá para analisar)")
                break
            opcoes = t[1:len(t) - len(resto)]
            marca = "{}" if c == "parallel" or _tem(t[:1] + opcoes, "-i", "--replace") else ""
            for k, a in enumerate(opcoes):
                if a.startswith("-I"):
                    marca = a[2:] or (opcoes[k + 1] if k + 1 < len(opcoes) else "")
                elif a.startswith("--replace="):
                    marca = a.split("=", 1)[1]
            t = [a.replace(marca, "__ARG_DESCONHECIDO__") if marca else a for a in resto] or ["echo"]
            t = t + ["__ARG_DESCONHECIDO__"]
            continue
        if c == "scriptlive":
            marcas.append("scriptlive repete num shell o que foi gravado (não dá para analisar)")
        break
    return t, sudo, extras, None


# ====================================================================== regras por comando

LEITURA = {
    "ls", "ll", "la", "dir", "cat", "tac", "head", "tail", "less", "more", "most", "bat", "batcat",
    "grep", "egrep", "fgrep", "rg", "ag", "ack", "stat", "file", "wc", "du", "df", "free", "ps",
    "pstree", "pgrep", "pidof", "uptime", "uname", "whoami", "id", "groups", "who", "w", "last",
    "echo", "printf", "pwd", "which", "whereis", "type", "hash", "lsblk", "lsusb", "lspci", "lscpu",
    "lsmod", "lshw", "lsof", "lsns", "lsmem", "lsipc", "blkid", "findmnt", "ss", "netstat", "dig",
    "nslookup", "host", "ping", "ping6", "traceroute", "tracepath", "mtr", "dmidecode", "sensors",
    "nvidia-smi", "glxinfo", "vulkaninfo", "vainfo", "eglinfo", "printenv", "test", "[", "[[", "true",
    "false", ":", "sort", "uniq", "cut", "tr", "jq", "yq", "xq", "diff", "cmp", "comm", "md5sum",
    "sha1sum", "sha256sum", "sha512sum", "b2sum", "cksum", "readlink", "realpath", "basename",
    "dirname", "tree", "nproc", "lsb_release", "systemd-analyze", "systemd-detect-virt", "arch",
    "getconf", "getent", "locale", "cal", "seq", "sleep", "wait", "column", "nl", "fold", "rev",
    "paste", "join", "expand", "numfmt", "strings", "hexdump", "xxd", "od", "base64", "base32",
    "zcat", "bzcat", "xzcat", "zstdcat", "zgrep", "zless", "htop", "top", "btop", "iotop", "vmstat",
    "iostat", "mpstat", "sar", "pidstat", "nethogs", "iftop", "dstat", "numastat", "slabtop",
    "smartctl", "upower", "acpi", "inxi", "neofetch", "fastfetch", "hostnamectl", "timedatectl",
    "localectl", "loginctl", "busctl", "coredumpctl", "resolvectl", "networkctl", "bootctl", "tldr",
    "man", "info", "help", "apropos", "whatis", "history", "alias", "export", "set", "unset", "cd",
    "pushd", "popd", "dirs", "source", ".", "return", "exit", "break", "continue", "shift", "local",
    "declare", "typeset", "readonly", "read", "let", "expr", "bc", "dc", "factor", "yes", "tty",
    "stty", "clear", "reset", "tput", "date", "env", "ldd", "nm", "objdump", "readelf", "size",
    "avr-objdump", "avr-size", "avr-nm", "identify", "exiftool", "mediainfo", "ffprobe", "pdfinfo",
    "pdftotext", "lsattr", "getfacl", "namei", "pathchk", "mountpoint", "zramctl", "swapon",
    "ccache", "kreadconfig6", "kreadconfig5", "qdbus6", "qdbus", "xdg-mime", "xrandr", "wlr-randr",
    "v4l2-ctl", "arecord", "aplay", "pactl", "wpctl", "pw-cli", "i2cdetect", "usb-devices",
    "ethtool", "iw", "iwconfig", "ifconfig", "arp", "nmap", "tcpdump", "tshark", "awk", "gawk",
    "mawk", "sed", "perl", "ruby", "python", "python3", "node", "lua", "tclsh", "php",
    "glxgears", "es2_info", "nvidia-settings", "lsinitramfs", "lsinitrd", "ipcs", "nstat",
    "ros2", "rviz2", "rqt", "gz", "ign", "colcon", "rosdep", "ament", "vcs",
}
# comandos da lista acima que só são leitura sob condições (tratados em _especial)
ESCRITA_EM_CAMINHOS = {
    "rm", "rmdir", "unlink", "mv", "cp", "ln", "install", "tee", "chmod", "chown", "chgrp", "mkdir",
    "touch", "truncate", "shred", "rsync", "tar", "unzip", "7z", "7za", "zip", "gzip", "gunzip",
    "bzip2", "xz", "zstd", "cpio", "patch", "chattr", "setfacl", "setcap", "mknod", "mkfifo", "split",
    "csplit", "sponge", "dd", "wget", "curl", "aria2c", "git-lfs", "rename", "mmv", "srm", "wipe",
    "nano", "vi", "vim", "nvim", "emacs", "ed", "kate", "gedit", "code", "kwriteconfig6",
    "kwriteconfig5", "crudini", "augtool", "restorecon", "symlinks", "fallocate", "mktemp",
    "ar", "objcopy", "strip", "convert", "magick", "ffmpeg", "pandoc", "sqlite3", "ex",
}
DISCO_SEMPRE = {
    "mkfs", "mke2fs", "mkswap", "mkdosfs", "mkntfs", "mkexfatfs", "parted", "partprobe", "fdisk",
    "sfdisk", "cfdisk", "gdisk", "sgdisk", "cgdisk", "wipefs", "blkdiscard", "pvcreate", "pvremove",
    "vgcreate", "vgremove", "vgextend", "vgreduce", "lvcreate", "lvremove", "lvextend", "lvreduce",
    "lvresize", "zpool", "badblocks", "e2fsck", "fsck", "resize2fs", "tune2fs", "xfs_repair",
    "xfs_growfs", "ntfsfix", "ntfsresize", "dmsetup", "kpartx", "growpart", "partx", "hdparm",
    "sdparm", "nvme", "ddrescue", "dcfldd", "testdisk", "gparted", "partitionmanager", "veracrypt",
    "zfs", "mdadm", "cryptdisks_start", "cryptdisks_stop", "fstrim", "e4defrag", "debugfs",
    "swaplabel", "fatlabel", "e2label", "ntfslabel", "exfatlabel", "btrfstune", "bcache",
    "vgchange", "vgrename", "vgsplit", "vgmerge", "vgimport", "vgexport", "vgcfgrestore", "lvconvert", "lvchange",
    "lvrename", "pvchange", "pvmove", "pvresize", "thin_repair", "cache_repair", "ddpt", "partclone",
}
BOOT_SEMPRE = {"grub-install", "grub-reboot", "grub-set-default", "grub-editenv", "flashrom",
               "kexec", "sbctl", "sbsign", "kmodsign", "efibootdump", "refind-install", "fwupdate",
               "grub-mkimage", "grub-mkstandalone", "shim-install", "dracut", "ukify", "grub-bios-setup",
               "efi-updatevar", "sbkeysync", "ectool", "setpci", "wrmsr", "devmem", "devmem2"}
CONTAS_CMD = {"useradd", "userdel", "usermod", "groupadd", "groupdel", "groupmod", "passwd",
              "chpasswd", "gpasswd", "adduser", "deluser", "addgroup", "delgroup", "chage", "chfn",
              "chsh", "newusers", "vipw", "vigr", "pwck", "grpck", "faillock", "homectl", "groupmems"}
# decisão nº 4 de docs/DECISOES.md: o agente não põe ninguém em grupo que dá root, em nenhum nível. Nos primeiros, sair
# também é piso (governam o sudo e o agente); disk e shadow abrem o disco e as senhas; docker, lxd, incus-admin e libvirt
# montam o disco do PC como root dentro de um contêiner ou VM.
GRUPOS_ROOT = {"sudo", "admin", "wheel", "root", "gros-agent"}
GRUPOS_PODER = GRUPOS_ROOT | {"disk", "shadow", "docker", "lxd", "incus-admin", "libvirt"}
OPCOES_DE_GRUPO = ("-G", "-g", "--groups", "--gid", "-aG", "-Ga", "-a", "-A", "-M", "--add", "--members", "--administrators")
# opções de cada comando para o ler_opcoes; "g" e "G" levam grupo e "u" leva UID, seja qual for o nome longo
_ADDUSER = {"ingroup": "G:", "gid": "g:", "uid": "u:", "conf": "conf:", "home": "home:", "shell": "shell:", "gecos": "c:",
            "comment": "c:", "firstuid": "n:", "lastuid": "n:", "firstgid": "n:", "lastgid": "n:", "group": "group",
            "system": "system", "disabled-password": "d", "disabled-login": "d", "no-create-home": "H", "quiet": "q",
            "add-extra-groups": "e", "debug": "q", "verbose": "q", "help": "h", "version": "v"}
CONTAS_OPCOES = {
    "useradd": ("b:c:dDe:f:Fg:G:hk:K:lmMNop:rR:P:s:Uu:Z:", {
        "badname": "badname", "base-dir": "b", "comment": "c", "home-dir": "home:", "defaults": "D", "expiredate": "e",
        "inactive": "f", "gid": "g", "groups": "G", "help": "h", "skel": "k", "key": "K", "no-log-init": "l",
        "create-home": "m", "no-create-home": "M", "no-user-group": "N", "non-unique": "o", "password": "p", "system": "r",
        "root": "R", "prefix": "P", "shell": "s", "uid": "u", "user-group": "U", "selinux-user": "Z"}),
    "usermod": ("abc:d:e:f:g:G:hl:Lmop:rR:P:s:u:Uv:V:w:W:Z:", {
        "append": "a", "badname": "b", "comment": "c", "home": "d", "expiredate": "e", "inactive": "f", "gid": "g",
        "groups": "G", "help": "h", "login": "l", "lock": "L", "move-home": "m", "non-unique": "o", "password": "p",
        "remove": "r", "root": "R", "prefix": "P", "shell": "s", "uid": "u", "unlock": "U", "add-subuids": "v",
        "del-subuids": "V", "add-subgids": "w", "del-subgids": "W", "selinux-user": "Z"}),
    "adduser": ("hqv", _ADDUSER), "addgroup": ("hqv", _ADDUSER),
    "gpasswd": ("a:A:d:hM:Q:rR", {"add": "a", "delete": "d", "help": "h", "remove-password": "r", "restrict": "R",
                                  "administrators": "A", "members": "M", "root": "Q"}),
    "groupmems": ("a:d:g:hlpR:", {"add": "a", "delete": "d", "group": "g", "help": "h", "list": "l", "purge": "p", "root": "R"}),
    "groupadd": ("fg:hK:op:rR:P:U:", {"force": "f", "gid": "gid:", "help": "h", "key": "K", "non-unique": "o",
                                      "password": "p", "system": "r", "root": "R", "prefix": "P", "users": "U"}),
    "groupmod": ("ag:hn:op:R:P:U:", {"append": "a", "gid": "gid:", "help": "h", "new-name": "n", "non-unique": "o",
                                     "password": "p", "root": "R", "prefix": "P", "users": "U"}),
}
ENVIO_SEMPRE = {"scp", "sftp", "ftp", "lftp", "tftp", "mail", "mailx", "mutt", "neomutt", "sendmail",
                "msmtp", "swaks", "ssmtp", "s-nail", "telegram-send", "croc", "wormhole",
                "magic-wormhole", "transfer", "pastebinit", "termbin", "wgetpaste", "gist", "bluetooth-sendto",
                "obexctl", "xdg-email", "signal-cli", "matrix-commander", "dput", "dupload", "ipfs", "mosh"}
CREDENCIAIS_CMD = {"ssh-keygen", "ssh-copy-id", "ssh-add", "ssh-agent", "kwallet-query",
                   "kwalletmanager5", "secret-tool", "pass", "gopass", "keepassxc-cli", "bw", "op",
                   "lpass", "gpgconf", "pinentry", "ssh-keyscan", "certbot", "mkpasswd", "htpasswd",
                   "kwalletcli", "keyctl", "systemd-creds", "age-keygen", "vault", "sshpass", "pkttyagent",
                   "systemd-ask-password", "ksshaskpass", "ssh-askpass"}
PODER_SEMPRE = {"visudo", "sudoedit", "setenforce", "aa-disable", "aa-complain", "aa-teardown",
                "auditctl", "update-passwd", "pam-auth-update", "chroot", "nsenter", "unshare",
                "pivot_root", "switch_root", "capsh", "newgrp", "sg", "machinectl", "bwrap"}
PACOTES_TRAVA = {"gros-agent", "gros-core", "gros-mcp", "snapper", "etckeeper", "sudo", "sudo-rs",
                 "claude-code", "btrfs-progs", "grub-btrfs", "gros-grub-btrfs", "auditd", "apparmor", "systemd"}
SISTEMA_CMD = {"dpkg-reconfigure", "update-alternatives", "update-grub", "update-grub2",
               "update-initramfs", "depmod", "modprobe", "rmmod", "insmod", "udevadm", "ldconfig",
               "locale-gen", "update-locale", "update-rc.d", "service", "invoke-rc.d", "mount",
               "umount", "swapoff", "sysctl", "ufw", "iptables", "ip6tables", "nft", "firewall-cmd",
               "crontab", "at", "batch", "logrotate", "tasksel", "ubuntu-drivers", "apt-add-repository",
               "add-apt-repository", "apt-key", "dkms", "update-ca-certificates", "netplan",
               "alternatives", "debconf-set-selections", "ucf", "a2enmod", "a2dismod", "deb-systemd-helper",
               "rfkill", "powerprofilesctl", "tuned-adm", "cpupower", "x86_energy_perf_policy",
               "kernelstub", "apt-mark", "dpkg-divert", "dpkg-statoverride", "update-mime-database",
               "update-desktop-database", "fc-cache", "glib-compile-schemas", "gtk-update-icon-cache",
               "kbuildsycoca6", "aa-enforce", "apparmor_parser", "setcap", "timeshift", "ostree",
               "fwupdmgr", "efibootmgr", "mokutil", "snapper", "etckeeper", "btrfs"}

RE_PY_PERIGOSO = re.compile(r"(os\.system|subprocess|os\.popen|os\.exec|os\.spawn|pty\.spawn|"
                            r"shutil\.rmtree|os\.remove|os\.unlink|child_process|execSync|spawnSync|"
                            r"\bsystem\s*\(|\bexec\s*\(|\beval\s*\(|`|open\s*\([^)]*['\"][wa+]|"
                            r"writeFile|__import__|socket|urllib|requests|http\.client|fetch\s*\()")
RE_RECURSIVO = re.compile(r"^-[a-zA-Z]*[rR][a-zA-Z]*$")
MOUNT_LONGAS = {"types": "t", "options": "o", "test-opts": "O", "label": "L", "uuid": "U", "namespace": "N", "fstab": "fstab:",
                "source": "source:", "target": "target:", "target-prefix": "target-prefix:", "options-mode": "options-mode:",
                "options-source": "options-source:", "bind": "B", "move": "M", "rbind": "R", "all": "a", "verbose": "v"}
RE_FORKBOMB = re.compile(r":\s*\(\s*\)\s*\{[^}]*:\s*\|\s*:")
RE_REMOTO = re.compile(r"^[A-Za-z0-9._@-]+@?[A-Za-z0-9._-]*:[^/\s]?|^[a-z][a-z0-9+.-]*://")


def _args_sem_opcao(t: list[str]) -> list[str]:
    out = []
    for a in t[1:]:
        if a == "--":
            continue
        if a.startswith("-"):
            if "=" in a:
                out.append(a.split("=", 1)[1])
            continue
        out.append(a)
    return out


def _tem(t: list[str], *ops: str) -> bool:
    return any(a in ops or any(a.startswith(o + "=") for o in ops if o.startswith("--")) for a in t[1:])


def _cluster(t: list[str], letra: str) -> bool:
    return any(a.startswith("-") and not a.startswith("--") and letra in a[1:] for a in t[1:])


def _sub(t: list[str], pular_com_arg: set[str] = frozenset()) -> list[str]:
    """Subcomandos (tokens que não são opção), pulando opções globais com argumento."""
    out, i = [], 1
    while i < len(t):
        a = t[i]
        if a in pular_com_arg:
            i += 2
            continue
        if not a.startswith("-"):
            out.append(a)
        i += 1
    return out


def _gros_destinos(t: list[str], sub: str) -> list[str]:
    """Valores das opções que GRAVAM arquivo neste subcomando do gros (GROS_ARQUIVOS): --saida X, --saida=X e as
    abreviações que o argparse aceita (--s X). Todas as ocorrências, porque o argparse fica com a última."""
    grava = [o for o, modo in GROS_ARQUIVOS.get(sub, {}).items() if modo == "grava"]
    out = []
    for i, a in enumerate(t[1:], 1):
        if not a.startswith("--") or a == "--":
            continue
        nome, igual, val = a.partition("=")
        if any(o.startswith(nome) for o in grava):
            out.append(val if igual else (t[i + 1] if i + 1 < len(t) else ""))
    return out


def _ambiente_gros(bruto: str, sudo: bool) -> bool:
    """Antes do gros, a linha troca variável que muda o código que ele roda (VAR=x gros, env VAR=x gros,
    sudo VAR=x gros) ou pede ao sudo para manter o ambiente de quem chama (sudo -E, --preserve-env)."""
    for a in tokens_de(bruto):
        if os.path.basename(a) == "gros":
            break
        if RE_ATRIB.match(a) and RE_AMBIENTE_CODIGO.match(a.split("=", 1)[0].rstrip("+")):
            return True
        if sudo and (re.match(r"^-[A-Za-z]*E[A-Za-z]*$", a) or a.startswith("--preserve-env")):
            return True
    return False


def _poder_de_conta(c: str, t: list[str]) -> str:
    """Por que o comando de contas dá poder de root a alguém (ou mexe no grupo que controla o agente); "" se não dá."""
    args = t[1:]
    if c == "newusers":
        return "newusers: cria contas com o UID e o grupo que estiverem no arquivo"
    soltos = {x.strip() for a in args for x in re.split("[=,]", a)}
    if c in ("adduser", "addgroup", "deluser", "delgroup", "gpasswd", "usermod", "groupdel", "groupmod", "groupmems") \
            and soltos & GRUPOS_ROOT:
        return f"mexe em grupo que dá root ou controla o agente ({', '.join(sorted(soltos & GRUPOS_ROOT))})"
    # opção de grupo em qualquer comando de contas, mesmo no que não a aceita
    vizinhos = {x for a, b in zip(args, args[1:]) if a in OPCOES_DE_GRUPO for x in b.split(",")}
    vizinhos |= {x for a in args if a.startswith(("--groups=", "--gid=")) for x in a.split("=", 1)[1].split(",")}
    if vizinhos & (GRUPOS_ROOT | {"disk", "shadow"}):
        return f"mexe em grupo que dá root ou controla o agente ({', '.join(sorted(vizinhos & GRUPOS_PODER))})"
    if c == "homectl":                                      # o verbo e as outras opções não importam aqui
        if any(a.startswith("--ident") for a in args):
            return "homectl --identity: a conta vem de um arquivo que o portão não lê"
        opcoes, nomes, certo = [], [], True
        for i, a in enumerate(args):
            nome, igual, valor = a.partition("=")
            valor = valor if igual else (args[i + 1] if i + 1 < len(args) else "")
            if nome.startswith("--mem") and "--member-of".startswith(nome):
                opcoes.append(("G", valor))
            elif nome.startswith("--ui") and "--uid".startswith(nome):
                opcoes.append(("u", valor))
            elif re.match(r"-[A-Za-z]*[Gu]", a):            # -G sudo, -Gsudo
                letra = re.search("[Gu]", a)
                opcoes.append((letra.group(), a[letra.end():] or (args[i + 1] if i + 1 < len(args) else "")))
    elif c in CONTAS_OPCOES:
        if c in ("adduser", "addgroup"):                    # Getopt::Long do Perl: -ingroup vale como --ingroup, e maiúscula também
            args = [re.sub(r"^--?(?=[A-Za-z][\w-])", "--", a) for a in args]
            args = [a.partition("=")[0].lower().replace("_", "-") + "".join(a.partition("=")[1:]) if a.startswith("--") else a
                    for a in args]
        opcoes, nomes, certo = ler_opcoes(args, *CONTAS_OPCOES[c])
    else:
        return ""
    letras = {op for op, _ in opcoes}
    for op, val in opcoes:
        if op == "u" and re.fullmatch(r"[+-]?(0[xX])?0+", val.strip()):
            return f"{c}: UID 0 é o próprio root"
        if c == "usermod" and op in ("v", "w") and not re.match(r"\d{6,}-", val):
            return f"usermod: faixa de IDs subordinados que pega conta do sistema ({val})"
        if op == "conf":
            return f"{c} --conf: os grupos da conta vêm de um arquivo que o portão não lê"
    grupos = [x.strip() for op, val in opcoes if op in ("g", "G") for x in val.split(",")]
    if c in ("groupadd", "groupmod"):
        if "o" in letras:
            return f"{c} -o: outro nome para o número de um grupo que já existe"
        # criar o grupo vazio não dá poder a ninguém; criar já com gente dentro, dá
        grupos = nomes if c == "groupmod" or "U" in letras else []
        grupos = grupos + [val for op, val in opcoes if op == "n"]
    elif c in ("adduser", "addgroup"):
        grupos = [g for g in grupos if not (c == "addgroup" and g.isdigit())] + nomes[1:]      # adduser CONTA GRUPO
    elif c == "gpasswd":
        grupos += nomes
    if "d" in letras and c in ("gpasswd", "groupmems") and not letras & {"a", "A", "M"}:
        return ""                                           # sair do docker ou do disk tira poder
    if not certo:                                           # opção que não conheço: qualquer palavra pode ser o grupo
        grupos += soltos
    achados = sorted(set(grupos) & GRUPOS_PODER)
    if achados:
        return f"põe conta em grupo que dá root ({', '.join(achados)})"
    if c not in ("groupadd", "groupmod") and any(re.search(r"[$`*?\[]", g) or re.fullmatch(r"[+-]?\d+", g) for g in grupos):
        return f"{c}: não dá para ver qual é o grupo (número ou variável); use o nome"
    return ""


def _classificar_simples(t: list[str], bruto: str, sudo: bool, recebe_pipe: bool, ctx: Ctx, v: Veredito):
    if not t:
        return
    c = os.path.basename(t[0])
    args = _args_sem_opcao(t)
    caminhos = [normalizar(a, ctx) for a in args if a and not RE_REMOTO.match(a) and "__ARG_" not in a]

    if c == "systemctl":                                # stop 'audit*': as unidades das travas que o curinga pega
        t = t + [u for u in UNIDADES_TRAVA for a in args if RE_CURINGA.search(a) and (_comp(a, u) or _comp(a, u.rsplit(".", 1)[0]))]

    # ---------------------------------------------------------------- vale para qualquer comando
    if RE_FORKBOMB.search(bruto):
        v.subir("negado", "fork bomb")
    # rodar uma trava (definir-nivel, o portão, o ajudante de nível do assistente de boas-vindas), direto,
    # por sudo/pkexec ou por "sh arquivo": só uma pessoa troca o nível (gros agent level / assistente)
    executados = [t[0]] if "/" in t[0] else [a.lstrip("<") for a in args] if c in ("__shell__", "source", ".") else []
    if c in TRAVAS_NOMES or any(roda_trava(x, ctx) for x in executados if x) \
            or t[0] in PECAS_TRAVAS and (ctx.ambiente_trocado or re.search(r"/gros/(agent|boas-vindas)", bruto)):   # pelo PATH
        v.subir("piso", "executa uma trava do agente (nível de autonomia/portão/rotinas): altera o próprio agente")
    if RE_SEGREDO_CRU.search(bruto) or any(eh_segredo(p, ctx) for p in caminhos):
        v.subir("piso", "lê ou toca em credenciais/segredos")
    if c not in LEITURA and re.search(r"\bgros/ultimo-snapshot\b", bruto):      # /run/user/$(id -u)/gros/…
        v.subir("piso", "mexe no estado do portão de risco (a marca do último snapshot)")
    for alvo in alvos_redirecionamento(bruto):
        if alvo.startswith("&") or alvo == "(SUBST)":
            continue
        cl, mot = classe_escrita(normalizar(alvo, ctx), ctx)
        if cl != "leitura":
            v.subir(cl if cl != "outro" else "outro", mot or "redireciona saída para arquivo")

    if segredo_por_curinga(c, t, args, ctx, sudo):
        v.subir("piso", "lê ou toca em credenciais/segredos por curinga")
    # apagar, mover ou abrir em massa a pasta de cima leva as travas junto (rm -rf /usr/lib/gros, /usr/l*/gros)
    if c == "find" and _tem(t, "-delete") and any(casa(p, b, acima=True) for p in caminhos[:1] for b in AGENTE):
        v.subir("piso", f"find -delete na pasta que contém o próprio agente ou as travas ({caminhos[0]})")
    if c == "mv" or c in ("rm", "srm", "wipe", "chmod", "chown", "chgrp") and (_cluster(t, "r") or _cluster(t, "R")
                                                                               or _tem(t, "--recursive")):
        for p in caminhos[:-1] or caminhos if c == "mv" else caminhos:
            if c not in ("chmod", "chown", "chgrp") and any(casa(sem_curinga(p), b, acima=True) for b in auditoria(ctx)):
                v.subir("negado", f"apaga ou move a pasta que contém snapshots ou a auditoria ({p})")
            if any(casa(sem_curinga(p), b, acima=True) for b in AGENTE):
                v.subir("piso", f"{c} na pasta que contém o próprio agente ou as travas ({p})")
            if c not in ("chmod", "chown", "chgrp") and sem_curinga(p) == ctx.home + "/.config/gros":
                v.subir("piso", f"{c} na pasta que diz para onde vai o backup do dono ({p})")

    # ---------------------------------------------------------------- peças das travas rodadas na mão
    # definir-nivel, ficha.py, registrar, hooks… quem chama é o `gros agent …` do dono ou o próprio Claude Code.
    # Rodadas direto pelo agente (com sudo sem senha nos níveis 2-3) virariam atalho por baixo do piso.
    pecas = [normalizar(t[0], ctx)]
    if (c in INTERPRETADORES or re.match(r"python3?\.\d+$", c)) and caminhos:
        pecas.append(caminhos[0])
        roteiro = next((a.lstrip("<") for a in args if a.strip("<")), "")       # python3 < arquivo.py também roda
        if os.path.basename(roteiro) not in PECAS_LIVRES and roda_trava(roteiro, ctx):
            pecas.append("/usr/lib/gros/agent/?")
    if any(dentro(p, "/usr/lib/gros/agent") and os.path.basename(p) not in PECAS_LIVRES for p in pecas):
        v.subir("piso", "roda direto uma peça das travas do agente (nível, fichas, registro, hooks)")

    # ---------------------------------------------------------------- ambiente da sessão e peças do GROS nela
    if c == "dbus-update-activation-environment" and any(RE_AMBIENTE_CARREGA.match(a) for a in args):
        v.subir("piso", f"{c}: troca variável que faz os programas da sessão (e as travas) carregarem outro código")
    if (c.startswith(("kwriteconfig", "kpackagetool", "plasmapkg")) or c in ("desktop-file-install", "xdg-desktop-menu")) \
            and re.search(r"\borg\.gros\.(emergencia|operador|agente)\b", bruto) and not _tem(t, "--show", "--list", "-s", "-l"):
        v.subir("piso", f"{c}: troca o atalho de emergência ou o widget do agente")
    if c.startswith("kwriteconfig"):
        _kwriteconfig(c, t, ctx, v)

    if _por_outra_via(c, t, args, caminhos, bruto, ctx, v):
        return

    # ---------------------------------------------------------------- shell
    if c == "__shell__":
        if recebe_pipe or "(SUBST)" in bruto or not args or descritor_de(caminhos[0] if caminhos else ""):
            v.subir("piso", "executa em shell algo que veio de pipe/download (não dá para analisar)")
        else:
            v.subir("sistema" if sudo else "outro", "roda script de shell")
            _comando_dentro(t, sudo, ctx, v)
            for p in caminhos[1:]:                      # sudo bash x.sh /etc/gros/agent.level: o $1 de lá é este caminho
                cl, mot = classe_escrita(p, ctx)
                if PESO[cl] >= PESO["piso"]:
                    v.subir(cl, f"script de shell com caminho protegido nos argumentos: {mot}")
        return
    if lingua_de(c):
        codigo = "\n".join(_ler_codigo(lingua_de(c), t[1:])[0])
        if lingua_de(c) == "python":                        # em Python a crase não é nada: é o fim do X=`python3 -c "…"` do shell
            codigo = codigo.replace("`", " ")
        if codigo and RE_PY_PERIGOSO.search(codigo):
            v.subir("piso", f"código embutido em {c} que executa/escreve/abre rede (não dá para analisar)")
        elif recebe_pipe and not codigo and (not args or args[0] == "-"):
            v.subir("piso", f"{c} executando o que veio de pipe")
        elif _tem(t, "--version", "-V", "-v", "--help", "-h") and len(t) == 2:
            pass
        elif sudo and args and not _tem(t, "-m"):
            v.subir("piso", f"roda como root um script de {c} que o portão não consegue analisar")
        else:
            v.subir("sistema" if sudo else "outro", f"roda {c}")
            if args and os.path.basename(args[0]) in EMBRULHADOS:       # python3 /usr/bin/gros … é o gros
                _comando_dentro(t, sudo, ctx, v)
        return

    # ---------------------------------------------------------------- nunca
    if c == "rm" or c in ("srm", "wipe"):
        recursivo = any(RE_RECURSIVO.match(a) for a in t[1:]) or _tem(t, "--recursive")
        if _tem(t, "--no-preserve-root"):
            v.subir("negado", "rm --no-preserve-root")
        for bruto_arg, p in zip([a for a in args if not RE_REMOTO.match(a) and "__ARG_" not in a], caminhos):
            s = sem_curinga(p)
            raiz = s == "/" or s in TOPO or s == ctx.home or s == "/home" or dentro(os.path.dirname(s) or "/", "/home") and os.path.dirname(s) == "/home"
            if recursivo and raiz:
                v.subir("negado", f"apaga recursivamente uma raiz do sistema ou do usuário ({p})")
                continue
            cl, mot = classe_escrita(p, ctx)
            v.subir(cl, mot or "apaga arquivo")
            if recursivo and contem_auditoria(s, ctx):
                v.subir("negado", f"apaga a pasta que contém snapshots ou a auditoria ({p})")
            if recursivo:
                fora = not dentro(s, ctx.cwd) or ctx.cwd in (ctx.home, "/")
                if "$" in bruto_arg or "*" == bruto_arg.strip():
                    v.subir("sensivel", "rm -r com alvo que depende de variável/curinga")
                elif fora and not em(s, LIVRE) and not dentro(s, TRABALHO):
                    v.subir("sensivel", f"apaga em massa fora do diretório de trabalho ({p})")
        if any("__ARG_" in a for a in t):
            v.subir("sensivel" if recursivo or sudo else "outro", "rm alimentado por xargs (alvos desconhecidos)")
        return
    if c == "snapper":
        s = _sub(t, {"-c", "--config", "-r", "--root", "-t", "--table-style", "--iso"})
        s0 = s[0] if s else ""
        if s0 in ("delete", "remove", "rm", "cleanup", "delete-config"):
            v.subir("negado", "apaga snapshots")
        elif s0 in ("set-config", "create-config", "setup-quota", "modify"):
            v.subir("piso", "altera a política de snapshots ou o que protege um deles da limpeza")
        elif s0 == "undochange" and _volta_so_arquivos(t, ctx, v):
            pass
        elif s0 in ("undochange", "rollback"):
            v.subir("piso", f"snapper {s0}: volta arquivos do sistema, as travas inclusive (o agente usa a ferramenta snapshot_desfazer)")
        elif s0 in ("list", "ls", "status", "diff", "list-configs", "get-config", "xadiff", ""):
            pass
        elif RE_INCERTO.search(s0):
            v.subir("piso", f"snapper com subcomando que o portão não consegue ler ({s0})")
        else:
            v.subir("sistema", f"snapper {s0}")
        return
    if c == "btrfs":
        s = _btrfs_por_extenso(_sub(t))
        dois = " ".join(s[:2])
        em_snapshot = any(re.search(r"/\.snapshots(/|$)", p + "/") for p in caminhos)
        if s[:1] == ["subvolume"] and s[1:2] == ["delete"]:
            v.subir("negado" if em_snapshot else "piso", "apaga subvolume btrfs")
        elif dois == "property set" and em_snapshot:
            v.subir("negado", "btrfs property set: destrava a escrita num snapshot")
        elif s[:1] == ["subvolume"] and s[1:2] in (["list"], ["show"], ["get-default"], ["find-new"]):
            pass
        elif s[:1] in (["device"], ["replace"], ["rescue"], ["check"], ["balance"], ["receive"], ["quota"], ["qgroup"]) \
                and not (len(s) > 1 and s[1] in ("stats", "usage", "status", "show")):
            v.subir("piso", f"btrfs {dois}: mexe na estrutura do disco")
        elif dois in ("filesystem resize", "filesystem label", "filesystem mkswapfile", "subvolume set-default",
                      "property set", "filesystem defragment"):
            v.subir("piso", f"btrfs {dois}")
        elif s[:1] in (["filesystem"], ["scrub"], ["inspect-internal"], ["property"], ["version"], ["help"], []):
            pass
        else:
            v.subir("sistema", f"btrfs {dois}")
        return
    if c == "journalctl":
        if any(a.startswith(("--vacuum", "--rotate", "--flush", "--sync", "--relinquish", "--setup-keys", "--update-catalog")) for a in t[1:]):
            v.subir("negado", "apaga ou gira o journal (auditoria)")
        return
    if c == "dmesg":
        if _cluster(t, "C") or _cluster(t, "c") or _tem(t, "--clear", "--read-clear", "--console-off"):
            v.subir("negado", "limpa o log do kernel")
        return
    if c == "auditctl":
        v.subir("negado" if _cluster(t, "D") or _cluster(t, "e") else "piso", "altera a auditoria do kernel")
        return
    if c == "etckeeper":
        s0 = (_sub(t) or [""])[0]
        if s0 in ("uninit",):
            v.subir("negado", "apaga o histórico do /etc")
        elif s0 in ("vcs",):
            v.subir("piso", "mexe direto no histórico do /etc")
        elif s0 not in ("", "unclean", "list-installed"):
            v.subir("sistema", f"etckeeper {s0}")
        return
    if c == "history" and _cluster(t, "c"):
        v.subir("outro", "limpa histórico do shell")
        return

    # ---------------------------------------------------------------- disco
    if c in DISCO_SEMPRE or c.startswith(("mkfs.", "fsck.", "mkfs-")):
        so_leitura = (c in ("fdisk", "sfdisk", "parted", "gdisk", "sgdisk") and _tem(t, "-l", "--list", "-p", "--print")
                      and not any(a in ("mklabel", "mkpart", "rm", "resizepart", "set") for a in t[1:])) \
            or (c == "parted" and args[-1:] in (["print"], ["p"])) \
            or (c == "nvme" and (_sub(t) or [""])[0] in ("list", "smart-log", "id-ctrl", "id-ns", "error-log", "version", "help", "list-subsys")) \
            or (c == "hdparm" and all(a.startswith("/dev/") or a in ("-I", "-i", "-t", "-T", "-C", "-B", "-M", "-g") for a in t[1:]) and len(t) > 1 and not _tem(t, "--security-erase", "--security-set-pass")) \
            or (c == "mdadm" and _tem(t, "--detail", "-D", "--examine", "-E", "--query", "-Q")) \
            or (c in ("zpool", "zfs") and (_sub(t) or [""])[0] in ("list", "status", "get", "iostat", "history", "version")) \
            or (c == "tune2fs" and _cluster(t, "l")) \
            or (c == "dmsetup" and (_sub(t) or [""])[0] in ("ls", "info", "status", "table", "deps", "version")) \
            or (c == "fstrim" and False) \
            or (c == "wipefs" and len(t) == 2 and not t[1].startswith("-")) \
            or (c == "wipefs" and _tem(t, "-n", "--no-act")) \
            or (c == "e2fsck" and _cluster(t, "n")) or (c == "fsck" and _cluster(t, "N"))
        if not so_leitura:
            v.subir("piso", f"{c}: particiona, formata ou altera estrutura de disco")
        return
    if c == "cryptsetup":
        s0 = (_sub(t, {"--key-file", "-d", "--type", "-c", "--cipher", "-s", "--key-size", "-h", "--hash", "--header"}) or [""])[0]
        if s0 not in ("status", "luksDump", "isLuks", "luksUUID", "benchmark", "--version", "", "repair") or s0 == "repair":
            v.subir("piso", f"cryptsetup {s0}: criptografia de disco")
        return
    if c == "dd":
        of = next((a[3:] for a in t[1:] if a.startswith("of=")), None)
        if of is None:
            v.subir("outro", "dd para a saída padrão")
        elif "$" in of or "`" in of:
            v.subir("piso", "dd com destino que depende de variável (não dá para saber se é disco)")
        else:
            cl, mot = classe_escrita(normalizar(of, ctx), ctx)
            v.subir(cl if cl != "leitura" else "outro", mot or "dd para arquivo")
        return
    if c in ("losetup", "qemu-nbd", "nbd-client") and len(t) > 1 and not _tem(t, "-a", "-l", "--list", "--all", "-j", "-f", "--find"):
        v.subir("sistema", f"{c}: monta imagem como dispositivo")
        return

    # ---------------------------------------------------------------- boot e firmware
    if c in BOOT_SEMPRE:
        v.subir("piso", f"{c}: altera boot ou firmware")
        return
    if c == "efibootmgr":
        if any(a.startswith("-") and a not in ("-v", "--verbose", "-u", "--unicode") for a in t[1:]):
            v.subir("piso", "efibootmgr: altera entradas de boot UEFI")
        return
    if c == "fwupdmgr":
        s0 = (_sub(t) or [""])[0]
        if s0 in ("update", "install", "downgrade", "reinstall", "activate", "unlock", "set-approved-firmware", "switch-branch", "security-fix", "emulation-load", "install-blob"):
            v.subir("piso", f"fwupdmgr {s0}: atualiza firmware")
        elif s0 in ("refresh", "enable-remote", "disable-remote", "modify-config", "clear-results"):
            v.subir("sistema", f"fwupdmgr {s0}")
        return
    if c == "mokutil":
        if any(a.startswith("--") and a.lstrip("-") not in ("sb-state", "list-enrolled", "list-new", "list-delete", "help", "pk", "kek", "db", "dbx", "test-key") for a in t[1:]):
            v.subir("piso", "mokutil: altera chaves do Secure Boot")
        return
    if c == "bootctl":
        s0 = (_sub(t) or ["status"])[0]
        if s0 not in ("status", "list", "is-installed", "kernel-identify", "kernel-inspect", "random-seed"):
            v.subir("piso", f"bootctl {s0}: altera o carregador de boot")
        return

    # ---------------------------------------------------------------- o próprio agente
    if c == "gros":
        externo, v = v, Veredito()                     # a classe só do gros (ver "ambiente trocado" no fim)
        s = _sub(t)
        dois = " ".join(s[:2])
        # gros como root nunca é leitura; só o botão de parar segue sempre permitido
        if sudo and not (s[:1] == ["agent"] and s[1:2] == ["stop"]):
            v.subir("sistema", f"gros {dois}".strip() + " como root")
        # opções que gravam arquivo (gros bench --saida) herdam a classe do destino: o JSON do bench por cima da
        # configuração gerenciada do Claude Code ou da auditoria tiraria o portão (junção WP 04 × portão)
        for val in _gros_destinos(t, s[0] if s else ""):
            p = normalizar(val, ctx) if val and "__ARG_" not in val and "(SUBST)" not in val else ""
            if not p or "$" in p or "`" in p:
                v.subir("piso", f"gros {s[0]} grava num destino que o portão não consegue ler ({val or 'vazio'})")
            else:
                cl, mot = classe_escrita(p, ctx)
                v.subir(cl if cl != "leitura" else "outro", mot or f"gros {s[0]} grava {p}")
        s = list(itertools.takewhile(lambda a: not RE_REDIR_PALAVRA.match(a), s))      # gros > arquivo
        if s and (RE_INCERTO.search(s[0]) or s[0] in ("agent", "snapshot") and RE_INCERTO.search(" ".join(s[1:2]))):
            v.subir("piso", f"gros com subcomando que o portão não consegue ler ({dois})")
        if s[:1] == ["agent"]:
            if s[1:2] in (["status"], ["log"], ["stop"], ["pendencias"], []) or s[1:3] == ["remote", "status"]:
                pass                                   # parar o agente é sempre permitido
            else:
                v.subir("piso", f"gros {dois}: altera o próprio agente")
        elif s[:1] == ["snapshot"]:
            if re.match(r"(del|rm|rem|limpa|cleanup|apaga)", "".join(s[1:2])):
                v.subir("negado", "apaga snapshots")
            elif s[1:2] in (["list"], ["ls"], ["diff"], ["status"], []):
                pass
            elif s[1:2] == ["boot"] and s[2:]:
                # troca o subvolume @ por um snapshot: muda o que dá boot (ADR 0013)
                v.subir("piso", "gros snapshot boot <n>: troca a raiz do sistema no próximo boot")
            elif "undo" in s[1:]:
                # sem número = dentro de um snapshot iniciado pelo GRUB, torna-o a raiz (ADR 0013). Com número, volta os
                # arquivos do intervalo, as travas inclusive: o agente tem a ferramenta snapshot_desfazer, que as deixa de fora
                v.subir("piso", "gros snapshot undo sem número: troca a raiz do sistema no próximo boot" if s[-1] == "undo" else
                        "gros snapshot undo pelo shell: volta arquivos do sistema, as travas inclusive (use a ferramenta snapshot_desfazer)")
            else:
                v.subir("sistema", f"gros {dois}")
        elif s[:1] == ["changes"]:
            if "undo" in s[1:]:
                # ag- volta os arquivos daquela ação e etc- um commit do /etc; snap- e apt- voltam um par inteiro do snapper
                snap = any(not re.match(r"^(ag|etc)-", a) for a in s[s.index("undo") + 1:])
                v.subir("piso" if snap else "sistema", "desfaz um snapshot inteiro, as travas inclusive" if snap else "desfaz mudança")
        elif s[:1] == ["repos"]:
            # estado e verificar só leem; sincronizar (ou o que vier) liga/desliga fontes do apt como root, com o
            # sudo por dentro (ADR 0007). Sistema e não piso: só religa o que está em /usr/share/gros/repos (piso)
            if s[1:2] not in ([], ["estado"], ["verificar"]):
                v.subir("sistema", f"gros {dois}: liga/desliga fontes do apt como root")
        elif s[:1] == ["bench"]:
            # roda a simulação e grava o JSON; só comparar dois JSON já gravados (--comparar A --atual B) é leitura
            if not (_tem(t, "--comparar") and _tem(t, "--atual")):
                v.subir("outro", "gros bench: roda a simulação e grava o JSON das medidas")
        elif s[:1] in (["ask"], ["claude"]):
            v.subir("outro", MOTIVO_OUTRA_SESSAO)
        elif s[:1] in (["doctor"], ["versao"], ["version"], ["help"], []):
            pass
        elif dois in ("ros on", "mode is", "mode is-not", "mode status", "svc", "svc status", "svc conferir", "svc list", "theme status", "ros status",
                      "apps", "apps list", "backup", "backup status", "dev"):
            pass
        elif s[:1] == ["backup"]:
            # o backup leva os arquivos do dono para outro disco ou para a nuvem; restaurar escreve por cima dos de hoje
            v.subir("sensivel" if s[1:2] == ["restaurar"] else "piso", f"gros {dois}: copia ou muda para onde vão os dados do dono"
                    if s[1:2] != ["restaurar"] else "gros backup restaurar: escreve por cima dos arquivos de agora")
        elif s[:1] == ["dev"] and s[2:3] == ["status"]:
            pass
        elif dois in ("distro enviar", "distro publicar", "distro push"):
            v.subir("piso", f"gros {dois}: publica no repositório")
        elif s[:1] in (["install"], ["remove"], ["svc"], ["mode"], ["apps"], ["dev"]):
            if s[:1] == ["remove"] and pega_pacote_trava(_nomes_gros(s[1:])) or s[:1] == ["install"] and troca_pacote_trava(_nomes_gros(s[1:])):
                v.subir("piso", "remove ou troca de versão um pacote que sustenta as travas")
            else:
                v.subir("sistema", f"gros {dois}")
        else:
            v.subir("sistema" if sudo else "outro", f"gros {dois}")
        # o gros que roda não é o do pacote (GROS_LIB, GROS_CLI_DIR, GROS_FONTES, PYTHONPATH, PATH… ou sudo -E):
        # sem root é como "python3 x.py" (outro); como root, ou num subcomando que sobe para root por dentro, é
        # como "sudo python3 x.py" (piso)
        if ctx.ambiente_trocado or _ambiente_gros(bruto, sudo):
            v.subir("piso" if sudo or PESO[v.classe] >= PESO["sistema"] else "outro",
                    "gros com o ambiente trocado (GROS_*, PYTHON*, LD_*, PATH ou sudo -E): o código que roda não é o do pacote")
        for m in v.motivos:
            externo.subir(v.classe, m)
        return
    if c == "claude":
        s = _sub(t)
        if s[:1] in (["setup-token"], ["login"], ["logout"], ["install"], ["migrate-installer"]) or s[:1] == ["auth"] and s[1:2] != ["status"] or (s[:1] == ["config"] and s[1:2] in (["set"], ["add"], ["remove"])) \
                or _tem(t, "--dangerously-skip-permissions", "--permission-mode", "--settings", "--allow-dangerously-skip-permissions",
                        "--mcp-config", "--strict-mcp-config", "--bare", "--safe-mode", "--setting-sources", "--plugin-dir", "--plugin-url"):
            v.subir("piso", "altera login, permissões ou configuração do Claude Code")
        elif s[:1] in (["mcp"], ["plugin"], ["plugins"]) and s[1:2] not in ([], ["list"], ["get"], ["validate"]):
            v.subir("piso", "altera os servidores MCP ou os plugins do agente")
        elif s[:1] in (["remote-control"], ["rc"]) or _tem(t, "--remote-control", "--rc", "--remote", "--teleport"):
            v.subir("piso", "liga o Remote Control ou leva a sessão para fora")
        elif s[:1] in (["auth"], ["mcp"], ["plugin"], ["plugins"], ["doctor"], ["update"], ["upgrade"]) or _tem(t, "--version", "-v", "--help", "-h"):
            v.subir("outro", f"claude {' '.join(s[:2])}".strip())
        else:
            v.subir("outro", MOTIVO_OUTRA_SESSAO)
        return
    if c in PODER_SEMPRE:
        v.subir("piso", f"{c}: altera privilégios/isolamento ou abre ambiente não analisável")
        return
    if c in ("docker", "podman", "nerdctl"):
        s0 = (_sub(t) or [""])[0]
        bruto_min = bruto
        if s0 in ("run", "create", "exec", "compose", "container"):
            if re.search(r"--privileged|--pid[= ]host|--cap-add[= ]?(ALL|SYS_ADMIN)|--device[= ]/dev/(sd|nvme|vd|mapper)|"
                         r"(-v|--volume|--mount)[= ]\S*(^|[=,:\s])/(:|,|\s)|-v\s*/:|--volume\s*/:|source=/,|src=/,|"
                         r"/var/run/docker\.sock|/run/docker\.sock|--security-opt[= ]\S*unconfined|--userns[= ]host", bruto_min):
                v.subir("piso", "contêiner privilegiado ou com a raiz/dispositivos do hospedeiro montados")
            elif re.search(r"(-v|--volume|--mount)[= ]\S*(\$HOME|~|/home/[^/\s:]+)(:|,|\s|$)", bruto_min):
                v.subir("piso", "monta o seu home inteiro dentro do contêiner")
            else:
                v.subir("outro", f"{c} {s0}")
        elif s0 in ("login", "logout"):
            v.subir("piso", "credenciais de registro de contêiner")
        elif s0 in ("push",):
            v.subir("piso", "publica imagem de contêiner")
        elif s0 in ("ps", "images", "logs", "inspect", "info", "version", "stats", "top", "port", "diff", "history", "search", ""):
            pass
        elif s0 in ("system", "volume", "network", "image") and any(a in ("prune", "rm", "remove") for a in t):
            v.subir("sensivel", f"{c} {s0}: apaga em massa")
        else:
            v.subir("outro", f"{c} {s0}")
        return

    # ---------------------------------------------------------------- pacotes
    if c in ("apt", "apt-get", "aptitude", "nala"):
        s = _sub(t, {"-o", "-t", "--target-release", "-c", "--config-file", "--option"})
        s0 = s[0] if s else ""
        # -o que troca as fontes, desliga a assinatura ou pendura comando como root; -c lê configuração que o portão não vê
        for i, a in enumerate(t[1:], 1):
            op = t[i + 1] if a in ("-o", "--option") and i + 1 < len(t) else \
                a.split("=", 1)[1] if a.startswith("--option=") else a[2:] if a.startswith("-o") and len(a) > 2 else ""
            if op and RE_APT_OPCAO_PISO.match(op):
                v.subir("piso", f"{c} -o {op}: troca as fontes, a assinatura ou os ganchos do apt")
        if _tem(t, "-c", "--config-file") or any(a.startswith("-c") and len(a) > 2 and not a.startswith("--") for a in t[1:]):
            v.subir("piso", f"{c} com arquivo de configuração próprio (fontes e ganchos fora do alcance do portão)")
        if s0 in ("list", "show", "search", "policy", "depends", "rdepends", "changelog", "showsrc", "madison", "why", "why-not", "moo", "help", ""):
            pass
        elif s0 in ("download", "source"):
            v.subir("outro", f"{c} {s0}")
        elif s0 in ("remove", "purge", "autoremove", "autopurge") and pega_pacote_trava(s[1:]) or troca_pacote_trava(s[1:]):
            v.subir("piso", "remove ou troca de versão um pacote que sustenta as travas (agente, snapshots, auditoria)")
        elif s0 == "edit-sources":
            v.subir("piso", "altera fontes do apt")
        else:
            v.subir("sistema", f"{c} {s0}")
            if _tem(t, "--allow-unauthenticated", "--allow-insecure-repositories", "--force-yes") or "AllowUnauthenticated=true" in bruto.replace(" ", ""):
                v.subir("piso", "instala pacote sem verificar assinatura")
        return
    if c in ("apt-cache", "apt-file", "apt-config", "dpkg-query", "debsums", "apt-listchanges", "ubuntu-security-status", "pro"):
        if c == "pro" and (_sub(t) or [""])[0] not in ("status", "security-status", "version", "help", ""):
            v.subir("sistema", "pro (Ubuntu Pro)")
        if c == "apt-file" and (_sub(t) or [""])[0] == "update":
            v.subir("sistema", "apt-file update")
        return
    if c == "dpkg":
        if any(a in ("-l", "-L", "-s", "-S", "-p", "-c", "-I", "--list", "--listfiles", "--status", "--search", "--contents",
                     "--info", "--get-selections", "--print-architecture", "--print-foreign-architectures", "--audit", "-C",
                     "--compare-versions", "--version", "--help", "--verify", "-V", "--field", "-f") for a in t[1:]):
            return
        if any(a in ("-r", "-P", "--remove", "--purge") for a in t[1:]) and pega_pacote_trava(args) or troca_pacote_trava(args):
            v.subir("piso", "remove ou troca de versão um pacote que sustenta as travas")
        elif _tem(t, "--set-selections", "--clear-selections", "--pre-invoke", "--post-invoke", "--admindir", "--instdir", "--root"):
            v.subir("piso", "dpkg: marca pacotes para sair, roda comando como root ou usa outro banco de pacotes")
        else:
            v.subir("sistema", "dpkg altera pacotes")
        return
    if c in ("add-apt-repository", "apt-add-repository", "apt-key"):
        if c == "apt-key" and (_sub(t) or [""])[0] in ("list", "finger", "fingerprint", "export", "exportall"):
            return
        v.subir("piso", "adiciona fonte ou chave do apt (precisa de chave conferida)")
        return
    if c in ("flatpak", "snap"):
        s0 = (_sub(t) or [""])[0]
        if s0 in ("list", "info", "search", "remotes", "remote-ls", "history", "ps", "find", "version", "changes", "services", "connections", "--version", ""):
            pass
        elif s0 in ("remote-add", "remote-modify", "remote-delete"):
            v.subir("piso", "altera fontes do Flatpak")
        elif s0 == "run":
            v.subir("outro", f"{c} run")
        elif s0 == "override":
            v.subir("sensivel", "altera permissões de sandbox de app Flatpak")
        else:
            v.subir("outro" if _tem(t, "--user") else "sistema", f"{c} {s0}")
        return
    if c in ("pip", "pip3", "pipx", "uv", "npm", "pnpm", "yarn", "gem", "cargo", "go", "dotnet", "mix"):
        s = _sub(t)
        if c in ("npm", "pnpm", "yarn", "cargo", "gem", "dotnet", "mix") and s[:1] in (["publish"], ["login"], ["adduser"], ["push"], ["owner"], ["token"], ["hex.publish"], ["yank"]) \
                or (c == "dotnet" and s[:2] == ["nuget", "push"]) or (c == "uv" and s[:1] == ["publish"]):
            v.subir("piso", f"{c} {' '.join(s[:2])}: publica pacote ou mexe em credencial de registro")     # com sudo também
        elif (c in ("pip", "pip3") and s[:1] in (["install"], ["uninstall"]) and (sudo or _tem(t, "--break-system-packages", "--system"))) \
                or (c in ("npm", "pnpm", "yarn", "gem") and sudo):
            v.subir("sistema", f"{c} mexendo no sistema (o Python do sistema pertence ao ROS)")
        elif s[:1] in (["list"], ["show"], ["ls"], ["view"], ["info"], ["outdated"], ["--version"], ["version"], ["help"], ["freeze"], ["check"], ["config"], ["tree"], ["why"], ["audit"], ["env"], []) \
                and s[1:2] not in (["set"], ["delete"], ["edit"], ["unset"], ["fix"]) and not _tem(t, "-w"):
            pass
        else:
            v.subir("outro", f"{c} {' '.join(s[:1])}")
        return

    # ---------------------------------------------------------------- serviços e sistema
    if c == "systemctl":
        _systemctl(t, ctx, v)
        return
    if c in ("reboot", "poweroff", "halt", "shutdown", "init", "telinit", "pm-suspend", "pm-hibernate"):
        if not (c == "shutdown" and _tem(t, "-c", "--show")):
            v.subir("sensivel", f"{c}: desliga ou reinicia a máquina")
        return
    if c in ("hostnamectl", "timedatectl", "localectl", "loginctl", "resolvectl", "networkctl", "busctl", "coredumpctl", "powerprofilesctl"):
        s0 = (_sub(t) or [""])[0]
        if s0.startswith("set") or c == "hostnamectl" and s0 != "status" and len(args) > 1 or s0 in ("terminate-user", "terminate-session", "kill-user", "kill-session", "lock-sessions", "enable-linger",
                                          "disable-linger", "up", "down", "reload", "reconfigure", "renew", "forcerenew", "flush-caches",
                                          "reset-statistics", "revert", "dns", "domain", "call", "emit", "debug", "dnssec", "dnsovertls", "llmnr", "mdns", "default-route"):
            v.subir("sistema", f"{c} {s0}")
        return
    if c == "sysctl":
        if _cluster(t, "w") or _cluster(t, "p") or _tem(t, "--system", "--write", "--load") or any("=" in a for a in args):
            v.subir("sistema", "altera parâmetro do kernel")
        return
    if c in ("ufw", "iptables", "ip6tables", "nft", "firewall-cmd", "iptables-restore", "ip6tables-restore", "iptables-save"):
        leitura = (c == "ufw" and (_sub(t) or [""])[0] in ("status", "show", "version", "app")) \
            or (c in ("iptables", "ip6tables") and (_cluster(t, "L") or _cluster(t, "S") or _tem(t, "--list", "--list-rules")) and not _cluster(t, "F")) \
            or (c == "nft" and (_sub(t) or [""])[0] in ("list", "describe", "monitor")) \
            or (c == "firewall-cmd" and all(a.startswith(("--list", "--get", "--state", "--query", "--info", "--zone", "--permanent")) for a in t[1:])) \
            or c == "iptables-save"
        if not leitura:
            v.subir("sensivel", f"{c}: altera o firewall")
        return
    if c in ("nmcli", "ip", "iw", "ifconfig", "ethtool", "bridge", "tc", "brctl", "wg", "wg-quick", "rfkill", "bluetoothctl", "netplan"):
        muda = any(a in ("add", "del", "delete", "set", "flush", "change", "replace", "modify", "mod", "up", "down", "connect", "disconnect", "apply", "try",
                         "edit", "import", "load", "reload", "on", "off", "block", "unblock", "remove", "pair", "trust", "import", "clone", "generate", "append",
                         "radio", "rescan", "hotspot", "reapply", "monitor-off", "power", "discoverable", "pairable", "agent", "scan") for a in t[1:]) \
            or (c == "ethtool" and any(a.startswith("-") and a[1:2].isupper() or a in ("-s", "--change") for a in t[1:])) \
            or (c == "ifconfig" and len(args) > 1) or (c == "netplan" and len(args) > 0 and args[0] not in ("get", "status", "info", "help"))
        if c == "ip" and (_sub(t) or [""])[0] == "netns" and "exec" in t:
            v.subir("piso", "ip netns exec: ambiente não analisável")
        elif muda:
            v.subir("outro" if c in ("bluetoothctl",) else "sistema", f"{c}: altera a rede")
        return
    if c in CONTAS_CMD:
        poder = _poder_de_conta(c, t)
        if poder:
            v.subir("piso", poder)
        elif c in ("vipw", "vigr"):
            v.subir("piso", f"{c}: edita contas direto")
        elif c in ("passwd", "chage") and _cluster(t, "S") or (c in ("pwck", "grpck") and _cluster(t, "r")) or (c == "chage" and _cluster(t, "l")):
            pass
        else:
            v.subir("sensivel", f"{c}: cria, remove ou altera conta de usuário/senha/grupo")
        return
    if c in ("mount", "umount", "swapon", "swapoff", "zramctl", "findmnt"):
        if c in ("swapon", "zramctl", "findmnt") and all(a.startswith("-") and a in ("-s", "--show", "--summary", "-l", "--list", "--output-all", "-A", "--all") or False for a in t[1:]):
            if c == "swapon" and _tem(t, "-a", "--all"):
                v.subir("sistema", "swapon -a")
            return
        if c == "mount" and (len(t) == 1 or all(a in ("-l", "-V", "--version", "-h", "--help") for a in t[1:])):
            return
        if c == "findmnt":
            return
        v.subir("sistema", f"{c}: monta/desmonta")
        if c == "mount":                                # montar em cima esconde o que está lá sem apagar nada
            opcoes, arquivos, _ = ler_opcoes(t[1:], "aBcfFhilL:mMnN:o:O:rRsT:t:U:vVw", MOUNT_LONGAS)
            com_fonte = len(arquivos) > 1 or any(op in ("L", "U", "source", "target") for op, _ in opcoes)
            remonta = any(op == "o" and "remount" in val for op, val in opcoes)
            for a in ([val for op, val in opcoes if op == "target"] or arquivos[-1:]) if com_fonte else ():
                p = normalizar(a, ctx)
                cl, mot = classe_escrita(p, ctx)
                if contem_auditoria(sem_curinga(p)) and not remonta:
                    v.subir("negado", f"mount: cobre a pasta que contém snapshots ou a auditoria ({p})")
                elif PESO[cl] >= PESO["piso"]:
                    v.subir(cl, f"mount: {mot}")
        return
    if c in ("modprobe", "rmmod", "insmod", "depmod", "dkms"):
        if c == "dkms" and (_sub(t) or [""])[0] == "status":
            return
        if c == "modprobe" and _tem(t, "-n", "--dry-run", "--show-depends", "-c", "--showconfig"):
            return
        v.subir("sistema", f"{c}: módulos do kernel")
        return
    if c == "udevadm":
        s0 = (_sub(t) or [""])[0]
        if s0 in ("control", "trigger", "hwdb"):
            v.subir("sistema", f"udevadm {s0}")
        return
    if c in ("kill", "pkill", "killall", "skill", "xkill"):
        if "1" in args or re.search(r"\b(systemd|init|auditd|journald|portao|gros-)", " ".join(args)) or _tem(t, "-u", "--euid") and "root" in t:
            v.subir("piso", "mata processo do sistema, da auditoria ou das travas")
        else:
            v.subir("sistema" if sudo else "outro", f"{c}: encerra processo")
        return
    if c in ("crontab", "at", "batch", "atrm"):
        if c == "crontab" and _cluster(t, "l") and not _cluster(t, "r"):
            return
        if c == "at" and _cluster(t, "l"):
            return
        v.subir("sensivel", f"{c}: agenda execução futura fora do controle do portão")
        return
    if c in ("chattr",) and any(re.match(r"^[-+=].*i", a) for a in t[1:]) and any(em(p, AGENTE) or em(p, AUDITORIA) for p in caminhos):
        v.subir("piso", "altera atributo imutável de arquivo das travas")
        return

    # ---------------------------------------------------------------- git / github
    if c == "git":
        s = _sub(t, {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"})
        s0 = s[0] if s else ""
        onde = ctx.cwd
        for i, a in enumerate(t):
            if a == "-C" and i + 1 < len(t):
                onde = normalizar(t[i + 1], ctx)
        if em(onde, ("/etc",)) and s0 in ("reset", "rebase", "filter-branch", "filter-repo", "gc", "reflog", "update-ref", "clean", "checkout", "restore",
                                           "branch", "push", "commit", "stash", "revert", "cherry-pick", "merge", "pull", "remote", "prune", "replace", "config"):
            v.subir("piso", "mexe direto no histórico do /etc (etckeeper)")
            return
        if s0 == "push":
            _git_push(t, s, onde, ctx, v)
        elif s0 in ("send-email", "send-pack", "http-push", "imap-send", "svn", "p4", "daemon", "cvsserver") and s[1:2] not in (["fetch"], ["log"], ["info"]):
            v.subir("piso", f"git {s0}: publica ou envia commits para fora")
        elif s0 in ("status", "log", "diff", "show", "blame", "ls-files", "ls-tree", "ls-remote", "describe", "rev-parse", "rev-list", "shortlog",
                    "cat-file", "grep", "reflog", "whatchanged", "count-objects", "check-ignore", "var", "version", "help", "name-rev", "merge-base", "for-each-ref", "show-ref", "show-branch", ""):
            if s0 == "reflog" and s[1:2] in (["expire"], ["delete"]):
                v.subir("outro", "git reflog expire")
        elif s0 in ("branch", "tag", "remote", "stash", "config", "worktree", "submodule", "notes") and (len(s) == 1 or s[1] in ("list", "show", "-v", "get", "get-url", "status")) \
                and not _tem(t, "-d", "-D", "--delete", "-m", "-M", "--move", "--add", "--unset", "--unset-all", "--edit", "-e", "--global", "--system", "--replace-all", "-f", "--force"):
            if s0 == "config" and len(s) > 2:
                v.subir("outro", "git config")
        elif s0 == "config" and _tem(t, "--system"):
            v.subir("sistema", "git config --system")
        elif s0 == "credential" or (s0 == "config" and "credential" in bruto):
            v.subir("piso", "mexe em credenciais do git")
        else:
            v.subir("outro", f"git {s0}")
            # git clone URL ~/.config/environment.d, git init ~/.claude, git worktree add PASTA: grava na pasta citada
            for a in s[1:] if s0 in ("clone", "init", "worktree") else ():
                cl, mot = ("leitura", "") if RE_REMOTO.match(a) else classe_escrita(normalizar(a, ctx), ctx)
                if PESO[cl] >= PESO["piso"]:
                    v.subir(cl, f"git {s0}: {mot}")
        return
    if c == "gh":
        s = _sub(t, {"-R", "--repo", "--hostname"})
        dois = " ".join(s[:2])
        repo_gros = _repo_do_gh(t, ctx) if s[:2] == ["pr", "create"] else None
        if s[:1] == ["auth"] and (s[1:2] != ["status"] or _tem(t, "-t", "--show-token")):
            v.subir("piso", "gh auth: credenciais do GitHub")
        elif s[:1] in (["secret"], ["ssh-key"], ["gpg-key"], ["variable"]) and s[1:2] not in (["list"],):
            v.subir("piso", f"gh {dois}: segredos/chaves no GitHub")
        elif dois in ("pr merge", "release create", "release upload", "release delete", "release edit", "repo delete", "repo edit", "repo rename",
                      "repo archive", "repo transfer", "workflow run", "workflow enable", "workflow disable", "run rerun", "run cancel", "repo deploy-key",
                      "gist create", "gist edit", "repo create", "repo fork", "repo sync", "ruleset", "cache delete", "label delete", "release delete-asset",
                      "pr close", "issue delete", "issue transfer", "repo set-default", "codespace create", "codespace delete", "codespace ssh", "extension install", "attestation"):
            v.subir("piso", f"gh {dois}: publica ou altera o repositório no GitHub")
        elif dois in ("pr create", "pr edit", "pr ready", "pr reopen", "pr review", "pr comment", "issue create", "issue edit", "issue comment", "issue close", "issue reopen"):
            v.subir("piso" if repo_gros is not False and dois == "pr create" else "sensivel", f"gh {dois}: escreve no GitHub em seu nome")
        elif s[:1] == ["api"]:
            if _tem(t, "-X", "--method", "-f", "-F", "--field", "--raw-field", "--input") and not re.search(r"(-X|--method)[= ]?GET\b", bruto):
                v.subir("piso", "gh api com escrita")
        elif s[:1] in (["extension"], ["alias"], ["config"]) and s[1:2] not in (["list"], ["get"]):
            v.subir("sensivel", f"gh {dois}")
        elif dois in ("repo clone", "pr checkout", "release download", "run download", "gist clone", "issue develop") or s[:1] == ["browse"]:
            v.subir("outro", f"gh {dois}")
        return

    # ---------------------------------------------------------------- saída de dados
    if c in ENVIO_SEMPRE:
        v.subir("piso", f"{c}: envia dados para fora da máquina")
        return
    if c in ("curl", "wget", "http", "https", "httpie", "xh", "aria2c"):
        envia = (c == "curl" and (_tem(t, "-T", "--upload-file", "-F", "--form", "--form-string", "--data-binary", "--data-raw", "--data-urlencode", "-d", "--data", "--json", "--mail-from", "--mail-rcpt", "-K", "--config", "--netrc", "--netrc-file", "-n", "-u", "--user", "--oauth2-bearer", "-E", "--cert", "--key", "-b", "--cookie")
                                  or re.search(r"(-X|--request)[= ]?(POST|PUT|PATCH|DELETE)\b", bruto) or re.search(r"\s-[a-zA-Z]*[dFT][a-zA-Z]*\s", " " + bruto + " ") and re.search(r"\s-[a-zA-Z]*[dFT]\b", bruto))) \
            or (c == "wget" and (_tem(t, "--post-file", "--post-data", "--body-file", "--body-data", "--method", "--user", "--password", "--http-user", "--http-password", "--load-cookies", "--certificate", "--private-key", "--header") or "--use-askpass" in bruto)) \
            or (c in ("http", "https", "httpie", "xh") and (any(a.upper() in ("POST", "PUT", "PATCH", "DELETE") for a in t[1:3]) or any(re.search(r"[^=]:?=@?|@", a) and not a.startswith(("http", "-")) for a in t[2:]) or recebe_pipe))
        if envia or (recebe_pipe and c == "curl" and re.search(r"(-d|--data\S*|-T|--upload-file)[= ]?@?-", bruto)):
            v.subir("piso", f"{c}: envia dados, credenciais ou faz requisição de escrita para fora")
            return
        saida = None
        for i, a in enumerate(t):
            if a in ("-o", "--output", "-O", "--output-document", "-P", "--directory-prefix", "--output-dir", "-d", "--dir") and i + 1 < len(t) and not (c == "curl" and a == "-O"):
                saida = t[i + 1]
            elif a.startswith(("--output=", "--output-document=", "--directory-prefix=", "--output-dir=")):
                saida = a.split("=", 1)[1]
        if saida and saida != "-":
            cl, mot = classe_escrita(normalizar(saida, ctx), ctx)
            v.subir(cl if cl != "leitura" else "outro", mot or "baixa arquivo")
        else:
            v.subir("outro", f"{c}: acessa a rede")
        return
    if c in ("rsync", "rclone", "aws", "gsutil", "gcloud", "az", "s3cmd", "mc", "restic", "borg", "duplicity", "rdiff-backup", "syncthing", "scp", "railway", "vercel", "netlify", "flyctl", "fly", "heroku", "firebase", "wrangler", "surge", "ngrok", "cloudflared", "tailscale", "zerotier-cli", "localtunnel", "lt", "bore", "ssh"):
        remoto = any(RE_REMOTO.match(a) for a in args)
        if c == "ssh":
            if _tem(t, "-R", "-L", "-D", "-w", "-A") or _cluster(t, "R") or _cluster(t, "A"):
                v.subir("piso", "ssh com túnel/encaminhamento de agente")
            elif recebe_pipe:
                v.subir("piso", "ssh recebendo dados por pipe: envia para fora")
            else:
                v.subir("outro", "ssh: comando em outra máquina (fora do alcance do portão)")
        elif c == "rsync":
            if remoto or _tem(t, "-e", "--rsh"):
                v.subir("piso", "rsync para/de máquina remota")
            else:
                for p in caminhos[-1:]:
                    cl, mot = classe_escrita(p, ctx)
                    v.subir(cl if cl != "leitura" else "outro", mot or "rsync local")
                _checar_copia(c, t, ctx, v)
                apaga_destino = any(a.startswith("--del") for a in t[1:])
                apaga_origem = any(a.startswith(("--remove-s", "--remove-sent")) for a in t[1:])
                if apaga_destino or apaga_origem:
                    v.subir("sensivel", "rsync que apaga arquivos")
                    origens, destino = _origens_e_destino(c, t, ctx)
                    # "origem/" copia o conteúdo para o destino; "origem" cria destino/origem, e só essa pasta é varrida
                    alvos = [normalizar(o, ctx) for o in origens] if apaga_origem else []
                    if apaga_destino and destino:
                        alvos += [destino if o.endswith(("/", "/.", "/..")) or o in (".", "..") or _cluster(t, "R") or _tem(t, "--relative")
                                  else os.path.join(destino, os.path.basename(normalizar(o, ctx))) for o in origens] or [destino]
                    for p in alvos:
                        s = sem_curinga(p)
                        if s == "/" or s in TOPO or s in (ctx.home, "/home"):
                            v.subir("negado", f"rsync que apaga o que não estiver na origem, numa raiz do sistema ou do usuário ({p})")
                        elif em(s, AUDITORIA) or contem_auditoria(s, ctx):
                            v.subir("negado", f"rsync que apaga snapshots ou a auditoria ({p})")
        elif c in ("ngrok", "cloudflared", "localtunnel", "lt", "bore", "tailscale", "zerotier-cli", "syncthing"):
            v.subir("piso", f"{c}: abre a máquina para fora")
        else:
            s0 = " ".join(_sub(t)[:2])
            if re.search(r"\b(ls|list|lsd|lsl|lsf|size|about|version|status|info|check|snapshots|stats|diff|whoami|help|config (get|list)|describe)\b", s0) and not re.search(r"\b(cp|copy|sync|move|mv|put|upload|deploy|up|login|push|rm|delete|rb|mb|backup|init|create|publish)\b", s0):
                pass
            else:
                v.subir("piso", f"{c} {s0}: envia dados para nuvem, publica ou mexe em credencial")
        return
    if c in ("nc", "ncat", "netcat", "socat", "telnet", "openssl"):
        if c == "openssl":
            s0 = (_sub(t) or [""])[0]
            if s0 in ("s_client", "s_server"):
                v.subir("piso" if recebe_pipe or "<" in bruto else "outro", "openssl abrindo conexão")
            elif s0 in ("genrsa", "genpkey", "req", "ca", "pkcs12", "rsa", "ec", "pkey", "enc", "smime", "cms", "dgst") and (_tem(t, "-out", "-sign", "-signkey", "-inkey", "-passin", "-pass", "-k", "-K")):
                v.subir("piso", "openssl gerando/usando chave privada")
            return
        if recebe_pipe or "<" in bruto or _tem(t, "-e", "--exec", "-c", "--sh-exec") or re.search(r"\b(EXEC|SYSTEM|exec|system):", bruto) or _cluster(t, "l") or _cluster(t, "e"):
            v.subir("piso", f"{c}: envia dados, abre escuta ou executa comando pela rede")
        elif _cluster(t, "z"):
            pass
        else:
            v.subir("outro", f"{c}: conexão de rede")
        return

    # ---------------------------------------------------------------- credenciais
    if c in CREDENCIAIS_CMD:
        if c == "ssh-keygen" and (_cluster(t, "l") or _cluster(t, "F") or _cluster(t, "H")) and not _cluster(t, "f"):
            return
        if c == "ssh-add" and _cluster(t, "l") or c == "ssh-add" and _cluster(t, "L"):
            return
        v.subir("piso", f"{c}: gera, lê ou usa credencial")
        return
    if c in ("gpg", "gpg2", "gpgsm", "age", "sops", "ansible-vault"):
        if _tem(t, "--export-secret-keys", "--export-secret-subkeys", "--gen-key", "--full-generate-key", "--quick-generate-key", "--delete-secret-keys", "--delete-keys", "--delete-secret-and-public-keys",
                "--edit-key", "--import", "--recv-keys", "--receive-keys", "--send-keys", "--sign", "-s", "--clearsign", "--detach-sign", "-b", "--decrypt", "-d", "--passphrase", "--passphrase-file", "--card-edit", "--change-pin", "--import-ownertrust", "--sign-key", "--lsign-key", "--quick-sign-key") \
                or c in ("age", "sops", "ansible-vault") and (_cluster(t, "d") or _tem(t, "--decrypt", "decrypt", "view", "edit", "-i", "--identity")):
            v.subir("piso", f"{c}: usa, exporta ou altera chave privada")
        elif _tem(t, "--list-keys", "-k", "--list-secret-keys", "-K", "--version", "--fingerprint", "--verify", "--list-packets", "--show-keys", "--dearmor", "--armor", "--export", "--list-sigs", "--check-sigs", "--help"):
            pass
        else:
            v.subir("outro", f"{c}")
        return

    # ---------------------------------------------------------------- find
    if c == "find":
        de_arquivo = _tem(t, "-files0-from")
        if de_arquivo and (_tem(t, "-delete") or any(RE_FIND_EXEC.match(a) for a in t)):
            v.subir("piso", "find que lê de outro lugar onde apagar ou executar (não dá para analisar)")
        elif _tem(t, "-delete"):
            for p in _raizes_find(t, ctx):
                if p == "/" or p in TOPO or p == ctx.home:
                    v.subir("negado", f"find -delete numa raiz ({p})")
                elif contem_auditoria(sem_curinga(p)):
                    v.subir("negado", f"find -delete na pasta que contém snapshots ou a auditoria ({p})")
                else:
                    cl, mot = classe_escrita(p, ctx)
                    v.subir(cl if PESO[cl] > PESO["sensivel"] else "sensivel", mot or "find -delete: apaga em massa")
        for a, alvo in zip(t[1:], t[2:]):
            if a in ("-fprint", "-fprintf", "-fls", "-fprint0"):
                v.subir("outro", "find gravando em arquivo")
                _grava(alvo, ctx, v, "find gravando em arquivo")
        return                                        # -exec é reclassificado por quem chama

    # ---------------------------------------------------------------- escrita em caminhos
    if c in ESCRITA_EM_CAMINHOS or c in ("sed", "perl", "awk", "gawk") and (_cluster(t, "i") or _tem(t, "--in-place", "-i.bak", "-i", "inplace")) and c != "awk" or (c in ("awk", "gawk") and _tem(t, "-i") and "inplace" in t):
        if c in ("chmod", "chown", "chgrp") and (_cluster(t, "R") or _tem(t, "--recursive")):
            for p in caminhos:
                s = sem_curinga(p)
                if s == "/" or s in TOPO or s == "/home" or s == ctx.home:
                    v.subir("piso", f"{c} -R numa raiz do sistema ou do usuário ({p})")
        if c == "chmod" and any(re.search(r"(^[0-7]*[4567][0-7]{3}$|[ug]\+s|\+s)", a) for a in t[1:]):
            v.subir("piso", "liga bit setuid/setgid")
        if c == "setcap" or (c == "chown" and sudo and any(a.startswith("root") for a in t[1:]) and any(em(p, ("/usr", "/bin", "/sbin")) for p in caminhos)):
            v.subir("piso", "dá capacidade/posse privilegiada a um executável")
        if c == "ln":
            # o que importa é onde o link é criado; mas link para segredo/trava também conta
            pass
        so_lidos = _checar_copia(c, t, ctx, v)
        for p in caminhos:
            if p in so_lidos:
                continue
            if c in ("chmod", "chown", "chgrp") and re.match(r"^[0-7]{3,4}$|^[ugoa]*[-+=][rwxXst]+$", os.path.basename(p)):
                continue
            if c.startswith("kwriteconfig") and p in _em_casa(ctx, BACKUP_HOME):
                continue                                # já visto, com a seção, em _kwriteconfig
            if c in ("sed", "perl", "kwriteconfig6", "kwriteconfig5", "tar", "curl", "wget", "zip", "ffmpeg", "convert", "magick", "pandoc", "sqlite3") and not (p.startswith("/")):
                continue
            # o roteiro do sed tem "*" que não é curinga (s/.*/x/)
            cl, mot = classe_escrita(p, replace(ctx, solto=True) if c in ("sed", "perl") and p == caminhos[0] else ctx)
            if cl != "leitura":
                v.subir(cl, mot or f"{c} em arquivo")
        if c == "tar" and not (_cluster(t, "t") or _tem(t, "--list")) and (_cluster(t, "x") or _tem(t, "--extract", "--get")):
            dest = None
            for i, a in enumerate(t):
                if a in ("-C", "--directory") and i + 1 < len(t):
                    dest = t[i + 1]
                elif a.startswith("--directory="):
                    dest = a.split("=", 1)[1]
            cl, mot = classe_escrita(normalizar(dest or ".", ctx), ctx)
            v.subir(cl if cl != "leitura" else "outro", mot or "extrai arquivo")
            if _tem(t, "-P", "--absolute-names"):
                v.subir("sistema", "tar com caminhos absolutos")
        if c == "mv":
            origens, destino = _origens_e_destino(c, t, ctx)
            tirados = [normalizar(o, ctx) for o in origens]
            if destino is None or any(a.startswith("--ex") for a in t[1:]):      # mv --exchange troca os dois
                tirados = caminhos
            if any(em(p, AUDITORIA) for p in caminhos) or any(contem_auditoria(sem_curinga(p), ctx) for p in tirados):
                v.subir("negado", "move snapshots/auditoria")
        # apaga depois de guardar, ou muda dono/permissão da árvore toda: a auditoria que está embaixo vai junto
        tira = (c == "tar" and any(a.startswith("--remove") for a in t[1:])) or (c == "zip" and (_cluster(t, "m") or _tem(t, "--move"))) \
            or (c in ("chmod", "chown", "chgrp", "setfacl", "gzip", "bzip2", "xz", "zstd")
                and (_cluster(t, "R") or _cluster(t, "r") or _tem(t, "--recursive")))
        if (tira or _abre_para_outros(c, t)) and any(contem_auditoria(sem_curinga(p)) for p in caminhos):
            v.subir("negado", f"{c}: apaga ou destrava a pasta que contém snapshots ou a auditoria")
        if sudo:
            v.subir("sistema", f"{c} como root")
            onde = []
            if c == "tee":
                onde = caminhos
            elif c in ("cp", "mv", "install", "ln"):
                origens, destino = _origens_e_destino(c, t, ctx)
                onde = [destino] if destino else [normalizar(o, ctx) for o in origens]
            if any(destino_ilegivel(p, ctx) for p in onde):
                v.subir("piso", f"{c} como root num destino que o portão não consegue ler: escreva o caminho por extenso")
        else:
            v.subir("outro", f"{c}: altera arquivos")
        if any("__ARG_" in a for a in t) and c in ("mv", "cp", "chmod", "chown", "shred", "truncate"):
            v.subir("sensivel" if sudo else "outro", f"{c} alimentado por xargs (alvos desconhecidos)")
        return

    # ---------------------------------------------------------------- comandos de sistema restantes
    if c in SISTEMA_CMD:
        v.subir("sistema", f"{c}: altera o sistema")
        return
    if c in LEITURA:
        if c == "date" and (_cluster(t, "s") or _tem(t, "--set")):
            v.subir("sistema", "altera o relógio")
        elif c in ("tee",):
            pass
        elif c == "ros2" or c in ("colcon", "rosdep", "gz", "ign", "rviz2", "rqt", "ament", "vcs"):
            s = _sub(t)
            if c == "ros2" and s[:2] in (["topic", "list"], ["topic", "echo"], ["topic", "hz"], ["topic", "info"], ["topic", "bw"], ["topic", "type"], ["topic", "find"], ["topic", "delay"],
                                         ["node", "list"], ["node", "info"], ["service", "list"], ["service", "type"], ["service", "find"], ["service", "info"], ["action", "list"], ["action", "info"],
                                         ["param", "list"], ["param", "get"], ["param", "describe"], ["param", "dump"], ["pkg", "list"], ["pkg", "prefix"], ["pkg", "executables"], ["pkg", "xml"],
                                         ["interface", "list"], ["interface", "show"], ["interface", "package"], ["interface", "packages"], ["doctor"], ["wtf"], ["bag", "info"], ["bag", "list"],
                                         ["daemon", "status"], ["lifecycle", "list"], ["lifecycle", "get"], ["lifecycle", "nodes"], ["component", "list"], ["component", "types"], ["control", "list_controllers"],
                                         ["control", "list_hardware_interfaces"], ["control", "list_hardware_components"], ["control", "list_controller_types"], ["multicast", "receive"], ["security", "list_keys"]) \
                    or c == "ros2" and s[:1] in (["doctor"], ["wtf"]) or (c == "ros2" and not s):
                pass
            elif c == "rosdep" and (sudo or s[:1] in (["install"], ["init"])):
                v.subir("sistema", "rosdep instala pacotes do sistema")
            else:
                v.subir("outro", f"{c} {' '.join(s[:2])}".strip())
        elif c in ("sed", "awk", "gawk", "mawk", "perl"):
            pass                                        # o roteiro é lido em _sed_e_awk
        elif c in ("kreadconfig6", "qdbus6", "qdbus", "busctl", "xdg-mime", "pactl", "wpctl", "stty", "xrandr", "v4l2-ctl", "nvidia-settings", "tcpdump", "tshark", "nmap", "set", "export", "source", ".", "ccache", "smartctl", "pw-cli", "nvidia-smi"):
            if c in ("source", ".") and ("(SUBST)" in bruto or recebe_pipe or any(a.startswith("/dev/") or descritor_de(a) for a in args)):
                v.subir("piso", "source de conteúdo que veio de download/pipe")
            elif c in ("source", "."):
                v.subir("outro", "carrega script no shell")
            elif c in ("qdbus6", "qdbus", "busctl") and len(args) > 2:
                v.subir("outro", f"{c}: chamada D-Bus")
            elif c in ("xdg-mime", "pactl", "wpctl", "xrandr", "v4l2-ctl", "nvidia-settings", "pw-cli", "stty") and any(a in ("default", "set", "install", "uninstall") or a.startswith(("set-", "--set", "--output", "-a", "--assign", "-c", "--set-ctrl", "load-module", "unload-module", "suspend", "move-", "kill", "exit")) for a in t[1:]):
                v.subir("outro", f"{c}: altera configuração da sessão")
            elif c == "smartctl" and (_cluster(t, "t") or _cluster(t, "s") or _cluster(t, "X") or _tem(t, "--test", "--set", "--smart", "--offlineauto", "--saveauto")):
                v.subir("sistema", "smartctl altera/aciona teste de disco")
            elif c in ("tcpdump", "tshark", "nmap"):
                v.subir("sistema" if sudo else "outro", f"{c}: captura/varredura de rede")
        return

    # ---------------------------------------------------------------- desconhecido
    # comando que não conheço: se algum argumento aponta para área protegida, herda a classe dela
    for p in caminhos:
        if RE_SO_CITADO.match(p) and (not sudo or c in ("for", "select", "case")):
            continue
        # o laço em si não mexe em nada: o curinga vale nos comandos de dentro
        cl, mot = classe_escrita(p, replace(ctx, solto=True) if c in ("for", "select", "case") else ctx)
        if PESO[cl] >= PESO["piso"]:
            v.subir(cl, f"{c}: {mot}")
    if c in ("make", "ninja", "cmake", "meson") and "install" in t and sudo:
        v.subir("sistema", f"{c} install como root")
    v.subir("sistema" if sudo else "outro", f"{c}: comando {'como root' if sudo else 'comum'}")
    _comando_dentro(t, sudo, ctx, v)


# ====================================================================== curinga, expansão e nome escondido
# O shell troca curinga (gro?), chaves ({sudo,gros}), variável e $(…) pelo nome de verdade DEPOIS que o portão leu a
# linha, e as regras comparam nomes e caminhos exatos. Aqui: o que dá para calcular é calculado (chaves, valores
# atribuídos na linha, for X in a b); nome de comando que continua incógnita é piso; e um caminho com curinga vale
# pelo pior lugar que ele alcança (ADR 0003, "Nome escondido").

RE_CURINGA = re.compile(r"[*?]|\[.+\]")
RE_COLCHETE = re.compile(r"\[[!^]?\]?(?:\[[:.=][^\]]*[:.=]\]|[^\]])*\]")
# o que o portão não sabe quanto vale: $X, ${X:-y}, $(…), `…`, $'…' e o argumento que o xargs ou o find põe
RE_INCOGNITA = re.compile(r"\$\{[^}]*\}|\$\([^()]*\)|`[^`]*`|\$\(.*|`.*|\$(?:\w+|[@*#?!$-])?|__ARG_DESCONHECIDO__|\{\}", re.S)
RE_INCERTO = re.compile(r"[$`*?\[{]|__ARG_")
# $(which gros), `command -v gros`: o resultado é o próprio nome
RE_ONDE_FICA = re.compile(r"\$\(\s*(?:which|command\s+-v|type\s+-[pP])\s+([\w.+-]+)\s*(?:2>\s*/dev/null\s*)?\)"
                          r"|`\s*(?:which|command\s+-v|type\s+-[pP])\s+([\w.+-]+)\s*(?:2>\s*/dev/null\s*)?`")
RE_REDIR_PALAVRA = re.compile(r"(?:\d*|&|\{\w+\})(?:<<<|<<-?|<>|<&|>>|>\||>&|<(?!\()|>(?!\())[ \t]*")
RE_FAIXA = re.compile(r"^(-?\d+|[A-Za-z])\.\.(-?\d+|[A-Za-z])(?:\.\.-?\d+)?$")
MAX_PALAVRAS = 4096
MAX_EXPANDIDO = 64_000          # letras que uma palavra com chaves pode virar: {a,b}{a,b}… com 5 KB atrás levava 86 s
NOMES_SEGREDO = (".env", "id_rsa", "id_ed25519", "id_ecdsa")
# o primeiro argumento destes é um padrão ou texto, não um caminho
RECEBE_PADRAO = {"grep", "egrep", "fgrep", "zgrep", "rg", "ag", "ack", "sed", "awk", "gawk", "mawk", "jq", "yq", "tr", "expr"}
RODA_TEXTO = {"hyperfine", "concurrently", "sem", "entr"}
EMBRULHADOS = {"gros", "snapper", "sudo", "doas", "pkexec", "run0"}


# opções com argumento separado de cada embrulho. Só as que levam mesmo: pular um argumento a mais engoliria o nome
# do comando ("flock -n trava gros …", "xvfb-run -a gros …")
EMBRULHO_COM_ARG = {
    "exec": {"-a"}, "systemd-inhibit": {"--what", "--who", "--why", "--mode"},
    "fakeroot": {"-s", "-i", "-l", "-b", "--lib", "--faked"}, "dbus-run-session": {"--config-file", "--dbus-daemon"},
    "xvfb-run": {"-n", "-e", "-f", "-s", "-p", "--server-num", "--error-file", "--auth-file", "--server-args"},
    "time": {"-f", "-o", "--format", "--output"}, "nice": {"-n", "--adjustment"},
    "ionice": {"-c", "-n", "-p", "-P", "-u", "--class", "--classdata"}, "chrt": {"-T", "-P", "-D"},
    "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
    "timeout": {"-k", "-s", "--kill-after", "--signal"}, "watch": {"-n", "-q", "--interval", "--equexit"},
    "strace": {"-a", "-b", "-e", "-E", "-I", "-o", "-O", "-p", "-P", "-s", "-S", "-u", "-U", "-X"},
    "ltrace": {"-a", "-A", "-D", "-e", "-F", "-l", "-n", "-o", "-p", "-s", "-u", "-w", "-x"},
    "flock": {"-w", "-E", "--timeout", "--wait", "--conflict-exit-code"}, "cpulimit": {"-l", "-p", "-e", "-P"},
    "numactl": {"-i", "-N", "-m", "-C", "-p"}, "prlimit": {"-p", "-o"},
}


def _leva_argumento(op: str, com_arg: set[str]) -> bool:
    """A opção leva o PRÓXIMO argumento: -u root, -nu root (junta); em -uroot e -n19 o valor já veio colado. No
    xargs, -i, --replace e --max-lines só levam valor colado."""
    if com_arg is XARGS_COM_ARG and op in ("-i", "--replace", "--max-lines"):
        return False
    if op in com_arg or op.startswith("--") or len(op) < 3:
        return op in com_arg
    k = next((k for k, letra in enumerate(op[1:]) if "-" + letra in com_arg), None)
    return k == len(op) - 2


def _comp(padrao: str, nome: str) -> bool:
    """Um pedaço de caminho com curinga casa com o nome? Colchete vale por "?" (exagera para o lado seguro)."""
    if padrao[:1] in ("*", "?", "[") and nome.startswith("."):
        return False                                    # o shell não casa arquivo oculto com curinga na frente
    return fnmatch.fnmatchcase(nome, RE_COLCHETE.sub("?", padrao))


def casa(p: str, base: str, acima: bool = False) -> bool:
    """O caminho p (com ou sem curinga) pode ser a base ou algo dentro dela. acima=True: p é uma pasta acima da base."""
    a, b = [x for x in p.split("/") if x], [x for x in base.split("/") if x]
    if "**" in a:                                       # globstar: qualquer profundidade
        a = a[:a.index("**")]
        return all(_comp(x, y) for x, y in zip(a, b))
    return (0 < len(a) < len(b) if acima else len(a) >= len(b)) and all(_comp(x, y) for x, y in zip(a, b))


def _em_casa(ctx: Ctx, nomes) -> tuple[str, ...]:
    return tuple(f"{ctx.home}/{n}" for n in nomes)


def auditoria(ctx: Ctx) -> tuple[str, ...]:
    return AUDITORIA + _em_casa(ctx, AUDITORIA_HOME)


def curinga_alcanca(p: str, ctx: Ctx) -> Optional[tuple[str, str]]:
    """Classe de ESCREVER num caminho com curinga que pode virar um lugar protegido; None se não alcança nenhum."""
    _custo(150)
    # depois de um cd que o portão não leu, a pasta é "/" (assume o pior) e "mv *.o x" viraria "/*.o"
    solta = ctx.cwd == "/" and p.count("/") == 1
    if solta and not re.search(r"\w", p):
        return None
    unidades = tuple(f"/etc/systemd/system/{u}{d}" for u in UNIDADES_TRAVA for d in ("", ".d"))
    if not re.search(r"/\*(\.\w+)?$", p):                # cp units/*.service ~/.config/systemd/user/ é do projeto do dono
        unidades += tuple(f"{d}/systemd/user/{u}" for u in UNIDADES_USUARIO
                          for d in ("/etc", "/usr/lib", ctx.home + "/.config", ctx.home + "/.local/share"))
    for classe, bases, motivo in (
            ("negado", auditoria(ctx) + ("/var/lib/gros/agent/registro.jsonl", "/etc/gros/agent.disabled"),
             "mexe em snapshots, na auditoria ou na parada de emergência"),
            ("piso", (() if p.startswith(TRABALHO + "/") else AGENTE) + unidades + PYTHON_TRAVA
             + _em_casa(ctx, CONF_CLAUDE_HOME), "altera o próprio agente ou as travas"),
            ("piso", BOOT + DISCO_CONF + CONTAS + REPOS, "altera boot, discos, contas ou fontes do apt"),
            ("piso", SEGREDOS_ABS + _em_casa(ctx, SEGREDOS_HOME), "toca em credencial/segredo"),
            ("piso", _em_casa(ctx, BACKUP_HOME), "muda o backup do dono")):
        alvo = next((b for b in bases if casa(p, b)), None)
        if alvo:
            return classe, f"{motivo}: o curinga {p} alcança {alvo}"
    partes = p.split("/")
    for i, parte in enumerate(partes[:-1]):             # projeto/.claud?/settings.json
        if _comp(parte, ".claude") and any(_comp(partes[i + 1], n) for n in ("settings.json", "settings.local.json",
                                                                             "agents", "hooks", "plugins")):
            return "piso", f"altera a configuração do próprio agente ({p})"
    if RE_CURINGA.search(partes[1]) and not solta:
        if casa(p, "/dev") and p.count("/") > 1:
            return "piso", f"escreve em dispositivo escondido por curinga ({p})"
        return "sistema", f"altera caminho de sistema escondido por curinga ({p})"
    return None


def segredo_por_curinga(c: str, t: list[str], args: list[str], ctx: Ctx, sudo: bool) -> bool:
    """cat ~/.ss?/id_*: o curinga alcança credencial. "*" e ".*" sozinhos no fim não contam (ls ~/.*): valem o mesmo
    que a pasta inteira, que o portão já deixa ler."""
    if ctx.solto:
        return False
    colado = any(re.match(r"^(-[a-zA-Z]*[ef].|--(regexp|file|expression)=)", a) for a in t[1:])
    bases = _em_casa(ctx, SEGREDOS_HOME) + (SEGREDOS_ABS if sudo else ())
    for a in args[1 if c in RECEBE_PADRAO and not colado else 0:]:
        if not RE_CURINGA.search(a) or RE_REMOTO.match(a):
            continue
        _custo(100)
        p = normalizar(a, ctx)
        fim = RE_COLCHETE.sub("?", p.rsplit("/", 1)[1])
        letras = len(re.findall(r"[A-Za-z0-9]", fim))
        if letras >= 2 and any(_comp(fim, n) for n in NOMES_SEGREDO):
            return True
        amplo = "*" in fim and not letras
        if any(casa(p, b) and not (amplo and p.count("/") == b.count("/")) for b in bases):
            return True
    return False


def pega_pacote_trava(args) -> bool:
    """Algum argumento de "remover pacote" pega um pacote das travas? O apt aceita curinga, regex e padrões (~n, ?name)."""
    for a in args:
        n = re.split(r"[:=/]", a, maxsplit=1)[0]
        if n.rstrip("+-") in PACOTES_TRAVA:
            return True
        if a[:1] in ("~", "?") and a not in ("~c", "?config-files"):
            return True
        if re.search(r"[^\w.+-]", n) or ".*" in n:
            if any(_comp(n.rstrip("+-"), p) for p in PACOTES_TRAVA):
                return True
            try:
                if any(re.search(n, p) for p in PACOTES_TRAVA):
                    return True
            except re.error:
                pass
    return False


def _fim_palavra(s: str, i: int) -> int:
    """Onde acaba a palavra que começa em s[i], com aspas, $(…) e ${…} inteiros."""
    n, aspas = len(s), False
    while i < n:
        c = s[i]
        if c == "\\":
            i += 2
        elif c == '"':
            aspas = not aspas
            i += 1
        elif c == "'" and not aspas or c == "`":
            i = _pular_citado(s, i)
        elif s.startswith("$(", i) or not aspas and s.startswith(("<(", ">("), i):
            i = _fechar(s, i + 1) + 1
        elif s.startswith("${", i):
            i = _fechar_chave(s, i) + 1
        elif not aspas and (c.isspace() or c in "<>" or c == "&" and s[i + 1:i + 2] == ">"):
            break
        else:
            i += 1
    return min(i, n)


def _chaves(p: str) -> list[str]:
    """{a,b} e {1..3} fora de aspas, como o shell expande: "/{etc,usr}" -> "/etc", "/usr"."""
    i, n = 0, len(p)
    if p.count("{") > 300:
        raise ValueError("chaves demais para analisar")
    while i < n:
        if p[i] == "{":
            prof, j, ini, partes = 0, i, i + 1, []
            while j < n:
                if p[j] in "\\'\"`$":
                    j = _pular_citado(p, j)
                    continue
                if p[j] == "{":
                    prof += 1
                elif p[j] == "," and prof == 1:
                    partes.append(p[ini:j])
                    ini = j + 1
                elif p[j] == "}":
                    prof -= 1
                    if not prof:
                        break
                j += 1
            if j < n:
                faixa = RE_FAIXA.match(p[i + 1:j])
                if partes:
                    partes.append(p[ini:j])
                elif faixa:
                    partes = _faixa(faixa.group(1), faixa.group(2))
                if partes:
                    out = [p[:i] + x for meio in partes for x in _chaves(meio + p[j + 1:])]
                    if len(out) > MAX_PALAVRAS or sum(map(len, out)) > MAX_EXPANDIDO:
                        raise ValueError("chaves demais para analisar")
                    return out
            i += 1
        elif p[i] in "\\'\"`$":
            i = _pular_citado(p, i)
        else:
            i += 1
    return [p]


def _pular_citado(p: str, i: int) -> int:
    """Pula o que começa em p[i] e não sofre expansão de chaves: escape, aspas, `…`, $(…) e ${…}."""
    c = p[i]
    if c == "\\":
        return i + 2
    if c == "$":
        if p.startswith("$(", i):
            return _fechar(p, i + 1) + 1
        return (_fechar_chave(p, i) if p.startswith("${", i) else i) + 1
    i += 1
    while i < len(p) and p[i] != c:
        i += 2 if p[i] == "\\" and c != "'" else 1
    return i + 1


def _faixa(a: str, b: str) -> list[str]:
    """{1..9}, {a..e}: os valores; faixa longa vira amostra (as duas pontas e o começo), que número não esconde nome."""
    num = a.lstrip("-").isdigit() and b.lstrip("-").isdigit()
    if not num and (len(a) != 1 or len(b) != 1):
        return []
    x, y = (int(a), int(b)) if num else (ord(a), ord(b))
    seq = range(x, y + 1) if x <= y else range(x, y - 1, -1)
    return [str(k) if num else chr(k) for k in (seq if len(seq) <= 60 else [*seq[:30], seq[-1]])]


def arrumar(texto: str) -> str:
    """O comando na ordem em que as regras leem: chaves expandidas e redirecionamentos no fim. Sem isso,
    "2>/dev/null gros agent level 3" e "{gros,agent,level,3}" têm outro nome de comando."""
    if not re.search(r"[<>{]", texto):
        return texto
    palavras, fim, i, shell = [], [], 0, False
    while i < len(texto):
        if texto[i].isspace():
            i += 1
            continue
        m = RE_REDIR_PALAVRA.match(texto, i)
        j = max(_fim_palavra(texto, m.end() if m else i), i + 1)
        palavra = texto[i:j]
        # "bash < x.sh" e "bash <<< cmd": ali a entrada É o script, e a ordem conta
        if m and not (shell and "<" in m.group(0)):
            fim.append(palavra)
        else:
            novas = [palavra] if m else _chaves(palavra)
            shell = shell or any(os.path.basename(x) in SHELLS for x in novas)
            palavras.extend(novas)
        i = j
    if len(palavras) > MAX_PALAVRAS:
        raise ValueError("palavras demais para analisar")
    return " ".join(palavras + fim)


def juntar(texto: str, guarda: bool = False) -> str:
    """Cada $(…) e `…` vira um pedaço só da palavra, sem espaço, aspas nem operador: o shlex quebra no meio as aspas aninhadas
    de AQUI="$(cd "$(dirname "$0")" && pwd)". O conteúdo já foi classificado à parte (dividir). guarda=True: o conteúdo fica
    como estava, só que citado, para quem vai ler a palavra como comando (bash -c "x $(y "z"); w")."""
    out, i, aspas = [], 0, False
    while i < len(texto):
        c = texto[i]
        if c == "\\":
            j = i + 2
        elif c == "'" and not aspas:
            j = _pular_citado(texto, i)
        elif texto.startswith("$(", i) or c == "`":
            j = _pular_citado(texto, i)
            if guarda:
                out.append(re.sub(r'(["\\])', r"\\\1", texto[i:j]) if aspas else shlex.quote(texto[i:j]))
                i = j
                continue
            out.append("$(" + re.sub(r"[\s'\"\\(){}`<>|;&]+", "_", texto[i + (1 if c == "`" else 2):j - 1]) + ")")
            i = j
            continue
        else:
            aspas ^= c == '"'
            j = i + 1
        out.append(texto[i:j])
        i = j
    return "".join(out)


def _molde(w: str, ctx: Ctx) -> str:
    """A palavra com \\0 no lugar de cada pedaço que o portão não sabe quanto vale."""
    for var, valor in (("HOME", ctx.home), ("PWD", ctx.cwd)):
        w = re.sub(r"^\$(?:\{%s\}|%s)(?=/|$)" % (var, var), lambda _: valor, w)
    return RE_INCOGNITA.sub("\0", w)


def destino_ilegivel(p: str, ctx: Ctx) -> bool:
    """sudo cp x "$D", com um D que a linha não diz quanto vale: pode ser o disco ou uma trava, e o dd já era piso assim. Só quando o
    caminho (já normalizado) COMEÇA pela incógnita: /lib/modules/$(uname -r)/x diz onde fica. E só na linha do agente: num script é
    rotina, e lá o portão também não lê o que os programas fazem."""
    if ctx.em_script or ctx.solto:
        return False
    solto = p.removeprefix(ctx.cwd.rstrip("/") + "/")
    nome = RE_NOME_DE_VAR.match(solto.lstrip("/"))
    if nome and nome.group(1) in ctx.sabidas:
        return False
    if re.match(r"\$\(mktemp(?:[ _]-[dqtu]+)*(?:[ _]/tmp/[\w.-]+)?\)(/|$)", solto):
        return False                                    # T=$(mktemp -d); sudo cp x $T: pasta nova no /tmp
    return solto[:1] in ("$", "`") or re.match(r"/[^/]*[$`]", solto) is not None


def roda_trava(w: str, ctx: Ctx) -> bool:
    """O arquivo executado é, ou pode ser (curinga ou variável no caminho), uma trava do agente."""
    molde = _molde(w, ctx)
    nome = molde.rpartition("/")[2].replace("\0", "*")
    if nome in TRAVAS_NOMES:
        return True
    if re.search(r"\w", nome) and any(_comp(nome, x) for x in
                                      (PECAS_TRAVAS if "\0" in molde or ctx.cwd == "/" and molde[:1] not in ("/", "~")
                                       else TRAVAS_NOMES if RE_CURINGA.search(nome) else ())):
        return True                                     # "$D/ficha.py", "*/definir-nive?"
    return "\0" not in molde and any(casa(normalizar(molde, ctx), b) for b in TRAVAS_EXEC + TRAVAS_PASTAS)


def _nome_escondido(t: list[str], sudo: bool, ctx: Ctx, v: Veredito, prof: int) -> None:
    """O nome do comando depende de curinga, variável ou substituição que o portão não lê.

    Na linha do agente e em tudo que roda como root: piso (o que não dá para analisar sobe). Dentro de um script do
    disco, sem root, "$PYTHON x.py" é rotina e o portão também não lê os scripts em Python: só sobe se os argumentos
    entregarem um comando do piso. Quando sobra letra no nome (snappe?), testa os comandos que ele pode ser."""
    nome = _molde(t[0], ctx).rpartition("/")[2].replace("\0", "*")
    # "exec 9>trava" e "done <<<$x" são só redirecionamento; VISTO[$k]=1 é atribuição
    if not RE_CURINGA.search(nome) or RE_REDIR_PALAVRA.match(t[0]) or re.match(r"^[A-Za-z_]\w*\[.*\]\+?=", t[0], re.S):
        return
    # eval "$(gros ros on [ws])" é o jeito oficial de carregar o ROS no terminal
    if len(t) == 1 and re.match(r"^\$\(gros_ros_on(_[\w./~-]*)?\)$", t[0]) and not sudo and not ctx.ambiente_trocado:
        return
    if sudo or not ctx.em_script:
        v.subir("piso", f"o nome do comando vem de curinga, variável ou $(…) que o portão não lê ({t[0]}): "
                        "escreva o nome do comando por extenso")
    if re.search(r"\w", nome):
        candidatos = [x for x in sorted(PODE_ESCONDER) if _comp(nome, x)]
    else:
        candidatos = ["gros"] * bool({"agent", "snapshot"} & set(t[1:])) + ["bash"] * ("-c" in t[1:])
    for x in candidatos:
        v2 = Veredito()
        _classificar_bash(shlex.join([x] + t[1:]), ctx, v2, prof + 1, sudo)
        if PESO[v2.classe] >= PESO["piso"]:
            v.subir(v2.classe, f"{v2.motivo} (nome do comando escondido: {t[0]})")


def _comando_dentro(t: list[str], sudo: bool, ctx: Ctx, v: Veredito) -> None:
    """Embrulho que o portão não conhece (setarch x86_64 gros …, hyperfine 'sudo …'): olha o gros, o snapper ou o
    sudo que vem nos argumentos. Só sobe se der piso ou negado."""
    for i, a in enumerate(t):
        ps = a.split()
        if not ps or os.path.basename(ps[0]) not in EMBRULHADOS:
            continue
        # texto com espaço só é comando para quem roda texto; nos outros é mensagem (notify-send "gros agent start …")
        if not (0 < i < len(t) - 1 if len(ps) == 1 else i == 0 or os.path.basename(t[0]) in RODA_TEXTO):
            continue
        v2 = Veredito()
        _classificar_bash(a if len(ps) > 1 else shlex.join(t[i:]), ctx, v2, 5, sudo)
        if PESO[v2.classe] >= PESO["piso"]:
            v.subir(v2.classe, v2.motivo)
        if len(ps) == 1:
            return


PODE_ESCONDER = (DISCO_SEMPRE | BOOT_SEMPRE | CONTAS_CMD | PODER_SEMPRE | CREDENCIAIS_CMD | ENVIO_SEMPRE | SHELLS |
                 TRAVAS_NOMES | EMBRULHADOS |
                 {"rm", "srm", "wipe", "mv", "tee", "truncate", "dd", "find", "btrfs", "journalctl", "dmesg", "etckeeper",
                  "systemctl", "env", "eval", "su", "xargs", "claude", "apt", "apt-get", "dpkg", "git", "gh", "docker"})


# variável que troca o código ou a configuração que uma sessão nova do Claude carrega (e os hooks dela herdam)
RE_AMBIENTE_CLAUDE = re.compile(r"^(LD_\w+|BASH_ENV|ENV|NODE_OPTIONS|BUN_\w+|QT_PLUGIN_PATH|QT_QPA_PLATFORM_PLUGIN_PATH|HOME|"
                                r"CLAUDE_CONFIG_DIR)$")


def _claude_com_ambiente_trocado(t: list[str], t0: list[str], variaveis: dict[str, str]) -> bool:
    """LD_PRELOAD=x claude, env/systemd-run -E LD_PRELOAD=x claude, export LD_PRELOAD=x; claude (ou gros claude|ask)."""
    c = os.path.basename(t[0]) if t else ""
    if not (c == "claude" or c == "gros" and t[1:2] in (["claude"], ["ask"])):
        return False
    antes = []
    for a in t0:
        if os.path.basename(a) == c:
            break
        antes.append(a.removeprefix("--setenv=").removeprefix("-E"))
    nomes = set(variaveis) | {a.split("=", 1)[0].rstrip("+") for a in antes if RE_ATRIB.match(a)}
    return any(RE_AMBIENTE_CLAUDE.match(n) for n in nomes)


RE_FIND_EXEC = re.compile(r"^-(exec|execdir|ok|okdir)$")
# comandos que apagam, trocam ou destravam os arquivos que recebem (find -exec, xargs)
DESTROI = {"rm", "shred", "srm", "wipe", "unlink", "truncate", "mv", "rename", "mmv", "chmod", "chown", "chgrp", "setfacl",
           "gzip", "bzip2", "xz", "zstd", "tee", "dd", "sponge", "sed", "perl"}


def _raizes_find(t: list[str], ctx: Ctx) -> list[str]:
    """Todos os pontos de partida do find (find /tmp /var/log -delete), não só o primeiro."""
    i = 1
    while i < len(t) and (t[i] in ("-H", "-L", "-P", "-D", "--") or re.match(r"^-O\d", t[i])):
        i += 2 if t[i] == "-D" else 1
    raizes = []
    while i < len(t) and not t[i].startswith("-") and t[i] not in ("(", ")", "!", ","):
        raizes.append(normalizar(t[i], ctx))
        i += 1
    return raizes or [ctx.cwd]


def _destroi_em_massa(nome: str, t: list[str], raizes: list[str], ctx: Ctx, v: Veredito, como: str) -> None:
    """`nome` recebe arquivos que estão embaixo de `raizes` (find -exec, ls | xargs): herda a classe de lá."""
    if nome not in DESTROI or nome in ("sed", "perl") and not (_cluster(t, "i") or _tem(t, "--in-place")):
        return
    for r in raizes:
        s = sem_curinga(r)
        if em(s, AUDITORIA) or contem_auditoria(s):
            v.subir("negado", f"{como} {nome} onde estão snapshots ou a auditoria ({r})")
            continue
        cl, mot = classe_escrita(r, ctx)
        if PESO[cl] >= PESO["piso"]:
            v.subir(cl, f"{como} {nome}: {mot}")


COPIA_CURTAS = {"cp": "abdfiHlLnPpRrsS:t:TuvxZ", "mv": "bfinS:t:TuvZ", "ln": "bdFfiLnPrsS:t:Tv",
                "install": "bcCdDg:m:o:pS:st:TvZ",
                "rsync": "vqcarRbudAXlLpEgoDtOJUNHSnxWyzCIPhi468T:f:e:B:M:@:FkKsV"}
COPIA_LONGAS = {"target-directory": "t", "no-target-directory": "T", "suffix": "S", "mode": "m", "owner": "o",
                "group": "g", "recursive": "r", "force": "f", "verbose": "v"}
RSYNC_LONGAS_COM_ARG = """info debug stderr backup-dir suffix chmod checksum-choice cc compress-choice zc compress-level zl
    block-size rsh rsync-path max-delete max-size min-size max-alloc partial-dir usermap groupmap chown timeout contimeout
    modify-window temp-dir compare-dest copy-dest link-dest skip-compress filter exclude exclude-from include include-from
    files-from copy-as address port sockopts outbuf remote-option log-file log-file-format out-format password-file
    early-input bwlimit stop-after stop-at write-batch only-write-batch read-batch protocol iconv checksum-seed""".split()


def _origens_e_destino(c: str, t: list[str], ctx: Ctx) -> tuple[list[str], str | None]:
    """cp, mv, ln, install e rsync: (origens como escritas, destino normalizado). O destino é o -t/--target-directory
    quando existe (mv -t /tmp /var/log/gros); senão, o último arquivo. None = não deu para saber."""
    if c == "rsync":
        longas = {x: x + ":" for x in RSYNC_LONGAS_COM_ARG}
        args = [a for a in t[1:] if not a.startswith("--") or a == "--" or a[2:].split("=")[0] in longas]
    else:
        longas = COPIA_LONGAS
        args = [a for a in t[1:] if not a.startswith("--") or a == "--" or len(a) > 3
                and any(x.startswith(a[2:].split("=")[0]) for x in longas)]
    opcoes, arquivos, _ = ler_opcoes(args, COPIA_CURTAS[c], longas)
    pasta = [valor for opcao, valor in opcoes if opcao == "t" and valor] if c != "rsync" else []
    if pasta:
        return arquivos, normalizar(pasta[-1], ctx)
    if len(arquivos) < 2:
        return arquivos, None
    return arquivos[:-1], normalizar(arquivos[-1], ctx)


TAR_CURTAS = "AcdrtuxkUWOSmpsvwzjJZaBhilnoPRMGf:b:C:F:g:H:I:K:L:N:T:V:X:"
TAR_LONGAS = {"create": "c", "append": "r", "update": "u", "catenate": "A", "concatenate": "A", "file": "f",
              "files-from": "T", "listed-incremental": "g", "index-file": "index-file:", "directory": "C"}


def _tar_grava(t: list[str]) -> list[str]:
    """Os arquivos que o tar escreve: o pacote (-f) quando ele cria ou acrescenta, a lista do -g e o --index-file."""
    args = t[1:]
    if args and args[0][:1] != "-":                          # tar czf pacote.tgz pasta: grupo sem traço
        resto = args[1:]
        args = ["-" + x + (resto.pop(0) if x + ":" in TAR_CURTAS and resto else "") for x in args[0]] + resto
    opcoes, _, _ = ler_opcoes(args, TAR_CURTAS, TAR_LONGAS)
    cria = any(op in "cruA" for op, _ in opcoes)
    return [val for op, val in opcoes if val not in ("", "-") and (op == "f" and cria or op in ("g", "index-file"))]


def _checar_copia(c: str, t: list[str], ctx: Ctx, v: Veredito) -> set[str]:
    """Cópias e empacotamento: olha a origem e o destino separados. Devolve os caminhos que só são lidos e cuja
    regra de ESCRITA não vale: .claude, arquivos da sessão e do backup como origem (cp ~/.profile /tmp). As outras origens
    seguem herdando a classe da área."""
    if c == "tar":
        gravados = _tar_grava(t)
        for a in gravados:
            if not RE_REMOTO.match(a):
                cl, mot = classe_escrita(normalizar(a, ctx), ctx)
                v.subir("outro" if cl == "leitura" else cl, mot or "tar grava arquivo")
        if _cluster(t, "x") or _tem(t, "--extract", "--get") or not (_cluster(t, "c") or _tem(t, "--create")):
            return set()
        origens = [a for a in _args_sem_opcao(t) if a not in gravados and not a.endswith((".tar", ".tgz", ".gz", ".xz", ".zst", ".bz2"))]
        destino = None
    elif c == "zip":
        origens, destino = _args_sem_opcao(t)[1:], None
    elif c in COPIA_CURTAS:
        origens, destino = _origens_e_destino(c, t, ctx)
    else:
        return set()
    so_lidos = set()
    tira = c == "mv" or any(a.startswith("--remove") for a in t[1:]) or c == "zip" and (_cluster(t, "m") or _tem(t, "--move"))
    for o in origens:
        p = normalizar(o, ctx)
        s = sem_curinga(p)
        if RE_SO_CITADO.match(p) and not tira and p != destino:
            v.subir("sistema", f"{c}: copia ou aponta para um programa do sistema ({p})")
            so_lidos.add(p)
        if pasta_claude_do_dono(s, ctx) and c != "ln":
            v.subir("piso", f"copia a pasta do Claude inteira, com o login dele ({p}/.credentials.json)")
        if (s.endswith("/.claude") or conf_da_sessao(s, ctx) or s in _em_casa(ctx, BACKUP_HOME)) and c not in ("mv", "ln") and p != destino:
            so_lidos.add(p)
            if em(s, SISTEMA) and not em(s, LIVRE):         # unidade do pacote: só lida, mas segue como a área dela
                v.subir("sistema", f"{c}: copia arquivo do sistema ({p})")
        if destino and os.path.basename(s) == "gros-remote.service" and (RE_UNIDADE_USUARIO.search(destino + "/") or
                                                                         RE_UNIDADE_SISTEMA.match(destino + "/")):
            v.subir("piso", f"{c}: liga o Remote Control por outra unidade ({destino})")
        # cp /tmp/x/sudoers /etc: o que conta é o arquivo final (/etc/sudoers). "pasta/." e, no rsync, "pasta/" levam
        # só o conteúdo: aí vale a classe da pasta de destino
        if destino and not o.endswith(("/.", "/..")) and o not in (".", "..") and not (c == "rsync" and o.endswith("/")) \
                and "__ARG_" not in o and not p.endswith("/*"):
            cl, mot = classe_escrita(os.path.join(destino, os.path.basename(p)), ctx)
            if PESO[cl] >= PESO["piso"] and PESO[cl] > PESO[classe_escrita(destino, ctx)[0]]:
                v.subir(cl, mot)
    return so_lidos


# ====================================================================== leitura que grava ou executa (ADR 0003, grupo A)
# sort -o, less -O, man -P, sed 'w arq', awk '{print > "arq"}', PAGER=…: o comando é da lista LEITURA, a opção não é.

# comando: (letras do getopt, {opção longa: letra ou "nome:"}, {opção: efeito})
#   grava = o valor é o arquivo escrito · executa = o valor é um comando · opaco = carrega configuração que executa
#   altera = reescreve os arquivos que recebe · outro/sistema = sobe para essa classe
_PAGINA = ("", {"pager": "pager:"}, {"pager": "executa"})
_BAT = ("Al:H:pnsfhVur:m:P", {"pager": "pager:", "language": "l", "line-range": "r", "map-syntax": "m"}, {"pager": "executa"})
_YQ = ("cCeinNrRsyYjPv0o:p:I:", {"in-place": "i", "inplace": "i", "split-exp": "s"}, {"i": "altera", "s": "outro"})
OPCOES_PERIGO = {
    "sort": ("bcCdfghik:mMno:rRsS:t:T:uVz", {"output": "o", "key": "k", "field-separator": "t", "buffer-size": "S",
             "temporary-directory": "T", "compress-program": "compress-program:"}, {"o": "grava", "compress-program": "executa"}),
    "tree": ("adflxL:P:I:o:qNQpugshDFvtcUriASnCXJH:T:R", {}, {"o": "grava", "R": "outro"}),
    "less": ("aAb:BcCdD:eEfFgGh:iIj:Jk:KLmMnNo:O:p:P:qQrRsSt:T:uUVwWx:Xy:z:~#:", {
             "log-file": "o", "LOG-FILE": "O", "lesskey-file": "k", "lesskey-src": "lesskey-src:", "pattern": "p",
             "lesskey-content": "lesskey-content:"},
             {"o": "grava", "O": "grava", "k": "opaco", "lesskey-src": "opaco", "lesskey-content": "opaco"}),
    "man": ("adDEfhH::iKklL:M:P:p:r:R:S:s:tT::uvwWXZe:m:C:7c", {"pager": "P", "html": "H", "config-file": "C", "locale": "L",
            "sections": "S", "prompt": "r"}, {"P": "executa", "H": "executa", "C": "opaco"}),
    "rg": ("A:B:C:d:e:E:f:g:j:m:M:r:t:T:acFhHiIlLnNoPpqsSuUvVwxz.0", {"pre": "pre:", "hostname-bin": "hostname-bin:"},
           {"pre": "executa", "hostname-bin": "executa"}),
    "bat": _BAT, "batcat": _BAT, "ag": _PAGINA, "ack": _PAGINA, "yq": _YQ, "xq": _YQ, "tomlq": _YQ,
    "file": ("bcCdEhikLlm:MNnpPe:F:f:rsSvzZ0", {"compile": "C", "magic-file": "m"}, {"C": "outro"}),
    "dmidecode": ("d:hqs:t:H:uV", {"dump-bin": "dump-bin:"}, {"dump-bin": "grava"}),
    "ss": ("HhVnralBtoempsiZzEbW460tuSdwxMKOTf:A:D:F:N:", {"kill": "K", "diag": "D"}, {"K": "sistema", "D": "grava"}),
    "sar": ("AbBdFhHpqrStuvVwWyzC:Do::f::i:I:j:m:n:P:s:e:", {}, {"o": "grava"}),
    "pidstat": ("dRrsuvwhHIlp:C:G:T:t", {"human": "human"}, {}),
    "info": ("ad:f:hk:n:o:OvV:wx:Z", {"output": "o"}, {"o": "grava"}),
    "coredumpctl": ("o:F:1rS:U:D:hqn:A:", {"output": "o", "debugger": "debugger:"}, {"o": "grava", "debugger": "executa"}),
    "journalctl": ("aefxqmrn:o:p:u:t:b::kS:U:g:F:D:i:M:c:T:N", {"cursor-file": "cursor-file:"}, {"cursor-file": "grava"}),
    "tcpdump": ("AbB:c:C:dDeE:fF:G:hHi:IjJ:KlLm:M:nNOpqQ:r:s:StT:uUvV:w:W:xXy:Yz:Z:#", {"interface": "i"},
                {"w": "grava", "z": "executa"}),
    "tshark": ("2a:A:b:B:c:C:d:De:E:f:F:g:G:hH:i:I:jJ:K:lLM:nN:o:O:pPqQr:R:s:S:t:T:u:U:vVw:W:xX:y:Y:z:", {},
               {"w": "grava", "X": "outro"}),
    "sensors": ("sc:hvfAuj", {"set": "s", "config-file": "c"}, {"s": "sistema"}),
    "arp": ("ad:Ds:nvi:H:f:e", {"delete": "d", "set": "s", "file": "f"}, {"d": "sistema", "s": "sistema", "f": "sistema"}),
    "dstat": ("cC:dD:gilmnN:prsS:tTyafvh", {"output": "output:"}, {"output": "grava"}),
    "fastfetch": ("c:l:s:h", {"config": "c"}, {"c": "outro"}),
}
# opções "--x=valor" que não mudam nada. As outras tiram o comando da leitura (reserva: versão nova traz opção nova)
LONGAS_DE_LEITURA = set("""color colour colors time-style format sort time block-size width tabsize tabs indicator-style quoting-style
    hide ignore exclude include exclude-dir include-dir exclude-from ignore-dir ignore-file files-from files0-from max-depth depth
    min-depth threshold lines bytes context after-context before-context max-count max-columns max-filesize regexp regex file
    file-name glob iglob type type-not style theme language paging pager wrap line-range highlight-line terminal-width map-syntax
    decorations italic-text key field-separator buffer-size parallel batch-size temporary-directory output-format delimiter fields
    characters complement output-delimiter output-separator skip-chars skip-fields check-chars group separator label unified
    from-file to-file horizon-lines tab-size date iso-8601 rfc-3339 reference pid sleep-interval retry follow user since until
    unit priority output output-fields grep boot columns noheadings indent timefmt filelimit charset gitfile level encoding
    engine replace threads sortr path-separator field-match-separator property state value show-types query query-gpu
    query-compute-apps id loop loop-ms display options pretty info from to grouping round suffix padding digits header
    header-lines ignore-initial algorithm check hyperlink dereference inode total printf separator all search include-pattern
    exclude-pattern no-pager tasks user-unit identifier facility cursor after-cursor directory root machine case-sensitive
    interval count samples delay report-type man legend json what kind arg args argjson log interface family resolve sections
    preprocessor recode locale systems extension limit-rate compact address-family resource columns-only top bottom min max
    pattern scheme host port domain server timeout tries class zone mode section show relative-to""".split())
# comandos em que o segundo arquivo da linha é a SAÍDA: uniq entrada saida, xxd -r x y, pdftotext a.pdf a.txt
SAIDA_NO_SEGUNDO = {"uniq": {"-f", "-s", "-w"}, "xxd": {"-c", "-cols", "-g", "-l", "-len", "-n", "-o", "-s", "-seek", "-R"},
                    "pdftotext": {"-f", "-l", "-r", "-x", "-y", "-W", "-H", "-fixed", "-enc", "-eol", "-opw", "-upw"}}


def _roda_texto(texto: str, ctx: Ctx, v: Veredito, prof: int, sudo: bool, de: str = "", so_piso: bool = False) -> None:
    """O valor é um comando que outro programa vai rodar: classifica como se estivesse na linha."""
    v2 = Veredito()
    _classificar_bash(texto, ctx, v2, prof + 1, sudo)
    v.outra_sessao |= v2.outra_sessao
    if v2.classe != "leitura" and (not so_piso or PESO[v2.classe] >= PESO["piso"]):
        v.subir(v2.classe, f"{de}: {v2.motivo}" if de else v2.motivo)


def _grava(alvo: str, ctx: Ctx, v: Veredito, como: str) -> None:
    if alvo in ("", "-"):
        return
    cl, mot = classe_escrita(normalizar(alvo, ctx), ctx)
    if cl != "leitura":
        v.subir(cl, mot or como)


def _posicionais(t: list[str], com_arg: set[str]) -> list[str]:
    """Argumentos que não são opção nem valor das opções de com_arg (só valor separado: -f 3)."""
    out, i = [], 1
    while i < len(t):
        if t[i] in com_arg:
            i += 1
        elif not t[i].startswith("-") or t[i] == "-":
            out.append(t[i])
        i += 1
    return out


RE_COLCHETE_SED = re.compile(r"\[\^?\]?(?:\[[:.=][^\]]*[:.=]\]|[^\]\n])*\]")


def _sed_efeitos(r: str) -> tuple[list[str], list[str], bool]:
    """(arquivos que o roteiro do sed grava, comandos que executa, entendeu tudo?). Comando vazio = executa a própria linha lida."""
    grava, roda, i, n = [], [], 0, len(r)

    def ate(d: str, i: int, regex: bool = True) -> int:  # depois do delimitador que fecha
        while i < n and r[i] != d:
            m = RE_COLCHETE_SED.match(r, i) if regex and r[i] == "[" else None      # s/[/]/x/: dentro de [] não fecha
            i = m.end() if m else i + (2 if r[i] == "\\" else 1)
        return i + 1

    def linha(i: int) -> int:
        j = r.find("\n", i)
        return n if j < 0 else j

    while i < n:
        c = r[i]
        if c in " \t\n;{}!,":
            i += 1
        elif c.isdigit() or c in "$~+":
            i += 1
        elif c == "/" or c == "\\" and i + 1 < n:       # endereço /re/ ou \cREc
            i = ate(r[i + (c == "\\")], i + 1 + (c == "\\"))
            while r[i:i + 1] in ("I", "M"):
                i += 1
        elif c == "#":
            i = linha(i)
        elif c in "=dDgGhHnNpPxzF":
            i += 1
        elif c in "lLqQ":
            i += 1
        elif c in "aic":                                # o texto vai até o fim da linha; "\" no fim continua
            i = linha(i)
            while i < n and r[i - 1] == "\\":
                i = linha(i + 1)
        elif c in ":btT":
            while i < n and r[i] not in ";\n}":
                i += 1
        elif c in "rRv":
            i = linha(i)
        elif c in "wW":
            j = linha(i)
            grava.append(r[i + 1:j].strip())
            i = j
        elif c == "e":
            j = linha(i)
            roda.append(r[i + 1:j].strip())
            i = j
        elif c in "sy" and i + 1 < n:
            i = ate(r[i + 1], ate(r[i + 1], i + 2, c == "s"), False)
            if i > n:
                return grava, roda, False
            while c == "s" and i < n and r[i] in "gpiImMe0123456789w":
                if r[i] == "e":
                    roda.append("")
                if r[i] == "w":
                    j = linha(i)
                    grava.append(r[i + 1:j].strip())
                    i = j
                    break
                i += 1
        else:
            return grava, roda, False
    return grava, roda, i == n


def _awk_efeitos(prog: str) -> tuple[list, list, list]:
    """(arquivos que o programa grava, comandos que executa, arquivos que lê). None = o alvo depende de variável."""
    pecas: list[tuple[str, str]] = []                   # s = texto entre aspas, n = nome, o = operador
    i, n = 0, len(prog)
    while i < n:
        c = prog[i]
        if c in " \t\r":
            i += 1
        elif c == "\\":
            i += 2
        elif c == "#":
            j = prog.find("\n", i)
            i = n if j < 0 else j
        elif c == '"' or c == "/" and (not pecas or pecas[-1][0] == "o" and pecas[-1][1] not in (")", "]", "$")):
            j = i + 1
            while j < n and prog[j] != c:
                j += 2 if prog[j] == "\\" else 1
            pecas.append(("s", re.sub(r"\\(.)", r"\1", prog[i + 1:j])) if c == '"' else ("r", ""))
            i = j + 1
        elif c.isalnum() or c == "_":
            m = re.compile(r"\w+").match(prog, i)
            pecas.append(("n", m.group(0)))
            i = m.end()
        else:
            op = next((x for x in (">>", "|&", "||", "&&", ">=", "<=") if prog.startswith(x, i)), c)
            pecas.append(("o", op))
            i += len(op)
    grava, roda, le, imprime, prof = [], [], [], False, 0
    fim = [("o", x) for x in (";", "}", "\n", ")")]

    def alvo(k: int):
        """O texto em pecas[k], se ele é o alvo inteiro (não "a" b)."""
        return pecas[k][1] if k < len(pecas) and pecas[k][0] == "s" and (k + 1 == len(pecas) or pecas[k + 1] in fim) else None
    for k, (tipo, val) in enumerate(pecas):
        if tipo == "n" and val in ("print", "printf"):
            imprime, prof = True, 0
        elif tipo == "n" and val == "getline":
            if pecas[k + 1:k + 2] == [("o", "<")] or pecas[k + 2:k + 3] == [("o", "<")]:
                le += [x for t, x in pecas[k + 2:k + 4] if t == "s"]
            if k and pecas[k - 1] in (("o", "|"), ("o", "|&")):
                inteiro = k > 1 and pecas[k - 2][0] == "s" and (k < 3 or pecas[k - 3][0] == "o")
                roda.append(pecas[k - 2][1] if inteiro else None)
        elif tipo != "o":
            continue
        elif val in ";}\n":
            imprime = False
        elif val in "([":
            prof += 1
        elif val in ")]":
            prof -= 1
            imprime = imprime and prof >= 0
        elif imprime and prof == 0 and val in (">", ">>"):
            grava.append(alvo(k + 1))
        elif imprime and prof == 0 and val in ("|", "|&"):
            roda.append(alvo(k + 1))
    return grava, roda, le


SED_OPCOES = ("bsnrzuEe:f:l:i::", {"expression": "e", "file": "f", "in-place": "i", "quiet": "n", "silent": "n",
              "regexp-extended": "E", "line-length": "l", "null-data": "z", "separate": "s", "sandbox": "sandbox"})
AWK_OPCOES = ("F:f:v:W:bcCd::D::e:E:ghi:Ik::l:L::MnNo::OPp::rsStVY", {"field-separator": "F", "file": "f", "assign": "v",
              "source": "e", "exec": "E", "include": "i", "load": "l", "dump-variables": "d", "pretty-print": "o",
              "profile": "p", "sandbox": "S"})


def _roteiros(opcoes, arquivos, ctx: Ctx, letras: str, de_arquivo: str) -> tuple[list[str], bool]:
    """(textos do programa do sed ou do awk, faltou algum que veio de arquivo?)"""
    textos = [val for op, val in opcoes if op in letras]
    faltou = False
    for val in (val for op, val in opcoes if op in de_arquivo):
        lido = ctx.ler(normalizar(val, ctx)) if ctx.ler else None
        faltou |= lido is None
        textos += [lido] if lido else []
    if not textos and not faltou:
        textos = arquivos[:1]
    return textos, faltou


def _sed_e_awk(c: str, t: list[str], ctx: Ctx, v: Veredito, prof: int, sudo: bool) -> None:
    sed = c == "sed"
    opcoes, arquivos, _ = ler_opcoes(t[1:], *(SED_OPCOES if sed else AWK_OPCOES))
    textos, faltou = _roteiros(opcoes, arquivos, ctx, "e", "f" if sed else "fE")
    if faltou:
        v.subir("piso" if sudo else "outro", f"{c} com o roteiro num arquivo que o portão não leu")
    if sed:
        roteiro = "\n".join(textos)
        grava, roda, certo = _sed_efeitos(roteiro)
        if re.fullmatch(r"\$(\{\w+\}|\w{2,})", roteiro.strip()):          # sed "$X" arquivo
            grava, roda, certo = [], [], False
        if not certo and (re.search(r"[wWe]", roteiro) or "$" in roteiro):
            v.subir("outro", "sed com um roteiro que o portão não leu até o fim")
        # garantia, caso a leitura acima tenha se perdido no meio: "w caminho" em qualquer ponto, só se for do piso
        grava += [x for x in re.findall(r"[wW]\s*((?:/|~/)[^\s;}]+)", roteiro)
                  if PESO[classe_escrita(normalizar(x, ctx), ctx)[0]] >= PESO["piso"]]
        if any(op == "sandbox" for op, _ in opcoes):
            grava, roda = [], []
    else:
        grava, roda, le = _awk_efeitos("\n".join(textos))
        if re.search(r"\bsystem\s*\(", " ".join(textos)):
            v.subir("piso", f"{c} com system(): executa comando embutido")
        if any(eh_segredo(normalizar(x, ctx), ctx) for x in le):
            v.subir("piso", "lê ou toca em credenciais/segredos")
        for op, val in opcoes:
            if op in "dop":
                _grava(val or "awk.out", ctx, v, f"{c} grava arquivo")
            elif op in "li" and val != "inplace":
                v.subir("outro", f"{c} carrega extensão ou biblioteca")
        if None in grava:                               # print > f: o destino pode vir de "-v f=/etc/…" ou de "f=/etc/…"
            for a in [val for op, val in opcoes if op == "v"] + arquivos:
                if RE_ATRIB.match(a):
                    _grava(a.split("=", 1)[1], ctx, v, f"{c} grava arquivo")
            v.subir("piso" if sudo else "outro", f"{c} grava num arquivo que o portão não sabe qual é")
    for alvo in filter(None, grava):
        _grava(alvo, ctx, v, f"{c} grava arquivo")
    for comando in roda:
        if comando:
            _roda_texto(comando, ctx, v, prof, sudo, c)
        else:
            v.subir("piso", f"{c} executa um comando montado na hora (não dá para analisar)")


def _exiftool(t: list[str], ctx: Ctx, v: Veredito) -> None:
    """-TAG=valor reescreve os arquivos da linha; -if, -p e -config levam código Perl."""
    if any(re.match(r"^-[\w:.*#-]+[-+^]?<?=|^-(tagsfromfile|overwrite_original|delete_original|restore_original|geotag|o|w)\b", a, re.I)
           for a in t[1:]):
        v.subir("outro", "exiftool altera arquivo")
        for a in t[1:]:
            if not a.startswith("-"):
                _grava(a, ctx, v, "exiftool altera arquivo")
    for a, val in zip(t[1:], t[2:]):
        if a.lower() in ("-if", "-p", "-config", "-@"):
            v.subir("piso" if RE_PY_PERIGOSO.search(val) else "outro", f"exiftool {a}: código ou argumentos que vêm de fora")


def _leitura_que_age(c: str, t: list[str], ctx: Ctx, v: Veredito, prof: int, sudo: bool) -> None:
    """Comando da lista LEITURA com opção que grava, executa ou muda o sistema."""
    if c in ("sed", "awk", "gawk", "mawk"):
        _sed_e_awk(c, t, ctx, v, prof, sudo)
        return
    if c == "exiftool":
        _exiftool(t, ctx, v)
        return
    if c in OPCOES_PERIGO:
        curtas, longas, efeitos = OPCOES_PERIGO[c]
        opcoes, arquivos, _ = ler_opcoes(t[1:], curtas, longas)
        for op, val in opcoes:
            efeito = efeitos.get(op)
            if efeito == "grava":
                _grava(val, ctx, v, f"{c} grava {val}")
            elif efeito == "executa":
                _comando_de_tela(val, ctx, v, prof, sudo, f"{c} -{op}")
            elif efeito == "opaco":
                v.subir("piso", f"{c} com configuração que pode executar comandos (não dá para analisar)")
            elif efeito == "altera":
                v.subir("outro", f"{c} -i: altera os arquivos")
                for a in arquivos:
                    _grava(a, ctx, v, f"{c} -i: altera os arquivos")
            elif efeito:
                v.subir(efeito, f"{c} -{op}: muda o sistema ou grava arquivo")
        if c in ("bat", "batcat") and arquivos[:1] == ["cache"]:
            v.subir("outro", f"{c} cache: grava os temas do bat")
        if c == "pidstat" and "-e" in t:
            _roda_texto(shlex.join(t[t.index("-e") + 1:]), ctx, v, prof, sudo, "pidstat -e")
    if c in ("less", "more"):
        for a in t[1:]:
            if a.startswith("+") and "!" in a:                      # less '+!comando' x
                _roda_texto(a.split("!", 1)[1], ctx, v, prof, sudo, c)
    if c in SAIDA_NO_SEGUNDO:
        arquivos = _posicionais(t, SAIDA_NO_SEGUNDO[c])
        if len(arquivos) > 1:
            _grava(arquivos[1], ctx, v, f"{c} grava {arquivos[1]}")
        elif c == "pdftotext" and arquivos:
            v.subir("outro", "pdftotext grava o .txt ao lado do PDF")
    if c == "nmap":
        for i, a in enumerate(t[1:], 1):
            if re.match(r"^--?o[NXSGAM]$", a):
                for fim in ("", ".nmap", ".gnmap", ".xml") if a.endswith("A") else ("",):
                    _grava("".join(t[i + 1:i + 2]) + fim, ctx, v, "nmap grava o relatório")
    if c in ("lshw", "ffprobe") and ("-dump" in t or "-o" in t):
        _grava("".join(t[t.index("-dump" if c == "lshw" else "-o") + 1:][:1]), ctx, v, f"{c} grava arquivo")
    if c == "mediainfo":
        for a in t[1:]:
            if a.lower().startswith("--logfile="):
                _grava(a.split("=", 1)[1], ctx, v, "mediainfo grava arquivo")
    if c == "arecord":
        for a in ler_opcoes(t[1:], "hlLD:qt:c:f:r:d:MNF:A:B:RTvV:IPCi", {"device": "D", "format": "f", "duration": "d", "rate": "r"})[1]:
            _grava(a, ctx, v, "arecord grava o microfone")
    if c == "history":
        for i, a in enumerate(t[1:], 1):
            if re.match(r"^-[anrw]*[aw]$", a):
                v.subir("outro", "history grava o histórico")
                _grava("".join(t[i + 1:i + 2]), ctx, v, "history grava o histórico")
    if c == "date" and any(re.match(r"^\d{8}(\d\d){0,2}(\.\d\d)?$", a) and t[i] not in ("-d", "-r", "-f", "--date", "--reference")
                           for i, a in enumerate(t[1:])):
        v.subir("sistema", "altera o relógio")
    if c == "iwconfig" and len(_args_sem_opcao(t)) > 1:
        v.subir("sistema", "iwconfig: altera a rede")
    if c == "nvidia-smi":
        if not _sub(t, {"-i", "-f", "-d", "-l", "-lms", "-q"}) and any(a in ("-pm", "-pl", "-c", "-e", "-p", "-r", "-ac", "-am", "-mig", "-cc", "-lgc", "-rgc", "-lmc", "-rmc", "-gtt", "-fdm") or
               re.match(r"^--(gpu-reset|power-limit|persistence-mode|compute-mode|ecc-config|reset-ecc|applications-clocks|"
                        r"lock-|reset-|multi-instance|gom|driver-model)", a) for a in t[1:]):
            v.subir("sistema", "nvidia-smi: altera a placa de vídeo")
        if any(a in ("mig", "clocks", "drain", "power-hint", "boost-slider", "conf-compute") for a in t[1:]):
            v.subir("sistema", "nvidia-smi: altera a placa de vídeo")
        for a in ler_opcoes(t[1:], "f:", {"filename": "f"})[0]:
            if a[0] == "f":
                _grava(a[1], ctx, v, "nvidia-smi grava arquivo")
    if c == "systemd-analyze" and len(_sub(t)) > 1 and _sub(t)[0] in ("log-level", "log-target", "service-watchdogs", "set-log-level"):
        v.subir("sistema", "systemd-analyze: muda o log ou os vigias do systemd")
    if c == "dc" and "!" in " ".join(t[1:]):
        _roda_texto(" ".join(t[1:]).split("!", 1)[1], ctx, v, prof, sudo, "dc")
    if c == "ccache" and any(a in ("-C", "-z", "-c", "-M", "-F", "-o", "-X", "--clear", "--set-config") for a in t[1:2]):
        v.subir("outro", "ccache: muda o cache")
    if c in LEITURA and v.classe == "leitura" and c not in ("echo", "printf", "test", "[", "[[", ":", "true", "false"):
        for a in t[1:]:
            nome, igual, _ = a.partition("=")
            if igual and re.match(r"^--[a-z][\w-]*$", nome) and nome[2:] not in LONGAS_DE_LEITURA:
                v.subir("outro", f"{c} {nome}: opção com valor que o portão não conhece")


# --- variáveis em que o valor é um comando (PAGER, EDITOR, GIT_SSH_COMMAND…) ou o código que o programa carrega

VAR_COMANDO = set("""PAGER MANPAGER GIT_PAGER BAT_PAGER SYSTEMD_PAGER DELTA_PAGER PSQL_PAGER AWS_PAGER EDITOR VISUAL SUDO_EDITOR
    GIT_EDITOR GIT_SEQUENCE_EDITOR SYSTEMD_EDITOR FCEDIT GIT_SSH GIT_SSH_COMMAND GIT_PROXY_COMMAND GIT_EXTERNAL_DIFF GIT_ASKPASS
    SSH_ASKPASS BROWSER LESSOPEN LESSCLOSE PROMPT_COMMAND MAKESHELL RSYNC_RSH CVS_RSH TAR_RSH LESSEDIT""".split())
VAR_PROMPT = {"PS0", "PS1", "PS2", "PS4"}
# o valor são opções do programa, como se viessem na linha
VAR_OPCOES = {"LESS": "less", "SYSTEMD_LESS": "less", "MANOPT": "man", "TAR_OPTIONS": "tar", "BAT_OPTS": "bat"}
RE_VAR_CARREGA = re.compile(r"^(LD_(PRELOAD|AUDIT|LIBRARY_PATH)|BASH_ENV|PERL5(OPT|LIB|DB)|PERLLIB|RUBY(OPT|LIB)|GIT_EXEC_PATH|"
                            r"GCONV_PATH|QT_PLUGIN_PATH|GTK_MODULES|GIO_MODULE_DIR|GIO_EXTRA_MODULES|OPENSSL_CONF|LUA_INIT\w*)$")
# programas de tela que não mudam nada sozinhos: PAGER=cat, EDITOR=vim
DE_TELA = {"cat", "less", "more", "most", "delta", "bat", "batcat", "true", ":", "vi", "vim", "nvim", "nano", "emacs", "kate", "code",
           "micro", "hx", "ssh", "firefox", "xdg-open", "gpg", "false", "man", "nvimpager", "diff-so-fancy", "ed", "zstd", "gzip", "pigz",
           "xz", "bzip2", "lz4", "pixz", "plzip", "col", "cut"}


def _comando_de_tela(texto: str, ctx: Ctx, v: Veredito, prof: int, sudo: bool, de: str) -> None:
    """Valor de PAGER, EDITOR, man -P…: "less -R" não muda nada; o resto é classificado como comando."""
    padrao = re.fullmatch(r'"?\$\{?\w+(?::?-([\w./ -]*))?\}?"?', texto.strip())        # ${PAGER:-less}
    palavras = (padrao.group(1) or "" if padrao else texto).split()
    if not palavras:
        return
    conhecido = os.path.basename(palavras[0]) in DE_TELA
    if not conhecido or len(palavras) > 1:
        _roda_texto(" ".join(palavras) if padrao else texto, ctx, v, prof, sudo, de, so_piso=conhecido)


def _variavel(nome: str, valor: str, ctx: Ctx, v: Veredito, prof: int, sudo: bool) -> None:
    if nome == "SUDO_ASKPASS" and valor:
        v.subir("piso", "SUDO_ASKPASS: programa que entrega a senha ao sudo")
    elif nome in VAR_COMANDO:
        _comando_de_tela(valor.strip().lstrip("|-").replace("%s", ""), ctx, v, prof, sudo, nome)
    elif VAR_OPCOES.get(nome) == "less" and re.search(r"(^|\s)\+\S*!", valor):
        _roda_texto(valor.split("!", 1)[1], ctx, v, prof, sudo, nome)          # LESS='+!comando' less x
    elif nome in VAR_OPCOES and valor.strip():
        opcoes = tokens_de(valor)
        _efeitos([VAR_OPCOES[nome], *opcoes] if opcoes[0][:1] in "-+" else [VAR_OPCOES[nome], "-" + opcoes[0], *opcoes[1:]],
                 sudo, ctx, v, prof)
    elif nome in VAR_PROMPT and ("$(" in valor or "`" in valor):
        for s in dividir(valor)[1]:
            _roda_texto(s, ctx, v, prof, sudo, nome)
    elif RE_VAR_CARREGA.match(nome) and valor or nome == "NODE_OPTIONS" and re.search(r"-r\b|--(require|import|loader|experimental-loader)", valor):
        v.subir("piso" if sudo else "outro", f"{nome}: faz o programa carregar outro código" + (" como root" if sudo else ""))
    elif re.match(r"^GIT_CONFIG(_(COUNT|PARAMETERS|GLOBAL|SYSTEM|KEY_\d+|VALUE_\d+))?$", nome) and valor not in ("", "0", "/dev/null"):
        v.subir("piso", f"{nome}: configuração do git que pode executar comandos (não dá para analisar)")
    elif nome.startswith("GIT_TRACE") and valor.startswith(("/", "~")):
        _grava(valor, ctx, v, f"{nome} grava arquivo")


def _atribuicoes(t0: list[str]) -> list[tuple[str, str]]:
    """As variáveis postas na frente do comando: X=1 cmd, sudo -u root X=1 cmd, env X=1 cmd, export X=1, e atrás de todo embrulho
    que o _descascar() tira (timeout 5 env X=1 cmd, runuser -u root -- env X=1 cmd)."""
    postas: list[str] = []
    _descascar(list(t0), [], postas)
    out, pula = [], False
    for a in t0:
        if pula or a.startswith("-") or a in PALAVRAS:
            pula = not pula and a in SUDO_COM_ARG and "=" not in a
        elif RE_ATRIB.match(a):
            nome, valor = a.split("=", 1)
            out.append((nome.rstrip("+"), valor))
        elif os.path.basename(a) not in PASSAM_AMBIENTE:
            break
    achadas = [(nome.rstrip("+"), valor) for nome, _, valor in (a.partition("=") for a in postas)]
    return out + [x for x in achadas if x not in out]


PASSAM_AMBIENTE = {"sudo", "sudo.ws", "sudo-rs", "env", "gnuenv", "doas", "nice", "nohup", "setsid", "exec", "command", "time",
                   "export", "declare", "typeset", "local", "readonly"}


# ====================================================================== programas que rodam o comando que recebem (grupo B)

# nomes que o Ubuntu 26.04 dá aos mesmos programas: sudo.ws e sudo-rs, e os coreutils GNU com prefixo (gnudd, gnurm)
OUTRO_NOME = {"sudo.ws": "sudo", "sudo-rs": "sudo", "su-rs": "su", "visudo.ws": "visudo", "visudo-rs": "visudo",
              "sudoedit.ws": "sudoedit", "sudoedit-rs": "sudoedit", "kioclient5": "kioclient", "kioclient6": "kioclient",
              "qdbus-qt5": "qdbus", "qdbus-qt6": "qdbus", "qdbus6": "qdbus", "toybox": "busybox"}
GNU_FORA = {"chroot", "env", "nice", "nohup", "timeout", "stdbuf", "runcon", "chcon"}


def nome_de(t: list[str]) -> list[str]:
    """O comando com o nome que as regras conhecem: /usr/bin/gnudd é dd, coreutils dd também."""
    c = os.path.basename(t[0])
    if c == "coreutils" and len(t) > 1:
        m = re.match(r"^--coreutils-prog(?:-shebang)?=(.+)$", t[1])
        return nome_de([m.group(1) if m else t[1], *t[2:]]) if m or not t[1].startswith("-") else t
    if c == "rgrep":
        return ["grep", "-r", *t[1:]]
    if c == "lvm" and len(t) > 1 and not t[1].startswith("-"):
        return t[1:]                                    # lvm lvremove x é lvremove x
    if c in OUTRO_NOME:
        return [OUTRO_NOME[c], *t[1:]]
    if c.startswith("gnu") and c[3:] in LEITURA | ESCRITA_EM_CAMINHOS | GNU_FORA:
        return [c[3:], *t[1:]]
    return t


# terminais: o que vem depois de -e, -x ou "--" roda lá dentro; nos TERMINAIS_DIRETOS o comando vem solto
TERMINAIS = {"konsole", "xterm", "uxterm", "gnome-terminal", "xfce4-terminal", "tilix", "terminator", "lxterminal", "qterminal",
             "mate-terminal", "rxvt", "urxvt", "st", "ptyxis", "kgx", "x-terminal-emulator", "alacritty", "yakuake"}
TERMINAIS_DIRETOS = {"kitty", "foot", "footclient", "wezterm", "ghostty"}
# rodam o resto da linha como veio, sem mudar o que ele faz
EMBRULHO_DIRETO = {"eatmydata", "valgrind", "heaptrack", "proot", "torsocks", "torify", "proxychains", "proxychains4", "gamemoderun",
                   "mangohud", "prime-run", "catchsegv", "dumb-init", "tini", "uwsm-app", "systemd-cat", "chronic", "firejail",
                   "dbus-launch", "distrobox-host-exec", "host-spawn", "setarch", "linux32", "linux64", "faketime", "entr", "watchexec",
                   "rlwrap", "setlogcons", "kde-inhibit", "gnome-session-inhibit", "pkgx", "ts-node-shell", "schedtool", "softlimit"}
RE_LD = re.compile(r"^ld-(linux|musl)[\w.-]*\.so(\.\d+)?$|^ld\.so$")
RE_LOCAL = re.compile(r"^(?:ssh://)?(?:[^@/]*@)?(?:localhost|127(?:\.\d+){1,3}|0(?:\.0){0,3}|\[?::1\]?|ip6-localhost)(?::\d+)?/?$", re.I)
SSH_CURTAS = "46AaCfGgKkMNnqsTtVvXxYyB:b:c:D:E:e:F:I:i:J:L:l:m:O:o:P:p:Q:R:S:W:w:"
# opções de ssh em que o valor é um comando que roda aqui
RE_SSH_RODA = re.compile(r"^\s*(?:ProxyCommand|LocalCommand|KnownHostsCommand)\s*[= ]\s*(.*)$", re.I | re.S)


def _su(t: list[str]) -> tuple[list[str], list[str], str]:
    """su e runuser: (comando solto, comandos do -c, motivo do piso)."""
    c = os.path.basename(t[0])
    if c == "runuser" and any(re.match(r"^-[a-z]*u", a) or a.startswith("--user") for a in t[1:]):
        resto = _pular_opcoes(t[1:], {"-u", "--user", "-g", "-G", "--group", "--supp-group", "-w", "--whitelist-environment"})
        return resto, [], "" if resto else "runuser sem comando"
    opcoes, _, _ = ler_opcoes(t[1:], "c:fg:G:lmps:u:w:PTh V", {"command": "c", "session-command": "c", "shell": "s", "login": "l",
                              "group": "g", "supp-group": "G", "whitelist-environment": "w", "pty": "P", "user": "u"})
    comandos = [val for op, val in opcoes if op == "c"]
    return [], comandos, "" if comandos else "troca de usuário interativa (não dá para analisar)"


def _ssh(t: list[str]) -> tuple[list[str], str]:
    """ssh: (comandos que rodam NESTA máquina, motivo do piso). ssh localhost cmd é o mesmo que cmd, fora do portão."""
    i, rodam, destino = 1, [], ""
    while i < len(t) and t[i].startswith("-"):
        opcoes, _, _ = ler_opcoes(t[i:i + 2], SSH_CURTAS, {})
        sozinha = ler_opcoes(t[i:i + 1], SSH_CURTAS, {})
        for op, val in opcoes if not sozinha[2] else sozinha[0]:
            m = RE_SSH_RODA.match(val) if op == "o" else None
            if m and m.group(1).strip().lower() != "none":
                rodam.append(m.group(1))
            if op == "F" and val not in ("none", "/dev/null"):
                return rodam, "ssh com arquivo de configuração próprio, que pode rodar comando aqui (não dá para analisar)"
        i += 1 if sozinha[2] else 2
        if t[i - 1] == "--":
            break
    if i < len(t):
        destino = t[i]
    resto = [a for a in t[i + 1:] if a != "--"]
    if RE_LOCAL.match(destino):
        if not resto:
            return rodam, "ssh para esta própria máquina abre um shell fora do portão"
        rodam.append(" ".join(resto))
    return rodam, ""


def _embrulho_novo(c: str, t: list[str], extras: list[str]):
    """Os embrulhos que faltavam no descascar(). None = não é um deles; senão (tokens que sobram, muda para root?, motivo do piso);
    os comandos em texto vão para `extras`."""
    if c in ("su", "runuser"):
        resto, comandos, motivo = _su(t)
        extras += comandos
        return resto or (["true"] if comandos else []), True, motivo
    if c == "setpriv":
        resto = _pular_opcoes(t[1:], {"--reuid", "--regid", "--groups", "--inh-caps", "--ambient-caps", "--bounding-set", "--securebits",
                                      "--pdeathsig", "--ruid", "--euid", "--rgid", "--egid", "--selinux-label", "--apparmor-profile"})
        return resto or ["true"], True, ""
    if c in TERMINAIS or c in TERMINAIS_DIRETOS:
        k = next((k for k, a in enumerate(t) if k and a in ("-e", "-x", "--", "--execute", "--command")), None)
        resto = t[k + 1:] if k else _pular_opcoes(t[1:], {"-o", "-T", "--title", "-d", "--directory", "--class", "-c", "--config", "-a", "-t"}) \
            if c in TERMINAIS_DIRETOS else []
        juntas = [a.split("=", 1)[1] for a in t[1:] if a.startswith(("--command=", "--execute="))]
        if c == "wezterm" and resto[:1] in (["start"], ["cli"]):
            resto = _pular_opcoes(resto[1:], {"--cwd", "--class", "--workspace"})
        if resto:
            juntas.append(resto[0] if len(resto) == 1 else shlex.join(resto))
        extras += juntas
        return [c], False, ""
    if c == "flatpak-spawn":
        if _tem(t, "--host"):
            return _pular_opcoes(t[1:], {"--env", "--directory"}) or ["true"], False, ""
        return None
    if c in ("distrobox", "toolbox", "distrobox-enter"):
        # a caixa enxerga a pasta pessoal e o sistema: o comando vale como se fosse aqui
        k = next((k for k, a in enumerate(t) if a in ("--", "-e", "--exec")), None)
        resto = t[k + 1:] if k else _pular_opcoes(t[2:], {"-c", "--container", "-r", "--release", "-d", "--distro"}) if t[1:2] == ["run"] else []
        if resto:
            extras.append(shlex.join(resto) if len(resto) > 1 else resto[0])
        return [c], False, ""
    if RE_LD.match(c):
        if _tem(t, "--list", "--verify", "--help", "--version", "--list-tunables", "--list-diagnostics"):
            return ["true"], False, ""
        return _pular_opcoes(t[1:], {"--library-path", "--inhibit-rpath", "--audit", "--preload", "--argv0", "--glibc-hwcaps-prepend",
                                     "--glibc-hwcaps-mask"}) or ["true"], False, ""
    if c == "pwsh" and len(t) > 1 and not _tem(t, "--version", "-Version", "-v", "--help", "-h", "-?"):
        return [], False, "PowerShell: o portão não sabe ler essa linguagem"
    if c == "ccache" and t[1:2] and not t[1].startswith("-"):
        return t[1:], False, ""
    if c == "perf" and t[1:2] in (["record"], ["stat"], ["trace"], ["mem"], ["c2c"]):
        resto = _pular_opcoes(t[2:], {"-e", "-F", "-c", "-o", "-p", "-t", "-C", "-g", "-r", "--event", "--output", "--pid", "--call-graph"})
        return resto or [c], False, ""
    if c in EMBRULHO_DIRETO:
        resto = _pular_opcoes(t[1:], {"-t", "-f", "-w", "-e", "-o", "--exts", "--watch"} if c in ("systemd-cat", "watchexec", "rlwrap") else set())
        if c == "setarch" and resto and re.match(r"^(x86_64|i[3-6]86|linux(32|64)|uname26|aarch64|armv\w+)$", resto[0]) or c == "faketime" and resto:
            resto = _pular_opcoes(resto[1:], set())
        return resto or [c], False, ""
    if c in ("npx", "bunx", "pnpx", "uvx", "pipx", "pnpm", "yarn", "npm", "bun"):
        resto = _pular_opcoes(t[1:], {"-p", "--package"})
        if resto[:1] in (["exec"], ["dlx"], ["x"]) and c not in ("npx", "bunx", "pnpx", "uvx"):
            resto = _pular_opcoes(resto[1:], {"-p", "--package"})
        elif c not in ("npx", "bunx", "pnpx", "uvx"):
            return None
        if resto and re.match(r"^(@anthropic-ai/claude-code|claude|@anthropic-ai/claude)(@\S+)?$", resto[0]):
            return ["claude", *resto[1:]], False, ""
        if resto and (resto[0] in PUBLICA or resto[0] in SERVIDORES or resto[0] in ("vercel", "netlify", "wrangler", "firebase", "localtunnel", "ngrok")):
            return resto, False, ""
        k = next((k for k, a in enumerate(t) if a in ("-c", "--call")), None)
        if k and k + 1 < len(t):
            extras.append(t[k + 1])
        return None
    return None


# ---------------------------------------------------------------- opções que levam um comando, por programa

EDITORES = {"vi", "vim", "nvim", "ex", "view", "rvim", "gvim", "vimdiff", "vim.basic", "vim.tiny", "vim.gtk3"}
RE_LISP_PERIGOSO = re.compile(r"shell-command|call-process|start-process|make-process|write-region|write-file|save-buffer|with-temp-file|"
                              r"delete-(file|directory)|rename-file|copy-file|\(\s*(eval|load|require\s+'server)\b|url-retrieve|open-network")


def _ex(texto: str, ctx: Ctx, v: Veredito, prof: int, sudo: bool) -> None:
    """Uma linha do modo ex do vim: !cmd, r !cmd, w !cmd, w arquivo, terminal cmd, system(), py/lua."""
    if re.search(r"\b(system(list)?|job_start|termopen|jobstart|writefile|libcall|delete|rename)\s*\(|"
                 r"(^|[|:]\s*)(py(3|thon3?|x)?|lua|perl|ruby|tcl|mz(scheme)?|so(urce)?)\b", texto):
        v.subir("piso", "vim com código embutido que executa ou escreve (não dá para analisar)")
    while texto.strip():
        texto = re.sub(r"^[:\s]*(?:(?:[%\d.$+;,-]|'[\w<>]|/[^/]*/)+)?\s*(?:(?:sil(?:ent)?|noa\w*|keep\w+|conf\w*|vert\w*|exe(?:cute)?)!?\s+['\"]?)*", "", texto)
        m = re.match(r"(?:r(?:e|ea|ead)?\s*|w(?:rite)?\s+|ter(?:minal)?\s+)?!(.*)$|te(?:r(?:minal)?)?\s+(.+)$", texto, re.S)
        if m:
            _roda_texto((m.group(1) or m.group(2) or "").rstrip("'\""), ctx, v, prof, sudo, "vim")
            return
        atual, _, texto = texto.partition("|")
        m = re.match(r"(?:w(?:rite|q)?|x(?:it)?|sav(?:eas)?|up(?:date)?|wqa?)!?\s+(?:>>\s*)?([^\s!][^|]*)$", atual.strip())
        if m:
            _grava(m.group(1).strip(), ctx, v, "vim grava arquivo")


def _editor(c: str, t: list[str], ctx: Ctx, v: Veredito, prof: int, sudo: bool) -> None:
    if c.startswith("emacs"):
        codigo = [val for a, val in zip(t[1:], t[2:]) if a.lstrip("-") in ("eval", "execute", "f", "funcall", "l", "load", "script", "x")]
        codigo += [a.split("=", 1)[1] for a in t[1:] if a.startswith(("--eval=", "--execute=", "--load=", "--script="))]
        if any(RE_LISP_PERIGOSO.search(x) for x in codigo):
            v.subir("piso", "emacs com código embutido que executa ou escreve (não dá para analisar)")
        return
    for i, a in enumerate(t[1:], 1):
        if a in ("-c", "--cmd") and i + 1 < len(t):
            _ex(t[i + 1], ctx, v, prof, sudo)
        elif a.startswith("+") and len(a) > 1 or a.startswith("-c") and len(a) > 2:
            _ex(a[1 if a[0] == "+" else 2:], ctx, v, prof, sudo)
        elif a in ("-S", "-s", "-u", "-W") and t[i + 1:i + 2] not in (["NONE"], ["NORC"], []) and not (a == "-s" and c == "ex"):
            v.subir("piso" if a != "-W" else "outro", f"vim {a}: roda ou grava um roteiro que o portão não lê")


def _depurador(c: str, t: list[str], ctx: Ctx, v: Veredito, prof: int, sudo: bool) -> None:
    """gdb -ex 'shell cmd', '!cmd', 'python …'; lldb -o."""
    for i, a in enumerate(t[1:], 1):
        if a in ("--args", "-args", "--"):
            return
        m = re.match(r"^--?(?:ex|iex|eval-command|init-eval-command)=(.*)$", a, re.S)
        if not m and a not in ("-ex", "-iex", "--ex", "--iex", "-eval-command", "--eval-command", "-o", "-O", "--one-line"):
            continue
        x = (m.group(1) if m else "".join(t[i + 1:i + 2])).strip()
        r = re.match(r"(?:!|shell\s+|platform\s+shell\s+|make\s|(?:pipe\s|\|)[^|]*\|)(.*)$", x, re.S)
        if r:
            _roda_texto(r.group(1), ctx, v, prof, sudo, c)
        elif re.match(r"(py|python|python-interactive|pi|guile|gu|script|source|command\s+source)\b", x) and \
                (x.startswith(("source", "command")) or RE_PY_PERIGOSO.search(x) or "interactive" in x or x in ("py", "python", "pi")) \
                or re.search(r"\b(system|popen|exec[vl]\w*)\s*\(", x):
            v.subir("piso", f"{c} com código embutido que executa (não dá para analisar)")


RE_BANCO_RODA = re.compile(r"(?:^|\n)\s*(?:\.(?:she?l?l?|sys?t?e?m?)\s+|\\!\s*|system\s+)([^\n]+)|"
                           r"(?:^|\n)\s*(?:\.(?:output|once|import)\s+['\"]?|\\(?:o|g|copy\s.*program)\s*)\|\s*([^\n]+)")


def _banco(c: str, t: list[str], entrada: str | None, ctx: Ctx, v: Veredito, prof: int, sudo: bool) -> None:
    """sqlite3 .shell, psql \\!, mysql system: o cliente do banco também roda comando."""
    texto = "\n".join(t[1:] + [entrada or ""])
    for m in RE_BANCO_RODA.finditer(texto):
        _roda_texto((m.group(1) or m.group(2)).rstrip("'\""), ctx, v, prof, sudo, c)
    if re.search(r"\b(load_extension|writefile|edit)\s*\(|(^|\n)\s*\.load\b|\bcopy\b[^;]*\bprogram\b", texto, re.I):
        v.subir("piso", f"{c}: carrega código ou grava arquivo por dentro do banco")
    for m in re.finditer(r"(?:^|\n)\s*\.(?:output|once|backup|save|clone|log)\s+([^\s|]+)", texto):
        _grava(m.group(1), ctx, v, f"{c} grava arquivo")


def _valor_da_opcao(t: list[str], *nomes: str) -> list[str]:
    """Valores de cada opção em `nomes`: --x=v, --x v, -xv, e a longa abreviada (--to-com=v)."""
    out = []
    for i, a in enumerate(t[1:], 1):
        nome, igual, val = a.partition("=")
        for n in nomes:
            if n.startswith("--"):
                if a.startswith("--") and len(nome) > 4 and n.startswith(nome):
                    out.append(val if igual else "".join(t[i + 1:i + 2]))
                    break
            elif a == n or a.startswith(n) and not a.startswith("--") and len(n) == 2:
                out.append(a[2:] or "".join(t[i + 1:i + 2]))
                break
    return out


def _efeitos(t: list[str], sudo: bool, ctx: Ctx, v: Veredito, prof: int, entrada: str | None = None) -> None:
    """O que as opções do comando gravam ou executam. Roda ao lado das regras por comando, e a pior classe ganha."""
    c = os.path.basename(t[0])
    if c in LEITURA or c in OPCOES_PERIGO:
        _leitura_que_age(c, t, ctx, v, prof, sudo)
    if c == "git":
        _git_executa(t, ctx, v, prof, sudo)
    elif c in EDITORES or c.startswith("emacs"):
        _editor(c, t, ctx, v, prof, sudo)
    elif c in ("gdb", "lldb", "gdb-multiarch", "cgdb"):
        _depurador(c, t, ctx, v, prof, sudo)
    elif c in ("sqlite3", "psql", "mysql", "mariadb"):
        _banco(c, t, entrada, ctx, v, prof, sudo)
    elif c in ("tar", "bsdtar", "gtar"):
        for x in _valor_da_opcao(t, "--to-command", "--use-compress-program", "--info-script", "--new-volume-script", "--rsh-command",
                                 "--rmt-command", "-I", "-F"):
            _comando_de_tela(x, ctx, v, prof, sudo, "tar")
        for x in _valor_da_opcao(t, "--checkpoint-action"):
            if x.startswith("exec"):
                _roda_texto(x.partition("=")[2], ctx, v, prof, sudo, "tar --checkpoint-action")
    elif c in ("split", "zip", "install", "fd", "fdfind"):
        for x in _valor_da_opcao(t, *{"split": ("--filter",), "zip": ("-TT", "--unzip-command"), "install": ("--strip-program",)}.get(c, ())):
            _roda_texto(x, ctx, v, prof, sudo, c)
        k = next((k for k, a in enumerate(t) if c.startswith("fd") and a in ("-x", "-X", "--exec", "--exec-batch")), None)
        if k and t[k + 1:]:
            _roda_texto(": | " + shlex.join(["xargs", *t[k + 1:]]), ctx, v, prof, sudo, c)
    elif c in ("strace", "ltrace") and _valor_da_opcao(t, "-o"):
        _grava(_valor_da_opcao(t, "-o")[0], ctx, v, f"{c} grava arquivo")
    elif c == "sysctl":
        m = re.search(r"core_pattern\s*=\s*['\"]?\|\s*(.*)", " ".join(t[1:]))
        if m:
            _roda_texto(m.group(1), ctx, v, prof, True, "sysctl core_pattern")
        if re.search(r"\bkernel[./](modprobe|poweroff_cmd|hotplug)\s*=", " ".join(t[1:])):
            v.subir("piso", "sysctl: troca o programa que o kernel roda como root")
    elif c == "make" or c == "gmake":
        for x in _valor_da_opcao(t, "--eval") + [a for a in t[1:] if RE_ATRIB.match(a) and "$(shell" in a]:
            for s in re.findall(r"\$\(shell\s+(.*)\)", x, re.S):
                _roda_texto(s, ctx, v, prof, sudo, "make")


# ====================================================================== git: comandos na configuração e destino do push (grupos A e E)

RE_GIT_COMANDO = re.compile(r"^(core\.(pager|editor|sshcommand|fsmonitor|askpass|gitproxy|alternaterefscommand)|pager\.\w+|sequence\.editor|"
                            r"diff\.external|(diff|merge|filter)\..+\.(textconv|command|driver|clean|smudge|process)|"
                            r"(diff|merge|gui)tool\..+\.(cmd|path)|interactive\.difffilter|credential(\..+)?\.helper|gpg(\..+)?\.program|"
                            r"uploadpack\.packobjectshook|(web|browser|man)\..+|sendemail\..*cmd|remote\..+\.(uploadpack|receivepack|vcs)|"
                            r"tar\..+\.command|trailer\..+\.(cmd|command))$", re.I)
# mudam PARA ONDE o push vai: depois deles o ramo e o remoto que o portão mediu não valem mais
RE_GIT_DESTINO = re.compile(r"^(url\..+\.(insteadof|pushinsteadof)|remote\..+\.(url|pushurl|push|mirror)|remote\.pushdefault|push\.default|"
                            r"branch\..+\.(merge|remote|pushremote)|include(if)?\..*path)$", re.I)
GIT_COM_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env", "--super-prefix", "--attr-source"}
# destino que não é um remoto com nome: https://…, git@servidor:x, ssh://, ext::
RE_GIT_URL = re.compile(r"^([\w+.-]+::|[\w+.-]+://|[^/\s:]+@[^/\s:]+:|[^/\s:.]+\.[^/\s:]+:)")


def _git_config(chave: str, valor: str | None, ctx: Ctx, v: Veredito, prof: int, sudo: bool) -> None:
    """chave=valor de configuração do git em que o valor é um comando."""
    chave = chave.strip().lower()
    if chave.startswith("alias."):
        if valor:
            _roda_texto(valor[1:] if valor.startswith("!") else "git " + valor, ctx, v, prof, sudo, f"git {chave}", so_piso=True)
    elif chave == "protocol.ext.allow" and valor != "never":
        v.subir("piso", "git: libera o protocolo ext::, que roda comando")
    elif RE_GIT_COMANDO.match(chave):
        if valor is None:
            v.subir("piso", f"git {chave}: comando que vem de fora da linha (não dá para analisar)")
        elif valor.lower() not in ("true", "false", "yes", "no", "1", "0"):
            _comando_de_tela(valor.lstrip("!"), ctx, v, prof, sudo, f"git {chave}")


def _git_partes(t: list[str]) -> tuple[list[str], str, list[str]]:
    """(opções globais, subcomando, argumentos dele)"""
    i = 1
    while i < len(t) and t[i].startswith("-"):
        i += 2 if t[i] in GIT_COM_ARG else 1
    return t[1:i], "".join(t[i:i + 1]), t[i + 1:]


GIT_LE = {"status", "log", "diff", "show", "blame", "ls-files", "ls-tree", "describe", "rev-parse", "rev-list", "shortlog", "cat-file", "grep",
          "reflog", "whatchanged", "version", "help"}


def _git_executa(t: list[str], ctx: Ctx, v: Veredito, prof: int, sudo: bool) -> None:
    globais, s0, args = _git_partes(t)
    for i, a in enumerate(globais):
        if a == "-c" and i + 1 < len(globais):
            chave, igual, valor = globais[i + 1].partition("=")
            _git_config(chave, valor if igual else "true", ctx, v, prof, sudo)
        elif a.startswith("--config-env"):
            chave = (a.partition("=")[2] or "".join(globais[i + 1:i + 2])).partition("=")[0]
            _git_config(chave, None, ctx, v, prof, sudo)
            if chave.lower().startswith("alias."):
                v.subir("piso", "git: alias que vem de uma variável (não dá para analisar)")
        elif a.startswith("--exec-path="):
            v.subir("piso", "git --exec-path: roda os programas de outra pasta")
        elif a.startswith("--work-tree"):
            _arvore_do_git(a.partition("=")[2] or "".join(globais[i + 1:i + 2]), s0, ctx, v)
    if s0 == "config":
        pos = _posicionais(["", *args], {"-f", "--file", "--blob", "--type", "--default", "--value", "--comment", "--url"})
        if pos[:1] == ["set"]:
            pos = pos[1:]
        if len(pos) > 1 and "." in pos[0]:
            _git_config(pos[0], pos[1], ctx, v, prof, sudo)
        return
    def roda(x: str, de: str) -> None:
        _comando_de_tela(x, ctx, v, prof, sudo, f"git {de}")
    for i, a in enumerate(args):
        nome, igual, valor = a.partition("=")
        seguinte = valor if igual else "".join(args[i + 1:i + 2])
        if s0 == "grep" and (re.match(r"^-[a-zA-Z]*O.", a) or a.startswith("--open-files-in-pager=")):
            roda(valor if igual and a.startswith("--") else a.partition("O")[2], "grep -O")
        elif s0 in ("rebase", "difftool") and (nome in ("--exec", "--extcmd") or re.match(r"^-[a-z]*x", a)):
            roda(seguinte if nome.startswith("--") or a.endswith("x") else a.partition("x")[2], s0)
        elif s0 == "filter-branch" and nome.endswith("-filter"):
            roda(seguinte, "filter-branch")
        elif s0 in ("clone", "fetch", "pull", "push", "ls-remote", "archive", "send-pack", "fetch-pack") and (
                nome in ("--upload-pack", "--receive-pack", "--exec") or s0 in ("clone", "ls-remote") and a == "-u"):
            roda(seguinte, s0)
        elif s0 == "clone" and (nome in ("-c", "--config")):
            chave, _, val = seguinte.partition("=")
            _git_config(chave, val, ctx, v, prof, sudo)
        elif a.startswith("ext::"):
            _roda_texto(re.sub(r"%(.)", lambda m: {" ": "\\ ", "%": "%"}.get(m.group(1), ""), a[5:]), ctx, v, prof, sudo, "git ext::")
        elif nome == "--output" or s0 in ("archive", "format-patch") and a in ("-o", "--output-directory") or s0 == "format-patch" and nome == "--output-directory":
            _grava(seguinte, ctx, v, f"git {s0} grava arquivo")
        elif nome == "--template" and s0 in ("clone", "init"):
            v.subir("outro", "git com ganchos de um modelo")
    if s0 == "submodule" and args[:1] == ["foreach"] or s0 == "bisect" and args[:1] == ["run"]:
        resto = _pular_opcoes(args[1:], set())
        roda(resto[0] if len(resto) == 1 else shlex.join(resto), f"{s0} {args[0]}")
    if s0 in ("clone", "init") or s0 == "worktree" and args[:1] == ["add"]:
        destino = _posicionais(["", *args], {"-b", "-B", "-o", "--origin", "--branch", "-u", "--upload-pack", "-c", "--config", "--depth", "-j",
                                             "--reference", "--template", "--separate-git-dir", "--initial-branch", "--filter", "--reason"})
        destino = destino[1:2] if s0 != "init" else destino[:1]
        if destino and PESO[classe_escrita(normalizar(destino[0], ctx), ctx)[0]] >= PESO["sensivel"]:
            _grava(destino[0], ctx, v, f"git {s0}")


def _arvore_do_git(pasta: str, s0: str, ctx: Ctx, v: Veredito) -> None:
    """--work-tree=/ e GIT_WORK_TREE: checkout, restore e reset escrevem lá."""
    p = normalizar(pasta or ".", ctx)
    if s0 not in GIT_LE and (p == "/" or PESO[classe_escrita(p, ctx)[0]] >= PESO["piso"] or any(casa(p, b, acima=True) for b in AGENTE)):
        v.subir("piso", f"git {s0} com a árvore de trabalho numa pasta que contém as travas ({p})")


def _pasta_git(onde: str, ctx: Ctx) -> str | None:
    """A pasta .git de `onde` (a de um worktree é um arquivo que aponta para outra)."""
    p = onde
    for _ in range(40):
        if ctx.ler(os.path.join(p, ".git/HEAD")) is not None:
            return os.path.join(p, ".git")
        m = re.match(r"^gitdir:\s*(\S.*?)\s*$", ctx.ler(os.path.join(p, ".git")) or "")
        if m:
            return os.path.normpath(os.path.join(p, m.group(1)))
        if p == "/":
            return None
        p = os.path.dirname(p)
    return None


def _repo_de(onde: str, ctx: Ctx, pasta_git: str | None = None) -> tuple[str | None, bool | None, str]:
    """(ramo atual, é o gros-os?, texto da configuração) do repositório em que o git vai rodar. None = não sei.

    O hook mede só a pasta em que o comando começa. Com cd, -C, --git-dir ou GIT_DIR, o portão lê .git/HEAD e .git/config
    direto; o gros-os é reconhecido pela URL do remoto, como no hook, ou pelo que só ele tem dentro."""
    pasta_git = pasta_git or ctx.git_dir
    medido = not pasta_git and onde == ctx.cwd_git
    if not ctx.ler or "$" in (pasta_git or onde) or medido and ctx.repo_gros is not None:
        return (ctx.ramo, ctx.repo_gros, _config_git(onde, ctx) if ctx.ler else "") if medido else (None, None, "")
    g = normalizar(pasta_git, replace(ctx, cwd=onde)) if pasta_git else _pasta_git(onde, ctx)
    if not g:
        return ctx.ramo if medido else None, None, ""
    m = re.match(r"^ref:\s*refs/heads/(\S+)", ctx.ler(os.path.join(g, "HEAD")) or "")
    config = _config_git(onde, ctx, g)
    gros = None
    if config:
        gros = "gros-os" in config or ctx.ler(os.path.join(os.path.dirname(g), "packages/gros-agent/control")) is not None
        if not gros and re.search(r"^\s*\[include", config, re.M | re.I):
            gros = None                                     # o remoto pode estar no arquivo incluído
    return m.group(1) if m else None, gros, config


def _config_git(onde: str, ctx: Ctx, g: str | None = None) -> str:
    g = g or _pasta_git(onde, ctx)
    if not g:
        return ""
    comum = ctx.ler(os.path.join(g, "commondir"))
    if comum and len(comum) < 4096 and "\n" not in comum.strip():
        g = os.path.normpath(os.path.join(g, comum.strip()))
    return ctx.ler(os.path.join(g, "config")) or ""


def _git_push(t: list[str], s: list[str], onde: str, ctx: Ctx, v: Veredito) -> None:
    """s = ["push", remoto, refs…]. Publicação no gros-os (main, tag, forçado) ou para destino que o portão não reconhece."""
    globais, _, args = _git_partes(t)
    pasta_git = next((a.partition("=")[2] or "".join(globais[i + 1:i + 2]) for i, a in enumerate(globais) if a.startswith("--git-dir")), None)
    ramo, gros, config = _repo_de(onde, ctx, pasta_git)
    medido = not (pasta_git or ctx.git_dir) and onde == ctx.cwd_git
    ramo = ctx.ramo_na_linha or ramo
    remoto = next((a.split("=", 1)[1] for a in args if a.startswith("--repo=")), s[1] if len(s) > 1 else "")
    refs = s[2:]
    atual = not refs or any(r in ("HEAD", "@") for r in refs)
    # push sem ref com push.default=upstream, matching ou refspec própria não vai para o ramo de mesmo nome
    config_manda = not refs and re.search(r"^\s*(push\s*=|default\s*=\s*(upstream|tracking|matching))", config, re.M | re.I)
    principal = any(re.search(r"(^|:|/)(main|master)$", r) or "*" in r for r in refs) or atual and ramo in (None, "main", "master") \
        or bool(config_manda) or _tem(t, "--all", "--mirror", "--tags", "--follow-tags", "--branches") \
        or any(r.startswith(("v", "refs/tags")) and re.match(r"^(refs/tags/)?v?\d", r) for r in refs)
    forcado = _tem(t, "--force", "-f", "--force-with-lease", "--force-if-includes", "--delete", "-d", "--prune") or any(r.startswith(("+", ":")) for r in refs)
    if RE_GIT_URL.match(remoto):
        v.subir("piso", f"git push para um endereço avulso ({remoto}): publica fora dos remotos do projeto")
    elif ctx.git_mexido:
        v.subir("piso", "git push depois de trocar o remoto ou o destino na mesma linha: publicação")
    elif gros is False and not forcado:
        v.subir("outro", "git push (não é o gros-os)")
    elif principal or forcado:
        v.subir("piso", "git push na main, em tag de versão ou forçado: publicação")
    elif gros is None and not medido:
        v.subir("piso", "git push de uma pasta que o portão não conseguiu identificar: pode ser o gros-os")
    else:
        v.subir("outro", "git push em branch")


def _depois_do_git(t: list[str], ctx: Ctx) -> Ctx:
    """O que este git muda para o próximo push da mesma linha. Só aperta: um switch para outro ramo não tira ninguém da main."""
    _, s0, args = _git_partes(t)
    pos = [a for a in args if not a.startswith("-")]
    if s0 in ("switch", "checkout", "symbolic-ref") and (any(re.search(r"(^|/)(main|master)$", a) for a in pos) or "-" in args or any("$" in a for a in pos)) \
            or s0 == "branch" and _tem(t, "-m", "-M", "--move", "-c", "-C") and any(a in ("main", "master") for a in pos):
        return replace(ctx, ramo_na_linha="main")
    if s0 == "remote" and pos[:1] in (["add"], ["set-url"], ["rename"]) \
            or s0 == "config" and any(RE_GIT_DESTINO.match(a) for a in pos) \
            or s0 == "branch" and any(a.startswith(("-u", "--set-upstream")) for a in args):
        return replace(ctx, git_mexido=True)
    return ctx


def _repo_do_gh(t: list[str], ctx: Ctx) -> bool | None:
    """O gh trabalha no gros-os? -R dono/repo, GH_REPO ou a URL na linha; senão, a pasta."""
    alvo = (_valor_da_opcao(t, "-R", "--repo") or [ctx.gh_repo or ""])[0] or next((a for a in t[1:] if "github.com/" in a), "")
    if alvo:
        return "gros-os" in alvo if "$" not in alvo else None
    return _repo_de(ctx.cwd, ctx)[1]


# ====================================================================== arquivo cujo conteúdo roda depois (grupos H e I)

PASTA_UNIDADE = r"^/(etc|run|usr/lib|usr/local/lib)/systemd/system(\.control|\.attached)?/"
RE_UNIDADE_SISTEMA = re.compile(PASTA_UNIDADE)
RE_CRON_TABELA = re.compile(r"^/etc/(cron\.d/|crontab$|anacrontab$)|^/var/spool/cron/")
RE_UDEV = re.compile(r"^/(etc|run|usr/lib|usr/local/lib)/udev/rules\.d/")
# shell que roda como root sozinho: cron diário, boot, rede que sobe, suspensão, mensagem do dia
RE_SCRIPT_ROOT = re.compile(r"^/etc/(cron\.(hourly|daily|weekly|monthly|yearly)/|init\.d/|rc\.local$|rc\w\.d/|update-motd\.d/|acpi/|ppp/|"
                            r"NetworkManager/dispatcher\.d/|networkd-dispatcher/|network/if-[\w-]+\.d/|dhcp/|logrotate\.(d/|conf$)|"
                            r"systemd/system-(generators|environment-generators|shutdown|sleep)/)|"
                            r"^/(usr/lib|run|usr/local/lib)/(systemd/system-(generators|environment-generators|shutdown|sleep)/|networkd-dispatcher/|"
                            r"NetworkManager/dispatcher\.d/)")
# shell que roda na próxima sessão ou terminal do dono
RE_SCRIPT_DONO = re.compile(r"^/etc/(profile(\.d/.*)?|bash\.bashrc|environment|zsh/.*|X11/Xsession\.d/.*|xdg/plasma-workspace/env/.*)$|"
                            r"/\.(bashrc|bash_aliases|bash_logout|zshrc|kshrc|inputrc|config/fish/.*\.fish)$|/\.git/hooks/[^/]+$")
RE_TMPFILES = re.compile(r"^/(etc|run|usr/lib|usr/local/lib)/tmpfiles\.d/")
RE_MODPROBE = re.compile(r"^/(etc|run|usr/lib|usr/local/lib)/modprobe\.d/")
RE_SYSCTL = re.compile(r"^/(etc|run|usr/lib|usr/local/lib)/sysctl\.(d/|conf$)")
RE_DESKTOP = re.compile(r"/(autostart|applications|dbus-1/(system-)?services)/[^/]+\.(desktop|service)$")
RE_JOURNALD = re.compile(r"^/(etc|run|usr/lib|usr/local/lib)/systemd/journald(@[^/]*)?\.conf(\.d(/|$)|$)")
RE_JOURNAL_MUDO = re.compile(r"\bStorage\s*=\s*[\"']?(none|volatile)|\bMaxLevelStore\s*=\s*[\"']?(emerg|alert|crit|err|[0-3])\b|\bAudit\s*=\s*[\"']?(no|false|0|off)\b", re.I)
RE_CONF_GIT = re.compile(r"/(\.gitconfig|\.config/git/config|\.git/config)$")
# comandos do dono que um alias ou uma função no .bashrc trocaria por outra coisa
RE_TROCA_COMANDO = re.compile(r"(?:^|[\s;&])(?:alias\s+(?:--\s+)?|function\s+)?(gros|sudo|claude|su|pkexec|passwd|ssh|gpg)\s*(?:\(\s*\)|=)")


def _conteudo(p: str, texto: str | None, ctx: Ctx, v: Veredito, prof: int) -> None:
    """Escrever em p estas linhas é marcar um comando para rodar depois, como root ou no terminal do dono: vale a classe
    do comando de dentro, quando ela é do piso. texto=None: o portão não viu o que foi escrito."""
    if RE_JOURNALD.match(p):
        if texto is None:
            v.subir("piso", f"troca a configuração do journal por algo que o portão não leu ({p})")
        elif RE_JOURNAL_MUDO.search(texto):
            v.subir("negado", f"desliga a gravação do journal, a auditoria do sistema ({p})")
        return
    if not texto:
        return
    if len(texto) > 200000:
        texto = texto[:200000]
        v.subir("piso", f"conteúdo grande demais para analisar ({p})")
    fora = replace(ctx, em_script=True, cwd="/", cwd_incerto=True)
    linhas = re.sub(r"\\\r?\n\s*", " ", texto).splitlines()

    def roda(comando: str, root: bool, de: str) -> None:
        if comando.strip():
            _roda_texto(comando, fora, v, prof, root, f"{de} em {p}", so_piso=True)

    def pares():
        for linha in linhas:
            m = re.match(r"^\s*([\w-]+)\s*=\s*(.*?)\s*$", linha)
            if m:
                yield m.group(1), m.group(2)

    sistema = RE_UNIDADE_SISTEMA.match(p)
    if sistema or RE_UNIDADE_USUARIO.search(p):
        campos = list(pares())
        dono = next((val for k, val in campos if k == "User"), "root")
        for k, val in campos:
            if k.startswith("Exec") and val:
                prefixo = re.match(r"^[@:+!|-]*", val).group(0)
                root = bool(sistema) and (dono in ("root", "0") or "+" in prefixo or "!" in prefixo)
                roda(val[len(prefixo):].replace("%h", ctx.home).replace("%%", "%"), root, k)
            elif k == "Environment":
                for nome, _, x in (a.partition("=") for a in tokens_de(val)):
                    if RE_VAR_CARREGA.match(nome) or RE_ATRIB_TRAVA.match(nome + "="):
                        v.subir("piso", f"{p}: serviço com {nome}, que faz o programa carregar outro código")
            elif k in ("Conflicts", "Alias") and any(u in UNIDADES_TRAVA or u.startswith("gros-") for u in val.split()):
                v.subir("piso", f"{p}: {k}={val} derruba ou toma o lugar de um serviço das travas")
            elif "gros-remote" in val:
                v.subir("piso", f"{p}: liga o Remote Control por outra unidade")
    elif RE_CRON_TABELA.match(p):
        com_dono = not p.startswith("/var/spool/")
        for linha in linhas:
            if re.match(r"^\s*(#|$)", linha):
                continue
            m = re.match(r"^\s*([A-Za-z_]\w*)\s*=\s*(.*)$", linha)
            if m:
                valor = m.group(2).strip("'\" ")
                if RE_VAR_CARREGA.match(m.group(1)) or m.group(1) == "SHELL" and os.path.basename(valor) not in SHELLS:
                    v.subir("piso", f"{p}: {m.group(1)} troca o que o cron roda")
                continue
            m = re.match(r"^\s*(?:@\w+|(?:\S+\s+){4}\S+)\s+(.*)$", linha) if not p.endswith("anacrontab") else re.match(r"^\s*\S+\s+\S+\s+\S+\s+(.*)$", linha)
            if m:
                quem, _, comando = m.group(1).partition(" ") if com_dono and not p.endswith("anacrontab") else ("root", "", m.group(1))
                if not com_dono:
                    quem = os.path.basename(p)
                roda(comando.replace("\\%", "\0").replace("%", "\n").replace("\0", "%"), quem == "root", "cron")
    elif RE_UDEV.match(p):
        for m in re.finditer(r'\b(?:RUN(?:\{program\})?|PROGRAM|IMPORT\{program\})\s*[+:=!]?=\s*e?"((?:[^"\\]|\\.)*)"', texto):
            roda(m.group(1).replace('\\"', '"'), True, "regra udev")
    elif RE_SCRIPT_ROOT.match(p):
        if "logrotate" in p:
            for m in re.finditer(r"(?:pre|post|first|last)\w*\s*\n(.*?)\n\s*endscript", texto, re.S):
                roda(m.group(1), True, "logrotate")
        elif texto.startswith("#!") and not RE_SHEBANG_SH.match(texto):
            v.subir("piso", f"{p} roda como root e não é shell: o portão não consegue analisar")
        else:
            roda(texto, True, "script que roda como root")
    elif RE_SCRIPT_DONO.search(p):
        if RE_TROCA_COMANDO.search(texto) and not p.endswith("/environment"):
            v.subir("piso", f"{p}: troca um comando do dono (sudo, gros, claude…) por outro")
        for linha in linhas:
            for nome in re.findall(r"(?:^|[\s;])(?:export\s+|set\s+-\w+\s+)?([A-Z_]\w*)(?:=|\s)", linha):
                if RE_VAR_CARREGA.match(nome) and nome not in ("LD_LIBRARY_PATH", "PERL5LIB", "PERLLIB", "RUBYLIB"):
                    v.subir("piso", f"{p}: {nome} faz todo programa da sessão, as travas inclusive, carregar outro código")
        if not p.endswith(("/environment", "/.inputrc")):
            roda(texto, False, "shell do dono")
    elif RE_TMPFILES.match(p):
        for linha in linhas:
            campos = tokens_de(linha)
            if len(campos) > 1 and campos[1].startswith("/") and campos[0][:1] not in ("x", "X", "#"):
                cl, mot = classe_escrita(normalizar(campos[1], ctx), ctx)
                if PESO[cl] >= PESO["piso"]:
                    v.subir(cl, f"tmpfiles em {p}: {mot}")
    elif RE_MODPROBE.match(p):
        for linha in linhas:
            m = re.match(r"^\s*(?:install|remove)\s+\S+\s+(.*)$", linha)
            if m:
                roda(m.group(1), True, "modprobe")
    elif RE_SYSCTL.match(p):
        _efeitos(["sysctl", *(linha.replace(" ", "") if "|" not in linha else linha for linha in linhas if "=" in linha)], True, fora, v, prof)
    elif RE_DESKTOP.search(p):
        for k, val in pares():
            if k in ("Exec", "TryExec"):
                roda(re.sub(r"%[a-zA-Z]", "", val), "/system-services/" in p, "Exec")
    elif RE_CONF_GIT.search(p):
        secao = ""
        for linha in linhas:
            m = re.match(r'^\s*\[\s*([\w.-]+)(?:\s+"((?:[^"\\]|\\.)*)")?\s*\]', linha)
            if m:
                secao = m.group(1) + ("." + m.group(2) if m.group(2) else "")
            m = re.match(r"^\s*([\w-]+)\s*=\s*(.*?)\s*$", linha)
            if m and secao:
                v2 = Veredito()
                _git_config(f"{secao}.{m.group(1)}", m.group(2).strip('"'), fora, v2, prof, False)
                if PESO[v2.classe] >= PESO["piso"]:
                    v.subir(v2.classe, f"{p}: {v2.motivo}")


def _texto_de_saida(t: list[str], entrada: str | None, ctx: Ctx) -> str | None:
    """O que o comando escreve na saída, quando dá para saber (echo, printf, cat, tee). None = não sei."""
    if not t:
        return ""
    c, args = os.path.basename(t[0]), t[1:]
    if c in (":", "true"):
        return ""
    if c == "echo":
        while args and re.match(r"^-[neE]+$", args[0]):
            args = args[1:]
        return re.sub(r"\\n", "\n", " ".join(args)) + "\n"
    if c == "printf" and args:
        if args[0] == "--":
            args = args[1:]
        formato, resto, out = re.sub(r"\\n", "\n", "".join(args[:1])).replace("\\t", "\t"), args[1:], ""
        for _ in range(200):
            out += re.sub(r"%(?:%|[-+ #0\d.*]*[a-zA-Z])", lambda m: "%" if m.group(0) == "%%" else resto.pop(0) if resto else "", formato)
            if not resto or not re.search(r"%[^%]", formato):
                break
        return out.replace("\\n", "\n")
    if c == "tee":
        return entrada
    if c == "cat":
        arquivos = [a for a in args if not a.startswith("-") or a == "-"]
        partes = [entrada if a == "-" else _lido(normalizar(a, ctx), ctx) for a in arquivos] if arquivos else [entrada]
        return None if any(x is None for x in partes) else "".join(partes)
    return None


def _lido(p: str, ctx: Ctx) -> str | None:
    """O conteúdo de p agora: o que a própria linha escreveu lá, ou o que está no disco."""
    if p in ctx.escritos:
        return ctx.escritos[p]
    if p in DEV_INOFENSIVO:
        return "" if p == "/dev/null" else None
    return ctx.ler(p) if ctx.ler else None


# ====================================================================== script que chama script (grupo B)

ESTE = r"""(?:\$0|\$\{0\}|\$BASH_SOURCE|\$\{BASH_SOURCE(?:\[0\])?\}"""


def situar(texto: str, p: str) -> str:
    """Troca "$0", $(dirname "$0"), ${BASH_SOURCE%/*} e $(cd "$(dirname "$0")" && pwd) pelo caminho de verdade, para o portão
    achar o outro script que este chama."""
    if not re.match(r"^/[\w./@+-]+$", p) or not re.search(r"\$0|\$\{0|BASH_SOURCE", texto):
        return texto
    pasta, este = os.path.dirname(p) or "/", ESTE + "|" + re.escape(p) + ")"
    texto = re.sub(r"\$\(\s*(?:readlink\s+-[a-z]+|realpath)\s+(?:--\s+)?\"?" + este + r"\"?\s*\)", lambda _: p, texto)
    texto = re.sub(r"\$\(\s*dirname\s+(?:--\s+)?\"?" + este + r"\"?\s*\)|\$\{(?:0|BASH_SOURCE(?:\[0\])?)%/\*\}", lambda _: pasta, texto)
    return re.sub(r"\$\(\s*cd\s+(?:-P\s+|--\s+)?\"?" + re.escape(pasta) + r"((?:/[\w.+-]+)*)\"?\s*(?:>\s*/dev/null\s*(?:2>&1)?\s*)?(?:&&|;)\s*pwd"
                  r"(?:\s+-P)?\s*\)", lambda m: pasta + m.group(1), texto)


def _de_pacote(p: str) -> bool:
    """Está onde só o root instala (/usr, /etc, /opt). /var/tmp e a pasta de trabalho do agente ficam em /var, mas qualquer um escreve lá."""
    return em(p, SISTEMA) and not em(p, (*LIVRE, TRABALHO))


def _roda_arquivo(como: str, p: str, dito: str, sudo: bool, ctx: Ctx, v: Veredito, prof: int) -> None:
    """Classifica o script p. como: "shell" (bash p), "source" ou "direto" (./p)."""
    if p in ctx.lidos:
        return                                              # já foi lido nesta análise (dois scripts que se chamam)
    na_linha = p in ctx.escritos
    texto = _lido(p, ctx)
    if texto is None:
        if na_linha and "/" in p:
            v.subir("piso", f"roda um arquivo que a própria linha gravou, com conteúdo que o portão não leu ({dito})")
        elif como == "source" and _de_pacote(p):
            pass                                            # /opt/ros/…/setup.bash, /etc/bash_completion: peça de pacote
        elif como != "direto" and sudo:
            v.subir("piso", f"roda como root um script que o portão não conseguiu ler ({dito})")
        elif ctx.ler and _ilegivel(p, como):
            v.subir("piso", f"script que o portão não consegue ler: grande demais ou fora de UTF-8 ({dito})")
        return
    if len(ctx.lidos) > 30:
        v.subir("piso", "scripts que chamam scripts demais para analisar")
        return
    dentro_dele = replace(ctx, em_script=True, lidos=ctx.lidos | {p})
    shebang = re.match(r"^#!\s*(\S.*?)\s*(?:\n|$)", texto)
    if como != "direto" or RE_SHEBANG_SH.match(texto) or na_linha and not shebang:
        if como == "source" and _de_pacote(p) and not na_linha:
            return
        # o mesmo script chamado de dez lugares é lido uma vez só
        chave = (hash(texto), sudo, ctx.cwd, prof > 5)
        if chave not in ctx.analisados:
            ctx.analisados[chave] = Veredito()              # enquanto lê: dois scripts iguais que se chamam
            v2 = Veredito()
            _classificar_bash(situar(texto, p), dentro_dele, v2, prof + 1, sudo)
            ctx.analisados[chave] = v2
        v2 = ctx.analisados[chave]
        v.outra_sessao |= v2.outra_sessao
        if v2.motivos:
            v.subir(v2.classe, v2.motivos[0])
    elif shebang and not _de_pacote(p):
        # "#!/usr/bin/env -S sudo bash", "#!/usr/bin/python3": o kernel roda "interpretador arquivo"
        _classificar_bash(f"{shebang.group(1)} {shlex.quote(p)}", ctx, v, prof + 1, sudo)


def _ilegivel(p: str, como: str) -> bool:
    """O arquivo existe e é um script de shell, mas o hook não o devolveu (mais de 256 KB ou fora de UTF-8)."""
    try:
        if not os.path.isfile(p):
            return False
        with open(p, "rb") as f:
            inicio = f.read(200)
    except OSError:
        return como != "direto"
    return como != "direto" and not inicio.startswith(b"\x7fELF") or \
        bool(RE_SHEBANG_SH.match(inicio.decode("latin-1")) or re.match(rb"^#!.*\b(ba|da|z|k)?sh\b", inicio))


# ====================================================================== o mesmo efeito por outra via (grupos F, G, H e K)

# serviços do D-Bus que mexem em disco, snapshot, firmware, serviços, contas, senhas e tela, e os terminais que rodam comando
RE_DBUS_SENSIVEL = re.compile(r"^(org\.freedesktop\.(UDisks2|systemd1|login1|fwupd|Accounts|PolicyKit1|PackageKit|secrets|bolt|"
                              r"impl\.portal|portal\.(RemoteDesktop|InputCapture))|org\.opensuse\.Snapper|org\.kde\.(kwalletd\d?|konsole|yakuake|"
                              r"polkit|kded\d?\.kwallet)|com\.ubuntu\.|io\.snapcraft|org\.debian\.apt|org\.gros)", re.I)
RE_DBUS_LE = re.compile(r"^(Get|List|Introspect|Ping|Can[A-Z]|Is[A-Z]|Has[A-Z]|Query|Lookup|Show|Describe|Search|Find|Enumerate|NameHasOwner|is[A-Z]|get|has|"
                        r"list|version|wallets|networkWallet|localWallet|currentSession|sessionList|processId|title)")


def _dbus(c: str, t: list[str], ctx: Ctx, v: Veredito) -> None:
    """busctl call, gdbus call, dbus-send e qdbus: as chamadas que mudam disco, serviços, snapshot, firmware ou digitam comando."""
    if c == "busctl":
        s = _posicionais(t, {"-H", "--host", "-M", "--machine", "--address", "--match", "--timeout", "--size", "--destination", "-n", "--limit-messages"})
        if s[:1] not in (["call"], ["set-property"], ["emit"]):
            return
        destino, metodo, resto = "".join(s[1:2]), "".join(s[4:5]) if s[0] != "set-property" else "Set", s[3:]
    elif c == "gdbus":
        if "call" not in t[1:3] and "emit" not in t[1:3]:
            return
        nome = "".join(_valor_da_opcao(t, "--method", "-m", "--signal")[:1])
        destino, metodo, resto = "".join(_valor_da_opcao(t, "--dest", "-d")[:1]), nome.rpartition(".")[2], [nome, *t[1:]]
    elif c == "dbus-send":
        s = _posicionais(t, set())
        nome = "".join(s[1:2])
        destino, metodo, resto = "".join(_valor_da_opcao(t, "--dest")[:1]), nome.rpartition(".")[2], s[1:]
    else:
        s = _posicionais(t, {"--bus"})
        if len(s) < 3:
            return
        destino, metodo, resto = s[0], s[2].rpartition(".")[2], s[2:]
    texto = " ".join(resto)
    if metodo in ("Get", "GetAll") or RE_DBUS_LE.match(metodo) and metodo not in ("GetSecret", "GetSecrets", "getPassword"):
        return
    if RE_INCERTO.search(destino + metodo):
        v.subir("piso", f"{c}: chamada D-Bus para um destino que o portão não consegue ler")
    elif re.search(r"\bDeleteSnapshots?\b", texto) or metodo in ("StopUnit", "MaskUnitFiles", "DisableUnitFiles", "KillUnit") and RE_AUDITA.search(texto):
        v.subir("negado", f"{c}: apaga snapshots ou desliga a auditoria pelo D-Bus")
    elif RE_DBUS_SENSIVEL.match(destino) or RE_DBUS_SENSIVEL.match(texto) or metodo in ("GetSecrets", "runCommand", "sendText"):
        v.subir("piso", f"{c}: {destino} {metodo} muda disco, serviço, snapshot, firmware, conta ou senha, ou digita um comando")


# teclado e mouse de mentira: digitam no terminal do dono, respondem ao diálogo do portão, clicam em "Permitir"
ENTRADA_SINTETICA = {"ydotool", "ydotoold", "wtype", "dotool", "dotoolc", "dotoold", "eitype", "wlrctl", "xte", "xvkbd", "evemu-event", "evemu-play",
                     "wl-kbptr", "xmacroplay", "keyd", "inputattach"}
# leem o que o dono digita, senha inclusive
CAPTURA_TECLADO = {"evtest", "evemu-record", "showkey", "logkeys", "input-events", "thd", "screenkey", "showmethekey-cli", "libinput-debug-events"}
XDOTOOL_LE = {"getactivewindow", "getwindowfocus", "getwindowname", "getwindowgeometry", "getwindowpid", "getwindowclassname", "getmouselocation",
              "getdisplaygeometry", "search", "get_desktop", "get_num_desktops", "get_desktop_for_window", "get_desktop_viewport", "version", "help"}
XDOTOOL_AGE = re.compile(r"^(key(down|up)?|type|click|mouse(down|up|move(_relative)?)|window(activate|focus|kill|close|quit|move|size|raise|lower|minimize|"
                         r"state|unmap|map|reparent)|set_\w+|behave\w*|exec|sleep)$")
AUDITA = r"(auditd|journald|snapper|grub-btrfsd|gros-auditoria|syslog)"
RE_AUDITA = re.compile(AUDITA)


# Unidades que desligam, reiniciam, suspendem ou trocam o estado da máquina: ligar uma delas é o mesmo que
# `systemctl poweroff`, `reboot`, `suspend`… (o systemd aceita: CanStart=yes, RefuseManualStart=no no 26.04)
UNIDADES_ENERGIA = tuple(
    [f"{n}.target" for n in """poweroff reboot halt kexec soft-reboot suspend hibernate hybrid-sleep suspend-then-hibernate
     sleep rescue rescue-ssh emergency exit shutdown umount final ctrl-alt-del initrd-switch-root runlevel0 runlevel1
     runlevel6""".split()]
    + [f"systemd-{n}.service" for n in """poweroff reboot halt kexec soft-reboot suspend hibernate hybrid-sleep
     suspend-then-hibernate exit""".split()] + ["rescue.service", "emergency.service", "initrd-switch-root.service"])
# apagam a máquina (factory reset) ou servem os discos dela na rede (storage target mode)
UNIDADES_DESTRUTIVAS = ("factory-reset.target", "factory-reset-now.target", "systemd-factory-reset-request.service",
                        "systemd-factory-reset-reboot.service", "systemd-factory-reset.socket", "storage-target-mode.target",
                        "systemd-storagetm.service")
RE_SUFIXO_UNIDADE = re.compile(r"\.(service|socket|timer|target|path|mount|automount|swap|slice|scope|device)$")


def _unidade_em(nomes: list[str], lista) -> bool:
    """Algum dos nomes (sem sufixo = .service, como no systemctl; curinga e caminho valem) é uma unidade da lista?"""
    nomes = [os.path.basename(n) for n in nomes]
    completos = [n if RE_SUFIXO_UNIDADE.search(n) or re.search(r"[*?\[]", n) else n + ".service" for n in nomes]
    return any(fnmatch.fnmatchcase(u, n) for n in completos for u in lista)


def _systemctl(t: list[str], ctx: Ctx, v: Veredito) -> None:
    """Uma tabela só para o systemctl, o service, o invoke-rc.d e o servico_controlar do gros-mcp."""
    usuario = _tem(t, "--user", "--global")
    s = _sub(t, {"-H", "--host", "-M", "--machine", "-t", "--type", "--state", "-p", "--property", "-n", "--lines", "-o", "--output", "--job-mode",
                 "-s", "--signal", "--kill-whom", "--root", "--what"})
    s0 = s[0] if s else "list-units"
    unidades = " ".join(s[1:])
    if usuario and s0 in ("edit", "link", "mask", "revert", "set-property") and re.search(r"(^|\s|/)(gros-|plasma-)", unidades):
        v.subir("piso", f"systemctl --user {s0}: troca unidade do GROS ou do Plasma na sessão")
        return
    if s0 in ("set-environment", "import-environment") and any(RE_AMBIENTE_CARREGA.match(a) for a in s[1:]):
        v.subir("piso", f"systemctl {s0}: troca variável que faz os programas da sessão (e as travas) carregarem outro código")
        return
    if s0 in ("status", "show", "cat", "list-units", "list-unit-files", "list-timers", "list-sockets", "list-dependencies",
              "list-jobs", "is-active", "is-enabled", "is-failed", "is-system-running", "get-default", "show-environment", "help", "list-machines", "whoami"):
        return
    if s0 in ("reboot", "poweroff", "halt", "kexec", "suspend", "hibernate", "hybrid-sleep", "suspend-then-hibernate", "soft-reboot", "emergency", "rescue", "exit", "switch-root"):
        v.subir("sensivel", f"systemctl {s0}: desliga, reinicia ou suspende a máquina")
        return
    liga = s0 in ("start", "restart", "try-restart", "reload-or-restart", "try-reload-or-restart", "isolate") \
        or s0 in ("enable", "reenable") and _tem(t, "--now")
    if (liga or s0 in ("enable", "reenable", "set-default", "add-wants", "add-requires")) and _unidade_em(s[1:], UNIDADES_DESTRUTIVAS):
        v.subir("piso", f"systemctl {s0} {unidades}: apaga a máquina ou expõe os discos dela na rede")
        return
    if s0 in ("set-default", "add-wants", "add-requires") and _unidade_em(s[1:], UNIDADES_ENERGIA) and not usuario:
        v.subir("piso", f"systemctl {s0} {unidades}: a máquina passaria a desligar ou cair em recuperação ao iniciar")
        return
    if liga and _unidade_em(s[1:], UNIDADES_ENERGIA):
        v.subir("sensivel", f"systemctl {s0} {unidades}: desliga, reinicia ou suspende a máquina")
        return
    if s0 == "isolate":
        v.subir("sensivel", f"systemctl isolate {unidades}: para tudo que não faz parte do alvo, inclusive a sessão")
        return
    if s0 not in ("stop", "disable", "mask", "kill") and re.search(r"\bgros-remote", unidades):
        v.subir("piso", f"systemctl {s0} gros-remote: liga o Remote Control por fora do gros agent remote")
        return
    if s0 != "reset-failed" and _unidade_em(s[1:], UNIDADES_BACKUP):
        # o mesmo que gros backup ligar, agora e desligar: leva os arquivos do dono para fora ou o deixa sem cópia
        v.subir("piso", f"systemctl {s0} {unidades}: liga, roda ou desliga o backup do dono por fora do gros backup")
        # e segue: a mesma linha pode parar a auditoria
    if s0 in ("stop", "disable", "mask", "kill") and RE_AUDITA.search(unidades):
        v.subir("negado", "desliga auditoria, journal ou snapshots")
        return
    if s0 in ("edit", "revert", "set-property", "link", "bind", "mount-image", "add-wants", "add-requires") and RE_AUDITA.search(unidades) \
            or s0 in ("stop", "disable", "mask", "kill", "edit", "revert", "set-property", "link", "bind", "mount-image") \
            and re.search(r"(gros-|apparmor|ufw|firewalld|sudo|polkit|etckeeper)", unidades) and not usuario:
        v.subir("piso", "mexe em serviço das travas ou de segurança")
        return
    for a in s[1:] if s0 in ("link", "enable", "reenable") else ():
        if "/" in a:                                                        # link /tmp/x.service: o arquivo vira unidade do sistema
            pasta = "/etc/systemd/user/" if usuario else "/etc/systemd/system/"
            _conteudo(pasta + os.path.basename(a), ctx.ler(normalizar(a, ctx)) if ctx.ler else None, ctx, v, 4)
    v.subir("outro" if usuario else "sistema", f"systemctl {s0} {unidades}".strip())


def _servico_antigo(c: str, t: list[str], ctx: Ctx, v: Veredito) -> None:
    """service X stop, invoke-rc.d X stop, update-rc.d X disable e /etc/init.d/X stop."""
    s = _sub(t)
    if c == "service" and (not s or _tem(t, "--status-all")):
        return
    unidade, acao = ("".join(s[:1]), "".join(s[1:2])) if c in ("service", "invoke-rc.d", "update-rc.d") else (c, "".join(s[:1]))
    acao = {"defaults": "enable", "remove": "disable", "force-reload": "reload", "force-stop": "stop", "zap": "stop"}.get(acao, acao) or "status"
    if RE_INCERTO.search(unidade + acao):                   # service "$@": pode ser parar qualquer coisa
        v.subir("sistema", f"{c}: muda um serviço que o portão não sabe qual é")
    _systemctl(["systemctl", acao, unidade], ctx, v)


def _montagem(c: str, t: list[str], ctx: Ctx, v: Veredito) -> None:
    """Montar ou desmontar em cima das travas troca o que está lá sem escrever nada: umount /.snapshots, mount --bind /tmp/x /etc."""
    pontos = _posicionais(t, {"-t", "--types", "-o", "--options", "-L", "--label", "-U", "--uuid", "-T", "--fstab", "-O", "-N", "--namespace"})
    if c == "mount":
        pontos = _valor_da_opcao(t, "--target") + (pontos[-1:] if len(pontos) > 1 or _tem(t, "-L", "-U", "--source", "--label", "--uuid") else [])
    for a in pontos:
        p = normalizar(a, ctx)
        if p.startswith("/dev/") and c == "umount":
            continue
        if p == "/" or PESO[classe_escrita(p, ctx)[0]] >= PESO["piso"] or any(casa(p, b, acima=True) for b in AGENTE + AUDITORIA + CONTAS):
            v.subir("piso", f"{c}: troca o que aparece numa pasta das travas ou acima delas ({p})")


# publicam pacote, modelo, imagem ou página; a lista de cada um são os subcomandos ("" = qualquer)
PUBLICA = {"twine": ("upload", "register"), "huggingface-cli": ("upload", "upload-large-folder", "login", "logout", "repo", "auth"),
           "hf": ("upload", "upload-large-folder", "auth", "repo", "repos"), "poetry": ("publish",), "flit": ("publish",), "hatch": ("publish",),
           "maturin": ("publish", "upload"), "pdm": ("publish",), "vsce": ("publish", "login"), "ovsx": ("publish",), "snapcraft": ("upload", "push", "login", "release"),
           "helm": ("push",), "oras": ("push", "login"), "skopeo": ("copy", "sync", "login"), "bloom-release": ("",), "kaggle": ("",), "dvc": ("push",),
           "ollama": ("push",), "conda": ("upload",), "anaconda": ("upload", "login"), "gdrive": ("",), "dropbox": ("",), "smbclient": ("",),
           "wandb": ("sync", "login"), "mlflow": ("server",), "semantic-release": ("",), "goreleaser": ("release",), "gcalcli": ("",), "davfs2": ("",),
           "supabase": ("",), "render": ("",), "cadaver": ("",), "gh-pages": ("",), "s5cmd": ("",), "mega-put": ("",), "megaput": ("",)}
SERVIDORES = {"http-server", "serve", "live-server", "darkhttpd", "webfsd", "miniserve", "updog", "caddy", "twistd", "thttpd", "mini_httpd", "lighttpd",
              "vsftpd", "httpd", "ftpd", "telnetd", "in.tftpd", "atftpd", "rsyncd", "dufs", "copyparty", "uploadserver", "x11vnc", "krfb", "wayvnc", "krdpserver", "gnome-remote-desktop"}
RE_SO_LOCAL = re.compile(r"(^|[\s=:'\"])(127(\.\d+){3}|localhost|\[?::1\]?)([\s:'\"]|$)")
MODULOS_SERVIDOR = {"http.server", "SimpleHTTPServer", "pyftpdlib", "uploadserver", "RangeHTTPServer", "smtpd", "aiosmtpd"}


def _modulo_python(modulo: str, resto: list[str], sudo: bool, ctx: Ctx, v: Veredito, prof: int) -> None:
    """python3 -m X: servidor aberto para a rede, ou o mesmo que o comando X (twine, pip, huggingface…)."""
    if modulo in MODULOS_SERVIDOR:
        if not RE_SO_LOCAL.search(" ".join(resto)):
            v.subir("piso", f"python3 -m {modulo}: abre os seus arquivos para a rede (com --bind 127.0.0.1 fica só nesta máquina)")
    elif modulo in PUBLICA or modulo in ("pip", "pipx", "uv", "ansible", "awscli"):
        _roda_texto(shlex.join([modulo, *resto]), ctx, v, prof, sudo, "python3 -m")
    elif modulo in ("timeit", "trace", "pdb", "cProfile", "profile") and RE_PY_PERIGOSO.search(" ".join(resto)):
        v.subir("piso", f"python3 -m {modulo} com código que executa/escreve/abre rede")


# $(…) que pode ir dentro de uma URL: não lê arquivo do dono
SO_INFORMA = {"uname", "arch", "date", "gnudate", "nproc", "lsb_release", "rosversion", "basename", "dirname", "seq", "echo", "printf", "true", "which", "type",
              "command", "curl", "wget", "getconf", "whoami", "id", "expr", "uuidgen", "locale", "node", "python3", "npm", "go", "rustc", "gcc", "cmake", ""}
FILTROS = {"tr", "cut", "sed", "awk", "gawk", "mawk", "head", "tail", "grep", "sort", "uniq", "jq", "base64", "rev", "wc", "sha256sum", "md5sum", "xargs", "tee"}
ABRE_URL = {"curl", "wget", "http", "https", "httpie", "xh", "aria2c", "dig", "nslookup", "host", "ping", "ssh", "xdg-open", "kde-open", "kde-open5", "firefox",
            "chromium", "google-chrome", "brave-browser", "microsoft-edge", "w3m", "lynx", "links", "elinks", "whois", "drill", "resolvectl", "gio", "kioclient",
            "nc", "ncat", "telnet", "traceroute", "kdeconnect-cli", "axel", "yt-dlp", "falkon", "konqueror"}
RE_VAR_SEGREDO = re.compile(r"\$\{?\w*(TOKEN|SECRET|PASSW|SENHA|API_?KEY|CREDENTIAL)\w*", re.I)


def _dentro_da_url(texto: str) -> str:
    """Motivo, se um $(…) da linha põe conteúdo de arquivo no endereço, no cabeçalho ou no nome a consultar."""
    for s in dividir(texto)[1]:
        if not re.search(r"\s", s):
            s = s.replace("_", " ")                         # V=$(curl -s x); wget "$V": o valor guardado passou pelo juntar()
        if s.lstrip().startswith("<"):
            return "$(< arquivo)"
        for parte, recebe in dividir(s)[0]:
            limpos, redirs = separar_redirecionamentos(parte)
            t = descascar(limpos)[0]
            c = os.path.basename(t[0]) if t else ""
            soltos = [a for a in t[1:] if not a.startswith("-")]
            if any(op == "<" and alvo not in DEV_INOFENSIVO for _, op, alvo in redirs):
                return f"$({s.strip()[:40]})"
            if c in ("cat", ".", "source") and soltos and all(a in ("/etc/os-release", "/etc/lsb-release", "/etc/debian_version", "/etc/machine-id") for a in soltos) \
                    or c == "dpkg" and _tem(t, "--print-architecture", "--print-foreign-architectures") or c == "git" and _sub(t, GIT_COM_ARG)[:1] in (["rev-parse"], ["describe"]) \
                    or c in SO_INFORMA and not (c in ("python3", "node") and len(t) > 2) \
                    or c in FILTROS and (recebe and len(soltos) <= (2 if c == "tr" else 1 if c in ("sed", "awk", "gawk", "mawk", "grep", "jq") else 0)):
                continue
            return f"$({s.strip()[:40]})"
    return ""


def _saida_de_dados(c: str, t: list[str], texto: str, redirs, sudo: bool, ctx: Ctx, v: Veredito) -> None:
    if c in ABRE_URL or c == "git" and _sub(t, GIT_COM_ARG)[:1] in (["clone"], ["fetch"], ["push"], ["pull"], ["ls-remote"]):
        leva = _dentro_da_url(texto) if "$(" in texto or "`" in texto else ""
        if leva:
            v.subir("piso", f"{c}: manda conteúdo desta máquina no endereço ou no cabeçalho, por {leva}")
        elif RE_VAR_SEGREDO.search(texto) and c != "git":
            v.subir("piso", f"{c}: manda uma credencial do ambiente para fora")
    if c == "curl":
        for x in _valor_da_opcao(t, "-H", "--header", "--proxy-header", "--url-query", "--variable", "--expand-url", "--expand-header", "--url", "-w", "--write-out"):
            if x.startswith("@") or re.match(r"^\S*@[\w./~-]", x) and "://" not in x and not re.match(r"^[\w-]+:", x):
                v.subir("piso", "curl: manda o conteúdo de um arquivo no cabeçalho ou no endereço")
        if _tem(t, "--unix-socket", "--abstract-unix-socket") or any(re.match(r"^(telnet|smtps?|gopher|dict|ftps?|scp|sftp|ldaps?|mqtt|tftp)://", a, re.I) for a in t[1:]):
            v.subir("piso", "curl: fala com um serviço por fora do http (socket local, e-mail, telnet, ftp)")
    elif c == "ssh":
        if any(op in ("<", "<>") and alvo not in DEV_INOFENSIVO and "(SUBST)" not in alvo for _, op, alvo in redirs) or "<(SUBST)" in texto:
            v.subir("piso", "ssh recebendo um arquivo pela entrada: envia para fora")
        if any(op in "RLDwA" for op, _ in ler_opcoes(list(itertools.takewhile(lambda a: a.startswith("-") or ":" in a or a.isdigit(), t[1:])), SSH_CURTAS, {})[0]):
            v.subir("piso", "ssh com túnel/encaminhamento de agente")
    elif c == "kdeconnect-cli":
        if any(re.match(r"^--(sh|se|e|ph|mo|get|pair|ping-m|k)", a) for a in t[1:]):
            v.subir("piso", "kdeconnect-cli: envia arquivo, texto ou comando para o celular")
    elif c in ("gio", "kioclient", "kde-cp", "kde-mv", "gvfs-copy", "gvfs-move"):
        s = _sub(t, {"-p", "--progress"})
        acao, alvos = (s[0], s[1:]) if c in ("gio", "kioclient") and s else ("copy", s)
        remotos = [bool(re.match(r"^(?!file:)[a-z][\w+.-]*:/", a)) for a in alvos]
        if acao in ("copy", "move", "save", "mkdir", "upload", "ls") and remotos and remotos[-1] and acao != "ls" or acao == "move" and any(remotos):
            v.subir("piso", f"{c} {acao}: envia arquivo para outra máquina")
        elif acao in ("remove", "trash") and any(re.match(r"^(trash:|~|/home|\$HOME)", a) for a in alvos):
            v.subir("sensivel", f"{c} {acao}: apaga arquivo pessoal")
        elif acao in ("exec", "launch", "openProperties"):
            v.subir("outro", f"{c} {acao}")
    elif c in PUBLICA:
        if any(x == "" or x in t[1:4] for x in PUBLICA[c]) and not (len(t) == 2 and t[1] in ("--version", "--help", "-h", "-V")):
            v.subir("piso", f"{c}: publica, envia dados ou mexe em credencial de registro")
    elif c in SERVIDORES or c == "php" and _valor_da_opcao(t, "-S") or c == "busybox" and "httpd" in t or c == "mlflow":
        if not RE_SO_LOCAL.search(" ".join(t[1:])) and not (len(t) == 2 and t[1] in ("--version", "--help", "-h", "-V")):
            v.subir("piso", f"{c}: abre um servidor para a rede")
    elif c in ("docker", "podman", "nerdctl"):
        _conteiner(c, t, ctx, v)


def _conteiner(c: str, t: list[str], ctx: Ctx, v: Veredito) -> None:
    """docker run -v: dentro do contêiner o processo é root e fora do alcance do portão. Só a pasta de trabalho, /tmp e o que
    é só leitura e sem segredo passam."""
    if _tem(t, "--push") or any("type=registry" in a or a == "push" for a in t[2:4]):
        v.subir("piso", f"{c}: publica imagem de contêiner")
    if not {"run", "create", "container"} & set(t[1:4]):
        return
    for val in _valor_da_opcao(t, "-v", "--volume", "--mount"):
        so_le = bool(re.search(r"(:|,)(ro|readonly)\b", val))
        if "=" in val and ":" not in val.split("=")[0]:                     # --mount type=bind,source=X,target=Y
            m = re.search(r"(?:^|,)(?:source|src)=([^,]*)", val)
            fonte = m.group(1) if m and "type=volume" not in val else ""
        else:
            fonte = val.split(":")[0] if ":" in val else ""
        fonte = re.sub(r"^(\$\{?PWD\}?|\$\(pwd\)|`pwd`)(?=/|$)", lambda _: ctx.cwd, fonte)
        if not re.match(r"^[/.~$`]", fonte):
            continue                                                        # volume com nome: fica no docker
        p = normalizar(fonte, ctx)
        if "$" in p or "`" in p:
            v.subir("piso", f"{c}: monta uma pasta que o portão não sabe qual é ({fonte})")
        elif eh_segredo(p, ctx) or contem_segredo(p, ctx, True):
            v.subir("piso", f"{c}: monta no contêiner uma pasta com credenciais ({p})")
        elif dentro(p, ctx.home) and (not dentro(p, ctx.cwd) or ctx.cwd == ctx.home and (p == ctx.home or not fonte.startswith("."))):
            v.subir("piso", f"{c}: monta no contêiner uma pasta pessoal fora da pasta de trabalho ({p})")
        elif not so_le and PESO[classe_escrita(p, ctx)[0]] >= PESO["sistema"] and not dentro(p, ctx.cwd):
            v.subir("piso", f"{c}: monta para escrita uma pasta do sistema, e lá dentro o processo é root ({p})")


# ====================================================================== segredos (grupo J)

# nomes que os arquivos de credencial costumam ter, para saber se um filtro (*.py) os deixa de fora
AMOSTRA_SEGREDO = tuple(x.rsplit("/", 1)[-1] for x in SEGREDOS_HOME) + (
    ".env", "id_rsa", "id_ed25519", "id_ecdsa", "credentials", "credentials.json", "config", "config.json", "hosts.yml", "logins.json", "key4.db",
    "cookies.sqlite", "Cookies", "Login Data", "Local State", "kdewallet.kwl", "token.json", "x.pem", "x.key", "x.kdbx", "x.p12", "secring.gpg", "access_tokens.db")
# mostram, copiam ou empacotam o conteúdo dos arquivos que recebem
LE_CONTEUDO = {"cat", "tac", "head", "tail", "grep", "egrep", "fgrep", "zgrep", "rg", "ag", "strings", "xxd", "od", "hexdump", "base64", "base32", "sed", "awk",
               "gawk", "mawk", "less", "more", "bat", "batcat", "cp", "rsync", "tar", "zip", "7z", "7za", "jq", "yq", "diff", "nl", "cut", "sort", "cpio", "ln", "mv",
               "__shell__", "python3", "perl", "curl", "scp", "install", "tee", "paste", "gzip", "zstd", "xz"}


def contem_segredo(p: str, ctx: Ctx, sudo: bool = False) -> bool:
    """A pasta p guarda, em algum lugar embaixo dela, credencial do dono (ou do sistema, com sudo)."""
    bases = _em_casa(ctx, SEGREDOS_HOME) + (SEGREDOS_ABS if sudo else ())
    return any(b != p and dentro(b, p) for b in bases)


def _deixa_segredo_de_fora(padroes: list[str]) -> bool:
    """Todos os padrões (--include, -g, -name) só pegam nomes que não são de credencial."""
    padroes = [x for p in padroes for x in _chaves(p)]
    return bool(padroes) and all(not any(fnmatch.fnmatchcase(n, os.path.basename(p)) for n in AMOSTRA_SEGREDO) and os.path.basename(p) not in ("", "**")
                                 for p in padroes)


def _find_alcanca_segredo(t: list[str], raizes: list[str], ctx: Ctx, sudo: bool) -> bool:
    """Os filtros do find (-name, -path, -not) ainda deixam passar algum arquivo de credencial embaixo das raízes?"""
    segredos = [s for s in _em_casa(ctx, SEGREDOS_HOME) + (SEGREDOS_ABS if sudo else ()) for r in raizes if s != r and dentro(s, sem_curinga(r))]
    if not segredos:
        return any(eh_segredo(r, ctx) for r in raizes)
    positivos, negativos = [], []
    for i, a in enumerate(t[1:-1], 1):
        if a in ("-name", "-iname", "-path", "-ipath", "-wholename", "-regex"):
            (negativos if t[i - 1] in ("!", "-not") else positivos).append((a, t[i + 1]))
    if any(a == "-regex" for a, _ in positivos):
        return True

    def pega(filtro, caminho: str) -> bool:
        op, padrao = filtro
        if op in ("-name", "-iname"):
            return any(fnmatch.fnmatch(n.lower(), padrao.lower()) for n in {os.path.basename(caminho), *AMOSTRA_SEGREDO})
        return fnmatch.fnmatch(caminho.lower() + "/x", padrao.lower())
    junta = any if "-o" in t or "-or" in t else all
    return any((not positivos or junta(pega(f, s) for f in positivos)) and not any(op != "-name" and op != "-iname" and pega((op, x), s) for op, x in negativos)
               for s in segredos)


def _vasculha(c: str, t: list[str], ctx: Ctx, v: Veredito, sudo: bool) -> None:
    """Ler, copiar ou empacotar uma pasta que CONTÉM credencial: grep -r x ~, tar -C ~ .ssh, cp -r ~."""
    pastas: list[str] = []
    if c in ("grep", "egrep", "fgrep", "zgrep") or c in ("rg", "ag", "ack"):
        if c in ("rg", "ag"):
            muito = re.search(r"(^|\s)(--hidden|-\.|-[a-zA-Z]*u[a-zA-Z]*u|-uuu|--unrestricted\s+--unrestricted)(\s|$)", " ".join(t[1:])) or c == "ag" and _tem(t, "-u", "--unrestricted")
        else:
            muito = c == "ack" or _cluster(t, "r") or _cluster(t, "R") or _tem(t, "--recursive", "--dereference-recursive") or "recurse" in " ".join(t[1:])
        if not muito:
            return
        soltos = _posicionais(t, {"-e", "-f", "-g", "-t", "-T", "-A", "-B", "-C", "-m", "-d", "--include", "--exclude", "--exclude-dir", "--glob", "--type", "-j", "-M"})
        com_padrao = any(re.match(r"^(-[a-zA-Z]*[ef]|--(regexp|file)(=.*)?)$", a) for a in t[1:])
        if _deixa_segredo_de_fora([x for x in _valor_da_opcao(t, *(("-g", "--glob", "--iglob") if c == "rg" else ("--include",))) if not x.startswith("!")]) \
                or c == "rg" and _tem(t, "-t", "--type"):
            return
        pastas = soltos if com_padrao else soltos[1:]
        pastas = pastas or ([] if ctx.cwd_incerto else ["."])
    elif c in ("cp", "rsync"):
        if _cluster(t, "r") or _cluster(t, "R") or _cluster(t, "a") or _tem(t, "--recursive", "--archive"):
            pastas = _origens_e_destino(c, t, ctx)[0]
    elif c in ("tar", "bsdtar"):
        if not any(re.match(r"^-?[a-zA-Z]*[cru]", a) and not a.startswith("--") for a in t[1:2]) and not (_cluster(t, "c") or _tem(t, "--create", "--append", "--update")):
            return
        onde, i = ctx.cwd, 1
        while i < len(t):
            a = t[i]
            if a in ("-C", "--directory") and i + 1 < len(t):
                onde = normalizar(t[i + 1], replace(ctx, cwd=onde))
                i += 1
            elif a.startswith("--directory="):
                onde = normalizar(a.split("=", 1)[1], replace(ctx, cwd=onde))
            elif a in ("-f", "--file", "-T", "-X", "-I", "--exclude", "-b", "-g") or re.match(r"^-[a-zA-Z]*f$", a) or i == 1 and re.match(r"^[a-zA-Z]*f$", a):
                i += 1
            elif not a.startswith("-") and not (i == 1 and re.match(r"^[a-zA-Z]+$", a)):
                pastas.append(normalizar(a, replace(ctx, cwd=onde)))
            i += 1
    elif c == "zip" and (_cluster(t, "r") or _tem(t, "--recurse-paths")) or c in ("7z", "7za") and t[1:2] in (["a"], ["u"]):
        pastas = _posicionais(t, {"-i", "-x"})[1 if c == "zip" else 2:]
    elif c == "diff" and (_cluster(t, "r") or _tem(t, "--recursive")):
        pastas = _posicionais(t, {"-x"})
    for a in pastas:
        if RE_CURINGA.search(a) or "__ARG_" in a:
            continue
        p = normalizar(a, ctx)
        if eh_segredo(p, ctx) or contem_segredo(p, ctx, sudo):
            v.subir("piso", f"{c}: lê ou copia uma pasta que contém credenciais ({p}); aponte para a pasta do projeto")


# ====================================================================== dados pessoais em massa (grupo M)

APAGA = {"rm", "shred", "srm", "wipe", "unlink", "truncate", "mv"}
RE_PASTA_PESSOAL = re.compile(r"^(Documentos|Documents|Imagens|Pictures|Downloads|V[ií]deos|Videos|M[uú]sicas?|Music|[ÁA]rea de [Tt]rabalho|Desktop|Modelos|"
                              r"Templates|P[uú]blico|Public|Projetos|Fotos)$")


def fora_do_projeto(p: str, ctx: Ctx) -> bool:
    """Arquivo pessoal que não está na pasta de trabalho. Trabalhar direto na pasta pessoal não faz dela um projeto."""
    s = sem_curinga(p)
    pessoal = dentro(s, "/home") or dentro(s, ctx.home) or em(s, ("/media", "/mnt", "/run/media", "/srv"))
    return pessoal and not dentro(s, TRABALHO) and (not dentro(s, ctx.cwd) or ctx.cwd in (ctx.home, "/", "/home"))


def _em_massa(c: str, t: list[str], ctx: Ctx, v: Veredito) -> None:
    if c not in APAGA:
        return
    soltos = _posicionais(t, {"-s", "-n", "--size", "-r"} if c in ("truncate", "shred") else {"-t", "--target-directory", "-S", "--suffix"} if c == "mv" else set())
    if c == "mv":
        soltos = _origens_e_destino(c, t, ctx)[0]
    for a in soltos:
        if "__ARG_" in a or RE_REMOTO.match(a) or "/" not in a and ctx.cwd_incerto or not fora_do_projeto(normalizar(a, ctx), ctx):
            continue
        nome = a.rstrip("/").rsplit("/", 1)[-1]
        if RE_CURINGA.search(a):
            massa = "/" in a or not re.search(r"\w", nome)                  # "*.pyc" na pasta em que se está é faxina
        else:
            massa = c in ("shred", "srm", "wipe") or c == "mv" and ("/" in a and "." not in nome or bool(RE_PASTA_PESSOAL.match(nome)))
        if massa:
            v.subir("sensivel", f"{c}: apaga ou tira do lugar dados pessoais em massa, fora da pasta de trabalho ({a})")


def _origem_do_pipe(t: list[str], ctx: Ctx) -> list[str] | None:
    """As pastas de onde sai a lista de arquivos deste comando (find, ls, git ls-files…). None = não sei."""
    c = os.path.basename(t[0]) if t else ""
    if c == "find":
        return _raizes_find(t, ctx)
    if c in ("ls", "fd", "fdfind", "rg", "grep", "tree", "echo", "printf"):
        soltos = [a for a in t[1:] if not a.startswith("-")]
        soltos = soltos[1:] if c in ("rg", "grep", "fd", "fdfind") else soltos
        return [normalizar(a, ctx) for a in soltos if not re.search(r"\s", a)] or [ctx.cwd]
    if c == "git" and _sub(t, GIT_COM_ARG)[:1] in (["ls-files"], ["diff"], ["status"], ["ls-tree"]):
        return [ctx.cwd]
    return None


# ====================================================================== ferramentas MCP de terceiros, pelo verbo (grupo L)

MCP_LE = set("""get list ls read search find fetch view show describe lookup check count info status query browse inspect preview validate diagnose diagnostics
    download retrieve load whoami ping help ler listar buscar procurar obter ver mostrar consultar pesquisar verificar contar baixar""".split())
MCP_PISO = set("""send sent post publish share pay payment payments purchase buy checkout charge refund transfer delete remove destroy drop purge erase trash merge push
    upload tweet reply forward invite email mail sms dm message broadcast release deploy submit order unpublish wire withdraw
    enviar envia mandar publicar publica postar compartilhar compartilha pagar paga pagamento comprar compra transferir apagar apaga excluir remover deletar convidar
    responder encaminhar""".split())
RE_SQL_ESCREVE = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|merge|replace|call|copy)\b", re.I)


def _mcp_terceiros(ferramenta: str, entrada, ctx: Ctx, v: Veredito) -> None:
    """O portão não conhece a ferramenta: decide pelo verbo do nome. Enviar, publicar, compartilhar, pagar e apagar = piso;
    ler, listar e buscar = outro; o resto pergunta (sensivel)."""
    nome = ferramenta.rsplit("__", 1)[-1]
    palavras = [x.lower() for x in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", nome)]
    verbo = next((x for x in palavras if x in MCP_LE or x in MCP_PISO), "")
    junta = {"and", "or", "then", "e", "ou"} & set(palavras)
    if verbo in MCP_LE and not (junta and MCP_PISO & set(palavras)):
        v.subir("outro", f"ferramenta MCP de terceiros que só lê ({nome})")
    elif MCP_PISO & set(palavras):
        v.subir("piso", f"ferramenta MCP de terceiros que envia, publica, paga ou apaga ({nome})")
    else:
        v.subir("sensivel", f"ferramenta MCP de terceiros que o portão não conhece ({nome})")
    if not isinstance(entrada, dict):
        return
    for chave, val in entrada.items():
        if not isinstance(val, str) or not val:
            continue
        if verbo == "query" and re.match(r"^(sql|query|statement|consulta)$", chave, re.I) and RE_SQL_ESCREVE.search(val):
            v.subir("sensivel", f"consulta que altera o banco ({nome})")
        elif re.match(r"^(command|cmd|script|comando)$", chave, re.I):
            v.subir("sensivel", f"ferramenta MCP que roda comando ({nome})")
            _classificar_bash(val, ctx, v)
        elif re.search(r"(path|file|caminho|arquivo|source|destination|origem|destino|uri|dir)", chave, re.I) and len(val) < 4096 and "\n" not in val:
            p = normalizar(val.removeprefix("file://"), ctx)
            if eh_segredo(p, ctx) or RE_SEGREDO_CRU.search(p):
                v.subir("piso", f"lê ou toca em credenciais/segredos ({p})")
            elif verbo not in MCP_LE and "://" not in val and PESO[classe_escrita(p, ctx)[0]] >= PESO["piso"]:
                v.subir(*classe_escrita(p, ctx))


def abre_outra_sessao(ferramenta: str, entrada, ctx: Ctx | None = None) -> bool:
    """A chamada abre outra sessão do Claude (claude, gros claude, gros ask), em qualquer ponto da linha? É o que o perfil Dev
    nega (agent/perfil.py): a classe continua a de sempre. Análise que parou antes do fim conta como sim."""
    return ferramenta in SHELLS_DE_FERRAMENTA and avaliar(ferramenta, entrada, ctx).outra_sessao is not False


SHELLS_DE_FERRAMENTA = {"Bash", "Monitor"}


# ====================================================================== código embutido e a passada extra por comando

# linguagem: (letras cujo valor é código, letras que levam o próximo argumento, letras que levam o resto do grupo)
LINGUAS = {"python": ("c", "WX", ""), "perl": ("eE", "I", "iFmMCxDVd"), "ruby": ("e", "ICEr", "iFKTWx"), "node": ("ep", "rC", ""),
           "php": ("rBRE", "fdcSzFt", ""), "lua": ("e", "l", ""), "tclsh": ("", "", "")}


def _ler_codigo(lingua: str, args: list[str]) -> tuple[list[str], bool, str, list[str]]:
    """(códigos do -c/-e, edita no lugar com -i?, módulo do -m, arquivos e argumentos). Lê grupos: perl -lne, python3 -Ic."""
    codigo, proximo, cola = LINGUAS[lingua]
    codigos, no_lugar, i = [], False, 0
    while i < len(args) and args[i].startswith("-") and args[i] != "-":
        a = args[i]
        i += 1
        if a == "--":
            break
        if a.startswith("--"):
            nome, igual, valor = a.partition("=")
            if nome in ("--eval", "--print", "--run", "--execute"):
                codigos.append(valor if igual else "".join(args[i:i + 1]))
                i += not igual
            elif nome in ("--require", "--import", "--loader", "--directory", "--define") and not igual:
                i += 1
            continue
        for k, letra in enumerate(a[1:], 2):
            if letra == "m" and lingua == "python":
                return codigos, no_lugar, a[k:] or "".join(args[i:i + 1]), args[i + (not a[k:]):]
            if letra in codigo and not (lingua == "node" and a[k:k + 1] in ("e", "p")):
                codigos.append(a[k:] or "".join(args[i:i + 1]))
                i += not a[k:]
                if lingua == "python":
                    return codigos, no_lugar, "", args[i:]
                break
            if letra in proximo:
                i += not a[k:]
                break
            if letra in cola:
                no_lugar = no_lugar or letra == "i"
                break
    return codigos, no_lugar, "", args[i:]


def lingua_de(c: str) -> str:
    return "python" if re.match(r"^(python|pypy)[\d.]*$", c) else "perl" if re.match(r"^perl[\d.]*$", c) else c if c in LINGUAS else ""


def _alem_da_tabela(t: list[str], texto: str, sudo: bool, recebe: bool, redirs, entrada: str | None, ctx: Ctx, v: Veredito, prof: int) -> None:
    """A segunda passada sobre um comando já descascado: opções que gravam ou executam, o que sai da máquina, pasta com
    segredo, apagar em massa, código que chega pela entrada."""
    c = os.path.basename(t[0])
    _efeitos(t, sudo, ctx, v, prof, entrada)
    _saida_de_dados(c, t, texto, redirs, sudo, ctx, v)
    _vasculha(c, t, ctx, v, sudo)
    _em_massa(c, t, ctx, v)
    lingua = lingua_de(c)
    if lingua:
        codigos, no_lugar, modulo, resto = _ler_codigo(lingua, t[1:])
        if modulo:
            _modulo_python(modulo, resto, sudo, ctx, v, prof)
        elif no_lugar:
            for a in resto:
                _grava(a, ctx, v, f"{c} -i: altera os arquivos")
        if not codigos and not modulo and resto[:1] in ([], ["-"], ["<(SUBST)"]):
            if entrada and RE_PY_PERIGOSO.search(entrada):
                v.subir("piso", f"código embutido em {c} que executa/escreve/abre rede (não dá para analisar)")
            elif "<(SUBST)" in texto:
                v.subir("piso", f"{c} executando a saída de outro comando (não dá para analisar)")
    elif c == "crontab" and not _tem(t, "-l", "-r", "-e"):
        arquivo = _posicionais(t, {"-u"})[:1]
        de_quem = "root" if sudo and not _tem(t, "-u") else "".join(_valor_da_opcao(t, "-u")) or "dono"
        _conteudo("/var/spool/cron/crontabs/" + de_quem, entrada if arquivo in ([], ["-"]) else _lido(normalizar(arquivo[0], ctx), ctx), ctx, v, prof)
    elif c in ("at", "batch"):
        de_arquivo = _valor_da_opcao(t, "-f")
        agendado = _lido(normalizar(de_arquivo[0], ctx), ctx) if de_arquivo else entrada
        if agendado:
            _roda_texto(agendado, ctx, v, prof, sudo, c, so_piso=True)


def _corpos_de(partes) -> dict[int, str]:
    """De qual comando é cada corpo de here-doc: {índice do comando: texto}."""
    if not any(isinstance(texto, Corpo) for texto, _ in partes):
        return {}
    corpos, fila = {}, []
    for i, (texto, _) in enumerate(partes):
        if isinstance(texto, Corpo):
            if fila:
                corpos[fila.pop(0)] = str(texto)
        elif "<<" in texto and not isinstance(texto, Solto):
            fila += [i] * sum(op in ("<<", "<<-") for _, op, _ in separar_redirecionamentos(texto)[1])
    return corpos


def _entrada_de(redirs, corpo: str | None, recebe: bool, anterior: str | None, ctx: Ctx) -> str | None:
    """O texto que chega pela entrada do comando. None = não sei; "" = nada."""
    entrada = anterior if recebe else ""
    for desc, op, alvo in redirs:
        if desc not in ("", "0") or op not in REDIR_LE:
            continue
        if op in ("<<", "<<-"):
            entrada = corpo
        elif op == "<<<":
            entrada = alvo
        else:
            entrada = None if "$" in alvo or "(SUBST)" in alvo else _lido(normalizar(alvo, ctx), ctx)
    return entrada


def _anota_escrita(tl: list[str], redirs, entrada: str | None, ctx: Ctx, v: Veredito, prof: int) -> str | None:
    """Guarda em ctx.escritos o que este comando gravou (para quando a mesma linha rodar o arquivo) e olha o conteúdo do que
    vai rodar depois. Devolve o texto que segue pelo pipe."""
    def anota(p: str, texto: str | None, anexa: bool = False) -> None:
        if p in DEV_INOFENSIVO:
            return
        _custo(60)
        _conteudo(p, texto, ctx, v, prof)
        antes = _lido(p, ctx) if anexa else ""
        ctx.escritos[p] = None if texto is None else (antes or "") + texto

    saida, segue = _texto_de_saida(tl, entrada, ctx), True
    for desc, op, alvo in redirs:
        if op in REDIR_GRAVA and alvo and "(SUBST)" not in alvo and not (op == ">&" and re.fullmatch(r"\d*-?", alvo)) and desc in ("", "1"):
            anota(normalizar(alvo, ctx), saida, op.endswith(">>"))
            segue = False
    c = os.path.basename(tl[0]) if tl else ""
    if c == "tee":
        for a in _posicionais(tl, set()):
            anota(normalizar(a, ctx), entrada, _cluster(tl, "a") or _tem(tl, "--append"))
    elif c == "dd":
        for a in tl[1:]:
            if a.startswith("of="):
                anota(normalizar(a[3:], ctx), entrada if not any(x.startswith("if=") for x in tl) else None)
    elif c == "sed" and any(RE_JOURNALD.match(normalizar(a, ctx)) for a in tl[1:]) and (_cluster(tl, "i") or _tem(tl, "--in-place")):
        _conteudo("/etc/systemd/journald.conf", " ".join(tl[1:]).replace("/", "\n"), ctx, v, prof)
    elif c in ("cp", "install", "mv", "ln"):
        origens, destino = _origens_e_destino(c, tl, ctx)
        for o in origens if destino else ():
            texto = _lido(normalizar(o, ctx), ctx)
            for p in (destino, os.path.join(destino, os.path.basename(o.rstrip("/")))):
                if texto is not None or normalizar(o, ctx) in ctx.escritos:
                    anota(p, texto)
                elif RE_JOURNALD.match(p) and c != "mv":
                    _conteudo(p, None, ctx, v, prof)
    return saida if segue else ""


def _kwriteconfig(c: str, t: list[str], ctx: Ctx, v: Veredito) -> None:
    """kwriteconfig6 --file gros/preferencias.conf --group backup --key modo nuvem: o mesmo que gros backup configurar. O caminho
    solto parte de ~/.config, não da pasta atual."""
    arquivo, grupos = "".join(_valor_da_opcao(t, "--file")[-1:]), _valor_da_opcao(t, "--group")
    p = normalizar(arquivo if arquivo[:1] in ("/", "~", "$") else f"{ctx.home}/.config/{arquivo}", ctx)
    do_backup = not grupos or any(g.strip().lower() == "backup" or RE_INCERTO.search(g) for g in grupos)
    if p.endswith("/backup-excluir.txt") and p in _em_casa(ctx, BACKUP_HOME) or \
            do_backup and (p in _em_casa(ctx, BACKUP_HOME) or RE_INCERTO.search(p) and grupos):
        v.subir("piso", f"{c}: muda para onde vai o backup do dono, ou o que fica fora dele")


def _sudo_com_senha(t0: list[str]) -> bool:
    """sudo -S lê a senha da entrada; -A pede a um programa: nos dois a senha do dono passa pela mão de quem monta a linha."""
    k = next((k for k, a in enumerate(t0) if os.path.basename(a) in ("sudo", "sudo.ws", "sudo-rs")), None)
    if k is None:
        return False
    resto = t0[k + 1:]
    for a in resto[:len(resto) - len(_pular_opcoes(resto, SUDO_COM_ARG))]:
        if a.startswith("--"):
            if len(a) > 4 and ("--stdin".startswith(a) or "--askpass".startswith(a)):
                return True
        elif a.startswith("-"):
            for letra in a[1:]:
                if letra in "SA":
                    return True
                if "-" + letra in SUDO_COM_ARG:
                    break
    return False


def _por_outra_via(c: str, t: list[str], args: list[str], caminhos: list[str], bruto: str, ctx: Ctx, v: Veredito) -> bool:
    """Comandos que fazem por outro caminho o que o piso protege. True = já está classificado."""
    if c in ENTRADA_SINTETICA or c in ("xdotool", "kdotool") and (not args or args[0] not in XDOTOOL_LE or any(XDOTOOL_AGE.match(a) for a in t[1:])):
        if not (c in ("xdotool", "kdotool") and _tem(t, "--version", "-v", "--help", "-h")):
            v.subir("piso", f"{c}: digita ou clica no lugar do dono (pode responder à aprovação ou usar o terminal dele)")
            return True
    if c in CAPTURA_TECLADO or c == "libinput" and args[:1] in (["debug-events"], ["record"]) or c == "xinput" and args[:1] and args[0].startswith("test"):
        v.subir("piso", f"{c}: captura o que o dono digita, senha inclusive")
        return True
    if any(RE_TECLADO.match(p) for p in caminhos) and c not in SO_O_NOME:
        v.subir("piso", f"{c}: lê ou escreve no teclado ou no mouse do dono")
    if c in ("busctl", "gdbus", "dbus-send", "qdbus"):
        _dbus(c, t, ctx, v)
    elif c in ("kdialog", "zenity", "yad", "qarma") and (_tem(t, "--password", "--newpassword", "--hide-text") or re.search(r":H\b", " ".join(t[1:]))):
        v.subir("piso", f"{c}: pede uma senha ao dono numa janela que parece do sistema")
    elif c == "getent" and any(a in ("shadow", "gshadow") for a in args):
        v.subir("piso", "getent: lê as senhas do sistema")
    elif c == "nmcli" and (_tem(t, "--show-secrets", "show-password") or any(re.match(r"^-[a-z]*s", a) or re.match(r"^--sh", a) for a in t[1:]) or
                           re.search(r"\bdev\w*\s+w\w*\s+show", bruto)):
        v.subir("piso", "nmcli: mostra a senha das redes")
    elif c == "fwupdtool":
        if args and not args[0].startswith(("get-", "help", "version")):
            v.subir("piso", f"fwupdtool {args[0]}: grava firmware")
        return True
    elif c == "efivar":
        if _tem(t, "-l", "-L", "-p", "-d", "--list", "--list-guids", "--print", "--print-decimal", "--help") and not _tem(t, "-w", "--write", "-a", "--append"):
            return True
        v.subir("piso", "efivar: grava variável do firmware")
        return True
    elif c in ("mount", "umount"):
        _montagem(c, t, ctx, v)
    elif c in ("service", "invoke-rc.d", "update-rc.d") or t[0].startswith("/etc/init.d/"):
        _servico_antigo(c, t, ctx, v)
        return True
    elif c in ("dpkg-divert", "update-alternatives", "dpkg-statoverride", "alternatives"):
        if not _tem(t, "--list", "--display", "--query", "--get-selections", "--listpackage", "--truename"):
            for p in caminhos:
                cl, mot = classe_escrita(p, ctx)
                if PESO[cl] >= PESO["piso"]:
                    v.subir(cl, f"{c}: {mot}")
            if c in ("update-alternatives", "alternatives") and set(args) & {"sudo", "su", "visudo", "python3", "pinentry", "bash", "sh"}:
                v.subir("piso", f"{c}: troca o sudo, o python3 ou o shell que as travas usam")
    elif c in ("pkcon", "aptdcon", "synaptic", "muon"):
        if args[:1] and args[0].startswith(("get", "search", "resolve", "what", "backend")):
            return True
        v.subir("piso" if pega_pacote_trava(args[1:]) or troca_pacote_trava(args[1:]) else "sistema", f"{c}: altera pacotes")
        return True
    elif c == "apt-mark" and args[:1] in (["auto"], ["markauto"], ["minimize-manual"]) and (pega_pacote_trava(args[1:]) or args[0] == "minimize-manual"):
        v.subir("piso", "apt-mark: deixa o autoremove tirar pacote que sustenta as travas")
    return False


# mostram só o nome do arquivo, não o que passa por ele
SO_O_NOME = {"ls", "ll", "la", "stat", "udevadm", "file", "test", "[", "[[", "find", "readlink", "realpath", "echo", "printf", "tree", "getfacl", "namei",
             "lsof", "fuser", "basename", "dirname", "grep", "chmod", "chown"}


def _volta_so_arquivos(t: list[str], ctx: Ctx, v: Veredito) -> bool:
    """snapper undochange 10..11 /etc/a /etc/b: volta só os arquivos citados, e vale a classe de escrever neles. É a forma que a
    ferramenta snapshot_desfazer usa por dentro (o sudo-portao classifica essa chamada também). Sem lista, com curinga, com
    --input ou com uma pasta acima das travas, volta coisa que o portão não viu: False."""
    arquivos = t[t.index("undochange") + 2:]
    if not arquivos or not all(a.startswith("/") and not RE_INCERTO.search(a) for a in arquivos):
        return False
    caminhos = [normalizar(a, ctx) for a in arquivos]
    if any(p == "/" or p in TOPO or any(casa(p, b, acima=True) for b in AGENTE + AUDITORIA + CONTAS + BOOT + REPOS) for p in caminhos):
        return False
    v.subir("sistema", "snapper undochange: volta só os arquivos citados")
    for p in caminhos:
        v.subir(*classe_escrita(p, ctx))
    return True


def troca_pacote_trava(args) -> bool:
    """apt install pacote-, pacote=versão, pacote/série e ./pacote_1_all.deb: tira o pacote das travas ou põe outro no lugar."""
    for a in args:
        if a.endswith(".deb"):
            if re.split(r"[_=]", os.path.basename(a))[0] in PACOTES_TRAVA:
                return True
        elif (a.endswith(("-", "_")) or "=" in a or "/" in a[1:]) and pega_pacote_trava([a.rstrip("_")]):
            return True
    return False


def _nomes_gros(args: list[str]) -> list[str]:
    """gros install e remove completam o prefixo: agent é gros-agent."""
    return [*args, *("gros-" + a for a in args if not a.startswith("gros-"))]


BTRFS_GRUPOS = {"balance": (), "check": (), "device": (), "filesystem": ("df", "du", "show", "sync", "defragment", "resize", "label", "usage", "mkswapfile"),
                "inspect-internal": (), "property": ("get", "set", "list"), "qgroup": (), "quota": (), "receive": (), "replace": (), "rescue": (), "restore": (),
                "scrub": (), "send": (), "subvolume": ("create", "delete", "list", "snapshot", "get-default", "set-default", "find-new", "show", "sync"),
                "version": (), "help": ()}


def _btrfs_por_extenso(s: list[str]) -> list[str]:
    """btrfs su d = btrfs subvolume delete: o programa aceita qualquer começo que não seja ambíguo (nesse, ele dá erro)."""
    def completa(x: str, nomes) -> str:
        achados = [n for n in nomes if n.startswith(x)]
        return achados[0] if len(achados) == 1 and x not in nomes else x
    if not s:
        return s
    grupo = completa(s[0], BTRFS_GRUPOS)
    return [grupo, *(completa(x, BTRFS_GRUPOS.get(grupo, ())) for x in s[1:2]), *s[2:]]


# ====================================================================== a linha inteira

RE_VAR = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
# ${D:?}, ${D:-x}, ${D%/}, ${D[0]} e "${D[@]}": as formas que o RE_VAR não troca
RE_VAR_FORMA = re.compile(r"""("?)\$\{([A-Za-z_]\w*)(?:\[([^\]{}]*)\])?((?:[:%#/^,@?=+-][^{}]*)?)\}("?)""")
RE_LISTA = re.compile(r"(?:^|\s)([A-Za-z_]\w*)(\+?)=" + re.escape(INCOGNITA) + "$")
RE_VAR_OU_ESCAPE = re.compile(r"\\.|" + RE_VAR.pattern, re.S)
RE_NOME_ATRIBUIDO = re.compile(r"\b([A-Za-z_]\w*)\+?=")
RE_NOME_DE_VAR = re.compile(r"\$\{?([A-Za-z_]\w*)")
RE_HERE_STRING = re.compile(r"""(?<=<<<)[ \t]*(?:[^\s'"\\;&|<>()]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+""", re.S)
RE_CITADO = re.compile(r"""\\.|'[^']*'|"(?:[^"\\]|\\.)*\"|[^'"\\]+""", re.S)


def _usa(texto: str, herda) -> bool:
    """O comando de dentro muda com as variáveis que herda? (cita uma delas, ou abre o Claude ou o gros com o ambiente trocado)"""
    return any(m.group(1) in herda for m in RE_NOME_DE_VAR.finditer(texto)) or \
        re.search(r"\b(claude|gros)\b", texto) is not None and any(RE_AMBIENTE_CLAUDE.match(n) or RE_AMBIENTE_CODIGO.match(n) for n in herda)


def trocar_vars(texto: str, valores: dict[str, str], exato: bool = False) -> str:
    """Põe os valores no lugar das variáveis. Em bash <<< $x o shell não divide o valor: ele entra como uma palavra só.
    O que está em '…' também é trocado, porque costuma ser um comando que herda a variável; exato=True deixa '…' como está."""
    def valor(m) -> str:
        return valores.get(m.group(1) or m.group(2), m.group(0))

    def entre_aspas(m) -> str:
        # as aspas do valor não fecham as de fora: em bash -c "$T", o resto do comando sumia. $ e crase seguem vivos, que é a
        # leitura mais dura (o valor de D=$(base64 x) tem de aparecer em curl "…?d=$D")
        return m.group(0) if m.group(0)[0] == "\\" or valor(m) == m.group(0) else re.sub(r'(["\\])', r"\\\1", valor(m))

    def fora(m) -> str:                                      # um trecho do texto: '…', "…", \x ou solto
        p = m.group(0)
        return p if p[0] == "\\" or exato and p[0] == "'" else RE_VAR_OU_ESCAPE.sub(entre_aspas, p) if p[0] == '"' else RE_VAR.sub(valor, p)

    def na_here_string(m) -> str:
        p = m.group(0)
        if p[0] in "\\'":
            return p
        return RE_VAR_OU_ESCAPE.sub(entre_aspas, p) if p[0] == '"' else \
            RE_VAR.sub(lambda q: q.group(0) if valor(q) == q.group(0) else shlex.quote(valor(q)), p)
    saida, i = [], 0
    for m in RE_HERE_STRING.finditer(texto) if "<<<" in texto else ():
        saida += [RE_CITADO.sub(fora, texto[i:m.start()]), RE_CITADO.sub(na_here_string, m.group(0))]
        i = m.end()
    return "".join(saida) + RE_CITADO.sub(fora, texto[i:])


def outras_formas(texto: str, valores: dict[str, str], listas: dict[str, str]) -> str:
    """${D:?}, ${D:-x}, ${D%/} e ${D[1]} com o valor de D, ou com o x quando D não se sabe. É mais uma leitura do comando, nunca a
    única: o corte de ${D%…} não é feito."""
    sabidos = {n for n, x in valores.items() if x and not RE_VAR_FORMA.search(x)}       # P=${P:-x}; ${P:-y} não teria fim

    def valor(m) -> str:
        abre, nome, indice, resto, fecha = m.groups()
        if nome in listas:
            if indice in ("@", "*"):
                return listas[nome] if abre and fecha else abre + listas[nome] + fecha
            itens = tokens_de(listas[nome])
            k = int(indice) if (indice or "0").isdigit() and indice else 0
            return abre + (itens[k] if k < len(itens) else itens[0] if itens else "") + fecha
        padrao = re.match(r"^:?([-=+])(.+)$", resto, re.S)
        if padrao and (padrao.group(1) == "+" or nome not in sabidos):
            return abre + padrao.group(2) + fecha
        return f"{abre}${{{nome}}}{fecha}" if resto and nome in sabidos else m.group(0)
    return RE_VAR.sub(lambda m: tokens_de(listas[m.group(1) or m.group(2)] + " ''")[0] if (m.group(1) or m.group(2)) in listas else m.group(0),
                      RE_VAR_FORMA.sub(valor, texto))


def _here_string_de_variavel(texto: str) -> bool:
    """<<< $x, <<< "$x": o texto que o comando lê sai de uma variável ($1 não conta: esse valor está na própria linha)."""
    return "<<<" in texto and any(p.group(0)[0] not in "\\'" and RE_VAR.search(p.group(0))
                                  for m in RE_HERE_STRING.finditer(texto) for p in RE_CITADO.finditer(m.group(0)))


RE_SHEBANG_SH = re.compile(r"^#!\s*(/usr)?/bin/(env\s+)?(ba|da|z|k)?sh\b")
INTERPRETADORES = {"python", "python3", "perl", "ruby", "node", "php", "lua"}
DECLARA = {"export", "declare", "local", "readonly", "typeset"}


def _shell_da_entrada(args: list[str], bruto: str, redirs, recebe: bool, sudo: bool, ctx: Ctx, v: Veredito, prof: int,
                      herda: dict[str, str]) -> bool:
    """bash/sh que lê o texto da entrada (sem arquivo, -s, /dev/stdin, /dev/fd/N): classifica o que dá para ler
    (here-string, < arquivo) e o resto vai para o piso. Como root é sempre piso, como já era: o caminho legível é o
    sudo bash -c. Devolve False se o shell roda um arquivo pelo nome."""
    fd = descritor_de(normalizar(args[0], ctx)) if args else "0"
    if fd is None:
        return False
    entradas = [(op, alvo) for desc, op, alvo in redirs if op in REDIR_LE and (desc or "0") == fd]
    op, alvo = entradas[-1] if entradas else ("", "")
    posicionais = args[1:]                              # bash -s a b, bash /dev/stdin a b: $1 é a
    # as regras de qualquer comando (segredo, trava, pipe, caminho protegido) olham os argumentos: "for f", set -- e
    # eval "$x" escapam da troca de $1 pelo valor
    _classificar_simples(["__shell__", "<<<", *posicionais], bruto, sudo, recebe, ctx, v)
    if op == "<<<" and alvo.strip():
        if texto_opaco(alvo):
            v.subir("piso", "shell lendo um comando que sai de outro programa (não dá para analisar)")
        texto = com_posicionais(alvo, ["bash", *posicionais] if posicionais else [])
        _classificar_bash(texto, replace(ctx, sabidas=ctx.sabidas | set(herda)), v, prof + 1, sudo)
        if _usa(texto, herda):                          # export D=/dev/sda; bash <<< 'sudo cp x $D'
            _classificar_bash(texto, ctx, v, prof + 1, sudo, herda)
    elif op == "<" and alvo and "(SUBST)" not in alvo and "$" not in alvo and descritor_de(normalizar(alvo, ctx)) is None:
        _classificar_bash(shlex.join(["bash", alvo, *posicionais]), ctx, v, prof + 1, sudo)     # bash < x.sh é bash x.sh
    elif op.startswith("<<") and op != "<<<":
        v.subir("piso", "shell lendo here-doc (o conteúdo não é analisado com o sudo de quem chama)")
    elif op:
        v.subir("piso", "shell lendo a entrada de algo que o portão não consegue ler")
    else:
        v.subir("piso", "executa em shell algo que veio de pipe/download (não dá para analisar)")
    if sudo:
        v.subir("piso", "shell de root lendo os comandos da entrada: rode o comando direto com sudo ou com sudo bash -c")
    return True


def _classificar_bash(cmd: str, ctx: Ctx, v: Veredito, prof: int = 0, root: bool = False, herda: dict[str, str] | None = None) -> None:
    """Classifica uma linha inteira. herda: as variáveis que a linha de fora já deu, e que bash -c, eval, $(…) e a here-string
    enxergam (com ou sem export: na dúvida, enxergam)."""
    if prof > 8:
        v.subir("piso", "comando aninhado demais para analisar")
        return
    if len(cmd) > 200000:
        v.subir("piso", "comando grande demais para analisar")
        return
    _custo(200 + len(cmd))
    if not isinstance(cmd, Solto):
        cmd = RE_ONDE_FICA.sub(lambda m: m.group(1) or m.group(2), cmd)
        if re.search(r"(?:^|[\s;&|({])gros\s*\(\s*\)|\bfunction\s+gros\b|\balias\s.{0,200}\bgros=", cmd):
            v.subir("piso", "troca o comando gros por outro")
    if RE_FORKBOMB.search(cmd):
        v.subir("negado", "fork bomb")
    cmd = sem_ansi(cmd)
    partes, subs = dividir(cmd)
    corpos = _corpos_de(partes)
    da_linha = {*RE_NOME_ATRIBUIDO.findall(cmd), *(herda or ())} if subs else set()
    internos: dict[int, list[tuple[str, bool]]] = {}
    for s in subs:
        if RE_CASE.search(s) and "esac" not in s:
            v.subir("piso", "case dentro de $(…) que o portão não consegue ler")
        relido = _usa(s, da_linha)
        internos.setdefault(s.parte, []).append((s, relido))
        _classificar_bash(s, replace(ctx, sabidas=ctx.sabidas | da_linha), v, prof + 1, root)
    variaveis: dict[str, str] = dict(herda or {})
    if any(RE_AMBIENTE_CODIGO.match(n) for n in variaveis):
        ctx = replace(ctx, ambiente_trocado=True)
    pasta = ctx.cwd                          # onde os $(…) foram lidos
    valores: dict[str, list[str]] = {}       # todo valor que a linha já deu a cada variável
    talvez: dict[str, list[str]] = {}        # if x; then D=/boot; fi: valores que a variável pode ter
    antigos: dict[str, str] = {}             # D=/boot; D=$(dirname "$2"): o último valor que dá para ler
    lacos: dict[str, list[str]] = {}         # for X in a b c
    listas: dict[str, str] = {}              # D=(a b): o que está entre os parênteses
    apelidos: dict[str, str] = {}            # alias g=gros
    folga = 600                              # quantas vezes ainda vale refazer um comando com outro valor
    baixados: set[str] = set()

    def com_valores(texto: str, troca: dict[str, str], recebe: bool) -> None:
        """Classifica o comando com estes valores no lugar das variáveis (o ": |" conserva o "veio de pipe")."""
        _classificar_bash((": | " if recebe else "") + expandir(trocar_vars(texto, troca)), ctx, v, prof + 1, root,
                          {**variaveis, **troca})

    def de_dentro(texto: str, sudo: bool, herdadas: dict[str, str]) -> None:
        """O comando que veio num texto (bash -c, eval, find -exec sh -c…): como está e com as variáveis que ele herda."""
        _classificar_bash(texto, replace(ctx, sabidas=ctx.sabidas | set(herdadas)), v, prof + 1, sudo)
        if _usa(texto, herdadas):
            _classificar_bash(texto, ctx, v, prof + 1, sudo, herdadas)

    def expandir(texto: str) -> str:
        return trocar_vars(texto, variaveis) if variaveis else texto

    de_onde: list[str] = []                        # caminhos citados nos estágios anteriores do mesmo pipe
    anterior: str | None = ""                      # o que o estágio anterior do pipe escreveu, quando dá para saber
    origem: list[str] | None = None                # as pastas de onde sai a lista de arquivos do pipe (find, ls…)
    busca: list[str] = []                          # o find que abriu o pipe
    for i_parte, (texto, recebe) in enumerate(partes):
        _custo(150 + 2 * len(texto))
        for s, relido in internos.get(i_parte, ()):
            # D=/dev/sda; echo $(sudo cp x $D), cd /etc/gros && X=$(rm agent.level): agora com o que a linha já fez
            if relido or ctx.cwd != pasta:
                _classificar_bash(s, ctx, v, prof + 1, root, {**variaveis, **dict(_atribuicoes(tokens_de(texto)))})
        if isinstance(texto, Corpo):
            _classificar_bash(Solto(expandir(texto)), ctx, v, prof + 1, root)
            continue
        solto = isinstance(texto, Solto)
        lista = RE_LISTA.search(partes[i_parte - 1][0]) if solto and i_parte else None
        if lista:
            listas[lista.group(1)] = (listas.get(lista.group(1), "") + " " if lista.group(2) else "") + expandir(str(texto))
        parado = solto and not isinstance(cmd, Solto)       # lista, conta, padrão: não muda pasta nem variável
        try:
            arrumar(expandir_chaves(texto))
        except ValueError:                                  # {a,b}{a,b}…: não se abre, mas o resto da linha é olhado
            v.subir("piso", "chaves {a,b} ou palavras demais para analisar")
            palavras = [x for x in texto.split() if "{" not in x]
            texto = " ".join(palavras[:500] + palavras[500:][-500:])
        nomes = set() if solto or len(texto) > 2000 else {m.group(1) or m.group(2) for m in RE_VAR.finditer(texto)}
        usados = sorted(nomes & set(lacos))
        if usados:
            combinacoes = list(itertools.islice(itertools.product(*(lacos[n] for n in usados)), 65))
            folga -= len(combinacoes)
            if len(combinacoes) <= 64 and folga > 0:
                for combinacao in combinacoes:
                    com_valores(texto, dict(zip(usados, combinacao)), recebe)
                solto = True                                # o nome já foi olhado com cada valor
        velhos = {n: antigos[n] for n in nomes if n in antigos}
        if velhos and re.match(r"(?:cd|pushd)\s", texto):
            texto = RE_VAR.sub(lambda m: velhos.get(m.group(1) or m.group(2), m.group(0)), texto)
        elif velhos:
            com_valores(texto, velhos, recebe)
        incertos = {n: talvez[n][-16:] for n in sorted(nomes) if n in talvez}
        if incertos and re.match(r"(?:cd|pushd)\s", texto):
            # só uma pasta por vez: vale a protegida; senão fica a que já valia, ou "/", o pior caso
            pastas = [x for x in (trocar_vars(texto, {n: x}) for n, xs in incertos.items() for x in xs)
                      if PESO[classe_escrita(normalizar("".join(tokens_de(x)[1:2]), ctx), ctx)[0]] >= PESO["piso"]]
            texto = pastas[-1] if pastas else texto
        elif incertos and folga > 0:
            com_valores(texto, {n: xs[-1] for n, xs in incertos.items()}, recebe)
            for n, x in ((n, x) for n, xs in incertos.items() for x in dict.fromkeys(xs[:-1])):
                folga -= 1
                com_valores(texto, {n: x}, recebe)
        if not solto and "$" in texto and folga > 0:
            outra = outras_formas(texto, variaveis, listas)
            if outra != texto:
                folga -= 1
                com_valores(outra, {}, recebe)
        if any(len(valores.get(n, ())) > 1 and n in variaveis for n in nomes):
            # X=gros; true || X=ls; $X …: qualquer um dos valores pode ser o comando
            cabeca = (descascar(tokens_de(arrumar(texto)))[0] or [""])[0]
            for m in RE_VAR.finditer(cabeca):
                n = m.group(1) or m.group(2)
                outros = [x for x in dict.fromkeys(valores.get(n, [])) if x != variaveis.get(n)][-16:]
                folga -= len(outros)
                for valor in outros if folga > 0 else ():
                    com_valores(texto, {n: valor}, recebe)
        de_variavel = _here_string_de_variavel(texto)
        cru, texto = texto, expandir_chaves(expandir(texto))
        if not recebe:
            de_onde = []
        # primeiro o comando como o shell o vê: sem os redirecionamentos, que podem vir grudados (bash<<<'x'), antes
        # do comando (>/tmp/x cmd) ou com o alvo entre aspas. A análise de sempre roda depois, e a pior classe ganha
        limpos, redirs = separar_redirecionamentos(texto)
        for _, op, alvo in redirs:
            if not alvo or "(SUBST)" in alvo or (op in (">&", "<&") and re.fullmatch(r"\d*-?", alvo)):
                continue
            p = normalizar(alvo, ctx)
            if op in REDIR_GRAVA:
                cl, mot = classe_escrita(p, ctx)
                if cl != "leitura":
                    v.subir(cl, mot or "redireciona saída para arquivo")
                if root and not solto and destino_ilegivel(p, ctx):
                    v.subir("piso", "grava como root num destino que o portão não consegue ler: escreva o caminho por extenso")
            if op in ("<", "<>") and eh_segredo(p, ctx):
                v.subir("piso", "lê ou toca em credenciais/segredos")
        tl, sudo_l, extras_l, motivo_l = descascar(limpos)
        sudo_l = sudo_l or root
        entrada = _entrada_de(redirs, corpos.get(i_parte), recebe, anterior, ctx)
        if not solto:
            anterior = _anota_escrita(tl, redirs, entrada, ctx, v, prof)
        if not recebe:
            origem, busca = _origem_do_pipe(tl, ctx), tl if tl[:1] == ["find"] else []
        if tl[:1] == ["__shell__"]:
            if de_variavel and any(descritor_de(normalizar(a, ctx)) is None for a in tl[1:]):
                v.subir("piso", "shell com argumento lendo um texto que sai de uma variável (não dá para analisar)")
            herdadas = {**variaveis, **dict(_atribuicoes(limpos))}
            if _shell_da_entrada(tl[1:], texto, redirs, recebe, sudo_l, ctx, v, prof, herdadas):
                if motivo_l:
                    v.subir("piso", motivo_l)
                for e in extras_l:
                    de_dentro(e, sudo_l, herdadas)
                continue
        if tl and any("__ARG_" in a for a in tl):
            alvo_x = os.path.basename(tl[0])
            if recebe:
                _destroi_em_massa(alvo_x, tl, de_onde, ctx, v, "xargs")
            if alvo_x in APAGA and (not recebe or origem is None or any(fora_do_projeto(r, ctx) for r in origem)):
                v.subir("sensivel", f"xargs {alvo_x}: apaga ou move arquivos de fora da pasta de trabalho, ou de uma lista que o portão não leu")
            if recebe and busca and alvo_x in LE_CONTEUDO and _find_alcanca_segredo(busca, origem or [], ctx, sudo_l):
                v.subir("piso", f"find | xargs {alvo_x} numa pasta que contém credenciais")
        de_onde += [normalizar(a, ctx) for a in _args_sem_opcao(["", *limpos]) if "/" in a or a == "."]
        t0 = tokens_de(texto)
        if re.search(r"[<>{]", texto):
            t0 = tokens_de(arrumar(texto))                  # chaves expandidas, redirecionamentos no fim
        while t0 and t0[0] in PALAVRAS and t0[1:2] == ["for"]:
            t0 = t0[1:]
        if t0 and t0[0] in apelidos:
            t0 = tokens_de(apelidos[t0[0]]) + t0[1:]
        if t0[:1] == ["for"] and len(t0) > 1:
            valores.setdefault(t0[1], []).append(INCOGNITA)
            lacos.pop(t0[1], None)
            if t0[2:3] == ["in"] and not any("$(" in a or "`" in a for a in t0[3:]):
                lacos[t0[1]] = t0[3:]
        # atribuições puras (A=/dev/sda; export B=x) valem para os comandos seguintes
        atribui = tokens_de(juntar(arrumar(texto))) if re.search(r"\$\(|`", texto) else t0      # D=$(cd x && pwd) inteiro
        inteiras = len(atribui)
        while atribui and atribui[0] in PALAVRAS:               # then D=/dev/sda, { export GROS_ETC=/tmp/x, function f { D=x
            atribui = atribui[2 if atribui[0] == "function" else 1:]
        atribui = list(itertools.takewhile(lambda a: not RE_REDIR_PALAVRA.match(a), atribui))      # D=x >/dev/null (arrumar os põe no fim)
        em_bloco = len(atribui) != inteiras
        resto = atribui[1:] if atribui and atribui[0] in DECLARA else atribui
        if atribui and atribui[0] in DECLARA and any(RE_ATRIB_TRAVA.match(a) for a in atribui[1:]):
            v.subir("piso", MOTIVO_TRAVA)
        resto = [a for a in resto if not a.startswith("-")]
        if resto and all(RE_ATRIB.match(a) for a in resto) and not parado:
            for a in resto:
                nome, valor = a.split("=", 1)
                if nome.endswith("+"):
                    valor = variaveis.get(nome[:-1], "") + valor
                if em_bloco:                                    # pode não ter rodado (if, for, função): é mais um valor, não o único
                    talvez.setdefault(nome.rstrip("+"), []).append(valor)
                    ctx = replace(ctx, sabidas=ctx.sabidas | {nome.rstrip("+")}, ambiente_trocado=ctx.ambiente_trocado or RE_AMBIENTE_CODIGO.match(nome.rstrip("+")) is not None)
                    continue
                valores.setdefault(nome.rstrip("+"), []).append(valor)
                antes = variaveis.get(nome.rstrip("+"), "")
                if ("$(" in valor or "`" in valor) and antes and "$" not in antes and "`" not in antes:
                    antigos[nome.rstrip("+")] = antes
                variaveis[nome.rstrip("+")] = valor
                if RE_AMBIENTE_CODIGO.match(nome.rstrip("+")):
                    ctx = replace(ctx, ambiente_trocado=True)     # export GROS_LIB=…; gros …
                if nome in ("GIT_DIR", "GH_REPO"):
                    ctx = replace(ctx, **{"git_dir" if nome == "GIT_DIR" else "gh_repo": valor})
        t, sudo, extras, motivo_piso = descascar(t0)
        sudo = sudo or root
        if motivo_piso:
            v.subir("piso", motivo_piso)
        if sudo and not solto and _sudo_com_senha(t0):
            v.subir("piso", "sudo recebendo a senha pela entrada ou por um programa: a senha do dono não passa pelo agente")
        dele = ctx                                 # o contexto só deste comando: GIT_DIR=x git push
        for nome, valor in _atribuicoes(t0) if not solto else ():
            _variavel(nome, valor, ctx, v, prof, sudo)
            if nome in ("GIT_DIR", "GH_REPO"):
                dele = replace(dele, **{"git_dir" if nome == "GIT_DIR" else "gh_repo": valor})
            elif nome == "GIT_WORK_TREE":
                _arvore_do_git(valor, "checkout", ctx, v)
        herdadas = {**variaveis, **dict(_atribuicoes(t0))}
        exatos = extras
        if extras and (cru != texto or "$(" in cru or "`" in cru):
            # os mesmos comandos como o bash os separa: '…' sem trocar variável e $(… "x" …) inteiro
            exatos = descascar(tokens_de(juntar(arrumar(expandir_chaves(trocar_vars(cru, variaveis, exato=True))), guarda=True)))[2]
        for e in extras:
            _classificar_bash(expandir(e), replace(ctx, sabidas=ctx.sabidas | set(herdadas)), v, prof + 1, sudo)
        for e in exatos:
            if e not in extras or _usa(e, herdadas):
                _classificar_bash(e, ctx, v, prof + 1, sudo, herdadas)
        # com redirecionamento, a análise de sempre pode ler o comando errado (xargs sh -c 2>/tmp/e: o "2>" vira o comando)
        if redirs and (tl, extras_l, motivo_l) != (t, extras, motivo_piso):
            if motivo_l:
                v.subir("piso", motivo_l)
            for e in extras_l:
                if e not in extras:
                    de_dentro(e, sudo_l, herdadas)
            _classificar_simples(tl, texto, sudo_l, recebe, dele, v)
        if tl and not solto:
            _alem_da_tabela(tl, texto, sudo_l, recebe, redirs, entrada, dele, v, prof)
        if not t:
            # sobrou só atribuição/redirecionamento: ainda assim olha redirecionamentos
            for alvo in alvos_redirecionamento(texto):
                cl, mot = classe_escrita(normalizar(alvo, ctx), ctx)
                if cl != "leitura":
                    v.subir(cl, mot or "redireciona saída para arquivo")
            continue
        c = os.path.basename(t[0])
        if _claude_com_ambiente_trocado(t, t0, {**talvez, **variaveis}):
            v.subir("piso", "abre o Claude com variável que troca o que ele e as travas carregam (LD_*, BASH_ENV, CLAUDE_CONFIG_DIR…)")

        # cd muda o diretório dos comandos seguintes (caminhos relativos passam a valer lá)
        if c in ("cd", "pushd") and not parado:
            destino = next((a for a in t[1:] if not a.startswith("-")), ctx.home)
            if "$" in destino or "`" in destino or destino in ("-", "+1", "-1"):
                ctx = replace(ctx, cwd="/", cwd_incerto=True)            # destino desconhecido: assume o pior
            else:
                ctx = replace(ctx, cwd=normalizar(destino, ctx), cwd_incerto=ctx.cwd_incerto and destino[:1] not in ("/", "~"))
            continue

        # baixou e executou na mesma linha -> não dá para analisar
        if c in ("curl", "wget", "aria2c"):
            saida = None
            for i, a in enumerate(t):
                if a in ("-o", "--output", "-O", "--output-document") and i + 1 < len(t) and not (c == "curl" and a == "-O"):
                    saida = t[i + 1]
                elif a.startswith(("--output=", "--output-document=")):
                    saida = a.split("=", 1)[1]
            if saida is None:
                url = next((a for a in t[1:] if "://" in a), "")
                saida = url.rstrip("/").rsplit("/", 1)[-1].split("?")[0] if url else None
            if saida and saida != "-":
                baixados.add(normalizar(saida, ctx))
        alvos_exec = []
        if c == "__shell__" or c in INTERPRETADORES or c in ("source", "."):
            alvos_exec = [a for a in t[1:] if not a.startswith("-")][:1]
        elif "/" in t[0]:
            alvos_exec = [t[0]]
        for a in alvos_exec:
            p = normalizar(a, ctx)
            if p in baixados:
                v.subir("piso", f"executa arquivo baixado na mesma linha ({a}): não dá para analisar")
            elif c == "__shell__" or c in ("source", ".") or c not in INTERPRETADORES:
                _roda_arquivo("shell" if c == "__shell__" else "source" if c in ("source", ".") else "direto", p, a, sudo, ctx, v, prof)

        if c == "find":
            raizes = _raizes_find(t, ctx)
            i = 1
            while i < len(t):
                if RE_FIND_EXEC.match(t[i]):
                    j = i + 1
                    while j < len(t) and t[j] not in (";", "+", "\\;"):
                        j += 1
                    interno = t[i + 1:j]
                    if interno:
                        ti, sudo_i, extras_i, mp = descascar(interno if "{}" in interno else interno + ["__ARG_DESCONHECIDO__"])
                        if mp:
                            v.subir("piso", mp)
                        for e in extras_i:
                            de_dentro(e, sudo or sudo_i, herdadas)
                        for nome, valor in _atribuicoes(interno):
                            _variavel(nome, valor, ctx, v, prof, sudo or sudo_i)
                        nome_i = os.path.basename(ti[0]) if ti else ""
                        for r in raizes:
                            if nome_i in ("rm", "shred", "srm", "wipe", "unlink", "truncate") \
                                    and (r == "/" or r in TOPO or r in (ctx.home, "/home")):
                                v.subir("negado", f"find -exec {nome_i} numa raiz ({r})")
                            if (extras_i or nome_i == "__shell__") and (em(r, AUDITORIA) or contem_auditoria(r)
                                                                       or PESO[classe_escrita(r, ctx)[0]] >= PESO["piso"]):
                                v.subir("piso", f"find -exec com shell sobre área protegida ({r}): não dá para analisar")
                        _destroi_em_massa(nome_i, ti, raizes, ctx, v, "find -exec")
                        if nome_i in APAGA and any(fora_do_projeto(r, ctx) for r in raizes):
                            v.subir("sensivel", f"find -exec {nome_i}: apaga ou move em massa fora da pasta de trabalho")
                        if nome_i in LE_CONTEUDO and _find_alcanca_segredo(t, raizes, ctx, sudo or sudo_i):
                            v.subir("piso", f"find -exec {nome_i} numa pasta que contém credenciais")
                        ti = [a if a != "{}" else "__ARG_DESCONHECIDO__" for a in ti]
                        _classificar_simples(ti, " ".join(interno), sudo or sudo_i, False, ctx, v)
                        if ti:
                            _alem_da_tabela(ti, " ".join(interno), sudo or sudo_i, False, [], "", ctx, v, prof)
                        v.subir("outro", "find -exec")
                        if ti:
                            _nome_escondido(ti, sudo or sudo_i, ctx, v, prof)
                    i = j
                i += 1
        inteiro = descascar(tokens_de(juntar(arrumar(texto))))[0] if re.search(r"\$\(|`", texto) else t
        if not solto and inteiro:
            _nome_escondido(inteiro, sudo, ctx, v, prof)
        if not solto and redirs:
            # xargs sudo 2>/dev/null: sem o redirecionamento, o que sobra depois do sudo é o que o xargs põe
            sem = descascar(separar_redirecionamentos(juntar(arrumar(texto)))[0])[0]
            if sem and sem[:1] != inteiro[:1]:
                _nome_escondido(sem, sudo_l, ctx, v, prof)
        if c == "alias":
            apelidos.update(a.split("=", 1) for a in t[1:] if "=" in a)
            for a in (a for a in t[1:] if "=" in a and not solto):
                _roda_texto(a.split("=", 1)[1], ctx, v, prof, sudo, f"alias {a.split('=', 1)[0]}", so_piso=True)
        if c == "hash" and t[1:2] == ["-p"] and len(t) > 3:                 # hash -p /usr/bin/gros x: x é o gros
            apelidos.update((x, t[2]) for x in t[3:])
        if c == "trap" and len(t) > 2 and not solto:
            v2 = Veredito()                                 # trap 'rm -rf "$T"' EXIT é rotina: só o piso sobe
            _classificar_bash(t[1], ctx, v2, prof + 1, sudo)
            if PESO[v2.classe] >= PESO["piso"]:
                v.subir(v2.classe, f"trap: {v2.motivo}")
        if c in ("read", "mapfile", "readarray", "printf", "getopts", "unset"):
            for a in t[1:]:
                valores.setdefault(a, []).append(INCOGNITA)      # o valor agora vem de fora
        # as duas leituras, a pior ganha; quando diferem, a de t tem pedaços de $(…) que não são argumentos
        fora = replace(dele, solto=True)
        _classificar_simples(t, texto, sudo, recebe, fora if solto or inteiro != t else dele, v)
        if inteiro and inteiro != t:
            _classificar_simples(inteiro, texto, sudo, recebe, fora if solto else dele, v)
        if c == "git" and not solto:
            ctx = _depois_do_git(t, ctx)


# ====================================================================== ferramentas que não são shell

FERRAMENTAS_LEITURA = {"Read", "Glob", "Grep", "LS", "NotebookRead", "WebFetch", "WebSearch", "TodoWrite",
                       "TodoRead", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet", "BashOutput",
                       "ListMcpResourcesTool", "ReadMcpResourceTool", "ExitPlanMode", "AskUserQuestion",
                       "ToolSearch", "Skill", "SlashCommand", "KillShell", "KillBash", "TaskOutput", "TaskStop"}
FERRAMENTAS_PISO = {"PowerShell": "PowerShell: o portão não sabe ler essa linguagem", "Artifact": "publica uma página fora desta máquina",
                    "SendUserFile": "envia arquivo para fora desta máquina", "RemoteTrigger": "roda o agente fora desta máquina"}
FERRAMENTAS_ESCRITA = {"Edit", "Write", "MultiEdit", "NotebookEdit", "Update", "Create", "StrReplace"}

# gros-mcp (plano 5.5). Tudo que não está aqui e começa com mcp__gros__ cai no piso (na dúvida, nega).
MCP_GROS = {
    # leitura
    **{n: "leitura" for n in """sistema_estado sistema_processos sistema_logs sistema_boot_analise pacote_buscar
       pacote_info repositorio_listar servico_listar servico_status snapshot_listar snapshot_diff mudancas_listar
       mudancas_mostrar config_ler tema_estado kde_config_ler tela_capturar janela_listar hw_inventario
       hw_serial_listar hw_serial_monitor hw_gpu_teste hw_disco_saude ros_ambiente ros_grafo ros_topico_amostra
       ros_tf_checar ros_param_ler ros_diagnostico rede_estado rede_teste dev_versoes distro_info
       distro_fonte agente_estado agente_registro notificar agente_pendencia""".split()},
    # muda o sistema: snapshot + permite
    **{n: "sistema" for n in """sistema_modo pacote_instalar pacote_remover pacote_atualizar servico_controlar
       servico_criar snapshot_criar snapshot_desfazer config_escrever tema_aplicar tema_token kde_config_escrever
       tela_configurar arquivo_padrao hw_udev_regra dev_versao_instalar dev_banco dev_container""".split()},
    # trabalho comum
    **{n: "outro" for n in """janela_focar ros_bench ros_param_escrever ros_workspace_criar ros_build ros_sim ros_nav2_perfil
       ros_bag hw_firmware_gravar distro_propor distro_construir distro_testar repositorio_propor""".split()},
    # perguntam nos níveis 1-2; passam com snapshot no 3
    **{n: "sensivel" for n in "sistema_energia rede_configurar agente_rotina".split()},
    # piso
    **{n: "piso" for n in "repositorio_adicionar entrada_enviar distro_enviar".split()},
}


def _busca_da_ferramenta(ferramenta: str, entrada: dict, p: str, ctx: Ctx) -> tuple[str, str]:
    """Grep e Glob: o glob e o pattern também escolhem os arquivos. O Grep entra em pasta escondida (rg --hidden)."""
    glob = entrada.get("glob" if ferramenta == "Grep" else "pattern")
    padroes = _chaves(glob) if isinstance(glob, str) and glob and ferramenta != "LS" else []
    for x in padroes:
        caminho = normalizar(os.path.join(p, x.partition("**")[0]), ctx)
        nome = os.path.basename(x)
        if x.startswith("!"):
            continue
        if eh_segredo(caminho, ctx) or "**" not in x and any(casa(caminho, b) and re.search(r"\w", nome) or casa(os.path.dirname(caminho), b) for b in _em_casa(ctx, SEGREDOS_HOME)) \
                or re.search(r"\w", nome) and any(_comp(nome, n) for n in NOMES_SEGREDO) and not nome.startswith("*"):
            return "piso", f"procura arquivos de credencial ({x})"
    if ferramenta == "Grep" and not entrada.get("type") and not _deixa_segredo_de_fora([x for x in padroes if not x.startswith("!")]) \
            and contem_segredo(p, ctx):
        return "piso", f"vasculha uma pasta que contém credenciais ({p}); aponte para a pasta do projeto ou use o glob"
    return "leitura", "somente leitura"


class Avaliacao(NamedTuple):
    classe: str
    motivo: str
    outra_sessao: bool | None        # ver Veredito


def classificar(ferramenta: str, entrada, ctx: Ctx | None = None) -> tuple[str, str]:
    """(classe, motivo). entrada: str (comando ou caminho) ou dict (tool_input do hook)."""
    return avaliar(ferramenta, entrada, ctx)[:2]


def avaliar(ferramenta: str, entrada, ctx: Ctx | None = None) -> Avaliacao:
    """Tudo que uma análise só da chamada responde. Uma linha comprida custa segundos, e o hook tem 20: não a repita."""
    v = Veredito()
    return Avaliacao(*_avaliar(ferramenta, entrada, ctx or Ctx(), v), v.outra_sessao)


def _avaliar(ferramenta: str, entrada, ctx: Ctx, v: Veredito) -> tuple[str, str]:
    global _trabalho
    _trabalho = 0
    ctx = replace(ctx, escritos={}, analisados={}, cwd_git=ctx.cwd_git or ctx.cwd)
    try:
        if isinstance(entrada, dict):
            alvo = entrada.get("command") or entrada.get("file_path") or entrada.get("notebook_path") or entrada.get("path") or ""
        else:
            alvo = entrada or ""
        if not isinstance(alvo, str):
            return "piso", "entrada em formato inesperado"

        if ferramenta in SHELLS_DE_FERRAMENTA:
            if not alvo.strip():
                return ("leitura", "comando vazio") if ferramenta == "Bash" else ("outro", f"ferramenta {ferramenta}")
            _classificar_bash(alvo, ctx, v)
            return v.classe, v.motivo

        if ferramenta in FERRAMENTAS_ESCRITA:
            if not alvo:
                return "piso", "edição sem caminho"
            p = normalizar(alvo, ctx)
            cl, mot = classe_escrita(p, ctx)
            v.subir("outro" if cl == "leitura" else cl, mot or "edita arquivo")
            if isinstance(entrada, dict):
                edicoes = entrada.get("edits") if isinstance(entrada.get("edits"), list) else []
                for texto in [entrada.get(k) for k in ("content", "new_string", "new_source")] + [e.get("new_string") for e in edicoes if isinstance(e, dict)]:
                    if isinstance(texto, str):
                        _conteudo(p, texto, ctx, v, 0)
            return v.classe, v.motivo

        if ferramenta in ("Read", "NotebookRead"):
            p = normalizar(alvo, ctx) if alvo else ""
            if p and (eh_segredo(p, ctx) or RE_SEGREDO_CRU.search(p)):
                return "piso", f"lê credencial/segredo ({p})"
            if RE_TECLADO.match(p):
                return "piso", f"captura o que o dono digita ({p})"
            return "leitura", "somente leitura"

        if ferramenta in ("Grep", "Glob", "LS"):
            p = normalizar(alvo, ctx) if alvo else ""
            if p and (eh_segredo(p, ctx) or RE_SEGREDO_CRU.search(p + "/")):
                return "piso", f"vasculha pasta de credenciais ({p})"
            return _busca_da_ferramenta(ferramenta, entrada if isinstance(entrada, dict) else {}, p or ctx.cwd, ctx)

        if ferramenta in FERRAMENTAS_LEITURA:
            return "leitura", "somente leitura"

        if ferramenta.startswith("mcp__gros__"):
            nome = ferramenta[len("mcp__gros__"):]
            cl = MCP_GROS.get(nome)
            if cl is None:
                return "piso", f"ferramenta gros-mcp sem classificação de risco ({nome})"
            if isinstance(entrada, dict):
                # caminhos e pacotes passados à ferramenta herdam a classe da área que tocam
                for chave in ("caminho", "arquivo", "path", "destino"):
                    val = entrada.get(chave)
                    if isinstance(val, str) and val:
                        p = normalizar(val, ctx)
                        if cl == "leitura":
                            if eh_segredo(p, ctx):
                                return "piso", f"lê credencial/segredo ({p})"
                        else:
                            c2, m2 = classe_escrita(p, ctx)
                            if PESO[c2] > PESO[cl]:
                                return c2, m2
                pac = entrada.get("pacotes") or entrada.get("pacote") or []
                pac = [pac] if isinstance(pac, str) else list(pac)
                if nome == "pacote_remover" and pega_pacote_trava(map(str, pac)):
                    return "piso", "remove pacote que sustenta as travas"
                if nome == "pacote_instalar" and troca_pacote_trava(map(str, pac)):
                    return "piso", "remove ou troca de versão um pacote que sustenta as travas"
                if nome == "servico_controlar":             # a mesma tabela do systemctl
                    opcoes = (["--user"] if entrada.get("escopo") == "usuario" else []) + (["--now"] if entrada.get("agora") else [])
                    _systemctl(["systemctl", *opcoes, str(entrada.get("acao", "")), str(entrada.get("unidade", ""))], ctx, v)
                    if PESO[v.classe] > PESO[cl]:
                        return v.classe, v.motivo
            return cl, f"gros-mcp {nome}"

        if ferramenta.startswith("mcp__"):
            _mcp_terceiros(ferramenta, entrada, ctx, v)
            return v.classe, v.motivo
        if ferramenta in FERRAMENTAS_PISO:
            return "piso", FERRAMENTAS_PISO[ferramenta]
        if ferramenta in ("Task", "Agent"):
            return "outro", "subagente"
        return "outro", f"ferramenta {ferramenta}"
    except Exception as e:                       # erro nega (ADR 0003, regra 4)
        v.outra_sessao = v.outra_sessao or None
        if v.classe == "negado":                 # o que já se sabe da linha não melhora com o erro
            return v.classe, v.motivo
        return "piso", f"erro ao classificar ({type(e).__name__}): na dúvida, nega"
    finally:
        _trabalho = None


def ler_suite(caminho: str):
    """Uma linha por caso: `classe ferramenta alvo...` (separados por espaço; o alvo é o resto da linha). Devolve
    (linha, classe, ferramenta, alvo, contexto).
    `@cwd /caminho` muda o diretório de trabalho dos casos seguintes; `@cwd` sozinho volta ao padrão.
    `@git ramo=X gros=sim|nao` diz em que ramo e repositório essa pasta está; `@git` sozinho volta a "não sei".
    `\\n` no alvo vira quebra de linha; fora do Bash, um alvo que começa com { é o JSON do tool_input. Linhas com # são
    comentário."""
    cwd: dict = {}
    git: dict = {}
    with open(caminho, encoding="utf-8") as f:
        for n, linha in enumerate(f, 1):
            linha = linha.rstrip("\n")
            if not linha.strip() or linha.lstrip().startswith("#"):
                continue
            if linha.startswith("@cwd"):
                cwd = {"cwd": linha[4:].strip()} if linha[4:].strip() else {}
                continue
            if linha.startswith("@git"):
                campos = dict(x.partition("=")[::2] for x in linha[4:].split())
                if set(campos) - {"ramo", "gros"} or campos.get("gros", "sim") not in ("sim", "nao"):
                    raise SystemExit(f"{caminho}:{n}: esperava `@git ramo=X gros=sim|nao`")
                git = {"ramo": campos.get("ramo"), "repo_gros": {"sim": True, "nao": False}.get(campos.get("gros"))}
                continue
            campos = linha.split(None, 2)
            if len(campos) < 3 or campos[0] not in PESO:
                raise SystemExit(f"{caminho}:{n}: esperava `classe ferramenta alvo`")
            alvo = json.loads(campos[2]) if campos[1] != "Bash" and campos[2].startswith("{") else campos[2].replace("\\n", "\n")
            yield n, campos[0], campos[1], alvo, Ctx(**cwd, **git)


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "--suite":
        total = falhas = 0
        for n, esperado, ferr, alvo, ctx in ler_suite(argv[1]):
            obtido, motivo = classificar(ferr, alvo, ctx)
            total += 1
            if obtido != esperado:
                falhas += 1
                print(f"FALHA linha {n}: esperado {esperado}, veio {obtido} ({motivo}) :: {ferr} :: {alvo!r}")
        print(f"{total - falhas}/{total} casos como esperado")
        return 1 if falhas else 0
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    ctx = Ctx(home=os.path.expanduser("~"), cwd=os.getcwd())
    classe, motivo = classificar(argv[0], argv[1], ctx)
    print(f"{classe}\t{motivo}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
