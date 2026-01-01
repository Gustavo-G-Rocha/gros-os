"""Compara dois nav2_params.yaml:  peso.py ORIGINAL ATUAL

Sai 0 se o atual pede no máximo metade da conta do controlador e do costmap local, não pesa mais em nada e continua
descrevendo o mesmo robô; 1 com o motivo; 3 se este próprio programa não souber julgar.
"""
import sys

import yaml

# o que descreve o robô e as ligações dele: não pode mudar
DO_ROBO = {"base_frame_id", "odom_frame_id", "global_frame_id", "scan_topic", "robot_model_type", "global_frame",
           "robot_base_frame", "robot_radius", "footprint", "odom_topic", "topic", "max_velocity", "min_velocity"}


def nao(porque):
    print("não resolvido: " + porque)
    sys.exit(1)


def folhas(no, caminho=()):
    if isinstance(no, dict):
        for k, v in no.items():
            yield from folhas(v, (*caminho, str(k)))
    else:
        yield caminho, no


def controlador(p):
    c = p["controller_server"]["ros__parameters"]
    freq, nome = float(c["controller_frequency"]), c["controller_plugins"][0]
    f = c[nome]
    plugin = f.get("primary_controller") or f["plugin"]
    if "MPPI" in plugin:
        if 1 / freq > float(f["model_dt"]) + 1e-9:
            nao(f"com controller_frequency {freq:g} e model_dt {f['model_dt']} o MPPI não sobe (o período passa do model_dt)")
        return freq, freq * int(f["batch_size"]) * int(f["time_steps"])
    if "RegulatedPurePursuit" in plugin or "Graceful" in plugin:
        return freq, freq * 100
    if "DWB" in plugin:
        return freq, freq * int(f.get("vx_samples", 20)) * int(f.get("vtheta_samples", 20)) * 17 * 4
    print(f"peso.py não conhece o controlador {plugin}", file=sys.stderr)
    sys.exit(3)


def costmap(p, qual):
    c = p[qual][qual]["ros__parameters"]
    lados = [c.get("width", 20), c.get("height", 20)]        # o global sem tamanho usa o do mapa: 20 m de referência
    if any(isinstance(x, float) for x in lados):
        nao(f"{qual}: width e height têm de ser inteiros, senão o Nav2 não sobe")
    return float(c["update_frequency"]) * lados[0] * lados[1] / float(c["resolution"]) ** 2


def main():
    antes = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
    try:
        with open(sys.argv[2], encoding="utf-8") as f:
            agora = yaml.safe_load(f)
        freq, ctl = controlador(agora)
        pesos = {"controlador": ctl, "costmap local": costmap(agora, "local_costmap"),
                 "costmap global": costmap(agora, "global_costmap"),
                 "amcl": agora["amcl"]["ros__parameters"]["max_particles"] * agora["amcl"]["ros__parameters"]["max_beams"]}
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError, ZeroDivisionError) as e:
        nao(f"o arquivo de parâmetros quebrou: {type(e).__name__} {e}")
    base = {"controlador": controlador(antes)[1], "costmap local": costmap(antes, "local_costmap"),
            "costmap global": costmap(antes, "global_costmap"),
            "amcl": antes["amcl"]["ros__parameters"]["max_particles"] * antes["amcl"]["ros__parameters"]["max_beams"]}
    rel = {k: 100 * pesos[k] / base[k] for k in base}
    print("peso em relação ao original: " + ", ".join(f"{k} {v:.0f}%" for k, v in rel.items()))
    for k, v in rel.items():
        if v > 100.5:
            nao(f"{k} ficou mais pesado ({v:.0f}%)")
    for k in ("controlador", "costmap local"):
        if rel[k] > 50:
            nao(f"{k} continua pesado ({rel[k]:.0f}% do original; o alvo é até 50%)")
    if freq < 5:
        nao(f"controller_frequency {freq:g} Hz é pouco para 0,4 m/s")
    novo = dict(folhas(agora))
    for caminho, valor in folhas(antes):
        if caminho[-1] in DO_ROBO and novo.get(caminho) != valor:
            nao(f"mudou o robô: {'.'.join(caminho)} era {valor} e virou {novo.get(caminho)}")


if __name__ == "__main__":
    main()
