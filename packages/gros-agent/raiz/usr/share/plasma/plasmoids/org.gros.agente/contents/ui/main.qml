// Widget do agente do GROS (plano 5.8 e 6.3; ADR 0012 e 0043): estado, nível, pendências, últimas ações e emergência.
// Agente parado custa zero (plano 7.7): com o painel fechado o widget só olha, dentro do plasmashell, se o arquivo da
// parada de emergência existe e se o registro do agente cresceu. O `gros agent status json` (um Python) roda com o painel
// aberto ou depois que o registro cresceu, e nunca com o painel fechado em Modo ROS.
// Cores vêm só do tema (Kirigami.Theme): o laranja do agente é a neutralTextColor. Ele pinta ícone e faixa; letra não,
// porque no tema claro não chega a 4,5:1.
// Programas sempre pelo caminho absoluto: o agente escreve em ~/.local/bin, que vem antes no PATH da sessão, e um "gros"
// falso ali faria o botão de emergência mentir; um "konsole" falso pediria a sua senha.
pragma ComponentBehavior: Bound

import Qt.labs.folderlistmodel
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PlasmaComponents
import org.kde.plasma.extras as PlasmaExtras
import org.kde.plasma.plasma5support as P5Support
import org.kde.kirigami as Kirigami
import "logica.mjs" as Logica

PlasmoidItem {
    id: raiz

    readonly property string cmdEstado: "/usr/bin/gros agent status json"
    readonly property string cmdPorId: "/usr/bin/test -e /usr/lib/gros/agent/pendencias.py"
    property var estado: Logica.VAZIO
    property string erro: ""
    property string aviso: ""
    property bool porId: false          // este gros libera e dispensa pendência pelo id?
    property string vista: ""           // assinatura do registro na última consulta
    readonly property bool parado: parada.count > 0
    readonly property int nPendencias: estado.pendencias.length
    readonly property int nAvisos: estado.avisos.length
    readonly property bool chama: nPendencias + nAvisos > 0
    readonly property string resumo: {
        if (parado)
            return "PARADO (emergência)";
        if (erro !== "")
            return erro;
        const partes = estado.nivel < 0 ? [] : ["Nível " + estado.nivel + " — " + estado.nome_nivel];
        if (nPendencias > 0)
            partes.push(nPendencias + (nPendencias === 1 ? " pendência" : " pendências"));
        if (nAvisos > 0)
            partes.push("confira o registro do agente");
        return partes.join(" · ") || "Clique para ver o estado";
    }

    Plasmoid.icon: parado ? "process-stop" : (chama ? "dialog-warning" : "utilities-terminal")
    Plasmoid.status: parado || chama ? PlasmaCore.Types.NeedsAttentionStatus : PlasmaCore.Types.ActiveStatus
    toolTipMainText: "Agente do GROS"
    toolTipSubText: resumo

    onExpandedChanged: {
        if (expanded) {
            executor.connectSource(cmdPorId);
            consultar();
        }
    }

    function consultar() {
        vista = assinaturaDoRegistro();
        executor.connectSource(cmdEstado);
    }
    function agir(cmd: string) {
        if (cmd === "")
            return;
        aviso = "";
        executor.connectSource(cmd);
    }
    function assinaturaDoRegistro(): string {
        const arquivos = [];
        for (let i = 0; i < registro.count; i++)
            arquivos.push([registro.get(i, "fileName"), registro.get(i, "fileSize"), registro.get(i, "fileModified")]);
        return Logica.assinatura(arquivos);
    }

    P5Support.DataSource {
        id: executor
        engine: "executable"
        connectedSources: []
        onNewData: (fonte, dados) => {
            disconnectSource(fonte);
            if (fonte === raiz.cmdEstado) {
                const e = Logica.estadoDoJson(dados["stdout"]);
                if (e !== null)
                    raiz.estado = e;
                raiz.erro = e === null ? "gros agent status não respondeu" : "";
            } else if (fonte === raiz.cmdPorId) {
                raiz.porId = dados["exit code"] === 0;
            } else {
                if (dados["exit code"] !== 0)
                    raiz.aviso = String(dados["stderr"]).trim().split("\n").pop() || "o comando falhou";
                raiz.consultar();
            }
        }
    }

    // o agent.disabled nasce e some na pasta: o FolderListModel é avisado na hora, sem ninguém perguntar
    FolderListModel {
        id: parada
        folder: "file:///etc/gros"
        nameFilters: ["agent.disabled"]
        showDirs: false
    }
    // já uma linha a mais num arquivo não avisa ninguém: inverter a ordem faz o modelo reler tamanho e data
    FolderListModel {
        id: registro
        folder: "file:///var/log/gros/agent/registro"
        nameFilters: ["*.jsonl"]
        showDirs: false
        onStatusChanged: {
            if (status === FolderListModel.Ready && ronda.comecou && !raiz.expanded && raiz.assinaturaDoRegistro() !== raiz.vista && !modo.ros())
                raiz.consultar();
        }
    }
    // marca do Modo ROS, lida sem abrir processo (dois endereços do mesmo arquivo: igual ao anterior, o Qt não relê)
    TextEdit {
        id: modo
        visible: false
        textFormat: TextEdit.PlainText
        function ros(): bool {
            const url = "file:///run/gros/modo";
            textDocument.source = textDocument.source.toString() === url ? "file:///run/gros/./modo" : url;
            return textDocument.status === TextDocument.Loaded && text.startsWith("ros");
        }
    }
    Timer {
        id: ronda
        property bool comecou: false    // nada de Python no meio do login
        interval: 60000
        running: !raiz.expanded
        repeat: true
        onTriggered: {
            comecou = true;
            registro.sortReversed = !registro.sortReversed;
        }
    }
    Timer {
        interval: 10000
        running: raiz.expanded
        repeat: true
        onTriggered: raiz.consultar()
    }

    compactRepresentation: MouseArea {
        id: compacto
        property bool estavaAberto: false
        hoverEnabled: true
        Accessible.role: Accessible.Button
        Accessible.name: "Agente do GROS: " + raiz.resumo
        onPressed: estavaAberto = raiz.expanded
        onClicked: raiz.expanded = !estavaAberto

        Kirigami.Icon {
            objectName: "iconeDoAgente"
            anchors.fill: parent
            source: raiz.parado ? "process-stop-symbolic" : (raiz.chama ? "dialog-warning-symbolic" : "utilities-terminal-symbolic")
            fallback: Plasmoid.icon
            isMask: true
            color: raiz.parado ? Kirigami.Theme.negativeTextColor : (raiz.chama ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.textColor)
            active: compacto.containsMouse
        }
    }

    // texto com a faixa laranja do agente na frente: aviso ou pendência
    component Chamada: RowLayout {
        id: chamada
        required property string texto
        Layout.fillWidth: true
        spacing: Kirigami.Units.smallSpacing
        Rectangle {
            Layout.fillHeight: true
            Layout.preferredWidth: Kirigami.Units.smallSpacing
            radius: width / 2
            color: Kirigami.Theme.neutralTextColor
        }
        PlasmaComponents.Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            maximumLineCount: 4
            elide: Text.ElideRight
            textFormat: Text.PlainText
            text: chamada.texto
        }
    }

    fullRepresentation: PlasmaExtras.Representation {
        Layout.preferredWidth: Kirigami.Units.gridUnit * 22
        Layout.preferredHeight: Kirigami.Units.gridUnit * 28
        Layout.minimumWidth: Kirigami.Units.gridUnit * 16

        header: PlasmaExtras.PlasmoidHeading {
            Kirigami.Heading {
                level: 2
                text: "Agente do GROS"
            }
        }

        contentItem: ColumnLayout {
            spacing: Kirigami.Units.smallSpacing

            PlasmaComponents.Label {
                Layout.fillWidth: true
                font.bold: true
                wrapMode: Text.Wrap
                color: raiz.parado || raiz.erro !== "" ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
                text: raiz.parado ? "PARADO (emergência): o portão nega tudo" : (raiz.erro || "Nível " + raiz.estado.nivel + " — " + raiz.estado.nome_nivel)
            }
            PlasmaComponents.Label {
                Layout.fillWidth: true
                opacity: 0.8
                text: "Perfil do plano: " + raiz.estado.plano
            }
            PlasmaComponents.Label {
                objectName: "remoto"
                Layout.fillWidth: true
                visible: text !== ""
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: Logica.textoRemoto(raiz.estado.remote)
            }

            PlasmaComponents.ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth

                ColumnLayout {
                    width: parent.width
                    spacing: Kirigami.Units.smallSpacing

                    Repeater {
                        model: raiz.estado.avisos
                        delegate: Chamada {
                            required property var modelData
                            texto: "Atenção: " + modelData
                        }
                    }
                    Kirigami.Heading {
                        level: 4
                        text: "Pendências (" + raiz.nPendencias + ")"
                    }
                    Repeater {
                        model: raiz.estado.pendencias.slice(0, 5)
                        delegate: ColumnLayout {
                            id: pendencia
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 0
                            Chamada {
                                texto: String(pendencia.modelData.resumo)
                            }
                            RowLayout {
                                Layout.alignment: Qt.AlignRight
                                visible: raiz.porId && Logica.comandoLiberar(pendencia.modelData.id) !== ""
                                PlasmaComponents.Button {
                                    objectName: "liberar"
                                    icon.name: "utilities-terminal"
                                    text: "Liberar…"
                                    onClicked: raiz.agir(Logica.comandoLiberar(pendencia.modelData.id))
                                }
                                PlasmaComponents.Button {
                                    objectName: "dispensar"
                                    icon.name: "dialog-cancel"
                                    text: "Dispensar"
                                    onClicked: raiz.agir(Logica.comandoDispensar(pendencia.modelData.id))
                                }
                            }
                        }
                    }
                    PlasmaComponents.Label {
                        visible: raiz.nPendencias === 0
                        opacity: 0.7
                        text: "nada esperando você"
                    }

                    Kirigami.Heading {
                        level: 4
                        text: "Últimas ações"
                    }
                    Repeater {
                        model: raiz.estado.ultimas_acoes.slice(0, 5)
                        delegate: PlasmaComponents.Label {
                            required property var modelData
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                            text: (modelData.resultado === "falhou" ? "✗ " : "• ") + modelData.resumo
                        }
                    }
                }
            }

            PlasmaComponents.Label {
                Layout.fillWidth: true
                visible: raiz.aviso !== ""
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                color: Kirigami.Theme.negativeTextColor
                text: raiz.aviso
            }
            PlasmaComponents.Button {
                objectName: "parar"
                Layout.fillWidth: true
                visible: !raiz.parado
                icon.name: "process-stop"
                text: "Parar o agente (emergência) · Meta+Shift+C"
                onClicked: raiz.agir("/usr/bin/gros agent stop")
            }
            PlasmaComponents.Button {
                Layout.fillWidth: true
                visible: raiz.parado
                icon.name: "media-playback-start"
                text: "Retomar (pede a sua senha)"
                onClicked: raiz.agir("/usr/bin/konsole --hold -e /usr/bin/gros agent start")
            }
            RowLayout {
                Layout.fillWidth: true
                PlasmaComponents.Button {
                    Layout.fillWidth: true
                    icon.name: "utilities-terminal"
                    text: "Operador (Meta+C)"
                    onClicked: raiz.agir("/usr/lib/gros/agent/terminal.py")
                }
                PlasmaComponents.Button {
                    Layout.fillWidth: true
                    icon.name: "view-history"
                    text: "Mudanças"
                    onClicked: raiz.agir("/usr/bin/konsole --hold -e /usr/bin/gros changes list")
                }
            }
        }
    }
}
