import QtQuick 2.0
import calamares.slideshow 1.0

Presentation {
    id: presentation
    Timer { interval: 12000; running: presentation.activatedInCalamares; repeat: true; onTriggered: presentation.goToNextSlide() }
    function onActivate() { }
    function onLeave() { }

    Slide {
        Rectangle { anchors.fill: parent; color: "#0F0F10" }
        Text { anchors.centerIn: parent; color: "#EDEBE6"; font.pixelSize: 28; horizontalAlignment: Text.AlignHCenter
               text: "GROS\nUbuntu + KDE Plasma + ROS 2, pronto para robótica." }
    }
    Slide {
        Rectangle { anchors.fill: parent; color: "#0F0F10" }
        Text { anchors.centerIn: parent; color: "#FDB913"; font.pixelSize: 24; horizontalAlignment: Text.AlignHCenter
               text: "Instalado não é rodando.\nBancos, Docker e serviços ficam parados até você pedir:\ngros svc start postgres" }
    }
    Slide {
        Rectangle { anchors.fill: parent; color: "#0F0F10" }
        Text { anchors.centerIn: parent; color: "#EDEBE6"; font.pixelSize: 24; horizontalAlignment: Text.AlignHCenter
               text: "Depois de reiniciar, abra um terminal e rode:\ngros doctor" }
    }
}
