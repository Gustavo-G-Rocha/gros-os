"""Papel de parede do GROS (ADR 0053): a onça no escuro. Quem chama é theme/identidade.py (arte_papel).

A onça entra pela borda direita, enorme e quase da cor do fundo; só o olho está aceso. As manchas se abrem em ondas a partir
dele, como a varredura de um sensor: miúdas rente ao olho, cheias no rosto, rosetas com pontos dentro no ombro, até sumirem à
esquerda. De noite é a onça-preta; de dia, a onça-pintada, e a pupila fecha com a luz.

    wallpaper(t, modo) -> list[str]     elementos SVG de uma tela de 3840x2160; modo = "escuro" ou "claro"
    wallpaper(t, modo, largura)         a mesma cena em outra proporção, sempre com 2160 de altura e a onça na borda direita:
                                        3456 = 16:10, 2880 = 4:3, 5160 = 3440x1440

Só biblioteca padrão, mesma saída sempre. Toda cor vem de t; aqui só há opacidade.

Coordenadas do rosto: u = distância do eixo da cabeça (positivo = lado que aparece), v = para baixo. Meia cabeça tem 112 de
largura. O olho tem coordenada própria, em raios de íris (função _o).
"""
import functools
import math
import random

LARGURA, ALTURA = 3840, 2160

# ------------------------------------------------------------------ enquadramento
OLHO_TELA = (3266, 1050)     # onde o centro da íris cai na tela
ESCALA = 10.7                # pixels por unidade de rosto
GIRO = -5                    # graus; a cabeça entra um pouco inclinada

# ------------------------------------------------------------------ curvas


def _n(x):
    s = f"{x:.1f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _n2(x):
    return f"{x:.2f}".rstrip("0").rstrip(".")


def _tangente(a, b, c):
    """Direção, em b, do círculo que passa por a, b e c."""
    ax, ay, bx, by = b[0] - a[0], b[1] - a[1], c[0] - b[0], c[1] - b[1]
    la, lb = ax * ax + ay * ay or 1e-9, bx * bx + by * by or 1e-9
    tx, ty = ax / la + bx / lb, ay / la + by / lb
    m = math.hypot(tx, ty) or 1e-9
    return tx / m, ty / m


def _trechos(pts):
    """Contorno fechado e liso pelos pontos, em trechos de Bézier (p, c, c, q). Ponto com terceiro valor 0 é canto vivo."""
    total = len(pts)
    tang = [None if len(p) > 2 and p[2] == 0 else _tangente(pts[i - 1], p, pts[(i + 1) % total]) for i, p in enumerate(pts)]
    out = []
    for i, p in enumerate(pts):
        q = pts[(i + 1) % total]
        cx, cy = q[0] - p[0], q[1] - p[1]
        corda = math.hypot(cx, cy) or 1e-9
        ux, uy = cx / corda, cy / corda
        t0, t1 = tang[i], tang[(i + 1) % total]
        if t0 is None and t1 is None:
            out.append((p[:2], None, None, q[:2]))
            continue

        def reflete(t):                       # canto: repete a abertura do outro lado, e o trecho vira arco de círculo
            k = 2 * (t[0] * ux + t[1] * uy)
            return k * ux - t[0], k * uy - t[1]

        def alca(t):
            abertura = math.acos(max(-0.5, min(1.0, t[0] * ux + t[1] * uy)))
            return corda / (3 * math.cos(abertura / 2) ** 2)

        t0 = t0 or reflete(t1)
        t1 = t1 or reflete(t0)
        h0, h1 = alca(t0), alca(t1)
        out.append((p[:2], (p[0] + t0[0] * h0, p[1] + t0[1] * h0), (q[0] - t1[0] * h1, q[1] - t1[1] * h1), q[:2]))
    return out


def _curva(pts):
    """O contorno liso, como caminho de SVG: relativo, em décimos de pixel (curto, e o arredondamento não se acumula)."""
    x, y = round(10 * pts[0][0]), round(10 * pts[0][1])
    d = [f"M{x / 10:g} {y / 10:g}"]
    for _p, a, b, q in _trechos(pts):
        alvo = [(round(10 * c[0]), round(10 * c[1])) for c in ((q,) if a is None else (a, b, q))]
        d.append("l" if a is None else "c")
        d.append(" ".join(f"{(u - o) / 10:g}" for par in alvo for u, o in zip(par, (x, y))).replace(" -", "-"))
        x, y = alvo[-1]
    return "".join(d) + "Z"


def _poligono(pts, k=6):
    """O contorno liso, como polígono (para medir)."""
    out = []
    for p, a, b, q in _trechos(pts):
        if a is None:
            out.append(q)
            continue
        for j in range(1, k + 1):
            f = j / k
            g = 1 - f
            out.append(tuple(g ** 3 * p[c] + 3 * g * g * f * a[c] + 3 * g * f * f * b[c] + f ** 3 * q[c] for c in (0, 1)))
    return out


def _inteiro(meia):
    """Fecha a forma com a metade espelhada; os pontos do eixo ficam lisos."""
    return list(meia) + [(-p[0],) + tuple(p[1:]) for p in reversed(meia) if abs(p[0]) > 1e-9]


def _dentro(x, y, pol):
    c, j = False, len(pol) - 1
    for i in range(len(pol)):
        xi, yi, xj, yj = pol[i][0], pol[i][1], pol[j][0], pol[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            c = not c
        j = i
    return c


# ------------------------------------------------------------------ o rosto (metade que aparece)
IRIS, RAIO = (41.5, 83.5), 10.2


def _o(x, y, *canto):
    """Coordenada do olho (em raios de íris) para coordenada do rosto."""
    return (IRIS[0] + x * RAIO, IRIS[1] + y * RAIO) + canto


# FRENTE é o plano claro do rosto; PONTE, o do nariz até a testa. Forma que cruza o eixo é dada pela metade (_inteiro a fecha).
CABECA = [(0, 8), (30, 9.5), (58, 16), (82, 28), (100, 47), (109, 72), (112, 100), (111, 130), (105, 156), (91, 178),
          (66, 196), (34, 206), (0, 209)]
ORELHA = [(57, 27, 0), (58.5, 14), (65, 4), (75.5, -1), (87, 1), (95.5, 10), (97, 22), (92, 40, 0)]
ORELHA_DENTRO = [(65.5, 27, 0), (67.5, 16.5), (73, 9.8), (79.4, 7.6), (86, 11), (89.6, 19.5), (88, 34, 0)]
FRENTE = [(0, 8), (30, 9.5), (58, 16, 0), (66, 27), (70, 44), (72, 62), (79, 82), (84, 105), (82, 128), (72, 146),
          (52, 157), (30, 166), (0, 168)]
PONTE = [(-60, 4, 0), (25, 4, 0), (21, 26), (15.4, 45), (13.6, 64), (15.8, 85), (18.2, 103), (22.2, 114.6), (27, 124, 0),
         (0, 128, 0), (-60, 128, 0)]
NARIZ = [(0, 122.8), (10, 121.8), (20, 119.6), (27.4, 120.8), (31, 126), (29.6, 132), (24.6, 135.4), (17.4, 138), (11, 142.8),
         (5.4, 147.6), (0, 149)]
NARINA = [(31.6, 128.4, 0), (25, 125.8), (17, 126.6), (10.6, 130.6), (8.6, 136), (11.8, 139), (16.4, 136.6), (21.4, 133.4),
          (27, 132.4), (31.6, 132, 0)]
FOCINHO = [(0, 150.6, 0), (6.2, 149), (12, 144.4), (18.4, 139.8), (26, 136.8), (31.8, 131.6, 0), (41, 130), (51, 132),
           (60.6, 138), (67.2, 147), (68.2, 157), (61.4, 165.6), (47.6, 168.6), (31, 164.4), (15.6, 158), (5, 154), (0, 153.6, 0)]
BOCA = [(.8, 148, 0), (1.1, 151.8), (5, 153.5), (15.8, 157.5), (31.2, 163.9), (47.6, 168.1), (61, 165.2), (67.2, 159.2),
        (71.4, 155.4, 0), (68.4, 163.2), (60.8, 169.4), (48, 172), (31, 167.4), (15, 160.2), (5, 156.4), (0, 156.2)]
QUEIXO = [(0, 155, 0), (5, 155.6), (14, 159), (30, 166), (47, 171, 0), (42, 182), (32, 192), (17, 198.6), (0, 200.6, 0)]
PONTOS_FOCINHO = [                            # onde nascem os bigodes: (u, v, tamanho, inclinação)
    (35.8, 138, 1.5, -6), (42.8, 137.4, 1.8, 4), (50.4, 138.8, 2.1, 16),
    (28.6, 144.2, 1.5, -8), (35.8, 144, 1.8, 2), (43.8, 144.8, 2.1, 12), (52.4, 147.2, 2.5, 22), (60.4, 151.6, 2.3, 34),
    (24.6, 150, 1.6, -4), (32, 150.6, 1.9, 6), (40.4, 152.3, 2.2, 16), (49.4, 155.4, 2.6, 22), (58.4, 159.4, 2.4, 28),
    (28.8, 156.6, 1.7, 12), (36.8, 159.2, 2, 18), (45.4, 162.6, 2.3, 20)]


def _curvas(*trechos, n=6):
    """Contorno em coordenada do olho, dado por poucas curvas de Bézier emendadas: (canto?, início, alça, alça, fim)."""
    out = []
    for canto, a, b, c, d in trechos:
        for j in range(n):
            f, g = j / n, 1 - j / n
            x, y = (g ** 3 * a[i] + 3 * g * g * f * b[i] + 3 * g * f * f * c[i] + f ** 3 * d[i] for i in (0, 1))
            out.append(_o(x, y, 0) if canto and j == 0 else _o(x, y))
    return out


_FORA, _DENTRO = (2.35, -.98), (-1.92, 1.46)   # os dois cantos do olho
ARO = _curvas((1, _FORA, (1.62, -1.2), (1.02, -1.33), (.36, -1.32)), (0, (.36, -1.32), (-.62, -1.3), (-1.28, -.42), _DENTRO),
              (1, _DENTRO, (-1.5, 1.24), (-1.12, 1.36), (-.42, 1.37)), (0, (-.42, 1.37), (.98, 1.4), (1.22, -.2), _FORA))
ARO_FINO = _curvas((1, _FORA, (1.62, -1.08), (.98, -1.17), (.3, -1.16)), (0, (.3, -1.16), (-1.55, -1.14), (-1.75, 1.06), _DENTRO),
                   (1, _DENTRO, (-1.4, 1.06), (-1.02, 1.16), (-.3, 1.17)), (0, (-.3, 1.17), (1.15, 1.19), (2, -.69), _FORA))
HALO = _curvas((1, (2.02, -.85), (1.5, -1.75), (.75, -2.24), (-.05, -2.24)),
               (0, (-.05, -2.24), (-1.1, -2.24), (-1.98, -1), (-1.88, 1.36)),
               (1, (-1.88, 1.36), (-1.3, 1.66), (-.75, 1.8), (-.1, 1.8)),
               (0, (-.1, 1.8), (.95, 1.8), (1.72, .75), (2.02, -.85)))
PALPEBRA = [_o(-2.2, .72, 0), _o(-1.25, -.16), _o(-.55, -.56), _o(.25, -.73), _o(1.1, -.72), _o(2.2, -.52, 0),
            _o(2.2, 2.5, 0), _o(-2.2, 2.5, 0)]
SOMBRA_IRIS = [_o(-2.2, -2, 0), _o(2.2, -2, 0), _o(2.2, -.24, 0), _o(1.1, -.42), _o(.25, -.42), _o(-.55, -.24),
               _o(-1.25, .2), _o(-2.2, 1.1, 0)]
LUZ_IRIS = [_o(-1.3, .22, 0), _o(-.62, .64), _o(0, .78), _o(.62, .64), _o(1.3, .22, 0), _o(1.3, 1.4, 0), _o(-1.3, 1.4, 0)]
PUPILA = {"escuro": .46, "claro": .36}       # em raios de íris: abre de noite, fecha de dia

DORSO = [(90, 20, 0), (112, 36), (134, 41), (156, 44), (182, 61), (208, 98), (234, 153), (258, 218, 0), (0, 240, 0)]

PROJETA = (7, 5)                              # para onde cai a sombra da cabeça no ombro

# ------------------------------------------------------------------ manchas


def _entre(r, a, b):
    return a + (b - a) * r.random()


def _mancha(cx, cy, comp, larg, ang, r, tri=(.03, .075), dobra=0, gota=0, m=12):
    """Mancha cheia: uma elipse com três cantos macios, nunca a mesma duas vezes. ang em graus.

    Os pontos saem da função de apoio do contorno, e por isso ele nunca faz bico nem entalhe. dobra (em radianos) curva a mancha
    como um feijão; gota deixa uma ponta mais gorda que a outra."""
    p3, p4 = _entre(r, 0, 2 * math.pi), _entre(r, 0, 2 * math.pi)
    a3, a4 = _entre(r, *tri), _entre(r, 0, .008)
    ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    out = []
    for i in range(m):
        t = 2 * math.pi * i / m
        h = 1 + a3 * math.cos(3 * t + p3) + a4 * math.cos(4 * t + p4)
        dh = -3 * a3 * math.sin(3 * t + p3) - 4 * a4 * math.sin(4 * t + p4)
        x, y = h * math.cos(t) - dh * math.sin(t), h * math.sin(t) + dh * math.cos(t)
        x, y = x * comp / 2, y * (1 + gota * x) * larg / 2
        if dobra:
            raio = comp / dobra
            x, y = (raio + y) * math.sin(x / raio), (raio + y) * math.cos(x / raio) - raio * math.sin(dobra / 2) / (dobra / 2)
        out.append((cx + x * ca - y * sa, cy + x * sa + y * ca))
    return out


def _raio(pol, ang, de=IRIS):
    """Distância do centro da íris (ou de outro ponto) à borda do polígono. ang em graus: 0 = para fora, 90 = para cima."""
    dx, dy = math.cos(math.radians(ang)), -math.sin(math.radians(ang))
    longe = 0
    for i, (x1, y1) in enumerate(pol):
        x0, y0 = pol[i - 1]
        ex, ey = x1 - x0, y1 - y0
        den = dx * ey - dy * ex
        if abs(den) > 1e-9:
            s = ((x0 - de[0]) * ey - (y0 - de[1]) * ex) / den
            f = ((x0 - de[0]) * dy - (y0 - de[1]) * dx) / den
            if s > 0 and -1e-9 <= f <= 1 + 1e-9:
                longe = max(longe, s)
    return longe


def _por_direcao(tabela, ang):
    for (a0, v0), (a1, v1) in zip(tabela, tabela[1:]):
        if a0 <= ang <= a1:
            return v0 + (v1 - v0) * (ang - a0) / (a1 - a0)
    return tabela[0][1] if ang < tabela[0][0] else tabela[-1][1]


# As ondas: a primeira contorna o claro do olho; cada uma é maior que a anterior, pouco na testa e muito na bochecha.
FOLGA = 5.2                                   # do claro do olho ao meio da primeira onda
PASSO = [(-100, 9), (-60, 9.8), (0, 10.4), (60, 9.6), (90, 9.2), (180, 9.4)]       # largura da primeira onda, por direção
CRESCE = [(-100, 1.12), (-60, 1.19), (-20, 1.22), (20, 1.19), (60, 1.13), (90, 1.13), (180, 1.12)]
ARCO = (-104, 172)                            # do pé do nariz, por baixo e por fora, até o meio da testa
APERTO = .76                                  # na mesma onda as manchas ficam mais juntas do que de uma onda para a outra
EMENDA = (0, 0, .15, .4, .5)                  # quantas se juntam com a seguinte da mesma onda (na testa, um terço disso)
VAO = 1.7                                     # pele que sobra, no mínimo, entre duas manchas
SEMENTE = 9


def _perto(a, b):
    """Menor distância entre os pontos de dois contornos."""
    return math.sqrt(min((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 for p in a for q in b))


def _encolhe(pts, k):
    x, y = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    return [(x + (p[0] - x) * k, y + (p[1] - y) * k) for p in pts]


def _ondas(r):
    """Centro das manchas, onda a onda: [[(u, v, passo, direção)]]. A onda sai limpa do olho e se desarruma com a distância."""
    halo, cabeca = _poligono(HALO), _poligono(_inteiro(CABECA))
    fora = [_poligono(FOCINHO), _poligono(_inteiro(NARIZ))]
    base = [ORELHA[0], ORELHA[-1]]
    ondas = []
    for k in range(9):
        onda, solta = [], .018 * k
        ang = ARCO[0] + _entre(r, 0, 9)
        while ang < ARCO[1]:
            g = _por_direcao(CRESCE, ang)
            s = _por_direcao(PASSO, ang) * g ** k
            q = _raio(halo, ang) + FOLGA + _por_direcao(PASSO, ang) * (g ** k - 1) / (g - 1)
            passo = math.degrees(APERTO * s / q)
            a, q = ang + _entre(r, -2, 2) * solta * passo, q + _entre(r, -1, 1) * solta * s
            u, v = IRIS[0] + q * math.cos(math.radians(a)), IRIS[1] - q * math.sin(math.radians(a))
            perto = min(_perto([(u, v)], f) * (-1 if _dentro(u, v, f) else 1) for f in fora)
            livre = perto > .42 * s and _perto([(u, v)], base) > .6 * s
            onda.append((u, v, s, a) if livre and q < _raio(cabeca, a) + .2 * s else None)
            ang += passo
        ondas.append(onda)
    return ondas


@functools.lru_cache(maxsize=None)                    # não depende de cor, modo nem largura
def _manchas():
    """Manchas do rosto: [(onda, contorno)]."""
    r = random.Random(SEMENTE)
    out = []
    for k, onda in enumerate(_ondas(r)):
        junta = EMENDA[min(k, len(EMENDA) - 1)]
        i = 0
        while i < len(onda):
            um, dois = onda[i], onda[i + 1] if i + 1 < len(onda) else None
            i += 1
            if not um:
                continue
            u, v, s, a = um
            if dois and r.random() < junta * (1 if a < 50 else .35):  # duas viram uma, dobrada na onda
                i += 1
                dx, dy = dois[0] - u, dois[1] - v
                mu, mv = u + dx / 2, v + dy / 2
                fora = 1 if (IRIS[1] - mv) * dx < (IRIS[0] - mu) * dy else -1          # a barriga da dobra fica para fora
                out.append([k, _mancha(mu, mv, math.hypot(dx, dy) + s * _entre(r, .5, .66), s * _entre(r, .5, .68),
                                       math.degrees(math.atan2(dy, dx)), r, (0, .03), fora * _entre(r, .7, 1.4),
                                       _entre(r, .12, .32) * (1 if r.random() < .5 else -1), 16)])
                continue
            tam = s * _entre(r, .58, .84 if k else .7)
            out.append([k, _mancha(u, v, tam, tam * _entre(r, .6, .84), -a + _entre(r, -35, 35), r)])
    # farelo que a borda da cabeça cortaria sai
    cabeca = _poligono(_inteiro(CABECA))
    out = [o for o in out if sum(_dentro(*p, cabeca) for p in o[1]) >= .55 * len(o[1])]
    # quem encosta na vizinha, no claro do olho ou na boca encolhe, até sobrar pele entre os dois
    meio = [_encolhe(m, 0)[0] for _k, m in out]
    alcance = [max(math.hypot(x - c[0], y - c[1]) for x, y in m) for c, (_k, m) in zip(meio, out)]
    pares = [(i, j) for i in range(len(out)) for j in range(i)
             if math.hypot(meio[i][0] - meio[j][0], meio[i][1] - meio[j][1]) < alcance[i] + alcance[j] + VAO]
    fixos = [(i, f) for f in (_poligono(HALO, 2), _poligono(ARO, 2), _poligono(BOCA, 3)) for i in range(len(out))
             if _perto([meio[i]], f) < alcance[i] + VAO + .4]
    vezes = [0] * len(out)
    for _ in range(12):                                   # encolher só afasta: par resolvido sai da lista
        pares = [(i, j) for i, j in pares if _perto(out[i][1], out[j][1]) < VAO]
        fixos = [(i, f) for i, f in fixos if _perto(out[i][1], f) < VAO + .4 or any(_dentro(*p, f) for p in out[i][1])]
        for i in {i for par in pares for i in par} | {i for i, _f in fixos}:
            out[i][1] = _encolhe(out[i][1], .93)
            vezes[i] += 1
    return [o for o, n in zip(out, vezes) if n < 7]       # a que só caberia muito menor que as irmãs cede o lugar


# ------------------------------------------------------------------ rosetas
# Depois do rosto as ondas continuam no ombro, já como rosetas: (distância do olho, tamanho). Quanto mais longe, mais fino e mais
# quebrado o anel, e mais apagado.
ANEIS = [(58, 23), (83, 27), (112, 32), (147, 38), (188, 46), (236, 54)]
GROSSA = (.36, .36, .35, .33, .31, .28, .25)           # do anel, em relação ao raio
VAO_ANEL = (.3, .3, .32, .36, .42, .5, .6)             # entre as peças do anel, em relação à grossura
FORCA = (1, 1, 1, .85, .7, .5, .35)                    # da tinta, onda a onda
SEMENTE_ROSETAS = 3


def _corta(pol, nx, ny, c):
    """Fica com a parte do polígono em que nx*x + ny*y <= c."""
    novo = []
    for k, p in enumerate(pol):
        q = pol[(k + 1) % len(pol)]
        dp, dq = p[0] * nx + p[1] * ny - c, q[0] * nx + q[1] * ny - c
        if dp <= 0:
            novo.append(p)
        if dp * dq < 0:
            f = dp / (dp - dq)
            novo.append((p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f))
    return novo


def _celula(i, centros):
    """O pedaço de pele que cabe à roseta i: mais perto dela que das vizinhas."""
    x, y, tam = centros[i]
    lim = .8 * tam
    pol = [(x + lim * math.cos(j * math.pi / 5), y + lim * math.sin(j * math.pi / 5)) for j in range(10)]
    for j, (a, b, _t) in enumerate(centros):
        if j != i and math.hypot(a - x, b - y) < 2.4 * tam:
            pol = _corta(pol, a - x, b - y, (a * a + b * b - x * x - y * y) / 2)
    return pol


def _centro(pol):
    area = cx = cy = 0.0
    for k, (x0, y0) in enumerate(pol):
        x1, y1 = pol[(k + 1) % len(pol)]
        w = x0 * y1 - x1 * y0
        area, cx, cy = area + w, cx + (x0 + x1) * w, cy + (y0 + y1) * w
    return cx / (3 * area), cy / (3 * area)


def _anel(pol, m=36):
    """Anel liso que cabe na célula: devolve o centro, o raio médio e o raio em cada direção (só as ondulações largas dela)."""
    cx, cy = _centro(pol)
    raios = [_raio(pol, 360 * i / m, (cx, cy)) for i in range(m)]
    ond = [[2 / m * peso * sum(q * f(k * 2 * math.pi * i / m) for i, q in enumerate(raios)) for f in (math.cos, math.sin)]
           for k, peso in enumerate((1, .8, .75, .5, .3))]

    def raio(t):
        return ond[0][0] / 2 + sum(ond[k][0] * math.cos(k * t) + ond[k][1] * math.sin(k * t) for k in range(1, 5))

    cabe = max(.8, min(1, *(q / raio(2 * math.pi * i / m) for i, q in enumerate(raios))))
    return (cx, cy), cabe * ond[0][0] / 2, lambda t: cabe * raio(t)


def _roseta(pol, r, onda):
    """Anel quebrado em 3 a 6 peças, com 1 a 4 pontos dentro. Devolve (faixas, pontos, miolo)."""
    (cx, cy), medio, raio = _anel(pol)
    o = min(onda, len(GROSSA) - 1)
    g = GROSSA[o] * medio * _entre(r, .9, 1.08)

    def pt(t, dentro):
        q = .95 * raio(t) - dentro
        return cx + q * math.cos(t), cy - q * math.sin(t)

    pesos = [_entre(r, .55, 1.6) for _ in range(3 + int(r.random() * 3.6))]
    t, faixas, pontos = _entre(r, 0, 2 * math.pi), [], []
    for w in pesos:
        abre, vao = 2 * math.pi * w / sum(pesos), VAO_ANEL[o] * g * _entre(r, .8, 1.25) / (.95 * medio - g / 2)
        meio, meia = t + abre / 2, (abre - vao) / 2
        t += abre
        comp, larg = 2 * meia * (.95 * medio - g / 2), g * _entre(r, .86, 1.1)
        if comp < 1.05 * g:                        # curta demais para dobrar: vira ponto
            pontos.append(_mancha(*pt(meio, g / 2), max(comp, .7 * g), larg, 90 - math.degrees(meio), r))
            continue
        gota, torto = _entre(r, -.22, .22), _entre(r, -.16, .16) * g
        ponta, q = .5 * larg / comp, 2 + round(comp / larg * .55)          # faixa de pontas redondas, dobrada no anel
        lado = [(-1 + 2 * (ponta + (1 - 2 * ponta) * i / q), 1) for i in range(q + 1)]
        fim = [(1 - 2 * ponta * (1 - .72), .72), (1, 0), (1 - 2 * ponta * (1 - .72), -.72)]
        volta = [(-x, -y) for x, y in lado + fim]
        faixas.append([pt(meio + x * meia, g / 2 - y * larg / 2 * (1 + gota * x) * (1.06 - .12 * x * x) + torto * x)
                       for x, y in lado + fim + volta])
    k = 1 + int(r.random() * 3.4)
    b0 = math.radians(_entre(r, *((0, 360), (40, 140), (55, 125), (0, 90))[k - 1]))    # nunca dois olhos e uma boca
    for i in range(k):
        b = b0 + i * 2 * math.pi / k + _entre(r, -.28, .28)
        c = medio * _entre(r, .34, .44) * (1.16, 1, .86, .74)[k - 1]
        longe = _entre(r, 0, .1) * medio if k == 1 else (.2 + .035 * k) * medio
        longe = max(0, min(longe, .95 * raio(b) - 1.2 * g - c / 2))        # sem encostar no anel
        pontos.append(_mancha(cx + longe * math.cos(b), cy - longe * math.sin(b), c, c * _entre(r, .62, .86), _entre(r, 0, 180), r))
    return faixas, pontos, [pt(i * math.pi / 6, g / 2) for i in range(12)]


@functools.lru_cache(maxsize=None)
def _rosetas():
    """[(onda, peças, miolo)]"""
    r = random.Random(SEMENTE_ROSETAS)
    dorso, frente = _poligono(DORSO), (_poligono(_inteiro(CABECA)), _poligono(ORELHA))
    centros = []
    for k, (raio, tam) in enumerate(ANEIS):
        passo = math.degrees(tam / raio)
        a = -112 + (k % 2) * passo / 2
        while a < 92:
            q = raio + _entre(r, -.09, .09) * tam
            b = math.radians(a + _entre(r, -.18, .18) * passo)
            u, v = IRIS[0] + q * math.cos(b), IRIS[1] - q * math.sin(b)
            if _dentro(u, v, dorso) or _perto([(u, v)], dorso) < .7 * tam:
                centros.append((u, v, tam))
            a += passo

    def sobra(p, inteira):                    # farelo na borda ou atrás da cabeça sai; ponto cortado pela borda, também
        no_dorso = [q for q in p if _dentro(*q, dorso)]
        visivel = [q for q in no_dorso if not any(_dentro(*q, f) for f in frente)]
        return len(no_dorso) >= inteira * len(p) and len(visivel) >= .3 * len(p)

    for _ in range(3):                        # cada roseta vai para o meio da pele que lhe coube
        centros = [_centro(_celula(i, centros)) + (c[2],) for i, c in enumerate(centros)]
    out = []
    for i, (u, v, tam) in enumerate(centros):
        longe = math.hypot(u - IRIS[0], v - IRIS[1])
        onda = sum(longe > a[0] + a[1] * .5 for a in ANEIS)
        faixas, pontos, miolo = _roseta(_celula(i, centros), r, onda)
        pecas = [p for p in faixas if sobra(p, .3)] + [p for p in pontos if sobra(p, 1)]
        if pecas:
            out.append((onda, pecas, miolo))
    return out


# ------------------------------------------------------------------ a tela

def _tons(t, modo):
    """Papel de cada plano -> demãos de tinta (cor, opacidade), da base para cima. A primeira demão opaca esconde as emendas dos
    planos de trás. O claro tem a sua própria luz: não é o escuro invertido."""
    fundo, cartao, secund, borda = t["fundo"], t["cartao"], t["secundaria"], t["borda"]

    def forca(onda):
        return FORCA[min(onda, len(FORCA) - 1)]

    if modo == "escuro":                      # a pele é o que a luz alcança; mancha, aro e boca são o próprio fundo
        return dict(
            folga=.993, dorso=[(cartao, 1)], miolo=lambda onda: [], roseta=lambda onda: [(fundo, forca(onda))],
            projeta=[(fundo, .55)],
            lado=[(secund, 1)], frente=[], ponte=[(borda, .3)], orelha=[(fundo, 1)], claro=[(borda, 1)],
            mancha=lambda onda: [(fundo, 1)], focinho=[(borda, 1)], queixo=[(secund, 1), (borda, .42)],
            boca=[(fundo, 1)], nariz=[(borda, 1)], narina=[(fundo, 1)],
            aro=[(fundo, 1)], sombra=[(t["destaque"], .55)], luz=[(t["texto"], .24)], anel=(t["destaque"], .5, .4))
    ambar, terra, tinta = t["primaria"], t["destaque"], t["texto"]

    def mancha(onda):                         # bronze junto do olho, areia lá longe
        f = .8 ** onda
        return [(borda, 1), (ambar, .24 - .08 * f), (terra, .1 + .2 * f), (tinta, .38 * f)]

    def roseta(onda):                         # apaga na direção da cor do ombro, sempre opaca: o miolo não transparece
        f = forca(onda)
        return [(cartao, 1)] * (f < 1) + [(borda, f), (ambar, .08 + .04 * f), (terra, .02 + .08 * f)]

    return dict(                              # pelo dourado sobre o papel; os claros são o papel puro
        folga=1, dorso=[(cartao, 1), (ambar, .08), (terra, .02)], roseta=roseta,
        miolo=lambda onda: [(ambar, .1 * forca(onda)), (terra, .02 * forca(onda))],
        lado=[(cartao, 1), (ambar, .25), (terra, .04)], frente=[(fundo, 1), (ambar, .2), (terra, .02)], ponte=[(ambar, .05)],
        orelha=[(borda, 1), (ambar, .2), (terra, .22), (tinta, .1)], claro=[(fundo, 1)], mancha=mancha,
        focinho=[(fundo, 1)], queixo=[(cartao, 1), (fundo, .7)],
        boca=mancha(0), nariz=[(borda, 1), (terra, .32)], narina=[(terra, .3), (tinta, .68)],
        aro=[(tinta, 1)], sombra=[(terra, .55)], luz=[(fundo, .24)], anel=(terra, .5, .4))


def wallpaper(t: dict, modo: str, largura: int = LARGURA) -> list[str]:
    """Os elementos SVG do papel de parede, de trás para a frente."""
    tons = _tons(t, modo)
    ca, sa = math.cos(math.radians(GIRO)), math.sin(math.radians(GIRO))

    def tela(u, v):
        x, y = (IRIS[0] - u) * ESCALA, (v - IRIS[1]) * ESCALA
        return OLHO_TELA[0] + largura - LARGURA + x * ca - y * sa, OLHO_TELA[1] + x * sa + y * ca

    def forma(pts, lado=1):
        return _curva([tela(p[0] * lado, p[1]) + tuple(p[2:]) for p in pts])

    def par(pts):                             # a forma e a gêmea do outro lado do eixo
        return forma(pts) + forma(pts, -1)

    def encolhe(pts, u, v):                   # no escuro a mancha para antes da borda, para não morder a silhueta
        k = tons["folga"]
        return forma([(u + (p[0] - u) * k, v + (p[1] - v) * k) + tuple(p[2:]) for p in pts])

    el = [f'<rect width="{largura}" height="{ALTURA}" fill="{t["fundo"]}"/>']

    def pinta(d, papel, extra=""):
        for cor, op in papel if isinstance(papel, tuple) else tons[papel]:
            el.append(f'<path d="{d}" fill="{cor}"' + (f' fill-opacity="{_n2(op)}"' if op < 1 else "") + extra + "/>")

    def pinta_ondas(pecas, papel):            # pecas = [(onda, contorno)]; as ondas da mesma tinta saem juntas
        grupos = {}
        for onda, pts in pecas:
            grupos.setdefault(tuple(tons[papel](onda)), []).append(forma(pts))
        for tintas, ds in grupos.items():
            pinta("".join(ds), tintas)

    # dorso com rosetas, atrás da cabeça
    dorso = forma(DORSO)
    pinta(dorso, "dorso")
    el.append(f'<clipPath id="onca-dorso"><path d="{encolhe(DORSO, 120, 240)}"/></clipPath><g clip-path="url(#onca-dorso)">')
    rosetas = sorted(_rosetas(), key=lambda q: q[0])
    pinta_ondas([(onda, miolo) for onda, _p, miolo in rosetas], "miolo")
    pinta_ondas([(onda, peca) for onda, pecas, _m in rosetas for peca in pecas], "roseta")
    if "projeta" in tons:                     # a cabeça faz sombra no ombro
        pinta(forma([(p[0] + PROJETA[0], p[1] + PROJETA[1]) + tuple(p[2:]) for p in _inteiro(CABECA)]), "projeta")
    el.append("</g>")

    # planos da cabeça
    pinta(par(ORELHA), "lado")
    pinta(par(ORELHA_DENTRO), "orelha")
    cabeca = forma(_inteiro(CABECA))
    pinta(cabeca, "lado")
    pinta(forma(_inteiro(FRENTE)), "frente")
    el.append(f'<clipPath id="onca-cabeca"><path d="{cabeca}"/></clipPath>'
              f'<clipPath id="onca-manchas"><path d="{encolhe(_inteiro(CABECA), 0, 108)}"/></clipPath>')
    pinta(forma(PONTE), "ponte", ' clip-path="url(#onca-cabeca)"')
    el.append('<g clip-path="url(#onca-manchas)">')
    pinta_ondas(_manchas(), "mancha")
    el.append("</g>")
    for pts, papel in ((HALO, "claro"), (QUEIXO, "queixo"), (FOCINHO, "focinho")):
        pinta(par(pts), papel)

    # nariz e boca
    pinta(forma(_inteiro(BOCA)), "boca")
    nariz = forma(_inteiro(NARIZ))
    pinta(nariz, "nariz")
    el.append(f'<clipPath id="onca-nariz"><path d="{nariz}"/></clipPath>')
    pinta(par(NARINA), "narina", ' clip-path="url(#onca-nariz)"')
    rf = random.Random(2)
    pinta("".join(par(_mancha(u, v, d * 1.6, d, a, rf, (.01, .03), m=8)) for u, v, d, a in PONTOS_FOCINHO), "boca")

    # o olho
    x, y = (_n(c) for c in tela(*IRIS))
    raio, pupila = RAIO * ESCALA, PUPILA[modo]

    def disco(r, resto):
        return f'<circle cx="{x}" cy="{y}" r="{_n(raio * r)}" {resto}/>'

    pinta(par(ARO if modo == "escuro" else ARO_FINO), "aro")
    el.append(f'<clipPath id="onca-palpebra"><path d="{forma(PALPEBRA)}"/></clipPath>')
    el.append(f'<clipPath id="onca-iris">{disco(1, "")}</clipPath>')
    el.append('<g clip-path="url(#onca-palpebra)"><g clip-path="url(#onca-iris)">' + disco(1, f'fill="{t["primaria"]}"'))
    pinta(forma(SOMBRA_IRIS), "sombra")
    pinta(forma(LUZ_IRIS), "luz")
    cor, forte, fraco = tons["anel"]          # o anel da borda e, mais fino, o de foco, como o de uma lente
    for r, larg, op in ((.955, .09, forte), (pupila + .21, .03, fraco)):
        el.append(disco(r, f'fill="none" stroke="{cor}" stroke-width="{_n(raio * larg)}" stroke-opacity="{op}"'))
    el.append("</g></g>")
    el.append(disco(pupila, f'fill="{t["fundo"] if modo == "escuro" else t["texto"]}"'))
    return el
