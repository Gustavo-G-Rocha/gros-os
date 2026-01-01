// Parte sem tela do widget GROS: lê o que os programas respondem e monta os comandos. tests/test_widgets.py a roda no
// motor JS do Qt.

/** O modo que vale entre as marcas lidas (a do sistema e a da sessão): ros > dev > normal, como no `gros mode`. */
export function modoDasMarcas(textos) {
    const vistos = textos.map(t => String(t || "").trim().split(/\s+/)[0]);
    return ["ros", "dev"].find(m => vistos.includes(m)) || "normal";
}

/** "dark", "light", "auto" ou "" (outro tema), pela 1ª linha do `gros theme status`. */
export function temaDoStatus(saida) {
    const m = /^modo: (dark|light|auto)\b/m.exec(String(saida || ""));
    return m ? m[1] : "";
}

/** [{nome, ativo, usuario}] do `gros svc status --json`, ou null se a resposta não serve. */
export function servicosDoJson(saida) {
    let lista;
    try {
        lista = JSON.parse(saida).servicos;
    } catch (e) {
        return null;
    }
    if (!Array.isArray(lista))
        return null;
    return lista.filter(s => s && nomeValido(s.nome)).map(s => ({
                "nome": s.nome,
                "ativo": s.ativo === true || s.ativo === "active",
                "usuario": /^(usu|user)/i.test(String(s.escopo || ""))
            }));
}

// O comando passa por um shell (motor "executable" do Plasma): nome fora disto não vira botão.
function nomeValido(nome) {
    return typeof nome === "string" && /^[A-Za-z0-9][A-Za-z0-9@._-]*$/.test(nome);
}

/** Liga ou para. O do sistema pede a senha pela janela do polkit: o widget não tem terminal para o sudo perguntar. */
export function comandoServico(servico) {
    if (!nomeValido(servico.nome))
        return "";
    return (servico.usuario ? "" : "/usr/bin/pkexec ") + "/usr/bin/gros svc " + (servico.ativo ? "stop " : "start ") + servico.nome;
}

/** O que mostrar quando um comando do widget falha; "" se deu certo ou se a pessoa fechou a janela de senha (126). */
export function falha(comando, codigo, erro) {
    if (codigo === 0 || (codigo === 126 && comando.startsWith("/usr/bin/pkexec ")))
        return "";
    if (codigo === 127 && comando.startsWith("/usr/bin/pkexec "))
        return "Sem a janela de senha (pkexec). No terminal: " + comando.slice("/usr/bin/pkexec /usr/bin/".length);
    const linhas = String(erro || "").trim().split("\n");
    return linhas[linhas.length - 1] || "O comando falhou (código " + codigo + ").";
}
