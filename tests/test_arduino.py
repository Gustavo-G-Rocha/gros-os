"""gros dev arduino (ADR 0027): instala o que está fixado, confere a soma, liga nas contas sem tocar no que é da pessoa.

As placas aqui são de mentira (arquivos pequenos servidos por file://); compilar de verdade é a fumaça:
sudo make fumaca-toolchains GRUPOS=embarcado."""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
FIXADO = RAIZ / "packages/gros-core/raiz/usr/share/gros/arduino"
REGRAS = RAIZ / "packages/gros-core/raiz/usr/lib/udev/rules.d"
linux = pytest.mark.skipif(sys.platform == "win32", reason="Linux")


# ------------------------------------------------------------------ o que está fixado

def test_indices_fixados_sao_completos_e_seguros():
    d = json.loads((FIXADO / "package_index.json").read_text(encoding="utf-8"))
    pacotes = {p["name"]: p for p in d["packages"]}
    placas = {f"{n}:{x['architecture']}" for n, p in pacotes.items() for x in p["platforms"]}
    assert placas == {"arduino:avr", "esp32:esp32", "Heltec-esp32:esp32"}
    recursos = json.loads((FIXADO / "library_index.json").read_text(encoding="utf-8"))["libraries"]
    libs = {b["name"] for b in recursos}
    assert {"RadioLib", "Heltec ESP32 Dev-Boards"} <= libs
    assert not [x for b in recursos for x in b.get("dependencies") or [] if x["name"] not in libs]
    # os auxiliares sem os quais o arduino-cli exige internet já na primeira vez
    assert {t["name"] for t in pacotes["builtin"]["tools"]} == {"ctags", "dfu-discovery", "mdns-discovery",
                                                                "serial-discovery", "serial-monitor"}
    for p in pacotes.values():
        recursos += p["platforms"] + [s for t in p["tools"] for s in t["systems"]]
        for x in p["platforms"]:
            for t in x["toolsDependencies"]:
                assert (t["name"], t["version"]) in {(f["name"], f["version"]) for f in pacotes[t["packager"]]["tools"]}, t
    for r in recursos:
        assert r["url"].startswith("https://") and re.fullmatch(r"SHA-256:[0-9a-f]{64}", r["checksum"]) and int(r["size"]) > 0


def test_regra_do_platformio_e_a_oficial_e_nao_briga_com_a_nossa():
    """O pio recusa a regra que não tenha todas as linhas da dele; e ela só pode mexer em permissão e ModemManager."""
    bruto = (REGRAS / "99-platformio-udev.rules").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(bruto).hexdigest() == "ab581c9ef8523978f9300bb7687487543a804c9fe70c27ed95df1c9b79aaa0ec"  # 6.2.0
    linhas = [x for x in bruto.decode().splitlines() if x.strip() and not x.startswith("#")]
    feitos = {m for x in linhas for m in re.findall(r"([A-Z_]+(?:\{\w+\})?)(?::=|\+=|=(?!=))", x)}
    assert feitos == {"MODE", "ENV{ID_MM_DEVICE_IGNORE}", "ENV{ID_MM_PORT_IGNORE}", "ENV{MTP_NO_PROBE}"}
    nossa = (REGRAS / "60-gros-serial.rules").read_text(encoding="utf-8")
    assert 'TAG+="uaccess"' in nossa and 'GROUP="dialout"' in nossa       # continuam valendo depois da 99


# ------------------------------------------------------------------ o comando, com placas de mentira

class Lab:
    def __init__(self, tmp):
        self.tmp, self.opt, self.skel, self.casa = tmp, tmp / "opt", tmp / "skel", tmp / "casa"
        self.rede, self.share, self.cache = tmp / "rede", tmp / "share/arduino", tmp / "cache"
        for d in (self.rede, self.share, self.casa):
            d.mkdir(parents=True)

    def tar(self, nome, arquivos):
        caminho = self.rede / nome
        with tarfile.open(caminho, "w:gz") as t:
            for n, texto in arquivos.items():
                i = tarfile.TarInfo(n)
                i.size, i.mode = len(texto.encode()), 0o700 if n.endswith("exe") else 0o600
                t.addfile(i, io.BytesIO(texto.encode()))
        return self.recurso(caminho)

    def zip(self, nome, arquivos, atalhos=()):
        caminho = self.rede / nome
        with zipfile.ZipFile(caminho, "w") as z:
            for n, texto in arquivos.items():
                i = zipfile.ZipInfo(n)
                i.external_attr = (0o100755 if n.endswith("exe") else 0o100644) << 16
                z.writestr(i, texto)
            for n, alvo in atalhos:
                i = zipfile.ZipInfo(n)
                i.external_attr = 0o120777 << 16
                z.writestr(i, alvo)
        return self.recurso(caminho)

    @staticmethod
    def recurso(caminho):
        b = caminho.read_bytes()
        return {"url": caminho.as_uri(), "size": str(len(b)), "checksum": "SHA-256:" + hashlib.sha256(b).hexdigest()}

    def fixar(self, placa="1.0.0", biblioteca="1.0.0", outra=None):
        gcc = self.tar("gcc.tar.gz", {"gcc-x/bin/gcc.exe": "gcc", "gcc-x/lib.a": "a"})
        ferramenta = lambda nome: {"name": nome, "version": "9", "systems": [{"host": "x86_64-linux-gnu", **gcc}]}  # noqa: E731
        def pacote(nome):
            corpo = self.zip(f"{nome}-{placa}.zip", {f"{nome}-{placa}/boards.txt": placa, f"{nome}-{placa}/x.exe": "x"},
                             [(f"{nome}-{placa}/atalho", "boards.txt")])
            return {"name": nome, "platforms": [{"architecture": "avr", "version": placa, "name": nome, **corpo,
                    "toolsDependencies": [{"packager": nome, "name": "gcc", "version": "9"}]}], "tools": [ferramenta("gcc")]}
        pacotes = [pacote("um"), pacote("dois")]
        if outra:
            outra(pacotes)
        lib = self.zip(f"lib-{biblioteca}.zip", {f"Lora-{biblioteca}/Lora.h": biblioteca})
        (self.share / "package_index.json").write_text(json.dumps({"packages": pacotes}))
        (self.share / "library_index.json").write_text(json.dumps(
            {"libraries": [{"name": "Lora da Placa", "version": biblioteca, **lib}]}))

    def gros(self, acao):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GROS_")}
        env.update(GROS_SHARE=str(self.tmp / "share"), GROS_ARDUINO=str(self.opt), GROS_SKEL=str(self.skel), HOME=str(self.casa),
                   GROS_ARDUINO_CACHE=str(self.cache), GROS_LIB=str(self.tmp / "nada"), LANG="C.UTF-8")
        return subprocess.run([sys.executable, "-I", str(RAIZ / "tools/gros/gros"), "dev", "arduino", acao],
                              capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=60)


@pytest.fixture
def lab(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("como root o gros ignora os ajustes de teste")
    x = Lab(tmp_path)
    x.fixar()
    return x


@linux
def test_preparar_instala_uma_vez_e_liga_nas_contas(lab):
    assert lab.gros("status").returncode == 1
    r = lab.gros("preparar")
    assert r.returncode == 0, r.stdout + r.stderr
    gcc = lab.opt / "packages/um/tools/gcc/9"
    assert gcc.is_dir() and not gcc.is_symlink()
    assert (gcc.stat().st_mode & 0o777, (gcc / "bin/gcc.exe").stat().st_mode & 0o777, (gcc / "lib.a").stat().st_mode & 0o777) \
        == (0o755, 0o755, 0o644)                                                    # outras contas leem e executam
    assert (lab.opt / "packages/dois/tools/gcc/9").resolve() == gcc                  # a mesma ferramenta não vai duas vezes
    placa = lab.opt / "packages/dois/hardware/avr/1.0.0"
    instalado = json.loads((placa / "installed.json").read_text())["packages"]
    assert [(p["name"], len(p["platforms"]), [t["name"] for t in p["tools"]]) for p in instalado] == [("dois", 1, ["gcc"])]
    assert os.access(placa / "x.exe", os.X_OK) and os.readlink(placa / "atalho") == "boards.txt"
    for casa in (lab.casa, lab.skel):                                               # a conta de agora e as que vierem
        # a pasta da versão é da conta e só o conteúdo é atalho: com a pasta sendo atalho, o arduino-cli recusa remover
        # e atualizar ("not managed by package manager")
        minha = casa / ".arduino15/packages/um/hardware/avr/1.0.0"
        assert minha.resolve() == minha.absolute().parent.resolve() / "1.0.0" and not minha.is_symlink()
        assert os.readlink(minha / "boards.txt") == str(lab.opt / "packages/um/hardware/avr/1.0.0/boards.txt")
        assert (casa / "Arduino/libraries/Lora_da_Placa/Lora.h").read_text() == "1.0.0"
        for nome in ("package_index.json", "library_index.json"):
            arq = casa / ".arduino15" / nome
            assert not arq.is_symlink() and arq.stat().st_mtime < 1e9               # antigo: atualiza na primeira busca
    assert not lab.cache.exists() and not list(lab.opt.glob(".novo-*"))
    assert lab.gros("status").returncode == 0


@linux
def test_segunda_vez_nao_baixa_e_respeita_o_que_e_da_pessoa(lab):
    assert lab.gros("preparar").returncode == 0
    shutil.rmtree(lab.rede)
    dela = lab.casa / "Arduino/libraries/Lora_da_Placa"
    shutil.rmtree(dela)                                                              # é o que a IDE faz ao remover
    dela.mkdir()
    (dela / "Lora.h").write_text("minha")
    (lab.casa / ".arduino15/package_index.json").write_text("baixado por mim")
    shutil.rmtree(lab.casa / ".arduino15/packages/um/hardware/avr/1.0.0")
    assert (lab.opt / "packages/um/hardware/avr/1.0.0/boards.txt").exists()          # só os atalhos se foram
    (lab.casa / ".arduino15/packages/dois/hardware/avr/1.0.0/platform.local.txt").write_text("ajuste meu")
    r = lab.gros("preparar")
    assert r.returncode == 0, r.stderr
    assert (dela / "Lora.h").read_text() == "minha"
    assert (lab.casa / ".arduino15/package_index.json").read_text() == "baixado por mim"
    assert (lab.casa / ".arduino15/packages/um/hardware/avr/1.0.0/boards.txt").exists()
    assert (lab.casa / ".arduino15/packages/dois/hardware/avr/1.0.0/platform.local.txt").read_text() == "ajuste meu"


@linux
def test_outra_versao_que_a_pessoa_instalou_continua_valendo(lab):
    """O arduino-cli usa a versão mais nova que achar: pôr a nossa ao lado desfaria a escolha dela."""
    assert lab.gros("preparar").returncode == 0
    placa = lab.casa / ".arduino15/packages/um/hardware/avr"
    shutil.rmtree(placa / "1.0.0")
    (placa / "0.9.0").mkdir()
    (placa / "0.9.0/boards.txt").write_text("a dela")
    assert lab.gros("preparar").returncode == 0
    assert os.listdir(placa) == ["0.9.0"]
    assert lab.gros("status").returncode == 0


@linux
def test_versao_nova_troca_a_antiga(lab):
    assert lab.gros("preparar").returncode == 0
    lab.fixar(placa="2.0.0", biblioteca="2.0.0")
    assert lab.gros("status").returncode == 1
    r = lab.gros("preparar")
    assert r.returncode == 0, r.stderr
    assert os.listdir(lab.opt / "packages/um/hardware/avr") == ["2.0.0"]
    assert os.listdir(lab.casa / ".arduino15/packages/um/hardware/avr") == ["2.0.0"]
    assert (lab.casa / "Arduino/libraries/Lora_da_Placa/Lora.h").read_text() == "2.0.0"


@linux
def test_ferramenta_repetida_sobrevive_a_saida_da_original(lab):
    assert lab.gros("preparar").returncode == 0
    lab.fixar(outra=lambda ps: ps.pop(0))                                            # sai o pacote que tinha a pasta de verdade
    r = lab.gros("preparar")
    assert r.returncode == 0, r.stderr
    assert (lab.opt / "packages/dois/tools/gcc/9/lib.a").exists() and not (lab.opt / "packages/um/tools/gcc/9").exists()


@linux
def test_soma_errada_nao_instala(lab):
    alvo = lab.rede / "um-1.0.0.zip"
    alvo.write_bytes(alvo.read_bytes() + b"x")
    r = lab.gros("preparar")
    assert r.returncode == 1 and "SHA-256" in r.stderr and "Traceback" not in r.stderr
    assert not (lab.opt / "packages/um/hardware/avr/1.0.0").exists() and not list(lab.opt.glob(".novo-*"))


@linux
@pytest.mark.parametrize("atalho", [("p/fora", "/etc/passwd"), ("p/fora", "../../../x")])
def test_zip_com_atalho_para_fora_e_recusado(lab, atalho):
    ruim = lab.zip("ruim.zip", {"p/boards.txt": "x"}, [atalho])
    lab.fixar(outra=lambda ps: ps[0]["platforms"][0].update(ruim))
    r = lab.gros("preparar")
    assert r.returncode == 1 and "atalho para fora" in r.stderr
    assert not (lab.opt / "packages/um/hardware/avr/1.0.0").exists()


# ------------------------------------------------------------------ gancho da ISO, purge

@linux
@pytest.mark.parametrize("edicao,sem,roda", [("full", "0", True), ("full", "1", False), ("lite", "0", False)])
def test_gancho_da_iso(tmp_path, edicao, sem, roda):
    script = f'''set -euo pipefail
R={tmp_path}/r; EDICAO={edicao}; SEM_FORNECEDOR={sem}; GROS_CACHE={tmp_path}/cache
mkdir -p "$R/opt/gros/arduino"
log() {{ echo "log $*"; }}; dentro() {{ echo "dentro $*"; }}
mountpoint() {{ return 1; }}; mount() {{ echo "mount $*"; }}; umount() {{ echo "umount $*"; }}
. {RAIZ}/iso/ganchos/apps-30-arduino.sh
echo fim'''
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.endswith("fim\n"), r.stderr
    assert ("dentro gros dev arduino preparar" in r.stdout) == roda
    if roda:
        ordem = [r.stdout.index(x) for x in ("mount --bind", "dentro gros", "umount ")]
        assert ordem == sorted(ordem) and not (tmp_path / "r/var/cache/gros/arduino").exists()
        r = subprocess.run(["bash", "-c", script.replace('echo "dentro $*"', "false")], capture_output=True, text=True)
        assert r.returncode == 1 and "umount " in r.stdout and "fim" not in r.stdout      # falhou: solta e para


@linux
def test_purge_do_gros_core_leva_as_placas(tmp_path):
    (tmp_path / "opt/gros/arduino/x").mkdir(parents=True)
    (tmp_path / "opt/gros/outro").mkdir()
    skel = tmp_path / "etc/skel"
    (skel / "Arduino/libraries/Lora").mkdir(parents=True)
    (skel / "Arduino/libraries/Lora/Lora.h").symlink_to("/opt/gros/arduino/libraries/Lora/1/Lora.h")
    (skel / ".bashrc").write_text("")
    r = subprocess.run(["sh", str(RAIZ / "packages/gros-core/postrm"), "purge"], env={**os.environ, "DPKG_ROOT": str(tmp_path)})
    assert r.returncode == 0
    assert sorted(os.listdir(tmp_path / "opt/gros")) == ["outro"] and os.listdir(skel) == [".bashrc"]
