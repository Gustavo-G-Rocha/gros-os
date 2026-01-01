"""Pendências e liberação única (plano 5.4; ADR 0038).

O portão nega o piso no nível 3 e guarda aqui a ação INTEIRA (ferramenta e alvo), num arquivo 0600 do usuário, com um
id curto. No registro (mudancas.jsonl) fica só o resumo, sem conteúdo de arquivo e com as credenciais redigidas.

  gros agent pendencias        lista
  gros agent liberar <id>      mostra a ação, pede SIM e a senha e cria a ficha (ficha.py) para ela
  gros agent liberar "<cmd>"   o mesmo para um comando que você digitou
  gros agent resolver <id>     dispensa sem liberar

O arquivo é do usuário e o agente roda como ele, então nada do que está escrito ali vale por si: a ficha sai do texto
que foi MOSTRADO ao dono, lido uma vez só. Quem adultera o arquivo só muda o que o dono lê antes de dizer SIM.
Usar, liberar e dispensar gravam um aviso com resolve=<id>, que tira a pendência das listas (registro.pendencias).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import ficha  # noqa: E402
import ganchos  # noqa: E402
import registro  # noqa: E402

RE_ID = re.compile(r"[0-9a-f]{12}")
# comandos de arquivo que o Claude Code reconhece e aos quais aplica as regras Read (docs oficiais, "permissions")
RE_LEITOR = re.compile(r"\b(cat|head|tail|sed|tee)\b")
RE_CAMINHO = re.compile(r"(?:~|/)[^\s'\";|&<>()]*")
DIAS = 7                      # o mesmo prazo de registro.pendencias
MAX_ARQUIVOS = 100
MAX_ALVO = 64 * 1024          # acima disso ninguém lê antes de dizer SIM
# estão em SEGREDOS_HOME do classificador, mas fora das regras deny de 10-gros-base.json: é configuração que o dono
# pode querer liberar uma vez, e uma regra deny ganha da ficha (tests/test_pendencias.py confere as duas listas)
LIBERAVEIS = (".claude.json", ".config/kwalletrc")


def pasta() -> str:
    return os.path.join(registro.estado_usuario(), "pendencias")


def _arquivo(pid: str) -> str:
    return os.path.join(pasta(), pid + ".json")


def ler(pid: str) -> dict | None:
    """A pendência guardada, ou None. O conteúdo é do usuário: só passa o que tem a forma certa."""
    if not RE_ID.fullmatch(pid):
        return None
    try:
        with open(_arquivo(pid), encoding="utf-8") as f:
            p = json.loads(f.read(8 * MAX_ALVO))
        if isinstance(p, dict) and all(isinstance(p.get(k), str) and p[k] for k in ("ferramenta", "alvo")):
            return dict(p, id=pid)
    except (OSError, ValueError, RecursionError):
        pass
    return None


def _guardar(pid: str, p: dict) -> None:
    os.makedirs(pasta(), mode=0o700, exist_ok=True)
    novo = _arquivo(pid) + ".novo"
    fd = os.open(novo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(fd, "w", encoding="utf-8") as f:
        json.dump(p, f)
    os.replace(novo, _arquivo(pid))


def _apagar(pid: str) -> None:
    try:
        os.unlink(_arquivo(pid))
    except OSError:
        pass


def _guardadas() -> list[dict]:
    """As que ainda valem, da mais antiga para a mais nova; as vencidas e o que passar do teto saem do disco."""
    try:
        pids = sorted(n[:-5] for n in os.listdir(pasta()) if n.endswith(".json") and RE_ID.fullmatch(n[:-5]))
    except OSError:
        return []
    corte = f"{int(time.time()) - DIAS * 86400:08x}"      # o id começa pelo relógio (registro.novo_id)
    for pid in [x for x in pids if x < corte] + pids[:-MAX_ARQUIVOS]:
        _apagar(pid)
    return [p for p in map(ler, pids) if p]


def visivel(texto: str) -> str:
    """Caractere que não aparece no terminal, ou que muda a ordem do que aparece, vira <U+XXXX>."""
    return "".join(c if c in "\n\t " or unicodedata.category(c) not in ("Cc", "Cf", "Co", "Cs", "Zl", "Zp", "Zs")
                   else f"<U+{ord(c):04X}>" for c in texto)


def _linha(texto) -> str:
    return visivel(" ".join(str(texto).split()))


def curto(ferramenta: str, entrada) -> str:
    """O alvo numa linha, sem conteúdo de arquivo: comando, caminho ou endereço."""
    return _linha(ganchos.alvo_de(ferramenta, entrada))


def _por_que_nao(ferramenta: str, entrada, alvo: str) -> str:
    """Por que a ficha não adiantaria, ou ""."""
    if ferramenta.startswith("mcp__gros__"):
        return "o gros-mcp recusa o piso também por dentro, com ou sem ficha. O dono faz pelo terminal"
    caminho = next((entrada[k] for k in ("file_path", "notebook_path", "path") if isinstance(entrada.get(k), str)), "")
    if caminho and ferramenta not in ("Bash", "Monitor") and coberto_pelo_deny(caminho):
        return "é credencial, e as regras deny da configuração do Claude Code valem mais que a ficha. O dono abre o arquivo"
    if ferramenta == "Bash" and RE_LEITOR.search(alvo) and any(map(coberto_pelo_deny, RE_CAMINHO.findall(alvo))):
        return "lê credencial, e as regras deny da configuração do Claude Code valem mais que a ficha. O dono roda o comando"
    if len(alvo) > MAX_ALVO:
        return "é grande demais para conferir numa tela. O dono faz pelo terminal"
    return ""


def coberto_pelo_deny(caminho: str) -> bool:
    from classificar import SEGREDOS_HOME, dentro
    casa = os.path.expanduser("~")
    p = os.path.normpath(os.path.join(casa, os.path.expanduser(caminho)))
    return re.fullmatch(r"\.env(\..+)?", os.path.basename(p)) is not None or \
        any(dentro(p, os.path.join(casa, s)) for s in SEGREDOS_HOME if s not in LIBERAVEIS)


def criar(ferramenta: str, entrada: dict, motivo: str, dados: dict) -> tuple[str, str]:
    """Guarda o que o portão negou. Devolve (id, ""), ou (id ou "", por que não dá para liberar)."""
    alvo = ficha.alvo(ferramenta, entrada)
    porque = _por_que_nao(ferramenta, entrada, alvo)
    for p in _guardadas():
        if p["ferramenta"] == ferramenta and p["alvo"] == alvo:
            if not p.get("liberada"):
                return p["id"], porque             # o agente insistiu: continua sendo a mesma pendência
            _apagar(p["id"])                       # liberada e não usada a tempo: esta é outra
    pid, nome = registro.novo_id(), curto(ferramenta, entrada)
    if not porque:
        try:
            _guardar(pid, {"ferramenta": ferramenta, "alvo": alvo, "ts": registro.agora_iso()})
        except OSError as e:
            porque = f"não consegui guardar a pendência ({e.strerror}). O dono faz pelo terminal"
    registro.anotar({"id": pid, "tipo": "pendencia", "origem": "portao", "ferramenta": ferramenta,
                     "alvo": registro.redigir(nome, 500), "classe": "piso", "motivo": motivo,
                     "sessao": dados.get("session_id"), "agente": dados.get("agent_type") or "principal",
                     "resumo": registro.redigir(("negado pelo piso" if porque else f"negado pelo piso (gros agent liberar {pid})")
                                                + f": {ferramenta} {nome}", 240)})
    return pid, porque


def _resolver(pid: str, resumo: str, origem: str) -> None:
    registro.anotar({"tipo": "aviso", "origem": origem, "resolve": pid, "resumo": resumo})


def usada(ferramenta: str, alvo: str) -> None:
    """O portão gastou a ficha desta ação."""
    registro.journal(f"ficha usada: {ferramenta}: {_linha(alvo)[:200]}", 5, evento="PreToolUse", decisao="ficha")
    for p in _guardadas():
        if p["ferramenta"] == ferramenta and p["alvo"] == alvo:
            _resolver(p["id"], f"liberação usada: {ferramenta}", "portao")
            _apagar(p["id"])


# ---------------------------------------------------------------- gros agent pendencias | liberar | resolver

def _erro(msg: str, codigo: int = 1) -> int:
    print(f"gros: {msg}", file=sys.stderr)
    return codigo


def _abertas() -> list[dict]:
    return registro.pendencias(registro.ler(giros=1), DIAS)


def listar() -> int:
    abertas = _abertas()
    if not abertas:
        print("nenhuma pendência.")
        return 0
    for p in abertas:
        pid = str(p["id"])
        print(f"[{pid}] {_linha(p.get('ts', '?'))} · {_linha(p.get('resumo') or p.get('texto') or '?')}")
        print("    " + (f"liberar 1×: gros agent liberar {pid} · " if ler(pid) else "só aviso, não se libera · ")
              + f"dispensar: gros agent resolver {pid}")
    return 0


def liberar(valor: str | None) -> int:
    if not valor:
        return _erro("uso: gros agent liberar <id>   (os ids estão em: gros agent pendencias)")
    if not sys.stdin.isatty():
        return _erro("'gros agent liberar' só roda num terminal de verdade, por você.")
    pid = valor if RE_ID.fullmatch(valor) else None
    if pid:
        p = ler(pid)
        if not p or p.get("liberada"):
            return _erro(f"não há o que liberar em {pid}: já foi resolvida, venceu ou era só um aviso. Veja: gros agent pendencias")
    else:
        p = {"ferramenta": "Bash", "alvo": valor}
    ferramenta, alvo = p["ferramenta"], p["alvo"]
    porque = _por_que_nao(ferramenta, {}, alvo)
    if porque:
        return _erro(f"isto não se libera por aqui: {porque}.")
    mostrado = visivel(alvo)
    print("Vai liberar UMA vez, por 10 minutos, exatamente isto:\n")
    print(f"  Ferramenta: {_linha(ferramenta)}")
    print("  O que ela vai fazer:\n")
    print("\n".join("    " + linha for linha in mostrado.split("\n")) + "\n")
    if mostrado != alvo:
        print("ATENÇÃO: há caracteres invisíveis no texto, marcados como <U+…>. Na dúvida, não libere.")
    if len(mostrado) > 1000 or mostrado.count("\n") > 20:
        print(f"São {len(mostrado)} caracteres em {mostrado.count(chr(10)) + 1} linhas: suba a tela e leia do começo.")
    try:
        resposta = input("Digite SIM para confirmar: ").strip()
    except EOFError:
        resposta = ""
    if resposta != "SIM":
        return _erro("cancelado.")
    cmd = ["/usr/bin/python3", "-I", ganchos.ajudante("ficha.py"), "criar-da-entrada"]
    if os.geteuid() != 0:
        # -k: pede a senha mesmo com uma guardada, e a regra PASSWD do sudoers a pede também a quem está no grupo gros-agent
        cmd = ["/usr/bin/sudo" if ganchos.PRODUCAO else "sudo", "-k", *cmd]
    r = subprocess.run(cmd, input=json.dumps({"ferramenta": ferramenta, "alvo": alvo}), text=True, stdout=subprocess.DEVNULL)
    if r.returncode != 0:
        return _erro("nada foi liberado.", r.returncode)
    if pid:
        _resolver(pid, f"liberada 1× pelo dono: {ferramenta}", "dono")
        try:
            _guardar(pid, dict(p, liberada=registro.agora_iso()))
        except OSError:
            pass
    print("Liberado. Peça ao Claude para repetir exatamente a mesma ação nos próximos 10 minutos.")
    return 0


def resolver(valor: str | None) -> int:
    if not valor:
        return _erro("uso: gros agent resolver <id>   (os ids estão em: gros agent pendencias)")
    if valor not in {str(p["id"]) for p in _abertas()}:
        return _erro(f"não achei a pendência {_linha(valor)}. Veja: gros agent pendencias")
    _resolver(valor, "pendência dispensada pelo dono", "dono")
    _apagar(valor)
    print(f"pendência {valor} dispensada; nada foi liberado.")
    return 0


def cli(acao: str, valor: str | None) -> int:
    return {"liberar": liberar, "resolver": resolver}.get(acao, lambda _: listar())(valor)
