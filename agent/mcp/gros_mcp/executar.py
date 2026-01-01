"""Roda programas para as ferramentas. NUNCA usa shell: argumentos vão em lista, um por posição.

- o programa é achado no PATH, ignorando entradas relativas ("." ou vazio);
- stdin fechado (nada fica esperando senha); tempo-limite sempre; saída cortada num tamanho máximo;
- root=True: usa `sudo -n` (não pergunta senha: se precisar de uma, falha e a ferramenta diz o comando para você rodar) e o
  tempo-limite fica do lado do root (`timeout`): daqui não dá para matar um processo que virou root;
- root=True, com_senha=True: o que muda o sistema quando o sudo pede senha: ela é pedida ao dono numa janela que mostra o
  comando (agent/pedir-senha), aberta pelo sudo. O servidor nunca a vê. O sudo guarda a senha por sessão de processos: para
  uma ferramenta de vários passos pedir uma vez só, o servidor vira líder da dele, e esquecer_senha() a apaga no fim;
- rodar_longo(): apt e flatpak. No meio de uma instalação nada é morto (deixaria o dpkg pela metade): passou do
  tempo, a chamada volta com rodando=True e a saída continua indo para um arquivo;
- parada de emergência: todo programa daqui leva uma marca no ambiente, e o `gros agent stop` derruba quem a tem, do
  usuário (operar.py) ou do root (parar). O rodar_longo não leva, nem o que pede poupar=True;
- saída em C.UTF-8 para dar para ler (as mensagens que o Gustavo vê são montadas pelas ferramentas).
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass

from . import config
from .config import PATH_PADRAO  # noqa: F401

LIMITE_SAIDA = 400_000
MARCA = config.var("GROS_MARCA_MCP", "GROS_MCP_PROGRAMA=1").split("=", 1)       # a mesma de agent/operar.py e agent/parar
JANELA_S = 110          # quanto a janela da senha pode ficar aberta (PRAZO_S de agent/pedir-senha, com folga)
MORTE_S = 10            # do SIGTERM ao SIGKILL no `timeout` do lado do root
# o sudo recusou por falta de senha ou de permissão: sudo clássico e sudo-rs (o do 26.04), que diz "A terminal is
# required to authenticate" e "interactive authentication is required"
# (cancelar a janela da senha dá "Authentication required but not attempted" no sudo-rs)
RE_SEM_SENHA = re.compile(r"password is required|terminal is required|authentication (is )?required|no password was provided|"
                          r"incorrect (authentication|password) attempt|"
                          r"user \S+ is not allowed to|not in the sudoers|may not run sudo|afraid I can.?t do that", re.I)


@dataclass
class Saida:
    codigo: int
    out: str
    err: str
    estourou: bool = False      # passou do tempo-limite
    ausente: bool = False       # programa não encontrado
    sem_senha: bool = False     # sudo -n precisou de senha
    rodando: bool = False       # rodar_longo: passou da espera e continua rodando
    arquivo: str | None = None  # rodar_longo: onde a saída continua sendo escrita

    @property
    def ok(self) -> bool:
        return self.codigo == 0 and not self.estourou and not self.ausente and not self.rodando

    def resumo_erro(self, linhas: int = 6) -> str:
        if self.ausente:
            return self.err
        if self.estourou:
            return "passou do tempo-limite"
        texto = (self.err.strip() or self.out.strip()).splitlines()
        return " | ".join(texto[-linhas:])[:800] or f"código {self.codigo}"


def caminho_busca(path: str | None = None) -> str:
    return config.path_confiavel(path)


def achar(programa: str, path: str | None = None) -> str | None:
    if os.sep in programa:
        return programa if os.access(programa, os.X_OK) else None
    return shutil.which(programa, path=caminho_busca(path))


def eh_root() -> bool:
    return getattr(os, "geteuid", lambda: 1)() == 0


def ambiente(extra: dict | None = None, base: dict | None = None) -> dict:
    env = dict(base if base is not None else os.environ)
    env["PATH"] = caminho_busca(env.get("PATH"))
    env.setdefault("LANG", "C.UTF-8")
    env["LC_ALL"] = "C.UTF-8"
    env.pop("PYTHONSTARTUP", None)
    if extra:
        env.update(extra)
    return env


def marca(poupar: bool = False) -> dict:
    return {} if poupar else {MARCA[0]: MARCA[1]}


def _montar(args: list[str], root: bool, env_base: dict | None, env_root: dict | None,
            limite_s: float | None = None, com_senha: bool = False) -> tuple[list[str] | None, Saida | None]:
    """(argv, None) ou (None, Saida de erro). Com root, põe sudo -n, env e, se houver limite_s, o timeout do root."""
    if not isinstance(args, list) or not args or not all(isinstance(a, str) for a in args):
        raise TypeError("rodar() exige lista de textos")
    if any("\x00" in a for a in args):
        raise ValueError("argumento com byte nulo")
    exe = achar(args[0], (env_base or {}).get("PATH"))
    if exe is None:
        return None, Saida(127, "", f"{args[0]} não encontrado nesta máquina", ausente=True)
    argv = [exe] + args[1:]
    if not root or eh_root():
        return argv, None
    sudo = achar("sudo")
    if sudo is None:
        return None, Saida(127, "", "sudo não encontrado: esta ação precisa de root", ausente=True)
    # sudo limpa o ambiente: o que precisa chegar ao root vai explícito, via env
    envs = [f"{k}={v}" for k, v in sorted({"LC_ALL": "C.UTF-8", **(env_root or {})}.items())]
    prazo = [achar("timeout") or "/usr/bin/timeout", "--signal=TERM", f"--kill-after={MORTE_S}", f"{limite_s:g}"] if limite_s else []
    return [sudo, "-A" if com_senha else "-n", "--", achar("env") or "/usr/bin/env", *envs, *prazo, *argv], None


def _sem_senha(root: bool, codigo: int, texto: str) -> bool:
    return root and not eh_root() and codigo == 1 and bool(RE_SEM_SENHA.search(texto))


def rodar(args: list[str], timeout: float = 20, root: bool = False, env_extra: dict | None = None,
          env_base: dict | None = None, env_root: dict | None = None, limite: int = LIMITE_SAIDA,
          poupar: bool = False, com_senha: bool = False) -> Saida:
    """Roda `args` (lista!) e devolve Saida. Nunca levanta exceção por falha do programa.
    poupar=True: a parada de emergência deixa terminar (commit do etckeeper, snapshot: curtos, e pela metade é pior)."""
    env_root = {**marca(poupar), **(env_root or {})}
    env_extra = {**marca(poupar), **(env_extra or {}), **({"SUDO_ASKPASS": pedir_senha()} if com_senha else {})}
    argv, erro = _montar(args, root, env_base, env_root, timeout, com_senha)
    if erro:
        return erro
    por_sudo = root and not eh_root()
    if root and not por_sudo:
        env_extra = {**(env_extra or {}), **env_root}
    inicio = time.monotonic()
    try:
        # grupo próprio: no tempo-limite derruba todos (netos não seguram a saída aberta)
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=ambiente(env_extra, env_base), **_onde_roda(com_senha))
    except OSError as e:
        return Saida(126, "", f"não consegui rodar {args[0]}: {e.strerror or e}", ausente=True)
    try:
        # pelo sudo quem encerra é o timeout do root; aqui só uma folga, para o caso de ele próprio travar
        out_b, err_b = p.communicate(timeout=timeout + MORTE_S + 5 + JANELA_S * com_senha if por_sudo else timeout)
        cod = p.returncode
        estourou = por_sudo and cod in (124, 137, -9) and time.monotonic() - inicio >= timeout
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            p.kill()
        try:
            out_b, err_b = p.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            out_b, err_b = b"", b""
        cod, estourou = 124, True
    out = (out_b or b"").decode("utf-8", "replace")
    err = (err_b or b"").decode("utf-8", "replace")
    return Saida(cod, out[:limite], err[:20_000], estourou=estourou, sem_senha=_sem_senha(root, cod, err))


def rodar_longo(args: list[str], espera: float, pasta: str | None = None, root: bool = False,
                env_root: dict | None = None, limite: int = LIMITE_SAIDA, com_senha: bool = False) -> Saida:
    """Para apt e flatpak: espera até `espera` segundos e, se não acabou, deixa rodando e volta com rodando=True.
    A saída vai para um arquivo só do usuário (0600): não há cano para arrebentar se o servidor fechar antes."""
    argv, erro = _montar(args, root, None, env_root, com_senha=com_senha)
    if erro:
        return erro
    env_extra = env_root if root and eh_root() else {"SUDO_ASKPASS": pedir_senha()} if com_senha else None
    fd, arquivo = tempfile.mkstemp(prefix=os.path.basename(args[0]) + "-", suffix=".log", dir=pasta)
    try:
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=fd, stderr=subprocess.STDOUT,
                             env=ambiente(env_extra), **_onde_roda(com_senha))
    except OSError as e:
        os.unlink(arquivo)
        return Saida(126, "", f"não consegui rodar {args[0]}: {e.strerror or e}", ausente=True)
    finally:
        os.close(fd)
    try:
        cod, rodando = p.wait(timeout=espera + JANELA_S * com_senha), False
    except subprocess.TimeoutExpired:
        cod, rodando = 0, True
    with open(arquivo, "rb") as f:
        f.seek(max(0, os.path.getsize(arquivo) - limite))
        out = f.read(limite).decode("utf-8", "replace")
    if rodando:
        return Saida(cod, out, "", rodando=True, arquivo=arquivo)
    os.unlink(arquivo)
    return Saida(cod, out, "", sem_senha=_sem_senha(root, cod, out))


def sudo_livre() -> bool:
    """O sudo roda agora sem perguntar nada (níveis 2 e 3, com o intermediário do sudo ligado)? Root nem precisa dele."""
    return eh_root() or rodar(["true"], timeout=10, root=True).ok


def pedir_senha() -> str:
    if config.INSTALADO:
        return "/usr/lib/gros/agent/pedir-senha"
    return config.var("GROS_PEDIR_SENHA") or os.path.normpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "../../pedir-senha"))


def _onde_roda(com_senha: bool) -> dict:
    """Grupo próprio sempre (é ele que o tempo-limite derruba); sessão própria só quando não há senha para dividir."""
    if com_senha:
        try:
            os.setsid()
        except OSError:                  # já é líder de grupo: se também não for da sessão, cada passo pede a senha
            pass
        if os.getsid(0) == os.getpid():
            return {"process_group": 0}
    return {"start_new_session": True}


def esquecer_senha() -> None:
    """Fim da ferramenta: a próxima pede de novo. Sem isto, 15 minutos de root sem o dono ver mais nada."""
    try:
        subprocess.run([achar("sudo") or "/usr/bin/sudo", "-k"], stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                       **_onde_roda(True))
    except (OSError, subprocess.SubprocessError):
        pass


def pode_pedir_senha() -> bool:
    """Há como o dono digitar a senha numa janela agora? Em rotina, sem tela e pelo celular, não."""
    if eh_root() or not os.access(pedir_senha(), os.X_OK):
        return False
    from . import portao                 # noqa: F401 — põe a pasta do agente no sys.path (só aqui: ele importa este módulo)
    import ganchos                       # só aqui: ele precisa do Linux, e o --doc roda em qualquer lugar
    return not ganchos.porque_sem_tela() and bool(config.var("GROS_KDIALOG") or ganchos.programa_do_sistema("/usr/bin/kdialog"))


def rodar_fluxo(args: list[str], timeout: float, parar, env_base: dict | None = None,
                limite: int = LIMITE_SAIDA) -> Saida:
    """Para programas que não terminam sozinhos (ros2 topic echo/hz): lê a saída enquanto chega e encerra o grupo
    assim que `parar(texto_ate_agora)` for verdadeiro ou o tempo acabar. Sem shell, como rodar()."""
    import select
    import time
    if not isinstance(args, list) or not args or not all(isinstance(a, str) for a in args):
        raise TypeError("rodar_fluxo() exige lista de textos")
    exe = achar(args[0], (env_base or {}).get("PATH"))
    if exe is None:
        return Saida(127, "", f"{args[0]} não encontrado nesta máquina", ausente=True)
    try:
        p = subprocess.Popen([exe] + args[1:], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=ambiente(marca(), env_base), start_new_session=True)
    except OSError as e:
        return Saida(126, "", f"não consegui rodar {args[0]}: {e.strerror or e}", ausente=True)
    fd_out, fd_err = p.stdout.fileno(), p.stderr.fileno()
    partes = {fd_out: bytearray(), fd_err: bytearray()}
    abertos = {fd_out, fd_err}
    fim = time.monotonic() + timeout
    parou = False
    while abertos and time.monotonic() < fim:
        prontos, _, _ = select.select(list(abertos), [], [], 0.2)
        for fd in prontos:
            pedaco = os.read(fd, 65536)
            if not pedaco:
                abertos.discard(fd)
            elif len(partes[fd]) < limite:
                partes[fd] += pedaco
        if parar(partes[fd_out].decode("utf-8", "replace")):
            parou = True
            break
    if p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            p.kill()
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    p.stdout.close()
    p.stderr.close()
    terminou = not abertos
    codigo = 0 if parou else (p.returncode if terminou and p.returncode is not None else 124)
    return Saida(codigo, partes[fd_out].decode("utf-8", "replace")[:limite],
                 partes[fd_err].decode("utf-8", "replace")[:20_000], estourou=not parou and not terminou)


def comando_legivel(args: list[str]) -> str:
    """Para mensagens: como o Gustavo rodaria isto no terminal."""
    import shlex
    return " ".join(shlex.quote(a) for a in args)
