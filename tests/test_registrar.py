"""Serviço do root que grava o registro do agente (agent/registrar; ADR 0012; achados 4 e 15 da junção).

O agente só ACRESCENTA linhas pelo socket. Estes testes provam que, acrescentando, ele não consegue apagar
o que já foi gravado: a rotação não descarta nada, o teto recusa linhas novas em vez de jogar fora as
velhas, a taxa por uid segura a enchente e duas conexões ao mesmo tempo não giram uma por cima da outra.
O registrar roda de verdade (subprocesso), com a conexão feita por socketpair (o SO_PEERCRED funciona).
"""
import importlib
import json
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
REGISTRAR = RAIZ / "agent" / "registrar"
sys.path.insert(0, str(RAIZ / "agent"))

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="registrar roda em Linux")

UID = os.getuid() if hasattr(os, "getuid") else 0


def mandar(env, registro):
    """Uma conexão, como o systemd (Accept=yes) entrega ao registrar. Devolve (resposta, stderr)."""
    a, b = socket.socketpair()
    try:
        a.sendall((json.dumps(registro) + "\n").encode())
        a.shutdown(socket.SHUT_WR)
        r = subprocess.run([sys.executable, str(REGISTRAR)], stdin=b.fileno(), stdout=b.fileno(),
                           stderr=subprocess.PIPE, text=True, env=env, timeout=30)
        b.close()
        resposta = a.recv(64).decode().strip()
        return resposta, r.stderr
    finally:
        a.close()
        try:
            b.close()
        except OSError:
            pass


def ambiente(destino, maximo=1000, teto=10 ** 9, taxa=10 ** 9):
    return dict(os.environ, GROS_REGISTRO_DIR=str(destino), GROS_REGISTRO_MAX=str(maximo),
                GROS_REGISTRO_TETO=str(teto), GROS_REGISTRO_TAXA=str(taxa))


def ids_no_disco(destino):
    ids = set()
    for arq in destino.glob(f"{UID}.jsonl*"):
        ids |= {json.loads(linha)["id"] for linha in arq.read_text().splitlines() if linha.strip()}
    return ids


def tamanhos(destino):
    return {p.name: p.stat().st_size for p in destino.glob(f"{UID}.jsonl*")}


def test_rotacao_nao_apaga_e_o_teto_recusa_sem_jogar_fora(tmp_path, monkeypatch):
    destino = tmp_path / "registro"
    env = ambiente(destino, maximo=1000, teto=6000)
    aceitos, resposta, erro = [], "", ""
    for i in range(200):
        resposta, erro = mandar(env, {"id": f"id{i:04d}", "tipo": "mudanca", "resumo": "x" * 120})
        if resposta != "ok":
            break
        aceitos.append(f"id{i:04d}")
    assert resposta == "erro cheio", resposta
    assert "<4>registrar:" in erro and "CHEIO" in erro                    # aviso no journal (prioridade warning)
    girados = sorted(destino.glob(f"{UID}.jsonl.*"))
    assert len(girados) >= 2                                              # girou mais de uma vez…
    assert ids_no_disco(destino) == set(aceitos)                          # …e nada do que entrou sumiu

    antes = tamanhos(destino)
    # do mesmo tamanho das outras: uma linha bem menor pode caber no que sobrou, e isso muda com o nome da máquina
    assert mandar(env, {"id": "depois", "tipo": "mudanca", "resumo": "y" * 120})[0] == "erro cheio"
    assert tamanhos(destino) == antes                                     # cheio: nenhum arquivo muda
    assert json.loads((destino / f".{UID}.recusa").read_text())["motivo"] == "cheio"

    monkeypatch.setenv("GROS_REGISTRO_DIR", str(destino))
    import registro
    importlib.reload(registro)
    lidos = [r["id"] for r in registro.ler(reserva=False, sistema=False)]
    assert set(lidos) == set(aceitos) and lidos[0] == aceitos[0]          # gros changes ainda acha o primeiro
    recentes = {r["id"] for r in registro.ler(reserva=False, sistema=False, giros=1)}
    assert aceitos[-1] in recentes and aceitos[0] not in recentes         # widget/hook: só o recente


def test_taxa_por_uid_segura_a_enchente(tmp_path):
    destino = tmp_path / "registro"
    env = ambiente(destino, taxa=800)
    respostas = [mandar(env, {"id": f"t{i}", "tipo": "aviso", "resumo": "z" * 100})[0] for i in range(12)]
    assert respostas[0] == "ok" and "erro taxa" in respostas
    primeiro_erro = respostas.index("erro taxa")
    assert all(r == "erro taxa" for r in respostas[primeiro_erro:])     # acima da taxa, recusa até a hora virar
    assert ids_no_disco(destino) == {f"t{i}" for i in range(primeiro_erro)}
    assert oct((destino / f".{UID}.taxa").stat().st_mode & 0o777) == "0o600"
    # a recusa fica contada num arquivo do root que o dono lê: é o que o gros agent status e o widget mostram
    marca = json.loads((destino / f".{UID}.recusa").read_text())
    assert marca["linhas"] == len(respostas) - primeiro_erro and marca["motivo"] == "taxa"
    assert marca["desde"] <= marca["ultima"]
    assert oct((destino / f".{UID}.recusa").stat().st_mode & 0o777) == "0o644"


def test_recusa_velha_recomeca_a_conta_e_marca_estragada_nao_derruba(tmp_path):
    destino = tmp_path / "registro"
    destino.mkdir()
    arq = destino / f".{UID}.recusa"
    env = ambiente(destino, taxa=1)
    for antes in ('{"linhas": 900, "desde": "2020-01-01T00:00:00-03:00", "ultima": "2020-01-02T00:00:00-03:00", "motivo": "taxa"}',
                  "lixo", '{"linhas": "x", "desde": 1, "ultima": 2}', "[]"):
        arq.write_text(antes)
        assert mandar(env, {"id": "x", "tipo": "aviso", "resumo": "y"})[0] == "erro taxa"
        assert json.loads(arq.read_text())["linhas"] == 1
    assert mandar(env, {"id": "x", "tipo": "aviso", "resumo": "y"})[0] == "erro taxa"
    assert json.loads(arq.read_text())["linhas"] == 2


def test_conexoes_ao_mesmo_tempo_nao_perdem_linha_na_rotacao(tmp_path):
    destino = tmp_path / "registro"
    env = ambiente(destino, maximo=1500)
    respostas = {}

    def enviar(lote):
        for i in lote:
            respostas[f"c{i:03d}"] = mandar(env, {"id": f"c{i:03d}", "tipo": "mudanca", "resumo": "w" * 150})[0]

    fios = [threading.Thread(target=enviar, args=(range(k, 48, 8),)) for k in range(8)]
    for f in fios:
        f.start()
    for f in fios:
        f.join(120)
    assert set(respostas.values()) == {"ok"}
    assert ids_no_disco(destino) == set(respostas)
    assert len(list(destino.glob(f"{UID}.jsonl.*"))) >= 2


def test_uid_vem_do_socket_e_nao_do_texto(tmp_path):
    destino = tmp_path / "registro"
    resposta, _ = mandar(ambiente(destino), {"id": "u1", "tipo": "mudanca", "uid": 0, "resumo": "finge ser root"})
    assert resposta == "ok"
    linha = json.loads((destino / f"{UID}.jsonl").read_text())
    assert linha["uid"] == UID and not (destino / "0.jsonl").exists()


def test_socket_nao_cai_numa_rajada():
    """Limite de ativação fatal desligado; a rajada só fica mais lenta (achado 15)."""
    texto = (RAIZ / "packages" / "gros-agent" / "raiz" / "usr" / "lib" / "systemd" / "system"
             / "gros-registro.socket").read_text(encoding="utf-8")
    assert "TriggerLimitIntervalSec=0" in texto and "PollLimitBurst=" in texto and "Accept=yes" in texto
