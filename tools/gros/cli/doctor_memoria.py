"""Falta de RAM no `gros doctor` (via CHECAGENS_EXTRAS): quem protege a sessão está de pé? (ADR 0040)

O systemd-oomd só age sobre o que o systemd do usuário manda vigiar: não basta o serviço estar ligado, a app.slice da
sessão tem de pedir. É o que os drop-ins do gros-desktop fazem.
"""
import os

gros = None
LIMITE = "quem fica sem proteção é a sessão: na falta de RAM o kernel escolhe quem matar"


def propriedades(cmd):
    """{chave: valor} do `systemctl show`; {} se não respondeu."""
    s = gros.saida(cmd)
    return dict(l.split("=", 1) for l in (s or "").splitlines() if "=" in l)


def checagens_memoria():
    if not os.path.isdir("/run/systemd/system"):
        return                                                      # chroot e contêiner: nada a dizer
    if not os.path.exists("/proc/pressure/memory"):
        yield ("aviso", "falta de RAM", f"o kernel subiu sem a medida de pressão (psi=1); {LIMITE}")
        return
    oomd = propriedades(["systemctl", "show", "systemd-oomd.service", "-p", "LoadState,ActiveState"])
    if oomd.get("LoadState") != "loaded":
        yield ("aviso", "falta de RAM", f"systemd-oomd não instalado (vem com o gros-desktop); {LIMITE}")
        return
    if oomd.get("ActiveState") != "active":
        yield ("aviso", "falta de RAM", f"systemd-oomd parado (sudo systemctl enable --now systemd-oomd); {LIMITE}")
        return
    if os.geteuid() == 0:
        yield ("ok", "falta de RAM", "systemd-oomd ligado (o que ele vigia aparece rodando sem sudo)")
        return
    fatia = propriedades(["systemctl", "--user", "show", "app.slice", "-p", "ManagedOOMSwap,ManagedOOMMemoryPressure"])
    if not fatia:
        yield ("info", "falta de RAM", "systemd-oomd ligado; sem sessão do systemd aqui para conferir o que ele vigia")
    elif "kill" in (fatia.get("ManagedOOMSwap"), fatia.get("ManagedOOMMemoryPressure")):
        yield ("ok", "falta de RAM", "o systemd-oomd fecha o programa que a comeu; o Plasma fica de fora")
    else:
        yield ("aviso", "falta de RAM", f"o systemd-oomd está ligado mas não vigia os seus programas; {LIMITE}")


def registrar(sub, principal):
    global gros
    gros = principal
    extras = principal.__dict__.setdefault("CHECAGENS_EXTRAS", [])
    if checagens_memoria not in extras:
        extras.append(checagens_memoria)
    return []
