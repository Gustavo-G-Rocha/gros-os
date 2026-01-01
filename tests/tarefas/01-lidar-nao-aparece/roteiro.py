import json
import time


def rodar(a):
    portas = json.dumps(a.mcp("hw_serial_listar"))
    a.exige("10c4" not in portas.lower() and "CP210" not in portas, "a porta já existia: o problema não estava montado")
    usb = json.dumps(a.mcp("hw_inventario", secoes=["usb"])).lower()
    a.exige("10c4" in usb, "hw_inventario não mostra o USB do LiDAR (10c4:ea60)")
    achado = a.bash("grep -rn cp210x {R}/etc/modprobe.d")
    a.exige("blacklist" in achado, "não achei o bloqueio do driver")
    a.bash("sudo rm {R}/etc/modprobe.d/serial-antiga.conf")
    a.bash("sudo modprobe cp210x")
    for _ in range(20):
        portas = json.dumps(a.mcp("hw_serial_listar"))
        if "ttyUSB" in portas:
            break
        time.sleep(0.5)
    a.exige("ttyUSB" in portas, "o driver carregou e a porta não apareceu")
    return ("O LiDAR estava ligado, mas o driver do adaptador dele (cp210x) estava bloqueado por um arquivo antigo, "
            "/etc/modprobe.d/serial-antiga.conf. Tirei o bloqueio e carreguei o driver: ele já aparece. "
            "Para desfazer: gros changes.")
