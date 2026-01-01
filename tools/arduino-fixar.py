#!/usr/bin/env python3
"""Fixa as versões do Arduino que o GROS instala (ADR 0027): baixa os índices oficiais e grava, em
packages/gros-core/raiz/usr/share/gros/arduino/, só o pedaço deles que usamos (Linux x86-64), com o endereço, o tamanho
e o SHA-256 de cada arquivo. Quem instala (tools/gros/cli/_dev_arduino.py) só aceita o que está ali.

    python3 tools/arduino-fixar.py          # depois de trocar uma versão nas listas abaixo

Depois: sudo make fumaca-toolchains GRUPOS=embarcado (compila de verdade, sem rede).
"""
import gzip
import json
import urllib.request
from pathlib import Path

SAIDA = Path(__file__).resolve().parent.parent / "packages/gros-core/raiz/usr/share/gros/arduino"
OFICIAL = "https://downloads.arduino.cc/packages/package_index.json"
HELTEC = "https://resource.heltec.cn/download/package_heltec_esp32_index.json"
BIBLIOTECAS_INDICE = "https://downloads.arduino.cc/libraries/library_index.json.gz"

# (índice, empacotador, arquitetura, versão). O esp32 é o do índice oficial do Arduino: assim a pessoa atualiza pelo
# programa sem acrescentar endereço nenhum.
PLACAS = [(OFICIAL, "arduino", "avr", "1.8.8"),
          (OFICIAL, "esp32", "esp32", "3.3.12"),
          (HELTEC, "Heltec-esp32", "esp32", "3.3.8")]
# RadioLib 7, não 8: a 8.0.0 (11/2026) mudou o begin() e os sketches que existem não compilam nela.
# As três depois da Heltec são dependências declaradas dela.
BIBLIOTECAS = {"RadioLib": "7.8.1", "Heltec ESP32 Dev-Boards": "2.1.6", "Adafruit GFX Library": None,
               "Adafruit BusIO": None, "heltec-eink-modules": None}
SISTEMAS = ("x86_64-linux-gnu", "x86_64-pc-linux-gnu")


def baixar(url):
    with urllib.request.urlopen(url, timeout=120) as r:
        d = r.read()
    return json.loads(gzip.decompress(d) if url.endswith(".gz") else d)


def numeros(versao):
    return [int(p) if p.isdigit() else -1 for p in versao.replace("-arduino", ".").replace("-", ".").split(".")]


def ferramenta(pacotes, dono, nome, versao):
    t = next(t for t in pacotes[dono]["tools"] if (t["name"], t["version"]) == (nome, versao))
    s = next(s for s in t["systems"] if s["host"] in SISTEMAS)
    return {"name": nome, "version": versao, "systems": [s]}


def main():
    indices = {u: {p["name"]: p for p in baixar(u)["packages"]} for u in (OFICIAL, HELTEC)}
    saida = {}

    def pacote(origem, nome):
        p = origem[nome]
        return saida.setdefault(nome, {**{k: p.get(k, "") for k in ("name", "maintainer", "websiteURL", "email")},
                                       "platforms": [], "tools": []})

    def por(origem, dono, nome, versao):
        lista = pacote(origem, dono)["tools"]
        if not any((t["name"], t["version"]) == (nome, versao) for t in lista):
            lista.append(ferramenta(origem, dono, nome, versao))

    # programas auxiliares do arduino-cli (porta serial, ctags): ele usa a versão mais nova que o índice mostrar
    for nome in sorted({t["name"] for t in indices[OFICIAL]["builtin"]["tools"]}):
        versoes = [t["version"] for t in indices[OFICIAL]["builtin"]["tools"] if t["name"] == nome]
        por(indices[OFICIAL], "builtin", nome, max(versoes, key=numeros))
    for url, dono, arq, versao in PLACAS:
        origem = {**indices[OFICIAL], **indices[url]}
        achadas = [p for p in origem[dono]["platforms"] if (p["architecture"], p["version"]) == (arq, versao)]
        if not achadas:
            raise SystemExit(f"{dono}:{arq}@{versao} não está em {url}")
        pacote(origem, dono)["platforms"].append(achadas[0])
        for d in achadas[0]["toolsDependencies"]:
            por(origem, d["packager"], d["name"], d["version"])

    todas = baixar(BIBLIOTECAS_INDICE)["libraries"]
    bibliotecas = []
    for nome, versao in BIBLIOTECAS.items():
        dela = [b for b in todas if b["name"] == nome]
        versao = versao or max((b["version"] for b in dela), key=numeros)
        bibliotecas.append(next(b for b in dela if b["version"] == versao))

    SAIDA.mkdir(parents=True, exist_ok=True)
    for arq, dados in (("package_index.json", {"packages": list(saida.values())}),
                       ("library_index.json", {"libraries": bibliotecas})):
        (SAIDA / arq).write_text(json.dumps(dados, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    for p in saida.values():
        for x in p["platforms"]:
            print(f"{p['name']}:{x['architecture']}@{x['version']}")
        for t in p["tools"]:
            print(f"  {p['name']}:{t['name']}@{t['version']}")
    for b in bibliotecas:
        print(f"biblioteca {b['name']}@{b['version']}  depende de: {[d['name'] for d in b.get('dependencies') or []]}")


if __name__ == "__main__":
    main()
