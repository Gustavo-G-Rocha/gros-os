"""Hardware: a placa de vídeo do Gazebo (hw_gpu_teste) e gravar programa em placa (hw_firmware_gravar). ADR 0035."""
from __future__ import annotations

import json
import os
import re
import shutil

from .. import auditoria, executar, tarefas
from ..registro import ErroFerramenta, ferramenta, texto
from . import _comum as c
from . import _hardware as h

# ---------------------------------------------------------------- vídeo


@ferramenta("hw_gpu_teste", "Testar a placa de vídeo",
            "Mede o OpenGL desta sessão e diz que motor de render o Gazebo deve usar (o mesmo teste do gros hw gpu, sem gravar). "
            "Avisa se a escolha gravada é outra.", "leitura")
def hw_gpu_teste(a, ctx):
    r = ctx.rodar(["gros", "hw", "gpu", "--json", "--nao-gravar"], timeout=50)
    try:
        d = json.loads(r.out)
        e = d["escolha"]
    except (ValueError, KeyError, TypeError):
        raise ErroFerramenta(f"o gros hw gpu não respondeu: {r.resumo_erro()}") from None
    rend = d.get("renderizador") or {}
    avisos = [x["texto"] for x in d.get("diagnostico", []) if x.get("estado") == "aviso"]
    if d.get("difere_do_gravado"):
        avisos.append(f"a escolha que o gros sim usa não é esta: {d['difere_do_gravado']}. Para gravar a medida: gros hw gpu")
    return {"placas": [{k: p.get(k) for k in ("fabricante", "nome", "driver", "principal")} for p in d.get("placas", [])],
            "renderizador": rend.get("renderizador"), "opengl": rend.get("gl"), "por_software": rend.get("software"),
            "sessao": d.get("sessao"), "motor": e["motor"], "motor_por_software": e["software"], "motivo": e["motivo"], "avisos": avisos}


# ---------------------------------------------------------------- firmware

COMPILAR, GRAVAR = "firmware-compilar", "firmware-gravar"          # as tarefas (ctx.tarefa)
LIMITE_COMPILAR_S, LIMITE_GRAVAR_S = 40 * 60, 10 * 60
RE_SEM_PLACA = re.compile(r"(?i)platform '?\S+'? (is )?not (found|installed)|unknown FQBN|platform not installed")


def _pasta() -> str:
    d = os.path.join(auditoria.registro.estado_usuario(), "firmware")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def _estado() -> dict:
    """{"compilado": o último pedido de compilação, "placas": {identidade: quando o dono disse sim}}"""
    try:
        d = json.loads(c.ler(os.path.join(_pasta(), "estado.json")) or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _guardar(**novo) -> None:
    arq = os.path.join(_pasta(), "estado.json")
    with open(arq + ".tmp", "w", encoding="utf-8") as f:
        json.dump({**_estado(), **novo}, f, ensure_ascii=False)
    os.replace(arq + ".tmp", arq)


def _projeto(caminho: str) -> tuple[str, str]:
    """(tipo, caminho): platformio e arduino são pastas que se compila; hex e bin já estão prontos."""
    p = os.path.realpath(os.path.expanduser(caminho))
    if os.path.isfile(p):
        fim = os.path.splitext(p)[1].lower()
        if fim in (".hex", ".bin"):
            return fim[1:], p
        if fim == ".ino":
            p = os.path.dirname(p)
    if os.path.isfile(os.path.join(p, "platformio.ini")):
        return "platformio", p
    if os.path.isfile(os.path.join(p, os.path.basename(p) + ".ino")):
        return "arduino", p
    raise ErroFerramenta(f"não reconheço {caminho}: espero a pasta de um projeto PlatformIO (com platformio.ini), a de um sketch do "
                         "Arduino (o .ino tem o mesmo nome da pasta) ou um arquivo .hex ou .bin pronto")


def _pio() -> str:
    """O PlatformIO vem pelo pipx, na conta do usuário: fora do PATH fixo do servidor. Roda com os poderes dele, como o projeto."""
    for nome in ("pio", "platformio", os.path.expanduser("~/.local/bin/pio"), os.path.expanduser("~/.platformio/penv/bin/pio")):
        exe = executar.achar(nome)
        if exe:
            return exe
    raise ErroFerramenta("o PlatformIO não está instalado: no terminal, gros apps sync (ele vem no gros-embedded)")


def _placa_arduino(ctx, projeto: str, porta: dict | None) -> str:
    """A placa (FQBN) quando o modelo não disse: a do sketch.yaml ou a que o arduino-cli reconhece na porta."""
    m = re.search(r"^default_fqbn:\s*[\"']?([A-Za-z0-9_.:=,-]+)", c.ler(os.path.join(projeto, "sketch.yaml")) or "", re.M)
    if m:
        return m.group(1)
    if porta:
        try:
            for d in json.loads(ctx.rodar(["arduino-cli", "board", "list", "--json"], timeout=20).out)["detected_ports"]:
                iguais = [b["fqbn"] for b in d.get("matching_boards") or [] if b.get("fqbn")]
                if d["port"]["address"] == porta["dispositivo"] and len(iguais) == 1:
                    return iguais[0]
        except (ValueError, KeyError, TypeError):
            pass
    raise ErroFerramenta("diga a placa (campo placa), porque não dá para descobrir sozinho: arduino:avr:uno, arduino:avr:nano, "
                         "arduino:avr:mega, esp32:esp32:esp32, Heltec-esp32:esp32:heltec_wifi_lora_32_V3…")


def _compilar(a, ctx) -> dict:
    tipo, projeto = _projeto(a["caminho"])
    if tipo in ("hex", "bin"):
        raise ErroFerramenta(f"{projeto} já está compilado: use acao=gravar")
    if ctx.tarefa("estado", GRAVAR, linhas=0)["rodando"]:
        raise ErroFerramenta("há uma gravação em andamento: espere (acao=estado)")
    placa = a.get("placa")
    if tipo == "platformio":
        args = [_pio(), "run", "-d", projeto, *(["-e", placa] if placa else [])]
    else:
        placa = placa or _placa_arduino(ctx, projeto, h.achar_porta(a["porta"]) if a.get("porta") else None)
        saida = os.path.join(_pasta(), "saida")
        if not ctx.tarefa("estado", COMPILAR, linhas=0)["rodando"]:
            shutil.rmtree(saida, ignore_errors=True)         # com dois programas lá dentro o arduino-cli não sabe qual gravar
        args = ["arduino-cli", "compile", "--fqbn", placa, "--output-dir", saida, projeto]
    r = ctx.tarefa("iniciar", COMPILAR, args, limite_s=LIMITE_COMPILAR_S)
    _guardar(compilado={"projeto": projeto, "tipo": tipo, "placa": placa})
    return {**r, "tipo": tipo, "placa": placa, "proximo": "acompanhe com acao=estado e, quando terminar, acao=gravar"}


def _mudou_depois(pasta: str, quando: float) -> str | None:
    """O primeiro arquivo do projeto mexido depois de `quando`. Pasta escondida (.pio, .git) não conta."""
    for raiz, pastas, arquivos in os.walk(pasta):
        pastas[:] = [p for p in pastas if not p.startswith(".")]
        for nome in arquivos:
            try:
                if os.stat(os.path.join(raiz, nome)).st_mtime > quando:
                    return os.path.relpath(os.path.join(raiz, nome), pasta)
            except OSError:
                continue
    return None


def _conferir_compilado(ctx, projeto: str, placa: str | None) -> dict:
    feito, e = _estado().get("compilado") or {}, ctx.tarefa("estado", COMPILAR, linhas=5)
    if feito.get("projeto") != projeto or (placa and placa != feito.get("placa")) or e["estado"] == "nunca_rodou":
        raise ErroFerramenta("compile antes, com acao=compilar e a mesma placa: só gravo o que compilou")
    if e["estado"] != "terminou":
        raise ErroFerramenta(f"a compilação deste projeto não terminou bem ({e['estado']}): nada foi gravado", {"compilacao": e})
    novo = _mudou_depois(projeto, os.path.getmtime(tarefas.arquivo(COMPILAR, "fim")))
    if novo:
        raise ErroFerramenta(f"{novo} mudou depois da compilação: compile de novo")
    return feito


def _comando_de_gravar(ctx, a: dict, tipo: str, alvo: str, porta: dict) -> tuple[list[str], str | None]:
    dev = porta["dispositivo"]
    if tipo == "bin":
        if not a.get("endereco"):
            raise ErroFerramenta("para um .bin de ESP32 diga o endereco: 0x0 se for a imagem completa (merged), 0x10000 se for só o "
                                 "programa. No lugar errado a placa não liga até ser gravada de novo")
        with open(alvo, "rb") as f:
            if f.read(1) not in (b"\xe9", b"\xff"):
                raise ErroFerramenta(f"{alvo} não parece imagem de ESP32 (não começa com E9): só gravo .bin de ESP32")
        return ["esptool", "--port", dev, "write_flash", a["endereco"], alvo], None
    if tipo == "hex":
        placa = a.get("placa") or _placa_arduino(ctx, os.path.dirname(alvo), porta)
        return ["arduino-cli", "upload", "--port", dev, "--fqbn", placa, "--input-file", alvo], placa
    placa = _conferir_compilado(ctx, alvo, a.get("placa")).get("placa")
    if tipo == "platformio":
        return [_pio(), "run", "-d", alvo, *(["-e", placa] if placa else []), "-t", "upload", "--upload-port", dev], placa
    return ["arduino-cli", "upload", "--port", dev, "--fqbn", placa, "--input-dir", os.path.join(_pasta(), "saida"), alvo], placa


def _identidade(p: dict) -> tuple[str, bool]:
    """(o que identifica esta placa, é dela mesma?). Com a série genérica, só vale até ela ser desligada: outra igual pode
    entrar no lugar, e o número que o kernel dá a cada aparelho ligado muda."""
    u = p["usb"]
    if u and not h.serie_generica(u.get("serie"), p):
        return f"{u['vid']}:{u['pid']}:{u['serie']}", True
    boot = (c.ler("/proc/sys/kernel/random/boot_id") or "").strip()
    return f"{u.get('vid')}:{u.get('pid')}@{u.get('entrada') or p['dispositivo']}#{u.get('vez')}/{boot}", False


def _gravar(a, ctx) -> dict:
    if not a.get("porta"):
        raise ErroFerramenta("para gravar falta dizer: porta (veja em hw_serial_listar)")
    tipo, alvo = _projeto(a["caminho"])
    p = h.achar_porta(a["porta"])
    h.exigir_livre(p)
    args, placa = _comando_de_gravar(ctx, a, tipo, alvo, p)
    ident, propria = _identidade(p)
    aprovadas = _estado().get("placas") or {}
    if ident not in aprovadas:
        vale = ("O sim vale para esta placa daqui em diante." if propria else
                "Esta placa não tem número de série próprio: o sim vale até ela ser desligada do computador.")
        nome = p["usb"].get("produto") or "aparelho serial"
        if not ctx.confirmar("Gravar um programa nesta placa?",
                             f"Placa: {nome} ({p['provavel'] or 'desconhecida'}) em {p['dispositivo']}\n"
                             f"Modelo: {placa or 'o que o projeto diz'}\nPrograma: {alvo}\n\n"
                             "O programa que está nela é apagado, e não há cópia dele: para voltar, é preciso gravar o antigo de novo.\n"
                             f"A placa reinicia: se ela move um robô, deixe as rodas no ar.\n\n{vale}", ident):
            raise ErroFerramenta(f"não gravei: {ctx.resposta}")
        p = h.achar_porta(a["porta"])                      # a pergunta ficou na tela um tempo: ainda é a mesma placa, e livre?
        h.exigir_livre(p)
        if _identidade(p)[0] != ident:
            raise ErroFerramenta(f"não gravei: a placa em {p['dispositivo']} não é mais a que você confirmou")
        _guardar(placas={**aprovadas, ident: auditoria.registro.agora_iso()})
    r = ctx.tarefa("iniciar", GRAVAR, args, limite_s=LIMITE_GRAVAR_S)
    return {**r, "tipo": tipo, "placa": placa, "porta": p["dispositivo"], "resumo": f"gravação de {os.path.basename(alvo)} em {p['dispositivo']}",
            "proximo": "acompanhe com acao=estado; não desligue a placa"}


@ferramenta("hw_firmware_gravar", "Compilar e gravar firmware",
            "Compila e grava um programa numa placa: sketch do Arduino, projeto PlatformIO, .hex (Arduino) ou .bin (ESP32). Primeiro "
            "acao=compilar, depois acao=gravar; os dois voltam na hora e se acompanham com acao=estado. Na primeira vez de cada "
            "placa o dono confirma na tela.", "outro",
            {"acao": texto("O que fazer.", enum=["compilar", "gravar", "estado", "parar"]),
             "caminho": texto("Pasta do projeto ou arquivo .hex/.bin (caminho inteiro).", r"^(/|~/)", maximo=400),
             "placa": texto("Arduino: a FQBN (arduino:avr:uno, esp32:esp32:esp32). PlatformIO: o ambiente do platformio.ini.",
                            r"^[A-Za-z0-9][A-Za-z0-9_.:=,-]*$", maximo=150),
             "porta": h.PORTA,
             "endereco": texto("Só para .bin: onde gravar (0x0, 0x10000).", r"^0x[0-9A-Fa-f]{1,7}$", maximo=9)},
            ["acao"], destrutiva=True)
def hw_firmware_gravar(a, ctx):
    if a["acao"] in ("compilar", "gravar"):
        if not a.get("caminho"):
            raise ErroFerramenta(f"para {a['acao']} falta dizer: caminho")
        return _compilar(a, ctx) if a["acao"] == "compilar" else _gravar(a, ctx)
    res = {"compilacao": ctx.tarefa(a["acao"], COMPILAR), "gravacao": ctx.tarefa(a["acao"], GRAVAR)}
    if RE_SEM_PLACA.search("\n".join(res["compilacao"].get("saida") or [])):
        res["dica"] = "o suporte a essa placa não está instalado nesta conta: gros dev arduino preparar"
    if a["acao"] == "parar":
        res["resumo"] = "compilação e gravação paradas"
    return res
