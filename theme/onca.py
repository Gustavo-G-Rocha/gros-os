"""A onça-pintada, logo do GROS (ADR 0053): desenha todos os SVGs da marca por conta, só com a biblioteca padrão.

    desenhos(ambar, placa, osso, tinta) -> {"logo": svg, "simbolo": ..., "logo-16": ...}

Quem chama é theme/identidade.py (arte_marca); nenhuma cor é escrita aqui, todas chegam por parâmetro.

Grade de 48, eixo em x = 24. Só a metade esquerda está escrita; a direita é 48 - x. O rosto é uma massa âmbar com furos
(um caminho só, regra par-ímpar): olhos, nariz e manchas são vazios, e por isso a versão de uma cor é o mesmo desenho.
Regras: vão de 2 entre peças; faceta de 45 graus na mandíbula; lábio e queixo na inclinação 3-4-5; a roseta é uma mancha
repetida em quartos de volta, com um ponto no meio, e o quarto que falta olha para o focinho.
"""
import functools
import math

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
    """vértice (x, y[, r]): r = raio do arco; r = (a, b) = canto do crânio, que sai a antes e chega b depois"""
    r = p[2] if len(p) > 2 else 0
    if isinstance(r, tuple):
        a, b = r; ka, kb = (.6, .78) if abs(antes[1] - p[1]) < 1e-6 else (.78, .6)      # puxadores da curva do crânio: .6 deitado, .78 em pé
        return [("L", [*rumo(p, antes, a)]), ("C", [*rumo(p, antes, a - a * ka), *rumo(p, depois, b - b * kb), *rumo(p, depois, b)])]
    if not r: return [("L", [*p[:2]])]
    u, v = rumo(p, antes, 1), rumo(p, depois, 1); ux, uy, vx, vy = u[0] - p[0], u[1] - p[1], v[0] - p[0], v[1] - p[1]
    d = r / math.tan(math.acos(max(-1, min(1, ux * vx + uy * vy))) / 2)
    return [("L", [*rumo(p, antes, d)]), ("A", [r, r, 0, 0, 1 if ux * vy < uy * vx else 0, *rumo(p, depois, d)])]


def linha(pts):
    segs = [("M", [*pts[0][:2]])]
    for i in range(1, len(pts) - 1): segs += canto(pts[i], pts[i - 1], pts[i + 1])
    return segs + [("L", [*pts[-1][:2]])]


def poligono(pts):
    segs = [s for i, p in enumerate(pts) for s in canto(p, pts[i - 1], pts[(i + 1) % len(pts)])]
    return [("M", segs[0][1])] + segs[1:] + [("Z", [])]


def circulo(x, y, r): return [("M", [x - r, y]), ("A", [r, r, 0, 1, 1, x + r, y]), ("A", [r, r, 0, 1, 1, x - r, y]), ("Z", [])]


def gota(x0, y0, r0, x1, y1, r1):
    """dois círculos (r0 >= r1) e as retas tangentes por fora"""
    t = math.atan2(y1 - y0, x1 - x0); b = math.acos((r0 - r1) / math.hypot(x1 - x0, y1 - y0))
    P = lambda x, y, r, a: [x + r * math.cos(a), y + r * math.sin(a)]
    return [("M", P(x0, y0, r0, t + b)), ("A", [r0, r0, 0, 1, 1, *P(x0, y0, r0, t - b)]), ("L", P(x1, y1, r1, t - b)),
            ("A", [r1, r1, 0, 0, 1, *P(x1, y1, r1, t + b)]), ("Z", [])]


def mancha(p, r0, q, r1, fora, dentro):
    """gota encurvada: as duas pontas redondas e dois arcos tangentes a elas; fora e dentro = quanto cada lado sai da reta"""
    d = math.dist(p, q); ux, uy = (q[0] - p[0]) / d, (q[1] - p[1]) / d; nx, ny = uy, -ux
    def lado(s, flecha):
        def tenta(R):
            a, b = R - r0 * s, R - r1 * s; t = (a * a - b * b + d * d) / (2 * d); h2 = a * a - t * t
            if h2 < 0: return None
            h = math.sqrt(h2); c = (p[0] + ux * t - nx * h, p[1] + uy * t - ny * h)
            toca = lambda o, r: [o[i] + (o[i] - c[i]) / math.dist(o, c) * r * s for i in (0, 1)]
            return toca(p, r0), toca(q, r1), math.sqrt(R * R - (d / 2 - t) ** 2) - h - s * (r0 + r1) / 2
        lo, hi = d / 2 + r0 + r1, 100 * d
        for _ in range(100):
            R = math.sqrt(lo * hi); v = tenta(R)
            if v is None or v[2] > flecha: lo = R
            else: hi = R
        return (*tenta(hi)[:2], hi)
    a0, a1, A = lado(1, fora); b0, b1, B = lado(-1, dentro)
    return [("M", a0), ("A", [A, A, 0, 0, 1, *a1]), ("A", [r1, r1, 0, 0, 1, *b1]), ("A", [B, B, 0, 0, 0, *b0]), ("A", [r0, r0, 0, 0, 1, *a0]), ("Z", [])]


def amendoa(x0, y0, x1, y1, R0, R1, r):
    """olho: arco R0 em cima e R1 embaixo entre os dois cantos, engordado de r"""
    def centro(a, b, R):
        d = math.dist(a, b); h = math.sqrt(R * R - d * d / 4); return (a[0] + b[0]) / 2 - (b[1] - a[1]) / d * h, (a[1] + b[1]) / 2 + (b[0] - a[0]) / d * h
    p, q = (x0, y0), (x1, y1); c, e = centro(p, q, R0), centro(q, p, R1); P = lambda c, k, R: [k[i] + (k[i] - c[i]) / R * r for i in (0, 1)]; A = lambda R, k: ("A", [R, R, 0, 0, 1, *k])
    return [("M", P(c, p, R0)), A(R0 + r, P(c, q, R0)), A(r, P(e, q, R1)), A(R1 + r, P(e, p, R1)), A(r, P(c, p, R0)), ("Z", [])]


def bezier(P, t): u = 1 - t; return tuple(u ** 3 * P[0][i] + 3 * u * u * t * P[1][i] + 3 * u * t * t * P[2][i] + t ** 3 * P[3][i] for i in (0, 1))


def orelha(cranio, vao, cx, cy, r, ro):
    """disco menos o crânio afastado de vao, com as duas pontas em raio ro. A borda de dentro é uma Bézier ajustada à curva afastada"""
    def afasta(g, n=1500):
        out = []; P = cranio
        for k in range(n + 1):
            t = k / n; u = 1 - t; dx, dy = (3 * u * u * (P[1][i] - P[0][i]) + 6 * u * t * (P[2][i] - P[1][i]) + 3 * t * t * (P[3][i] - P[2][i]) for i in (0, 1))
            h = math.hypot(dx, dy); x, y = bezier(P, t); out.append((x + dy / h * -g, y - dx / h * -g, dx / h, dy / h))
        return out
    c = (cx, cy); fora, borda = afasta(vao + ro), afasta(vao)
    d = [math.dist(p[:2], c) - (r - ro) for p in fora]; i, j = (k for k in range(len(d) - 1) if d[k] * d[k + 1] < 0)
    a, b = borda[i], borda[j]; corda = math.dist(a[:2], b[:2]); alvo = [p[:2] for p in borda[i:j + 1:4]]
    def curva(m, n): return a[:2], (a[0] + a[2] * m, a[1] + a[3] * m), (b[0] - b[2] * n, b[1] - b[3] * n), b[:2]
    def erro(m, n): return max(min(math.dist(bezier(curva(m, n), t), p) for p in alvo) for t in (.2, .35, .5, .65, .8))
    m = n = corda / 3; passo = corda / 12
    while passo > corda / 2000:
        novo = min(((erro(m + i * passo, n + j * passo), m + i * passo, n + j * passo) for i in (-1, 0, 1) for j in (-1, 0, 1)))
        if (novo[1], novo[2]) == (m, n): passo /= 2
        m, n = novo[1:]
    assert erro(m, n) < r * .01, erro(m, n)
    C = curva(m, n); aro = lambda p: [k + (v - k) / math.dist(p[:2], c) * r for v, k in zip(p, c)]
    return [("M", [*C[0]]), ("C", [*C[1], *C[2], *C[3]]), ("A", [ro, ro, 0, 0, 1, *aro(fora[j])]), ("A", [r, r, 0, 1, 1, *aro(fora[i])]), ("A", [ro, ro, 0, 0, 1, *C[0]]), ("Z", [])]


# ---------- o rosto ----------
# gota = (x0, y0, r0, x1, y1, r1); olho = cantos, raio de cima, raio de baixo, canto, centro e raio da íris (disco cheio, sem pupila)
_x = (24 * .75 + 35.5 - 32) / 1.75                       # onde o lábio (3-4-5, a partir de (24, 35,5)) encontra a faceta y = x + 32
GRANDE = dict(
    n=48, vao=2,
    cranio=[(24, 6), (11.4, 6), (3, 10.4), (3, 26)],
    orelha=(7.5, 7.5, 4.5, .7),
    cara=[(3, 35, 7), (_x, _x + 32, 3.8), (24, 35.5, 1.914), (15.5, 27, 1.5), (24, 27)],     # mandíbula, bochecha, lábio (as duas bochechas ficam a 2), nariz
    queixo=(38, 45, .75, 1.1, 1.35),                      # ponta, base, inclinação e raios: paralelo ao lábio, a 2 dele
    olho=(7.8, 20, 18.4, 22.8, 13, 6.1, .7, 13.4, 22.35, 1.85),
    testa=[(24, 15.6, 1.65, 24, 17.6, 1.3)],
    manchas=[(19.25, 10.5, 1.75, 19.6, 12.9, 1.4), (11.7, 13, 1.45, 10.7, 15, 1.2)],
    roseta=dict(centro=(12, 32), raio=4.4, meia=1.55, pontas=(1.2, 1.45), barriga=(.3, .18), giros=(210, 120, 30), ponto=1.4))
# desenhos próprios para o tamanho de barra: a mesma cabeça na grade do pixel, com duas manchas cheias no lugar da roseta
MIUDO22 = dict(
    n=22, vao=1,
    cranio=[(11, 2), (5, 2), (1, 4.2), (1, 11.8)],
    orelha=(3.15, 3.15, 2.15, .33),
    cara=[(1, 16.2, 3.3), (5.17, 20.37, 1.8), (11, 16, 1), (7, 12, .7), (11, 12)],
    queixo=(17.25, 21, .75, .5, .6),
    olho=(3, 8.7, 8.6, 10.4, 6.4, 3, .35, 5.9, 10, 1.05),
    testa=[(11, 7, .95, 11, 8, .75)],
    manchas=[(8.5, 4.5, .85, 8.5, 5.6, .7), (4.9, 6, .7, 4.45, 7, .55), (2.95, 13.2, .85, 2.85, 14.5, .7), (4.9, 15.8, .85, 5.95, 16.85, .7)])
MIUDO16 = dict(
    n=16, vao=.75,
    cranio=[(8, 2), (3.8, 2), (1, 3.5), (1, 8.7)],
    orelha=(2.5, 2.5, 1.5, .23),
    cara=[(1, 12, 2.3), (4, 15, 1.3), (8, 12, .8), (5, 9, .5), (8, 9)],
    queixo=(13, 15, .75, .35, .4),
    olho=(2.35, 6.2, 6.3, 7.7, 4.6, 2.3, .25, 4.5, 7.4, .78),
    testa=[(8, 4.5, .9, 8, 5.2, .75)],
    manchas=[(5.5, 3.35, .6, 5.4, 4.3, .5), (2.5, 9.9, .65, 2.45, 10.9, .5), (4.4, 11.6, .68, 5, 12.3, .55)])


def rosto(p):
    """as peças do rosto, na grade de p["n"]"""
    e = p["n"] / 2; cr = p["cranio"]; topo, base, incl, ra, rb = p["queixo"]; meia = (base - topo) / incl; *lente, ix, iy, ir = p["olho"]
    out = [inteiro([("M", [*cr[0]]), ("C", [*cr[1], *cr[2], *cr[3]])] + linha([cr[3]] + p["cara"])[1:], e),
           poligono([(e, topo, ra), (e + meia, base, rb), (e - meia, base, rb)]),
           par(orelha(cr, p["vao"], *p["orelha"]), e), par(amendoa(*lente) + circulo(ix, iy, ir), e)]
    out += [gota(*g) for g in p["testa"]] + [par(gota(*g), e) for g in p["manchas"]]
    if "roseta" in p:
        r = p["roseta"]; x, y = r["centro"]; petalas = []
        for a in map(math.radians, r["giros"]):
            cx, cy = x + r["raio"] * math.cos(a), y + r["raio"] * math.sin(a); tx, ty = -math.sin(a) * r["meia"], math.cos(a) * r["meia"]
            petalas += mancha((cx - tx, cy - ty), r["pontas"][0], (cx + tx, cy + ty), r["pontas"][1], *r["barriga"])
        out.append(par(petalas + circulo(x, y, r["ponto"]), e))
    return out


# ---------- a palavra: letras de 24 de altura com a curva do crânio em cima, a faceta da mandíbula embaixo e uma fenda só ----------
def palavra(H=24.0, v=3.4, t=5.8, W=20.0):
    """v = fenda; t = barra; W = largura do G e do O. Devolve (segmentos com o canto em 0, 0, largura)"""
    h = v / 2 - .001; m = (W - v) / 2; y1, y2, z1, z2 = t, t + v, H - t - v, H - t; s = 1.2
    pe = lambda w: [(w, H - 5, 3.5), (w - 5, H, 1.9)]                    # faceta de 45 graus, com metade dos raios da mandíbula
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
def _placa(n, cor): return f'<rect width="{n}" height="{n}" rx="{num(n / 6)}" fill="{cor}"/>\n'      # canto de 8 em 48: quase concêntrico com a orelha


@functools.lru_cache(maxsize=None)
def _pecas():
    p, q = rosto(MIUDO22), rosto(MIUDO16)
    # o de 24 é o de 22 com 1 px de margem, como no KDE
    return rosto(GRANDE), {16: q, 22: p, 24: [mover(s, 1, 1) for s in p]}, [mover(palavra()[0], 54, 12)]


def desenhos(ambar: str, placa: str, osso: str, tinta: str) -> dict[str, str]:
    """Todos os SVGs da marca, por nome:

    logo            rosto âmbar na placa escura: vai em qualquer fundo
    simbolo         só o rosto âmbar: só em fundo escuro
    mono            uma cor, a do tema (o Plasma troca o estilo; fora dele vale a tinta)
    nome-escuro     rosto e palavra para fundo escuro; nome-claro, para fundo claro (com a placa)
    logo-N, mono-N  o desenho próprio de 16, 22 e 24 px
    """
    grande, miudos, nome = _pecas()
    de_tema = 'class="ColorScheme-Text" '
    estilo = f'<style type="text/css" id="current-color-scheme">.ColorScheme-Text{{color:{tinta}}}</style>\n'
    out = {"logo": svg(48, 48, _placa(48, placa) + caminho(grande, ambar)), "simbolo": svg(48, 48, caminho(grande, ambar)),
           "mono": svg(48, 48, estilo + caminho(grande, "currentColor", de_tema)),
           # rosto e palavra no mesmo lugar nos dois nomes (caixa 3:1): trocar de tema não mexe na página
           "nome-escuro": svg(144, 48, caminho(grande, ambar) + caminho(nome, osso)),
           "nome-claro": svg(144, 48, _placa(48, placa) + caminho(grande, ambar) + caminho(nome, tinta))}
    for n, pecas in miudos.items():
        out[f"logo-{n}"] = svg(n, n, _placa(n, placa) + caminho(pecas, ambar), True)
        out[f"mono-{n}"] = svg(n, n, estilo + caminho(pecas, "currentColor", de_tema), True)
    return out
