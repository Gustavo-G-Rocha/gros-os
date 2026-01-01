"""gros snapshot: snapshots e volta do sistema (comando da casa: ver "comandos da casa" em tools/gros/gros).

Aqui dentro, também as constantes e funções deste arquivo são lidas por gros.<nome>: é no módulo principal que
os testes as trocam (pasta dos snapshots, saida, como_root…).
"""
import os
import shutil
import subprocess
import sys

gros = None      # o módulo principal, posto pelo carregador

# Layout do GROS (plano 3.6, ADR 0013): raiz em @, snapshots do snapper no subvolume @snapshots,
# montado em /.snapshots. Voltar o sistema inteiro = trocar o @ por uma cópia gravável de um snapshot
# (a raiz anterior fica guardada em @gros-antigos/). O menu do GRUB é o submenu do grub-btrfs.
SNAP_DIR = "/.snapshots"
SNAP_TOPO = "/run/gros/btrfs-topo"          # onde o topo do btrfs (subvolid=5) é montado na troca
SNAP_ANTIGOS = "@gros-antigos"
GRUB_BTRFS = "/etc/grub.d/41_snapshots-btrfs"
GRUB_DIR = "/boot/grub"
BOOT = "/boot"
SNAP_ATUAL = "/"                            # a raiz em uso, o "snapshot 0" do snapper
CMDLINE = "/proc/cmdline"
SNAP_LOG = "/var/log/gros/snapshots.log"


def exigir_snapper():
    if not gros.tem("snapper"):
        gros.erro("snapper não está instalado: sem snapshots nesta máquina.")
    if not os.path.exists("/etc/snapper/configs/root"):
        gros.erro("snapper sem configuração para / (a raiz precisa ser btrfs).")


def snapshot_iniciado(cmdline=None):
    """Número do snapshot em que o sistema foi iniciado pelo menu do GRUB (rootflags=…subvol=…), ou None."""
    import re
    if cmdline is None:
        try:
            with open(gros.CMDLINE) as f:
                cmdline = f.read()
        except OSError:
            return None
    for arg in cmdline.split():
        if not arg.startswith("rootflags="):
            continue
        for op in arg[len("rootflags="):].split(","):
            if op.startswith("subvol="):
                m = re.fullmatch(r"/?@snapshots/(\d+)/snapshot/?", op[len("subvol="):].strip("\"'"))
                if m:
                    return int(m.group(1))
    return None


def ler_info_snapshot(n, base=SNAP_DIR):
    """Campos do info.xml do snapper (tipo, data, descrição) ou None se o snapshot não existe."""
    import xml.etree.ElementTree as ET
    try:
        r = ET.parse(os.path.join(base, str(n), "info.xml")).getroot()
    except (OSError, ET.ParseError):
        return None
    campo = lambda k: (r.findtext(k) or "").strip()  # noqa: E731
    return {"num": int(n), "tipo": campo("type"), "data": campo("date"), "descricao": campo("description"),
            "pre": campo("pre_num")}


def listar_infos(base=SNAP_DIR):
    try:
        nums = sorted(int(d) for d in os.listdir(base) if d.isdigit())
    except OSError:
        return []
    return [i for i in (gros.ler_info_snapshot(n, base) for n in nums) if i]


def entradas_grub(caminho=None):
    """[(número, título)] das entradas do submenu "Snapshots do GROS" (grub-btrfs.cfg), na ordem do menu."""
    import re
    caminho = caminho or os.path.join(gros.GRUB_DIR, "grub-btrfs.cfg")
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            linhas = f.read().splitlines()
    except OSError:
        return []
    out = []
    for l in linhas:
        if l.startswith("submenu '"):                 # um submenu por snapshot (as entradas são os kernels)
            titulo = l[len("submenu '"):l.rfind("'")]
            m = re.search(r"@snapshots/(\d+)/snapshot", titulo)
            if m:
                out.append((int(m.group(1)), " ".join(p.strip() for p in titulo.strip("|").split("|"))))
    return out


def faixa_undo(arg):
    """'12..13' -> '12..13'; '12' -> '12..0' (desfaz tudo desde o 12); senão None."""
    import re
    if re.fullmatch(r"\d+\.\.\d+", arg):
        return arg
    if re.fullmatch(r"\d+", arg):
        return f"{arg}..0"
    return None


def como_root():
    """A troca de raiz é uma operação só, do começo ao fim: roda inteira como root."""
    if os.geteuid() != 0:
        os.execvp(gros.SUDO, [gros.SUDO, "--", sys.executable, "-I", os.path.abspath(sys.argv[0])] + sys.argv[1:])


def registrar_snapshot(msg):
    try:
        import time
        os.makedirs(os.path.dirname(gros.SNAP_LOG), exist_ok=True)
        with open(gros.SNAP_LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def ordem_de_versao(v):
    """Chave para ordenar versões de kernel: 7.0.0-14 vem depois de 7.0.0-9."""
    import re
    return [(1, int(p)) if p.isdigit() else (0, p) for p in re.split(r"(\d+)", v) if p]


def kernels_do_boot(boot, raiz_snapshot):
    """(com, sem): versões dos kernels de `boot` que têm e que não têm módulos dentro do snapshot, da mais velha à mais nova."""
    com, sem = [], []
    try:
        nomes = sorted(os.listdir(boot), key=ordem_de_versao)
    except OSError:
        nomes = []
    for nome in nomes:
        if nome.startswith("vmlinuz-") and not nome.endswith((".old", ".dpkg-new", ".dpkg-tmp", ".dpkg-bak")):
            v = nome[len("vmlinuz-"):]
            tem_mod = os.path.isfile(os.path.join(raiz_snapshot, "usr/lib/modules", v, "modules.dep"))
            (com if tem_mod else sem).append(v)
    return com, sem


def levar_modulos_grub(de, para):
    """Copia /boot/grub/<plataforma> (os módulos do GRUB) da raiz `de` para a raiz `para`. Devolve as plataformas.

    O núcleo do GRUB que a máquina carrega (na MBR, em BIOS; na partição EFI, em UEFI) fica fora do btrfs e é
    sempre o do último grub-install; os módulos têm de ser do mesmo grub-install, senão ele para em
    "symbol not found". Por isso eles não voltam com o snapshot: seguem os da raiz atual."""
    feitas = []
    base = os.path.join(de, "boot", "grub")
    for nome in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        origem, destino = os.path.join(base, nome), os.path.join(para, "boot", "grub", nome)
        if not os.path.isfile(os.path.join(origem, "normal.mod")):     # fontes, temas, locale: não são plataforma
            continue
        if os.path.isdir(destino):
            shutil.rmtree(destino)
        shutil.copytree(origem, destino, symlinks=True)
        feitas.append(nome)
    return feitas


def boot_separado():
    return bool(gros.saida(["findmnt", "-no", "FSTYPE", gros.BOOT]))


def conferir_boot_separado(n, mesmo_sem_modulos):
    """Com /boot em partição própria (criptografia) o kernel não volta junto: recusa se o próximo boot quebraria.
    Devolve o aviso a mostrar ("" se não há)."""
    if not gros.boot_separado():
        return ""
    com, sem = gros.kernels_do_boot(gros.BOOT, os.path.join(gros.SNAP_DIR, str(n), "snapshot"))
    if not com:
        gros.erro(f"/boot é partição separada (instalação com criptografia) e nenhum kernel de lá tem módulos no snapshot {n}"
                  f" ({', '.join(sem) or 'não achei kernel em /boot'}):\n"
                  "  o sistema não subiria direito. Nada foi feito. Escolha um snapshot mais novo (gros snapshot list).")
    if sem and not mesmo_sem_modulos:
        gros.erro(f"/boot é partição separada (instalação com criptografia) e não volta junto: o kernel {', '.join(sem)}, que está lá,\n"
                  f"  não tem módulos no snapshot {n}, e o próximo boot subiria sem drivers. Nada foi feito.\n"
                  "  · melhor: um snapshot tirado depois da atualização do kernel (gros snapshot list);\n"
                  f"  · ou repita com --mesmo-sem-modulos e, ao ligar, escolha o kernel {com[-1]} em \"Opções avançadas\" no GRUB.")
    return ("  AVISO: /boot é partição separada (instalação com criptografia): o kernel não volta junto."
            + (f" Ao ligar, escolha o kernel {com[-1]} em \"Opções avançadas\" no GRUB." if sem else ""))


def conferir_undo_com_boot_separado(faixa, mesmo_sem_modulos):
    """O undo de arquivos com /boot em partição própria: o kernel instalado na faixa fica em /boot e perderia só os módulos."""
    if not gros.boot_separado():
        return
    gros.como_root()                            # os snapshots só abrem para o root
    antes, depois = (gros.SNAP_ATUAL if n == "0" else os.path.join(gros.SNAP_DIR, n, "snapshot") for n in faixa.split(".."))
    depois = gros.kernels_do_boot(gros.BOOT, depois)[0]
    perde = [v for v in gros.kernels_do_boot(gros.BOOT, antes)[1] if v in depois]
    if not perde:
        return
    fica = [v for v in gros.kernels_do_boot(gros.BOOT, gros.SNAP_ATUAL)[0] if v not in perde]
    if not fica or not mesmo_sem_modulos:
        gros.erro(f"/boot é partição separada (instalação com criptografia): desfazer essa faixa apagaria os módulos do kernel {', '.join(perde)},\n"
                  "  que continuaria em /boot, e o próximo boot subiria sem drivers. Nada foi feito.\n"
                  + (f"  Para desfazer assim mesmo, repita com --mesmo-sem-modulos e, ao ligar, escolha o kernel {fica[-1]} em \"Opções avançadas\" no GRUB."
                     if fica else "  Nenhum outro kernel de /boot tem módulos: escolha uma faixa que não inclua a instalação dele."))
    print(f"  AVISO: ao ligar, escolha o kernel {fica[-1]} em \"Opções avançadas\" no GRUB (o {', '.join(perde)} fica sem módulos).", flush=True)


def promover_snapshot(n, auto, iniciado, mesmo_sem_modulos=False):
    """Faz do snapshot n o sistema a partir do próximo boot (troca o @). Nada é apagado."""
    import time
    gros.como_root()
    info = gros.ler_info_snapshot(n)
    if not info:
        gros.erro(f"snapshot {n} não existe (veja: gros snapshot list).")
    if gros.saida(["findmnt", "-no", "FSROOT", gros.SNAP_DIR]) != "/@snapshots":
        gros.erro("este sistema não tem o subvolume @snapshots separado em /.snapshots (layout do instalador do GROS);\n"
                  "  a volta do sistema inteiro não é segura aqui. Use: gros snapshot undo <antes>..<depois>")
    fonte = (gros.saida(["findmnt", "-no", "SOURCE", gros.SNAP_DIR]) or "").split("[")[0]
    if not fonte:
        gros.erro("não achei o dispositivo do btrfs de /.snapshots.")
    aviso = gros.conferir_boot_separado(n, mesmo_sem_modulos)      # antes de anunciar a volta: quem recusa não promete
    print(f"Voltar o sistema para o snapshot {n}: {info['data']} · {info['tipo']} · {info['descricao'] or '(sem descrição)'}")
    print("  · a partir do próximo boot, / passa a ser uma cópia gravável desse snapshot;")
    print("  · /home, /var/log (inclui o registro do agente), /var/cache, bags e VMs não mudam (ficam fora dos snapshots);")
    print(f"  · a raiz de agora fica guardada em {gros.SNAP_ANTIGOS}/ (nada é apagado).")
    if aviso:
        print(aviso)
    if not auto:
        if not sys.stdin.isatty():
            gros.erro("confirmação precisa de terminal (ou --auto, quando o portão do agente já liberou).")
        if input("Para confirmar, digite SIM: ").strip().upper() != "SIM":
            gros.erro("nada foi feito.", 0)
    antes = None
    if not iniciado:   # registra o estado de agora como snapshot do snapper, para dar para voltar a ele
        antes = gros.saida(["snapper", "-c", "root", "create", "--print-number", "--cleanup-algorithm", "number",
                            "--userdata", "important=yes", "--description", f"antes de voltar ao snapshot {n}"])
        if not antes:
            print("  AVISO: não consegui registrar o estado de agora como snapshot; ele fica só em "
                  f"{gros.SNAP_ANTIGOS}/.", file=sys.stderr)
    os.makedirs(gros.SNAP_TOPO, exist_ok=True)
    if gros.rodar(["mount", "-o", "subvolid=5", fonte, gros.SNAP_TOPO]).returncode != 0:
        gros.erro(f"não consegui montar o topo do btrfs ({fonte}).")
    try:
        atual, origem = os.path.join(gros.SNAP_TOPO, "@"), os.path.join(gros.SNAP_TOPO, "@snapshots", str(n), "snapshot")
        if not os.path.isdir(atual) or not os.path.isdir(origem):
            gros.erro(f"layout inesperado no topo do btrfs (falta @ ou @snapshots/{n}/snapshot); nada foi feito.")
        guarda = base = os.path.join(gros.SNAP_TOPO, gros.SNAP_ANTIGOS, "@-" + time.strftime("%Y%m%d-%H%M%S"))
        k = 1
        while os.path.lexists(guarda):
            k += 1
            guarda = f"{base}-{k}"
        os.makedirs(os.path.dirname(guarda), exist_ok=True)
        # a raiz nova é montada inteira ao lado e só então toma o lugar do @: falhou no meio, o @ nem foi tocado
        nova = f"{guarda}.nova"
        motivo = None
        r = gros.rodar(["btrfs", "subvolume", "snapshot", origem, nova], capture_output=True, text=True)
        if r.returncode != 0:
            motivo = r.stderr.strip()
        elif not os.path.exists(os.path.join(nova, "etc", "fstab")):
            motivo = "a cópia não tem /etc/fstab"
        else:
            try:
                gros.levar_modulos_grub(atual, nova)
                os.sync()                        # uma queda de luz logo depois da troca não pode achar arquivo pela metade
                os.rename(atual, guarda)
                try:
                    os.rename(nova, atual)
                except OSError:
                    os.rename(guarda, atual)
                    raise
                os.sync()
            except (OSError, shutil.Error) as e:
                motivo = str(e)
        if motivo is not None:
            if os.path.isdir(nova):
                gros.rodar(["btrfs", "subvolume", "delete", nova], capture_output=True)
            gros.erro(f"não consegui montar a raiz nova a partir do snapshot {n}; a raiz atual ficou como estava.\n{motivo}")
    finally:
        gros.rodar(["umount", gros.SNAP_TOPO])
    rel = os.path.relpath(guarda, gros.SNAP_TOPO)
    gros.registrar_snapshot(f"volta para o snapshot {n}; raiz anterior em {rel}" + (f"; estado anterior = snapshot {antes}" if antes else ""))
    print(f"\nPronto: no próximo boot o sistema é o snapshot {n}. Reinicie quando quiser: sudo reboot")
    print(f"A raiz anterior ficou em {rel}" + (f" e também no snapshot {antes} (gros snapshot boot {antes} desfaz esta volta)." if antes else "."))
    print("Para liberar o espaço dela, depois de ter certeza: apague à mão com btrfs subvolume delete (o agente não pode).")


def regerar_menu():
    """Refaz o submenu "Snapshots do GROS" (como o grub-btrfsd faz sozinho). Devolve True se deu certo."""
    if not os.path.exists(gros.GRUB_BTRFS):
        return False
    try:
        with open(os.path.join(gros.GRUB_DIR, "grub.cfg"), encoding="utf-8", errors="replace") as f:
            tem_submenu = "snapshots-btrfs" in f.read()
    except OSError:
        tem_submenu = False
    cmd = [gros.GRUB_BTRFS] if tem_submenu else ["update-grub"]
    r = gros.rodar(gros.root(cmd), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        print(r.stderr.strip(), file=sys.stderr)
    return r.returncode == 0


def cmd_snapshot(a):
    gros.exigir_snapper()
    iniciado = gros.snapshot_iniciado()
    if a.acao == "boot" and a.resto and not a.resto[0].isdigit():
        gros.erro("uso: gros snapshot boot [<n>]   (sem número: mostra o menu de snapshots do GRUB)")
    # vira root antes de imprimir (o sudo recomeça o comando do zero, e o aviso sairia duas vezes);
    # dentro de um snapshot, a lista também: se o snapper recusar, /.snapshots só abre para o root
    if (a.acao == "boot" and a.resto) or (a.acao == "list" and iniciado is not None):
        gros.como_root()
    if iniciado is not None and a.acao in ("list", "boot"):
        print(f"Você está no snapshot {iniciado}, iniciado pelo menu do GRUB (só leitura; o que mudar some ao desligar).")
        print("Para torná-lo o sistema: gros snapshot undo\n")
    if a.acao == "list":
        r = gros.rodar(gros.root(["snapper", "-c", "root", "list"]))
        if r.returncode != 0 and iniciado is not None:       # dentro de um snapshot o snapper pode recusar a raiz
            infos = gros.listar_infos()
            if not infos:
                gros.erro(f"o snapper recusou e não achei nenhum snapshot em {gros.SNAP_DIR}.")
            for i in infos:
                print(f"{i['num']:>5}  {i['tipo']:<6}  {i['data']:<19}  {i['descricao']}")
            sys.exit(0)
        sys.exit(r.returncode)
    if a.acao == "create":
        desc = " ".join(a.resto) or "manual"
        args = ["snapper", "-c", "root", "create", "--print-number", "--description", desc[:200]]
        if a.auto:
            args += ["--cleanup-algorithm", "number", "--userdata", "origem=gros-agent"]
        sys.exit(gros.rodar(gros.root(args)).returncode)
    if a.acao == "undo":
        if not a.resto:
            if iniciado is None:
                gros.erro("uso: gros snapshot undo <antes>..<depois>  desfaz o que mudou entre dois snapshots (sem reiniciar)\n"
                          "      gros snapshot undo <n>               desfaz tudo o que mudou desde o snapshot n\n"
                          "      gros snapshot undo                   (dentro de um snapshot iniciado pelo GRUB) torna-o o sistema\n"
                          "  Os números estão em: gros snapshot list")
            gros.promover_snapshot(iniciado, a.auto, iniciado=True, mesmo_sem_modulos=a.mesmo_sem_modulos)
            return
        faixa = gros.faixa_undo(a.resto[0])
        if not faixa:
            gros.erro(f"'{a.resto[0]}' não é um número de snapshot nem uma faixa <antes>..<depois>.")
        gros.conferir_undo_com_boot_separado(faixa, a.mesmo_sem_modulos)
        sys.exit(gros.rodar(gros.root(["snapper", "-c", "root", "undochange", faixa])).returncode)
    if a.acao == "boot":
        if a.resto:
            gros.promover_snapshot(int(a.resto[0]), a.auto, iniciado=iniciado is not None,
                                   mesmo_sem_modulos=a.mesmo_sem_modulos)
            return
        if not gros.regerar_menu():
            gros.erro("o menu de snapshots do GRUB não está disponível (pacote gros-grub-btrfs).")
        ents = gros.entradas_grub()
        print(f'No menu do GRUB, "Snapshots do GROS" tem {len(ents)} snapshot(s):')
        for num, titulo in ents:
            print(f"  {num:>5}  {titulo}")
        print("\nPara iniciar num deles: reinicie e escolha \"Snapshots do GROS\" no menu do GRUB.")
        print("Ele sobe só leitura, com uma camada temporária na RAM. Se estiver bom: gros snapshot undo.")
        print("Para voltar direto, sem testar antes: gros snapshot boot <número>  (vale no próximo boot)")


def registrar(sub, gros):
    p = sub.add_parser("snapshot", help="snapshots do sistema")
    p.add_argument("acao", choices=["list", "create", "undo", "boot"])
    p.add_argument("--auto", action="store_true")
    p.add_argument("--mesmo-sem-modulos", action="store_true",
                   help="boot/undo com /boot separado: volta mesmo que o kernel mais novo fique sem módulos")
    p.add_argument("resto", nargs="*")
    p.set_defaults(f=cmd_snapshot)
    return ["snapshot"]
