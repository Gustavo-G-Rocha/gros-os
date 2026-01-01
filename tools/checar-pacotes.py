#!/usr/bin/env python3
"""Confere que todo pacote citado pelo GROS existe de verdade (princípio "medir antes de afirmar").

  - `depende` do metapacotes.ini, Depends/Recommends dos packages/*/control e iso/pacotes-live.txt
        -> precisam ter candidato no archive do Ubuntu 26.04 (apt-cache dentro de um chroot resolute)
  - `fornecedor` que começa com ros-<distro>-
        -> precisa estar liberado no rosdistro oficial (distribution.yaml, com versão). Liberado não quer
           dizer que o .deb já saiu: isso quem confere é o tools/checar-fornecedores.py

Uso (root):  tools/checar-pacotes.py [--chroot DIR] [--rosdistro ARQUIVO.yaml] [--tamanho]
Sai com 1 se faltar algum pacote do archive ou do ROS.
"""
from __future__ import annotations

import argparse
import configparser
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ROSDISTRO_URL = "https://raw.githubusercontent.com/ros/rosdistro/master/{d}/distribution.yaml"


def deps_de_control(texto: str) -> list[str]:
    nomes = []
    for campo in ("Depends", "Recommends"):
        m = re.search(rf"^{campo}:(.*?)(?=^\S|\Z)", texto, re.S | re.M)
        if not m:
            continue
        for item in m.group(1).replace("\n", " ").split(","):
            for alt in item.split("|"):
                n = alt.strip().split(" ")[0].split(":")[0]
                if n and not n.startswith("gros-") and "${" not in n:
                    nomes.append(n)
    return nomes


def coletar():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages" / "metapacotes.ini", encoding="utf-8")
    archive: dict[str, set[str]] = {}
    fornecedor: dict[str, set[str]] = {}
    flatpak: dict[str, set[str]] = {}
    for nome in cp.sections():
        for p in cp[nome].get("depende", "").split():
            archive.setdefault(p, set()).add(nome)
        for p in cp[nome].get("fornecedor", "").split():
            fornecedor.setdefault(p, set()).add(nome)
        for p in cp[nome].get("flatpak", "").split():
            flatpak.setdefault(p, set()).add(nome)
    for control in sorted((RAIZ / "packages").glob("*/control")):
        for p in deps_de_control(control.read_text(encoding="utf-8")):
            archive.setdefault(p, set()).add(control.parent.name)
    # o que a receita da ISO instala direto (etapa "sistema" do iso/construir.sh)
    for linha in (RAIZ / "iso" / "pacotes-live.txt").read_text(encoding="utf-8").splitlines():
        if linha.strip() and not linha.lstrip().startswith("#"):
            archive.setdefault(linha.strip(), set()).add("iso/pacotes-live.txt")
    return cp, archive, fornecedor, flatpak


def candidatos(chroot: str, nomes: list[str]) -> dict[str, str]:
    out = {}
    for i in range(0, len(nomes), 200):
        r = subprocess.run(["chroot", chroot, "apt-cache", "policy", *nomes[i:i + 200]], capture_output=True, text=True)
        atual = None
        for linha in r.stdout.splitlines():
            if linha and not linha.startswith(" "):
                atual = linha.rstrip(":")
            elif "Candidate:" in linha and atual:
                out[atual] = linha.split("Candidate:")[1].strip()
    # pacotes virtuais (sem candidato próprio, mas fornecidos por outro)
    for n in nomes:
        if out.get(n, "(none)") == "(none)":
            r = subprocess.run(["chroot", chroot, "apt-cache", "showpkg", n], capture_output=True, text=True)
            prov = r.stdout.split("Reverse Provides:")[-1].strip() if "Reverse Provides:" in r.stdout else ""
            if prov:
                out[n] = "virtual"
    return out


def ros_liberados(distro: str, arquivo: str | None) -> set[str]:
    import yaml  # python3-yaml
    if arquivo:
        dados = yaml.safe_load(open(arquivo, encoding="utf-8"))
    else:
        with urllib.request.urlopen(ROSDISTRO_URL.format(d=distro), timeout=60) as f:
            dados = yaml.safe_load(f.read())
    nomes = set()
    for repo, info in dados["repositories"].items():
        rel = info.get("release")
        if rel and rel.get("version"):      # "release" sem versão = só o lugar reservado, nada foi liberado
            nomes.update(rel.get("packages", [repo]))
    return nomes


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chroot", default="/srv/gros-lab/chroots/resolute")
    ap.add_argument("--rosdistro", help="distribution.yaml local (senão baixa do GitHub)")
    ap.add_argument("--tamanho", action="store_true", help="simula a instalação de cada metapacote e mostra o tamanho")
    ap.add_argument("--sem-update", action="store_true", help="não roda apt-get update no chroot antes de conferir")
    a = ap.parse_args()
    if not a.sem_update:
        # listas velhas no chroot = falso "FALTA" (foi o que aconteceu na base criada pelo debootstrap só com main)
        r = subprocess.run(["chroot", a.chroot, "apt-get", "update", "-qq"], capture_output=True, text=True)
        if r.returncode != 0:
            print(f"aviso: apt-get update no chroot falhou: {r.stderr.strip()[:300]}", file=sys.stderr)

    cp, archive, fornecedor, flatpak = coletar()
    dist = configparser.ConfigParser()
    dist.read(RAIZ / "distro.conf", encoding="utf-8")
    ros = dist["distro"]["ros"]

    cand = candidatos(a.chroot, sorted(archive))
    faltam = {n: sorted(q) for n, q in archive.items() if cand.get(n, "(none)") == "(none)"}
    snap = {n: sorted(q) for n, q in archive.items() if "snap" in cand.get(n, "")}
    print(f"archive Ubuntu: {len(archive) - len(faltam)}/{len(archive)} pacotes com candidato")
    for n, q in sorted(faltam.items()):
        print(f"  FALTA   {n}  (pedido por {', '.join(q)})")
    for n, q in sorted(snap.items()):
        print(f"  SNAP    {n} é só um atalho para snap  (pedido por {', '.join(q)})")

    prefixo = f"ros-{ros}-"
    nomes_ros = sorted(n for n in fornecedor if n.startswith(prefixo))
    faltam_ros = []
    try:
        liberados = ros_liberados(ros, a.rosdistro)
        faltam_ros = [n for n in nomes_ros if n[len(prefixo):].replace("-", "_") not in liberados]
        print(f"ROS 2 {ros} (rosdistro): {len(nomes_ros) - len(faltam_ros)}/{len(nomes_ros)} pacotes liberados")
        for n in faltam_ros:
            print(f"  FALTA   {n}  (pedido por {', '.join(sorted(fornecedor[n]))})")
    except Exception as e:
        print(f"ROS: não consegui conferir ({type(e).__name__}: {e})")
        faltam_ros = ["?"]
    outros = sorted(n for n in fornecedor if not n.startswith(prefixo))
    if outros:
        print(f"fornecedor, conferidos por tools/checar-fornecedores.py: {', '.join(outros)}")
    print(f"Flatpak ({len(flatpak)} IDs), conferidos por tools/checar-fornecedores.py")

    if a.tamanho:
        print("\ntamanho de cada metapacote sobre uma base mínima (apt-get --simulate, com Recommends):")
        for nome in cp.sections():
            deps = cp[nome].get("depende", "").split()
            if not deps:
                continue
            r = subprocess.run(["chroot", a.chroot, "apt-get", "install", "-o", "Debug::NoLocking=1", "--print-uris", "-qq", *deps],
                               capture_output=True, text=True)
            total = sum(int(l.split()[2]) for l in r.stdout.splitlines() if l.startswith("'") and len(l.split()) >= 3 and l.split()[2].isdigit())
            n = sum(1 for l in r.stdout.splitlines() if l.startswith("'"))
            erro = "" if r.returncode == 0 else "  ERRO: " + (r.stderr.strip().splitlines() or ["?"])[-1][:120]
            print(f"  {nome:32s} {n:5d} pacotes  {total / 2**20:8.0f} MB de download{erro}")

    return 1 if (faltam or snap or faltam_ros) else 0


if __name__ == "__main__":
    sys.exit(main())
