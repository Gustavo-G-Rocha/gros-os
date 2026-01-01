#!/usr/bin/env python3
"""Do PNG da logo para o traçado que fica no theme/onca.py (ADR 0053). Só para quem for refazer: o build não usa.

    python3 theme/tracar.py IMAGEM.png                        imprime EIXO, PARES e SOLTAS, prontos para colar no onca.py
    python3 theme/tracar.py IMAGEM.png --mascara SAIDA.png    grava a máscara pequena que o teste compara (tests/dados/logo-mascara.png)

Precisa de numpy e Pillow. Serve para um rosto de frente, claro em fundo escuro, de uma cor só.

1. O contorno passa no meio do degrau entre as duas cores, com precisão menor que o pixel.
2. O que tem par do outro lado do rosto vira a média dos dois lados: é o que tira o tremido da imagem gerada. A mancha que não tem par
   (as duas rosetas do alto) fica como está na imagem.
3. Canto vivo é refeito onde as duas bordas se cruzam; entre dois cantos entram curvas de Bézier que passam a no máximo TOL pixels do contorno.

A unidade de saída é o pixel da imagem, com o canto do rosto na origem (a menos de meio pixel, para o eixo cair num número inteiro).
"""
import argparse

import numpy as np
from PIL import Image, ImageFilter

TOL = 1.5                       # px entre a curva e o contorno
PASSO = 2.0                     # px entre os pontos do contorno
JANELA, GRAUS = 14, 38          # canto: vira GRAUS em JANELA pontos...
PERTO, GRAUS_PERTO = 3, 40      # ... e GRAUS_PERTO já nos PERTO primeiros (ponta redonda não passa daqui)
SAI, OLHA = 4, 16               # pontos que o arredondado da imagem come de cada lado do canto; até onde se olha a borda
LADO_MASCARA = 256


# ---------- contorno ----------

def contornos(a, nivel):
    """laços fechados de pontos (x, y) por onde a imagem cruza o nível (marching squares), com o claro à esquerda"""
    d = a > nivel
    cod = d[:-1, :-1] * 8 + d[:-1, 1:] * 4 + d[1:, 1:] * 2 + d[1:, :-1] * 1
    casos = {1: ["SW"], 2: ["ES"], 3: ["EW"], 4: ["NE"], 5: ["NW", "SE"], 6: ["NS"], 7: ["NW"], 8: ["WN"], 9: ["SN"], 10: ["WS", "EN"],
             11: ["EN"], 12: ["WE"], 13: ["SE"], 14: ["WS"]}
    ligar, pos = {}, {}

    def cruza(y, x, lado):
        y, x, deitada = y + (lado == "S"), x + (lado == "E"), lado in "NS"
        v0, v1 = a[y, x], a[y, x + 1] if deitada else a[y + 1, x]
        t = (nivel - v0) / (v1 - v0)
        pos[deitada, y, x] = (x + t, y) if deitada else (x, y + t)
        return deitada, y, x
    for y, x in zip(*(v.tolist() for v in np.nonzero((cod > 0) & (cod < 15)))):
        for de, para in casos[int(cod[y, x])]:
            ligar[cruza(y, x, de)] = cruza(y, x, para)
    lacos = []
    while ligar:
        ini, k = ligar.popitem()
        laco = [pos[ini]]
        while k != ini:
            laco.append(pos[k])
            k = ligar.pop(k)
        lacos.append(np.array(laco, float))
    return lacos


def area(p):
    x, y = p.T
    return float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2


def reamostrar(p):
    q = np.vstack([p, p[:1]])
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(q, axis=0).T))])
    t = np.linspace(0, s[-1], max(16, round(s[-1] / PASSO)), endpoint=False)
    return np.stack([np.interp(t, s, q[:, 0]), np.interp(t, s, q[:, 1])], 1)


# ---------- curvas ----------

def unit(v): return v / (np.hypot(*v) or 1)


def giro(p, k):
    """quanto o contorno vira em cada ponto, em graus, olhando k pontos para cada lado"""
    a, b = p - np.roll(p, k, 0), np.roll(p, -k, 0) - p
    return np.degrees(np.abs(np.arctan2(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0], (a * b).sum(1))))


def cantos(p):
    g, perto, n, out = giro(p, JANELA), giro(p, PERTO), len(p), []
    em_volta = lambda i, k: [(i + j) % n for j in range(-k, k + 1)]  # noqa: E731
    for i in np.nonzero(g > GRAUS)[0].tolist():
        if g[i] >= g[em_volta(i, JANELA)].max() - 1e-9 and perto[em_volta(i, PERTO)].max() > GRAUS_PERTO \
                and not any(min(abs(i - j), n - abs(i - j)) < JANELA for j in out):
            out.append(i)
    return sorted(out)


def bez(c, u):
    u = u[:, None]
    return (1 - u) ** 3 * c[0] + 3 * u * (1 - u) ** 2 * c[1] + 3 * u * u * (1 - u) * c[2] + u ** 3 * c[3]


def ajustar(p, t1, t2):
    """as Béziers que seguem os pontos, dadas as tangentes nas duas pontas (Schneider, Graphics Gems, 1990)"""
    n, corda = len(p), np.hypot(*(p[-1] - p[0]))
    if n <= 3:
        return [np.array([p[0], p[0] + t1 * corda / 3, p[-1] + t2 * corda / 3, p[-1]])]
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    u, melhor = s / s[-1], (np.inf,)
    for _ in range(24):
        b0, b1, b2, b3 = (1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u * u * (1 - u), u ** 3
        A = np.stack([(t1 * b1[:, None]).ravel(), (t2 * b2[:, None]).ravel()], 1)
        r = p - p[0] * (b0 + b1)[:, None] - p[-1] * (b2 + b3)[:, None]
        a1, a2 = np.linalg.lstsq(A, r.ravel(), rcond=None)[0]
        if min(a1, a2) < corda * .02 or max(a1, a2) > s[-1] * 1.5:
            a1 = a2 = corda / 3
        c = np.array([p[0], p[0] + t1 * a1, p[-1] + t2 * a2, p[-1]])
        q = bez(c, u) - p
        e = np.hypot(*q.T)
        if e.max() < melhor[0]:
            melhor = (e.max(), c, int(e.argmax()))
        d1 = 3 * np.diff(c, axis=0)                    # Newton: cada parâmetro vai para o ponto da curva mais perto do seu
        d2, v = 2 * np.diff(d1, axis=0), u[:, None]
        q1 = (1 - v) ** 2 * d1[0] + 2 * v * (1 - v) * d1[1] + v * v * d1[2]
        den = (q1 * q1).sum(1) + (q * ((1 - v) * d2[0] + v * d2[1])).sum(1)
        anda = np.divide((q * q1).sum(1), den, out=np.zeros(n), where=np.abs(den) > 1e-9)
        u = np.maximum.accumulate(np.clip(u - anda, 0, 1))
        u[0], u[-1] = 0, 1
    if melhor[0] <= TOL:
        return [melhor[1]]
    k = min(max(melhor[2], 2), n - 3)
    j = min(8, k, n - 1 - k)
    t = unit(p[k + j] - p[k - j])
    return ajustar(p[:k + 1], t1, -t) + ajustar(p[k:], t, t2)


def vivo(p, k, fechado):
    """(canto refeito, tangente de saída, tangente de chegada) no ponto k: onde se cruzam as duas bordas, sem o arredondado da imagem"""
    n = len(p)
    pega = lambda i: p[i % n if fechado else min(max(i, 0), n - 1)]  # noqa: E731

    def borda(sentido):
        q = np.array([pega(k + sentido * j) for j in range(SAI, OLHA + 1)])
        s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(q, axis=0).T))]) + PASSO * SAI
        cx, cy = np.polyfit(s, q[:, 0], 2), np.polyfit(s, q[:, 1], 2)
        return np.array([cx[-1], cy[-1]]), unit(np.array([cx[-2], cy[-2]]))
    (a, ta), (b, tb) = borda(-1), borda(1)
    x, den = (a + b) / 2, ta[0] * tb[1] - ta[1] * tb[0]
    if abs(den) > .17:
        x = a + ta * ((b - a)[0] * tb[1] - (b - a)[1] * tb[0]) / den
    longe = np.hypot(*(x - p[k]))
    return p[k] + (x - p[k]) * min(1, 9 / max(longe, 1e-9)), tb, ta


def fechada(p):
    c, n, out = cantos(p), len(p), []
    if not c:                                          # liso: começa no ponto mais à esquerda, com uma tangente só
        q = np.roll(p, -int(p[:, 0].argmin()), 0)
        t = unit(q[6] - q[-6])
        return ajustar(np.vstack([q, q[:1]]), t, -t)
    v = {k: vivo(p, k, True) for k in c}
    for a, b in zip(c, c[1:] + [c[0] + n]):
        q = np.vstack([v[a][0], p[[i % n for i in range(a + SAI, b - SAI + 1)]], v[b % n][0]])
        out += ajustar(q, v[a][1], v[b % n][2])
    return out


def metade(p, eixo):
    """a metade esquerda de um laço que atravessa o eixo, de cima para baixo; no eixo a tangente é deitada"""
    n, cruz = len(p), []
    for i in range(n):
        a, b = p[i], p[(i + 1) % n]
        if (a[0] < eixo) != (b[0] < eixo):
            cruz.append((i, a[1] + (b[1] - a[1]) * (eixo - a[0]) / (b[0] - a[0])))
    (i, yi), (j, yj) = cruz if p[(cruz[0][0] + 1) % n][0] < eixo else cruz[::-1]
    q = np.vstack([[eixo, yi], p[[(i + 1 + k) % n for k in range((j - i) % n)]], [eixo, yj]])
    q = q if yi < yj else q[::-1]
    c = [k for k in cantos(q) if JANELA < k < len(q) - 1 - JANELA]
    v, deitada, lim, out = {k: vivo(q, k, False) for k in c}, np.array([-1.0, 0]), [None, *c, None], []
    for a, b in zip(lim, lim[1:]):
        ini, fim = 1 if a is None else a + SAI, len(q) - 1 if b is None else b - SAI + 1
        pontos = np.vstack([q[0] if a is None else v[a][0], q[ini:fim], q[-1] if b is None else v[b][0]])
        out += ajustar(pontos, deitada if a is None else v[a][1], deitada if b is None else v[b][2])
    return out


# ---------- a imagem inteira ----------

def ler(imagem):
    Image.MAX_IMAGE_PIXELS = None
    return Image.open(imagem).convert("RGB").split()[0]                  # o vermelho separa o âmbar do quase preto


def caixa_do_rosto(im):
    m = im.point(lambda v: 255 * (v > 135))
    return m, m.getbbox()


def tracar(imagem):
    im = ler(imagem)
    _, (x0, y0, x1, y1) = caixa_do_rosto(im)
    folga = 40
    a = np.asarray(im.crop((x0 - folga, y0 - folga, x1 + folga, y1 + folga)).filter(ImageFilter.GaussianBlur(1.6)), np.float32)
    baixo = a[len(a) // 5:]                            # o eixo: o espelho que melhor casa, sem olhar as rosetas do alto
    dif = {k: np.abs(baixo[:, max(k, 0):a.shape[1] + min(k, 0)] - baixo[:, ::-1][:, max(-k, 0):a.shape[1] - max(k, 0)]).mean() for k in range(-6, 7)}
    k = min(dif, key=dif.get)
    media = (a + np.roll(a[:, ::-1], k, 1)) / 2
    desloca, eixo = np.array([.5 - folga, .5 - folga]), (a.shape[1] + k) / 2 - folga      # o centro do pixel i fica em i + 0,5

    def lacos(img): return [reamostrar(p) + desloca for p in contornos(img, 135.5) if abs(area(p)) > 400]
    cru, liso = lacos(a), lacos(media)
    parece = lambda p, q: np.abs(np.concatenate([p.min(0) - q.min(0), p.max(0) - q.max(0)])).max() < 6  # noqa: E731
    eixos, pares, soltas = [], [], []
    for p in sorted(cru, key=lambda p: -abs(area(p))):
        do_outro_lado = np.stack([2 * eixo - p[:, 0], p[:, 1]], 1)
        if p[:, 0].min() < eixo < p[:, 0].max():
            eixos.append(metade(next(q for q in liso if parece(p, q)), eixo))
        elif not any(parece(do_outro_lado, q) for q in cru):
            soltas.append(fechada(p))
        elif p[:, 0].max() < eixo:
            pares.append(fechada(next(q for q in liso if parece(p, q))))
    return eixo, y1 - y0, eixos, pares, soltas


def escrever(curvas, anda):
    pontos = [curvas[0][0] + anda, *(q + anda for c in curvas for q in c[1:])]
    n = [f"{round(x)} {round(y)}" for x, y in pontos]
    return "M" + n[0] + "".join("C" + " ".join(n[i:i + 3]) for i in range(1, len(n), 3))


def mascara(imagem, saida):
    m, (x0, y0, x1, y1) = caixa_do_rosto(ler(imagem))
    p = m.crop((x0, y0, x1, y1)).resize((LADO_MASCARA, LADO_MASCARA), Image.BOX).point(lambda v: 255 * (v > 127))
    Image.merge("RGB", (p, p, p)).save(saida, optimize=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("imagem")
    ap.add_argument("--mascara")
    o = ap.parse_args()
    if o.mascara:
        mascara(o.imagem, o.mascara)
    else:
        eixo, alto, *grupos = tracar(o.imagem)
        meio = int(np.ceil(eixo))                      # o eixo cai em número inteiro: as duas metades se encontram sem emenda
        print(f"MEIO, ALTO = {meio}, {alto}")
        for nome, grupo in zip(("EIXO", "PARES", "SOLTAS"), grupos):
            print(f"{nome} = (")
            for c in grupo:
                s, linhas = escrever(c, np.array([meio - eixo, 0])), []
                while s:                               # quebra em linhas de até 140, sempre antes de uma curva
                    corte = len(s) if len(s) <= 140 else s.rindex("C", 0, 140)
                    linhas.append(s[:corte])
                    s = s[corte:]
                print("    " + "\n    ".join(f'"{x}"' for x in linhas) + ",")
            print(")")
