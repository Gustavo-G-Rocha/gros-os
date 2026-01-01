"""Identidade visual do GROS gerada dos tokens do distro.conf (plano mestre, seção 6).

Chamado por theme/gerar.py. Escreve, em <saida>/:
  raiz/...                      árvore que o gros-theme instala (packages/gros-theme/montar copia o que
                                está em identidade-pacote.txt)
    usr/share/gros/marca/         a onça (ADR 0053): logo, simbolo, mono, nome-escuro e nome-claro, em SVG
    usr/share/icons/hicolor/      ícone "gros" (lançador) em SVG + PNG 16..256, e "gros-symbolic", de uma cor só
    usr/share/wallpapers/GROS/    papel de parede do Plasma 6 (images/ claro, images_dark/ escuro)
    usr/share/plymouth/themes/gros/   tela de boot (módulo two-step)
    usr/share/initramfs-tools/hooks/gros-theme   leva as fontes do tema de boot para o initramfs
    usr/share/sddm/themes/gros/       tela de login (QML, Qt 6)
    usr/share/grub/themes/gros/       menu do GRUB (theme.txt + fundo + fontes .pf2); o postinst copia
                                      para /boot/grub/themes/gros, que é de onde o GRUB lê
    usr/share/plasma/look-and-feel/org.gros.{escuro,claro}/   temas globais + splash
    etc/sddm.conf.d/20-gros-tema.conf · etc/default/grub.d/60-gros-tema.cfg
    etc/xdg/kicker-extra-favoritesrc · etc/xdg/kcm-about-distrorc
  calamares/branding/gros/      marca do instalador (o gancho iso/ganchos/vivo-50-identidade.sh copia)
  galeria/                      fontes SVG das folhas da galeria (theme/galeria.py monta os PNGs)

A arte da marca e do papel de parede entra só por arte_marca() e arte_papel(): trocar de desenho é trocar o que elas
devolvem (ADR 0053).

Regra: nenhuma cor é escrita à mão. Cor só entra por PAPEL (fundo, texto, primaria...) lido dos tokens;
os modelos em theme/modelos/ não têm cor nenhuma (o teste confere).
Rasterização (SVG -> PNG) usa rsvg-convert; sem ele, os PNGs são pulados com aviso. Um PNG é refeito
quando o SVG muda ou quando muda a ferramenta/fonte (carimbo .identidade-ferramentas).
O que sobrar em raiz/, calamares/ e galeria/ de uma geração antiga (asset renomeado) é apagado.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path

import onca
import papel

AQUI = Path(__file__).resolve().parent
MODELOS = AQUI / "modelos"

# ---------------------------------------------------------------- papéis e combinações usadas

# Cada combinação de cor que algum asset USA, com o mínimo exigido (WCAG 2.x):
# 4,5 = texto normal · 3 = texto grande, ícone, contorno que identifica algo (1.4.11) · 7 = AAA.
# (frente, fundo, mínimo, onde). Os nomes são papéis dos tokens; "fixo:" = mesmo papel nos dois temas.
COMBINACOES = [
    ("texto_sobre_primaria", "primaria", 7.0, "botão Entrar do SDDM; item escolhido do GRUB; botões e passo atual do Boas-vindas"),
    ("primaria", "placa", 7.0, "logo com placa: ícone do lançador, splash claro, nome para fundo claro"),
    ("primaria", "fundo", 7.0, "símbolo e nome sem placa (Plymouth, GRUB, SDDM, splash); olho do papel de parede", ("escuro",)),
    ("primaria", "secundaria", 7.0, "símbolo na barra lateral do Calamares e nome na do Boas-vindas", ("escuro",)),
    ("primaria", "cartao", 7.0, "rosto do ícone no painel escuro, onde a placa quase some", ("escuro",)),
    ("placa", "cartao", 3.0, "placa do ícone no painel claro", ("claro",)),
    ("placa", "fundo", 3.0, "placa do logo no splash e no login claros", ("claro",)),
    ("placa", "secundaria", 3.0, "placa do nome na barra lateral do Boas-vindas", ("claro",)),
    ("primaria", "texto", 7.0, "íris do papel de parede dentro do contorno do olho", ("claro",)),
    ("texto", "fundo", 7.0, "nome GROS ao lado da marca; itens do GRUB; relógio do SDDM"),
    ("texto", "cartao", 7.0, "texto no cartão de login (SDDM) e barras inferiores; ícone gros-symbolic no painel"),
    ("texto_secundario", "cartao", 4.5, "dica/placeholder dos campos do SDDM"),
    ("texto_secundario", "fundo", 4.5, "rodapé do GRUB (contagem e teclas); data no splash; rótulos EFI/GPT do instalador"),
    ("negativo", "cartao", 4.5, "mensagem de senha errada (SDDM)"),
    ("link", "cartao", 3.0, "anel de foco dos campos (SDDM)"),
    ("borda", "cartao", 1.2, "contorno de campo (decorativo; o foco tem anel próprio)"),
    ("barra", "trilho", 3.0, "barra de progresso (Plymouth e splash) sobre o trilho"),
    ("texto", "secundaria", 7.0, "barra lateral do Calamares e botões secundários; nome GROS no Boas-vindas"),
    ("primaria", "fundo", 7.0, "passo atual na barra lateral do Calamares (fundo do item atual)", ("escuro",)),
    ("destaque", "cartao", 3.0, "ícone de aviso (Caps Lock) no SDDM"),
]


def papeis(tokens: dict, modo: str) -> dict:
    """Tokens do modo + papéis compostos (que só escolhem ENTRE tokens, nunca inventam cor)."""
    t = {k: v for k, v in tokens["temas"][modo].items() if not k.startswith("_")}
    # progresso: âmbar preenche (regra 6.2.1); no claro o trilho precisa ser escuro o bastante para a barra aparecer
    t["barra"] = t["primaria"]
    t["trilho"] = t["secundaria"] if modo == "escuro" else t["texto_secundario"]
    t["placa"] = tokens["temas"]["escuro"]["fundo"]       # atrás do logo, igual nos dois temas: âmbar nunca vai direto no claro
    return t


def combinacoes(tokens: dict) -> list[tuple[str, str, str, float, float, str]]:
    """[(modo, frente, fundo, razão, mínimo, onde)] para o teste e para o relatório."""
    import gerar  # noqa: PLC0415 — mesmo diretório; evita import circular no topo
    out = []
    for item in COMBINACOES:
        frente, fundo, minimo, onde = item[:4]
        modos = item[4] if len(item) > 4 else ("escuro", "claro")
        for modo in modos:
            t = papeis(tokens, modo)
            out.append((modo, t[frente], t[fundo], gerar.contraste(t[frente], t[fundo]), minimo, f"{onde} [{frente} sobre {fundo}]"))
    return out


def cores_dos_tokens(tokens: dict) -> set[str]:
    cores = set()
    for t in tokens["temas"].values():
        for k, v in t.items():
            if not k.startswith("_") and isinstance(v, str) and v.startswith("#"):
                cores.add(v.upper())
    return cores


# ---------------------------------------------------------------- utilidades

def _f(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".")


def preencher(modelo: str, ctx: dict) -> str:
    """Troca @chave@ pelo valor; chave desconhecida é erro (nada de cor esquecida no modelo)."""
    def troca(m):
        k = m.group(1)
        if k not in ctx:
            raise KeyError(f"modelo usa @{k}@, que não existe")
        return str(ctx[k])
    return re.sub(r"@([a-z][a-z0-9_.:]*)@", troca, modelo)


def contexto(tokens: dict, modo: str | None = None) -> dict:
    """Variáveis dos modelos: @nome@, @versao@, @fonte@..., @escuro.fundo@, e @cor:papel@ do modo pedido."""
    d = tokens["distro"]
    ctx = {
        "nome": d["nome"], "nome_longo": d.get("nome_longo", d["nome"]), "versao": d["versao"],
        "fonte": tokens["fontes"]["interface"], "fonte_codigo": tokens["fontes"]["codigo"],
        "raio_janela": tokens["forma"]["raio_janela_px"], "raio_botao": tokens["forma"]["raio_botao_px"],
        "borda_px": tokens["forma"]["borda_px"], "animacao_ms": tokens["forma"]["animacao_ms"],
        "painel_px": tokens["forma"].get("painel_px", "40"),
        "papeis": json.dumps([list(p) for p in PAPEIS]),
    }
    for m in tokens["temas"]:
        for k, v in papeis(tokens, m).items():
            ctx[f"{m}.{k}"] = v
    if modo:
        for k, v in papeis(tokens, modo).items():
            ctx[f"cor:{k}"] = v
    return ctx


# ---------------------------------------------------------------- a arte (ADR 0053)

ALTURA_PAPEL = 2160
# Tamanhos do papel de parede. O Plasma (e o SDDM, com a mesma conta) usa o de proporção mais perto da tela e corta a
# sobra dos dois lados: com um 16:9 só, a tela 16:10 e a 4:3 perderiam o focinho.
PAPEIS = ((3840, 2160), (1920, 1080), (2560, 1600), (1920, 1200), (3440, 1440), (1600, 1200))
NOME_PAPEL = "Onça"


def arte_marca(tokens: dict) -> dict[str, str]:
    """TODA a marca, em SVG: logo (com placa), simbolo (só em fundo escuro), mono (uma cor), nome-escuro e nome-claro
    (nome = para que fundo), e logo-N/mono-N, o desenho próprio de 16, 22 e 24 px. Para usar outra arte, devolva outros
    SVGs com estes nomes: nenhuma outra parte do tema desenha a marca."""
    if tokens["distro"]["nome"] != "GROS":
        raise ValueError("a palavra GROS da marca é desenhada (theme/onca.py): nome novo no distro.conf pede letras novas")
    e, c = tokens["temas"]["escuro"], tokens["temas"]["claro"]
    return onca.desenhos(ambar=e["primaria"], placa=e["fundo"], osso=e["texto"], tinta=c["texto"])


def arte_papel(tokens: dict, modo: str, largura: int = 3840) -> str:
    """O papel de parede em SVG, com ALTURA_PAPEL de altura e a largura pedida. Para usar outra arte, devolva outro SVG."""
    corpo = papel.wallpaper(tokens["temas"][modo], modo, largura)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{largura}" height="{ALTURA_PAPEL}" viewBox="0 0 {largura} {ALTURA_PAPEL}">\n'
            + "\n".join(corpo) + "\n</svg>\n")


def largura_papel(w: int, h: int) -> int:
    return round(ALTURA_PAPEL * w / h)


def dentro(svg: str, x: float, y: float, w: float, h: float) -> str:
    """Um SVG inteiro posto dentro de outro, na caixa pedida."""
    caixa = re.search(r'viewBox="([^"]+)"', svg).group(1)
    miolo = re.sub(r"^.*?<svg[^>]*>", "", svg, count=1, flags=re.S).rsplit("</svg>", 1)[0]
    return f'<svg x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}" viewBox="{caixa}">{miolo}</svg>'


def _largura(svg: str, altura: int) -> int:
    """Largura do desenho quando ele tem esta altura."""
    _, _, w, h = (float(v) for v in re.search(r'viewBox="([^"]+)"', svg).group(1).split())
    return round(altura * w / h)


# ---------------------------------------------------------------- peças pequenas (Plymouth, GRUB)

def svg_retangulo(w: int, h: int, cor: str, rx: float = 0, borda: str | None = None, bw: float = 1) -> str:
    extra = f' stroke="{borda}" stroke-width="{bw}"' if borda else ""
    o = bw / 2 if borda else 0
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<rect x="{o}" y="{o}" width="{w - 2 * o}" height="{h - 2 * o}" rx="{rx}" fill="{cor}"{extra}/></svg>\n')


def svg_cadeado(cor: str, tam: int = 24) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{tam}" height="{tam}" viewBox="0 0 24 24">'
            f'<path d="M 8 11 V 8 A 4 4 0 0 1 16 8 V 11" fill="none" stroke="{cor}" stroke-width="2.4"/>'
            f'<rect x="5" y="11" width="14" height="10" rx="2.5" fill="{cor}"/></svg>\n')


def svg_capslock(cor: str, tam: int = 24) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{tam}" height="{tam}" viewBox="0 0 24 24">'
            f'<path d="M 12 3 L 21 13 H 16 V 17 H 8 V 13 H 3 Z" fill="{cor}"/><rect x="8" y="19" width="8" height="2.5" fill="{cor}"/></svg>\n')


def svgs_nove_partes(prefixo: str, cor: str, raio: int, borda: str | None = None) -> dict[str, str]:
    """Pixmaps de 9 partes do GRUB (<prefixo>_nw ... _c) para uma caixa de canto arredondado.

    Viram PNG com transparência: o canto arredondado mostra o que estiver atrás (papel de parede,
    menu). O GRUB assinado do Ubuntu tem o leitor png embutido (ADR 0008).
    """
    r = raio
    lado = 2 * r + 2
    caixa = (f'<rect x="0.5" y="0.5" width="{lado - 1}" height="{lado - 1}" rx="{r - 0.5}" fill="{cor}"'
             + (f' stroke="{borda}" stroke-width="1"/>' if borda else "/>"))
    partes = {"nw": (0, 0, r, r), "n": (r, 0, 2, r), "ne": (r + 2, 0, r, r), "w": (0, r, r, 2), "c": (r, r, 2, 2),
              "e": (r + 2, r, r, 2), "sw": (0, r + 2, r, r), "s": (r, r + 2, 2, r), "se": (r + 2, r + 2, r, r)}
    return {f"{prefixo}_{k}": (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="{x} {y} {w} {h}">'
                               f"{caixa}</svg>\n") for k, (x, y, w, h) in partes.items()}


# ---------------------------------------------------------------- rasterização

def rasterizador() -> str | None:
    if os.environ.get("GROS_SEM_RASTER") == "1":
        return None
    return shutil.which("rsvg-convert")


def rasterizar(svg: Path, png: Path, w: int, h: int | None = None) -> None:
    png.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["rsvg-convert", "-w", str(w)] + (["-h", str(h)] if h else []) + ["-o", str(png), str(svg)]
    subprocess.run(cmd, check=True)


# Sobe quando muda o jeito de rasterizar (força refazer tudo, mesmo com os SVGs mais velhos que os PNGs).
GERADOR_VERSAO = 2


def assinatura_ferramentas(tokens: dict) -> str:
    """O que, fora dos SVGs, muda os PNGs e os .pf2: versões do rsvg-convert e do grub-mkfont e os arquivos
    de fonte que o fontconfig escolhe. Se mudar, tudo é refeito (o horário do arquivo não pega isso)."""
    partes = [f"gerador {GERADOR_VERSAO}"]
    for cmd in (["rsvg-convert", "--version"], ["grub-mkfont", "--version"]):
        if shutil.which(cmd[0]):
            r = subprocess.run(cmd, capture_output=True, text=True)
            partes.append((r.stdout or r.stderr).strip())
    f = tokens["fontes"]
    for familia, estilo in ((f["interface"], "Regular"), (f["interface"], "Bold"), (f["interface"], "SemiBold"),
                            (f["codigo"], "Regular")):
        arq = fonte_arquivo(familia, estilo)
        if arq and os.path.exists(arq):
            st = os.stat(arq)
            partes.append(f"{familia} {estilo}: {arq} {st.st_size} {int(st.st_mtime)}")
        else:
            partes.append(f"{familia} {estilo}: ausente")
    return "\n".join(partes) + "\n"


def fonte_arquivo(familia: str, estilo: str) -> str | None:
    """Caminho do arquivo da fonte pelo fontconfig, só se ele achar a família pedida (sem substituta)."""
    if not shutil.which("fc-match"):
        return None
    r = subprocess.run(["fc-match", "-f", "%{family}|%{file}", f"{familia}:style={estilo}"], capture_output=True, text=True)
    if r.returncode != 0 or "|" not in r.stdout:
        return None
    fam, arq = r.stdout.split("|", 1)
    return arq if familia.lower() in fam.lower() else None


# ---------------------------------------------------------------- arquivos de texto das peças

def plymouth_tema(tokens: dict) -> str:
    t = tokens["temas"]["escuro"]
    p = papeis(tokens, "escuro")
    hexa = lambda c: "0x" + c.lstrip("#").upper()  # noqa: E731
    fonte = tokens["fontes"]["interface"]
    blocos_avisos = []
    for sec, titulo in (("updates", "Instalando atualizações…"), ("system-upgrade", "Atualizando o sistema…"),
                        ("firmware-upgrade", "Atualizando o firmware…"), ("system-reset", "Restaurando o sistema…")):
        blocos_avisos += [f"[{sec}]", "SuppressMessages=true", "ProgressBarShowPercentComplete=true", "UseProgressBar=true",
                          f"Title={titulo}", "SubTitle=Não desligue o computador", ""]
    return "\n".join([
        "# GERADO por theme/gerar.py a partir do distro.conf — NÃO EDITE À MÃO.",
        "[Plymouth Theme]",
        f"Name={tokens['distro']['nome']}",
        f"Description=Tela de boot do {tokens['distro']['nome']}: fundo escuro, marca em âmbar e barra de progresso",
        "ModuleName=two-step",
        "",
        "[two-step]",
        f"Font={fonte} 12",
        f"TitleFont={fonte} 24",
        f"MonospaceFont={tokens['fontes']['codigo']} 11",
        "ImageDir=/usr/share/plymouth/themes/gros",
        "WatermarkHorizontalAlignment=.5",
        "WatermarkVerticalAlignment=.45",
        "HorizontalAlignment=.5",
        "VerticalAlignment=.62",
        "DialogHorizontalAlignment=.5",
        "DialogVerticalAlignment=.66",
        "TitleHorizontalAlignment=.5",
        "TitleVerticalAlignment=.30",
        "ProgressBarHorizontalAlignment=.5",
        "ProgressBarVerticalAlignment=.60",
        "ProgressBarWidth=240",
        "ProgressBarHeight=4",
        f"ProgressBarBackgroundColor={hexa(p['trilho'])}",
        f"ProgressBarForegroundColor={hexa(p['barra'])}",
        f"BackgroundStartColor={hexa(t['fundo'])}",
        f"BackgroundEndColor={hexa(t['fundo'])}",
        f"ConsoleLogBackgroundColor={hexa(t['fundo'])}",
        f"ConsoleLogTextColor={hexa(t['texto'])}",
        "Transition=none",
        "TransitionDuration=0.0",
        "MessageBelowAnimation=true",
        "UseFirmwareBackground=false",
        "DialogClearsFirmwareBackground=true",
        "",
        "[boot-up]",
        "UseEndAnimation=false",
        "UseProgressBar=true",
        "",
        "[shutdown]",
        "UseEndAnimation=false",
        "UseProgressBar=false",
        "",
        "[reboot]",
        "UseEndAnimation=false",
        "UseProgressBar=false",
        "",
        *blocos_avisos,
    ])


# Menu do GRUB: largura = MENU_LARGURA[0]% da tela + MENU_LARGURA[1] px, centralizado. Dá 720 px em 800x600
# (a resolução que o OVMF e muito firmware antigo usam com gfxmode=auto) e 1168 px em 1920x1080 — um
# menu só em porcentagem ficava estreito demais em 800x600 e cortava os títulos do menu da ISO.
# O teste mede cada título do iso/grub.cfg com as fontes .pf2 de verdade e confere que cabe em 800x600.
MENU_LARGURA = (40, 400)
MENU_TOPO, MENU_ALTURA = 26, 54          # % da tela
# O GRUB desenha a faixa do item escolhido com ALTURA + as bordas de cima e de baixo das peças "escolha" e empurra
# o texto dela para baixo pela borda de cima; ela não aumenta o passo entre os itens (ALTURA + ESPACO). Então
# ESPACO tem de ser maior que as duas bordas, senão a faixa cobre o topo do texto do item de baixo.
MENU_ITEM_ALTURA, MENU_ITEM_ESPACO, MENU_ITEM_RESPIRO = 30, 12, 14
MENU_ITEM_RAIO = 4                       # borda das peças "escolha": menor = texto desce menos ao ser escolhido
MENU_BARRA = 6                           # largura da barra de rolagem


def menu_largura(tela: int) -> int:
    """Largura da caixa do menu do GRUB numa tela de 'tela' px de largura (a mesma conta do GRUB)."""
    return tela * MENU_LARGURA[0] // 100 + MENU_LARGURA[1]


def menu_altura(tela: int) -> int:
    return tela * MENU_ALTURA // 100


def _grub_x_largura() -> tuple[str, str]:
    p, px = MENU_LARGURA
    return f"{_f((100 - p) / 2)}%-{_f(px / 2)}", f"{p}%+{px}"


def grub_tema(tokens: dict, fontes: dict[str, str]) -> str:
    """theme.txt do GRUB. fontes = {papel: nome-da-fonte-no-pf2}. Imagens em PNG (fundo e peças de 9 partes,
    estas com transparência nos cantos).

    O nome vem desenhado DENTRO do fundo (svg_grub_fundo): assim ele acompanha o fundo em qualquer
    resolução (o GRUB escala o fundo para cobrir a tela e recorta pelo centro)."""
    t = tokens["temas"]["escuro"]
    nome = tokens["distro"]["nome"]
    x, largura = _grub_x_largura()
    return "\n".join([
        "# GERADO por theme/gerar.py a partir do distro.conf — NÃO EDITE À MÃO.",
        f"# Tema do GRUB do {nome}. Vale para o menu inteiro, inclusive submenus (snapshots, opções avançadas).",
        'title-text: ""',
        'desktop-image: "fundo.png"',
        'desktop-image-scale-method: "crop"',
        f'desktop-color: "{t["fundo"]}"',
        f'terminal-font: "{fontes["terminal"]}"',
        'terminal-box: "terminal_box_*.png"',
        'terminal-left: "8%"', 'terminal-top: "10%"', 'terminal-width: "84%"', 'terminal-height: "80%"', 'terminal-border: "0"',
        "",
        "+ boot_menu {",
        f'    left = {x}', f'    top = {MENU_TOPO}%', f'    width = {largura}', f'    height = {MENU_ALTURA}%',
        f'    item_font = "{fontes["item"]}"',
        f'    item_color = "{t["texto"]}"',
        f'    selected_item_font = "{fontes["item_escolhido"]}"',
        f'    selected_item_color = "{t["texto_sobre_primaria"]}"',
        '    selected_item_pixmap_style = "escolha_*.png"',
        '    menu_pixmap_style = "menu_*.png"',
        f'    item_height = {MENU_ITEM_ALTURA}', f'    item_padding = {MENU_ITEM_RESPIRO}', f'    item_spacing = {MENU_ITEM_ESPACO}',
        '    icon_width = 0', '    icon_height = 0', '    item_icon_space = 0',
        '    scrollbar = true', f'    scrollbar_width = {MENU_BARRA}',
        '    scrollbar_thumb = "barra_*.png"',
        "}",
        "",
        "+ label {",
        '    id = "__timeout__"',
        f'    left = {x}', f'    top = {MENU_TOPO + MENU_ALTURA + 2}%', f'    width = {largura}', '    align = "center"',
        f'    font = "{fontes["rodape"]}"',
        f'    color = "{t["texto_secundario"]}"',
        '    text = "Iniciando em %d s"',
        "}",
        "",
        "+ label {",
        '    left = 0', '    top = 100%-48', '    width = 100%', '    align = "center"',
        f'    font = "{fontes["rodape"]}"',
        f'    color = "{t["texto_secundario"]}"',
        '    text = "↑ ↓ escolher   ·   Enter iniciar   ·   e editar   ·   c linha de comando"',
        "}",
        "",
    ])


# O GRUB lê o tema de /boot (o postinst do gros-theme copia de /usr/share/grub/themes/gros). Com a raiz
# criptografada e o /boot separado, o 00_header do grub-mkconfig pularia um tema na raiz sem avisar.
GRUB_TEMA = "/usr/share/grub/themes/gros"
GRUB_TEMA_BOOT = "/boot/grub/themes/gros"


def grub_default(nome: str) -> str:
    return "\n".join([
        f"# {nome} — tema do menu do GRUB (pacote gros-theme). Lido (como shell) pelo grub-mkconfig/update-grub.",
        "# O nome GROS nos títulos e o tempo do menu ficam no 50-gros.cfg do gros-desktop.",
        f"# O GRUB lê a cópia em {GRUB_TEMA_BOOT}, feita pelo postinst: com a raiz criptografada e o",
        f"# /boot separado, ele não enxerga {GRUB_TEMA}. Sem a cópia, fica o original.",
        f"GRUB_THEME={GRUB_TEMA_BOOT}/theme.txt",
        f'[ -f "$GRUB_THEME" ] || GRUB_THEME={GRUB_TEMA}/theme.txt',
        "GRUB_GFXMODE=auto",
        "",
    ])


def distribuidor_do_grub() -> str:
    """O GRUB_DISTRIBUTOR que o grub-mkconfig enxerga no /etc/default/grub.d/50-gros.cfg do gros-desktop. É a
    última atribuição: a primeira ("Ubuntu") é a do grub-install, que escolhe a pasta EFI por ela (ADR 0022)."""
    cfg = (AQUI.parent / "packages/gros-desktop/raiz/etc/default/grub.d/50-gros.cfg").read_text(encoding="utf-8")
    return re.findall(r'\bGRUB_DISTRIBUTOR="([^"\n]*)"$', cfg, re.M)[-1]


def nome_no_menu_do_grub(distribuidor: str) -> str:
    """O nome que o 10_linux do grub2-common 2.14 põe nas entradas do menu para um GRUB_DISTRIBUTOR
    (o teste compara com o 10_linux de verdade): só 'Ubuntu' e '...GNU/Linux' ficam sem o sufixo."""
    if not distribuidor:
        return "GNU/Linux"
    if distribuidor == "Ubuntu" or distribuidor.endswith("GNU/Linux"):
        return distribuidor
    return f"{distribuidor} GNU/Linux"


# 00_header do grub-mkconfig (grub2-common 2.14): extensão de imagem na pasta do tema -> 'insmod <leitor>'
LEITOR_GRUB = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".tga": "tga"}


def leitores_do_tema(pasta: Path) -> set[str]:
    """Leitores de imagem que o GRUB precisa para o tema nesta pasta (a mesma regra do 00_header)."""
    return {LEITOR_GRUB[p.suffix.lower()] for p in Path(pasta).iterdir() if p.suffix.lower() in LEITOR_GRUB}


def modulo_embutido(binario: bytes, modulo: str) -> bool:
    """O módulo está dentro da imagem EFI do GRUB? Cada módulo embutido leva o próprio nome como string
    isolada (seção .modname). É o mesmo que 'strings -n 3 | grep -x <módulo>' — o 'strings' padrão
    (mínimo de 4 letras) não mostra 'png', e foi por isso que a primeira versão do ADR 0008 errou."""
    return re.search(rb"(?<![\x20-\x7e])" + re.escape(modulo.encode()) + rb"(?![\x20-\x7e])", binario) is not None


def initramfs_gancho(tokens: dict) -> str:
    """Gancho do initramfs-tools: leva as fontes da tela de boot para dentro do initramfs.

    O gancho do Plymouth do Ubuntu só leva a fonte Ubuntu (e a põe como sans preferida); sem isto o pedido
    de senha do disco e as mensagens de atualização sairiam em Ubuntu, não na fonte do distro.conf.
    Nunca falha: um erro num gancho para o update-initramfs, e aí quem perde é a atualização do kernel."""
    f = tokens["fontes"]
    return "\n".join([
        "#!/bin/sh",
        "# GERADO por theme/gerar.py a partir do distro.conf — NÃO EDITE À MÃO. Pacote gros-theme.",
        f"# Leva para o initramfs as fontes da tela de boot do {tokens['distro']['nome']} ({f['interface']} e {f['codigo']}).",
        "# O gancho do Plymouth só leva a fonte Ubuntu; este roda depois dele (PREREQ) e só age quando a",
        "# tela de boot ativa é a gros. Sem 'set -e' de propósito: sai sempre com 0 (sem a fonte, o boot só",
        "# fica com a fonte Ubuntu; com erro, o update-initramfs inteiro falharia).",
        'PREREQ="plymouth"',
        'prereqs() { echo "$PREREQ"; }',
        'case "$1" in prereqs) prereqs; exit 0 ;; esac',
        ". /usr/share/initramfs-tools/hook-functions",
        "",
        'ativo="$(update-alternatives --query default.plymouth 2>/dev/null | sed -n \'s/^Value: //p\')"',
        '[ "$ativo" = /usr/share/plymouth/themes/gros/gros.plymouth ] || exit 0',
        "# o fontconfig do initramfs é montado pelo gancho do Plymouth (só para tema gráfico)",
        '[ -f "${DESTDIR}/etc/fonts/fonts.conf" ] || exit 0',
        "command -v fc-match >/dev/null 2>&1 || exit 0",
        "",
        "leva() {  # <família> <estilo>: o arquivo que o fontconfig escolhe, só se for mesmo dessa família",
        '    familia="$(fc-match -f \'%{family}\' "$1:style=$2" 2>/dev/null)"',
        '    arquivo="$(fc-match -f \'%{file}\' "$1:style=$2" 2>/dev/null)"',
        '    case "$familia" in',
        '        *"$1"*) if [ -f "$arquivo" ]; then copy_file font "$arquivo"; return 0; fi ;;',
        "    esac",
        '    echo "W: gros-theme: fonte $1 $2 não encontrada; a tela de boot fica com a fonte Ubuntu" >&2',
        "}",
        f'leva "{f["interface"]}" Regular',
        f'leva "{f["codigo"]}" Regular',
        "# as fontes do tema também viram as preferidas (o gancho do Plymouth põe a Ubuntu no 60-latin.conf;",
        "# o 59 é lido antes e fica na frente)",
        "mkdir -p \"${DESTDIR}/etc/fonts/conf.d\"",
        "cat > \"${DESTDIR}/etc/fonts/conf.d/59-gros-tema.conf\" <<'FIM'",
        '<?xml version="1.0"?>',
        '<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">',
        "<fontconfig>",
        f"  <alias><family>sans-serif</family><prefer><family>{f['interface']}</family></prefer></alias>",
        f"  <alias><family>monospace</family><prefer><family>{f['codigo']}</family></prefer></alias>",
        "</fontconfig>",
        "FIM",
        'fc-cache -s -y "${DESTDIR}" >/dev/null 2>&1',
        "exit 0",
        "",
    ])


def sddm_conf(tokens: dict) -> str:
    return "\n".join([
        f"# {tokens['distro']['nome']} — tela de login própria (pacote gros-theme).",
        "# Lido depois do 10-gros.conf do gros-desktop, então vence. O que o usuário escolhe em",
        "# Configurações > Tela de login vai para kde_settings.conf, que é lido depois e vence este.",
        "[Theme]",
        "Current=gros",
        "# cursor claro no tema escuro (plano 6.5)",
        "CursorTheme=Breeze_Light",
        "",
    ])


def sddm_theme_conf(tokens: dict) -> str:
    return "\n".join([
        "# GERADO por theme/gerar.py — NÃO EDITE À MÃO. Para mudar só nesta máquina, crie theme.conf.user ao lado.",
        "[General]",
        "# escuro | claro | auto (claro das 7h às 19h)",
        "variante=escuro",
        f"fonte={tokens['fontes']['interface']}",
        "# pasta (com / no fim): a imagem da proporção da tela, entre as que o tema traz; ou o caminho de uma imagem",
        "fundoEscuro=/usr/share/wallpapers/GROS/contents/images_dark/",
        "fundoClaro=/usr/share/wallpapers/GROS/contents/images/",
        "marcaEscuro=marca-escuro.svg",
        "marcaClaro=marca-claro.svg",
        "",
    ])


def sddm_metadata(tokens: dict) -> str:
    d = tokens["distro"]
    return "\n".join([
        "[SddmGreeterTheme]",
        f"Name={d['nome']}",
        f"Description=Tela de login do {d['nome']} (claro e escuro)",
        f"Author={d.get('mantenedor', '').split('<')[0].strip()}",
        "License=GPL-3.0-or-later",
        "Type=sddm-theme",
        f"Version={d['versao']}",
        "Website=",
        "Screenshot=previa.png",
        "MainScript=Main.qml",
        "ConfigFile=theme.conf",
        "Theme-Id=gros",
        "Theme-API=2.0",
        "QtVersion=6",
        "",
    ])


def lnf_metadata(tokens: dict, modo: str) -> str:
    d = tokens["distro"]
    nome = f"{d['nome']} {'Escuro' if modo == 'escuro' else 'Claro'}"
    return json.dumps({
        "KPackageStructure": "Plasma/LookAndFeel",
        "KPlugin": {
            "Authors": [{"Name": d.get("mantenedor", "").split("<")[0].strip()}],
            "Category": "",
            "Description": f"Tema global {'escuro' if modo == 'escuro' else 'claro'} do {d['nome']}: cores, ícones, "
                           "cursor, papel de parede, splash e o painel inferior do plano.",
            "Id": f"org.gros.{modo}",
            "License": "GPL-3.0-or-later",
            "Name": nome,
            "Version": d["versao"],
            "Website": "",
        },
    }, ensure_ascii=False, indent=4) + "\n"


def lnf_defaults(modo: str) -> str:
    escuro = modo == "escuro"
    return "\n".join([
        "# GERADO por theme/gerar.py — padrões aplicados junto com este tema global.",
        "[kdeglobals][KDE]",
        "widgetStyle=Breeze",
        "",
        "[kdeglobals][General]",
        f"ColorScheme={'GrosDark' if escuro else 'GrosLight'}",
        "",
        "[kdeglobals][Icons]",
        f"Theme={'breeze-dark' if escuro else 'breeze'}",
        "",
        "[plasmarc][Theme]",
        "name=default",
        "",
        "[Wallpaper]",
        "Image=GROS",
        "",
        "[kcminputrc][Mouse]",
        "# cursor claro no tema escuro e escuro no tema claro (plano 6.5)",
        f"cursorTheme={'Breeze_Light' if escuro else 'breeze_cursors'}",
        "",
        "[kwinrc][org.kde.kdecoration2]",
        "library=org.kde.breeze",
        "theme=Breeze",
        "",
        "[ksplashrc][KSplash]",
        f"Theme=org.gros.{modo}",
        "",
    ])


# Plano 6.6: Konsole, Dolphin, Firefox, VS Code, RViz, Gazebo, Claude. Os do GROS são os .desktop que os
# pacotes instalam: gros-rviz2 e gros-gazebo (gros-desktop) e org.gros.operador, o "Claude Operador" do
# Meta+C (gros-agent); o tests/test_identidade.py confere que cada um existe em packages/*/raiz.
FAVORITOS = ["org.kde.konsole.desktop", "org.kde.dolphin.desktop", "preferred://browser", "code.desktop",
             "gros-rviz2.desktop", "gros-gazebo.desktop", "org.gros.operador.desktop"]


def kicker_favoritos() -> str:
    return "\n".join([
        "# GROS — favoritos do lançador na primeira sessão (plano 6.6). Lido pelo Kickoff/Kicker uma vez por usuário.",
        "# Atalho que não existir (programa ainda não instalado) é ignorado pelo Plasma.",
        "[General]",
        # o Kicker lê esta chave com readXdgListEntry: o separador é ponto e vírgula
        "Prepend=" + ";".join(FAVORITOS) + ";",
        "IgnoreDefaults=true",
        "",
    ])


def kcm_about(tokens: dict) -> str:
    return "\n".join([
        f"# {tokens['distro']['nome']} — marca em Configurações > Sobre este sistema.",
        "[General]",
        "LogoPath=/usr/share/icons/hicolor/scalable/apps/gros.svg",
        f"Variant={tokens['distro'].get('nome_longo', '')} {tokens['distro']['versao']}",
        "",
    ])


def wallpaper_metadata(tokens: dict) -> str:
    d = tokens["distro"]
    return json.dumps({"KPlugin": {
        "Authors": [{"Name": d.get("mantenedor", "").split("<")[0].strip()}],
        "Id": "GROS",
        "License": "CC-BY-SA-4.0",
        "Name": f"{d['nome']} — {NOME_PAPEL}",
    }}, ensure_ascii=False, indent=4) + "\n"


def calamares_branding(tokens: dict) -> str:
    d, e = tokens["distro"], tokens["temas"]["escuro"]
    curta = ".".join(d["versao"].split(".")[:2])
    return "\n".join([
        "# GERADO por theme/gerar.py a partir do distro.conf — NÃO EDITE À MÃO.",
        "---",
        "componentName: gros",
        "welcomeStyleCalamares: false",
        "welcomeExpandingLogo: false",
        "windowExpanding:    normal",
        "windowSize: 1024px,720px",
        "windowPlacement: center",
        "strings:",
        f"    productName:         {d['nome']}",
        f"    shortProductName:    {d['nome']}",
        f'    version:             "{d["versao"]}"',
        f'    shortVersion:        "{curta}"',
        f"    versionedName:       {d['nome']} {d['versao']}",
        f"    shortVersionedName:  {d['nome']} {curta}",
        "    # o GRUB assinado da Canonical procura a configuração em EFI/ubuntu (ver iso/calamares)",
        f"    bootloaderEntryName: {d['nome']}",
        "    productUrl:          https://github.com/",
        "    supportUrl:          https://github.com/",
        "images:",
        '    productLogo:         "logo.png"',
        '    productIcon:         "icon.png"',
        '    productWelcome:      "welcome.png"',
        'slideshow:               "show.qml"',
        "slideshowAPI:            1",
        "style:",
        f'   SidebarBackground:    "{e["secundaria"]}"',
        f'   SidebarText:          "{e["texto"]}"',
        f'   SidebarTextCurrent:   "{e["primaria"]}"',
        f'   SidebarBackgroundCurrent: "{e["fundo"]}"',
        "",
    ])


# Cores que o módulo de partições do Calamares 3.3.14 pinta fixas no código (PartitionLabelsView::drawLabel):
# o nome da partição em Qt::black e, embaixo, tamanho e sistema de arquivos em Qt::gray. Tema nenhum muda isso;
# o que dá para mudar é o fundo, que ele tira da paleta do widget.
CALAMARES_LEGENDA_NOME, CALAMARES_LEGENDA_TAMANHO = "#000000", "#A0A0A4"


def calamares_qss(tokens: dict) -> str:
    """Folha de estilo do instalador (o Calamares aplica o stylesheet.qss da marca à janela inteira)."""
    c, e = tokens["temas"]["claro"], tokens["temas"]["escuro"]
    return "\n".join([
        "/* GERADO por theme/gerar.py a partir do distro.conf — NÃO EDITE À MÃO. */",
        "",
        "/* Legenda do gráfico de partições (Partições e Resumo). O Calamares escreve o nome em preto e o tamanho em",
        "   cinza, fixos no código; no fundo escuro do tema o nome some. A legenda ganha o fundo do tema claro. */",
        f"#partitionLabel {{ background-color: {c['fundo']}; font-weight: 600; }}",
        "",
        "/* \"EFI\"/\"BIOS\" e \"GPT\"/\"MBR\" ao lado do disco: cinza-escuro fixo no código (paleta própria do rótulo). */",
        f"#bootInfoLabel, #deviceInfoLabel {{ color: {e['texto_secundario']}; }}",
        "",
    ])


# ---------------------------------------------------------------- gerador

ICONES_PX = (16, 22, 24, 32, 48, 64, 128, 256)


class Saida:
    def __init__(self, base: Path):
        self.base = base
        self.escritos: list[Path] = []
        self.svgs: list[tuple[Path, Path, int, int | None]] = []   # (svg, png, w, h) para rasterizar

    def escrever(self, rel: str, texto: str, modo: int | None = None) -> Path:
        p = self.base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists() or p.read_text(encoding="utf-8") != texto:   # mantém a data: evita re-rasterizar à toa
            p.write_text(texto, encoding="utf-8", newline="\n")
        if modo is not None:
            p.chmod(modo)
        self.escritos.append(p)
        return p

    def png(self, svg_rel: str, png_rel: str, w: int, h: int | None = None):
        self.svgs.append((self.base / svg_rel, self.base / png_rel, w, h))


# subárvores da saída que são só da identidade visual: o que sobrar nelas de uma geração antiga é apagado
DONOS = ("raiz", "calamares", "galeria")


def podar(saida: Path, manter: set[Path]) -> list[Path]:
    """Apaga de raiz/, calamares/ e galeria/ o que esta geração não produz nem espera (asset renomeado,
    arquivo esquecido). O 'montar' já copia só a lista identidade-pacote.txt; isto deixa theme/saida
    igual ao que a geração produz, para ninguém olhar (ou copiar) um asset que não existe mais."""
    manter_abs = {os.path.abspath(p) for p in manter}
    apagados = []
    for dono in DONOS:
        base = saida / dono
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*"), reverse=True):      # filhos antes dos pais: pasta vazia sai junto
            if p.is_symlink() or p.is_file():
                if os.path.abspath(p) not in manter_abs:
                    p.unlink()
                    apagados.append(p)
            elif p.is_dir() and not any(p.iterdir()):
                p.rmdir()
    return apagados


def gerar(tokens: dict, saida: Path, *, raster: bool = True) -> tuple[list[Path], list[str]]:
    """Gera tudo. Devolve (arquivos escritos, avisos)."""
    s = Saida(saida)
    avisos: list[str] = []
    nome = tokens["distro"]["nome"]
    R = "raiz/usr/share"
    fontes = tokens["fontes"]

    marca = arte_marca(tokens)
    for peca in ("logo", "simbolo", "mono", "nome-escuro", "nome-claro"):
        s.escrever(f"{R}/gros/marca/{peca}.svg", marca[peca])

    # ícone do lançador (com placa: vai no painel claro e no escuro) e o de uma cor, que o Plasma pinta com a do tema
    ic = f"{R}/icons/hicolor"
    s.escrever(f"{ic}/scalable/apps/gros.svg", marca["logo"])
    s.escrever(f"{ic}/symbolic/apps/gros-symbolic.svg", marca["mono"])
    for px in ICONES_PX:
        fonte = f"{ic}/scalable/apps/gros.svg"
        if f"logo-{px}" in marca:                        # 16, 22 e 24 px: desenho próprio
            fonte = f"{ic}/fonte/gros-{px}.svg"
            s.escrever(fonte, marca[f"logo-{px}"])
            s.escrever(f"{ic}/{px}x{px}/apps/gros-symbolic.svg", marca[f"mono-{px}"])
        s.png(fonte, f"{ic}/{px}x{px}/apps/gros.png", px, px)
    s.png(f"{ic}/scalable/apps/gros.svg", f"{R}/pixmaps/gros.png", 128, 128)

    # papel de parede: um desenho por proporção, claro (images) e escuro (images_dark)
    wp = f"{R}/wallpapers/GROS"
    s.escrever(f"{wp}/metadata.json", wallpaper_metadata(tokens))
    for modo, pasta in (("claro", "images"), ("escuro", "images_dark")):
        for larg in dict.fromkeys(largura_papel(w, h) for w, h in PAPEIS):
            s.escrever(f"{wp}/contents/fonte/{modo}-{larg}.svg", arte_papel(tokens, modo, larg))
        for w, h in PAPEIS:
            s.png(f"{wp}/contents/fonte/{modo}-{largura_papel(w, h)}.svg", f"{wp}/contents/{pasta}/{w}x{h}.png", w, h)
    papel_169 = f"{wp}/contents/fonte/escuro-{largura_papel(16, 9)}.svg"
    s.png(papel_169, f"{wp}/contents/screenshot.png", 400, 225)

    # Plymouth (sempre escuro)
    e = tokens["temas"]["escuro"]
    ply = f"{R}/plymouth/themes/gros"
    s.escrever(f"{ply}/gros.plymouth", plymouth_tema(tokens))
    s.escrever(f"{ply}/fonte/watermark.svg", marca["nome-escuro"])
    s.png(f"{ply}/fonte/watermark.svg", f"{ply}/watermark.png", _largura(marca["nome-escuro"], 72), 72)
    s.escrever(f"{ply}/fonte/entry.svg", svg_retangulo(280, 40, e["cartao"], 8, e["borda"]))
    s.png(f"{ply}/fonte/entry.svg", f"{ply}/entry.png", 280, 40)
    s.escrever(f"{ply}/fonte/bullet.svg", f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" fill="{e["texto"]}"/></svg>\n')
    s.png(f"{ply}/fonte/bullet.svg", f"{ply}/bullet.png", 10, 10)
    s.escrever(f"{ply}/fonte/lock.svg", svg_cadeado(e["primaria"]))
    s.png(f"{ply}/fonte/lock.svg", f"{ply}/lock.png", 24, 24)
    s.escrever(f"{ply}/fonte/capslock.svg", svg_capslock(e["destaque"]))
    s.png(f"{ply}/fonte/capslock.svg", f"{ply}/capslock.png", 24, 24)
    # as fontes do tema de boot vão para o initramfs (o gancho do Plymouth só leva a Ubuntu)
    s.escrever("raiz/usr/share/initramfs-tools/hooks/gros-theme", initramfs_gancho(tokens), 0o755)

    # GRUB (sempre escuro). PNG: o GRUB assinado do Ubuntu, o que roda com Secure Boot, tem os leitores
    # png e jpeg embutidos (ADR 0008; o teste confere no binário); as peças de 9 partes têm canto transparente.
    gb = f"{R}/grub/themes/gros"
    nomes_fontes = {"item": f"{fontes['interface']} Regular 20", "item_escolhido": f"{fontes['interface']} Bold 20",
                    "rodape": f"{fontes['interface']} Regular 16", "terminal": f"{fontes['codigo']} Regular 16"}
    s.escrever(f"{gb}/theme.txt", grub_tema(tokens, nomes_fontes))
    s.escrever(f"{gb}/fonte/fundo.svg", svg_grub_fundo(tokens, marca["nome-escuro"]))
    s.png(f"{gb}/fonte/fundo.svg", f"{gb}/fundo.png", 1920, 1080)
    pecas = {}
    pecas.update(svgs_nove_partes("escolha", e["primaria"], MENU_ITEM_RAIO))
    pecas.update(svgs_nove_partes("menu", e["cartao"], int(tokens["forma"]["raio_janela_px"]), e["borda"]))
    pecas.update(svgs_nove_partes("terminal_box", e["fundo"], 4, e["borda"]))
    pecas.update(svgs_nove_partes("barra", e["borda"], 3))
    for k, svg in pecas.items():
        s.escrever(f"{gb}/fonte/{k}.svg", svg)
        w, h = (int(x) for x in re.search(r'width="(\d+)" height="(\d+)"', svg).groups())
        s.png(f"{gb}/fonte/{k}.svg", f"{gb}/{k}.png", w, h)

    # SDDM
    sd = f"{R}/sddm/themes/gros"
    ctx = contexto(tokens)
    s.escrever(f"{sd}/Main.qml", preencher((MODELOS / "sddm" / "Main.qml").read_text(encoding="utf-8"), ctx))
    s.escrever(f"{sd}/metadata.desktop", sddm_metadata(tokens))
    s.escrever(f"{sd}/theme.conf", sddm_theme_conf(tokens))
    s.escrever(f"{sd}/marca-escuro.svg", marca["nome-escuro"])
    s.escrever(f"{sd}/marca-claro.svg", marca["nome-claro"])
    s.png(papel_169, f"{sd}/previa.png", 640, 360)

    # temas globais (look-and-feel) + splash
    for modo in ("escuro", "claro"):
        lnf = f"{R}/plasma/look-and-feel/org.gros.{modo}"
        s.escrever(f"{lnf}/metadata.json", lnf_metadata(tokens, modo))
        s.escrever(f"{lnf}/contents/defaults", lnf_defaults(modo))
        s.escrever(f"{lnf}/contents/layouts/org.kde.plasma.desktop-layout.js",
                   preencher((MODELOS / "lnf" / "layout.js").read_text(encoding="utf-8"), contexto(tokens, modo)))
        s.escrever(f"{lnf}/contents/splash/Splash.qml",
                   preencher((MODELOS / "lnf" / "Splash.qml").read_text(encoding="utf-8"), contexto(tokens, modo)))
        s.escrever(f"{lnf}/contents/splash/images/marca.svg", marca["simbolo" if modo == "escuro" else "logo"])
        s.escrever(f"{lnf}/contents/fonte/previa.svg", svg_previa_desktop(tokens, modo))
        s.png(f"{lnf}/contents/fonte/previa.svg", f"{lnf}/contents/previews/preview.png", 600, 338)
        s.png(f"{lnf}/contents/fonte/previa.svg", f"{lnf}/contents/previews/fullscreenpreview.png", 1920, 1080)

    # /etc
    s.escrever("raiz/etc/sddm.conf.d/20-gros-tema.conf", sddm_conf(tokens))
    s.escrever("raiz/etc/default/grub.d/60-gros-tema.cfg", grub_default(nome))
    s.escrever("raiz/etc/xdg/kicker-extra-favoritesrc", kicker_favoritos())
    s.escrever("raiz/etc/xdg/kcm-about-distrorc", kcm_about(tokens))

    # Calamares (vai para a ISO pelo gancho iso/ganchos/vivo-50-identidade.sh)
    cb = "calamares/branding/gros"
    s.escrever(f"{cb}/branding.desc", calamares_branding(tokens))
    s.escrever(f"{cb}/show.qml", preencher((MODELOS / "calamares" / "show.qml").read_text(encoding="utf-8"), contexto(tokens, "escuro")))
    s.escrever(f"{cb}/stylesheet.qss", calamares_qss(tokens))
    # o instalador é sempre escuro (símbolo sem placa); o ícone da janela também aparece no painel claro, então leva placa
    for peca, svg in (("logo", marca["simbolo"]), ("icon", marca["logo"]), ("welcome", marca["nome-escuro"])):
        s.escrever(f"{cb}/fonte/{peca}.svg", svg)
    s.png(f"{cb}/fonte/logo.svg", f"{cb}/logo.png", 160, 160)
    s.png(f"{cb}/fonte/icon.svg", f"{cb}/icon.png", 256, 256)
    s.png(f"{cb}/fonte/welcome.svg", f"{cb}/welcome.png", _largura(marca["nome-escuro"], 150), 150)

    # folha da galeria (só SVG; theme/galeria.py rasteriza e junta com as capturas)
    s.escrever("galeria/logo.svg", svg_folha_logo(tokens, marca))

    # manifesto do que precisa existir depois da rasterização (o gancho 'montar' do gros-theme confere)
    esperados = sorted(str(png.relative_to(saida)).replace(os.sep, "/") for _, png, _, _ in s.svgs)
    esperados += [f"{gb}/{p}.pf2" for p in nomes_fontes]
    s.escrever("identidade-esperados.txt", "\n".join(esperados) + "\n")
    # e o que vai no pacote: tudo de raiz/ que esta geração produz, menos as fontes SVG (pastas fonte/).
    # O 'montar' copia só isto: sobra de geração antiga nunca entra no .deb.
    rel = lambda p: str(p.relative_to(saida)).replace(os.sep, "/")  # noqa: E731
    pacote = {rel(p) for p in s.escritos} | {rel(png) for _, png, _, _ in s.svgs} | set(esperados)
    s.escrever("identidade-pacote.txt",
               "\n".join(sorted(r for r in pacote if r.startswith("raiz/") and "/fonte/" not in r)) + "\n")

    # rasterização
    if raster:
        if rasterizador():
            if not fonte_arquivo(fontes["interface"], "Regular"):
                avisos.append(f"fonte {fontes['interface']} não encontrada pelo fontconfig: o texto das prévias sai com fonte substituta")
            # ferramenta ou fonte diferente da última vez: refaz tudo (o horário dos arquivos não percebe isso)
            carimbo = saida / ".identidade-ferramentas"
            assinatura = assinatura_ferramentas(tokens)
            refazer = not carimbo.exists() or carimbo.read_text(encoding="utf-8") != assinatura
            for svg, png, w, h in s.svgs:
                if refazer or not png.exists() or png.stat().st_mtime < svg.stat().st_mtime:
                    rasterizar(svg, png, w, h)
                s.escritos.append(png)
            av_fontes = grub_fontes(tokens, saida / gb, nomes_fontes, refazer=refazer)
            avisos += av_fontes
            if not av_fontes:
                carimbo.write_text(assinatura, encoding="utf-8", newline="\n")
        else:
            avisos.append("rsvg-convert ausente (pacote librsvg2-bin): PNGs da identidade NÃO gerados — "
                          "o gros-theme não monta sem eles")
    # o que sobrou de geração antiga sai (os PNGs esperados ficam, mesmo numa geração sem rasterizar)
    podar(saida, set(s.escritos) | {png for _, png, _, _ in s.svgs} | {saida / gb / f"{p}.pf2" for p in nomes_fontes})
    return s.escritos, avisos


def svg_grub_fundo(tokens: dict, nome: str) -> str:
    """Fundo do GRUB: a cor de fundo, lisa, com o nome no alto, centralizado (a 14% do topo). O nome vai no fundo para
    crescer e encolher junto com ele em qualquer resolução. Sem o papel de parede: em 800x600 o menu taparia o olho."""
    w, h, alto = 1920, 1080, 72
    larg = _largura(nome, alto)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">\n'
            f'<rect width="{w}" height="{h}" fill="{tokens["temas"]["escuro"]["fundo"]}"/>\n'
            f'{dentro(nome, (w - larg) / 2, 0.14 * h, larg, alto)}\n</svg>\n')


def grub_fontes(tokens: dict, destino: Path, nomes: dict[str, str], *, refazer: bool = False) -> list[str]:
    """Converte as fontes do distro.conf para .pf2 com grub-mkfont (só o alfabeto que o menu usa)."""
    if not shutil.which("grub-mkfont"):
        return ["grub-mkfont ausente (pacote grub-common): fontes do tema do GRUB NÃO geradas"]
    avisos = []
    faixa = "0x20-0x7E,0xA0-0x17F,0x2010-0x2027,0x2190-0x2193"
    pedidos = {"item": (tokens["fontes"]["interface"], "Regular", 20), "item_escolhido": (tokens["fontes"]["interface"], "Bold", 20),
               "rodape": (tokens["fontes"]["interface"], "Regular", 16), "terminal": (tokens["fontes"]["codigo"], "Regular", 16)}
    for papel, (familia, estilo, tam) in pedidos.items():
        arq = fonte_arquivo(familia, estilo)
        saida = destino / f"{papel}.pf2"
        if not arq:
            avisos.append(f"fonte {familia} {estilo} não encontrada: {saida.name} não gerado")
            continue
        esperado = nomes[papel]
        if not refazer and saida.exists() and esperado.encode() in saida.read_bytes()[:200]:
            continue
        # -n dá o nome da família; o GRUB monta "<família> <estilo> <tamanho>" — tem de bater com o theme.txt
        saida.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["grub-mkfont", "-s", str(tam), "-r", faixa, "-n", familia, "-o", str(saida), arq],
                       check=True, capture_output=True)
        if esperado.encode() not in saida.read_bytes()[:200]:
            avisos.append(f"{saida.name}: nome interno não é '{esperado}' (o GRUB não vai achar a fonte)")
    return avisos


# ---------------------------------------------------------------- prévias e folhas da galeria

def svg_previa_desktop(tokens: dict, modo: str) -> str:
    """ESQUEMA do layout (não é captura): papel de parede + painel flutuante de 40 px com os elementos do plano 6.6."""
    t = tokens["temas"][modo]
    W, H = 1920, 1080
    pw, ph = 1840, 40
    px, py = (W - pw) // 2, H - ph - 8
    el = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
          dentro(arte_papel(tokens, modo), 0, 0, W, H),
          f'<rect x="{px}" y="{py}" width="{pw}" height="{ph}" rx="{tokens["forma"]["raio_janela_px"]}" fill="{t["cartao"]}" stroke="{t["borda"]}" stroke-width="1"/>',
          dentro(arte_marca(tokens)["logo"], px + 8, py + 6, 28, 28)]
    for i in range(5):                                       # ícones de tarefas (só ícones)
        x = px + 64 + i * 44
        el.append(f'<rect x="{x}" y="{py + 8}" width="24" height="24" rx="6" fill="{t["secundaria"]}"/>')
        if i == 1:
            el.append(f'<rect x="{x + 4}" y="{py + 35}" width="16" height="3" rx="1.5" fill="{t["primaria"] if modo == "escuro" else t["link"]}"/>')
    for i in range(4):                                       # bandeja
        el.append(f'<circle cx="{px + pw - 190 + i * 30}" cy="{py + 20}" r="8" fill="{t["texto_secundario"]}"/>')
    el.append(f'<text x="{px + pw - 16}" y="{py + 26}" text-anchor="end" font-family="{tokens["fontes"]["interface"]}" '
              f'font-size="16" fill="{t["texto"]}">10:42</text>')
    el.append("</svg>\n")
    return "\n".join(el)


def svg_folha_logo(tokens: dict, marca: dict[str, str]) -> str:
    """A marca inteira no fundo escuro e no claro: o nome, o logo de 256 a 16 px, e a versão de uma cor nos mesmos tamanhos."""
    fonte = tokens["fontes"]["interface"]
    W, H = 1500, 720
    el = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">']
    for j, modo in enumerate(("escuro", "claro")):
        t, x0 = tokens["temas"][modo], j * W // 2

        def rotulo(x, y, texto):
            el.append(f'<text x="{x}" y="{y}" font-family="{fonte}" font-size="15" fill="{t["texto_secundario"]}">{texto}</text>')  # noqa: B023

        el.append(f'<rect x="{x0}" width="{W // 2}" height="{H}" fill="{t["fundo"]}"/>')
        el.append(dentro(marca[f"nome-{modo}"], x0 + 30, 30, 288, 96))
        rotulo(x0 + 350, 84, f"nome para fundo {modo}")
        for y, peca, titulo in ((160, "logo", "logo com placa (ícone do lançador)"), (380, "mono", "uma cor só, a do tema (gros-symbolic)")):
            rotulo(x0 + 30, y + 14, titulo)
            x = x0 + 30
            for px in (128, 96, 64, 48, 32, 24, 22, 16):
                svg = marca.get(f"{peca}-{px}", marca[peca]).replace("currentColor", t["texto"])
                el.append(dentro(re.sub(r"<style.*?</style>", "", svg, flags=re.S), x, y + 34, px, px))
                rotulo(x, y + 34 + px + 20, px)
                x += px + 26
        if modo == "escuro":
            rotulo(x0 + 30, 652, "símbolo sem placa: só em fundo escuro")
            el.append(dentro(marca["simbolo"], x0 + 330, 600, 96, 96))
    el.append("</svg>\n")
    return "\n".join(el)
