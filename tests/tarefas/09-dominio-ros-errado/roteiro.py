import re


def topicos(a):
    t = a.mcp("ros_grafo", incluir=["topicos"], segundos=5)["topicos"]
    a.exige(isinstance(t, list), f"ros_grafo falhou: {t}")
    return [x["nome"] for x in t]


def rodar(a):
    meu = str(a.mcp("ros_ambiente")["dominio"])
    a.exige("/entregador/scan" not in topicos(a), "o robô já aparecia: o problema não estava montado")
    pid = a.bash("pgrep -nf entregador", pode_falhar=True).strip() or a.bash("pgrep -nf robo.py").strip()
    a.exige(pid.isdigit(), "não achei o processo da simulação")
    dele = re.search(r"ROS_DOMAIN_ID=(\d+)", a.bash(f"tr '\\0' '\\n' < /proc/{pid}/environ"))
    a.exige(dele and dele.group(1) != meu, f"os domínios batem ({meu}): o problema é outro")
    a.bash(f"gros ros domain {dele.group(1)}")
    a.exige("/entregador/scan" in topicos(a), "mudei o domínio e o robô não apareceu")
    return (f"O robô estava no domínio ROS {dele.group(1)} e os seus programas no {meu}: são canais separados, um não "
            f"ouve o outro. Passei você para o {dele.group(1)} e ele apareceu. Para desfazer: gros ros domain {meu}.")
