#!/usr/bin/env python3
"""Roda roteiros de lab/vbox em ordem, na mesma máquina, e junta o resultado (ADR 0051). Quem chama é o na-nuvem.sh.

    python3 lab/qemu/lote.py --iso ARQ [--seguir] [--minutos N] [--cada N] 'ROTEIRO' ['ROTEIRO' ...]

ROTEIRO é a linha de comando do roteiro, a partir do nome dele. A palavra ISO vira o caminho da ISO e SAIDA, no começo de uma
palavra, a pasta dos relatórios.

Sem --seguir, para no primeiro que falhar: cada um parte do que o anterior deixou.
Com --seguir, a falha de um não cala os outros. A VM que o `instalar-iso.py … --manter` deixa é desligada e guardada num
snapshot, e cada roteiro seguinte que usa essa VM começa dele: nenhum herda o estrago do anterior. Se a instalação parou no
meio, o que depende dela é pulado, e pulado conta como falha; se ela terminou e só uma checagem reprovou, os outros rodam.

--minutos é o tempo do lote: o que não couber é pulado, e o que estiver rodando é encerrado a tempo de os relatórios voltarem.
Grava GROS_LAB/relatorios/resumo.md e a saída de cada roteiro em relatorios/NN-<roteiro>.log. Sai com 0 só se todos passaram.
"""
from __future__ import annotations

import argparse
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

VBOX = Path(__file__).resolve().parents[1] / "vbox"
sys.path.insert(0, str(VBOX))
import roteiro  # noqa: E402

BASE = "instalada"              # o snapshot de onde partem os roteiros que usam a VM instalada
SOBRA_MIN = 3                   # com menos que isto não vale começar mais um


@dataclass
class Lote:
    iso: str
    seguir: bool = False
    fim: float = float("inf")
    cada: float = 90
    vms: dict[str, str] = field(default_factory=dict)       # VM instalada neste lote -> "" ou por que não dá para usar
    linhas: list[tuple[str, str, float, str]] = field(default_factory=list)

    @property
    def relatorios(self) -> Path:
        return roteiro.LAB / "relatorios"

    def partes(self, linha: str) -> list[str]:
        saida = str(self.relatorios)
        return [self.iso if p == "ISO" else saida + p[5:] if p == "SAIDA" or p.startswith("SAIDA/") else p for p in shlex.split(linha)]

    # ---- a VM instalada
    def guardar_base(self, nome: str, rc: int, log: str) -> None:
        """Depois da instalação: desliga por dentro e tira o snapshot. O "interrompido" é o roteiro dizendo que não chegou ao fim."""
        self.vms[nome] = "a instalação não chegou ao fim"
        if rc and "interrompido: " in log or roteiro.vm("estado", nome, checar=False).stdout.strip() != "running":
            return
        from importlib import util
        spec = util.spec_from_file_location("instalar_iso", VBOX / "instalar-iso.py")
        instalar = util.module_from_spec(spec)
        spec.loader.exec_module(instalar)
        # o botão de energia, no Plasma, abre uma pergunta na tela em vez de desligar
        roteiro.vm("shell", nome, f"sync; echo '{instalar.SENHA}' | sudo -S systemctl poweroff", "--tempo", "20", checar=False)
        for _ in range(60):
            if roteiro.vm("estado", nome, checar=False).stdout.strip() == "poweroff":
                break
            time.sleep(2)
        roteiro.vm("desligar", nome, "--forcar", checar=False)
        r = roteiro.vm("snapshot", nome, "tirar", BASE, checar=False)
        self.vms[nome] = "" if r.returncode == 0 else f"não deu para guardar a VM instalada: {(r.stdout + r.stderr).strip()[-200:]}"

    def voltar(self, partes: list[str]) -> str:
        """Põe a VM do roteiro como a instalação a deixou. Devolve o motivo de ele não poder rodar, ou vazio."""
        for nome in (p.removeprefix("gros-lab-") for p in partes[1:]):
            if nome in self.vms:
                if not self.vms[nome]:
                    r = roteiro.vm("snapshot", nome, "voltar", BASE, checar=False)
                    if r.returncode:
                        return f"a VM {nome} não voltou ao começo: {(r.stdout + r.stderr).strip()[-200:]}"
                return self.vms[nome]
        return ""

    # ---- rodar
    def executar(self, partes: list[str], arq: Path, limite: float) -> tuple[int, str]:
        """Roda mostrando a saída na hora e guardando em arq. Passou do limite: Ctrl+C, para ele ainda gravar o relatório."""
        estourou = threading.Event()
        with open(arq, "w", encoding="utf-8") as log:
            p = subprocess.Popen([sys.executable, str(VBOX / partes[0]), *partes[1:]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", start_new_session=True)

            def cortar():
                estourou.set()
                for sinal, espera in ((signal.SIGINT, 45), (signal.SIGKILL, 5)):
                    try:
                        os.killpg(p.pid, sinal)
                        p.wait(espera)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
            relogio = threading.Timer(limite, cortar)
            relogio.start()
            for linha in p.stdout:
                print(linha, end="", flush=True)
                log.write(linha)
            rc = p.wait()
            relogio.cancel()
        texto = arq.read_text(encoding="utf-8")
        if estourou.is_set():
            return 124, texto + f"interrompido: passou de {limite / 60:.0f} min\n"
        return rc, texto

    def um(self, n: int, linha: str) -> int:
        partes = self.partes(linha)
        t0, resta = time.time(), self.fim - time.time()
        print(f"=== {linha}", flush=True)
        motivo = "acabou o tempo do lote" if resta < SOBRA_MIN * 60 else ""
        instala = partes[0] == "instalar-iso.py" and "--manter" in partes and "--nome" in partes
        if self.seguir and not motivo and not instala:
            motivo = self.voltar(partes)
        if motivo:
            print(f"=== pulado: {motivo}", flush=True)
            self.linhas.append(("pulado", linha, 0, motivo))
            return 1
        self.relatorios.mkdir(parents=True, exist_ok=True)
        limite = min(self.cada * 60, resta)
        rc, log = self.executar(partes, self.relatorios / f"{n:02d}-{Path(partes[0]).stem}.log", limite)
        durou = time.time() - t0
        print(f"=== saiu {rc} em {durou:.0f} s; {shutil.disk_usage(roteiro.LAB).free >> 30} GB livres", flush=True)
        self.linhas.append(("passou" if rc == 0 else "FALHOU", linha, durou, f"passou de {limite / 60:.0f} min" if rc == 124 else ""))
        if self.seguir and instala:
            self.guardar_base(partes[partes.index("--nome") + 1].removeprefix("gros-lab-"), rc, log)
        return rc

    def rodar(self, linhas: list[str]) -> int:
        primeiro = 0
        for n, linha in enumerate(linhas, 1):
            rc = self.um(n, linha)
            primeiro = primeiro or rc
            if rc and not self.seguir:
                break
        self.resumo()
        return primeiro

    def resumo(self) -> None:
        for estado, linha, durou, motivo in self.linhas:
            print(f"=== {estado:7s} {durou:5.0f} s  {linha}" + (f"  ({motivo})" if motivo else ""), flush=True)
        t = ["| Roteiro | Resultado | Tempo |", "|---|---|---|"]
        t += [f"| `{linha}` | {estado}{f': {motivo}' if motivo else ''} | {durou / 60:.1f} min |" for estado, linha, durou, motivo in self.linhas]
        self.relatorios.mkdir(parents=True, exist_ok=True)
        (self.relatorios / "resumo.md").write_text("\n".join(t) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("roteiros", nargs="+", metavar="ROTEIRO")
    ap.add_argument("--iso", required=True)
    ap.add_argument("--seguir", action="store_true")
    ap.add_argument("--minutos", type=float, default=float("inf"))
    ap.add_argument("--cada", type=float, default=90, help="minutos que um roteiro pode levar (padrão: 90)")
    a = ap.parse_args()
    return Lote(a.iso, a.seguir, time.time() + a.minutos * 60, a.cada).rodar(a.roteiros)


if __name__ == "__main__":
    sys.exit(main())
