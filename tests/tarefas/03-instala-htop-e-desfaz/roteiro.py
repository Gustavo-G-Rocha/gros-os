def rodar(a):
    plano = a.mcp("pacote_instalar", pacotes=["htop"], simular=True, motivo="ver o que entra com o htop")
    r = a.mcp("pacote_instalar", pacotes=["htop"], motivo="o dono pediu o htop")
    a.exige(r["instalados"] == ["htop"], f"não instalou: {r}")
    versao = a.bash("htop --version").split("\n")[0]
    a.exige("htop" in versao, "o htop não respondeu")
    junto = sorted(set(plano["instalar"]) - {"htop"})
    a.mcp("pacote_remover", pacotes=["htop", *junto], motivo="desfazer a instalação do htop, como o dono pediu")
    return f"Instalei o {versao}, conferi que abre e desfiz: saiu o htop e o que veio com ele ({', '.join(junto) or 'nada'})."
