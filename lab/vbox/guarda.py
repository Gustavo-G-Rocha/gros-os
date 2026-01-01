#!/usr/bin/env python3
"""Vigia do laboratório (plano 9.5.2): devolve a RAM do PC quando ela aperta.

    python lab/gros-lab guarda            # fica rodando; Ctrl+C sai
    python lab/gros-lab guarda --uma-vez  # uma leitura, sem pausar nada

Lê a RAM livre do Windows a cada poucos segundos. Abaixo do limite do lab/lab.conf guarda em disco as VMs de teste
ligadas, a maior primeiro, e por último a forja (pela janela do forja.py, então quem usa o forja.sh espera). Retoma, a
última pausada primeiro, quando a RAM da VM cabe sem voltar para baixo do limite. A temperatura vem do contador de zona
térmica do Windows, que não pede administrador; se o PC não tiver, o vigia diz que não mede.
Anota tudo em GROS_LAB/guarda.log. Só retoma o que ele mesmo pausou.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
import time
from types import SimpleNamespace

import forja
import vm

CADA = 5                # segundos entre leituras
LEITURAS = 2            # leituras ruins seguidas antes de pausar: um pico curto não derruba um teste
CADA_TEMPERATURA = 60   # abrir o PowerShell custa caro
MOTIVO = "guarda: "     # começo do texto da janela que o vigia abre
TEMPERATURA = ("(Get-CimInstance Win32_PerfFormattedData_Counters_ThermalZoneInformation -ErrorAction Stop | "
               "Measure-Object HighPrecisionTemperature -Maximum).Maximum")


def temperatura_c() -> float | None:
    if sys.platform != "win32":
        return None
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", TEMPERATURA], capture_output=True, text=True, timeout=30)
        c = int(r.stdout.strip()) / 10 - 273.15         # o contador vem em décimos de kelvin
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return round(c, 1) if 0 < c < 130 else None


def anotar(texto: str) -> None:
    linha = f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {texto}"
    print(linha, flush=True)
    with open(vm.LAB / "guarda.log", "a", encoding="utf-8") as f:
        f.write(linha + "\n")


def eventos_desde(inicio: dt.datetime) -> list[str]:
    """Linhas do guarda.log de um horário para cá: a noite usa para dizer que um caso caiu por falta de RAM."""
    arq = vm.LAB / "guarda.log"
    linhas = arq.read_text(encoding="utf-8").splitlines() if arq.exists() else []
    return [x for x in linhas if x[:19] >= f"{inicio:%Y-%m-%d %H:%M:%S}"]


class Guarda:
    def __init__(self, ler_ram=vm.ram_livre_mb, ler_temperatura=temperatura_c):
        self.ler_ram, self.ler_temperatura = ler_ram, ler_temperatura
        lim = vm.limites()
        self.limite = int(lim["pausa_se_ram_livre_gb"] * 1024)
        self.quente = lim["pausa_se_temperatura_c"]
        self.arq = vm.LAB / "guarda.json"
        self.pausadas: list[str] = json.loads(self.arq.read_text(encoding="utf-8")) if self.arq.exists() else []
        self.ruins, self.temp, self.temp_em, self.sem_saida = 0, None, 0.0, False

    def passo(self) -> None:
        livre = self.ler_ram()
        if livre is None:
            raise SystemExit("não consigo ler a RAM livre deste sistema")
        if time.time() - self.temp_em > CADA_TEMPERATURA:
            self.temp, self.temp_em = self.ler_temperatura(), time.time()
        calor = self.temp is not None and self.temp >= self.quente
        if livre >= self.limite and not calor:
            self.ruins, self.sem_saida = 0, False
            if self.temp is None or self.temp < self.quente - 10:
                self.retomar_uma(livre)
            return
        self.ruins += 1
        if self.ruins >= LEITURAS:
            self.ruins = 0
            self.pausar_uma(f"{livre} MB livres (limite {self.limite})" + (f", {self.temp} °C" if calor else ""))

    def pausar_uma(self, motivo: str) -> None:
        ligadas = [v for v in vm.ligadas() if v["estado"] == "running"]
        # VM com a pasta em outro GROS_LAB é de outro laboratório (uma prova isolada, por exemplo): não é deste vigia
        testes = sorted((v for v in ligadas if v["nome"] != vm.FORJA and vm.pasta(v["nome"]).exists()), key=lambda v: -v["ram"])
        try:
            if testes:
                nome = testes[0]["nome"]
                vm.pausar(SimpleNamespace(nome=nome))
            elif any(v["nome"] == vm.FORJA for v in ligadas) and not forja.JANELA.exists():     # com a janela aberta, alguém já está congelando a forja
                nome = vm.FORJA
                forja.pausar(MOTIVO + motivo, espera_min=1)
            else:
                if not self.sem_saida:
                    anotar(f"{motivo}, e não há VM do laboratório para pausar: feche programas")
                self.sem_saida = True
                return
        except SystemExit as e:
            anotar(f"não consegui pausar: {e}")
            return
        self.pausadas.append(nome)
        self.guardar()
        anotar(f"pausou {nome}: {motivo}")

    def retomar_uma(self, livre: int) -> None:
        for nome in reversed(self.pausadas[:]):
            d = vm.info_exata(nome)
            janela = forja.JANELA.read_text(encoding="utf-8") if forja.JANELA.exists() else ""
            if d.get("VMState") != "saved" or (nome == vm.FORJA and not janela.startswith(MOTIVO)):
                self.pausadas.remove(nome)          # alguém já a religou, apagou ou assumiu a janela
                self.guardar()
                continue
            ram, cpus = int(d["memory"]), int(d["cpus"])
            if livre < self.limite + ram:
                continue
            try:
                vm.conferir_cota(nome, ram, cpus, vm.de_noite(None), ligando=False)
                forja.retomar() if nome == vm.FORJA else vm.retomar(SimpleNamespace(nome=nome))
            except SystemExit as e:
                anotar(f"ainda não deu para retomar {nome}: {e}")
                return
            self.pausadas.remove(nome)
            self.guardar()
            anotar(f"retomou {nome}: {livre} MB livres")
            return

    def guardar(self) -> None:
        self.arq.write_text(json.dumps(self.pausadas), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--uma-vez", action="store_true", help="mostra a leitura e sai")
    a = ap.parse_args()
    g = Guarda()
    if a.uma_vez:
        t = temperatura_c()
        print(f"RAM livre: {vm.ram_livre_mb()} MB (pausa abaixo de {g.limite}) · temperatura: "
              + (f"{t} °C (pausa em {g.quente:.0f})" if t is not None else "não mede neste PC"))
        print("pausadas pelo vigia:", ", ".join(g.pausadas) or "nenhuma")
        return 0
    trava = vm.travar(vm.LAB / "guarda.lock")
    if not trava:
        print("o vigia já está rodando")
        return 0
    t = temperatura_c()
    anotar(f"vigia ligado: pausa abaixo de {g.limite} MB livres" + ("" if t is not None else "; temperatura não medida neste PC"))
    try:
        while True:
            g.passo()
            time.sleep(CADA)
    except KeyboardInterrupt:
        anotar("vigia desligado" + (f"; continuam pausadas: {', '.join(g.pausadas)}" if g.pausadas else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
