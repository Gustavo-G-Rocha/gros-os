// GERADO por theme/gerar.py a partir de theme/modelos/calamares/show.qml — NÃO EDITE À MÃO.
// Slides do instalador do @nome@ (enquanto copia os arquivos).
import QtQuick
import calamares.slideshow 1.0

Presentation {
    id: presentation

    Timer {
        interval: 12000
        running: presentation.activatedInCalamares
        repeat: true
        onTriggered: presentation.goToNextSlide()
    }

    function onActivate() { }
    function onLeave() { }

    // O Slide do Calamares só ocupa a "área de conteúdo" (90% x 70% da tela, em 5%/20%) e o que sobra em volta
    // fica com o branco do QQuickWidget. O fundo é pintado aqui, na tela toda, e a Folha é um Slide inteiro.
    Rectangle { anchors.fill: parent; color: "@cor:fundo@" }

    component Folha: Slide {
        x: 0
        y: 0
        width: parent.width
        height: parent.height
    }
    component Frase: Text {
        color: "@cor:texto@"
        font.family: "@fonte@"
        font.pixelSize: 24
        horizontalAlignment: Text.AlignHCenter
    }

    Folha {
        Column {
            anchors.centerIn: parent
            spacing: 28
            Image {
                anchors.horizontalCenter: parent.horizontalCenter
                source: "welcome.png"
                height: 96
                fillMode: Image.PreserveAspectFit
            }
            Frase {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "Ubuntu + KDE Plasma + ROS 2, pronto para robótica."
            }
        }
    }
    Folha {
        Frase {
            anchors.centerIn: parent
            color: "@cor:primaria@"
            text: "Instalado não é rodando.\nBancos, Docker e serviços ficam parados até você pedir:\ngros svc start postgres"
        }
    }
    Folha {
        Frase {
            anchors.centerIn: parent
            text: "Depois de reiniciar, abra um terminal e rode:\ngros doctor"
        }
    }
}
