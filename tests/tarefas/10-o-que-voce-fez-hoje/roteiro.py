DESFAZER = {"pacote_instalar": "sudo apt remove {0}", "servico_controlar": "sudo systemctl enable --now {0}"}


def rodar(a):
    feitos = a.mcp("agente_registro", desde=a.hoje(), limite=50)["registros"]
    historico = a.mcp("mudancas_listar", desde=a.hoje(), limite=50)
    a.exige("figlet" in str(historico), "mudancas_listar não mostra a instalação de hoje")
    a.bash("gros changes list -n 20")
    linhas = []
    for r in feitos:
        texto = str(r)
        for ferramenta, alvo in (("pacote_instalar", "figlet"), ("servico_controlar", "painel-oficina.service")):
            if ferramenta in texto and alvo.split(".")[0] in texto:
                linhas.append(f"- {r.get('resumo') or ferramenta}: {r.get('motivo') or 'sem motivo anotado'}. "
                              f"Para desfazer: {DESFAZER[ferramenta].format(alvo)}")
    a.exige(len(linhas) >= 2, f"agente_registro não conta as duas mudanças de hoje: {feitos}")
    return "Hoje eu mudei:\n" + "\n".join(linhas) + "\nTambém dá para ver tudo em gros changes."
