"""Programas externos (ADR 0016): receitas, download conferido, extração segura e montagem do .deb.

Nada aqui usa a rede: as "fontes" dos testes são arquivos locais (file://).
"""
import configparser
import hashlib
import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("externos", RAIZ / "tools" / "externos.py")
ext = importlib.util.module_from_spec(spec)
sys.modules["externos"] = ext
spec.loader.exec_module(ext)

tem_dpkg = pytest.mark.skipif(shutil.which("dpkg-deb") is None, reason="precisa de dpkg-deb")
posix = pytest.mark.skipif(os.name != "posix", reason="permissões e links do Unix")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_todas_as_receitas_conferem():
    rs = ext.receitas()
    assert {"arduino-ide", "rstudio", "quarto", "projectlibre", "duckdb", "typst", "hneemann-digital"} <= {r.pacote for r in rs}
    for r in rs:
        assert ext.problemas(r) == [], r.pacote
        assert r.fontes[0].url.startswith("https://")
        if r.tipo == "reempacotar":
            assert r.destino == f"/opt/gros-extras/{r.pacote}"


def test_catalogo_e_receitas_batem():
    """Todo 'externo' do metapacotes.ini tem receita, e toda receita é pedida por algum metapacote."""
    pedidos = ext.externos_do_catalogo()
    rs = ext.receitas()
    assert set(pedidos) == {r.pacote for r in rs if not r.pendente}
    assert not {r.pacote for r in rs if r.pendente} & set(pedidos)   # pendente fica fora do catálogo
    assert ext.main(["conferir"]) == 0


def test_externos_so_na_full():
    """A Lite não leva nenhum programa externo (cada um tem centenas de MB)."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages" / "metapacotes.ini", encoding="utf-8")
    lite = set(cp["gros-lite"]["metas"].split())
    for sec in cp.sections():
        if cp[sec].get("externo"):
            assert sec not in lite and "lite" not in cp[sec].get("edicoes", ""), sec


def test_repositorio_publico_nao_pede_externo_que_nao_publica():
    """A CI do repositório APT (ADR 0018) não monta dist/extras: até os externos subirem (ADR 0016), os
    metapacotes publicados só os sugerem — com Depends, `apt install gros-full` não resolveria."""
    y = (RAIZ / ".github" / "workflows" / "apt.yml").read_text(encoding="utf-8")
    assert "GROS_SEM_EXTERNOS=1 make lint" in y or "make externos" in y
    assert "dist/externos" not in (RAIZ / "docs/adr/0018-repositorio-apt-e-hospedagem.md").read_text(encoding="utf-8")


def _checar_mime():
    spec = importlib.util.spec_from_file_location("checar_mime_ext", RAIZ / "tools" / "checar-mime.py")
    cm = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cm                       # o dataclass procura o módulo pelo nome
    spec.loader.exec_module(cm)
    return cm


def test_tipos_dos_externos_no_corpus_e_no_conferidor(tmp_path):
    """WP 14 x WP 11: com a Arduino IDE, o Digital e o ProjectLibre na Full, .ino/.dig/.mpp/.pod têm tipo próprio.
    O conferidor de tipos (CI) lê os XMLs dos externos do repositório; o mimeapps.list segue a tabela 8.3 do plano;
    a origem de cada .desktop é o canal 'externo' (a receita, pedida pela Full)."""
    cm = _checar_mime()
    base = cm.carregar_tipos()
    for arquivo, tipo in (("blink.ino", "text/x-arduino"), ("porta.dig", "text/x-digital"),
                          ("plano.pod", "application/x-projectlibre")):
        assert base.por_nome(arquivo) == [tipo], (arquivo, base.por_nome(arquivo))
    assert "application/vnd.ms-project" in base.por_nome("plano.mpp")      # o conteúdo (OLE2) desempata do Musepack
    padroes = cm.ler_mimeapps()[0]["Default Applications"]
    assert padroes["text/x-arduino"] == ["arduino-ide.desktop"]
    assert padroes["text/x-digital"] == ["hneemann-digital.desktop"]
    assert padroes["application/vnd.ms-project"] == padroes["application/x-projectlibre"] == ["projectlibre.desktop"]
    apps = cm.ler_aplicativos()
    for pacote in ("arduino-ide", "hneemann-digital", "projectlibre"):
        assert apps[f"{pacote}.desktop"] == ("externo", pacote)
    assert {"arduino-ide", "hneemann-digital", "projectlibre"} <= cm.externos_full()
    assert "qcad" not in cm.externos_full()                                 # pendente: fora do catálogo
    amostras = {a.arquivo: a.mime for a in cm.corpus.AMOSTRAS}
    assert amostras["eletronica/blink.ino"] == "text/x-arduino" and amostras["eletronica/porta.dig"] == "text/x-digital"
    # todo XML de tipo dos externos: comentário em pt_BR e glob (como os do gros-mime)
    ns = "{http://www.freedesktop.org/standards/shared-mime-info}"
    for xml in sorted((RAIZ / "externos").glob("*/raiz/usr/share/mime/packages/*.xml")):
        for mt in ET.parse(xml).getroot().findall(ns + "mime-type"):
            assert mt.findall(ns + "glob"), (xml.name, mt.get("type"))
            assert any(c.get("{http://www.w3.org/XML/1998/namespace}lang") == "pt_BR" for c in mt.findall(ns + "comment")), xml.name
    # canal 'externo' com o pacote errado é apontado
    errado = tmp_path / "apps.ini"
    errado.write_text(cm.APPS.read_text(encoding="utf-8").replace("projectlibre.desktop = projectlibre",
                                                                   "projectlibre.desktop = typst"), encoding="utf-8")
    r = subprocess.run([sys.executable, str(RAIZ / "tools/checar-mime.py"), "estatico", "--aplicativos", str(errado)],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 1 and "não está em externos/typst" in r.stdout, r.stdout[-800:]


def test_duckdb_nao_e_a_2x_que_exige_avx2():
    """DuckDB 2.x oficial é x86-64-v3 (AVX2): morre no note B. Só sobe quando houver binário sem AVX2."""
    r = ext.receitas(["duckdb"])[0]
    assert int(r.versao.split(".")[0]) < 2
    assert "sem_avx2" in r.teste


def test_lancador_java_usa_o_jre_que_a_receita_pede():
    """ProjectLibre 1.9.8 não roda no Java 25 (setSecurityManager sempre falha desde o 24, JEP 486), que é o
    default-jre do 26.04: o lançador fixa o JVM pelo caminho, e o pacote desse JVM tem de estar no depende."""
    for r in ext.receitas():
        bin_ = r.pasta / "raiz" / "usr" / "bin"
        for lancador in sorted(bin_.iterdir()) if bin_.is_dir() else []:
            m = re.search(r"/usr/lib/jvm/java-(\d+)-openjdk-amd64/bin/java", lancador.read_text(encoding="utf-8"))
            if m:
                assert f"openjdk-{m.group(1)}-jre" in r.depende.replace(",", " ").split(), (r.pacote, lancador.name)
    pl = ext.receitas(["projectlibre"])[0]
    assert "/usr/lib/jvm/java-21-openjdk-amd64/bin/java" in (pl.pasta / "raiz/usr/bin/projectlibre").read_text(encoding="utf-8")
    assert "default-jre" not in pl.depende and "java-runtime" not in pl.depende
    assert pl.revisao != "0gros1"                    # a 0gros1 não abria: o conserto tem de subir a revisão


def test_copyright_aponta_o_codigo_fonte_da_versao(tmp_path):
    """Binário AGPL/GPL redistribuído (Arduino IDE, Digital; o QCAD compilado): o Source: do copyright aponta o
    código-fonte da MESMA versão (repositório + tag), não o site do produto."""
    for r in ext.receitas():
        if r.tipo in ext.NOSSOS and ext.COPYLEFT.match(r.licenca):
            assert r.fonte_codigo.startswith("https://") and r.versao.split("+")[0] in r.fonte_codigo, r.pacote
    r = ext.receitas(["hneemann-digital"])[0]          # GPL-3.0: o texto vem de common-licenses (sem cache)
    assert "Source: https://github.com/hneemann/Digital/tree/v0.31\n" in ext._copyright(r, tmp_path)
    r.fonte_codigo = ""
    assert any("fonte_codigo" in e for e in ext.problemas(r))
    r.fonte_codigo = "https://github.com/hneemann/Digital"             # sem a versão: não serve
    assert any("fonte_codigo" in e for e in ext.problemas(r))


def test_receita_ruim_e_apontada(tmp_path):
    d = tmp_path / "coisa"
    d.mkdir()
    (d / "receita.ini").write_text(
        "[pacote]\ntipo = reempacotar\nversao = 1.0\nlicenca = MIT\nsite = http://x\nresumo = r\n"
        "destino = /usr/lib/coisa\nlinks = /usr/local/bin/coisa -> ../coisa\n"
        "[fonte]\nurl = https://example.org/latest/coisa.tar.gz\nsha256 = 123\n", encoding="utf-8")
    erros = "\n".join(ext.problemas(ext.ler_receita(d)))
    for trecho in ("https://", "sha256", "conferencia", "/opt/gros-extras", "libc6", "/usr/bin",
                   "não cita a versão", "latest", "[teste]"):
        assert trecho in erros, trecho


def _fonte_local(arquivo: Path, **kw) -> "ext.Fonte":
    return ext.Fonte(chave="fonte", url=arquivo.resolve().as_uri(), sha256=sha(arquivo), conferencia="teste", **kw)


def test_sha256_errado_e_recusado(tmp_path):
    arq = tmp_path / "coisa-1.0.tar.gz"
    arq.write_bytes(b"conteudo")
    cache = tmp_path / "cache"
    ruim = ext.Fonte(chave="fonte", url=arq.resolve().as_uri(), sha256="0" * 64, conferencia="teste")
    with pytest.raises(ext.Falha, match="NÃO confere"):
        ext.baixar_fonte(ruim, cache, silencioso=True)
    assert not any(cache.iterdir())                   # nada fica no cache
    boa = _fonte_local(arq)
    assert ext.baixar_fonte(boa, cache, silencioso=True).read_bytes() == b"conteudo"
    md5_ruim = _fonte_local(arq, md5="0" * 32)
    md5_ruim.sha256 = sha(arq)
    (cache / boa.arquivo).unlink()
    with pytest.raises(ext.Falha, match="md5"):
        ext.baixar_fonte(md5_ruim, cache, silencioso=True)


def test_extracao_recusa_caminho_perigoso(tmp_path):
    z = tmp_path / "mau.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("../../fora.txt", "x")
    with pytest.raises(ext.Falha, match="perigoso"):
        ext.extrair(z, tmp_path / "a")
    t = tmp_path / "mau.tar.gz"
    with tarfile.open(t, "w:gz") as f:
        info = tarfile.TarInfo("/etc/passwd")
        info.size = 1
        f.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(ext.Falha, match="perigoso"):
        ext.extrair(t, tmp_path / "b")
    assert not (tmp_path / "fora.txt").exists()
    # link para caminho absoluto (o código-fonte do QCAD tem um): não entra, o resto sim
    t2 = tmp_path / "link.tar.gz"
    with tarfile.open(t2, "w:gz") as f:
        info = tarfile.TarInfo("app/doc/uso")
        info.type, info.linkname = tarfile.SYMTYPE, "/usr/share/doc/x"
        f.addfile(info)
        info = tarfile.TarInfo("app/LEIA")
        info.size = 2
        f.addfile(info, io.BytesIO(b"ok"))
    ext.extrair(t2, tmp_path / "c")
    assert (tmp_path / "c/app/LEIA").read_bytes() == b"ok"
    assert not os.path.lexists(tmp_path / "c/app/doc/uso")


@posix
def test_zip_guarda_bit_de_execucao(tmp_path):
    z = tmp_path / "ok.zip"
    with zipfile.ZipFile(z, "w") as f:
        i = zipfile.ZipInfo("app/bin/prog")
        i.external_attr = 0o100755 << 16
        f.writestr(i, "#!/bin/sh\necho oi\n")
        f.writestr("app/LEIA.txt", "texto")
    ext.extrair(z, tmp_path / "x")
    assert os.access(tmp_path / "x/app/bin/prog", os.X_OK)
    assert not os.access(tmp_path / "x/app/LEIA.txt", os.X_OK)


def _receita_brinquedo(tmp_path: Path) -> "ext.Receita":
    """Um programa de mentira, empacotado como os de verdade."""
    src = tmp_path / "src" / "brinq-1.0"
    (src / "bin").mkdir(parents=True)
    (src / "bin" / "brinq").write_text("#!/bin/sh\necho brinq 1.0\n")
    (src / "bin" / "brinq").chmod(0o755)
    (src / "LICENSE").write_text("Copyright 2026 Fulano\n\nPode usar.\n")
    (src / "lixo.exe").write_text("MZ")
    arq = tmp_path / "brinq-1.0.tar.gz"
    with tarfile.open(arq, "w:gz") as t:
        t.add(src, arcname="brinq-1.0")
    pasta = tmp_path / "receitas" / "brinq"
    (pasta / "raiz" / "usr" / "share" / "applications").mkdir(parents=True)
    (pasta / "raiz" / "usr" / "share" / "applications" / "brinq.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Brinq\nExec=brinq\n")
    (pasta / "lintian-overrides").write_text("# motivo\nbrinq: dir-or-file-in-opt\n")
    (pasta / "receita.ini").write_text(f"""[pacote]
tipo = reempacotar
versao = 1.0
licenca = MIT
copyright = 2026 Fulano
site = https://example.org/
resumo = programa de brinquedo
descricao = Só para teste.
depende = libc6
links = /usr/bin/brinq -> bin/brinq
excluir = *.exe
licenca_arquivo = LICENSE
[fonte]
url = {arq.resolve().as_uri()}
sha256 = {sha(arq)}
conferencia = teste
raiz = brinq-1.0
[teste]
versao = brinq
""", encoding="utf-8")
    return ext.ler_receita(pasta)


@tem_dpkg
@posix
def test_monta_deb_reempacotado(tmp_path, monkeypatch):
    monkeypatch.setattr(ext, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(ext, "TRAB", tmp_path / "trab")
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1795000000")
    r = _receita_brinquedo(tmp_path)
    deb = ext.montar_reempacotado(r, tmp_path / "dist")
    assert deb.name == "brinq_1.0-0gros1_amd64.deb"
    campo = lambda c: subprocess.run(["dpkg-deb", "-f", deb, c], capture_output=True, text=True).stdout.strip()
    assert campo("Package") == "brinq" and campo("Version") == "1.0-0gros1" and campo("Depends") == "libc6"
    assert "reempacotado pelo GROS em /opt/gros-extras/brinq" in " ".join(campo("Description").split())
    lista = subprocess.run(["dpkg-deb", "-c", deb], capture_output=True, text=True).stdout
    assert "./opt/gros-extras/brinq/bin/brinq" in lista
    assert "rwxr-xr-x root/root" in next(l for l in lista.splitlines() if l.endswith("./opt/gros-extras/brinq/bin/brinq"))
    assert "./usr/bin/brinq -> /opt/gros-extras/brinq/bin/brinq" in lista   # entre /usr e /opt: absoluto
    assert "./usr/share/applications/brinq.desktop" in lista
    assert "./usr/share/lintian/overrides/brinq" in lista
    assert "lixo.exe" not in lista                    # excluir funciona
    x = tmp_path / "x"
    subprocess.run(["dpkg-deb", "-x", deb, x], check=True)
    cr = (x / "usr/share/doc/brinq/copyright").read_text()
    assert r.fontes[0].sha256 in cr and "License: MIT" in cr and " Pode usar." in cr and "\n .\n" in cr
    assert (x / "usr/share/doc/brinq/changelog.Debian.gz").exists()
    # dá o mesmo .deb de novo (reprodutível), também noutro clone: lá os arquivos de raiz/ têm outra data
    # (a do checkout), inclusive mais VELHA que a época — o dpkg-deb sozinho só limita a mais nova
    for p in (r.pasta / "raiz").rglob("*"):
        os.utime(p, (1700000000, 1700000000))
    deb2 = ext.montar_reempacotado(r, tmp_path / "dist2")
    assert sha(deb) == sha(deb2)
    datas = {" ".join(l.split()[3:5]) for l in lista.splitlines() if l.strip()}
    assert len(datas) == 1, datas                     # tudo com a data da época, links e pastas também


@tem_dpkg
def test_deb_do_fornecedor_entra_sem_modificacao(tmp_path, monkeypatch):
    monkeypatch.setattr(ext, "CACHE", tmp_path / "cache")
    raiz = tmp_path / "pkg"
    (raiz / "DEBIAN").mkdir(parents=True)
    (raiz / "DEBIAN" / "control").write_text(
        "Package: forn\nVersion: 2.0\nArchitecture: all\nMaintainer: X <x@x>\nDescription: d\n d\n")
    deb = tmp_path / "forn_2.0_all.deb"
    subprocess.run(["dpkg-deb", "--root-owner-group", "--build", raiz, deb], check=True, capture_output=True)
    r = ext.Receita(pacote="forn", pasta=tmp_path, tipo="deb", versao="2.0", revisao="", arquitetura="all",
                    licenca="MIT", copyright="", site="https://x", secao="", resumo="r", descricao="", depende="",
                    recomenda="", sugere="", destino="", links=[], excluir=[], instalar=[], licenca_arquivo="",
                    fontes=[_fonte_local(deb)])
    saida = ext.montar_deb_fornecedor(r, tmp_path / "dist")
    assert sha(saida) == sha(deb)                     # byte a byte igual ao do fornecedor
    r.versao = "2.1"
    with pytest.raises(ext.Falha, match="Version"):
        ext.montar_deb_fornecedor(r, tmp_path / "dist")


def test_compilar_so_no_chroot_de_compilacao(tmp_path, monkeypatch, capsys):
    """Receita de compilar (QCAD) não compila no sistema: `make externos` avisa PENDENTE e segue."""
    monkeypatch.delenv("GROS_COMPILAR", raising=False)
    r = ext.receitas(["qcad"])[0]
    assert r.tipo == "compilar" and "${shlibs}" in r.depende and (r.pasta / "construir.sh").is_file()
    with pytest.raises(ext.PrecisaCompilar):
        ext.montar(r, tmp_path)
    (tmp_path / r.arquivo_deb).write_bytes(b"")      # já compilado nesta versão: fica como está
    assert ext.montar(r, tmp_path) == tmp_path / r.arquivo_deb
    monkeypatch.setattr(ext, "SAIDA", tmp_path / "vazio")
    assert ext.main(["montar", "qcad"]) == 1          # pedido pelo nome: é erro


def test_sem_nome_receita_pendente_fica_fora_do_teste(monkeypatch, capsys):
    """A fumaça roda `testar-instalados` e `precisa`: sem nome, a receita pendente (QCAD, sem .deb e não
    instalada) não pode entrar — senão dá 4 FALHAs e a fumaça falha sempre. Pedida pelo nome, entra."""
    pendentes = {r.pacote for r in ext.receitas() if r.pendente}
    assert "qcad" in pendentes
    vistos = []
    monkeypatch.setattr(ext, "testar_instalados", lambda rs, capturas="": vistos.append({r.pacote for r in rs}) or 0)
    assert ext.main(["testar-instalados"]) == 0
    assert not vistos[-1] & pendentes and "projectlibre" in vistos[-1]
    assert ext.main(["testar-instalados", "qcad"]) == 0 and vistos[-1] == {"qcad"}
    pedidos = []
    monkeypatch.setattr(ext, "precisa", lambda rs: pedidos.append({r.pacote for r in rs}) or [])
    assert ext.main(["precisa"]) == 0 and not pedidos[-1] & pendentes
    assert ext.main(["precisa", "projectlibre"]) == 0 and pedidos[-1] == {"projectlibre"}
    fumaca = (RAIZ / "tests" / "fumaca-externos.sh").read_text(encoding="utf-8")
    assert re.search(r"externos\.py testar-instalados \\\n\s+--capturas \S+ \$pacotes", fumaca)
    assert "externos.py precisa $pacotes" in fumaca


@pytest.mark.skipif(not (shutil.which("flock") and os.path.exists("/proc/locks")), reason="precisa de flock e /proc/locks")
def test_trava_pesado_espera_a_vez_mas_nao_por_si_mesma(tmp_path):
    """Fumaça e compilação dos externos pegam o pesado.lock (o mesmo da ISO). Se quem chamou já o segura
    (sudo flock /srv/gros-lab/pesado.lock make fumaca-externos), não podem esperar por si mesmas."""
    trava = tmp_path / "pesado.lock"
    script = f'. "{RAIZ}/tools/trava-pesado.sh"; pegar_trava_pesado; echo FEITO'
    env = dict(os.environ, GROS_TRAVA_PESADO=str(trava))
    r = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "pega" in r.stdout and "FEITO" in r.stdout, r.stdout + r.stderr
    r = subprocess.run(["flock", str(trava), "bash", "-c", script], env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "quem chamou já segura" in r.stdout and "FEITO" in r.stdout, r.stdout + r.stderr
    # outro dono (não é ancestral): espera até ele largar, sem depender de tempo (a forja pode estar lenta)
    outro = subprocess.Popen(["flock", str(trava), "sh", "-c", "echo peguei; read x"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
    nosso = None
    try:
        assert outro.stdout.readline().strip() == "peguei"
        nosso = subprocess.Popen(["bash", "-c", script], env=env, stdout=subprocess.PIPE, text=True)
        assert "esperando a vez" in nosso.stdout.readline()
        time.sleep(0.5)
        assert nosso.poll() is None                   # parado na fila enquanto o outro segura
        outro.communicate("solta\n", timeout=120)
        saida = nosso.communicate(timeout=120)[0]
        assert nosso.returncode == 0 and "pega" in saida and "FEITO" in saida, saida
    finally:
        for p in (outro, nosso):
            if p and p.poll() is None:
                p.kill()
    for s in ("tests/fumaca-externos.sh", "tools/compilar-externos.sh"):
        texto = (RAIZ / s).read_text(encoding="utf-8")
        assert "pegar_trava_pesado" in texto and "sim.lock" not in texto, s
    compilar = (RAIZ / "tools/compilar-externos.sh").read_text(encoding="utf-8")
    assert "MemoryMax=$MEMORIA" in compilar
    assert "MEMORIA=\"${GROS_MEMORIA:-$(( mem_kb / 2 ))K}\"" in compilar     # metade da RAM, nunca ela inteira


def _receita_de_teste(tmp_path, **teste) -> "ext.Receita":
    return ext.Receita(pacote="gros-nao-existe", pasta=tmp_path, tipo="reempacotar", versao="1.0", revisao="0gros1",
                       arquitetura="all", licenca="MIT", copyright="", site="https://x", secao="", resumo="r",
                       descricao="", depende="", recomenda="", sugere="", destino="", links=[], excluir=[],
                       instalar=[], licenca_arquivo="", fontes=[], teste=teste)


def _comando(pasta: Path, nome: str, texto: str) -> Path:
    pasta.mkdir(exist_ok=True)
    c = pasta / nome
    c.write_text("#!/bin/sh\n" + texto, encoding="utf-8")
    c.chmod(0o755)
    return c


@tem_dpkg
@posix
def test_programa_que_foge_do_grupo_nao_derruba_a_fumaca(tmp_path, monkeypatch, capsys):
    """O RStudio seguiu gravando no HOME de teste depois do fim: apagar a pasta deu "Directory not empty" e a
    fumaça morreu no último programa. O fugitivo (setsid) tem de morrer, e sobra de lixo não pode ser exceção."""
    bin_ = tmp_path / "bin"
    # tela virtual de mentira: roda o comando direto, "captura" sempre com desenho, sleep curto
    _comando(bin_, "xvfb-run", 'while [ "$1" != sh ]; do shift; done; exec "$@"\n')
    _comando(bin_, "import", 'for a in "$@"; do u=$a; done; echo x > "$u"\n')
    _comando(bin_, "identify", "echo ${CORES_NA_TELA:-2702}\n")
    dormir = shutil.which("sleep")
    _comando(bin_, "sleep", f"exec {dormir} 0.1\n")
    pid = tmp_path / "pid"
    foge = _comando(tmp_path / "prog", "foge", f'echo $$ > "{pid}"; n=0\n'
                    f'while [ $n -lt 3000 ]; do n=$((n+1)); mkdir -p "$HOME/d/$n"; {dormir} 0.01; done\n')
    prog = _comando(tmp_path / "prog", "prog", f'setsid "{foge}" &\nexec {dormir} 600\n')
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
    ext.testar_instalados([_receita_de_teste(tmp_path, abre=str(prog))])
    saida = capsys.readouterr().out
    assert "ok    abre na tela virtual" in saida and "desenhou a janela" in saida, saida
    estado = Path(f"/proc/{pid.read_text().strip()}/stat")
    assert not estado.exists() or estado.read_text().rsplit(")", 1)[1].split()[0] == "Z", "o fugitivo ficou vivo"
    # janela aberta mas vazia (fundo e um cinza: 2 cores) não prova que o programa abriu
    monkeypatch.setenv("CORES_NA_TELA", "2")
    parado = _comando(tmp_path / "prog", "parado", f"exec {dormir} 600\n")
    ext.testar_instalados([_receita_de_teste(tmp_path, abre=str(parado), abre_espera="25")])
    saida = capsys.readouterr().out
    assert "FALHA abre na tela virtual" in saida and "segue vazia" in saida, saida
    # e se alguém ainda gravar na hora de apagar (Electron troca o próprio ambiente e escapa da marca)
    real = os.rmdir

    def ocupada(caminho, *a, **k):
        if "gros-ocupada" in str(caminho):
            raise OSError(39, "Directory not empty", str(caminho))
        return real(caminho, *a, **k)
    monkeypatch.setattr(os, "rmdir", ocupada)
    ext.testar_instalados([_receita_de_teste(tmp_path, funciona="mkdir gros-ocupada")])
    assert "ok    funciona: `mkdir gros-ocupada`" in capsys.readouterr().out


@tem_dpkg
@posix
def test_programa_travado_reprova_so_ele(tmp_path, monkeypatch, capsys):
    real = subprocess.run

    def curto(argv, **k):
        if "timeout" in k:
            k["timeout"] = 1
        return real(argv, **k)
    monkeypatch.setattr(subprocess, "run", curto)
    ext.testar_instalados([_receita_de_teste(tmp_path, funciona_a="exec sleep 20", funciona_b="true")])
    saida = capsys.readouterr().out
    assert "FALHA funciona: `exec sleep 20`" in saida and "não terminou" in saida and "ok    funciona: `true`" in saida


@posix
def test_iso_reinstala_o_que_vem_do_repositorio_local(tmp_path):
    """Ao refazer a etapa gros, um externo consertado e já instalado tem de ser reinstalado (não só os gros-*):
    `apt install gros-full` não troca uma dependência já satisfeita, e a ISO sairia com os arquivos velhos."""
    texto = (RAIZ / "iso" / "construir.sh").read_text(encoding="utf-8")
    trecho = re.search(r'^    ja="\$\(dentro .*?\n    \[ -z "\$ja" \][^\n]*$', texto, re.S | re.M)
    assert trecho, "construir.sh mudou: o trecho que monta a lista do --reinstall não está mais lá"
    repo = tmp_path / "var/local/gros-repo"
    repo.mkdir(parents=True)
    (repo / "Packages").write_text("".join(f"Package: {p}\nVersion: 1\nDepends: bash\n\n" for p in
                                           ("gros-core", "projectlibre", "rstudio", "typst")), encoding="utf-8")
    script = ("set -euo pipefail\nR=" + str(tmp_path) + "\n"
              "dentro() { printf 'ii  bash\\nii  gros-core\\nii  gros-antigo\\nii  projectlibre\\nrc  typst\\n'; }\n"
              'apt_instalar() { echo "apt $*"; }\n' + trecho.group(0) + "\n")
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    # fora: bash (não é nosso), gros-antigo (saiu de dist/), typst (removido), rstudio (não instalado)
    assert r.returncode == 0 and r.stdout.split() == ["apt", "--reinstall", "gros-core", "projectlibre"], r


def test_lintian_morto_nao_vira_zero_erros(tmp_path, monkeypatch, capsys):
    """Sem memória na forja, o kernel matou o lintian no .deb do RStudio e o relatório saiu "0 erro(s)"."""
    r = ext.receitas(["rstudio"])[0]
    (tmp_path / r.arquivo_deb).write_bytes(b"")
    monkeypatch.setattr(ext.subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(argv, -9, "", ""))
    assert ext.lint([r], tmp_path) == 0               # .deb do fornecedor: só informa, não reprova
    saida = capsys.readouterr().out
    assert "não terminou (código -9" in saida and "0 erro(s)" not in saida


def test_flags_de_compilacao_sem_avx2(monkeypatch):
    if shutil.which("dpkg-buildflags") is None:
        pytest.skip("precisa de dpkg-buildflags")
    f = ext._flags_de_compilacao()
    for var in ("CFLAGS", "CXXFLAGS"):
        assert "-march=x86-64" in f[var].split() and "-march=native" not in f[var] and "x86-64-v3" not in f[var]
        assert "-g" not in f[var].split() and "-flto" not in f[var]
    assert "-flto" not in f["LDFLAGS"]


def test_metapacotes_com_e_sem_externos(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("gerar_meta", RAIZ / "tools" / "gerar-metapacotes.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "SAIDA", tmp_path / "meta")

    def partes(nome):
        c = (tmp_path / "meta" / nome / "control").read_text(encoding="utf-8").split("Description:")[0]
        dep, _, sug = c.partition("Suggests:")
        return " ".join(dep.split()), " ".join(sug.split())

    m.gerar(sem_fornecedor=False)
    dep, sug = partes("gros-estatistica")
    assert "rstudio," in dep and "quarto," in dep and "rstudio" not in sug
    assert "arduino-ide" in partes("gros-embedded")[0]
    m.gerar(sem_fornecedor=False, sem_externos=True)
    dep, sug = partes("gros-estatistica")
    assert "rstudio" not in dep and "rstudio" in sug
    assert "externo" in (tmp_path / "meta/gros-estatistica/raiz/usr/share/gros/pendentes/gros-estatistica.txt").read_text()
    m.gerar(sem_fornecedor=True)
    assert "rstudio" in partes("gros-estatistica")[1]


def test_faltando_aponta_externo_ausente(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "extras").mkdir(parents=True)
    (dist / "gros-estatistica_0.1.0_all.deb").write_bytes(b"")
    (dist / "extras" / ext.receitas(["quarto"])[0].arquivo_deb).write_bytes(b"")
    monkeypatch.setattr(ext, "_campo_deb", lambda deb, campo: {"Recommends": "rstudio, quarto"}.get(campo, "gros-core (= 0.1.0), r-base"))
    assert ext.faltando("full", dist) == ["rstudio"]
    assert ext.faltando("lite", dist) == []           # a Lite não pede externo
    monkeypatch.setattr(ext, "_campo_deb", lambda deb, campo: "gros-core (= 0.1.0), r-base")
    assert ext.faltando("full", dist) == []           # montado com GROS_SEM_EXTERNOS: só sugere


# ------------------------------------------------------------------ sistema instalado (gros-externos, ADR 0024)

def test_receitas_do_catalogo_dizem_o_tamanho():
    """É o que o gros install mostra antes de baixar centenas de MB."""
    for n in ("arduino-ide", "rstudio", "quarto", "duckdb", "projectlibre", "typst", "hneemann-digital", "railway"):
        assert ext.receitas([n])[0].fontes[0].tamanho > 5_000_000, n


def _instalar_falso(tmp_path, monkeypatch, estados, falha_no_apt=()):
    """ext.instalar com montagem e apt de mentira; devolve (código, pacotes levados ao apt)."""
    monkeypatch.setattr(ext, "TRAB", tmp_path / "ext" / "montagem")
    monkeypatch.setattr(ext, "CACHE", tmp_path / "cache")
    (tmp_path / "cache").mkdir(exist_ok=True)
    monkeypatch.setattr(ext, "estado", lambda r: ("", estados[r.pacote]))
    levados = []

    def montar(r):
        for f in r.fontes:
            (ext.CACHE / f.arquivo).write_bytes(b"x")
        if r.pacote == "typst":
            raise ext.Falha("sha256 NÃO confere")
        deb = tmp_path / f"{r.pacote}.deb"
        deb.write_bytes(b"")
        return deb

    def run(argv, **kw):
        if "install" in argv:
            levados.append(Path(argv[-1]).stem)
        return subprocess.CompletedProcess(argv, 100 if "install" in argv and levados[-1] in falha_no_apt else 0)
    monkeypatch.setattr(ext, "montar", montar)
    monkeypatch.setattr(ext.subprocess, "run", run)
    return ext.instalar(ext.receitas(list(estados))), levados


def test_instalar_no_sistema_um_que_falha_nao_impede_o_outro(tmp_path, monkeypatch):
    n, levados = _instalar_falso(tmp_path, monkeypatch, {"typst": "falta", "duckdb": "antigo", "railway": "ok"})
    assert n == 1 and levados == ["duckdb"]                # soma errada não chega ao apt; o que está em dia não é refeito
    guardados = {p.name.split("-", 1)[1] for p in (tmp_path / "cache").iterdir()}
    assert not any("duckdb" in g for g in guardados)       # instalado: o download sai do disco


def test_apt_ocupado_nao_joga_fora_o_download(tmp_path, monkeypatch):
    n, _ = _instalar_falso(tmp_path, monkeypatch, {"duckdb": "falta"}, falha_no_apt=("duckdb",))
    assert n == 1 and any("duckdb" in p.name for p in (tmp_path / "cache").iterdir())


def test_sem_espaco_nao_comeca_a_baixar(tmp_path, monkeypatch):
    monkeypatch.setattr(ext.shutil, "disk_usage", lambda p: type("U", (), {"free": 1_000_000_000})())
    n, levados = _instalar_falso(tmp_path, monkeypatch, {"rstudio": "falta"})
    assert n == 1 and levados == [] and not list((tmp_path / "cache").iterdir())


def test_instalar_recusa_fora_do_sistema(capsys):
    assert ext.main(["instalar", "duckdb"]) == 1 and "gros install" in capsys.readouterr().err


@posix
def test_pacote_leva_as_receitas_e_o_programa(tmp_path):
    subprocess.run(["bash", str(RAIZ / "packages/gros-externos/montar"), str(tmp_path), str(RAIZ)], check=True)
    assert (tmp_path / "usr/lib/gros/externos/externos.py").is_file()
    levadas = {p.name for p in (tmp_path / "usr/share/gros/externos/receitas").iterdir()}
    assert levadas == {r.pacote for r in ext.do_catalogo() if r.tipo != "compilar"} and "qcad" not in levadas


def test_faltando_acusa_externo_de_revisao_velha(tmp_path, monkeypatch, capsys):
    """Só o nome não basta: a Full sairia com o .deb guardado antes da receita mudar de revisão."""
    dist = tmp_path / "dist"
    (dist / "extras").mkdir(parents=True)
    (dist / "gros-embedded_0.1.0_all.deb").write_bytes(b"")
    monkeypatch.setattr(ext, "_campo_deb", lambda deb, campo: "gros-core (= 0.1.0), arduino-ide")
    r = ext.receitas(["arduino-ide"])[0]
    velho = f"arduino-ide_{r.versao}-0gros0_amd64.deb"
    (dist / "extras" / velho).write_bytes(b"")
    assert ext.faltando("full", dist) == ["arduino-ide"]
    saida = capsys.readouterr()
    assert saida.out == "" and velho in saida.err and r.arquivo_deb in saida.err
    (dist / "extras" / r.arquivo_deb).write_bytes(b"")
    assert ext.faltando("full", dist) == []
