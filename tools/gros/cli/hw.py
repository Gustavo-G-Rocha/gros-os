"""gros hw — hardware do GROS: placa de vídeo, driver em uso e motor de render do Gazebo (ADR 0014).

    gros hw gpu [--json] [--nao-gravar] [--motor ogre2|ogre|software]

Detecta as placas de vídeo (lspci; /sys de reserva), o driver em uso, o estado do driver NVIDIA
(versão, módulo aberto, modeset, Secure Boot), o renderizador OpenGL (glxinfo) ou EGL (eglinfo) e
escolhe o motor de render do Gazebo na ordem do plano mestre (7.5): ogre2 -> ogre -> software.
A escolha fica em ~/.config/gros/gpu.env (variáveis GROS_GZ_*), que o `gros sim` e o `gros bench` leem
com --render auto (o padrão): GROS_GZ_MOTOR e GROS_GZ_SOFTWARE (_simlib.escolher_render).

Também entrega ao `gros doctor` as checagens de vídeo (só /sys, /proc, lspci e o arquivo salvo) e as sugestões para o
que está ligado no USB. O doctor completo, numa sessão gráfica, mede e grava o motor quando ainda não há escolha ou a placa
ou o driver mudou; o `--brief`, que roda dentro de um gancho com prazo curto, nunca (ADR 0035). Só biblioteca padrão.
"""
from __future__ import annotations

import datetime
import glob
import importlib.util
import json
import os
import re
import subprocess

# ---------------------------------------------------------------- caminhos (trocáveis nos testes)

SYS = os.environ.get("GROS_SYS", "/sys")
PROC = os.environ.get("GROS_PROC", "/proc")
RUN = os.environ.get("GROS_RUN", "/run")
ROS = "lyrical"
gros = None                                        # a CLI, posta pelo registrar()

CLASSES_VIDEO = {"0300", "0302", "0380"}          # VGA, 3D (placa sem saída, comum em notebook), display
FABRICANTES = {"10de": "NVIDIA", "8086": "Intel", "1002": "AMD", "15ad": "VMware/VirtualBox",
               "80ee": "VirtualBox", "1af4": "virtio", "1234": "QEMU", "1b36": "QEMU (QXL)", "1414": "Hyper-V"}
SOFTWARE = re.compile(r"llvmpipe|softpipe|swrast|lavapipe|software rasterizer", re.I)
VIRTUAL = re.compile(r"SVGA3D|virgl|VMware|VirtualBox|QXL|Microsoft Basic", re.I)
GL_MINIMO_OGRE2 = 3.3                              # Ogre-Next (RenderSystem GL3+) pede OpenGL 3.3
SIMULA_PC_B = "simula PC B (8 GB, 4 CPUs, sem NVIDIA)"


# ---------------------------------------------------------------- utilidades

def _texto(args, timeout=20, qualquer_codigo=False):
    """Saída de um comando, ou None se ele não existe / falhou / demorou.
    qualquer_codigo: aceita a saída mesmo com código de erro (o eglinfo sai com 3 quando uma
    plataforma falha, mas as outras vêm certas)."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if (r.returncode == 0 or qualquer_codigo) and r.stdout.strip() else None


def _ler(caminho):
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def versao_gl(texto):
    """'4.6.0 NVIDIA 595.99.02' / '4.5 (Core Profile) Mesa 25.2' / 'OpenGL ES 3.2 Mesa' -> 4.6 / 4.5 / 3.2"""
    m = re.search(r"(\d+)\.(\d+)", texto or "")
    return float(f"{m.group(1)}.{m.group(2)}") if m else None


def eh_software(renderizador):
    return bool(SOFTWARE.search(renderizador or ""))


# ---------------------------------------------------------------- placas (lspci / sysfs)

_LINHA_PCI = re.compile(
    r"^(?P<slot>(?:[0-9a-f]{4}:)?[0-9a-f]{2}:[0-9a-f]{2}\.[0-7])\s+(?P<tipo>.+?) \[(?P<classe>[0-9a-f]{4})\]:\s+"
    r"(?P<nome>.*?)\s*\[(?P<ven>[0-9a-f]{4}):(?P<dev>[0-9a-f]{4})\](?:\s*\(rev (?P<rev>[0-9a-f]+)\))?.*$", re.I)


def ler_lspci(texto):
    """Placas de vídeo na saída de `lspci -nnk`. Cada uma: slot, classe, tipo, fabricante, ids, nome, driver, modulos."""
    placas, atual = [], None
    for linha in (texto or "").splitlines():
        if not linha.strip():
            continue
        if not linha[0].isspace():
            atual = None
            m = _LINHA_PCI.match(linha.strip())
            if m and m.group("classe").lower() in CLASSES_VIDEO:
                ven, dev = m.group("ven").lower(), m.group("dev").lower()
                atual = {"slot": m.group("slot").lower(), "classe": m.group("classe").lower(), "tipo": m.group("tipo"),
                         "fabricante_id": ven, "dispositivo_id": dev, "fabricante": FABRICANTES.get(ven, ven),
                         "nome": _nome_curto(m.group("nome"), ven), "driver": None, "modulos": [], "principal": None}
                placas.append(atual)
            continue
        if atual is None:
            continue
        chave, _, valor = linha.strip().partition(":")
        if chave == "Kernel driver in use":
            atual["driver"] = valor.strip()
        elif chave == "Kernel modules":
            atual["modulos"] = [x.strip() for x in valor.split(",") if x.strip()]
    return placas


def _nome_curto(nome, ven):
    """'NVIDIA Corporation TU117 [GeForce GTX 1650]' -> 'TU117 [GeForce GTX 1650]'"""
    for prefixo in ("NVIDIA Corporation ", "Intel Corporation ", "Advanced Micro Devices, Inc. [AMD/ATI] ",
                    "Advanced Micro Devices, Inc. ", "VMware ", "InnoTek Systemberatung GmbH "):
        if nome.startswith(prefixo) and len(nome) > len(prefixo):
            return nome[len(prefixo):]
    return nome


def ler_pci_sysfs(raiz=None):
    """Mesmo formato de ler_lspci, direto do /sys (sem nomes: só os ids). Marca a placa que o firmware usou."""
    raiz = raiz or SYS
    placas = []
    for d in sorted(glob.glob(os.path.join(raiz, "bus", "pci", "devices", "*"))):
        classe = (_ler(os.path.join(d, "class")) or "")[2:6].lower()
        if classe not in CLASSES_VIDEO:
            continue
        ven = (_ler(os.path.join(d, "vendor")) or "0x????")[2:].lower()
        dev = (_ler(os.path.join(d, "device")) or "0x????")[2:].lower()
        drv = os.path.join(d, "driver")
        placas.append({"slot": os.path.basename(d).lower(), "classe": classe, "tipo": "vídeo",
                       "fabricante_id": ven, "dispositivo_id": dev, "fabricante": FABRICANTES.get(ven, ven),
                       "nome": f"[{ven}:{dev}]", "driver": os.path.basename(os.readlink(drv)) if os.path.islink(drv) else None,
                       "modulos": [], "principal": _ler(os.path.join(d, "boot_vga")) == "1"})
    return placas


def placas_de_video():
    """lspci quando existe (dá os nomes); /sys sempre (dá a placa principal e serve sem pciutils)."""
    sysfs = {p["slot"].split(":", 1)[-1] if p["slot"].count(":") == 2 else p["slot"]: p for p in ler_pci_sysfs()}
    placas = ler_lspci(_texto(["lspci", "-nnk"]) or "") or list(sysfs.values())
    for p in placas:
        s = sysfs.get(p["slot"]) or sysfs.get(p["slot"].split(":", 1)[-1])
        if s:
            p["principal"] = s["principal"]
            p["driver"] = p["driver"] or s["driver"]
    return placas


# ---------------------------------------------------------------- renderizador (glxinfo / eglinfo)

def ler_glxinfo(texto):
    """`glxinfo -B` -> {api, fornecedor, renderizador, versao, gl, direto, acelerado, software}"""
    campos = {}
    for linha in (texto or "").splitlines():
        chave, sep, valor = linha.strip().partition(":")
        if sep and chave not in campos:
            campos[chave] = valor.strip()
    rend = campos.get("OpenGL renderer string")
    if not rend:
        return None
    versao = campos.get("OpenGL core profile version string") or campos.get("OpenGL version string") or ""
    acel = campos.get("Accelerated")
    r = {"api": "GLX", "fornecedor": campos.get("OpenGL vendor string"), "renderizador": rend, "versao": versao,
         "gl": versao_gl(versao), "direto": campos.get("direct rendering", "").lower() == "yes",
         "acelerado": None if acel is None else acel.lower() == "yes"}
    r["software"] = eh_software(rend) or r["acelerado"] is False or not r["direto"]
    r["virtual"] = bool(VIRTUAL.search(rend))
    return r


# ordem de preferência das plataformas do eglinfo (a sessão gráfica primeiro; "Device #N" = cada placa)
PLATAFORMAS_EGL = ("Wayland", "X11", "GBM", "Device", "Surfaceless")


def ler_eglinfo(texto):
    """`eglinfo -B` -> o mesmo dicionário de ler_glxinfo, da melhor plataforma.

    O eglinfo do mesa-utils 9 imprime "GBM platform:", "Wayland platform:", "X11 platform:",
    "Surfaceless platform:" e "Device platform:" com um "Device #N:" por placa. Fica a primeira
    plataforma (na ordem de PLATAFORMAS_EGL) com aceleração de verdade; se todas forem por software,
    a primeira que respondeu."""
    secoes, atual = [], None
    for linha in (texto or "").splitlines():
        s = linha.strip()
        m = re.fullmatch(r"(\w+) platform:", s)
        if m and m.group(1) != "Platform":
            atual = {"_nome": m.group(1)}
            secoes.append(atual)
            continue
        m = re.fullmatch(r"Device #(\d+):", s)
        if m:
            atual = {"_nome": "Device", "_num": int(m.group(1))}
            secoes.append(atual)
            continue
        if atual is None or s == "Platform Device platform:":
            continue
        chave, sep, valor = s.partition(":")
        if sep and chave not in atual:
            atual[chave] = valor.strip()
    candidatos = []
    for c in secoes:
        rend = c.get("OpenGL core profile renderer") or c.get("OpenGL compatibility profile renderer") or c.get("OpenGL ES profile renderer")
        if not rend:
            continue
        versao = c.get("OpenGL core profile version") or c.get("OpenGL compatibility profile version") or c.get("OpenGL ES profile version") or ""
        nome = c["_nome"] + (f" #{c['_num']}" if "_num" in c else "")
        candidatos.append({"api": f"EGL ({nome})", "fornecedor": c.get("EGL vendor string"),
                           "renderizador": rend, "versao": versao, "gl": versao_gl(versao), "direto": True,
                           "acelerado": None, "software": eh_software(rend), "virtual": bool(VIRTUAL.search(rend)),
                           "_ordem": PLATAFORMAS_EGL.index(c["_nome"]) if c["_nome"] in PLATAFORMAS_EGL else len(PLATAFORMAS_EGL)})
    candidatos.sort(key=lambda c: (c["software"], c["_ordem"]))      # estável: mantém a ordem dos Device #N
    for c in candidatos:
        c.pop("_ordem")
    return candidatos[0] if candidatos else None


def medir_renderizador():
    """GLX quando há sessão X/XWayland (é por onde RViz e Gazebo abrem janela); senão EGL (render sem janela)."""
    if os.environ.get("DISPLAY"):
        r = ler_glxinfo(_texto(["glxinfo", "-B"], timeout=15, qualquer_codigo=True))
        if r:
            return r
    return ler_eglinfo(_texto(["eglinfo", "-B"], timeout=15, qualquer_codigo=True))


# ---------------------------------------------------------------- NVIDIA, Secure Boot, boot

def estado_nvidia(proc=None, sys=None):
    """Driver NVIDIA carregado? -> {versao, aberto, modeset, fbdev} ou None."""
    proc, sys = proc or PROC, sys or SYS
    v = _ler(os.path.join(proc, "driver", "nvidia", "version"))
    if not v and not os.path.isdir(os.path.join(sys, "module", "nvidia")):
        return None
    m = re.search(r"\b(\d{3}\.\d+(?:\.\d+)?)\b", v or "") or None
    ler_param = lambda mod, p: _ler(os.path.join(sys, "module", mod, "parameters", p))  # noqa: E731
    return {"versao": m.group(1) if m else _ler(os.path.join(sys, "module", "nvidia", "version")),
            "aberto": "Open Kernel Module" in (v or ""), "modeset": ler_param("nvidia_drm", "modeset"),
            "fbdev": ler_param("nvidia_drm", "fbdev")}


def pacotes_nvidia():
    """Pacotes NVIDIA instalados (nome -> versão), pelo dpkg."""
    # o dpkg-query sai com 1 quando um dos padrões não acha nada, mas lista os outros
    out = _texto(["dpkg-query", "-W", "-f=${Package} ${Version} ${db:Status-Abbrev}\n",
                  "nvidia-driver-*", "linux-modules-nvidia-*", "nvidia-dkms-*", "gros-hw-nvidia"], qualquer_codigo=True) or ""
    pac = {}
    for linha in out.splitlines():
        partes = linha.split()
        if len(partes) >= 3 and partes[2].startswith("ii"):
            pac[partes[0]] = partes[1]
    return pac


def pacotes_do_driver():
    """Tudo que o `gros remove hw-nvidia` tira: o gros-hw-nvidia, o driver e os módulos de kernel dele.

    Tirar só o gros-hw-nvidia deixaria o driver e, com ele, o nvidia-kernel-common, que proíbe o nouveau sempre
    (o autoremove também o deixa para trás). O driver é reconhecido pelo pacote-fonte: programas de terceiros com
    "nvidia" no nome ficam, e a libxnvctrl0 também: tirá-la levaria os programas que a usam."""
    out = _texto(["dpkg-query", "-W", "-f=${Package}:${Architecture} ${db:Status-Abbrev} ${source:Package}\n"]) or ""
    nomes = []
    for linha in out.splitlines():
        partes = linha.split()
        if len(partes) != 3 or partes[1][1:2] not in ("i", "U", "F", "H", "W", "t"):
            continue                                      # só o que está (mesmo que pela metade) no disco
        nome, fonte = partes[0].split(":")[0], partes[2]
        if nome in ("gros-hw-nvidia", "nvidia-settings", "nvidia-prime") or nome.startswith("linux-modules-nvidia-") \
                or fonte.startswith("nvidia-graphics-drivers-"):
            nomes.append(partes[0] if partes[0].endswith(":i386") else nome)
    return sorted(nomes)


def secure_boot(sys=None):
    """True/False pela variável EFI SecureBoot; None em BIOS ou sem acesso."""
    arqs = glob.glob(os.path.join(sys or SYS, "firmware", "efi", "efivars", "SecureBoot-*"))
    if not arqs:
        return None
    try:
        with open(arqs[0], "rb") as f:
            dados = f.read()
        return dados[-1:] == b"\x01"
    except OSError:
        return None


def perfil_de_boot(cmdline=None):
    """Lê gros.perfil= e gros.video= da linha de comando do kernel (entradas extras do GRUB, ADR 0014)."""
    if cmdline is None:
        cmdline = _ler(os.path.join(PROC, "cmdline")) or ""
    v = {}
    for item in cmdline.split():
        if item.startswith(("gros.perfil=", "gros.video=")):
            k, _, val = item.partition("=")
            v[k[5:]] = val
    return v


def video_do_boot(cmdline=None):
    """O que a linha do kernel pediu para o vídeo: "normal", "nenhum", "livre", "nvidia", com "+nomodeset" se for o
    caso. Vai no gpu.env: a escolha do motor feita num boot sem a placa não serve para o boot com ela."""
    if cmdline is None:
        cmdline = _ler(os.path.join(PROC, "cmdline")) or ""
    return (perfil_de_boot(cmdline).get("video") or "normal") + ("+nomodeset" if "nomodeset" in cmdline.split() else "")


def escolha_do_boot(run=None):
    """O que o gros-gpu-escolher decidiu neste boot (/run/gros/gpu-escolha), ou {}."""
    v = {}
    for linha in (_ler(os.path.join(run or RUN, "gros", "gpu-escolha")) or "").splitlines():
        k, sep, val = linha.partition("=")
        if sep:
            v[k.strip()] = val.strip()
    return v


# ---------------------------------------------------------------- motor do Gazebo

def plugins_gazebo(ros=ROS):
    """Motores de render instalados (gz-rendering); None se o Gazebo não está instalado."""
    pastas = glob.glob(f"/opt/ros/{ros}/opt/gz_rendering_vendor/lib/gz-rendering-*/engine-plugins") + \
        glob.glob("/usr/lib/*/gz-rendering-*/engine-plugins")
    if not pastas:
        return None
    achados = set()
    for p in pastas:
        for nome in os.listdir(p):
            m = re.match(r"libgz-rendering-(ogre2?)\.so$", nome)
            if m:
                achados.add(m.group(1))
    return achados


def escolher_motor(render, plugins=None, placas=()):
    """Ordem do plano 7.5: ogre2 -> ogre -> software. Devolve {motor, software, motivo}.

    render: saída de ler_glxinfo/ler_eglinfo (ou None se não deu para medir)
    plugins: motores instalados (plugins_gazebo) ou None (Gazebo ausente: não restringe)
    """
    tem = (lambda m: True) if plugins is None else (lambda m: m in plugins)
    if render is None:
        com_driver = [p for p in placas if p.get("driver") and p["driver"] not in ("simpledrm", "efifb", "vesafb", "bochs-drm")]
        if com_driver and tem("ogre2"):
            return {"motor": "ogre2", "software": False,
                    "motivo": f"renderizador não medido (sem sessão gráfica nem eglinfo); placa com driver {com_driver[0]['driver']}. "
                              "Rode de novo dentro do Plasma para confirmar."}
        return {"motor": "ogre2" if tem("ogre2") else "ogre", "software": True,
                "motivo": "renderizador não medido e nenhuma placa com driver de vídeo: vai por software (llvmpipe)."}
    gl = render.get("gl") or 0.0
    if render.get("software"):
        motor = "ogre2" if gl >= GL_MINIMO_OGRE2 and tem("ogre2") else "ogre"
        return {"motor": motor, "software": True,
                "motivo": f"renderizador por software ({render['renderizador']}, OpenGL {gl}): o Gazebo roda, mas devagar — "
                          "prefira simulação nível 0–2, sem janela."}
    if gl >= GL_MINIMO_OGRE2 and tem("ogre2"):
        return {"motor": "ogre2", "software": False, "motivo": f"OpenGL {gl} com aceleração ({render['renderizador']})."}
    if tem("ogre"):
        return {"motor": "ogre", "software": False,
                "motivo": f"OpenGL {gl} < {GL_MINIMO_OGRE2} (o ogre2 pede 3.3): usa o motor antigo, ogre."}
    return {"motor": "ogre2", "software": True, "motivo": f"OpenGL {gl} sem o motor ogre instalado: ogre2 por software."}


def arquivo_escolha():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "gros", "gpu.env")


def assinatura(placas, nv=None):
    """(placas, drivers) em texto: se um dos dois mudou, a escolha gravada pode não valer mais."""
    ordem = sorted(placas, key=lambda p: p["slot"][-7:])
    versao = " " + nv["versao"] if nv and nv.get("versao") else ""
    return (",".join(f"{p['fabricante_id']}:{p['dispositivo_id']}" for p in ordem),
            ",".join((p.get("driver") or "nenhum") + (versao if p.get("driver") == "nvidia" else "") for p in ordem))


def gravar_escolha(escolha, render, caminho=None, placas=()):
    caminho = caminho or arquivo_escolha()
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    rend = (render or {}).get("renderizador", "não medido").replace('"', "'")
    placa, driver = assinatura(placas, estado_nvidia())
    linhas = [f"# gerado por `gros hw gpu` em {datetime.datetime.now():%Y-%m-%d %H:%M} — o `gros doctor` refaz se a placa ou o driver mudar",
              "# lido pelo `gros sim`/`gros bench` (--render auto): GROS_GZ_MOTOR escolhe o motor; GROS_GZ_SOFTWARE=1 liga"
              " LIBGL_ALWAYS_SOFTWARE=1. GROS_GZ_ARGS é para quem roda `gz sim` à mão",
              f"GROS_GZ_MOTOR={escolha['motor']}",
              f"GROS_GZ_SOFTWARE={1 if escolha['software'] else 0}",
              f'GROS_GZ_ARGS="--render-engine {escolha["motor"]}"',
              "# em que boot foi feita (gros.video= da linha do kernel): noutro boot o `gros sim` ignora, a não ser que"
              " o motor tenha sido forçado com --motor",
              f"GROS_GPU_BOOT={video_do_boot()}",
              f"GROS_GPU_FORCADO={1 if escolha.get('forcado') else 0}",
              f'GROS_GPU_PLACA="{placa}"',
              f'GROS_GPU_DRIVER="{driver}"',
              f'GROS_GPU_RENDERIZADOR="{rend}"',
              f"GROS_GPU_GL={(render or {}).get('gl') or ''}"]
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(linhas) + "\n")
    os.replace(tmp, caminho)
    return caminho


def ler_escolha(caminho=None):
    v = {}
    for linha in (_ler(caminho or arquivo_escolha()) or "").splitlines():
        if "=" in linha and not linha.startswith("#"):
            k, _, val = linha.partition("=")
            v[k.strip()] = val.strip().strip('"')
    return v


def escolha_de_outro_boot(escolha, boot=None):
    """O vídeo do boot em que a escolha automática foi feita, se não for o deste boot; senão None."""
    feito = escolha.get("GROS_GPU_BOOT")
    if not feito or escolha.get("GROS_GPU_FORCADO") == "1" or feito == (boot or video_do_boot()):
        return None
    return feito


def precisa_medir(gravada, placas, nv=None):
    """Por que a escolha gravada não serve mais, ou None. A que o dono forçou com --motor fica."""
    if gravada.get("GROS_GPU_FORCADO") == "1":
        return None
    if not gravada.get("GROS_GZ_MOTOR"):
        return "primeira vez"
    placa, driver = assinatura(placas, nv)
    if gravada.get("GROS_GPU_PLACA") != placa:
        return "a placa mudou"
    if gravada.get("GROS_GPU_DRIVER") != driver:
        return "o driver mudou"
    return "outro modo de vídeo no boot" if escolha_de_outro_boot(gravada) else None


def diferenca(gravada, escolha):
    """O que o gpu.env diz de diferente do que foi medido agora, ou None."""
    if not gravada.get("GROS_GZ_MOTOR"):
        return "ainda não há escolha gravada"
    dito = (gravada["GROS_GZ_MOTOR"], gravada.get("GROS_GZ_SOFTWARE") == "1")
    if dito == (escolha["motor"], escolha["software"]):
        return None
    nome = lambda m, s: m + (" por software" if s else "")  # noqa: E731
    return (f"gravado {nome(*dito)}, medido {nome(escolha['motor'], escolha['software'])}"
            + (" (o gravado foi forçado pelo dono com --motor)" if gravada.get("GROS_GPU_FORCADO") == "1" else ""))


def na_sessao_grafica():
    """Há uma tela desta máquina para medir? Root e quem veio por SSH mediriam outra coisa (ou gravariam em /root)."""
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and not os.environ.get("SSH_CONNECTION") \
        and os.geteuid() != 0


# ---------------------------------------------------------------- diagnóstico (usado pelo relatório e pelo doctor)

def diagnostico_nvidia(placas, nv, pacotes, sb, boot):
    """Lista de (estado, texto) sobre a placa NVIDIA. estado: ok | aviso | info."""
    nvidias = [p for p in placas if p["fabricante_id"] == "10de"]
    if not nvidias:
        if any(k.startswith("nvidia-driver-") for k in pacotes):
            return [("info", "driver NVIDIA instalado, mas sem placa NVIDIA (pode remover: gros remove hw-nvidia)")]
        return []
    msgs = []
    escolha = boot.get("escolha", "")
    if escolha == "livre" and boot.get("origem") == "automatico":
        msgs.append(("info", "placa NVIDIA que o driver instalado não aceita: o boot liberou o driver livre (nouveau)"))
    for p in nvidias:
        drv = p.get("driver")
        if drv == "nvidia":
            if nv:
                txt = f"driver nvidia {nv.get('versao') or '?'} ({'módulo aberto' if nv.get('aberto') else 'módulo proprietário'})"
                if nv.get("modeset") not in (None, "Y"):
                    msgs.append(("aviso", txt + " · nvidia-drm.modeset DESLIGADO: o Plasma Wayland não funciona assim"))
                else:
                    msgs.append(("ok", txt + " · modeset ligado" + (" · fbdev ligado" if nv.get("fbdev") == "Y" else "")))
            else:
                msgs.append(("ok", "driver nvidia em uso"))
        elif drv == "nouveau":
            msgs.append(("info", "driver livre (nouveau) em uso" + (" — escolhido no boot (gros.video=livre)" if escolha == "livre" else "")))
        elif boot.get("perfil") == "pc-b" or escolha == "nenhum":
            msgs.append(("info", "placa NVIDIA desligada neste boot (" + (SIMULA_PC_B if boot.get("perfil") == "pc-b" else "gros.video=nenhum") + ")"))
        elif any(k.startswith("nvidia-driver-") for k in pacotes):
            msgs.append(("aviso", "placa NVIDIA SEM driver carregado (veja: journalctl -k -b | grep -i -E 'nvrm|nvidia')"))
        else:
            msgs.append(("aviso", "placa NVIDIA sem driver: instale com  gros install hw-nvidia"))
    dkms = sorted(k for k in pacotes if k.startswith("nvidia-dkms-"))
    if dkms and sb:
        msgs.append(("aviso", f"{dkms[0]} (compilado na máquina) com Secure Boot ligado: só carrega com chave MOK. "
                              "O GROS usa os módulos assinados pela Canonical (gros install hw-nvidia)."))
    return msgs


def checagens_gpu():
    """Checagens do `gros doctor` (via CHECAGENS_EXTRAS do gros)."""
    placas = placas_de_video()
    boot = dict(perfil_de_boot(), **escolha_do_boot())
    if boot.get("perfil") == "pc-b":
        yield ("info", "perfil de boot", SIMULA_PC_B)
    elif boot.get("perfil") == "baixa-latencia":
        yield ("info", "perfil de boot", "baixa latência (preempt=full)")
    if not placas:
        yield ("info", "vídeo", "nenhuma placa de vídeo PCI encontrada")
    for p in placas:
        yield ("info", "vídeo", f"{p['fabricante']} {p['nome']} · driver {p.get('driver') or 'nenhum'}"
               + (" · principal" if p.get("principal") else ""))
    nv = estado_nvidia()
    for estado, txt in diagnostico_nvidia(placas, nv, pacotes_nvidia(), secure_boot(), boot):
        yield (estado, "NVIDIA", txt)
    e = ler_escolha()
    porque = None if doctor_breve() or not na_sessao_grafica() else precisa_medir(e, placas, nv)
    render = medir_renderizador() if porque else None
    if render:                                     # sem medida não grava: a tentativa fica para o próximo doctor
        nova = escolher_motor(render, plugins_gazebo(), placas)
        try:
            gravar_escolha(nova, render, placas=placas)
            fim = f"medido e gravado agora ({porque})"
        except OSError as erro:
            fim = f"medido agora, mas não consegui gravar ({erro.strerror})"
        yield ("info", "Gazebo (render)", f"{nova['motor']}{' por software' if nova['software'] else ''} — {fim}")
    elif e.get("GROS_GZ_MOTOR") and escolha_de_outro_boot(e):
        yield ("aviso", "Gazebo (render)", f"escolha feita noutro modo de vídeo ({escolha_de_outro_boot(e)}; "
               f"este boot: {video_do_boot()}), ignorada — rode: gros hw gpu")
    elif e.get("GROS_GZ_MOTOR"):
        yield ("info", "Gazebo (render)", e["GROS_GZ_MOTOR"] + (" por software" if e.get("GROS_GZ_SOFTWARE") == "1" else ""))
    else:
        yield ("info", "Gazebo (render)", "motor ainda não escolhido — rode: gros hw gpu")


def doctor_breve():
    """O doctor em curso é o --brief? Na dúvida, sim: ele não mede nem grava."""
    return getattr(gros, "DOCTOR_BREVE", True)


def modulo_usb():
    """O _usb.py desta pasta: a tabela única de aparelhos USB (ADR 0035)."""
    spec = importlib.util.spec_from_file_location("gros_cli_usb", os.path.join(os.path.dirname(os.path.realpath(__file__)), "_usb.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def pacotes_gros():
    """Os gros-* instalados."""
    out = _texto(["dpkg-query", "-W", "-f=${Package} ${db:Status-Abbrev}\n", "gros-*"], qualquer_codigo=True) or ""
    return {l.split()[0] for l in out.splitlines() if l.split()[1:2] == ["ii"]}


def checagens_usb():
    """O que ajudaria com os aparelhos ligados e não está instalado. No --brief só saem problemas, e isto não é um."""
    if doctor_breve():
        return
    usb = modulo_usb()
    tem = pacotes_gros()
    for pacote, nomes in usb.sugestoes({(a["vid"], a["pid"]) for a in usb.ligados(SYS)}, lambda p: p in tem):
        yield ("info", "aparelho USB", f"{', '.join(nomes)} — ajuda: gros install {pacote.removeprefix('gros-')}")


# ---------------------------------------------------------------- comando

def coletar(motor_forcado=None):
    placas = placas_de_video()
    render = medir_renderizador()
    plugins = plugins_gazebo()
    escolha = escolher_motor(render, plugins, placas)
    if motor_forcado:
        escolha = {"motor": "ogre2" if motor_forcado == "software" else motor_forcado,
                   "software": motor_forcado == "software", "motivo": f"forçado por você (--motor {motor_forcado})",
                   "forcado": True}
    boot = dict(perfil_de_boot(), **escolha_do_boot())
    nv, pac, sb = estado_nvidia(), pacotes_nvidia(), secure_boot()
    return {"placas": placas, "renderizador": render, "gazebo_plugins": sorted(plugins) if plugins is not None else None,
            "escolha": escolha, "difere_do_gravado": diferenca(ler_escolha(), escolha), "nvidia": nv,
            "pacotes_nvidia": pac, "secure_boot": sb, "boot": boot,
            "sessao": os.environ.get("XDG_SESSION_TYPE") or ("x11" if os.environ.get("DISPLAY") else None),
            "diagnostico": diagnostico_nvidia(placas, nv, pac, sb, boot)}


def relatorio(d):
    linhas = ["Placas de vídeo"]
    if not d["placas"]:
        linhas.append("  nenhuma encontrada")
    for p in d["placas"]:
        linhas.append(f"  {p['slot']}  {p['fabricante']:<8} {p['nome']}  [{p['fabricante_id']}:{p['dispositivo_id']}]"
                      f"  driver: {p.get('driver') or 'nenhum'}" + ("  (principal)" if p.get("principal") else ""))
    sb = {True: "ligado", False: "desligado", None: "não se aplica (BIOS) ou desconhecido"}[d["secure_boot"]]
    linhas.append(f"Secure Boot: {sb}" + (f" · sessão: {d['sessao']}" if d["sessao"] else ""))
    if d["boot"].get("perfil") == "pc-b":
        linhas.append(f"Boot: {SIMULA_PC_B}")
    elif d["boot"].get("perfil") == "baixa-latencia":
        linhas.append("Boot: baixa latência (preempt=full)")
    for estado, txt in d["diagnostico"]:
        linhas.append(("AVISO: " if estado == "aviso" else "NVIDIA: ") + txt)
    r = d["renderizador"]
    if r:
        linhas.append(f"Renderizador ({r['api']}): {r['renderizador']} · OpenGL {r['gl']} · "
                      + ("POR SOFTWARE" if r["software"] else "aceleração por hardware") + (" (máquina virtual)" if r.get("virtual") else ""))
        if r["software"] and any(p["fabricante_id"] == "10de" for p in d["placas"]):
            linhas.append("AVISO: há placa NVIDIA, mas o desenho está saindo por software — veja o gros doctor.")
    else:
        linhas.append("Renderizador: não medido (sem glxinfo/eglinfo ou sem sessão gráfica)")
    e = d["escolha"]
    linhas.append(f"Gazebo: motor {e['motor']}" + (" por software" if e["software"] else "") + f" — {e['motivo']}")
    if d["gazebo_plugins"] is None:
        linhas.append("  (Gazebo ainda não instalado: a escolha vale quando ele entrar)")
    return "\n".join(linhas)


def cmd_hw(a):
    d = coletar(a.motor)
    caminho = None
    if not a.nao_gravar:
        caminho = gravar_escolha(d["escolha"], d["renderizador"], placas=d["placas"])
    if a.json:
        d["gravado_em"] = caminho
        d["diagnostico"] = [{"estado": e, "texto": t} for e, t in d["diagnostico"]]
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return
    print(relatorio(d))
    if caminho:
        print(f"Escolha gravada em {caminho}")


def registrar(sub, principal):
    global ROS, gros
    gros = principal
    try:
        cp = gros.conf()
        ROS = cp["distro"].get("ros", ROS) if cp.has_section("distro") else ROS
    except Exception:  # noqa: BLE001 — sem distro.conf vale o padrão
        pass
    p = sub.add_parser("hw", help="hardware: placa de vídeo, driver e motor de render do Gazebo")
    p.add_argument("acao", nargs="?", default="gpu", choices=["gpu"])
    p.add_argument("--json", action="store_true", help="saída em JSON (para o agente)")
    p.add_argument("--nao-gravar", action="store_true", help="só mostra; não grava a escolha do motor")
    p.add_argument("--motor", choices=["ogre2", "ogre", "software"], help="força o motor do Gazebo")
    p.set_defaults(f=cmd_hw)
    # checagens de vídeo no `gros doctor` (o doctor percorre CHECAGENS_EXTRAS no fim de checagens())
    extras = gros.__dict__.setdefault("CHECAGENS_EXTRAS", [])
    extras += [c for c in (checagens_gpu, checagens_usb) if c not in extras]
    gros.__dict__.setdefault("REMOCAO_COMPLETA", {})["gros-hw-nvidia"] = pacotes_do_driver
    return ["hw"]
