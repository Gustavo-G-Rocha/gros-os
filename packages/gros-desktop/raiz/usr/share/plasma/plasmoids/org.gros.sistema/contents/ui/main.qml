// Widget GROS (plano 6.6; ADR 0043): Modo ROS, tema e serviços sob demanda. Funciona sem o gros-agent.
// Com o painel fechado não abre processo nenhum: só relê as duas marcas do Modo ROS, dentro do próprio plasmashell.
// Cores vêm só do tema (Kirigami.Theme). O âmbar aparece preenchendo, com o texto da seleção por cima: como cor de
// letra ele não passa no contraste do tema claro (plano 6.2).
pragma ComponentBehavior: Bound

import QtCore
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.components as PlasmaComponents
import org.kde.plasma.extras as PlasmaExtras
import org.kde.plasma.plasma5support as P5Support
import org.kde.kirigami as Kirigami
import "logica.mjs" as Logica

PlasmoidItem {
    id: raiz

    property string modo: "normal"
    property string tema: ""
    property var servicos: []
    property bool svcRespondeu: true
    property string aviso: ""
    readonly property bool ocupado: executor.acoes > 0
    readonly property bool ros: modo === "ros"
    readonly property string nomeDoModo: ros ? "Modo ROS ligado" : (modo === "dev" ? "Modo dev ligado" : "Modo normal")

    readonly property string cmdTema: "/usr/bin/gros theme status"
    readonly property string cmdServicos: "/usr/bin/gros svc status --json"

    Plasmoid.icon: "applications-engineering"
    toolTipMainText: "GROS"
    toolTipSubText: nomeDoModo + " · Meta+R liga e desliga o Modo ROS"

    onExpandedChanged: {
        if (expanded)
            atualizar();
    }

    function atualizar() {
        executor.connectSource(cmdTema);
        executor.connectSource(cmdServicos);
    }
    function agir(cmd: string) {
        if (cmd === "" || executor.connectedSources.includes(cmd))
            return;
        aviso = "";
        executor.acoes++;
        executor.connectSource(cmd);
    }

    P5Support.DataSource {
        id: executor
        property int acoes: 0
        engine: "executable"
        connectedSources: []
        onNewData: (fonte, dados) => {
            const saida = dados["stdout"];
            disconnectSource(fonte);
            if (fonte === raiz.cmdTema) {
                raiz.tema = Logica.temaDoStatus(saida);
            } else if (fonte === raiz.cmdServicos) {
                const lista = Logica.servicosDoJson(saida);
                raiz.svcRespondeu = lista !== null;
                raiz.servicos = lista || [];
            } else {
                acoes--;
                raiz.aviso = Logica.falha(fonte, dados["exit code"], dados["stderr"]);
                raiz.atualizar();
            }
        }
    }

    // O QML não tem leitor de arquivo (o XMLHttpRequest local vem desligado no Qt 6); o documento de um TextEdit tem.
    // Dois endereços do mesmo arquivo, alternados: igual ao anterior, o Qt não relê.
    component Marca: TextEdit {
        required property string caminho
        property int pular: 0
        visible: false
        textFormat: TextEdit.PlainText
        function reler() {
            if (pular > 0) {
                pular--;
                return;
            }
            const url = "file://" + caminho;
            textDocument.source = textDocument.source.toString() === url ? url.replace("/gros/modo", "/gros/./modo") : url;
            if (textDocument.status === TextDocument.ReadError) {
                clear();
                pular = 20;             // ainda não existe: cada tentativa deixa uma linha no journal
            }
        }
    }
    Marca {
        id: marcaDoSistema
        caminho: "/run/gros/modo"
    }
    Marca {
        id: marcaDaSessao
        caminho: StandardPaths.writableLocation(StandardPaths.RuntimeLocation).toString().replace("file://", "") + "/gros/modo"
    }
    Timer {
        interval: 1500
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: {
            marcaDoSistema.reler();
            marcaDaSessao.reler();
            raiz.modo = Logica.modoDasMarcas([marcaDoSistema.text, marcaDaSessao.text]);
        }
    }
    Timer {
        interval: 10000
        running: raiz.expanded
        repeat: true
        onTriggered: raiz.atualizar()
    }

    compactRepresentation: MouseArea {
        id: compacto
        property bool estavaAberto: false
        hoverEnabled: true
        Accessible.role: Accessible.Button
        Accessible.name: "GROS: " + raiz.nomeDoModo
        onPressed: estavaAberto = raiz.expanded
        onClicked: raiz.expanded = !estavaAberto

        Rectangle {
            objectName: "indicadorRos"
            anchors.centerIn: parent
            width: Math.min(parent.width, parent.height)
            height: width
            radius: Kirigami.Units.cornerRadius
            color: Kirigami.Theme.highlightColor
            visible: raiz.ros
        }
        Kirigami.Icon {
            anchors.fill: parent
            anchors.margins: raiz.ros ? Kirigami.Units.smallSpacing : 0
            source: "applications-engineering-symbolic"
            fallback: "applications-engineering"
            isMask: true
            color: raiz.ros ? Kirigami.Theme.highlightedTextColor : Kirigami.Theme.textColor
            active: compacto.containsMouse
        }
    }

    fullRepresentation: PlasmaExtras.Representation {
        Layout.preferredWidth: Kirigami.Units.gridUnit * 20
        Layout.preferredHeight: Kirigami.Units.gridUnit * 24
        Layout.minimumWidth: Kirigami.Units.gridUnit * 16
        Layout.minimumHeight: Kirigami.Units.gridUnit * 18
        collapseMarginsHint: true

        header: PlasmaExtras.PlasmoidHeading {
            RowLayout {
                anchors.fill: parent
                Kirigami.Heading {
                    Layout.fillWidth: true
                    level: 2
                    text: "GROS"
                }
                PlasmaComponents.BusyIndicator {
                    visible: raiz.ocupado
                    implicitHeight: Kirigami.Units.iconSizes.smallMedium
                    implicitWidth: implicitHeight
                }
            }
        }

        contentItem: ColumnLayout {
            spacing: Kirigami.Units.smallSpacing

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: linhaDoModo.implicitHeight + 2 * Kirigami.Units.largeSpacing
                radius: Kirigami.Units.cornerRadius
                color: raiz.ros ? Kirigami.Theme.highlightColor : Kirigami.Theme.alternateBackgroundColor

                RowLayout {
                    id: linhaDoModo
                    anchors.fill: parent
                    anchors.margins: Kirigami.Units.largeSpacing
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0
                        PlasmaComponents.Label {
                            Layout.fillWidth: true
                            font.bold: true
                            color: raiz.ros ? Kirigami.Theme.highlightedTextColor : Kirigami.Theme.textColor
                            text: raiz.nomeDoModo
                        }
                        PlasmaComponents.Label {
                            Layout.fillWidth: true
                            wrapMode: Text.Wrap
                            color: raiz.ros ? Kirigami.Theme.highlightedTextColor : Kirigami.Theme.textColor
                            text: raiz.modo === "normal" ? "O Modo ROS tira do caminho o que disputa com a simulação." : "Desligar devolve o que foi parado."
                        }
                    }
                    PlasmaComponents.Button {
                        objectName: "botaoModo"
                        enabled: !raiz.ocupado
                        text: raiz.modo === "normal" ? "Ligar" : "Desligar"
                        Accessible.name: text + " o Modo ROS"
                        onClicked: raiz.agir("/usr/bin/gros mode " + (raiz.modo === "normal" ? "ros" : "normal") + " --notificar")
                    }
                }
            }

            Kirigami.Heading {
                level: 4
                text: "Tema"
            }
            RowLayout {
                Layout.fillWidth: true
                Repeater {
                    model: [["dark", "Escuro"], ["light", "Claro"], ["auto", "Automático"]]
                    delegate: PlasmaComponents.Button {
                        required property var modelData
                        objectName: "tema-" + modelData[0]
                        Layout.fillWidth: true
                        checkable: true
                        checked: raiz.tema === modelData[0]
                        enabled: !raiz.ocupado
                        text: modelData[1]
                        onClicked: {
                            checked = Qt.binding(() => raiz.tema === modelData[0]);
                            raiz.agir("/usr/bin/gros theme " + modelData[0]);
                        }
                    }
                }
            }

            Kirigami.Heading {
                level: 4
                text: "Serviços"
            }
            PlasmaComponents.ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth

                ColumnLayout {
                    width: parent.width
                    spacing: Kirigami.Units.smallSpacing
                    Repeater {
                        model: raiz.servicos
                        delegate: RowLayout {
                            id: linhaDoServico
                            required property var modelData
                            Layout.fillWidth: true
                            PlasmaComponents.Label {
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                textFormat: Text.PlainText
                                font.bold: linhaDoServico.modelData.ativo
                                text: linhaDoServico.modelData.nome + (linhaDoServico.modelData.ativo ? " · ligado" : " · parado")
                            }
                            PlasmaComponents.Button {
                                objectName: "servico-" + linhaDoServico.modelData.nome
                                enabled: !raiz.ocupado
                                text: linhaDoServico.modelData.ativo ? "Parar" : "Ligar"
                                Accessible.name: text + " " + linhaDoServico.modelData.nome
                                onClicked: raiz.agir(Logica.comandoServico(linhaDoServico.modelData))
                            }
                        }
                    }
                    PlasmaComponents.Label {
                        objectName: "semServicos"
                        Layout.fillWidth: true
                        visible: raiz.servicos.length === 0
                        opacity: 0.7
                        wrapMode: Text.Wrap
                        text: raiz.svcRespondeu ? "Nenhum serviço sob demanda instalado." : "O gros svc status não respondeu."
                    }
                }
            }
            PlasmaComponents.Label {
                objectName: "aviso"
                Layout.fillWidth: true
                visible: raiz.aviso !== ""
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                color: Kirigami.Theme.negativeTextColor
                text: raiz.aviso
            }
        }
    }
}
