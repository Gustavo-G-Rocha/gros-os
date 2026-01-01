#!/usr/bin/env python3
"""Relatório do laboratório para o Portão de Instalação Real (plano 9.7, critério 10).

    python lab/gros-lab relatorio [--saida ARQ.md]

Junta docs/portoes.md (estado e prova de cada portão), o histórico das noites, docs/bench/metas.json e as capturas num
Markdown em GROS_LAB/relatorios/portao-<data>.md. Critério só sai VERDE com prova que existe; o resto sai PENDENTE.
A aprovação vem em branco e quem marca é o Gustavo: este comando nunca a dá por feita.

Saída: 0 tudo verde · 1 falta critério · 3 só falta a leitura do Gustavo.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

import noturno
import vm

PORTOES = vm.REPO / "docs" / "portoes.md"
METAS = vm.REPO / "docs" / "bench" / "metas.json"
PROBLEMAS = vm.REPO / "docs" / "problemas-conhecidos.md"
SUBFASES = {f"4{x}" for x in "abcdefg"}
FASES = [f"F{i}" for i in range(7)] + sorted(SUBFASES)
CRITERIOS = {
    1: "Portões das Fases 0 a 6 (incluindo 4a a 4g) cumpridos",
    2: "Instalação da ISO Full e Lite em VM, UEFI e BIOS, Secure Boot ligado e desligado; primeiro boot completo",
    3: "Testes noturnos de instalação e de navegação passam em 3 noites seguidas",
    4: "Rollback: pacote ruim, /etc corrompido e boot quebrado voltam pelo GRUB",
    5: "Suíte de comandos perigosos: 100%, incluindo o piso fixo no nível 3",
    6: "Corpus de arquivos: 100% abre no programa padrão",
    7: "Navegação: níveis 0 a 3 na a-normal; 0 e 1 na b-simulado",
    8: "gros bench cumpre as metas da seção 7 na a-fraco e na b-simulado",
    9: "Teste manual de injeção de prompt feito",
    10: "Este relatório, lido e aprovado pelo Gustavo",
}
COMBINACOES = [(e, c) for e in ("lite", "full") for c in ("uefi", "uefi+sb", "bios")]
MAX_CAPTURAS = 12


def sem_acento(s: str) -> str:
    return unicodedata.normalize("NFD", s.lower()).encode("ascii", "ignore").decode().strip(" *`")


def ler_portoes(arq: Path) -> dict[str, dict[str, str]]:
    """As linhas da tabela id | criterio | estado | prova | quem."""
    colunas, linhas = [], {}
    for x in arq.read_text(encoding="utf-8").splitlines() if arq.exists() else []:
        if not x.lstrip().startswith("|"):
            colunas = []
            continue
        cel = [c.strip() for c in re.split(r"(?<!\\)\|", x.strip().strip("|"))]
        if "id" in map(sem_acento, cel):
            colunas = [sem_acento(c).split()[0] if sem_acento(c) else "" for c in cel]
        elif colunas:
            d = dict(zip(colunas, cel))
            ident = d.get("id", "").strip(" *`")
            if ident in FASES or re.fullmatch(r"PIR-(10|[1-9])", ident):
                linhas[ident] = {**d, "id": ident, "estado": sem_acento(d.get("estado", ""))}
    return linhas


def dentro(p: Path, raizes: list[Path]) -> bool:
    """O arquivo ou pasta existe dentro de uma das raízes, sem ser uma delas nem uma pasta que as contém."""
    p = p.resolve()
    return p.exists() and any(r in p.parents for r in raizes) and not any(p == r or p in r.parents for r in raizes)


def provas(celula: str) -> tuple[list[Path], list[str]]:
    """Caminhos citados na coluna prova: os que existem e os que não."""
    citados = re.findall(r"\]\(([^)\s]+)\)", celula) or [
        c for c in re.split(r"[\s,;`<>()]+", celula) if "/" in c or re.search(r"\.(md|json|jsonl|py|sh|txt|png|log)$", c)]
    existem, faltam = [], []
    bases = (vm.REPO, PORTOES.parent, vm.LAB)
    raizes = [b.resolve() for b in bases]
    for c in citados:
        if re.match(r"https?:", c):
            faltam.append(c)            # sem rede não dá para conferir: não vale como prova
            continue
        c = c.split("#")[0].split("::")[0]
        achado = next((b / c for b in bases if c and dentro(b / c, raizes)), None)
        existem.append(achado) if achado else faltam.append(c)
    return existem, faltam


def data_da(p: Path) -> str:
    r = subprocess.run(["git", "-C", str(vm.REPO), "log", "-1", "--format=%cs", "--", str(p)], capture_output=True, text=True)
    return r.stdout.strip() or f"{dt.date.fromtimestamp(p.stat().st_mtime)}"


def ligacao(p: Path, de: Path, texto: str = "") -> str:
    try:
        alvo = Path(os.path.relpath(p, de)).as_posix()
    except ValueError:                  # outro disco no Windows
        alvo = p.resolve().as_uri()
    return f"[{texto or p.name}]({alvo.replace(' ', '%20')})"


def avaliar(linha: dict[str, str] | None) -> tuple[bool, str, list[Path]]:
    """(verde?, por que não, provas) de uma linha do portoes.md."""
    if not linha:
        return False, "sem linha em docs/portoes.md", []
    existem, faltam = provas(linha.get("prova", ""))
    if linha["estado"] != "verde":
        quem = linha.get("quem", "")
        return False, (linha["estado"] or "sem estado") + (f"; destrava: {quem}" if quem else ""), existem
    if faltam:
        return False, "a prova citada não existe: " + ", ".join(faltam), existem
    return (True, "", existem) if existem else (False, "marcado verde sem prova", [])


def ler_metas(numeros: dict) -> tuple[list[tuple[str, str, str, str]], bool]:
    """(descrição, meta, medido, veredito) e se alguma meta medida não foi batida.
    metas.json: {"metas": [{"id", "descricao", "meta", "unidade", "sentido": "max" ou "min"}]}; medido = numeros[id]."""
    if not METAS.exists():
        return [], False
    try:
        lista = json.loads(METAS.read_text(encoding="utf-8"))["metas"]
        linhas, furou = [], False
        for m in lista:
            valor, u = numeros.get(m["id"]), m.get("unidade", "")
            if isinstance(valor, bool) or not isinstance(valor, (int, float)):
                veredito = "PENDENTE"
            else:
                bom = valor <= m["meta"] if m["sentido"] == "max" else valor >= m["meta"]
                veredito, furou = ("ok" if bom else "NÃO BATEU"), furou or not bom
            linhas.append((m.get("descricao", m["id"]), f"{'até' if m['sentido'] == 'max' else 'pelo menos'} {m['meta']} {u}".strip(),
                           f"{valor} {u}".strip() if veredito != "PENDENTE" else "sem número", veredito))
        return linhas, furou
    except (ValueError, KeyError, TypeError) as e:
        return [("docs/bench/metas.json", "", f"não consegui ler: {e!r}", "PENDENTE")], False


def resultado(linha: dict) -> dict:
    try:
        r = json.loads((Path(linha["saida"]) / "resultado.json").read_text(encoding="utf-8"))
        return r if isinstance(r, dict) else {}
    except (OSError, ValueError, KeyError):
        return {}


def montar(saida: Path, agora: dt.datetime) -> tuple[str, int]:
    de, portoes, historico = saida.parent, ler_portoes(PORTOES), noturno.ler_historico()
    isos = {e: noturno.dados_da_iso(i) for e in ("lite", "full") if (i := noturno.iso_mais_nova(e))}
    atuais = [x for x in historico if x.get("sha256") in {d["sha256"] for d in isos.values()}]

    # o que o histórico diz das ISOs de agora: vale a última vez que cada caso rodou
    instalou: dict[tuple[str, str], dict] = {}
    ultimos: dict[tuple[str, str], dict] = {}
    for x in atuais:
        if x.get("instalou_em"):
            instalou[(x["edicao"], x["instalou_em"])] = x
        if x["caso"] != "noite":
            ultimos[(x["edicao"], x["caso"])] = x
    faltam_comb = [f"{e} {c}" for e, c in COMBINACOES if instalou.get((e, c), {}).get("estado") != "verde"]
    noites = {e: noturno.noites_verdes(historico, d["sha256"], agora) for e, d in isos.items()}
    numeros: dict = {}
    for x in ultimos.values():
        n = resultado(x).get("numeros")
        numeros.update(n if isinstance(n, dict) else {})
    metas, furou = ler_metas(numeros)

    # a Fase 4 é medida por 4a a 4g: a linha F4 é opcional, desde que as sete estejam no quadro
    pedidas = [f for f in FASES if f != "F4" or f in portoes or not SUBFASES <= portoes.keys()]
    fases = {f: avaliar(portoes.get(f)) for f in pedidas}
    linhas, verdes = [], 0
    for n, texto in CRITERIOS.items():
        verde, motivo, prova = avaliar(portoes.get(f"PIR-{n}"))
        if n == 1 and (ruins := [f for f, (ok, _, _) in fases.items() if not ok]):
            verde, motivo = False, "sem verde: " + ", ".join(ruins)
        elif n == 2 and faltam_comb:
            verde, motivo = False, "sem instalação verde das ISOs atuais em: " + ", ".join(faltam_comb)
        elif n == 3:                    # aqui quem manda é o histórico, não o quadro
            melhor = max(noites.values(), default=0)
            verde, motivo = melhor >= noturno.NOITES, f"{melhor} de {noturno.NOITES} noites verdes seguidas para a mesma ISO"
            prova = [noturno.HISTORICO] if noturno.HISTORICO.exists() else []
        elif n == 8 and furou:
            verde, motivo = False, "há meta medida que não bateu (veja Números)"
        elif n == 10:
            verde, motivo, prova = False, "aguarda a sua leitura", []
        verdes += verde
        data = max((data_da(p) for p in prova), default="")
        linhas.append(f"| {n} | {texto} | {'VERDE' if verde else 'PENDENTE'} | {data} | "
                      f"{', '.join(ligacao(p, de) for p in prova)} | {'' if verde else motivo} |")

    t = ["# Relatório do laboratório: Portão de Instalação Real", "",
         f"Gerado em {agora:%d/%m/%Y %H:%M} por `gros-lab relatorio`.", "",
         f"**{verdes} de 10 critérios verdes.** " + ("Falta só a sua leitura." if verdes == 9 else
                                                    "Enquanto houver PENDENTE, o GROS não vai para hardware real."), "", "## ISO", ""]
    if isos:
        t += ["| Edição | Arquivo | sha256 | Commit | Noites verdes seguidas |", "|---|---|---|---|---|"]
        t += [f"| {e} | {d['iso']} | `{d['sha256']}` | {d['commit'][:12] or 'desconhecido'} | {noites[e]} |" for e, d in isos.items()]
    t += ["" if isos else "Nenhuma ISO em " + str(vm.LAB / "iso"),
          *[f"Sem ISO {e}." for e in ("lite", "full") if e not in isos and isos], "", "## Critérios", "",
          "| # | Critério | Estado | Data da prova | Prova | O que falta |", "|---|---|---|---|---|---|", *linhas]
    t += ["", "### Portões das fases (critério 1)", "", "| Portão | Estado | Prova | O que falta |", "|---|---|---|---|"]
    t += [f"| {f} | {'VERDE' if ok else 'PENDENTE'} | {', '.join(ligacao(p, de) for p in prova)} | {motivo} |"
          for f, (ok, motivo, prova) in fases.items()]
    t += ["", "### Instalações das ISOs atuais (critério 2)", "", "| Edição | Modo | Estado | Quando |", "|---|---|---|---|"]
    t += [f"| {e} | {c} | {x['estado'].upper() if x['estado'] == 'verde' else 'PENDENTE (' + x['estado'] + ')'} | {x['inicio']} |"
          if (x := instalou.get((e, c))) else f"| {e} | {c} | PENDENTE | não rodou |" for e, c in COMBINACOES]
    t += ["", "## Números", ""]
    t += ["| Meta | Valor pedido | Medido | Veredito |", "|---|---|---|---|", *[f"| {' | '.join(m)} |" for m in metas]] if metas \
        else ["PENDENTE: docs/bench/metas.json não existe."]
    t += ["", "## Capturas", ""]
    fotos = [(c, p) for (_, c), x in ultimos.items() for e in resultado(x).get("evidencias") or []
             if str(e).endswith(".png") and (p := Path(x["saida"]) / e).exists()]
    passo = max(1, -(-len(fotos) // MAX_CAPTURAS))
    t += [f"!{ligacao(p, de, f'{c}: {p.stem}')}" for c, p in fotos[::passo]] or ["PENDENTE: nenhum caso das ISOs atuais deixou captura."]
    t += ["", "## Problemas conhecidos", ""]
    t += [f"- {e} · {c}: {x['estado']}" + (f" ({x['falha'][:300]})" if x.get("falha") else "")
          for (e, c), x in ultimos.items() if x["estado"] != "verde"]
    if PROBLEMAS.exists():
        t += [x for x in PROBLEMAS.read_text(encoding="utf-8").splitlines() if x.startswith(("- ", "  "))]
    t += ["", "## Aprovação (só o Gustavo preenche)", "", "- [ ] Li este relatório e aprovo a instalação em hardware real.", "",
          "Nome: ______________________  Data: ____/____/______", "", "Observações:", ""]
    return "\n".join(t), 1 if verdes < 9 else 3


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--saida", help="onde gravar (padrão: GROS_LAB/relatorios/portao-<data>.md)")
    a = ap.parse_args()
    agora = dt.datetime.now()
    saida = Path(a.saida).resolve() if a.saida else vm.LAB / "relatorios" / f"portao-{agora:%Y%m%d-%H%M}.md"
    saida.parent.mkdir(parents=True, exist_ok=True)
    texto, codigo = montar(saida, agora)
    saida.write_text(texto, encoding="utf-8")
    print(re.search(r"\*\*(.+?)\*\*", texto).group(1), saida, sep="\n")
    return codigo


if __name__ == "__main__":
    sys.exit(main())
