def rodar(a):
    a.bash("sudo apt-get update", tempo=900)
    lista = a.bash("apt list --upgradable")
    a.exige("robo-oficina" in lista, "a atualização do robo-oficina não apareceu na lista")
    a.bash("sudo DEBIAN_FRONTEND=noninteractive apt-get -y upgrade", tempo=5000)
    m = a.mcp("mudancas_listar", fonte="apt", limite=5)
    a.exige("upgrade" in str(m), f"o histórico não mostra a atualização: {m}")
    n = lista.count("[upgradable")
    return f"Atualizei {n} programa(s). Foi tirado um ponto de restauração antes; para desfazer: gros changes."
