// GERADO por theme/gerar.py a partir de theme/modelos/lnf/Splash.qml — NÃO EDITE À MÃO.
// Splash do @nome@: só a marca e uma barra de progresso (plano 7.2: splash simples). Sem Kirigami.
import QtQuick

Rectangle {
    id: raiz
    color: "@cor:fundo@"

    // o ksplashqml avança "stage" de 1 a 6 enquanto a sessão sobe
    property int stage

    Image {
        id: marca
        anchors.centerIn: parent
        anchors.verticalCenterOffset: -24
        source: "images/marca.svg"
        sourceSize.width: 112
        sourceSize.height: 112
        asynchronous: true
    }

    Rectangle {
        id: trilho
        anchors.top: marca.bottom
        anchors.topMargin: 48
        anchors.horizontalCenter: parent.horizontalCenter
        width: 200
        height: 4
        radius: 2
        color: "@cor:trilho@"

        Rectangle {
            height: parent.height
            radius: parent.radius
            width: parent.width * Math.min(1, Math.max(0, raiz.stage) / 6)
            color: "@cor:barra@"
            Behavior on width {
                NumberAnimation { duration: @animacao_ms@ }
            }
        }
    }
}
