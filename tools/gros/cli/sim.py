"""gros sim — TurtleBot simulado em 4 níveis (plano mestre 7.5; decisões no ADR 0009).

    gros sim tb3                         # nível 0: Nav2 + loopback, sem física
    gros sim tb3 --gui                   # idem, com RViz leve
    gros sim tb3 --level 2 --meta 0.5 1.8   # Gazebo sem janela; sai 0 só se o robô chegar
    gros sim tb4 --level 3               # Gazebo com interface

Render do Gazebo: --render vence; sem ele, a escolha do `gros hw gpu` (gpu.env, ADR 0014).
Perfil: --perfil vence; sem ele, o da máquina das Boas-vindas (Modesta = lite, Normal = padrao); sem escolha, lite.
Rede: a simulação só é vista nesta máquina, mesmo com `gros ros net lan`; --rede abre para a rede local.
Saída: 0 ok · 1 não chegou, o Nav2 não subiu ou algo caiu · 2 uso · 4 sem ROS · 143/129 encerrado por kill ou pelo
fechamento do terminal (nos dois a simulação é desligada antes de sair).
Janelas (--gui, nível 3) numa sessão Wayland abrem via XWayland, como os wrappers do RViz/Gazebo (ADR 0010).

Substitui o "pendente" do tools/gros/gros. Só biblioteca padrão; o que fala com o ROS roda em
subprocesso (_nav_metas.py, com o Python do ROS).
"""
import importlib.util
import json
import os
import sys
import time


def lib():
    nome = "gros_cli__simlib"
    if nome not in sys.modules:
        spec = importlib.util.spec_from_file_location(nome, os.path.join(os.path.dirname(os.path.realpath(__file__)), "_simlib.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[nome] = mod
        spec.loader.exec_module(mod)
    return sys.modules[nome]


def nivel(texto):
    import argparse
    try:
        n = int(texto)
    except ValueError:
        raise argparse.ArgumentTypeError(f"nível inválido: {texto!r} (use 0, 1, 2 ou 3)")
    if n not in lib().NIVEIS:
        raise argparse.ArgumentTypeError(f"nível inválido: {n} (use 0, 1, 2 ou 3)")
    return n


def segundos(texto):
    import argparse
    try:
        s = float(texto)
    except ValueError:
        raise argparse.ArgumentTypeError(f"tempo inválido: {texto!r}")
    if s <= 0:
        raise argparse.ArgumentTypeError("o tempo precisa ser maior que zero")
    return s


def adicionar_argumentos(p):
    L = lib()
    p.add_argument("robo", choices=sorted(L.ROBOS), help="tb3 (TurtleBot 3 Waffle) ou tb4 (TurtleBot 4)")
    p.add_argument("--level", "--nivel", type=nivel, default=0, dest="level",
                   help="0 = loopback sem física · 1 = 2D · 2 = Gazebo sem janela · 3 = Gazebo com janela (padrão: 0)")
    p.add_argument("--perfil", choices=L.PERFIS, default=None,
                   help="lite (PC fraco) ou padrao (upstream). Padrão: o perfil da máquina escolhido nas Boas-vindas "
                        "(Modesta = lite, Normal = padrao); sem escolha, lite")
    p.add_argument("--gui", action="store_true", help="abre o RViz (leve no perfil lite)")
    p.add_argument("--meta", nargs=2, type=float, metavar=("X", "Y"), help="manda o robô para (X, Y) no mapa; sai 0 só se chegar")
    p.add_argument("--tempo", type=segundos, metavar="S",
                   help="com --meta: prazo para chegar (padrão 300 s); sem --meta: desliga depois de S segundos")
    p.add_argument("--params", metavar="ARQ", help="nav2_params.yaml próprio (substitui o do perfil)")
    p.add_argument("--render", choices=L.RENDER, default="auto", help="motor de render do Gazebo (padrão: auto)")
    p.add_argument("--intra-processo", choices=("auto", "sim", "nao"), default="auto",
                   help="comunicação intra-processo no Nav2 composto (auto: ligada só no lite)")
    p.add_argument("--rede", action="store_true",
                   help="deixa a simulação visível na rede local (um PC simula, outro mostra). Sem isto ela fica só "
                        "nesta máquina: um robô de verdade no mesmo domínio obedeceria ao /cmd_vel simulado")
    p.add_argument("--verboso", action="store_true", help="mostra a saída do ROS/Gazebo no terminal (e guarda no log)")
    return p


def registrar(sub, gros):
    p = sub.add_parser("sim", help="simulação do TurtleBot em 4 níveis (plano 7.5)",
                       description="Simulação do TurtleBot com Nav2 em 4 níveis de custo (plano mestre 7.5).")
    adicionar_argumentos(p)
    p.set_defaults(f=lambda a: sys.exit(executar(a, gros)))
    return ["sim"]


def distro(gros):
    c = gros.conf()
    return c["distro"].get("ros", "lyrical") if c.has_section("distro") else "lyrical"


def perfil_efetivo(a):
    """(perfil, origem): o --perfil da linha de comando vence; sem ele, o perfil da máquina das Boas-vindas
    (preferencias.conf [maquina], ADR 0015); sem escolha, lite."""
    if getattr(a, "perfil", None):
        return a.perfil, "--perfil"
    da_maquina = lib().perfil_da_maquina()
    return (da_maquina, "maquina") if da_maquina else ("lite", "fixo")


def montar_plano(a, gros, flags=None):
    L = lib()
    share = os.path.join(getattr(gros, "ROS_RAIZ", "/opt/ros"), distro(gros), "share")
    if not os.path.isdir(share):
        raise L.ErroPlano(f"ROS 2 {distro(gros)} não está instalado (gros install ros)", L.SEM_ROS)
    perfil, origem = perfil_efetivo(a)
    plano = L.planejar(a.robo, a.level, perfil, a.gui, share=share, perfis=L.pasta_perfis(),
                       flags=L.flags_cpu() if flags is None else flags, tem_pkg=L.tem_pacote_ros(share),
                       params=a.params, render=a.render,
                       intra={"sim": True, "nao": False}.get(getattr(a, "intra_processo", "auto")),
                       gpu=L.ler_gpu_env() if a.render == "auto" else None)
    plano["perfil_origem"] = origem
    plano["rede"] = bool(getattr(a, "rede", False))
    return plano


def resumo(plano):
    L = lib()
    gz = ""
    if plano["gz"]:
        gz = f" · render {plano['gz']['render']}" + (" (gros hw gpu)" if plano["gz"].get("render_origem") == "gpu.env" else "")
    da_maquina = " da máquina" if plano.get("perfil_origem") == "maquina" else ""
    return (f"{plano['robo'].upper()} · nível {plano['nivel']} ({L.NIVEIS[plano['nivel']]}) · perfil {plano['perfil']}{da_maquina} "
            f"(controlador {plano['controlador']}, composição ligada"
            f"{', intra-processo' if plano['launch_args'].get('use_intra_process_comms') == 'True' else ''}){gz}")


def executar(a, gros):
    L = lib()
    try:
        sys.stdout.reconfigure(line_buffering=True)     # mensagens na ordem certa mesmo em pipe/log
    except (AttributeError, ValueError):
        pass
    try:
        plano = montar_plano(a, gros)
    except L.ErroPlano as e:
        print(f"gros: {e}", file=sys.stderr)
        return e.codigo
    if (plano["gui"] or plano["nivel"] == 3) and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        print("gros: --gui e o nível 3 precisam de sessão gráfica (sem DISPLAY/WAYLAND_DISPLAY aqui).", file=sys.stderr)
        return 2
    print(f"gros sim: {resumo(plano)}")
    for av in plano["avisos"]:
        print(f"gros: AVISO: {av}")
    if plano["rede"]:
        print("gros: AVISO: --rede: a simulação aparece na rede local. Um robô ligado no mesmo ROS_DOMAIN_ID recebe o "
              "/cmd_vel dela e pode andar.")
    with L.tratar_sinais():
        try:
            return rodar(a, gros, plano)
        except L.Interrompido as e:                      # antes de a simulação subir, ou depois de desligada
            return L.codigo_do_sinal(e) or 1


def rodar(a, gros, plano):
    L = lib()
    pasta = L.pasta_execucao("sim")
    try:
        env = L.preparar_env(gros, plano, pasta)
    except L.ErroPlano as e:
        print(f"gros: {e}", file=sys.stderr)
        return e.codigo
    with open(os.path.join(pasta, "plano.json"), "w", encoding="utf-8") as f:
        json.dump(plano, f, ensure_ascii=False, indent=2)
    print(f"gros: logs em {pasta}")
    sessao = L.Sessao(plano, env, pasta, eco=a.verboso)
    codigo = 0
    try:
        t0 = sessao.iniciar()
        if a.meta:
            prazo = a.tempo or 300.0
            # quem pede mais tempo com --tempo (máquina lenta) dá esse tempo também à subida do Nav2
            codigo, res = L.rodar_metas(env, pasta, plano["pose0"], [(a.meta[0], a.meta[1], 0.0)], tempo_total=prazo,
                                        t0=t0, localizador=plano["localizador"], prazo_nav2=a.tempo or 240.0,
                                        sessao=sessao)
            meta = (res.get("metas") or [{}])[0]
            if codigo == 0 and meta.get("resultado") == "CHEGOU":
                print(f"gros sim: CHEGOU à meta ({a.meta[0]:g}, {a.meta[1]:g}) em {meta['duracao_s']:.1f} s "
                      f"(meta aceita {res.get('primeira_meta_aceita_s')} s após ligar)")
            else:
                codigo = 1
                print(f"gros sim: NÃO chegou à meta ({a.meta[0]:g}, {a.meta[1]:g}): "
                      f"{meta.get('resultado') or res.get('erro') or 'sem resposta do Nav2'}", file=sys.stderr)
        else:
            c, res = L.rodar_metas(env, pasta, plano["pose0"], [], tempo_total=min(240.0, a.tempo or 240.0), t0=t0,
                                   localizador=plano["localizador"], sessao=sessao)
            fim = t0 + a.tempo if a.tempo else None
            desliga = f" (desliga sozinho em {a.tempo:g} s)" if a.tempo else ""
            if c == 0:
                print("gros sim: rodando. Ctrl+C desliga." + desliga)
            else:
                codigo = 1
                print(f"gros sim: o Nav2 não ficou pronto: {res.get('erro') or 'sem resposta'}", file=sys.stderr)
                if sessao.morreu() is None and (fim is None or time.time() < fim):
                    print("gros sim: a simulação segue ligada, mas SEM o Nav2 pronto. Ctrl+C desliga." + desliga)
            while (fim is None or time.time() < fim) and sessao.morreu() is None:
                time.sleep(1)
            morto = sessao.morreu()
            if morto is not None and c == 0:             # com c != 0 o motivo já foi dito
                print(f"gros sim: a simulação terminou sozinha: {morto.nome} saiu com código {morto.returncode}",
                      file=sys.stderr)
                codigo = 1 if morto.returncode else codigo   # 0: fecharam a janela do Gazebo
    except KeyboardInterrupt as e:
        print("\ngros sim: desligando…")
        codigo = L.codigo_do_sinal(e) or (1 if a.meta else codigo)
    except L.ErroPlano as e:
        print(f"gros: {e}", file=sys.stderr)
        codigo = e.codigo
    finally:
        sessao.parar()
    mortos = L.problemas_no_log(sessao.log_launch, sessao.ate_parar) + L.problemas_gz(sessao.log_gz, sessao.ate_parar_gz)
    if mortos:
        print("gros: processo(s) da simulação caíram antes do fim:", file=sys.stderr)
        for m in mortos:
            print(f"  {m}", file=sys.stderr)
        codigo = codigo or 1
    return codigo
