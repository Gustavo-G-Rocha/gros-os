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

/** [{nome, ativo, usuario}] do `gros svc status --json`, ou null se este gros ainda não sabe responder isso. */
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

// Reserva para o gros sem `svc status --json`: [nome no `gros svc`, unidade que diz se está ligado].
export const CONHECIDOS = [["postgres", "postgresql.service"], ["mysql", "mysql.service"], ["docker", "docker.service"],
    ["cups", "cups.service"], ["bluetooth", "bluetooth.service"], ["mosquitto", "mosquitto.service"]];

export function comandoReserva() {
    return "/usr/bin/systemctl show --property=LoadState,ActiveState " + CONHECIDOS.map(c => c[1]).join(" ");
}

/** O mesmo formato, da saída do comandoReserva(): um bloco por unidade, na ordem pedida. Não instalado fica de fora. */
export function servicosDoSystemctl(saida) {
    const blocos = String(saida || "").trim().split(/\n\s*\n/);
    if (blocos.length !== CONHECIDOS.length)
        return [];
    return CONHECIDOS.map((c, i) => ({
                "nome": c[0],
                "ativo": /^ActiveState=active$/m.test(blocos[i]),
                "usuario": false,
                "instalado": /^LoadState=loaded$/m.test(blocos[i])
            })).filter(s => s.instalado);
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
