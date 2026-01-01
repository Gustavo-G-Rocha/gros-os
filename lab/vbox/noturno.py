#!/usr/bin/env python3
"""Rodada noturna do laboratório e o histórico dela (plano 11 e critério 3 do Portão de Instalação Real).

    python lab/gros-lab noite [--iso ARQ] [--limpar]     # os casos de lab/noite.ini, em ordem
    python lab/gros-lab noite estado                     # noites verdes seguidas da ISO mais nova
    python lab/gros-lab noite agendar                    # mostra o comando do Agendador de Tarefas (não instala)
    python lab/gros-lab caso NOME --vm VM                # um caso só, numa VM que já existe
    python lab/gros-lab iso testar ISO [opções do instalar-iso.py]

A noite congela a forja, liga o vigia, instala a ISO mais nova numa VM e roda cada caso a partir do snapshot da VM
recém-instalada. Cada caso vira uma linha em GROS_LAB/historico.jsonl, com estado verde, vermelho, não existe ou pulado, e uma
pasta em GROS_LAB/relatorios/. "noite" e "caso" saem com 0 só se tudo ficou verde; 2 quer dizer que a noite nem rodou.
"""
from __future__ import annotations

import argparse
import configparser
import ctypes
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import forja
import guarda
import limpar
import roteiro
import vm

AQUI = Path(__file__).resolve().parent
INI = AQUI.parent / "noite.ini"
HISTORICO = vm.LAB / "historico.jsonl"
MINIMO = {"instalacao", "navegacao"}        # sem os dois verdes não há noite verde, diga o que disser o noite.ini
NOITES = 3
MOTIVO = "noite: "                          # começo do texto da janela que a noite abre
BASE = "noite-base"


@dataclass
class Caso:
    nome: str
    comando: str
    formato: str = "contrato"
    portao: bool = False
    base: bool = False
    propria: bool = False
    tempo_min: float = 60


def ler_ini(arq: Path) -> tuple[dict[str, str], list[Caso]]:
    cp = configparser.ConfigParser(interpolation=None)
    cp.BOOLEAN_STATES = {"sim": True, "não": False, "nao": False}
    if not cp.read(arq, encoding="utf-8"):
        raise SystemExit(f"não achei {arq}")
    casos = []
    for sec in cp.sections():
        if sec.startswith("caso."):
            s, nome = cp[sec], sec[5:]
            casos.append(Caso(nome, s["comando"], s.get("formato", "contrato"), s.getboolean("portao", False) or nome in MINIMO,
                              s.getboolean("base", False), s.get("vm") == "propria", s.getfloat("tempo_min", 60)))
    return dict(cp["noite"]), casos


# ------------------------------------------------------------------ ISO

def iso_mais_nova(edicao: str) -> Path | None:
    return max((vm.LAB / "iso").glob(f"gros-{edicao}-*.iso"), key=lambda p: p.stat().st_mtime, default=None)


def dados_da_iso(iso: Path) -> dict[str, str]:
    """Nome, sha256 calculado agora e o commit de onde saiu (gravado pelo forja.sh iso ao lado dela)."""
    if not iso.exists():
        raise SystemExit(f"não achei {iso}")
    with open(iso, "rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    lado = Path(f"{iso}.json")
    commit = ""
    if lado.exists():
        try:
            origem = json.loads(lado.read_text(encoding="utf-8"))
            esperado, commit = origem["sha256"], origem.get("commit", "")
        except (ValueError, KeyError, TypeError):
            raise SystemExit(f"{lado.name} está cortado ou sem o sha256: baixe a ISO de novo (lab/vbox/forja.sh iso)") from None
        if esperado != sha:
            raise SystemExit(f"{iso.name} mudou depois de baixada: o sha256 não bate com o {lado.name}")
    m = limpar.ISO.match(iso.name)
    return {"iso": iso.name, "sha256": sha, "commit": commit, "edicao": m.group(1) if m else ""}


# ------------------------------------------------------------------ histórico

def ler_historico() -> list[dict]:
    if not HISTORICO.exists():
        return []
    linhas = []
    for x in HISTORICO.read_text(encoding="utf-8").splitlines():
        try:
            linhas.append(json.loads(x))
        except ValueError:                  # o PC desligou no meio da escrita
            pass
    return linhas


def registrar(linha: dict) -> None:
    HISTORICO.parent.mkdir(parents=True, exist_ok=True)
    fim = HISTORICO.read_bytes()[-1:] if HISTORICO.exists() else b""
    with open(HISTORICO, "a", encoding="utf-8") as f:
        # linha cortada pela metade (o PC desligou na escrita): a de agora começa noutra, senão as duas se perdem
        f.write(("" if fim in (b"", b"\n") else "\n") + json.dumps(linha, ensure_ascii=False) + "\n")


def noite_de(quando: dt.datetime) -> dt.date:
    """23h de hoje e 2h de amanhã são a mesma noite; ela vira ao meio-dia."""
    return (quando - dt.timedelta(hours=12)).date()


def noites_verdes(historico: list[dict], sha: str, agora: dt.datetime) -> int:
    """Noites seguidas, até a última que já passou, com os casos do portão verdes para esta ISO. Vermelha ou pulada zera.
    Numa noite com várias rodadas, uma vermelha a deixa vermelha; uma pulada não testou nada, então a que rodou é que vale."""
    por_noite: dict[str, list[dict]] = {}
    for x in historico:
        if x.get("noite") and x.get("sha256") == sha and x.get("portao"):
            por_noite.setdefault(x["noite"], []).append(x)

    def verde(dia: dt.date) -> bool:
        linhas = por_noite.get(dia.isoformat(), [])
        return MINIMO <= {x["caso"] for x in linhas} and all(x["estado"] == "verde" for x in linhas)

    dia = noite_de(agora)
    if not any(x.get("noite") == dia.isoformat() for x in historico):       # a noite de agora ainda não rodou: vale até a anterior
        dia -= dt.timedelta(days=1)
    n = 0
    while verde(dia):
        n, dia = n + 1, dia - dt.timedelta(days=1)
    return n


# ------------------------------------------------------------------ rodar um caso

def adaptar_roteiro(caso: Caso, codigo: int, log: str) -> dict:
    """resultado.json a partir do relatório do roteiro.py (que não segue o contrato dos casos)."""
    achado = re.findall(r"relatório: (.+relatorio\.md)\s*$", log, re.M)
    if not achado or not Path(achado[-1]).exists():
        return {"caso": caso.nome, "passou": False, "falha": "o roteiro terminou sem relatório: " + " ".join(log.split())[-300:],
                "numeros": {}, "evidencias": []}
    rel = Path(achado[-1])
    texto = rel.read_text(encoding="utf-8")
    ruins = re.findall(r"^\| (.+?) \| sim \| FALHA \|$", texto, re.M) + re.findall(r"^- .*(interrompido: .+)$", texto, re.M)
    durou = re.search(r"\*\*Resultado: (PASSOU|FALHOU)\*\* em (\d+) s", texto)
    passou = codigo == 0 and bool(durou) and durou.group(1) == "PASSOU"
    return {"caso": caso.nome, "passou": passou, "falha": "" if passou else "; ".join(ruins) or f"saiu com código {codigo}",
            "numeros": {"duracao_s": int(durou.group(2))} if durou else {},
            "evidencias": [str(rel), *map(str, sorted(rel.parent.glob("*.png")))]}


def modo_da_instalacao(args: list[str]) -> str:
    """uefi, uefi+sb ou bios, lido como o instalar-iso.py lê; vazio se ele não vai instalar nada."""
    ap = argparse.ArgumentParser(prog="instalar-iso.py")
    roteiro.opcoes(ap)
    ap.add_argument("--so-conferir", action="store_true")
    a, _ = ap.parse_known_args(args)
    if a.so_conferir:
        return ""
    return "uefi+sb" if a.secureboot and a.firmware == "uefi" else a.firmware


def rodar_caso(caso: Caso, nome_vm: str, saida: Path, iso: Path | None, quando: dict, resta_min: float = 1e9) -> dict:
    """Roda e devolve a linha do histórico. "quando" traz o que é comum: noite, rodada e a ISO."""
    inicio = dt.datetime.now()
    linha = {**quando, "caso": caso.nome, "portao": caso.portao, "vm": vm.nome_vm(nome_vm), "saida": str(saida),
             "inicio": f"{inicio:%Y-%m-%dT%H:%M:%S}", "falha": ""}
    script, *resto = caso.comando.split()
    args = [p.format(iso=iso or "", vm=nome_vm, saida=saida) for p in resto]
    if script == "instalar-iso.py":         # o relatório monta com isto a tabela do critério 2
        linha["instalou_em"] = modo_da_instalacao(args)
    if not (AQUI / script).exists():
        return {**linha, "estado": "não existe", "fim": linha["inicio"], "falha": f"lab/vbox/{script} ainda não foi escrito"}
    saida.mkdir(parents=True, exist_ok=True)
    limite = min(caso.tempo_min, resta_min)
    print(f"[{inicio:%H:%M}] {caso.nome}…", flush=True)
    with open(saida / "log.txt", "w", encoding="utf-8") as log:
        p = subprocess.Popen([sys.executable, str(AQUI / script), *args], stdout=log, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONUTF8": "1"})
        try:
            codigo = p.wait(limite * 60)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            codigo = None
    arq = saida / "resultado.json"
    texto = (saida / "log.txt").read_text(encoding="utf-8", errors="replace")
    if codigo is None:
        r = {"passou": False, "falha": f"passou de {limite:.0f} min e foi encerrado"}
    elif caso.formato == "roteiro":
        r = adaptar_roteiro(caso, codigo, texto)
    else:
        try:
            r = json.loads(arq.read_text(encoding="utf-8"))
            r["passou"] = r.get("passou") is True and codigo == 0
        except (OSError, ValueError, AttributeError, TypeError):
            r = {"passou": False, "falha": f"não deixou um resultado.json que dê para ler (código {codigo}): " + " ".join(texto.split())[-300:]}
    if not r["passou"]:
        r["falha"] = str(r.get("falha") or f"saiu com código {codigo}")
        if pausas := [x for x in guarda.eventos_desde(inicio) if "pausou" in x]:
            r["falha"] += " (o vigia agiu durante o caso: " + "; ".join(pausas) + ")"
    fim = f"{dt.datetime.now():%Y-%m-%dT%H:%M:%S}"
    if caso.formato == "roteiro" or not arq.exists():
        arq.write_text(json.dumps({"caso": caso.nome, "vm": linha["vm"], "iso": linha.get("iso", ""), "inicio": linha["inicio"],
                                   "fim": fim, **r}, ensure_ascii=False, indent=1), encoding="utf-8")
    linha.update(estado="verde" if r["passou"] else "vermelho", fim=fim, falha="" if r["passou"] else r["falha"])
    return linha


def mostrar(linha: dict) -> None:
    print(f"   {linha['estado']:10s} {linha['caso']}" + (f": {linha['falha'][:200]}" if linha["falha"] else ""), flush=True)


# ------------------------------------------------------------------ a noite

def manter_acordado(ligado: bool) -> None:
    """Pede ao Windows para não suspender enquanto a noite roda; o pedido some com o processo."""
    if os.name == "nt":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x00000001 if ligado else 0))


def conferir_janela() -> None:
    dono = forja.JANELA.read_text(encoding="utf-8") if forja.JANELA.exists() else ""
    if dono and not dono.startswith(MOTIVO):        # com o nosso texto, sobrou de uma noite que morreu: a trava garante
        raise SystemExit(f"a janela de VM está com outra pessoa ({dono})")


def forja_volta() -> bool:
    """No fim ela tem de estar ligada: está agora, ou quem a congelou foi uma noite que morreu."""
    return forja.estado() == "running" or (forja.JANELA.exists() and forja.estado() == "saved")


def fechar_janela(religar: bool) -> None:
    if religar:
        forja.retomar()
    else:
        forja.JANELA.unlink(missing_ok=True)


def ram_da_noite(cfg: dict) -> int:
    """A VM mais o que o vigia exige livre: com menos que isso ele pausaria a VM no meio do primeiro caso."""
    return int((float(cfg["ram_gb"]) + vm.limites()["pausa_se_ram_livre_gb"]) * 1024)


def conferir_livre(cfg: dict, a_devolver: int = 0) -> None:
    livre, precisa = vm.ram_livre_mb(), ram_da_noite(cfg)
    if livre is not None and livre + a_devolver < precisa:
        raise SystemExit(f"faltou RAM: {livre + a_devolver} MB livres com a forja congelada, e a noite precisa de {precisa}. "
                         "Feche programas antes de deixar o PC para a noite")


def desligar_limpo(nome: str) -> None:
    """Desliga por dentro: o botão de energia, no Plasma, abre uma pergunta na tela em vez de desligar."""
    spec = importlib.util.spec_from_file_location("instalar_iso", Path(__file__).with_name("instalar-iso.py"))
    instalar = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(instalar)
    subprocess.run([sys.executable, str(Path(__file__).with_name("vm.py")), "shell", nome, "--tempo", "20",
                    f"sync; echo '{instalar.SENHA}' | sudo -S systemctl poweroff"], capture_output=True)
    for _ in range(60):
        if vm.estado(nome) in vm.SEM_RAM:
            return
        time.sleep(2)
    vm.desligar(SimpleNamespace(nome=nome, forcar=False))


def rodar_casos(casos: list[Caso], cfg: dict, iso: Path, quando: dict, pasta: Path) -> list[dict]:
    fim = dt.datetime.now() + dt.timedelta(hours=float(cfg.get("horas", 7)))
    linhas, tem_base, principal = [], False, cfg.get("vm", "noite")
    for caso in casos:
        nome = f"{principal}-{caso.nome}" if caso.propria else principal
        resta = (fim - dt.datetime.now()).total_seconds() / 60
        motivo = "acabou o tempo da noite" if resta <= 0 else ""
        if not motivo and not caso.propria and not caso.base:
            motivo = "" if tem_base else "a instalação não deixou uma VM para testar"
        existe = (AQUI / caso.comando.split()[0]).exists()
        try:
            if existe and not motivo and not caso.propria and not caso.base:
                vm.snapshot(SimpleNamespace(nome=nome, acao="voltar", rotulo=BASE))
            linha = rodar_caso(caso, nome, pasta / caso.nome, iso, quando, max(resta, 0)) if not (motivo and existe) else None
            if linha and caso.base and linha["estado"] == "verde":
                desligar_limpo(nome)
                vm.snapshot(SimpleNamespace(nome=nome, acao="tirar", rotulo=BASE))
                tem_base = True
        except (SystemExit, Exception) as e:        # o VirtualBox não obedeceu: é falha deste caso, a noite segue
            linha = {**quando, "caso": caso.nome, "portao": caso.portao, "vm": vm.nome_vm(nome), "estado": "vermelho",
                     "inicio": f"{dt.datetime.now():%Y-%m-%dT%H:%M:%S}", "falha": f"laboratório: {e}"}
        if linha is None:
            linha = {**quando, "caso": caso.nome, "portao": caso.portao, "vm": vm.nome_vm(nome), "estado": "pulado",
                     "inicio": f"{dt.datetime.now():%Y-%m-%dT%H:%M:%S}", "falha": motivo}
        registrar(linha)
        mostrar(linha)
        linhas.append(linha)
        if existe:
            try:                                    # a RAM é de uma VM por vez; a que falhou fica para olhar
                if caso.propria and linha["estado"] == "verde":
                    vm.destruir(SimpleNamespace(nome=nome))
                else:
                    vm.parar_ja(vm.nome_vm(nome))
            except SystemExit as e:
                print(f"   aviso: {e}", flush=True)
    if not any(x["estado"] == "vermelho" and x["vm"] == vm.nome_vm(principal) for x in linhas):
        vm.destruir(SimpleNamespace(nome=principal))
    return linhas


def noite(a) -> int:
    agora = dt.datetime.now()
    trava = vm.travar(vm.LAB / "noite.lock")
    if not trava:
        print("já há uma noite rodando")
        return 2
    cfg, casos = ler_ini(Path(a.ini))
    quando = {"noite": noite_de(agora).isoformat(), "rodada": f"{agora:%Y%m%d-%H%M}"}
    pasta = vm.LAB / "relatorios" / f"noite-{quando['rodada']}"
    da_noite = {"caso": "noite", "portao": False, "inicio": f"{agora:%Y-%m-%dT%H:%M:%S}"}
    registrar({**quando, **da_noite, "estado": "começou", "falha": ""})     # sem isto, noite cortada no meio nem apareceria na conta
    os.environ["GROS_LAB_NOITE"] = "1"
    manter_acordado(True)
    vigia, linhas, janela, religar, pulou = None, [], False, False, ""
    try:
        if a.limpar:
            limpar.limpar(sem_perguntar=True)
        iso = Path(a.iso).resolve() if a.iso else iso_mais_nova(cfg["edicao"])
        if not iso:
            raise SystemExit(f"não há ISO {cfg['edicao']} em {vm.LAB / 'iso'}")
        quando.update(dados_da_iso(iso))
        conferir_janela()
        conferir_livre(cfg, sum(v["ram"] for v in vm.ligadas() if v["nome"] == vm.FORJA))     # antes de incomodar quem usa a forja
        religar, janela = forja_volta(), True       # antes de congelar: se o congelamento falhar, o fim devolve a forja do mesmo jeito
        forja.pausar(MOTIVO + "rodada noturna")
        conferir_livre(cfg)
        vigia = subprocess.Popen([sys.executable, str(AQUI / "guarda.py")], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"noite {quando['noite']} · {iso.name} · {len(casos)} casos", flush=True)
        linhas = rodar_casos(casos, cfg, iso, quando, pasta)
    except (SystemExit, Exception) as e:            # o que for: a noite tem de ficar no histórico
        pulou = str(e) or repr(e)
    finally:
        if vigia:
            vigia.kill()
        if janela:
            try:
                fechar_janela(religar)
            except SystemExit as e:
                print(f"a forja não voltou: {e}. Rode: python lab/vbox/forja.py retomar", file=sys.stderr)
        manter_acordado(False)
        trava.close()
    if pulou:
        registrar({**quando, **da_noite, "estado": "pulado", "falha": pulou})
        print(f"noite pulada: {pulou}")
        return 2
    n = noites_verdes(ler_historico(), quando["sha256"], dt.datetime.now())
    print(f"noites verdes seguidas desta ISO: {n} de {NOITES}")
    return 0 if all(x["estado"] == "verde" for x in linhas) else 1


# ------------------------------------------------------------------ fora da noite

def avulso(caso: Caso, nome: str, iso: Path | None) -> int:
    """Um caso agora, sem contar como noite."""
    rodada = f"{dt.datetime.now():%Y%m%d-%H%M}"
    quando = {"noite": None, "rodada": rodada, **(dados_da_iso(iso) if iso else {})}
    linha = rodar_caso(caso, nome, vm.LAB / "relatorios" / f"caso-{rodada}-{caso.nome}", iso, quando)
    registrar(linha)
    mostrar(linha)
    print(f"   {linha['saida']}")
    return 0 if linha["estado"] == "verde" else 1


def um_caso(a) -> int:
    achado = next((c for c in ler_ini(Path(a.ini))[1] if c.nome == a.nome), None)
    if not achado:
        raise SystemExit(f"não há caso {a.nome!r} em {a.ini}")
    if "{iso}" in achado.comando and not a.iso:
        raise SystemExit("este caso instala a ISO: diga qual com --iso")
    return avulso(achado, a.vm, Path(a.iso).resolve() if a.iso else None)


def testar_iso(a, extras: list[str]) -> int:
    # a-fraco é o que cabe com o Windows em uso; vem antes para o --perfil de quem chamou valer. O nome vai sempre: sem ele
    # o roteiro usa o padrão dele, que pode ser uma VM guardada, e começa por destruí-la
    script = "testar-iso.py" if a.so_boot else "instalar-iso.py"
    return avulso(Caso("boot" if a.so_boot else "instalacao", f"{script} {{iso}} --nome {{vm}} --perfil a-fraco {' '.join(extras)}", "roteiro", tempo_min=180),
                  a.nome or "iso-teste", Path(a.iso).resolve())


def estado(a) -> int:
    iso = Path(a.iso).resolve() if a.iso else iso_mais_nova(ler_ini(Path(a.ini))[0]["edicao"])
    if not iso:
        print("não há ISO")
        return 1
    d, historico = dados_da_iso(iso), ler_historico()
    print(f"{d['iso']} ({d['sha256'][:12]}): {noites_verdes(historico, d['sha256'], dt.datetime.now())} de {NOITES} noites verdes seguidas")
    ultima = max((x["rodada"] for x in historico if x.get("noite")), default="")
    for x in historico:
        if x["rodada"] == ultima and x.get("noite"):
            mostrar(x)
    return 0


def agendar(a) -> int:
    script = AQUI.parent / "gros-lab"
    print(f"""# Cole no PowerShell (não precisa de administrador). Roda todo dia às {a.hora}, com você conectado no Windows;
# acorda o PC se ele estiver suspenso. A noite precisa de {ram_da_noite(ler_ini(Path(a.ini))[0]) >> 10} GB de RAM livres com a forja congelada: feche os programas antes de sair.
$acao = New-ScheduledTaskAction -Execute '{sys.executable}' -Argument '"{script}" noite --limpar' -WorkingDirectory '{vm.REPO}'
$hora = New-ScheduledTaskTrigger -Daily -At {a.hora}
$opcoes = New-ScheduledTaskSettingsSet -WakeToRun -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 10)
Register-ScheduledTask -TaskName 'GROS noite' -Action $acao -Trigger $hora -Settings $opcoes

# Para desligar:
# Unregister-ScheduledTask -TaskName 'GROS noite' -Confirm:$false""")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ini", default=str(INI))
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("noite"); p.add_argument("--iso"); p.set_defaults(f=noite)
    p.add_argument("--limpar", action="store_true", help="antes, apaga o que sobra se passar da cota de disco")
    p = sub.add_parser("estado"); p.add_argument("--iso"); p.set_defaults(f=estado)
    p = sub.add_parser("agendar"); p.add_argument("--hora", default="02:00", type=lambda h: f"{dt.time.fromisoformat(h):%H:%M}"); p.set_defaults(f=agendar)
    p = sub.add_parser("caso"); p.add_argument("nome"); p.add_argument("--vm", required=True); p.add_argument("--iso"); p.set_defaults(f=um_caso)
    p = sub.add_parser("iso"); p.add_argument("iso"); p.add_argument("--nome"); p.add_argument("--so-boot", action="store_true")
    a, extras = ap.parse_known_args()
    if a.cmd == "iso":
        return testar_iso(a, extras)
    if extras:
        ap.error(f"não conheço: {' '.join(extras)}")
    return a.f(a)


if __name__ == "__main__":
    sys.exit(main())
