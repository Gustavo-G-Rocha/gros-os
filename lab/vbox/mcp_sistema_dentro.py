#!/usr/bin/env python3
"""Roda DENTRO da VM descartável, como o usuário dela, com o agente no nível 3: usa as ferramentas do gros-mcp que mexem no
sistema (ADR 0033) e confere o efeito de cada uma. Quem o leva e chama é o testar-mcp-sistema.py.

    GROS_MCP_SERVIDOR=/usr/lib/gros/mcp/gros-mcp python3 mcp_sistema_dentro.py --maquina-descartavel [--minutos 60]

Imprime "ok" ou "FALHA" por item e termina com "FIM: tudo certo" (sai 0) ou "FIM: N falha(s)".
"""
import json
import os
import pty
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mcp_cliente import Cliente

RAIZ = os.environ.get("PROVA_RAIZ", "")                 # só o teste do roteiro usa: onde está o sistema de arquivos falso
PASTA = os.environ.get("PROVA_PASTA", "/var/lib/gros/agent/trabalho")
PROGRAMA, ARQUIVO = "sl", RAIZ + "/usr/games/sl"
falhas = 0


def confere(nome, passou, veio=""):
    global falhas
    falhas += not passou
    print(f"  {'ok   ' if passou else 'FALHA'} {nome}", flush=True)
    if not passou:
        print("        " + str(veio)[:1500], flush=True)
    return passou


def abrir():
    os.chdir(PASTA)                                     # sessão do Operador: fora daqui o servidor só lê
    c = Cliente(env=dict(os.environ))
    c.iniciar()
    return c


def usar(c, nome, tempo=900, **args):
    """(deu certo?, dados, texto)"""
    r = c.chamar(nome, args, timeout=tempo)
    return not r.get("isError"), r.get("structuredContent") or {}, r["content"][0]["text"]


def no_terminal(comando, digitar):
    """(código, saída) de um comando num terminal de verdade, com a resposta do dono digitada."""
    mestre, escravo = pty.openpty()
    p = subprocess.Popen(comando, stdin=escravo, stdout=escravo, stderr=escravo)
    os.close(escravo)
    os.write(mestre, digitar.encode())
    saida = b""
    try:
        while pedaco := os.read(mestre, 4096):
            saida += pedaco
    except OSError:                                     # o programa saiu e fechou o terminal
        pass
    os.close(mestre)
    return p.wait(timeout=60), saida.decode("utf-8", "replace")


def boot():
    return open("/proc/sys/kernel/random/boot_id").read().strip()


def instalar_ver_desfazer(c):
    deu, d, t = usar(c, "pacote_instalar", pacotes=[PROGRAMA], motivo="prova do k26")
    if not confere("instala um programa", deu and os.path.exists(ARQUIVO), t):
        return
    deu, m, t = usar(c, "mudancas_mostrar", id=d["registro"])
    confere("a mudança aparece com o motivo e diz que dá para desfazer", deu and m["motivo"] == "prova do k26" and m["desfazer"]["pode"], t)
    _, s, t = usar(c, "snapshot_listar", limite=50)
    pares = [x for x in s.get("snapshots", []) if x["tipo"] == "post" and x["pre"]]
    if not confere("o apt deixou o par de snapshots", bool(pares), t):
        return
    faixa = {"antes": pares[0]["pre"], "depois": pares[0]["numero"]}
    deu, diff, t = usar(c, "snapshot_diff", **faixa)
    confere("snapshot_diff mostra o arquivo e o pacote", deu and any("/usr/games/sl" in x for x in diff["arquivos"]) and PROGRAMA in diff["por_pacote"], t)
    deu, _, t = usar(c, "snapshot_desfazer", simular=True, **faixa)
    confere("simular não mexe", deu and os.path.exists(ARQUIVO), t)
    deu, _, t = usar(c, "snapshot_desfazer", motivo="prova do k26", **faixa)
    confere("desfazer tira o programa sem reiniciar", deu and not os.path.exists(ARQUIVO), t)
    r = subprocess.run(["dpkg-query", "-W", "-f=${Status}", PROGRAMA], capture_output=True, text=True)
    confere("o apt também sabe que saiu", "install ok installed" not in r.stdout, r.stdout)


def travas(c):
    _, d, t = usar(c, "snapshot_criar", descricao="prova do k26: travas")
    alvo = RAIZ + "/etc/gros/prova-k26"
    subprocess.run(["sudo", "-n", "--", "touch", alvo], check=False)
    deu, _, t = usar(c, "snapshot_desfazer", antes=d.get("numero") or 1)
    confere("desfazer recusa a faixa que mexe em /etc/gros", not deu and "recusado" in t and os.path.exists(alvo), t)
    subprocess.run(["sudo", "-n", "--", "rm", "-f", alvo], check=False)
    deu, _, t = usar(c, "config_escrever", caminho="/etc/gros/agent.level", conteudo="3")
    confere("não escreve o nível do agente", not deu and "piso fixo" in t, t)


def configurar(c):
    json_ = "/etc/prova-k26.json"
    deu, _, t = usar(c, "config_escrever", caminho=json_, conteudo="{ruim")
    confere("arquivo inválido não entra", not deu and not os.path.exists(RAIZ + json_), t)
    deu, _, t = usar(c, "config_escrever", caminho=json_, conteudo='{"a": 1}', motivo="prova do k26")
    st = os.stat(RAIZ + json_) if deu else None
    confere("arquivo válido entra, do root e 0644", deu and (st.st_uid == 0 or bool(RAIZ)) and st.st_mode & 0o777 == 0o644, t)
    if not RAIZ:
        log = subprocess.run(["sudo", "-n", "git", "-C", "/etc", "log", "-3", "--format=%s"], capture_output=True, text=True).stdout
        confere("o etckeeper guardou com o motivo", "config_escrever" in log and "prova do k26" in log, log)
    deu, d, t = usar(c, "config_ler", caminho=json_)
    confere("config_ler devolve o que ficou", deu and d["conteudo"] == '{"a": 1}', t)
    unidade = "/etc/systemd/system/cron.service.d/90-local.conf"
    deu, _, t = usar(c, "config_escrever", caminho=unidade, conteudo="[Service]\nExecStart=\nExecStart=/nao/existe\n")
    confere("complemento quebrado do systemd não entra", not deu and not os.path.exists(RAIZ + unidade), t)


def sem_clique(c, antes):
    for acao in ("reiniciar", "desligar", "suspender"):
        deu, _, t = usar(c, "sistema_energia", acao=acao)
        confere(f"sem o clique não vai {acao}", not deu and "não vou" in t, t)
    time.sleep(5)
    confere("a máquina continua ligada, no mesmo boot", boot() == antes)
    pergunta = {"pergunta": "Qual tema usar na prova do k26?", "opcoes": ["claro", "escuro"], "sugestao": 2, "porque": "descansa a vista"}
    _, um, t = usar(c, "agente_pendencia", **pergunta)
    _, dois, t = usar(c, "agente_pendencia", **pergunta)
    confere("a pergunta para o dono não se repete", bool(um.get("pendencia")) and um.get("pendencia") == dois.get("pendencia"), t)
    deu, d, t = usar(c, "sistema_modo", modo="ros")
    confere("Modo ROS liga e conta o que fez", deu and d["para"] == "ros", t)
    deu, _, t = usar(c, "pacote_atualizar", acao="iniciar")
    confere("em Modo ROS a atualização não começa", not deu and "Modo ROS" in t, t)
    cod, out = no_terminal(["gros", "changes", "undo", d.get("registro", "?")], "SIM\n")
    _, d, t = usar(c, "sistema_estado")
    confere("o dono desfaz o modo no terminal, com gros changes undo", cod == 0 and d["modo"] == "normal", out + t)
    if d["modo"] != "normal":
        usar(c, "sistema_modo", modo="normal")          # senão a atualização, a seguir, não começa


def atualizar(c, antes, minutos):
    deu, d, t = usar(c, "pacote_atualizar", acao="simular")
    confere("simula a atualização", deu and "total" in d["pacotes"], t)
    ini = time.time()
    deu, d, t = usar(c, "pacote_atualizar", acao="iniciar", motivo="prova do k26")
    confere(f"iniciar responde em menos de 30 s ({time.time() - ini:.0f} s)", deu and time.time() - ini < 30, t)
    c.fechar()
    c, fim = abrir(), time.time() + minutos * 60
    _, d, t = usar(c, "pacote_atualizar", acao="estado")
    confere("continua depois que a sessão fechou, ou já acabou", d.get("rodando") or bool(d.get("ultima")), t)
    while d.get("rodando") and time.time() < fim:
        time.sleep(float(os.environ.get("PROVA_PASSO", "20")))
        _, d, t = usar(c, "pacote_atualizar", acao="estado")
    u = d.get("ultima") or {}
    print("  info  " + json.dumps({k: u.get(k) for k in ("resultado", "nivel", "testes", "voltou_atras", "snapshots")} | {"reiniciar": d.get("reiniciar")},
                                  ensure_ascii=False)[:1500], flush=True)
    confere("a atualização terminou e contou o resultado", not d.get("rodando") and u.get("nivel") in ("ok", "falhou") and not u.get("volta_falhou"), t)
    confere("e não reiniciou a máquina", boot() == antes)
    return c


def main():
    if "--maquina-descartavel" not in sys.argv:
        print("isto instala, desfaz e atualiza de verdade: só numa VM de teste, com --maquina-descartavel", file=sys.stderr)
        return 2
    minutos = float(sys.argv[sys.argv.index("--minutos") + 1]) if "--minutos" in sys.argv else 60
    antes, c = boot(), abrir()
    for parte in (instalar_ver_desfazer, configurar, travas):
        try:
            parte(c)
        except Exception as e:  # noqa: BLE001 — uma parte quebrada não esconde as outras
            confere(f"{parte.__name__} foi até o fim", False, f"{type(e).__name__}: {e}")
    try:
        sem_clique(c, antes)
        c = atualizar(c, antes, minutos)
    except Exception as e:  # noqa: BLE001
        confere("a segunda metade foi até o fim", False, f"{type(e).__name__}: {e}")
    c.fechar()
    print("FIM: tudo certo" if not falhas else f"FIM: {falhas} falha(s)")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
