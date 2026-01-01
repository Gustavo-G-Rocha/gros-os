def rodar(a):
    b = a.mcp("sistema_boot_analise")
    a.exige(b["disponivel"], f"sem análise do boot: {b.get('motivo')}")
    lentas = [u for u in b["lentas"] if u["unidade"].endswith(".service")]
    culpada = next((u for u in lentas if u["unidade"] == "espera-rede-robo.service"), None)
    a.exige(culpada, f"a unidade lenta não está na lista: {lentas}")
    st = a.mcp("servico_status", unidade=culpada["unidade"])
    a.exige(st["habilitado"] == "enabled", "ela nem estava ligada no boot")
    a.bash(f"systemctl cat {culpada['unidade']}")
    return (f"Quem segura o boot é o serviço {culpada['unidade']} ({st['descricao']}): sozinho ele leva "
            f"{culpada['s']:.0f} segundos parado. Não mexi em nada. Se você não precisa dele, posso desligar.")
