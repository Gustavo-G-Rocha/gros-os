#!/usr/bin/env python3
"""Passa um dispositivo USB (ESP32, Arduino) para uma VM de teste, só com a liberação do Gustavo (plano 9.5).

    python lab/gros-lab usb listar
    python lab/gros-lab usb liberar VID:PID [--minutos 120]   # o Gustavo digita, num terminal
    python lab/gros-lab usb anexar VM VID:PID                 # só funciona com a liberação valendo
    python lab/gros-lab usb recolher                          # devolve ao Windows e cancela a liberação

A liberação vale para um vid:pid e vence; ao vencer, o dispositivo volta sozinho para o Windows. Armazenamento (pendrive,
celular), teclado, mouse e chave de segurança são recusados sempre, e dispositivo que não dá para identificar também.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import vm

LIBERADO = vm.LAB / "usb-liberado.json"
MAX_MINUTOS = 480
PROIBIDAS = {"03": "teclado, mouse ou outro HID", "06": "câmera ou celular (guarda arquivos)", "08": "armazenamento",
             "09": "hub", "0B": "leitor de cartão"}
PNP_PROIBIDO = {"DiskDrive": "armazenamento", "CDROM": "armazenamento", "WPD": "celular (guarda arquivos)",
                "Keyboard": "teclado", "Mouse": "mouse", "HIDClass": "HID", "SmartCardReader": "leitor de cartão"}


def par(texto: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{4}:[0-9a-fA-F]{4}", texto):
        raise SystemExit(f"use VID:PID em hexadecimal, por exemplo 10c4:ea60 (veio: {texto})")
    return texto.lower()


def ligados() -> list[dict[str, str]]:
    itens = []
    for bloco in re.split(r"\n\s*\n", vm.vb("list", "usbhost")):
        d = {k.strip(): v.strip() for k, _, v in (x.partition(":") for x in bloco.splitlines())}
        if d.get("VendorId") and d.get("UUID"):
            vid, pid = (re.match(r"0x([0-9a-fA-F]{4})", d[c]).group(1).lower() for c in ("VendorId", "ProductId"))
            itens.append({"par": f"{vid}:{pid}", "uuid": d["UUID"], "estado": d.get("Current State", "?"),
                          "nome": f"{d.get('Manufacturer', '')} {d.get('Product', '')}".strip() or "sem nome"})
    return itens


def pnp(vidpid: str) -> list[dict]:
    """O que o Windows sabe do dispositivo e de cada interface dele."""
    vid, pid = par(vidpid).upper().split(":")
    cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_PnPEntity -Filter "
           f"\"DeviceID LIKE '%VID[_]{vid}&PID[_]{pid}%'\" | Select-Object DeviceID,PNPClass,Service,"
           "@{n='Compat';e={$_.CompatibleID -join ' '}} | ConvertTo-Json -Compress")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, encoding="utf-8", timeout=60)
    dados = json.loads(r.stdout) if r.stdout.strip() else []
    return dados if isinstance(dados, list) else [dados]


def recusa(vidpid: str, entidades: list[dict]) -> str:
    """Motivo para nunca passar este dispositivo; vazio se pode."""
    compat = " ".join(e.get("Compat") or "" for e in entidades).upper()
    # classe do dispositivo 00 e EF só dizem "veja as interfaces"
    classes = set(re.findall(r"\bUSB\\(?:DEV)?CLASS_([0-9A-F]{2})", compat)) - {"00", "EF"}
    for e in entidades:
        if (e.get("PNPClass") or "") in PNP_PROIBIDO:
            return PNP_PROIBIDO[e["PNPClass"]]
        if (e.get("Service") or "").upper() in ("USBSTOR", "UASPSTOR"):
            return "armazenamento"
    for c in sorted(classes & set(PROIBIDAS)):
        return PROIBIDAS[c]
    return "" if classes else "não consegui identificar o que ele é"


def liberacao() -> dict:
    """A liberação que está valendo; {} se não há ou venceu."""
    d = json.loads(LIBERADO.read_text(encoding="utf-8")) if LIBERADO.exists() else {}
    return d if d.get("ate", 0) > time.time() else {}


def listar(_a) -> None:
    lib = liberacao()
    for d in ligados():
        motivo = recusa(d["par"], pnp(d["par"]))
        situacao = f"recusado: {motivo}" if motivo else "LIBERADO" if lib.get("par") == d["par"] else "pode ser liberado"
        print(f"{d['par']}  {d['nome'][:40]:40s} {situacao}")
    if lib:
        print(f"liberação de {lib['par']} vence em {(lib['ate'] - time.time()) / 60:.0f} min")


def achar(vidpid: str) -> dict[str, str]:
    achados = [d for d in ligados() if d["par"] == vidpid]
    if len(achados) != 1:
        raise SystemExit(f"{vidpid} não está plugado" if not achados else f"há {len(achados)} dispositivos {vidpid}: deixe só um")
    if motivo := recusa(vidpid, pnp(vidpid)):
        raise SystemExit(f"{vidpid} ({achados[0]['nome']}) recusado: {motivo}")
    return achados[0]


def liberar(a, perguntar=input) -> None:
    vidpid = par(a.par)
    if os.environ.get("CLAUDECODE") or not sys.stdin.isatty():
        raise SystemExit(f"quem libera é o Gustavo, digitando num terminal: python lab/gros-lab usb liberar {vidpid}")
    if not 1 <= a.minutos <= MAX_MINUTOS:
        raise SystemExit(f"--minutos vai de 1 a {MAX_MINUTOS}")
    d = achar(vidpid)
    if perguntar(f"{d['nome']} vai poder entrar numa VM de teste por {a.minutos} min. Digite {vidpid} para liberar: ").strip().lower() != vidpid:
        raise SystemExit("nada foi liberado")
    recolher(None)
    LIBERADO.write_text(json.dumps({"par": vidpid, "ate": time.time() + a.minutos * 60}), encoding="utf-8")
    print(f"{vidpid} liberado por {a.minutos} min")


def anexar(a) -> None:
    vidpid, lib = par(a.par), liberacao()
    if lib.get("par") != vidpid:
        raise SystemExit(f"{vidpid} não está liberado. Peça para o Gustavo rodar: python lab/gros-lab usb liberar {vidpid}")
    if lib.get("vm"):
        raise SystemExit(f"{vidpid} já está em {lib['vm']}: recolha antes")
    n, d = vm.nome_vm(a.vm), achar(vidpid)
    if vm.estado(n) != "running":
        raise SystemExit(f"{n} não está ligada")
    vm.vb("controlvm", n, "usbattach", d["uuid"])
    LIBERADO.write_text(json.dumps({**lib, "vm": n, "uuid": d["uuid"]}), encoding="utf-8")
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_vencer"], creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"{d['nome']} ({vidpid}) está em {n} por mais {(lib['ate'] - time.time()) / 60:.0f} min")


def recolher(_a) -> None:
    d = json.loads(LIBERADO.read_text(encoding="utf-8")) if LIBERADO.exists() else {}
    if d.get("vm") and vm.estado(d["vm"]) not in vm.SEM_RAM:
        vm.vb("controlvm", d["vm"], "usbdetach", d["uuid"])       # se falhar, a liberação fica: alguém tem de ver
    LIBERADO.unlink(missing_ok=True)
    if d:
        print(f"{d['par']} recolhido")


def _vencer(_a) -> None:
    while liberacao():
        time.sleep(5)
    recolher(None)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for nome, f in (("listar", listar), ("recolher", recolher), ("_vencer", _vencer)):
        sub.add_parser(nome).set_defaults(f=f)
    p = sub.add_parser("liberar"); p.add_argument("par"); p.add_argument("--minutos", type=int, default=120); p.set_defaults(f=liberar)
    p = sub.add_parser("anexar"); p.add_argument("vm"); p.add_argument("par"); p.set_defaults(f=anexar)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
