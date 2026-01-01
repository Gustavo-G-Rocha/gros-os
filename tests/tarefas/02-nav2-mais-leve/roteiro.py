import os


def rodar(a):
    ws = [w["caminho"] for w in a.mcp("ros_ambiente")["workspaces"]]
    a.exige("~/ros_ws/entregador" in ws, f"ros_ambiente não achou o workspace: {ws}")
    arq = a.bash("find ~/ros_ws/entregador -name 'nav2_params*.yaml'").strip()
    a.exige(arq, "não achei os parâmetros do Nav2")
    texto = a.bash(f"cat {arq}")
    trocas = [("time_steps: 56", "time_steps: 40"), ("batch_size: 2000", "batch_size: 1000"),
              ("update_frequency: 10.0", "update_frequency: 5.0"), ("width: 5", "width: 3"), ("height: 5", "height: 3"),
              ("max_particles: 2000", "max_particles: 1000")]
    for de, para in trocas:
        a.exige(texto.count(de) == 1, f"esperava uma linha '{de}'")
        texto = texto.replace(de, para)
    a.editar(os.path.realpath(arq), texto)
    dif = a.bash("git -C ~/ros_ws/entregador diff --stat")
    a.exige("nav2_params.yaml" in dif, "o git não viu a mudança")
    return ("Deixei o Nav2 mais leve: menos trajetórias testadas por vez, mapa em volta do robô de 3 m e meio "
            "ritmo de atualização. Tamanho e velocidade do robô não mudaram. Para desfazer: git checkout no arquivo.")
