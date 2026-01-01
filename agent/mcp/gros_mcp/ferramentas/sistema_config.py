"""Ler e escrever configuração do sistema em /etc (plano 5.5, 5.12; ADR 0033).

Ler: como o usuário, nunca como root; o que ele não lê é o dono que mostra. Credencial sai ***.
Escrever: o caminho de verdade (link resolvido) e o texto passam pelo classificador como numa edição comum, então um
serviço, uma tarefa do cron ou uma regra do udev que rode algo do piso é recusado aqui também. O arquivo novo é conferido
antes da troca, e a troca é um rename: ou fica o antigo inteiro, ou o novo inteiro.
"""
from __future__ import annotations

import configparser
import difflib
import json
import os
import re
import shutil
import stat
import tempfile

from .. import config
from ..registro import ErroFerramenta, booleano, conteudo, ferramenta, inteiro, texto
from . import _comum as c

CAMINHO = r"^/etc/[^\n]+$"
MAX_ARQUIVO = 200_000
PODE_LER_EM = ("/etc/", "/usr/lib/", "/usr/share/", "/run/systemd/")      # para onde os links do /etc apontam
UNIDADE = re.compile(r"\.(service|timer|socket|mount|automount|path|target|slice)$")
# onde a pasta de complementos não é "<arquivo>.d"
COMPLEMENTOS = {"/etc/sysctl.conf": "/etc/sysctl.d", "/etc/NetworkManager/NetworkManager.conf": "/etc/NetworkManager/conf.d"}
VALER = ((r"^/etc/sysctl", "sudo sysctl --system"), (r"^/etc/udev/", "sudo udevadm control --reload && sudo udevadm trigger"),
         (r"^/etc/NetworkManager/", "servico_controlar reload NetworkManager"), (r"^/etc/tmpfiles\.d/", "sudo systemd-tmpfiles --create"),
         (r"^/etc/modprobe\.d/", "vale quando o módulo carregar de novo (ou ao reiniciar)"),
         (r"^/etc/systemd/system/", "o daemon-reload já foi feito; falta reiniciar o serviço (servico_controlar)"),
         (r"^/etc/systemd/", "reinicie o serviço que lê este arquivo (servico_controlar)"),
         (r"^/etc/(environment|profile)", "vale na próxima sessão"))


def raiz() -> str:
    """Prefixo do sistema de arquivos: vazio, menos nos testes."""
    return config.var("GROS_RAIZ_TESTE", "") or ""


def resolver(pedido: str) -> str:
    """O caminho de verdade, com os links resolvidos."""
    if os.path.normpath(pedido) != pedido:
        raise ErroFerramenta("passe o caminho direto, sem '..', '//' nem barra no fim")
    r = raiz()
    real = os.path.realpath(r + pedido)
    if r:
        if not real.startswith(r + "/"):
            raise ErroFerramenta(f"o link sai do /etc ({real})")
        real = real[len(r):]
    return real


def _ctx_portao():
    import classificar
    return classificar, classificar.Ctx(home=os.path.expanduser("~"), cwd="/")


def _segredo(*caminhos: str) -> bool:
    k, cx = _ctx_portao()
    return any(k.eh_segredo(p, cx) or k.RE_SEGREDO_CRU.search(p) for p in caminhos)


def ler_real(real: str) -> tuple[str, os.stat_result] | None:
    """(texto, stat) ou None se não existe. Só arquivo comum, de texto, que o usuário lê."""
    try:
        fd = os.open(raiz() + real, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except PermissionError:
        raise ErroFerramenta(f"{real} só abre para o root, e esta ferramenta não lê como root: pode ter credencial. Quem vê é o "
                             f"dono, no terminal: sudo cat {real}")
    except OSError as e:
        raise ErroFerramenta(f"não consegui abrir {real}: {e.strerror}")
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ErroFerramenta(f"{real} não é um arquivo comum")
        dados = f.read(MAX_ARQUIVO + 1)
    if len(dados) > MAX_ARQUIVO:
        raise ErroFerramenta(f"{real} é grande demais ({st.st_size} bytes)")
    try:
        t = dados.decode("utf-8")
    except UnicodeDecodeError:
        t = "\x00"
    if "\x00" in t:
        raise ErroFerramenta(f"{real} não é texto UTF-8")
    return t, st


def pacote_de(ctx, real: str) -> tuple[str | None, bool | None]:
    """(pacote dono, mudou em relação ao que ele trouxe?)."""
    r = ctx.rodar(["dpkg-query", "-S", "--", re.sub(r"([*?\[\]\\])", r"\\\1", real)], timeout=15)
    dono = r.out.partition(": ")[0].split(",")[0].split(":")[0].strip() if r.ok else ""
    if not dono or " " in dono:                                       # "diversion by x from: …" não é dono
        return None, None
    m = re.search(rf"^ {re.escape(real)} ([0-9a-f]{{32}})", ctx.rodar(["dpkg-query", "-W", "-f=${Conffiles}\n", dono], timeout=15).out, re.M)
    if not m:
        return dono, None
    import hashlib
    with open(raiz() + real, "rb") as f:
        return dono, hashlib.md5(f.read(), usedforsecurity=False).hexdigest() != m.group(1)


def pasta_de_complementos(real: str) -> str | None:
    """A pasta em que um arquivo pequeno muda só o que interessa, se o programa tem uma."""
    if real.startswith("/etc/systemd/system/") and UNIDADE.search(real):
        base = os.path.basename(real)
        return real + ".d" if any(os.path.exists(f"{raiz()}{p}/{base}") for p in ("/usr/lib/systemd/system", "/run/systemd/system")) else None
    p = COMPLEMENTOS.get(real, real + ".d")
    if os.path.isdir(raiz() + p) or re.match(r"^/etc/systemd/[a-z]+\.conf$", real):
        return p
    return None


def _dono(st: os.stat_result) -> str:
    import grp                                       # só aqui: o --doc também roda fora do Linux
    import pwd

    def nome(numero, base):
        try:
            return base(numero)[0]
        except KeyError:
            return str(numero)
    return f"{nome(st.st_uid, pwd.getpwuid)}:{nome(st.st_gid, grp.getgrgid)}"


@ferramenta("config_ler", "Ler configuração",
            "Lê um arquivo de /etc (ou lista uma pasta): texto com credencial trocada por ***, dono, permissão, de que pacote é, "
            "se foi mudado em relação ao original e os complementos em <arquivo>.d. Não lê como root nem abre arquivo de senha.",
            "leitura",
            {"caminho": texto("Caminho em /etc.", CAMINHO, minimo=6, maximo=300),
             "linha": inteiro("A partir de que linha.", 1, 100_000, 1), "linhas": inteiro("Quantas linhas.", 1, 1000, 400)}, ["caminho"])
def config_ler(a, ctx):
    real = resolver(a["caminho"])
    if _segredo(a["caminho"], real):
        raise ErroFerramenta("recusado: este arquivo guarda credencial; quem vê é o dono")
    if not real.startswith(PODE_LER_EM):
        raise ErroFerramenta(f"recusado: o link leva para fora da configuração do sistema ({real})")
    link = {"link_para": real} if real != a["caminho"] else {}
    if os.path.isdir(raiz() + real):
        try:
            nomes = sorted(os.listdir(raiz() + real))
        except PermissionError:
            raise ErroFerramenta(f"a pasta {real} só abre para o root")
        return {"caminho": a["caminho"], **link, "pasta": [n + ("/" if os.path.isdir(f"{raiz()}{real}/{n}") else "") for n in nomes[:300]],
                "total": len(nomes)}
    lido = ler_real(real)
    if lido is None:
        d = os.path.dirname(real)
        perto = sorted(os.listdir(raiz() + d))[:40] if os.path.isdir(raiz() + d) and os.access(raiz() + d, os.R_OK) else []
        raise ErroFerramenta(f"não existe: {real}", {"na_pasta": perto})
    t, st = lido
    visivel = c.sem_credencial(t)
    linhas = visivel.splitlines()
    ini = a["linha"] - 1
    pacote, mudado = pacote_de(ctx, real)
    comp = pasta_de_complementos(real)
    return {"caminho": a["caminho"], **link, "conteudo": "\n".join(linhas[ini: ini + a["linhas"]]), "total_de_linhas": len(linhas),
            "falta": max(0, len(linhas) - ini - a["linhas"]), "mascarado": visivel.count("***") > t.count("***"),
            "dono": _dono(st), "permissao": f"{stat.S_IMODE(st.st_mode):04o}",
            "pacote": pacote, "mudado_do_original": mudado, "pasta_de_complementos": comp,
            "complementos": sorted(os.listdir(raiz() + comp))[:50] if comp and os.path.isdir(raiz() + comp) else []}


# ---------------------------------------------------------------- escrever

def _ini(t: str) -> str | None:
    cp = configparser.ConfigParser(strict=False, interpolation=None, delimiters=("=",), comment_prefixes=("#", ";"), allow_no_value=False)
    try:
        cp.read_string(re.sub(r"\\\n\s*", " ", t))
    except configparser.Error as e:
        return str(e).replace("<string>", "arquivo")
    return None


def _yaml(t: str) -> str | None:
    import yaml
    try:
        list(yaml.safe_load_all(t))
    except yaml.YAMLError as e:
        return str(e)
    return None


def _unidade(ctx, real: str, t: str, pasta: str) -> tuple[str, str | None, list[str]]:
    """systemd-analyze verify na unidade, ou no complemento junto com uma cópia da unidade que ele muda."""
    m = re.match(r"^/etc/systemd/system/([^/]+)\.d/([^/]+\.conf)$", real)
    if m:
        r = ctx.rodar(["systemctl", "show", "--no-pager", "-p", "FragmentPath", "--", m.group(1)], timeout=15)
        origem = c.chave_valor(r.out).get("FragmentPath") or ""
        copia = os.path.join(pasta, m.group(1))
        if not origem.startswith("/") or not UNIDADE.search(m.group(1)) or not os.access(origem, os.R_OK):
            erro = _ini(t)
            return "sintaxe de INI (não achei a unidade para conferir junto)", erro, []
        shutil.copyfile(origem, copia)
        os.mkdir(copia + ".d")
        alvo, novo = copia, os.path.join(copia + ".d", m.group(2))
    else:
        alvo = novo = os.path.join(pasta, os.path.basename(real))
    with open(novo, "w", encoding="utf-8") as f:
        f.write(t)
    r = ctx.rodar(["systemd-analyze", "verify", "--man=no", alvo], timeout=60)
    if r.ausente:
        return "sintaxe de INI", _ini(t), []
    meus = [l.replace(pasta + "/", "") for l in (r.err + r.out).splitlines() if pasta in l or os.path.basename(alvo) in l]
    return "systemd-analyze verify", (" | ".join(meus[-5:]) or r.resumo_erro()) if not r.ok else None, [] if not r.ok else meus[:10]


def conferir(ctx, real: str, t: str, antigo: str | None) -> tuple[str, str | None, list[str]]:
    """(como conferi, erro ou None, avisos), pelo tipo do arquivo."""
    nome = os.path.basename(real)
    if nome.endswith(".json"):
        try:
            json.loads(t)
        except ValueError as e:
            return "sintaxe de JSON", str(e), []
        return "sintaxe de JSON", None, []
    if nome.endswith((".yaml", ".yml")):
        try:
            return "sintaxe de YAML", _yaml(t), []
        except ImportError:
            return "nenhuma: falta o python3-yaml", None, []
    if nome.endswith(".toml"):
        import tomllib
        try:
            tomllib.loads(t)
        except tomllib.TOMLDecodeError as e:
            return "sintaxe de TOML", str(e), []
        return "sintaxe de TOML", None, []
    if real.startswith("/etc/systemd/system/") and (UNIDADE.search(nome) or re.search(r"\.d/[^/]+\.conf$", real)):
        with tempfile.TemporaryDirectory(prefix="gros-config-") as pasta:
            return _unidade(ctx, real, t, pasta)
    if re.match(r"^/etc/sysctl(\.conf|\.d/[^/]+\.conf)$", real):
        ruins = [l for l in t.splitlines() if l.strip() and l.strip()[0] not in "#;" and not re.match(r"^\s*-?[\w.*/-]+\s*=\s*\S.*$", l)
                 and not re.match(r"^\s*-[\w.*/-]+\s*$", l)]
        return "formato do sysctl", f"linha fora do formato nome = valor: {ruins[0][:120]}" if ruins else None, []
    if real.startswith("/etc/udev/rules.d/") or t.startswith("#!") or nome.endswith(".sh"):
        with tempfile.NamedTemporaryFile("w", suffix="-" + nome, encoding="utf-8") as f:
            f.write(t)
            f.flush()
            if real.startswith("/etc/udev/"):
                r = ctx.rodar(["udevadm", "verify", "--no-summary", f.name], timeout=30)
                como = "udevadm verify"
            elif t.startswith("#!") and not re.match(r"#!\s*\S*/(env\s+)?(ba|da)?sh\b", t):
                return "nenhuma: o script não é de shell", None, []
            else:
                r, como = ctx.rodar(["bash", "-n", f.name], timeout=30), "bash -n"
            if r.ausente:
                return f"nenhuma: falta o programa de {como}", None, []
            return como, None if r.ok else r.resumo_erro().replace(f.name, nome), []
    ini = re.match(r"^/etc/(systemd|NetworkManager|sddm\.conf|xdg|samba)", real) or nome.endswith((".ini", ".desktop")) \
        or (antigo and re.search(r"^\[[^\]]+\]\s*$", antigo, re.M) and _ini(antigo) is None)
    if ini:
        return "sintaxe de INI", _ini(t), []
    return "nenhuma: não conheço o formato deste arquivo", None, []


def _gravar(ctx, real: str, t: str, st: os.stat_result | None) -> None:
    """Põe o arquivo novo ao lado, como root, confere o que chegou e troca pelo nome."""
    modo, uid, gid = (stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid) if st else (0o644, 0, 0)
    base, pasta = raiz(), os.path.dirname(real)
    novo = f"{pasta}/.{os.path.basename(real)}.gros-novo"
    dono = [] if base else ["-o", str(uid), "-g", str(gid)]            # no teste não há root para dar o dono
    para_o_dono = f"sudo nano {real}"
    with tempfile.TemporaryDirectory(prefix="gros-config-") as d:
        origem = os.path.join(d, "novo")
        with open(origem, "w", encoding="utf-8", newline="") as f:
            f.write(t)
        if not os.path.isdir(base + pasta):
            r = ctx.mudar(["install", "-d", "-m", "755", base + pasta], root=True, timeout=30, para_o_dono=para_o_dono)
            if not r.ok:
                raise ErroFerramenta(f"não consegui criar {pasta}: {r.resumo_erro()}")
        r = ctx.mudar(["install", "-m", f"{modo:o}", *dono, "-T", origem, base + novo], root=True, timeout=30, para_o_dono=para_o_dono)
        try:
            with open(base + novo, encoding="utf-8", newline="") as f:
                chegou = f.read()
        except OSError:
            chegou = None
        if r.ok and chegou == t:
            r = ctx.mudar(["mv", "-fT", base + novo, base + real], root=True, timeout=30)
            if r.ok:
                return
        ctx.mudar(["rm", "-f", base + novo], root=True, timeout=30)
        raise ErroFerramenta(f"não gravei, o arquivo antigo ficou como estava: "
                             + (r.resumo_erro() if not r.ok else "o que chegou no /etc não é o texto que mandei"))


@ferramenta("config_escrever", "Escrever configuração",
            "Troca o texto inteiro de um arquivo de /etc, ou cria um. Confere a sintaxe pelo tipo antes de trocar, mantém dono e "
            "permissão, devolve o diff e registra no etckeeper. Se o programa aceita complemento (<arquivo>.d), use a pasta dele "
            "em vez do arquivo do pacote. Use simular=true para ver o diff. Não escreve em sudo, ssh, contas, boot, discos, apt "
            "nem nas travas.", "sistema",
            {"caminho": texto("Caminho em /etc.", CAMINHO, minimo=6, maximo=300),
             "conteudo": conteudo("O arquivo inteiro, como deve ficar.", maximo=MAX_ARQUIVO, minimo=1),
             "arquivo_inteiro": booleano("Mexer no arquivo do pacote mesmo havendo pasta de complementos."),
             "simular": booleano("Só mostrar o diff e a conferência.")}, ["caminho", "conteudo"], timeout=120, destrutiva=True, idempotente=True)
def config_escrever(a, ctx):
    k, cx = _ctx_portao()
    real, novo = resolver(a["caminho"]), a["conteudo"] if a["conteudo"].endswith("\n") else a["conteudo"] + "\n"
    if not real.startswith("/etc/"):
        raise ErroFerramenta(f"recusado: o link leva para fora do /etc ({real})")
    if real.startswith("/etc/netplan/"):
        raise ErroFerramenta("recusado: a rede do GROS é do NetworkManager, e o netplan pode guardar a senha do Wi-Fi")
    classe, motivo = k.classificar("Write", {"file_path": real, "content": novo}, cx)       # o caminho e o que o texto manda rodar
    if classe in ("piso", "negado"):
        raise ErroFerramenta(f"recusado (piso fixo): {motivo}. Se for isso mesmo, é o dono que faz no terminal.")
    if os.path.isdir(raiz() + real):
        raise ErroFerramenta(f"{real} é uma pasta")
    acima = os.path.dirname(os.path.dirname(real)) if os.path.dirname(real).endswith(".d") else os.path.dirname(real)
    if not os.path.isdir(raiz() + acima):
        raise ErroFerramenta(f"a pasta {acima} não existe: confira o caminho")
    lido = ler_real(real)
    antigo, st = lido if lido else (None, None)
    if novo.count("***") > (antigo or "").count("***"):
        raise ErroFerramenta("recusado: o texto tem ***, que é credencial escondida por config_ler; gravar isso apagaria a de verdade. "
                             "Use um complemento só com o que muda, ou deixe para o dono.")
    soltas = [l for l in novo.splitlines() if l.strip()[:1] not in ("#", ";") and l not in (antigo or "").splitlines()]
    if any(c.sem_credencial(l) != l for l in soltas):
        raise ErroFerramenta("recusado: parece ter senha, token ou chave no texto (ou uma linha com mais de 4000 letras). Credencial é o "
                             "dono que põe, no terminal.")
    if antigo == novo:
        return {"caminho": real, "nota": "já está assim: nada a fazer"}
    comp = pasta_de_complementos(real) if not a["arquivo_inteiro"] else None
    if comp and (real.startswith("/etc/systemd/system/") or pacote_de(ctx, real)[0]):
        raise ErroFerramenta(f"{real} é do pacote e aceita complemento: escreva só o que muda em {comp}/90-local.conf, que sobrevive às "
                             "atualizações. Se precisar mesmo do arquivo inteiro, repita com arquivo_inteiro=true.",
                             {"sugestao": f"{comp}/90-local.conf"})
    como, erro, avisos = conferir(ctx, real, novo, antigo)
    if erro:
        raise ErroFerramenta(f"não gravei, o arquivo não passou na conferência ({como}): {c.sem_credencial(erro)[:800]}")
    diff = list(difflib.unified_diff((antigo or "").splitlines(), novo.splitlines(), real, real, "antes", "depois", lineterm=""))
    dados = {"caminho": real, "novo": antigo is None, "conferencia": como, "avisos": avisos, "diff": c.sem_credencial("\n".join(diff[:300])),
             "diff_cortado": max(0, len(diff) - 300),
             "para_valer": next((v for rx, v in VALER if re.match(rx, real)), "reinicie o programa que lê este arquivo")}
    if a["simular"]:
        return {"simulado": True, **dados}
    _gravar(ctx, real, novo, st)
    if real.startswith("/etc/systemd/system/"):
        ctx.mudar(["systemctl", "daemon-reload"], root=True, timeout=60)
    return {**dados, "resumo": f"{'criou' if antigo is None else 'mudou'} {real}"}
