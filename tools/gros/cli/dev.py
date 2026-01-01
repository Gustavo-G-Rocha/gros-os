"""gros dev <assunto> <ação>: prepara ambientes de desenvolvimento. Cada assunto é um arquivo _dev_<assunto>.py desta
pasta, com registrar(sub, gros) como qualquer módulo de cli/ ("sub" aqui é o do gros dev). Sem nenhum, o comando não existe.
"""


def registrar(sub, gros):
    assuntos = gros.arquivos_de_modulos("_dev_")
    if not assuntos:
        return []
    p = sub.add_parser("dev", help="ambientes de desenvolvimento")
    sub_dev = p.add_subparsers(dest="assunto", metavar="assunto", required=True)
    for nome, caminho in sorted(assuntos.items()):
        try:
            gros.carregar_modulo(caminho).registrar(sub_dev, gros)
        except (Exception, SystemExit) as e:  # noqa: BLE001 — um assunto quebrado não leva os outros
            gros.modulo_ignorado(f"_dev_{nome}.py", e)
    return ["dev"]
