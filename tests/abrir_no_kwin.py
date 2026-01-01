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


def main() -> int:
    sys.path.insert(0, "/usr/lib/gros/mime")
    import abrir as AB
    tela, ruins = AB.Tela(), 0

    def conferir(o_que: str, passou: bool, detalhe: object = "") -> None:
        nonlocal ruins
        ruins += not passou
        print(f"{'ok   ' if passou else 'FALHA'} {o_que}" + (f"  [{detalhe}]" if detalhe != "" else ""), flush=True)
    com_captura = tela.bus.name_has_owner("org.kde.KWin.ScreenShot2")
    if not com_captura:                         # sem OpenGL (máquina sem /dev/dri/renderD*) o KWin não oferece captura
        print("não conferido: as capturas, porque este KWin está sem OpenGL")
    with tempfile.TemporaryDirectory() as d:
        os.environ["PEDIDO"] = d + "/pedido"
        arq = d + "/notas.txt"
        Path(arq).write_text("oi\n")
        servidor = subprocess.Popen([sys.executable, __file__, "servidor", "-"], start_new_session=True)
        time.sleep(3)
        for jeito, esperado, diz, amb in CASOS:
            png = Path(d) / f"{jeito}{len(amb)}.png"
            argv = ["env", *[f"{k}={v}" for k, v in amb.items()], sys.executable, __file__, jeito, arq]
            r = AB.abrir(argv, tela, arq, segundos=4, limite=12, captura=png)
            onde = " no XWayland" if amb else ""
            conferir(f"{jeito}{onde}: {'passa' if esperado else 'reprova'}", r.passou is esperado and diz in r.motivo, r)
            if com_captura:
                conferir(f"{jeito}{onde}: tem captura", png.exists() and png.read_bytes()[:4] == b"\x89PNG" and png.stat().st_size > 2000,
                         r.sem_captura or png.stat().st_size)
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
    sys.exit(programa(*sys.argv[1:3]) if len(sys.argv) > 2 else main())
