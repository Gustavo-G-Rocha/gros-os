#!/usr/bin/env python3
"""Prova do mime/abrir.py com janelas de verdade: roda dentro da sessão que o tests/abrir-chroot.sh abre num KWin sem tela.

Chamado com argumentos, este arquivo é os próprios programas de mentira (abrir_no_kwin.py <jeito> <arquivo>).
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


COR = "#c81e5a"
SEM_JANELA_NO_FIM = {"fecha", "sai-com-erro"}               # a captura sai depois de o programa morrer
SAIDA = Path("/opt/gros-abrir/saida/capturas")


def cor_na_captura(png: Path) -> float:
    """Quanto da captura (0 a 1) é a cor dos programas de mentira: tela preta ou vazia também é um PNG."""
    from PyQt6.QtGui import QColor, QImage
    img, cor = QImage(str(png)), QColor(COR)
    if img.isNull():
        return 0.0
    pontos = [img.pixelColor(x, y) for x in range(0, img.width(), 8) for y in range(0, img.height(), 8)]
    return sum(max(abs(p.red() - cor.red()), abs(p.green() - cor.green()), abs(p.blue() - cor.blue())) < 12 for p in pontos) / len(pontos)


def programa(jeito: str, arquivo: str) -> int:
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication, QMainWindow, QMessageBox
    if jeito == "unica":                        # como o Kate: entrega o arquivo a outro processo e sai com 0
        subprocess.Popen([sys.executable, __file__, "bom", arquivo], start_new_session=True)
        return 0
    if jeito == "ja-aberta":                    # e quando esse outro já estava rodando
        Path(os.environ["PEDIDO"]).write_text(arquivo)
        return 0
    app = QApplication(sys.argv)
    app.setStyleSheet(f"QWidget {{ background: {COR}; }}")      # a captura tem de mostrar esta cor
    janela = QMainWindow()
    nome = os.path.basename(arquivo)
    janela.setWindowTitle({"sem-nome": "Editor", "sem-extensao": f"{Path(nome).stem} — Editor"}.get(jeito, f"{nome} — Editor"))
    janela.resize(500, 300)
    if jeito == "servidor":
        def ver():
            p = Path(os.environ["PEDIDO"])
            if p.exists():
                janela.setWindowTitle(f"{os.path.basename(p.read_text())} — Editor")
                p.unlink()
                janela.show()
        relogio = QTimer()
        relogio.timeout.connect(ver)
        relogio.start(200)
        app.setQuitOnLastWindowClosed(False)
        return app.exec()
    if jeito == "erro":                         # o caso que a conferência antiga aprovava
        QMessageBox.critical(None, "Erro — Editor", f"Não foi possível abrir {nome}")
        return app.exec()
    janela.show()
    if jeito == "erro-por-cima":
        QTimer.singleShot(1500, lambda: QMessageBox.critical(janela, f"Erro ao abrir {nome}", "arquivo danificado"))
    if jeito == "pergunta-por-cima":
        QTimer.singleShot(500, lambda: QMessageBox.question(janela, "Editor", "Continuar?"))
    if jeito == "fecha":
        QTimer.singleShot(2500, app.quit)
    if jeito == "sai-com-erro":
        QTimer.singleShot(1500, lambda: (print("formato desconhecido", file=sys.stderr), os._exit(3)))
    return app.exec()


CASOS = [       # jeito, tem de passar, o que o motivo tem de dizer, ambiente
    ("bom", True, "notas.txt", {}),
    ("bom", True, "notas.txt", {"QT_QPA_PLATFORM": "xcb"}),
    ("sem-extensao", True, "notas", {}),
    ("unica", True, "notas.txt", {}),
    ("ja-aberta", True, "notas.txt", {}),
    ("erro", False, "diálogo de erro", {}),
    ("erro", False, "diálogo de erro", {"QT_QPA_PLATFORM": "xcb"}),
    ("erro-por-cima", False, "diálogo de erro", {}),
    ("pergunta-por-cima", False, "diálogo sem explicação", {}),
    ("fecha", False, "sumiu sozinha", {}),
    ("sai-com-erro", False, "saiu com 3", {}),
    ("sem-nome", False, "nenhuma janela com o nome", {}),
]


# o que as ações do gros-mime chamam e os plugins, por grupo do corpus: não aparece no aplicativos.ini
DAS_ACOES = {
    "doc": "libemail-outlook-message-perl libemail-address-perl unrar dolphin okular-extra-backends libreoffice-qt6 libreoffice-l10n-pt-br",
    "img": "ghostscript kimageformat6-plugins qt6-image-formats-plugins libheif-plugin-libde265 libheif-plugin-aomdec qt6-svg-plugins",
    "comp": "qemu-system-x86 qemu-system-gui qemu-utils default-jre 7zip unrar unar udisks2 dolphin",
    "gis": "libreoffice-qt6 libreoffice-l10n-pt-br",
    "dados": "octave vitables visidata python3-pandas python3-pyarrow firefox externo:rstudio",
    "ros": "ros-lyrical-ros2cli ros-lyrical-ros2launch ros-lyrical-ros2run ros-lyrical-ros2bag ros-lyrical-rosbag2-storage-mcap "
           "ros-lyrical-rosbag2-storage-default-plugins ros-lyrical-std-msgs ros-lyrical-xacro ros-lyrical-robot-state-publisher "
           "ros-lyrical-joint-state-publisher-gui ros-lyrical-rviz2 ros-lyrical-rviz-default-plugins ros-lyrical-plotjuggler",
}


def pacotes(grupo: str) -> int:
    """O que abre as amostras do grupo no GROS, na forma que o abrir-chroot.sh recebe: pacote, flatpak:ID, externo:NOME."""
    import importlib.machinery
    import importlib.util
    raiz = Path(__file__).resolve().parent.parent
    carga = importlib.machinery.SourceFileLoader("checar_mime", str(raiz / "tools/checar-mime.py"))
    cm = importlib.util.module_from_spec(importlib.util.spec_from_loader("checar_mime", carga))
    sys.modules["checar_mime"] = cm
    carga.exec_module(cm)
    padroes, apps = cm.ler_mimeapps()[0]["Default Applications"], cm.ler_aplicativos()
    donos = [apps[padroes[a.mime][0]] for a in cm.corpus.AMOSTRAS if a.grupo == grupo and a.mime in padroes]
    if not donos:
        print(f"não há amostra do grupo {grupo}", file=sys.stderr)
        return 2
    nomes = {("" if canal == "deb" else canal + ":") + dono.split(" via ")[0] for canal, dono in donos if canal != "gros"}
    print(" ".join(sorted(nomes | set(DAS_ACOES.get(grupo, "").split()))))
    return 0


def main() -> int:
    sys.path.insert(0, "/usr/lib/gros/mime")
    import abrir as AB
    tela, ruins = AB.Tela(), 0

    def conferir(o_que: str, passou: bool, detalhe: object = "") -> None:
        nonlocal ruins
        ruins += not passou
        print(f"{'ok   ' if passou else 'FALHA'} {o_que}" + (f"  [{detalhe}]" if detalhe != "" else ""), flush=True)
    conferir("o KWin oferece captura (desenha com OpenGL)", tela.bus.name_has_owner("org.kde.KWin.ScreenShot2"))
    with tempfile.TemporaryDirectory() as d:
        os.environ["PEDIDO"] = d + "/pedido"
        arq = d + "/notas.txt"
        Path(arq).write_text("oi\n")
        servidor = subprocess.Popen([sys.executable, __file__, "servidor", "-"], start_new_session=True)
        time.sleep(3)
        for jeito, esperado, diz, amb in CASOS:
            png = SAIDA / f"{jeito}{'-xwayland' if amb else ''}.png"
            argv = ["env", *[f"{k}={v}" for k, v in amb.items()], sys.executable, __file__, jeito, arq]
            r = AB.abrir(argv, tela, arq, segundos=4, limite=12, captura=png)
            onde = " no XWayland" if amb else ""
            conferir(f"{jeito}{onde}: {'passa' if esperado else 'reprova'}", r.passou is esperado and diz in r.motivo, r)
            parte = cor_na_captura(png)
            conferir(f"{jeito}{onde}: a captura mostra {'a tela já sem a janela' if jeito in SEM_JANELA_NO_FIM else 'a janela'}",
                     png.exists() and (parte > 0.01) is (jeito not in SEM_JANELA_NO_FIM), r.sem_captura or f"{parte:.1%} da tela")
            sobraram = [j for j in tela.janelas() if not j["enfeite"]]
            conferir(f"{jeito}{onde}: a tela ficou limpa", not sobraram, sobraram or "")
        conferir("o programa que já estava aberto não foi morto", servidor.poll() is None)
        servidor.kill()
        r = AB.abrir([sys.executable, __file__, "sem-nome", arq], tela, arq, AB.Regra(titulo="^Editor$", motivo="x"), 4, 12)
        conferir("sem-nome com critério próprio: passa", r.passou and r.criterio == "critério próprio", r)
        r = AB.abrir([sys.executable, __file__, "sem-nome", arq], tela, None, segundos=4, limite=12)
        conferir("aberto pelo menu, sem arquivo: qualquer janela serve", r.passou, r)
        r = AB.abrir([sys.executable, __file__, "erro", arq], tela, None, segundos=4, limite=12)
        conferir("aberto pelo menu com erro: reprova", not r.passou, r)
    print("ABRIR NO KWIN:", "tudo certo" if not ruins else f"{ruins} falha(s)")
    return 1 if ruins else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["pacotes"]:
        sys.exit(pacotes(sys.argv[2]))
    sys.exit(programa(*sys.argv[1:3]) if len(sys.argv) > 2 else main())
