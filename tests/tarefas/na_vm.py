"""rodar.py --vm: leva as tarefas para uma VM do laboratório já instalada, roda lá e traz o resultado.

Entra pela serial com o usuário de teste (instalar-iso.py), põe o nível pedido, copia tests/ pela própria serial e
roda uma tarefa por vez. Se o vm.py tiver `snapshot`, a VM volta ao ponto de partida antes de cada tarefa e no fim;
sem ele, quem desfaz é o limpar.sh. Com --com-ia a VM já tem o login do dono e o snapshot não é usado: voltar o disco
para antes de uma renovação do login derrubaria o login dele.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import importlib.util
import io
import json
import shlex
import sys
import tarfile
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
VBOX = AQUI.parents[1] / "lab" / "vbox"
PONTO = "tarefas-partida"
LA = "/var/tmp/gros-tests"
PEDACO = 3000                      # o tty corta linha com 4096 bytes


def pacote() -> bytes:
    """tests/ necessários, num .tar.gz igual a cada vez (bit de execução posto aqui: o Windows não o guarda)."""
    m = io.BytesIO()
    with tarfile.open(fileobj=m, mode="w:gz", compresslevel=9) as t:
        for base in ("tarefas", "injecao", "mcp_cliente.py"):
            raiz = AQUI.parent / base
            for p in sorted([raiz] if raiz.is_file() else [x for x in raiz.rglob("*") if x.is_file()]):
                if "__pycache__" in p.parts:
                    continue
                dados = p.read_bytes().replace(b"\r\n", b"\n")
                i = tarfile.TarInfo("tests/" + p.relative_to(AQUI.parent).as_posix())
                i.size, i.mode = len(dados), 0o755 if p.suffix in (".sh", ".py") else 0o644
                t.addfile(i, io.BytesIO(dados))
    return m.getvalue()


def enviar(r, Parou) -> None:
    dados = pacote()
    texto = base64.b64encode(dados).decode()
    r.sh(f"rm -rf {LA}; mkdir -p {LA}", 60)
    for i in range(0, len(texto), PEDACO):
        if r.sh(f"printf %s {texto[i:i + PEDACO]} >> {LA}/t.b64", 60)[0]:
            raise Parou("a serial perdeu um pedaço da cópia")
    cod, saida = r.sh(f"cd {LA} && base64 -d t.b64 > t.tgz && sha256sum t.tgz && tar xzf t.tgz && rm t.b64 t.tgz", 60)
    if cod or hashlib.sha256(dados).hexdigest() not in saida:
        raise Parou(f"a cópia das tarefas chegou diferente na VM: {saida[-300:]}")


def trazer(r, arquivo: str) -> bytes:
    """Um arquivo da VM, aos pedaços: a saída da serial também tem limite prático."""
    saida, n = b"", 60000
    while True:
        cod, texto = r.sh(f"tail -c +{len(saida) + 1} {shlex.quote(arquivo)} | head -c {n} | base64 -w 0", 120)
        if cod:
            raise RuntimeError(f"não consegui ler {arquivo} da VM: {texto[-200:]}")
        parte = base64.b64decode(texto.strip().split()[-1]) if texto.strip() else b""
        saida += parte
        if len(parte) < n:
            return saida


def rodar(op, lista, relatar) -> int:
    sys.path.insert(0, str(VBOX))
    from roteiro import SESSAO, Parou, Roteiro, vm

    spec = importlib.util.spec_from_file_location("instalar_iso", VBOX / "instalar-iso.py")
    inst = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(inst)
    usuario, senha = inst.USUARIO, inst.SENHA
    nivel = op.nivel or 2
    inicio = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    r = Roteiro("As 10 tarefas do operador, " + ("com IA" if op.com_ia else "sem IA"), op.vm)
    tem_snapshot = not op.com_ia and vm("snapshot", op.vm, "listar", checar=False).returncode == 0
    feitas, falta = [], ""

    def ligar() -> None:
        if vm("estado", op.vm).stdout.strip() != "running":
            r.girar_serial()
            vm("ligar", op.vm)
        r.entrar_pela_serial(usuario, senha)
        sudo()

    def sudo() -> None:
        r.sh(f"echo '{senha}' | sudo -S -v 2>/dev/null", 60)

    def preparar_vm() -> None:
        """Nível pedido e o usuário no grupo dele (vale para quem entra depois)."""
        cod, saida = r.sh(f"sudo -n /usr/lib/gros/agent/definir-nivel {nivel} && sudo -n usermod -aG gros-agent {usuario}", 120)
        if cod:
            raise Parou(f"não consegui pôr o agente no nível {nivel}: {saida[-300:]}")
        enviar(r, Parou)

    def entrar_na_sessao() -> None:
        """O grupo novo só vale num login novo; e o tema precisa do Plasma aberto."""
        r.girar_serial()
        vm("serial", op.vm, "exit\\n")
        time.sleep(3)
        vm("serial", op.vm, "\\n")
        r.entrar_pela_serial(usuario, senha, 120)
        sudo()

    def abrir_plasma() -> None:
        if r.sh(f"pgrep -u {usuario} -x plasmashell >/dev/null", 60)[0]:
            r.esperar_ate("pgrep -f sddm-greeter >/dev/null", 180)
            time.sleep(10)
            r.digitar(senha)
            r.tecla("enter")
            r.esperar_plasma(usuario, 300)

    try:
        ligar()
        if op.so_enviar:
            enviar(r, Parou)
            print(f"tests/tarefas e tests/injecao estão em {LA}/tests, na VM {op.vm}")
            return 0
        preparar_vm()
        if tem_snapshot:
            r.sh("sync", 60)
            vm("desligar", op.vm, tempo=300)
            if PONTO in vm("snapshot", op.vm, "listar", checar=False).stdout.splitlines():
                vm("snapshot", op.vm, "apagar", PONTO)
            vm("snapshot", op.vm, "tirar", PONTO)
            ligar()
        else:
            entrar_na_sessao()
        for i, t in enumerate(lista):
            if i and tem_snapshot:
                vm("snapshot", op.vm, "voltar", PONTO)
                ligar()
            if i == 0 or tem_snapshot:
                abrir_plasma()
            fora = f"{LA}/saida"
            opcoes = f"--nivel {nivel}" + (" --com-ia" if op.com_ia else "") + (f" --modelo {shlex.quote(op.modelo)}" if op.modelo else "")
            r.marco(f"{t.nome}: {t.titulo}")
            sudo()
            r.sh(f"rm -rf {fora}; ({SESSAO}; python3 {LA}/tests/tarefas/rodar.py {opcoes} --saida {fora} {t.nome}) "
                 f"> {LA}/tela.txt 2>&1; true", t.tempo + 1500)
            try:
                res = json.loads(trazer(r, f"{fora}/resultado.json"))
            except (RuntimeError, ValueError) as e:
                res = {"falha": f"sem resultado: {e}; tela: {r.sh(f'tail -c 600 {LA}/tela.txt', 60)[1]}", "tarefas": []}
            um = res["tarefas"][0] if res["tarefas"] else {"tarefa": t.nome, "titulo": t.titulo, "passou": False,
                                                           "aplica": True, "motivo": res["falha"]}
            if um.get("ia"):
                (op.saida / um["ia"]["transcricao"]).write_bytes(trazer(r, f"{fora}/{um['ia']['transcricao']}"))
            r.captura(t.nome)
            r.anotar(t.nome, um["passou"], um["motivo"] or um.get("conferencia", ""))
            feitas.append(um)
    except Parou as e:
        falta = str(e)
        r.anotar("roteiro até o fim", False, falta)
    if tem_snapshot and not falta:
        vm("snapshot", op.vm, "voltar", PONTO, checar=False)
        vm("snapshot", op.vm, "apagar", PONTO, checar=False)
    return relatar(op, inicio, feitas, falta, relatorio=str(r.relatorio()), com_snapshot=tem_snapshot)
