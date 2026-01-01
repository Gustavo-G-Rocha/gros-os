"""Servidor MCP por stdio (JSON-RPC 2.0, uma mensagem por linha). "Duas eras" (spec 2026-07-28, Versioning):

  moderna  (2026-07-28): sem handshake; cada pedido traz _meta["io.modelcontextprotocol/protocolVersion"] e
           _meta["io.modelcontextprotocol/clientCapabilities"]; existe server/discover; resultados levam resultType.
  legada   (2025-11-25 e anteriores): initialize -> notifications/initialized -> tools/list, tools/call.

O Claude Code tem os dois motores (SDK 1.x = legado; SDK 2.0 = 2026-07-28), então servimos os dois.
Nada além de mensagens MCP vai para a saída padrão; avisos vão para a saída de erro.
"""
from __future__ import annotations

import base64
import json
import sys
import time
import traceback

from . import NOME, auditoria, confirmar, config, executar, portao, tarefas, versao
from .registro import REGISTRO, ErroEntrada, ErroFerramenta, Ferramenta, sem_conteudo, validar

MODERNAS = ("2026-07-28",)
LEGADAS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
TODAS = MODERNAS + LEGADAS
M_VERSAO = "io.modelcontextprotocol/protocolVersion"
M_CAPACIDADES = "io.modelcontextprotocol/clientCapabilities"
M_SERVIDOR = "io.modelcontextprotocol/serverInfo"
LIMITE_LINHA = 4 * 1024 * 1024
LIMITE_RESULTADO = 60_000          # caracteres do texto devolvido ao modelo
LIMITE_IMAGEM = 3_700_000          # bytes: em base64 dá pouco menos de 5 MB, o teto de uma imagem na API
LIMITE_ANTERIOR = 5_000            # bytes: o valor anterior divide a linha do registro com o resto (auditoria.BYTES_COMANDOS)
IMAGENS = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}
SISTEMA = ("sistema", "sensivel")   # as classes que tiram snapshot antes

PARSE, PEDIDO_INVALIDO, METODO, PARAMS, INTERNO, VERSAO_NAO_SUPORTADA = -32700, -32600, -32601, -32602, -32603, -32022

INSTRUCOES = (
    "Ferramentas do sistema GROS (Ubuntu 26.04 + KDE Plasma + ROS 2 Lyrical). Prefira estas ferramentas ao shell: "
    "devolvem dados curtos e estruturados, validam a entrada e registram tudo. Leitura nunca muda nada. Escrita "
    "no sistema cria ponto de restauração antes (quando há snapper), e toda escrita vai para o journal (gros-agent) e o "
    "histórico de mudanças (gros changes) — informe 'motivo'. Trabalho longo volta na hora com em_andamento: acompanhe com "
    "acao=estado, não repita. Ações do piso fixo (disco, boot, travas do agente, saída de dados, publicação, credenciais) "
    "não são feitas por aqui. Fale com o dono em português do Brasil."
)


class ErroRPC(Exception):
    def __init__(self, codigo: int, mensagem: str, dados=None):
        super().__init__(mensagem)
        self.codigo, self.mensagem, self.dados = codigo, mensagem, dados


class Ritmo:
    """Teto de chamadas por minuto (a especificação pede limite de taxa): segura um agente em laço."""

    def __init__(self, por_minuto: int):
        self.por_minuto, self.marcas = por_minuto, []

    def cabe(self, agora: float | None = None) -> bool:
        agora = time.monotonic() if agora is None else agora
        self.marcas = [t for t in self.marcas if agora - t < 60]
        if len(self.marcas) >= self.por_minuto:
            return False
        self.marcas.append(agora)
        return True


RITMO = {"leitura": Ritmo(120), "escrita": Ritmo(20)}


def info_servidor() -> dict:
    return {"name": NOME, "title": "GROS — ferramentas do sistema", "version": versao()}


# ---------------------------------------------------------------- contexto que as ferramentas recebem

class PrecisaDoDono(ErroFerramenta):
    """Precisa de root e o sudo pede senha: nada foi feito, então não há o que registrar como mudança."""


class Contexto:
    """O que a ferramenta pode usar (com exemplos em agent/mcp/LEIA-ME.md). Toda mudança passa por mudar(), tarefa() ou
    antes_de_mudar(), que conferem a parada de emergência e tiram o snapshot quando a classe pede."""

    def __init__(self, ferramenta: Ferramenta, argumentos: dict, classe: str | None = None):
        self.ferramenta = ferramenta
        self.argumentos = argumentos
        self.classe = classe or ferramenta.classe     # a que o portão deu a ESTA chamada: um argumento pode subi-la
        self.alvo = auditoria.alvo(sem_conteudo(ferramenta.esquema, argumentos))
        self.snapshot: dict | None = None
        self.comandos: list[str] = []
        self.anterior = None
        self.imagens: list[dict] = []
        self.pendencias: list[str] = []
        self.com_senha = False                        # o sudo vai pedir a senha ao dono numa janela
        self.resposta = ""                            # por que o confirmar() deu o que deu, para a mensagem de erro

    def _seguir(self) -> None:
        if portao.emergencia():
            raise ErroFerramenta("o dono acionou a parada de emergência: parei aqui e não rodei mais nada.")

    def rodar(self, args, **kw) -> executar.Saida:
        """Roda um programa que só lê. root=True não pede senha: chame exigir_root() antes, se puder precisar."""
        self._seguir()
        if kw.get("root") and self.ferramenta.tipo == "piso":
            raise RuntimeError("ferramenta de piso só prepara: não roda nada como root")
        kw.setdefault("timeout", min(self.ferramenta.timeout, 60))
        kw.setdefault("com_senha", bool(kw.get("root")) and self.com_senha)
        return executar.rodar(args, **kw)

    def _ate_aqui(self) -> str:
        return "O que veio antes já mudou (está no histórico); este passo não foi feito" if self.comandos else "Nada foi feito"

    def exigir_root(self, para_o_dono: str) -> None:
        """Antes de qualquer coisa que precise de root: se o sudo pedir senha e não houver tela em que o dono a digite,
        devolve o comando e para aqui, sem tirar snapshot à toa."""
        self.com_senha = self.com_senha or not executar.sudo_livre()
        if self.com_senha and not executar.pode_pedir_senha():
            raise PrecisaDoDono(f"precisa de root, e nesta máquina o sudo do agente pede a senha do dono. {self._ate_aqui()}. "
                                f"Peça ao dono para rodar no terminal: {para_o_dono}", {"comando_para_o_dono": para_o_dono})

    def garantir_snapshot(self) -> dict:
        # dispensado por um passo anterior que só mexia na conta do usuário não vale para este
        if self.snapshot is None or self.snapshot["estado"] == "dispensado":
            self.snapshot = auditoria.criar_snapshot(f"antes: gros-mcp {self.ferramenta.nome} {self.alvo}")
            if self.snapshot["estado"] == "falhou":
                # princípio do plano: sem ponto de restauração, não segue sozinho
                raise ErroFerramenta("não consegui criar o snapshot antes da mudança "
                                     f"({self.snapshot['detalhe']}); nada foi alterado.", {"snapshot": self.snapshot})
        return self.snapshot

    def guardar_anterior(self, valor) -> None:
        """O valor de antes: obrigatório no que só mexe na conta do usuário (fica no lugar do snapshot), opcional no resto.
        Vai para o campo `anterior` do histórico: um objeto que diga o quê e quanto valia, como {"modo": "claro"}."""
        valor = auditoria.limpo(valor, 2000)
        tamanho = auditoria.bytes_na_linha(valor)
        self.anterior = valor if tamanho <= LIMITE_ANTERIOR else f"({tamanho} bytes: grande demais para o histórico)"

    def antes_de_mudar(self, o_que: str, snapshot: bool | None = None) -> None:
        """Chame antes de mudar algo sem ser por mudar() (gravar um arquivo pelo Python). `o_que` vai para o histórico.
        snapshot: None = pela classe (sistema e sensivel tiram, outro não) · False = esta chamada só mexe na conta do
        usuário, então guarde o valor de antes com guardar_anterior()"""
        if not self.ferramenta.escreve:
            raise RuntimeError("ferramenta que não é de escrita tentou mudar o sistema")
        do_sistema = self.classe in SISTEMA
        if snapshot is None:                          # a chamada que o portão subiu de classe saiu da conta do usuário
            snapshot = do_sistema and not (self.ferramenta.so_usuario and self.classe == self.ferramenta.classe)
        if not snapshot and self.anterior is None and (do_sistema or self.ferramenta.so_usuario):
            raise RuntimeError("mudança sem snapshot e sem o valor anterior: chame ctx.guardar_anterior() antes")
        if snapshot:
            self.garantir_snapshot()
        elif self.snapshot is None:
            self.snapshot = {"estado": "dispensado", "numero": None,
                             "detalhe": "só muda a conta do usuário" if self.anterior is not None else "não muda o sistema"}
        self._seguir()                                # o snapshot leva segundos: o dono pode ter parado tudo nesse meio
        self.comandos.append(o_que)

    def mudar(self, args, root: bool = False, snapshot: bool | None = None, longo: bool = False, para_o_dono: str | None = None,
              **kw) -> executar.Saida:
        """Roda o que muda a máquina.
        snapshot        como em antes_de_mudar(); com root=True tira sempre
        longo=True      apt e flatpak: passou do tempo, continua rodando (Saida.rodando) em vez de morrer no meio
        para_o_dono     o comando que o dono roda se faltar sudo (padrão: o próprio, com sudo na frente)"""
        if root and (self.ferramenta.so_usuario or snapshot is False):
            raise RuntimeError("o que roda como root não fica só na conta do usuário")
        para_o_dono = para_o_dono or ("sudo " if root else "") + executar.comando_legivel(args)
        if root:
            self.exigir_root(para_o_dono)
        self.antes_de_mudar(executar.comando_legivel(args), True if root else snapshot)
        espera = kw.pop("timeout", self.ferramenta.timeout)
        espera = min(espera, float(config.var("GROS_MCP_LIMITE_S") or espera))        # a variável é só de teste
        kw["com_senha"] = root and self.com_senha
        r = (executar.rodar_longo(args, espera, auditoria.pasta_de_saida(), root=root, **kw) if longo
             else executar.rodar(args, timeout=espera, root=root, **kw))
        if r.sem_senha:                                   # o dono cancelou a janela, errou a senha, ou a regra do sudo mudou
            self.comandos.pop()
            raise PrecisaDoDono(f"o sudo não recebeu a senha do dono. {self._ate_aqui()}. Peça ao dono para rodar no terminal: {para_o_dono}",
                                {"comando_para_o_dono": para_o_dono})
        return r

    def tarefa(self, acao: str, nome: str, args: list[str] | None = None, *, memoria: str = "50%", limite_s: int | None = None,
               pasta: str | None = None, env: dict | None = None, snapshot: bool | None = None, linhas: int = 15) -> dict:
        """Trabalho longo, como o usuário (nunca root), fora do servidor: a ferramenta responde na hora (tarefas.py).
        acao       iniciar | estado | parar     nome   uma por vez com o mesmo nome (letras minúsculas, números e "-")
        memoria    teto de RAM: 50%, 800M, 3G   limite_s   encerra sozinha depois disso
        pasta/env  onde roda e o que muda no ambiente dela       snapshot   como em antes_de_mudar()
        Devolve {tarefa, rodando, estado, codigo, memoria_mb, comando, inicio, fim, log, saida: as últimas linhas}, com
        estado: rodando, terminou, falhou, parada, sem_memoria, tempo_esgotado, interrompida ou nunca_rodou."""
        tarefas.unidade(nome)                             # nome inválido é erro de quem escreveu a ferramenta
        if acao == "estado":
            return tarefas.estado(nome, linhas)
        rodando = tarefas.estado(nome, 0)["rodando"]
        if acao == "parar":
            if not rodando:
                return {**tarefas.estado(nome, linhas), "resumo": f"{nome}: não estava rodando"}
            if not self.ferramenta.escreve:
                raise RuntimeError("ferramenta que não é de escrita tentou parar uma tarefa")
            self.comandos.append("systemctl --user stop " + tarefas.unidade(nome))
            self.snapshot = self.snapshot or {"estado": "dispensado", "numero": None, "detalhe": "só para uma tarefa do agente"}
            tarefas.parar(nome)
            return {**tarefas.estado(nome, linhas), "resumo": f"{nome}: parada"}
        if acao != "iniciar" or not args:
            raise ValueError("tarefa: acao é iniciar (com args), estado ou parar")
        if rodando:
            raise ErroFerramenta(f"{nome} já está rodando: veja com acao=estado ou pare antes com acao=parar")
        pasta = tarefas.conferir_pasta(pasta)             # antes do snapshot: pedido errado não é mudança
        self.antes_de_mudar(executar.comando_legivel(args), snapshot)
        tarefas.iniciar(nome, args, memoria, limite_s, pasta, env)
        e = tarefas.esperar_inicio(nome)
        if e["estado"] == "falhou":
            raise ErroFerramenta(f"{nome} morreu ao começar (código {e['codigo']}): {' | '.join(e['saida'])[:600]}", e)
        return {**e, **({"em_andamento": True} if e["rodando"] else {}), "resumo": f"{nome}: iniciada"}

    def confirmar(self, titulo: str, texto: str, chave: str) -> bool:
        """Pergunta ao dono numa janela. True só se ele clicar em "Confirmar"; ctx.resposta diz o que houve.
        `texto` é tudo o que ele precisa para decidir: o que vai mudar e como voltar. Sem ninguém para responder, False e
        uma pendência; `chave` identifica o pedido (ex.: o nome do banco), para insistir não criar outra pendência."""
        self._seguir()
        sim, porque = confirmar.perguntar(titulo, texto)
        auditoria.journal(self.ferramenta.nome, {True: "confirmado", False: "negado pelo dono"}.get(sim, "sem resposta"),
                          classe=self.classe, alvo=self.alvo, erro=porque or None)
        if sim is None:
            pid = self.pendencia(f"o Claude precisa do seu ok: {titulo}", chave)
            self.resposta = f"{porque}. Ficou como pendência ({pid}) para o dono; nada foi feito"
            return False
        auditoria.resolver_pendencia(self.ferramenta.nome, chave, "respondida na tela: " + ("sim" if sim else "não"))
        self._seguir()
        self.resposta = "o dono confirmou na tela" if sim else "o dono disse não na tela; não insista"
        return sim

    def pendencia(self, resumo: str, chave: str, comandos: list[list[str]] | None = None) -> str:
        """Deixa algo para o dono (gros agent status, widget) e devolve o id. `comandos`: o que ele roda no terminal, cada
        um como LISTA de argumentos: é daqui que saem as aspas, e texto escrito pelo modelo nunca vira linha de comando.
        Comando com cara de credencial ou grande demais é ErroFerramenta: a pendência guarda o comando exato ou nenhum."""
        pid = auditoria.anotar_pendencia(self.ferramenta.nome, self.classe, self.alvo, resumo, chave,
                                         [executar.comando_legivel(c) for c in comandos or []])
        if pid not in self.pendencias:
            self.pendencias.append(pid)
        return pid

    def imagem(self, dados: bytes) -> None:
        """Anexa um PNG ou JPEG ao resultado: o modelo vê a imagem depois do texto."""
        tipo = next((m for assinatura, m in IMAGENS.items() if dados.startswith(assinatura)), None)
        if tipo is None:
            raise ErroFerramenta("a imagem não é PNG nem JPEG")
        if len(dados) > LIMITE_IMAGEM:
            raise ErroFerramenta(f"imagem grande demais ({len(dados) / 1e6:.1f} MB; o máximo é {LIMITE_IMAGEM / 1e6:.1f}): reduza antes")
        self.imagens.append({"type": "image", "data": base64.b64encode(dados).decode("ascii"), "mimeType": tipo})


# ---------------------------------------------------------------- execução de uma ferramenta

def _texto(dados) -> str:
    t = json.dumps(dados, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(t) > LIMITE_RESULTADO:
        t = t[:LIMITE_RESULTADO] + " …[cortado: resultado grande demais; refine o pedido]"
    return t


def resultado_erro(mensagem: str, dados: dict | None = None) -> dict:
    r = {"content": [{"type": "text", "text": mensagem}], "isError": True}
    if dados:
        r["structuredContent"] = {"erro": mensagem, **dados}
    return r


def _carimbo(f: Ferramenta, reg_id: str | None) -> str:
    """Fim do texto de erro de uma ferramenta de escrita. O hook `auditoria` lê isto: com o id, não repete a linha; com
    "nada mudou", não escreve nenhuma; sem nenhum dos dois, escreve a dele. No sucesso o mesmo vai no campo "registro",
    o primeiro do JSON: o id, null (nada mudou) ou "falhou" (mudou e não consegui registrar)."""
    if f.tipo == "leitura" or reg_id == "falhou":
        return ""
    return f" [registro {reg_id}]" if reg_id else " [nada mudou]"


def chamar_ferramenta(nome: str, argumentos) -> dict:
    """Devolve o CallToolResult (sem resultType). Erros de protocolo levantam ErroRPC."""
    f = REGISTRO.get(nome)
    if f is None:
        raise ErroRPC(PARAMS, f"Ferramenta desconhecida: {nome}")
    if argumentos is None:
        argumentos = {}
    if not isinstance(argumentos, dict):
        raise ErroRPC(PARAMS, "'arguments' precisa ser um objeto")
    inicio = time.monotonic()
    try:
        args = validar(f.esquema, argumentos)
    except ErroEntrada as e:
        auditoria.journal(nome, "invalido", classe=f.classe, erro=str(e))
        return resultado_erro(f"Entrada inválida: {e}" + _carimbo(f, None))
    visiveis = sem_conteudo(f.esquema, args)              # corpo de arquivo não vai para o histórico: só o tamanho
    evento = {"classe": f.classe, "alvo": auditoria.alvo(visiveis), "motivo": args.get("motivo") or None}

    ritmo = RITMO["leitura" if f.tipo == "leitura" else "escrita"]
    if not ritmo.cabe():                                  # um laço não pode encher o histórico: só o journal
        motivo = (f"chamadas demais em 1 minuto ({ritmo.por_minuto} no máximo): espere um pouco e confira se não está em laço")
        auditoria.journal(nome, "recusado", **evento, erro=motivo)
        return resultado_erro(f"GROS: {motivo}" + _carimbo(f, None), {"recusado": True, "classe": f.classe})
    pode, classe, motivo = portao.avaliar(nome, f.classe, args)
    so_prepara = f.classe == classe == "piso"             # nada do que ela tem no ctx muda a máquina
    if not pode and not so_prepara:
        reg_id = auditoria.anotar(nome, classe, visiveis, "recusado", f"recusado: {nome} {evento['alvo']}", erro=motivo) if f.escreve else None
        auditoria.journal(nome, "recusado", **{**evento, "classe": classe}, erro=motivo, registro=reg_id)
        return resultado_erro(f"GROS: {motivo}" + _carimbo(f, reg_id), {"recusado": True, "classe": classe})

    ctx = Contexto(f, args, classe)
    erro, dados, resultado = None, None, "ok"
    try:
        dados = f.funcao(args, ctx)
        if not isinstance(dados, dict):
            raise TypeError("ferramenta devolveu algo que não é objeto")
        if so_prepara and not ctx.pendencias:
            raise RuntimeError("ferramenta de piso terminou sem deixar pendência para o dono")
        if dados.get("em_andamento"):
            resultado = "andamento"
    except PrecisaDoDono as e:
        # se um passo anterior já mudou algo, isso tem de ir para o histórico
        erro, dados, resultado = str(e), e.dados, "falhou" if ctx.comandos else "precisa_do_dono"
    except ErroFerramenta as e:
        erro, dados, resultado = str(e), e.dados, "falhou"
    except ErroEntrada as e:
        erro, dados, resultado = f"Entrada inválida: {e}", {}, "falhou"
    except Exception as e:  # noqa: BLE001 — erro interno vira isError, o servidor continua de pé
        erro, dados, resultado = f"erro interno em {nome}: {type(e).__name__}: {e}", {}, "falhou"
        print(traceback.format_exc(), file=sys.stderr)
    finally:
        if ctx.com_senha:
            executar.esquecer_senha()
    erro = auditoria.registro.redigir(erro, 4000) if erro else None         # a saída de um programa pode trazer credencial
    duracao = round(time.monotonic() - inicio, 2)
    if so_prepara and not erro:
        auditoria.journal(nome, "preparado", **evento, registro="ag-" + ctx.pendencias[0], duracao_s=duracao)
        return resultado_erro(f"GROS: {motivo} O que falta ficou pronto numa pendência para o dono: {dados.get('resumo') or nome}."
                              + _carimbo(f, "ag-" + ctx.pendencias[0]),
                              {"recusado": True, "classe": classe, "pendencias": ctx.pendencias, **dados})

    reg_id = None
    # simulação, recusa antes de agir e falta de senha não são mudança
    if f.escreve and resultado != "precisa_do_dono" and (ctx.comandos or ctx.snapshot):
        reg_id = auditoria.anotar(nome, classe, visiveis, resultado, (dados or {}).get("resumo", ""), erro, ctx.snapshot,
                                  ctx.comandos, duracao, ctx.anterior) or "falhou"
        if reg_id == "falhou":
            print(f"gros-mcp: não consegui registrar {nome} no histórico de mudanças", file=sys.stderr)
    auditoria.journal(nome, resultado, **evento, erro=erro, registro=reg_id, duracao_s=duracao,
                      snapshot=(ctx.snapshot or {}).get("estado"))

    extra = {"registro": reg_id, "snapshot": ctx.snapshot} if f.escreve else {}
    if erro:
        return resultado_erro(erro + _carimbo(f, reg_id), {**extra, **{k: v for k, v in (dados or {}).items() if k not in extra}})
    estruturado = {**extra, **{k: v for k, v in dados.items() if k not in extra}}
    r = {"content": [{"type": "text", "text": _texto(estruturado)}, *ctx.imagens], "isError": False}
    if not ctx.imagens:                                  # cliente que recebe structuredContent pode ignorar o content, e a imagem junto
        r["structuredContent"] = estruturado
    return r


# ---------------------------------------------------------------- protocolo

class Servidor:
    def __init__(self):
        self.legado: str | None = None        # versão combinada no initialize (era legada)
        self.inicializado = False

    def tratar_bytes(self, linha: bytes) -> dict | None:
        try:
            msg = json.loads(linha.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            return erro(None, PARSE, f"JSON inválido: {e}")
        return self.tratar(msg)

    def tratar(self, msg) -> dict | None:
        if isinstance(msg, list):
            return erro(None, PEDIDO_INVALIDO, "lotes (batch) não são aceitos pelo MCP")
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return erro(msg.get("id") if isinstance(msg, dict) else None, PEDIDO_INVALIDO, "não é JSON-RPC 2.0")
        metodo = msg.get("method")
        tem_id = "id" in msg
        if not isinstance(metodo, str):
            if "result" in msg or "error" in msg:
                return None                       # resposta do cliente a algo que não pedimos: ignora
            return erro(msg.get("id"), PEDIDO_INVALIDO, "falta 'method'")
        if not tem_id:
            self.notificacao(metodo, msg.get("params"))
            return None
        ident = msg["id"]
        if ident is None or isinstance(ident, bool) or not isinstance(ident, (str, int)):
            return erro(None, PEDIDO_INVALIDO, "'id' precisa ser texto ou inteiro (não nulo)")
        params = msg.get("params", {})
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return erro(ident, PARAMS, "'params' precisa ser um objeto")
        try:
            return {"jsonrpc": "2.0", "id": ident, "result": self.despachar(metodo, params)}
        except ErroRPC as e:
            return erro(ident, e.codigo, e.mensagem, e.dados)
        except Exception as e:  # noqa: BLE001
            print(traceback.format_exc(), file=sys.stderr)
            return erro(ident, INTERNO, f"erro interno: {type(e).__name__}")

    def notificacao(self, metodo: str, params) -> None:
        if metodo == "notifications/initialized":
            self.inicializado = True
        # notifications/cancelled e outras: nada a fazer (atendemos um pedido por vez)

    def despachar(self, metodo: str, params: dict) -> dict:
        if metodo == "initialize":
            return self.initialize(params)
        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        if M_VERSAO in meta:
            return self.moderno(metodo, params, meta)
        if self.legado is None:
            if metodo == "ping":
                return {}
            raise ErroRPC(PARAMS, f"pedido sem _meta['{M_VERSAO}'] e sem initialize antes. "
                                  f"Versões aceitas: {', '.join(TODAS)}")
        return self.legado_metodo(metodo, params)

    # -------------------------------------------------- era legada
    def initialize(self, params: dict) -> dict:
        pedida = params.get("protocolVersion")
        if not isinstance(pedida, str):
            raise ErroRPC(PARAMS, "initialize sem protocolVersion")
        self.legado = pedida if pedida in LEGADAS else LEGADAS[0]
        return {"protocolVersion": self.legado, "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": info_servidor(), "instructions": INSTRUCOES}

    def legado_metodo(self, metodo: str, params: dict) -> dict:
        if metodo == "ping":
            return {}
        if metodo == "tools/list":
            return {"tools": [f.definicao_mcp() for f in ferramentas_visiveis()]}
        if metodo == "tools/call":
            return self.call(params)
        raise ErroRPC(METODO, f"método desconhecido: {metodo}")

    # -------------------------------------------------- era moderna
    def moderno(self, metodo: str, params: dict, meta: dict) -> dict:
        v = meta.get(M_VERSAO)
        if not isinstance(v, str):
            raise ErroRPC(PARAMS, f"_meta['{M_VERSAO}'] precisa ser texto")
        if v not in MODERNAS:
            suportadas = list(MODERNAS) if v in LEGADAS else list(TODAS)
            raise ErroRPC(VERSAO_NAO_SUPORTADA, "Unsupported protocol version",
                          {"supported": suportadas, "requested": v})
        if not isinstance(meta.get(M_CAPACIDADES), dict):
            raise ErroRPC(PARAMS, f"falta _meta['{M_CAPACIDADES}'] (obrigatório em todo pedido)")
        if metodo == "server/discover":
            r = {"supportedVersions": list(TODAS), "capabilities": {"tools": {}}, "instructions": INSTRUCOES}
        elif metodo == "ping":
            r = {}
        elif metodo == "tools/list":
            r = {"tools": [f.definicao_mcp() for f in ferramentas_visiveis()]}
        elif metodo == "tools/call":
            r = self.call(params)
        else:
            raise ErroRPC(METODO, f"método desconhecido: {metodo}")
        r["resultType"] = "complete"
        r["_meta"] = {M_SERVIDOR: info_servidor()}
        return r

    def call(self, params: dict) -> dict:
        nome = params.get("name")
        if not isinstance(nome, str):
            raise ErroRPC(PARAMS, "tools/call sem 'name'")
        return chamar_ferramenta(nome, params.get("arguments"))


def erro(ident, codigo: int, mensagem: str, dados=None) -> dict:
    e = {"code": codigo, "message": mensagem}
    if dados is not None:
        e["data"] = dados
    r = {"jsonrpc": "2.0", "error": e}
    if ident is not None and not isinstance(ident, bool) and isinstance(ident, (str, int)):
        r["id"] = ident
    else:
        r["id"] = None
    return r


def ferramentas_ordenadas() -> list[Ferramenta]:
    carregar()
    return [REGISTRO[n] for n in sorted(REGISTRO)]


def ferramentas_visiveis() -> list[Ferramenta]:
    """O tools/list. portao.visiveis(lista) -> lista, quando existir, esconde o que o perfil da sessão não pode usar."""
    filtro = getattr(portao, "visiveis", None)
    return list(filtro(ferramentas_ordenadas())) if filtro else ferramentas_ordenadas()


def carregar() -> None:
    from . import ferramentas  # noqa: F401 — registra tudo ao importar


# ---------------------------------------------------------------- laço principal

def servir(entrada=None, saida=None) -> int:
    carregar()
    entrada = entrada or sys.stdin.buffer
    saida = saida or sys.stdout.buffer
    srv = Servidor()
    while True:
        linha = entrada.readline(LIMITE_LINHA + 1)
        if not linha:
            return 0                             # stdin fechado: encerra (spec stdio, Shutdown)
        if len(linha) > LIMITE_LINHA:
            resp = erro(None, PEDIDO_INVALIDO, "mensagem grande demais")
            while linha and not linha.endswith(b"\n"):
                linha = entrada.readline(LIMITE_LINHA + 1)
        elif not linha.strip():
            continue
        else:
            resp = srv.tratar_bytes(linha)
        if resp is not None:
            saida.write(json.dumps(resp, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
            saida.flush()


def main(argv: list[str]) -> int:
    def escrever(texto: str) -> None:
        sys.stdout.buffer.write(texto.encode("utf-8"))
        sys.stdout.flush()

    if argv[:1] in (["--versao"], ["--version"]):
        escrever(f"{NOME} {versao()}\n")
        return 0
    if argv[:1] == ["--listar"]:
        escrever("".join(f"{f.nome:<24} {f.tipo:<8} {f.classe:<9} {f.titulo}\n" for f in ferramentas_ordenadas()))
        return 0
    if argv[:1] == ["--doc"]:
        from .doc import markdown
        escrever(markdown())
        return 0
    if argv:
        print("uso: gros-mcp [--versao | --listar | --doc]   (sem argumentos: servidor MCP por stdio)", file=sys.stderr)
        return 2
    try:
        return servir()
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 0
