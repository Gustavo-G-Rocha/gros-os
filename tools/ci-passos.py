#!/usr/bin/env python3
"""Executa os passos de um workflow do GitHub fora do GitHub. É o miolo do tools/ci-ensaio.sh (ADR 0048).

    ci-passos.py json .github/workflows/ci.yml          # o workflow em JSON (precisa do python3-yaml)
    ci-passos.py jobs ci.json                           # uma linha por job: id e imagem do runner
    ci-passos.py executar ci.json JOB --pasta DIR       # roda os passos na pasta atual, que é o checkout

"executar" usa só a biblioteca padrão, porque roda no runner de mentira, que não tem mais nada. Os "run:" vão como
estão no arquivo. As ações são imitadas: checkout (o ensaio já fez), cache e artefatos (pastas em DIR). O que ele não
sabe imitar é erro, nunca passo ignorado. O "if:" de job não é avaliado: o ensaio roda todos.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

SHELL = ["bash", "--noprofile", "--norc", "-eo", "pipefail"]     # o que o GitHub usa com "shell: bash"


class NaoSei(Exception):
    pass


def resolver(valor, contexto: dict[str, str]) -> str:
    """Troca cada ${{ expressão }} pelo valor do contexto."""
    def troca(m):
        if m.group(1) not in contexto:
            raise NaoSei(f"não sei imitar ${{{{ {m.group(1)} }}}}")
        return contexto[m.group(1)]
    return re.sub(r"\$\{\{\s*(.*?)\s*\}\}", troca, str(valor))


def deve_rodar(condicao: str | None, falhou: bool) -> bool:
    if condicao is None or condicao == "success()":
        return not falhou
    if condicao == "always()":
        return True
    if condicao == "failure()":
        return falhou
    raise NaoSei(f"não sei imitar if: {condicao}")


def ler_arquivo_env(p: Path) -> dict[str, str]:
    saida = {}
    for linha in p.read_text(encoding="utf-8").splitlines():
        if "<<" in linha.split("=", 1)[0]:
            raise NaoSei("não sei imitar valor de várias linhas no GITHUB_ENV")
        if "=" in linha:
            k, v = linha.split("=", 1)
            saida[k] = v
    return saida


def achados(caminhos: str) -> list[str]:
    return sorted({a for linha in caminhos.splitlines() if linha.strip() for a in glob.glob(linha.strip(), recursive=True)})


def copiar(origem: Path, destino: Path) -> None:
    if origem.is_dir():
        shutil.copytree(origem, destino, dirs_exist_ok=True)
    else:
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(origem, destino)


def acao(nome: str, com: dict, pasta: Path, fim: list) -> str:
    """Imita uma ação; devolve o que contar no log. Em `fim` vai o que ela faz quando o job termina bem."""
    if nome == "actions/checkout":
        return "o ensaio já fez a cópia limpa"
    if nome == "actions/cache":
        caminho = Path(com["path"])
        guardado = pasta / "cache" / str(caminho).replace("/", "_")
        if guardado.exists():
            copiar(guardado, caminho)
            return "do ensaio anterior"
        fim.append(lambda: copiar(caminho, guardado))
        return "vazio: guarda no fim"
    if nome == "actions/upload-artifact":
        arquivos = achados(com["path"])
        if not arquivos:
            if com.get("if-no-files-found") == "error":
                raise RuntimeError(f"nenhum arquivo em {com['path']!r}")
            return "nenhum arquivo"
        # a ação guarda os caminhos a partir da pasta comum a todos; com uma pasta só, o conteúdo dela
        comum = Path(arquivos[0]) if len(arquivos) == 1 and Path(arquivos[0]).is_dir() else \
            Path(os.path.commonpath([str(Path(a).parent) for a in arquivos]) or ".")
        destino = pasta / "artefatos" / com["name"]
        shutil.rmtree(destino, ignore_errors=True)
        destino.mkdir(parents=True)
        for a in arquivos:
            copiar(Path(a), destino / Path(a).relative_to(comum))
        return f"{len(arquivos)} arquivo(s)"
    if nome == "actions/download-artifact":
        origem = pasta / "artefatos" / com["name"]
        if not origem.is_dir():
            raise RuntimeError(f"o artefato {com['name']!r} não existe: o job que o cria rodou antes?")
        copiar(origem, Path(com.get("path", ".")))
        return "copiado"
    raise NaoSei(f"não sei imitar a ação {nome}")


def executar(workflow: dict, id_job: str, pasta: Path) -> bool:
    job = workflow["jobs"][id_job]
    if ((workflow.get("defaults") or {}).get("run") or {}).get("shell") != "bash":
        raise NaoSei("o ensaio só imita workflow com defaults.run.shell: bash")
    pasta.mkdir(parents=True, exist_ok=True)
    gh = {k: pasta / f"{id_job}.{k.lower()}" for k in ("GITHUB_ENV", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")}
    for p in gh.values():
        p.write_text("", encoding="utf-8")
    necessarios = pasta / "resultados.json"
    contexto = {"toJSON(needs)": necessarios.read_text(encoding="utf-8") if necessarios.exists() else "{}"}
    base = {**os.environ, "CI": "true", "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "push",
            "GITHUB_WORKSPACE": os.getcwd(), **{k: str(v) for k, v in gh.items()}}
    base |= {k: resolver(v, contexto) for d in (workflow.get("env"), job.get("env")) for k, v in (d or {}).items()}
    falhou, fim = False, []
    for passo in job["steps"]:
        nome = passo.get("name") or passo.get("uses", "").split("@")[0] or passo["run"].splitlines()[0]
        if not deve_rodar(passo.get("if"), falhou):
            print(f"--    {nome} (pulado: um passo antes falhou)", flush=True)
            continue
        t0, nota, bom = time.time(), "", True
        try:
            if "uses" in passo:
                nota = acao(passo["uses"].split("@")[0], passo.get("with") or {}, pasta, fim)
            else:
                if "${{" in passo["run"]:
                    raise NaoSei("${{ }} dentro de run: passe por env")
                env = base | ler_arquivo_env(gh["GITHUB_ENV"]) \
                    | {k: resolver(v, contexto) for k, v in (passo.get("env") or {}).items()}
                roteiro = pasta / "passo.sh"
                roteiro.write_text(passo["run"], encoding="utf-8")
                codigo = subprocess.run([*SHELL, str(roteiro)], env=env, stdin=subprocess.DEVNULL).returncode
                bom, nota = codigo == 0, "" if codigo == 0 else f"saiu com {codigo}"
        except RuntimeError as e:
            bom, nota = False, str(e)
        falhou |= not bom
        print(f"{'ok   ' if bom else 'FALHA'} {nome}{f' ({nota})' if nota else ''} em {time.time() - t0:.0f} s", flush=True)
    if not falhou:
        for f in fim:
            f()
    return not falhou


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("json").add_argument("arquivo")
    sub.add_parser("jobs").add_argument("arquivo")
    p = sub.add_parser("executar")
    p.add_argument("arquivo")
    p.add_argument("job")
    p.add_argument("--pasta", type=Path, required=True)
    a = ap.parse_args()
    texto = Path(a.arquivo).read_text(encoding="utf-8")
    if a.cmd == "json":
        import yaml
        print(json.dumps(yaml.load(texto, Loader=yaml.BaseLoader), ensure_ascii=False, indent=1))
        return 0
    workflow = json.loads(texto)
    if a.cmd == "jobs":
        for nome, job in workflow["jobs"].items():
            print(nome, job["runs-on"])
        return 0
    try:
        return 0 if executar(workflow, a.job, a.pasta) else 1
    except NaoSei as e:
        print(f"FALHA {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
