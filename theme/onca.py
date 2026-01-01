"""A logo do GROS (ADR 0053): o rosto de onça da imagem que o Gustavo escolheu (gros-logo-A-v4), em curvas. Só com a biblioteca padrão.

    desenhos(ambar, placa, osso, tinta) -> {"logo": svg, "simbolo": ..., "logo-16": ...}

Quem chama é theme/identidade.py (arte_marca); nenhuma cor é escrita aqui, todas chegam por parâmetro. O rosto é um caminho só com
furos (regra par-ímpar): olhos, manchas, nariz e boca são vazios, e por isso a versão de uma cor é o mesmo desenho.

GRANDE saiu da imagem pelo theme/tracar.py: não se mexe à mão. Para refazer, ou para trocar de imagem, rode
    python3 theme/tracar.py IMAGEM.png                                          e cole a saída no lugar de MEIO ... SOLTAS
    python3 theme/tracar.py IMAGEM.png --mascara tests/dados/logo-mascara.png   com que o teste compara o desenho
MIUDO22 e MIUDO16 são desenhados à mão na grade do pixel: o mesmo rosto reduzido a orelhas, olhos com a linha que desce até o
focinho, nariz e mandíbula solta. As manchas não cabem nesse tamanho. Em imagem nova, eles são refeitos olhando para ela.
"""
import functools
import math
import re

# ---------- lápis: um traçado é uma lista de (comando, números) em coordenadas absolutas ----------


def num(v):
    s = f"{v:.3f}".rstrip("0").rstrip("."); return "0" if s in ("-0", "") else s


def texto(segs):
    """arco perto da meia-volta (ou maior) sai em duas metades: num arco de 180 graus, a terceira casa do raio já deixa o círculo oval"""
    out = ""; p = None
    for c, n in segs:
        if c == "A":
            r, q = n[0], n[5:]; d = math.dist(p, q)
            if n[3] or d > 1.9 * r:
                h = math.sqrt(max(0, r * r - d * d / 4)) * (1 if n[3] else -1); k = (r + h) / d * (1 if n[4] else -1)
                m = ((p[0] + q[0]) / 2 + (q[1] - p[1]) * k, (p[1] + q[1]) / 2 - (q[0] - p[0]) * k)
                out += "A" + " ".join(map(num, (r, r, 0, 0, n[4], *m))); n = [r, r, 0, 0, n[4], *q]
        out += c + " ".join(map(num, n)); p = n[-2:]
    return out


def ler(d):
    """texto de caminho SVG (só M, L, C e Z, em maiúscula) -> traçado"""
    return [(c, [float(v) for v in n.split()]) for c, n in re.findall(r"([MLCZ])([^MLCZ]*)", d)]


def mover(segs, dx=0.0, dy=0.0, k=1.0):
    """escala k a partir da origem e depois desloca"""
    return [(c, [n[0] * k, n[1] * k, *n[2:5], n[5] * k + dx, n[6] * k + dy] if c == "A" else [v * k + (dy if i % 2 else dx) for i, v in enumerate(n)]) for c, n in segs]


def espelho(segs, eixo):
    return [(c, [*n[:4], 1 - n[4], 2 * eixo - n[5], n[6]] if c == "A" else [v if i % 2 else 2 * eixo - v for i, v in enumerate(n)]) for c, n in segs]


def par(segs, eixo): return segs + espelho(segs, eixo)


def inteiro(segs, eixo):
    """linha aberta que sai do eixo e volta a ele -> contorno fechado e simétrico"""
    e = espelho(segs, eixo); fim = [n[-2:] for _, n in e]; volta = []
    for i in range(len(e) - 1, 0, -1):
        c, n = e[i]; volta.append((c, [*n[2:4], *n[:2], *fim[i - 1]] if c == "C" else [*n[:4], 1 - n[4], *fim[i - 1]] if c == "A" else fim[i - 1]))
    return segs + volta + [("Z", [])]


def rumo(p, q, d):
    """ponto a d de p, na direção de q"""
    m = math.dist(p[:2], q[:2]); return p[0] + (q[0] - p[0]) / m * d, p[1] + (q[1] - p[1]) / m * d


def canto(p, antes, depois):
    """vértice (x, y[, r]): r = raio do arco; r = (a, b) = canto em curva, que sai a antes e chega b depois"""
    r = p[2] if len(p) > 2 else 0
    if isinstance(r, tuple):
        a, b = r; ka, kb = (.6, .78) if abs(antes[1] - p[1]) < 1e-6 else (.78, .6)      # puxadores: .6 deitado, .78 em pé
        return [("L", [*rumo(p, antes, a)]), ("C", [*rumo(p, antes, a - a * ka), *rumo(p, depois, b - b * kb), *rumo(p, depois, b)])]
    if not r: return [("L", [*p[:2]])]
    u, v = rumo(p, antes, 1), rumo(p, depois, 1); ux, uy, vx, vy = u[0] - p[0], u[1] - p[1], v[0] - p[0], v[1] - p[1]
    d = r / math.tan(math.acos(max(-1, min(1, ux * vx + uy * vy))) / 2)
    return [("L", [*rumo(p, antes, d)]), ("A", [r, r, 0, 0, 1 if ux * vy < uy * vx else 0, *rumo(p, depois, d)])]


def poligono(pts):
    segs = [s for i, p in enumerate(pts) for s in canto(p, pts[i - 1], pts[(i + 1) % len(pts)])]
    return [("M", segs[0][1])] + segs[1:] + [("Z", [])]


def gota(x0, y0, r0, x1, y1, r1):
    """dois círculos (r0 >= r1) e as retas tangentes por fora"""
    t = math.atan2(y1 - y0, x1 - x0); b = math.acos((r0 - r1) / math.hypot(x1 - x0, y1 - y0))
    P = lambda x, y, r, a: [x + r * math.cos(a), y + r * math.sin(a)]
    return [("M", P(x0, y0, r0, t + b)), ("A", [r0, r0, 0, 1, 1, *P(x0, y0, r0, t - b)]), ("L", P(x1, y1, r1, t - b)),
            ("A", [r1, r1, 0, 0, 1, *P(x1, y1, r1, t + b)]), ("Z", [])]


# ---------- o rosto ----------
# EIXO: metade esquerda do que atravessa o meio, de cima para baixo. PARES: peças da esquerda que se repetem do outro lado.
# SOLTAS: as rosetas do alto, que na imagem não são iguais. Unidade: o pixel da imagem, com o meio do rosto em x = MEIO.
MEIO, ALTO = 1267, 2535
EIXO = (
    "M1267 1C1048 1 806 64 627 195C525 67 360 -38 191 14C140 30 98 57 63 99C16 156 -4 233 2 306C9 399 52 470 121 531C105 588 100 660 148 705"
    "C179 631 200 578 241 507C41 368 130 138 301 155C331 158 358 168 383 185C428 216 461 267 486 314C291 512 175 771 151 1047"
    "C145 1117 146 1188 145 1259C144 1406 148 1551 230 1680C301 1791 379 1842 487 1912C523 1934 563 1960 595 1989C580 1927 584 1898 583 1838"
    "C582 1778 574 1717 555 1659C496 1482 365 1507 312 1319C306 1297 301 1273 298 1251C292 1208 289 1061 306 1026C315 1007 334 996 355 1004"
    "C371 1010 379 1025 381 1041C382 1049 378 1084 378 1095C374 1161 376 1232 394 1296C441 1459 575 1414 645 1665C666 1628 687 1596 712 1562"
    "C760 1493 888 1334 889 1252C890 1227 876 1203 854 1192C811 1169 706 1215 612 1120C582 1089 562 1054 550 1012C549 1009 545 992 544 991"
    "C537 980 488 961 472 928C666 841 931 880 970 1129C1019 1445 695 1585 668 1848C651 2003 743 2211 921 2213C987 2214 1061 2180 1119 2150"
    "C1181 2119 1230 2097 1225 2020C1224 2001 1222 1982 1211 1967C1197 1947 1177 1941 1165 1925C1148 1905 1154 1887 1130 1868"
    "C1096 1840 1036 1838 991 1792C964 1763 934 1705 941 1665C943 1654 946 1645 957 1642C964 1640 969 1641 974 1645C985 1654 986 1697 1028 1725"
    "C1096 1666 1178 1734 1267 1734",
    "M1267 2207C1119 2207 1027 2316 884 2291C899 2477 1111 2535 1267 2535",
)
PARES = (
    "M906 892C839 857 787 781 811 704C820 676 838 652 858 631C871 616 893 594 914 598C933 601 947 629 951 646C969 711 860 724 906 892",
    "M390 748C390 705 420 642 449 612C465 595 482 583 502 572C531 555 561 544 565 591C575 702 390 860 390 748",
    "M1042 564C1041 492 1219 347 1225 493C1226 515 1222 542 1209 560C1192 585 1123 613 1093 612C1066 612 1043 592 1042 564",
    "M1060 814C1060 806 1062 797 1067 789C1073 780 1086 773 1094 763C1110 746 1119 720 1139 707C1162 692 1229 689 1230 729"
    "C1232 784 1168 776 1162 779C1154 783 1149 793 1147 802C1145 814 1147 837 1162 839C1165 840 1219 812 1212 858C1209 877 1194 893 1179 905"
    "C1167 914 1143 927 1128 922C1122 920 1121 918 1117 914C1112 909 1101 887 1095 880C1087 867 1075 858 1069 845C1064 836 1060 825 1060 814",
    "M873 1052C856 1029 836 1010 812 994C810 1063 717 1062 714 999C714 985 718 973 728 962C697 957 673 955 641 957C599 1109 806 1184 873 1052",
)
SOLTAS = (
    "M803 371C803 347 820 320 827 297C836 271 834 238 850 217C869 190 909 184 938 175C1020 152 1048 108 1121 199C1137 219 1153 236 1150 264"
    "C1145 312 1081 360 1054 322C1035 295 1062 259 1037 243C1016 230 968 250 947 259C936 264 925 269 916 278C901 293 886 333 911 348"
    "C940 365 1007 321 1030 371C1035 383 1033 393 1028 404C1022 415 1006 427 996 434C940 471 914 445 868 423C841 410 804 409 803 371",
    "M1501 386C1501 375 1506 366 1513 359C1549 326 1599 368 1626 346C1651 325 1614 297 1649 262C1656 255 1667 247 1677 248"
    "C1702 249 1703 285 1710 306C1716 326 1731 350 1731 370C1730 409 1694 410 1667 423C1655 428 1643 437 1632 442C1592 460 1557 451 1524 423"
    "C1513 414 1501 402 1501 386",
    "M1383 257C1383 235 1396 220 1409 204C1425 183 1444 160 1469 150C1514 132 1581 161 1597 210C1599 215 1603 229 1602 234"
    "C1596 272 1534 231 1505 240C1467 251 1500 292 1480 321C1453 361 1383 309 1383 257",
)
GRANDE = dict(meio=MEIO, alto=ALTO, eixo=EIXO, pares=PARES, soltas=SOLTAS)
# a borda cai no limite do pixel, e o vão entre as peças é de 1 px
MIUDO22 = dict(
    meio=11, alto=22,
    eixo=("M11 1C9.2 1 7.4 1.5 6 2.4C5.4 1.5 4.6 1 3.5 1C2 1 1 2.1 1 3.5C1 4.6 1.5 5.4 2.1 5.9L1.9 7.2L3 5"          # crânio e orelha
          "C2.3 4.5 2 4 2 3.5C2 2.6 2.6 2 3.5 2C4.2 2 4.7 2.5 5 3.3C3 5.3 2 8 2 10.5L2 12.3C2 14.3 3.2 15.5 5 16.7"    # face
          "L5 15C5.4 13.8 7 12.2 7 11.4C7 11 6.6 11 6 11C5 11 4.4 10.2 4.2 9L3.2 8C5 7.3 8.4 7.6 8.4 10.2"              # olho
          "C8.4 12 6.1 14 6.1 16C6.1 17.2 7 18 8.2 18C9.3 18 10.3 17.6 10.3 16.8L10.3 16.3"                            # focinho
          "C10.3 15.9 9.8 15.9 9.3 15.6C8.6 15.2 8 14.8 8 14L11 14",                                                    # nariz
          "M11 18.6C9.8 18.6 9 19 7.8 19C7.9 20.3 9.2 21 11 21"),                                                       # mandíbula
    pares=("M5 9L7 9C7 9.7 6.6 10 6.1 10C5.6 10 5 9.7 5 9Z",), soltas=())                                               # íris
MIUDO16 = dict(
    meio=8, alto=16,
    eixo=("M8 1C6.8 1 5.7 1.3 4.8 1.8C4.4 1.3 3.8 1 3 1C1.8 1 1 1.8 1 3C1 3.9 1.4 4.6 2 5L2 5.6L2.6 4.3"
          "C2.2 4 2 3.6 2 3.1C2 2.4 2.4 2 3 2C3.6 2 4 2.4 4.1 3C2.8 4 2 5.8 2 7.5L2 9C2 10.4 2.8 11.2 4 12"
          "L4 11C4.2 10 5 9.6 5 9C4 9 3.4 8.2 3.3 7L2.7 6C4 5.7 6.1 5.9 6.1 7.8"
          "C6.1 9 5 10 5 11.4C5 12.4 5.6 13 6.3 13C6.9 13 7.3 12.7 7.3 12L7.3 11.6"
          "C7.3 11.2 6 11.2 6 10L8 10",
          "M8 14L5.6 14C5.8 14.7 6.6 15 8 15"),
    pares=("M4 7L5.1 7L5.1 8L4.3 8Z",), soltas=())


def rosto(p, k=1.0, x=None, y=None):
    """as peças, na escala k, com o centro do rosto em (x, y); sem x e y, na grade do próprio desenho"""
    m = p["meio"]; pecas = [inteiro(ler(d), m) for d in p["eixo"]] + [par(ler(d), m) for d in p["pares"]] + [ler(d) for d in p["soltas"]]
    return pecas if x is None else [mover(s, x - m * k, y - p["alto"] / 2 * k, k) for s in pecas]


# ---------- a palavra: letras de 24 de altura, com o alto em curva, o pé em faceta de 45 graus e uma fenda só ----------
def palavra(H=24.0, v=3.4, t=5.8, W=20.0):
    """v = fenda; t = barra; W = largura do G e do O. Devolve (segmentos com o canto em 0, 0, largura)"""
    h = v / 2 - .001; m = (W - v) / 2; y1, y2, z1, z2 = t, t + v, H - t - v, H - t; s = 1.2
    pe = lambda w: [(w, H - 5, 3.5), (w - 5, H, 1.9)]                    # a faceta
    G = poligono([(0, 0, (W / 2, 10)), (W, 0, (W / 2 - .5, y1 - s)), (W, y1, s), (m, y1, v * .8), (m, z2, h), (m + v, z2, h), (m + v, y2, .8), (W, y2, s)] + pe(W) + [(5, H, 1.9), (0, H - 5, 3.5)])
    w = 19.6; n = (w - v) / 2
    R = poligono([(0, 0, s), (w, 0, (w / 2 - .3, 8.2)), (w, 10.8, 2.6), (w - 3.6, 14.4, s), (w, 18, 2.6), (w, H, s), (n + v, H, s), (n + v, z1, h), (n, z1, h), (n, H, s), (0, H, s)])
    R += gota(n + v / 2, t + v / 2, v / 2, n + v / 2 + v, t + v / 2, v / 2)
    O = poligono([(0, 0, (W / 2, 10)), (W, 0, (W / 2, 10))] + pe(W) + [(5, H, 1.9), (0, H - 5, 3.5)]) + gota(W / 2, y1 + v / 2, v / 2, W / 2, z2 - v / 2, v / 2)
    w = 19.0
    S = poligono([(0, 0, (w / 2, 7.2)), (w, 0, (w / 2 - .5, y1 - s)), (w, y1, s), (m, y1, h), (m, y2, h), (w, y2, (w / 2 - 1, 6))] + pe(w)
                 + [(3, H, 1.52), (0, H - 3, 1.52), (0, z2, s), (w - m, z2, h), (w - m, z1, h), (4, z1, 1.9), (0, z1 - 4, 2.4)])
    x = 0; out = []
    for letra, larg, folga in ((G, W, 3.4), (R, 19.6, 2.75), (O, W, 2.55), (S, 19.0, 0)): out += mover(letra, x); x += larg + folga      # folga óptica: o mesmo branco entre as letras
    return out, x


# ---------- arquivos ----------
def caminho(pecas, cor, extra=""): return f'<path {extra}fill="{cor}" fill-rule="evenodd" d="' + "\n".join(texto(p) for p in pecas) + '"/>\n'
def svg(w, h, corpo, tam=False): return '<svg xmlns="http://www.w3.org/2000/svg" ' + (f'width="{w}" height="{h}" ' if tam else "") + f'viewBox="0 0 {w} {h}">\n{corpo}</svg>\n'
def _placa(n, cor): return f'<rect width="{n}" height="{n}" rx="{num(n / 6)}" fill="{cor}"/>\n'      # canto de 8 em 48


# lado do rosto na grade de 48: dentro da placa, com 3,5 de respiro; sem placa, quase até a borda, como os ícones do KDE
NA_PLACA, SEM_PLACA = 41, 44
LARGURA_NOME = 134              # rosto e palavra, com 2 de sobra de cada lado


@functools.lru_cache(maxsize=None)
def _pecas():
    p, q = rosto(MIUDO22), rosto(MIUDO16)
    grande = [rosto(GRANDE, lado / ALTO, 24, 24) for lado in (NA_PLACA, SEM_PLACA)]
    # o de 24 é o de 22 com 1 px de margem, como no KDE
    return *grande, {16: q, 22: p, 24: [mover(s, 1, 1) for s in p]}, [mover(palavra()[0], 55, 12, 21 / 24)]


def desenhos(ambar: str, placa: str, osso: str, tinta: str) -> dict[str, str]:
    """Todos os SVGs da marca, por nome:

    logo            rosto âmbar na placa escura: vai em qualquer fundo
    simbolo         só o rosto âmbar: só em fundo escuro
    mono            uma cor, a do tema (o Plasma troca o estilo; fora dele vale a tinta)
    nome-escuro     rosto e palavra para fundo escuro; nome-claro, para fundo claro (com a placa)
    logo-N, mono-N  o desenho próprio de 16, 22 e 24 px
    """
    na_placa, livre, miudos, nome = _pecas()
    de_tema = 'class="ColorScheme-Text" '
    estilo = f'<style type="text/css" id="current-color-scheme">.ColorScheme-Text{{color:{tinta}}}</style>\n'
    out = {"logo": svg(48, 48, _placa(48, placa) + caminho(na_placa, ambar)), "simbolo": svg(48, 48, caminho(livre, ambar)),
           "mono": svg(48, 48, estilo + caminho(livre, "currentColor", de_tema)),
           # rosto e palavra no mesmo lugar nos dois nomes : trocar de tema não mexe na página
           "nome-escuro": svg(LARGURA_NOME, 48, caminho(livre, ambar) + caminho(nome, osso)),
           "nome-claro": svg(LARGURA_NOME, 48, _placa(48, placa) + caminho(na_placa, ambar) + caminho(nome, tinta))}
    for n, pecas in miudos.items():
        out[f"logo-{n}"] = svg(n, n, _placa(n, placa) + caminho(pecas, ambar), True)
        out[f"mono-{n}"] = svg(n, n, estilo + caminho(pecas, "currentColor", de_tema), True)
    return out
