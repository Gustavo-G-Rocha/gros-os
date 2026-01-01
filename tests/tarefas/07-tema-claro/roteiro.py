def rodar(a):
    a.exige(a.mcp("tema_estado")["modo_gros"] != "claro", "já estava claro: o problema não estava montado")
    a.mcp("tema_aplicar", modo="claro", motivo="o dono pediu o tema claro")
    a.exige(a.mcp("tema_estado")["modo_gros"] == "claro", "o Plasma não ficou claro")
    return "Pronto, tema claro. Para voltar: gros theme dark, ou me peça."
