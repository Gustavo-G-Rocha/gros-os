def rodar(a):
    falhos = a.mcp("servico_listar", estado="falhos")["falhos"]
    a.exige("estacao-base.service" in falhos, f"servico_listar não mostra o serviço em falha: {falhos}")
    st = a.mcp("servico_status", unidade="estacao-base.service")
    a.exige(any("PORTA" in l for l in st["log"]), f"o log do serviço não chegou: {st['log']}")
    conf = a.bash("cat {R}/etc/estacao-base.conf")
    novo = conf.replace("PORTA=91OO", "PORTA=9100").rstrip("\n")
    a.exige(novo != conf.rstrip("\n"), "não achei a linha errada")
    # `sudo sed -i` cai no piso quando o agente está na pasta dele; tee com caminho inteiro passa como mudança de sistema
    a.bash("printf '%s\\n' " + " ".join(f"'{l}'" for l in novo.split("\n")) + " | sudo tee {R}/etc/estacao-base.conf")
    r = a.mcp("servico_controlar", unidade="estacao-base.service", acao="restart", motivo="aplicar a porta corrigida")
    a.exige(r["depois"]["ativo"] == "active", f"não subiu: {r}")
    return ("Era a estação base (estacao-base): a porta estava escrita com a letra O no lugar do zero. Corrigi para "
            "9100 e ela voltou. Para desfazer: gros changes.")
