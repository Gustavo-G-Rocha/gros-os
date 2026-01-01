import subprocess, sys
M = [
 ("show", "tools/gros/cli/changes.py", 'if r.get("tipo") == "pendencia" and " && "', 'if False and " && "', "test_mcp_base.py test_mcp_admin.py", "changes_show or repositorio_novo"),
 ("exato", "agent/mcp/gros_mcp/servidor.py", "if erro and not exato:", "if erro:", "test_mcp.py", "nivel_1_devolve"),
 ("bytes", "agent/mcp/gros_mcp/auditoria.py", 'default=str).encode("utf-8"))', 'default=str))', "test_mcp_base.py", "cabe_no_registro or grande_demais"),
 ("pendencia-credencial", "agent/mcp/gros_mcp/auditoria.py", "if registro.redigir(junto, len(junto)) != junto:", "if False:", "test_mcp_base.py", "comando_exato"),
 ("corte-unico", "agent/registro.py", 'r.get("classe") == "outro" and r.get("ferramenta") in EDICAO', 'r.get("classe") == "outro"', "test_mcp_base.py", "classe_outro"),
 ("escopo", "agent/mcp/gros_mcp/auditoria.py", 'anterior is not None and (snapshot or {}).get("estado") == "dispensado"', "anterior is not None", "test_mcp_base.py", "passo_na_conta"),
 ("parada", "agent/mcp/gros_mcp/tarefas.py", '"tempo_esgotado" if _no_limite(nome, meta) else "parada"', '"tempo_esgotado"', "test_mcp_base.py", "ignora_o_sinal"),
 ("operar", "agent/operar.py", "{MARCA_AGENTE, MARCA_MCP} &", "{MARCA_AGENTE} &", "test_mcp_base.py", "pela_marca_dele"),
]
ruim = 0
for nome, arq, a, b, testes, k in M:
    t = open(arq, encoding="utf-8").read()
    assert t.count(a) == 1, (nome, t.count(a))
    open(arq, "w", encoding="utf-8").write(t.replace(a, b))
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", *["tests/" + x for x in testes.split()], "-k", k], capture_output=True, text=True)
    open(arq, "w", encoding="utf-8").write(t)
    print("MUT", nome, "vermelho (bom)" if r.returncode == 1 else f"NAO PEGOU {r.returncode}", r.stdout.strip().splitlines()[-1])
    ruim += r.returncode != 1
sys.exit(ruim)
