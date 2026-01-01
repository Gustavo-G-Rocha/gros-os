#!/usr/bin/env python3
"""Ponte entre o laboratório e o GitHub Actions: roda um comando num commit do GROS numa máquina Ubuntu 26.04 do GitHub.

  python forja/ponte.py rodar COMMIT "make teste" [--limite 25] [--id NOME] [--traz ARQUIVO ... [--baixar PASTA]] [--iso RELEASE]
  python forja/ponte.py servir            atende os pedidos que o forja/pelo-github deixa em /srv/gros-lab/ponte
  python forja/ponte.py minutos           quantos minutos da cota do mês já foram usados por aqui
  python forja/ponte.py guardar-preparo   refaz os .deb e o Ubuntu limpo que as máquinas de lá usam para começar em segundos
  python forja/ponte.py publicar COMMIT RAMO "mensagem"     manda o código para um ramo do repositório público, para virar PR

Como funciona: empurra o commit para o ramo alvo/<id> e, num ramo órfão rodar/<id>, um commit que só tem o arquivo do
workflow. O GitHub roda, a ponte espera, pega a saída do comando e apaga os dois ramos. Não toca em nenhuma pasta de
trabalho nem na main. Com --traz os arquivos ficam no release ponte-<id>; com --baixar eles vêm para a PASTA e o release é
apagado. Com --iso a máquina vem pronta para VM, com a ISO desse release em /srv/gros-lab/iso (é o que o lab/qemu/nuvem.py
usa; ADR 0051). O login é o que já está guardado no git e no gh deste PC; nada de senha passa por aqui.

Com um dono/nome em LAB/ponte/espelho, os pedidos vão para esse repositório PÚBLICO, onde as máquinas não gastam cota. Vai só o
código: um commit sem história, sem autor e sem as linhas que casam com LAB/ponte/pessoal.txt. A saída dos comandos também
fica pública. O arquivo é relido a cada pedido; apagá-lo volta para o privado.
"""
from __future__ import annotations

import argparse, base64, hashlib, json, os, re, subprocess, sys, threading, time
from datetime import datetime, timezone
from pathlib import Path

LAB = Path(os.environ.get("GROS_LAB", "D:/gros-lab"))
AQUI = Path(__file__).resolve().parent
GIT = str(AQUI.parent)                                      # os commits e o endereço do repositório saem desta pasta
CONTA = LAB / "ponte" / "minutos.json"
MODELO = AQUI / "ponte.yml"                                 # relido a cada pedido: mudar o preparo não pede religar
TETO = int(os.environ.get("GROS_PONTE_TETO", "1200"))       # minutos por mês; a cota grátis é 2000
SIMULTANEOS = 14
SEM_JANELA = 0x08000000 if os.name == "nt" else 0
ANONIMO = {f"GIT_{quem}_{o}": v for quem in ("AUTHOR", "COMMITTER")
           for o, v in (("NAME", "GROS"), ("EMAIL", "gros@invalid"), ("DATE", "2026-01-01T00:00:00Z"))}
AMB = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "PYTHONUTF8": "1", "NO_COLOR": "1", "GH_PROMPT_DISABLED": "1"}

PACOTES = """fakeroot debhelper dh-python lintian shellcheck python3-pytest python3-yaml python3-psutil apt-utils reprepro
librsvg2-bin imagemagick fonts-inter fonts-jetbrains-mono grub-common grub2-common plymouth plymouth-themes xvfb xauth
python3-pyqt6 python3-pyqt6.qtsvg python3-pyqt6.qtqml python3-pyqt6.qtquick qt6-svg-plugins qt6-declarative-dev-tools
qml6-module-qtquick-controls qml6-module-qtquick-layouts qml6-module-qtcore qml6-module-qt-labs-folderlistmodel inotify-tools btrfs-progs debootstrap ubuntu-keyring gnupg gpgv
xz-utils zstd curl dpkg-dev grub-efi-amd64-signed libegl1 libgl1 libxkbcommon0 dbus shared-mime-info desktop-file-utils
xdg-utils tmux rsync file attr acl libxml2-utils jq rclone ntfs-3g mtools dosfstools""".split()
PACOTES_VM = "qemu-system-x86 qemu-utils ovmf"               # com --iso, no lugar de todos os de cima

TRAZ = r"""      - name: guarda
        if: always()
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          ls -la @ARQ@ || true
          gh release create "ponte-@ID@" --repo "$GITHUB_REPOSITORY" --target main --prerelease --title "ponte @ID@" --notes "arquivo de passagem, pode apagar"
          for f in @ARQ@; do
            if [ "$(stat -c %s "$f")" -gt 1900000000 ]; then split -b 1900M -d "$f" "$f.parte"; gh release upload "ponte-@ID@" --repo "$GITHUB_REPOSITORY" "$f".parte*
            else gh release upload "ponte-@ID@" --repo "$GITHUB_REPOSITORY" "$f"; fi
          done
"""

# Só com --iso, antes do comando. Entra pelo texto e não por uma marca no ponte.yml: a ponte que já está ligada relê o
# ponte.yml a cada pedido com o programa antigo na memória, e não saberia trocar uma marca nova. A chave de leitura só
# existe no passo que baixa, que não roda nada do commit.
COMANDO = "      - name: comando\n"
DE_VM = r"""      - name: maquina de VM
        run: |
          trap '[ $? = 0 ] || echo "GROS-PONTE: preparo falhou"' EXIT
          bash lab/qemu/na-nuvem.sh preparar @GB@
      - name: iso
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          trap '[ $? = 0 ] || echo "GROS-PONTE: preparo falhou"' EXIT
          cd /srv/gros-lab/iso
          gh release view "@ISO@" --repo "$GITHUB_REPOSITORY" --json assets --jq '.assets[].name' | sort > nomes
          iso=$(grep -m1 -oE '^gros-.*\.iso' nomes)
          for n in $(grep -E "^$iso(\.parte[0-9]+)?\$" nomes); do
            gh release download "@ISO@" --repo "$GITHUB_REPOSITORY" --pattern "$n" --output - >> "$iso"
          done
          gh release download "@ISO@" --repo "$GITHUB_REPOSITORY" --pattern "$iso.sha256" --output soma    # sem ele não se sabe se veio inteira
          echo "$(cut -d' ' -f1 soma)  $iso" | sha256sum -c -
          rm nomes soma; ls -la
"""


def roda(cmd, entrada=None, prazo=300, dir=None, amb=()):
    return subprocess.run(cmd, input=entrada, capture_output=True, timeout=prazo, env={**AMB, **dict(amb)}, cwd=dir, creationflags=SEM_JANELA)


def git(*a, entrada=None, prazo=300, amb=()):
    r = roda(["git", "-C", GIT, *a], entrada, prazo, amb=amb)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(a[:3])}: {r.stderr.decode('utf-8', 'replace').strip()[-400:]}")
    return r.stdout.decode("utf-8", "replace").strip()


def gh(*a, prazo=120):
    r = roda(["gh", *a], prazo=prazo, dir=GIT, amb={"GH_REPO": onde()} if onde() else {})     # sem GH_REPO, é o desta pasta
    if r.returncode:
        raise RuntimeError(f"gh {' '.join(a[:3])}: {r.stderr.decode('utf-8', 'replace').strip()[-400:]}")
    return r.stdout.decode("utf-8", "replace")


_trava = threading.Lock()
_pedido = threading.local()              # cada pedido roda na sua thread


def onde():
    """O espelho público do pedido em curso ("" = o privado desta pasta): o mesmo do começo ao fim, ainda que o arquivo mude."""
    if not hasattr(_pedido, "repo"):
        try:
            nome = (LAB / "ponte" / "espelho").read_text(encoding="utf-8").strip()
        except OSError:
            nome = ""
        if nome and not re.fullmatch(r"[\w.-]+/[\w.-]+", nome):
            raise RuntimeError(f"LAB/ponte/espelho: esperava dono/nome, veio {nome[:60]!r}")
        _pedido.repo = nome
    return _pedido.repo


def destino():
    return f"https://github.com/{onde()}.git" if onde() else "origin"


def o_que_e_pessoal():
    """A expressão que acha o que é pessoal: LAB/ponte/pessoal.txt, uma por linha, mais o e-mail do git. Fica fora do
    repositório, porque a lista também é pessoal."""
    try:
        padroes = [l.strip() for l in (LAB / "ponte" / "pessoal.txt").read_text(encoding="utf-8").splitlines()]
    except OSError:
        padroes = []
    padroes = [l for l in padroes if l and not l.startswith("#")]
    if not padroes:
        raise RuntimeError("falta LAB/ponte/pessoal.txt: não sei o que é pessoal, então nada vai para o repositório público")
    email = roda(["git", "-C", GIT, "config", "user.email"]).stdout.decode("utf-8", "replace").strip()
    return re.compile("|".join(f"(?:{l})" for l in padroes + ([re.escape(email)] if email else [])), re.I)


def so_o_codigo(commit):
    """O código do commit num commit novo, sem história, sem autor e sem linha pessoal: é o que pode ficar público.
    Sem a lista do que é pessoal, ou se a linha pessoal estiver fora de um documento, nada sai."""
    pessoal = o_que_e_pessoal()
    itens = [l.split("\t", 1) for l in git("ls-tree", "-r", "-z", commit).split("\0") if l]
    nomes = [(m.split()[0], m.split()[2], arq) for m, arq in itens]
    if ruim := [arq for _, _, arq in nomes if pessoal.search(arq)]:
        raise RuntimeError(f"nome de arquivo pessoal: {ruim[0]}")
    # o nome do blob é a soma do conteúdo: o que já foi conferido com estas mesmas expressões não é lido de novo
    limpos = LAB / "ponte" / f"limpos-{hashlib.sha256(pessoal.pattern.encode()).hexdigest()[:16]}.txt"
    vistos = set(limpos.read_text().split()) if limpos.exists() else set()
    novos = set()
    nomes = [(modo, h, arq) for modo, h, arq in nomes if h not in vistos]
    r = roda(["git", "-C", GIT, "cat-file", "--batch"], "".join(f"{h}\n" for modo, h, _ in nomes if modo != "160000").encode())
    if r.returncode:
        raise RuntimeError("git cat-file: " + r.stderr.decode("utf-8", "replace")[-300:])
    bruto, i, trocas = r.stdout, 0, []
    for modo, h, arq in nomes:
        if modo == "160000":
            continue
        fim = bruto.index(b"\n", i)
        tam = int(bruto[i:fim].split()[2])
        dado, i = bruto[fim + 1:fim + 1 + tam], fim + 2 + tam
        texto = dado.decode("utf-8", "replace")
        if not pessoal.search(texto):
            novos.add(h)
            continue
        if not arq.endswith(".md") or b"\0" in dado:
            raise RuntimeError(f"linha pessoal fora de um documento: {arq}")
        limpo = "".join("(linha pessoal, fora do espelho)\n" if pessoal.search(l) else l for l in texto.splitlines(True))
        trocas.append(f"{modo} {git('hash-object', '-w', '--stdin', entrada=limpo.encode())}\t{arq}\n")
    if novos:
        with open(limpos, "a", encoding="ascii") as f:
            f.write("".join(f"{h}\n" for h in sorted(novos)))
    indice = LAB / "ponte" / f"indice-{os.getpid()}-{threading.get_ident()}"
    amb = {**ANONIMO, "GIT_INDEX_FILE": str(indice)}
    try:
        git("read-tree", commit, amb=amb)
        if trocas:
            git("update-index", "--index-info", entrada="".join(trocas).encode(), amb=amb)
        return git("commit-tree", git("write-tree", amb=amb), "-m", "GROS", amb=amb)
    finally:
        indice.unlink(missing_ok=True)


def minutos(soma=0.0):
    with _trava:
        mes = datetime.now(timezone.utc).strftime("%Y-%m")
        try:
            d = json.loads(CONTA.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        d[mes] = round(d.get(mes, 0) + soma, 1)
        if soma:
            CONTA.write_text(json.dumps(d, indent=1), encoding="utf-8")
        return d[mes]


def yaml_texto(s):                       # texto do YAML entre aspas duplas, igual ao do JSON
    return json.dumps(s, ensure_ascii=False)


def workflow(ident, comando, limite=25, traz=(), iso="", gb=6):
    y = MODELO.read_text(encoding="utf-8").replace("@TRAZ@", TRAZ.replace("@ARQ@", " ".join(traz)) if traz else "")
    if iso:
        if not re.fullmatch(r"[\w.-]+", iso):
            raise ValueError(f"nome de release estranho: {iso}")
        y = y.replace(COMANDO, DE_VM.replace("@ISO@", iso).replace("@GB@", str(gb)) + COMANDO).replace("@PACOTES@", PACOTES_VM)
    for k, v in {"@ID@": ident, "@LIMITE@": str(limite), "@PACOTES@": " ".join(PACOTES), "@COMANDO@": yaml_texto(comando),
                 "@PERM@": "write" if traz else "read"}.items():
        y = y.replace(k, v)
    return y


def enviar(ident, commit, comando, limite=25, traz=(), iso="", gb=6):
    git("cat-file", "-e", commit + "^{commit}")
    blob = git("hash-object", "-w", "--stdin", entrada=workflow(ident, comando, limite, traz, iso, gb).encode())
    t1 = git("mktree", entrada=f"100644 blob {blob}\tremoto.yml\n".encode())
    t2 = git("mktree", entrada=f"040000 tree {t1}\tworkflows\n".encode())
    t3 = git("mktree", entrada=f"040000 tree {t2}\t.github\n".encode())
    c = git("commit-tree", t3, "-m", f"ponte: {ident} {time.time():.0f}", amb=ANONIMO if onde() else {})
    if onde():
        livre = os.environ.get("GROS_PONTE_DEB_LIVRE", "") == "1"     # .deb de programa livre compilado aqui do código público (QCAD): pode passar por lá
        if ruim := [a for a in traz if re.search(r"\.(iso|img|raw|qcow2|vdi)(\.|$)" if livre else r"\.(iso|deb|img|raw|qcow2|vdi)(\.|$)", a)]:
            raise RuntimeError(f"{ruim[0]}: ISO, pacote e disco levam programa fechado e não vão para repositório público")
        commit = so_o_codigo(commit)
    with _envio:
        git("push", "-q", "-f", destino(), f"{commit}:refs/heads/alvo/{ident}", f"{c}:refs/heads/rodar/{ident}")
    return c


_envio = threading.Lock()                # um push de cada vez


def apagar(ident):
    for _ in range(3):
        try:
            with _envio:
                git("push", "-q", destino(), "--delete", f"alvo/{ident}", f"rodar/{ident}")
            return
        except (RuntimeError, subprocess.TimeoutExpired):
            time.sleep(5)


def corridas(validade=12):
    """As últimas 100 execuções. Um processo por vez pergunta ao GitHub e guarda em LAB/ponte para todos: com quarenta pedidos
    esperando, cada um abrindo o seu gh a cada 12 s, o processador do PC do dono ia a 100%."""
    arq = LAB / "ponte" / f"corridas-{(onde() or 'privado').replace('/', '_')}.json"
    vez = arq.with_suffix(".vez")
    try:
        idade, runs = time.time() - arq.stat().st_mtime, json.loads(arq.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        idade, runs = validade, []
    if idade < validade:
        return runs
    try:
        os.close(os.open(vez, os.O_CREAT | os.O_EXCL))
    except OSError:                                                          # outro está perguntando (ou morreu perguntando)
        try:
            if time.time() - vez.stat().st_mtime > 90:
                vez.unlink()
        except OSError:
            pass
        return runs
    try:
        campos = ("id", "head_sha", "head_branch", "status", "conclusion", "html_url")
        runs = [{c: r[c] for c in campos} for r in json.loads(gh("api", "repos/{owner}/{repo}/actions/runs?per_page=100"))["workflow_runs"]]
        novo = arq.with_suffix(f".{os.getpid()}-{threading.get_ident()}")
        novo.write_text(json.dumps(runs), encoding="utf-8")
        try:
            novo.replace(arq)
        except OSError:                                                      # no Windows, com alguém lendo nesse instante
            novo.unlink(missing_ok=True)
        return runs
    finally:
        vez.unlink(missing_ok=True)


def achar(ident, sha, conhecida=None):
    for r in corridas():
        if r["head_sha"] == sha and r["head_branch"] == f"rodar/{ident}":
            return r
    if conhecida and conhecida["status"] != "completed" and time.time() - conhecida.get("vista", 0) > 60:      # saiu das 100 últimas
        return {**json.loads(gh("api", f"repos/{{owner}}/{{repo}}/actions/runs/{conhecida['id']}")), "vista": time.time()}
    return None


def saida(run_id):
    """Só a saída do passo "comando" (ou do preparo, se foi ele que falhou), sem os horários."""
    bruto = ""
    for _ in range(5):
        try:
            bruto = gh("run", "view", str(run_id), "--log", prazo=180)
            if bruto.strip():
                break
        except (RuntimeError, subprocess.TimeoutExpired):
            pass
        time.sleep(6)
    linhas = []
    for l in bruto.splitlines():
        p = l.split("\t", 2)
        if len(p) == 3:
            linhas.append(re.sub(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?", "", p[2]))
    ini = next((i for i, l in enumerate(linhas) if l.startswith("GROS-PONTE: comecou")), None)
    if ini is None:
        fim = next((i for i, l in enumerate(linhas) if l.startswith("GROS-PONTE: preparo falhou")), None)
        return None, "\n".join(linhas[max(0, fim - 45):fim + 1] if fim is not None else linhas[-60:])
    for j in range(len(linhas) - 1, ini, -1):
        m = re.match(r"GROS-PONTE: saiu (\d+)", linhas[j])
        if m:
            return int(m.group(1)), "\n".join(linhas[ini + 1:j])
    return None, "\n".join(linhas[ini + 1:])


def esperar(ident, sha, limite, avisa=print):
    t0, run = time.time(), None
    while time.time() - t0 < (limite + 30) * 60:
        try:
            run = achar(ident, sha, run) or run
        except (RuntimeError, subprocess.TimeoutExpired, ValueError) as e:
            avisa(f"(consulta falhou, tento de novo: {str(e)[:120]})")
        if run and run["status"] == "completed":
            break
        if not run and time.time() - t0 > 240:
            raise RuntimeError("o GitHub não começou a rodar em 4 minutos")
        time.sleep(8 if not run or time.time() - t0 < 60 else 12)
    if not run or run["status"] != "completed":
        raise RuntimeError("passou do limite de espera")
    durou = 0.0
    try:
        for j in json.loads(gh("api", f"repos/{{owner}}/{{repo}}/actions/runs/{run['id']}/jobs"))["jobs"]:
            a, b = (datetime.fromisoformat(j[k].replace("Z", "+00:00")) for k in ("started_at", "completed_at"))
            durou += max(1, -(-(b - a).total_seconds() // 60))              # o GitHub cobra o minuto cheio
    except Exception:
        durou = 3
    total = minutos(0 if onde() else durou)                                 # em repositório público a máquina é de graça
    rc, texto = saida(run["id"])
    if rc is None:
        rc = 97 if run["conclusion"] != "success" else 0
    return rc, texto, run["html_url"], durou, total


def tem_release(nome):
    try:
        gh("release", "view", nome, "--json", "tagName")
        return True
    except RuntimeError as e:
        if "not found" in str(e):
            return False
        raise


def tamanho_da_iso(release):
    """Quantos GB a ISO do release ocupa, inteira ou somando as partes. Confere antes de gastar uma máquina com ela."""
    partes = {a["name"]: a["size"] for a in json.loads(gh("release", "view", release, "--json", "assets"))["assets"]}
    iso = next((m.group(0) for n in sorted(partes) if (m := re.match(r"gros-.*\.iso", n))), None)
    if not iso or iso + ".sha256" not in partes:
        raise RuntimeError(f"o release {release} não tem uma ISO com o .sha256 dela: {', '.join(partes) or 'vazio'}")
    return round(sum(t for n, t in partes.items() if re.fullmatch(re.escape(iso) + r"(\.parte\d+)?", n)) / 1e9 + 0.5)


def baixar_e_apagar(ident, pasta, avisa=print):
    """Traz os arquivos do release de passagem para a pasta e o apaga. Se não vieram, ele fica, e o aviso diz onde está."""
    nome = f"ponte-{ident}"
    if not tem_release(nome):
        return avisa(f"{ident}: não houve arquivo para trazer")
    Path(pasta).mkdir(parents=True, exist_ok=True)
    for vez in range(4):
        try:
            if json.loads(gh("release", "view", nome, "--json", "assets"))["assets"]:
                gh("release", "download", nome, "--dir", str(pasta), "--clobber", prazo=1800)
            gh("release", "delete", nome, "--yes", "--cleanup-tag")
            return None
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            erro = str(e)[:200]
            time.sleep(5 * (vez + 1))
    return avisa(f"{ident}: os arquivos continuam no release {nome} ({erro})")


def rodar(ident, commit, comando, limite=25, traz=(), avisa=print, iso="", baixar=None):
    if not onde() and minutos() >= TETO:
        raise RuntimeError(f"a cota do mês combinada ({TETO} min) acabou")
    if iso and onde():
        raise RuntimeError("--iso não vale com o espelho: a ISO leva programa fechado e não vai para repositório público")
    if baixar and tem_release(f"ponte-{ident}"):
        raise RuntimeError(f"já existe o release ponte-{ident}, e no fim ele seria apagado: use outro --id")
    sha = enviar(ident, commit, comando, limite, traz, iso, tamanho_da_iso(iso) if iso else 0)
    try:
        return esperar(ident, sha, limite, avisa)
    finally:
        apagar(ident)
        if baixar:
            baixar_e_apagar(ident, baixar, avisa)


def publicar(commit, ramo, mensagem):
    """Põe o código de um commit num ramo do repositório público, como UM commit em cima do que já está lá. A nossa história não
    vai: ela tem o e-mail do dono e as linhas que o filtro tira dos documentos. A main só recebe por PR, com o ok do dono."""
    if not onde():
        raise RuntimeError("falta LAB/ponte/espelho: publicar é para o repositório público")
    if ramo == "main" or ramo.startswith(("alvo/", "rodar/")) or not re.fullmatch(r"[a-z0-9][\w./-]*", ramo):
        raise RuntimeError(f"ramo {ramo!r}: use outro nome; a main só recebe por PR")
    if o_que_e_pessoal().search(mensagem):
        raise RuntimeError("a mensagem tem algo pessoal")
    limpo = git("rev-parse", so_o_codigo(commit) + "^{tree}")
    refs = {r: h for h, r in (l.split("\t") for l in git("ls-remote", destino(), f"refs/heads/{ramo}", "refs/heads/main").splitlines())}
    pai = refs.get(f"refs/heads/{ramo}") or refs["refs/heads/main"]
    git("fetch", "-q", "--no-tags", destino(), pai)
    if git("rev-parse", pai + "^{tree}") == limpo:
        return pai                                                          # já está lá
    eu = json.loads(gh("api", "user"))                                      # o endereço que o próprio GitHub dá para não expor o e-mail
    quem = {f"GIT_{q}_{o}": v for q in ("AUTHOR", "COMMITTER")
            for o, v in (("NAME", eu["login"]), ("EMAIL", f"{eu['id']}+{eu['login']}@users.noreply.github.com"))}
    novo = git("commit-tree", limpo, "-p", pai, "-m", mensagem, amb=quem)
    git("push", "-q", destino(), f"{novo}:refs/heads/{ramo}")
    return novo


def guardar_preparo():
    """Num release do próprio repositório (ponte-preparo): os índices e .deb do preparo e o Ubuntu limpo das fumaças. Assim a
    máquina de lá começa em segundos, sem depender do servidor do Ubuntu. Vale refazer de vez em quando: os pacotes envelhecem."""
    try:
        gh("release", "delete", "ponte-preparo", "--yes", "--cleanup-tag")       # o velho sai antes, para este baixar tudo novo
    except RuntimeError:
        pass                                                                    # não havia
    junta = (f"sudo apt-get install -y -q --download-only --no-install-recommends {PACOTES_VM} && "     # para as de VM também
             "sudo tar -cf preparo.tar -C / --exclude=lock --exclude=partial var/lib/apt/lists "
             "etc/apt/sources.list.d/ubuntu.sources var/cache/apt/archives && sudo tests/base-chroot.sh && "
             "sudo tar --zstd --numeric-owner --xattrs -cf base.tar.zst -C / srv/gros-lab/chroots/resolute && "
             "sudo chown $USER preparo.tar base.tar.zst && ls -la preparo.tar base.tar.zst")
    rc, texto, url, durou, _ = rodar("preparo", git("rev-parse", "HEAD"), junta, 30, ["preparo.tar", "base.tar.zst"])
    print("\n".join(texto.splitlines()[-3:])); print(f"[ponte] saiu {rc}; {durou:.0f} min; {url}")
    return rc


# ------------------------------------------------------------------ atendimento dos pedidos da forja

SSH = ["ssh", "-i", str(LAB / "chaves" / "forja_ed25519"), "-p", os.environ.get("GROS_FORJA_SSH", "2222"), "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no",
       "-o", f"UserKnownHostsFile={LAB / 'chaves' / 'known_hosts'}", "-o", "LogLevel=ERROR",
       "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=8", "-o", "ConnectTimeout=30", "gros@127.0.0.1"]
LACO = r"""d=${GROS_PONTE:-/srv/gros-lab/ponte}; mkdir -p $d/pedidos $d/respostas
for m in $d/pedidos/.*-[0-9]*; do [ -f "$m" ] || continue; n=${m##*/.}; p=${n##*-}; n=${n%-*}
if [ -d "/proc/$p" ]; then [ -e "$d/respostas/$n.rc" ] || cp "$m" "$d/pedidos/$n"; else unlink "$m"; fi; done
while :; do echo .; : > $d/viva
for f in $d/pedidos/*; do [ -e "$f" ] || continue; read -r l < "$f"; r=$d/respostas/${f##*/}.rc; rm -f "$f"
[ -e "$r" ] && { touch "$r"; continue; }; echo "P $l"; done
find $d/respostas -type f -mmin +2 -name '*-ruim*' -delete 2>/dev/null; sleep ${GROS_PONTE_PAUSA:-3}; done"""


def diz(*a):
    print(datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def responder(ident, rc, texto):
    nome = f"{ident}{'' if rc == 0 else '-ruim'}"
    cab = f"d=/srv/gros-lab/ponte/respostas; cat > $d/.{nome}.tmp && mv -f $d/.{nome}.tmp $d/{nome}.log && echo {rc} > $d/{nome}.rc"
    for _ in range(4):
        r = roda(SSH + [cab], (texto.rstrip("\n") + "\n").encode("utf-8", "replace"), 90)
        if r.returncode == 0:
            return
        time.sleep(5)
    diz(ident, "não consegui devolver a resposta:", r.stderr.decode("utf-8", "replace")[-200:])


def conhecidas(texto):
    """Avisos sobre falha que já tem conserto: LAB/ponte/conhecidas.txt, uma por linha, "trecho da saída = recado"."""
    try:
        linhas = (LAB / "ponte" / "conhecidas.txt").read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    pares = [l.split(" = ", 1) for l in linhas if " = " in l and not l.startswith("#")]
    return "".join(f"\n(ponte: {trecho.strip()}: {recado.strip()})" for trecho, recado in pares if trecho.strip() in texto)


def pedido(alvo, arvore):
    """(chave da resposta, nome dos ramos, linha de comando, limite em minutos) de um pedido da forja, ou None.
    A chave tem de ser igual à do forja/pelo-github."""
    if alvo in ("teste", "lint"):
        return f"{alvo}-{arvore}", f"{alvo}-{arvore[:16]}", f"make {alvo}", 25
    if alvo.startswith("cmd:"):
        try:
            linha = base64.b64decode(alvo[4:], validate=True)
            h = hashlib.sha256(linha).hexdigest()[:8]
            return f"cmd-{arvore}-{h}", f"cmd-{arvore[:16]}-{h}", linha.decode(), 60
        except ValueError:
            pass
    return None


def atender(chave, ident, linha, limite, commit, pasta, andando):
    try:
        try:
            git("cat-file", "-e", commit + "^{commit}")
        except RuntimeError:
            diz(ident, pasta, "commit só existe na forja: ela mesma roda")
            return responder(chave, 98, "commit fora do Windows")
        diz(ident, pasta, "enviando", linha[:90] if ident.startswith("cmd-") else "")
        rc, texto, url, durou, total = rodar(ident, commit, linha, limite, avisa=lambda s: diz(ident, s))
        ult = next((l for l in reversed(texto.splitlines()) if re.match(r"PASSOU|FALHOU|FUMAÇA|make: ", l)), "")
        diz(ident, pasta, f"saiu {rc} em {durou:.0f} min ({total:.0f} no mês) {ult[:110]}")
        if rc:
            texto += conhecidas(texto)
        responder(chave, rc, texto + f"\n(rodou numa máquina Ubuntu 26.04 do GitHub, no commit {commit[:9]}: {url})")
    except Exception as e:
        diz(ident, pasta, "erro:", str(e)[:300])
        responder(chave, 98, f"a ponte não conseguiu: {str(e)[:300]}")
    finally:
        with _trava:
            andando.discard(chave)


def servir():
    andando, fila = set(), threading.Semaphore(SIMULTANEOS)
    while True:
        diz(f"ligando na forja; {minutos():.0f} de {TETO} min usados no mês")
        p = subprocess.Popen(SSH + [LACO], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=SEM_JANELA)
        for l in p.stdout:
            l = l.decode("utf-8", "replace").strip()
            if not l.startswith("P "):
                if l != ".":
                    diz("forja:", l[:200])
                continue
            c = l.split(" ", 4)
            if len(c) < 5:
                continue
            _, alvo, arvore, commit, pasta = c
            quem = pedido(alvo, arvore)
            if not quem or not re.fullmatch(r"[0-9a-f]{40}", arvore) or not re.fullmatch(r"[0-9a-f]{40}", commit):
                diz("pedido estranho:", l[:200]); continue
            with _trava:
                if quem[0] in andando:
                    continue
                andando.add(quem[0])

            def vai(a=(*quem, commit, pasta)):
                with fila:
                    atender(*a, andando)
            threading.Thread(target=vai, daemon=True).start()
        diz("a conexão com a forja caiu; tento de novo em 10 s")
        time.sleep(10)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = ap.add_subparsers(dest="acao", required=True)
    r = s.add_parser("rodar"); r.add_argument("commit"); r.add_argument("comando"); r.add_argument("--limite", type=int, default=25)
    r.add_argument("--id"); r.add_argument("--traz", nargs="*", default=[]); r.add_argument("--iso", default="")
    r.add_argument("--baixar", metavar="PASTA")
    s.add_parser("servir"); s.add_parser("minutos"); s.add_parser("guardar-preparo")
    b = s.add_parser("publicar"); b.add_argument("commit"); b.add_argument("ramo"); b.add_argument("mensagem")
    a = ap.parse_args()
    if a.acao == "minutos":
        print(f"{minutos():.0f} de {TETO} min usados neste mês pela ponte"); return 0
    if a.acao == "servir":
        servir(); return 0
    if a.acao == "guardar-preparo":
        return guardar_preparo()
    commit = git("rev-parse", a.commit + "^{commit}")
    if a.acao == "publicar":
        print(publicar(commit, a.ramo, a.mensagem)); return 0
    if a.baixar and not a.traz:
        ap.error("--baixar traz o que o --traz guardar: diga quais arquivos")
    ident = a.id or f"mao-{commit[:9]}-{int(time.time()) % 100000}"
    rc, texto, url, durou, total = rodar(ident, commit, a.comando, a.limite, a.traz, iso=a.iso, baixar=a.baixar)
    print(texto); print(f"[ponte] saiu {rc}; {durou:.0f} min, {total:.0f} no mês; {url}")
    return rc


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
