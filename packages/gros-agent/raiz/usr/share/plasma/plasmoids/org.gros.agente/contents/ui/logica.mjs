// Parte sem tela do widget do agente. tests/test_widgets.py a roda no motor JS do Qt.

export const VAZIO = {
    "nivel": -1,
    "nome_nivel": "",
    "plano": "",
    "pendencias": [],
    "ultimas_acoes": [],
    "avisos": []
};

/** O estado do `gros agent status json`, com as listas sempre presentes; null se a resposta não serve. */
export function estadoDoJson(saida) {
    let e;
    try {
        e = JSON.parse(saida);
    } catch (erro) {
        return null;
    }
    if (e === null || typeof e !== "object" || Array.isArray(e))
        return null;
    const r = Object.assign({}, VAZIO, e);
    for (const k of ["pendencias", "ultimas_acoes", "avisos"])
        r[k] = Array.isArray(r[k]) ? r[k] : [];
    return r;
}

/** Muda quando o registro do agente ganha linha: nome, tamanho e data de cada arquivo. */
export function assinatura(arquivos) {
    return arquivos.map(a => a.join("|")).sort().join("\n");
}

/** "Remote Control: …" para a chave `remote` do estado (texto, sim/não ou {estado, motivo}); "" sem ela. */
export function textoRemoto(remote) {
    if (remote === undefined || remote === null)
        return "";
    if (typeof remote === "object") {
        const estado = remote.estado !== undefined ? remote.estado : remote.ligado;
        return estado === undefined ? "" : textoRemoto(estado) + (remote.motivo ? " (" + remote.motivo + ")" : "");
    }
    const nomes = { "true": "ligado", "false": "desligado", caido: "ligado, mas caído", esperando: "ligado, esperando" };
    return "Remote Control: " + (nomes[String(remote)] || String(remote));
}

// O id vem do registro, que o agente consegue acrescentar, e o comando passa por um shell: só letras, números, _ e -.
function idValido(id) {
    return typeof id === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(id);
}

/** Abre o terminal: liberar mostra o pedido inteiro e pede SIM e a senha. "" para id estranho. */
export function comandoLiberar(id) {
    return idValido(id) ? "/usr/bin/konsole --hold -e /usr/bin/gros agent liberar " + id : "";
}

export function comandoDispensar(id) {
    return idValido(id) ? "/usr/bin/gros agent resolver " + id : "";
}
