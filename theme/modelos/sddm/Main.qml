// GERADO por theme/gerar.py a partir de theme/modelos/sddm/Main.qml — NÃO EDITE À MÃO.
// Tela de login do @nome@ para o SDDM 0.21 (greeter Qt 6). As cores vêm dos tokens do distro.conf.
// Variante: theme.conf -> variante = escuro | claro | auto (claro das 7h às 19h).
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Rectangle {
    id: raiz
    width: 1920
    height: 1080

    readonly property var paletas: ({
        "escuro": {
            "fundo": "@escuro.fundo@", "cartao": "@escuro.cartao@", "secundaria": "@escuro.secundaria@",
            "borda": "@escuro.borda@", "texto": "@escuro.texto@", "textoSecundario": "@escuro.texto_secundario@",
            "primaria": "@escuro.primaria@", "primariaHover": "@escuro.primaria_hover@",
            "primariaPressionada": "@escuro.primaria_pressionada@", "textoSobrePrimaria": "@escuro.texto_sobre_primaria@",
            "foco": "@escuro.link@", "negativo": "@escuro.negativo@", "aviso": "@escuro.destaque@"
        },
        "claro": {
            "fundo": "@claro.fundo@", "cartao": "@claro.cartao@", "secundaria": "@claro.secundaria@",
            "borda": "@claro.borda@", "texto": "@claro.texto@", "textoSecundario": "@claro.texto_secundario@",
            "primaria": "@claro.primaria@", "primariaHover": "@claro.primaria_hover@",
            "primariaPressionada": "@claro.primaria_pressionada@", "textoSobrePrimaria": "@claro.texto_sobre_primaria@",
            "foco": "@claro.link@", "negativo": "@claro.negativo@", "aviso": "@claro.destaque@"
        }
    })

    function lerConfig(chave, padrao) {
        var v = (typeof config !== "undefined" && config[chave] !== undefined) ? String(config[chave]) : ""
        return v.length > 0 ? v : padrao
    }

    readonly property string variante: {
        var v = lerConfig("variante", "escuro")
        if (v === "auto") {
            var h = new Date().getHours()
            return (h >= 7 && h < 19) ? "claro" : "escuro"
        }
        return v === "claro" ? "claro" : "escuro"
    }
    readonly property var cor: paletas[variante]
    readonly property string fonte: lerConfig("fonte", "@fonte@")
    property date agora: new Date()

    // tamanhos do papel de parede do tema. A conta é a do Plasma: a proporção mais perto da tela e, entre as iguais, a
    // largura mais perto (ampliar custa o dobro). Cortar o 16:9 numa tela 16:10 ou 4:3 comeria o focinho da onça.
    readonly property var papeis: @papeis@

    function fundo(valor) {
        if (!valor.endsWith("/"))
            return valor
        var melhor = papeis[0], menor = Infinity
        for (var i = 0; i < papeis.length; ++i) {
            var w = papeis[i][0], h = papeis[i][1]
            var d = Math.abs(w / h - width / height) * 25000 + (w >= width ? w - width : 2 * (width - w))
            if (d < menor) {
                menor = d
                melhor = papeis[i]
            }
        }
        return valor + melhor[0] + "x" + melhor[1] + ".jpg"
    }

    function entrar() {
        mensagem.text = ""
        sddm.login(usuario.currentText, senha.text, sessao.currentIndex)
    }

    color: cor.fundo

    Timer {
        interval: 1000
        running: true
        repeat: true
        onTriggered: raiz.agora = new Date()
    }

    Connections {
        target: sddm
        function onLoginFailed() {
            mensagem.text = "Senha incorreta. Tente de novo."
            senha.text = ""
            senha.forceActiveFocus()
        }
        function onInformationMessage(message) {
            mensagem.text = message
        }
    }

    Image {
        anchors.fill: parent
        source: raiz.fundo(raiz.variante === "claro" ? raiz.lerConfig("fundoClaro", "") : raiz.lerConfig("fundoEscuro", ""))
        fillMode: Image.PreserveAspectCrop
        sourceSize.width: raiz.width
        sourceSize.height: raiz.height
        smooth: true
    }

    Image {
        id: marca
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.margins: 40
        source: raiz.variante === "claro" ? raiz.lerConfig("marcaClaro", "marca-claro.svg")
                                          : raiz.lerConfig("marcaEscuro", "marca-escuro.svg")
        sourceSize.height: 48
        fillMode: Image.PreserveAspectFit
    }

    Text {
        anchors.right: parent.right
        anchors.verticalCenter: marca.verticalCenter
        anchors.rightMargin: 40
        text: sddm.hostName
        color: raiz.cor.textoSecundario
        font.family: raiz.fonte
        font.pixelSize: 16
    }

    // paleta comum dos controles: tudo herda daqui (Pane é um Control)
    component Cartao: Pane {
        padding: 24
        palette.window: raiz.cor.cartao
        palette.windowText: raiz.cor.texto
        palette.base: raiz.cor.fundo
        palette.alternateBase: raiz.cor.secundaria
        palette.text: raiz.cor.texto
        palette.button: raiz.cor.secundaria
        palette.buttonText: raiz.cor.texto
        palette.highlight: raiz.cor.primaria
        palette.highlightedText: raiz.cor.textoSobrePrimaria
        palette.placeholderText: raiz.cor.textoSecundario
        palette.mid: raiz.cor.borda
        palette.dark: raiz.cor.borda
        palette.light: raiz.cor.secundaria
        font.family: raiz.fonte
        font.pixelSize: 15
        background: Rectangle {
            radius: @raio_janela@
            color: raiz.cor.cartao
            border.color: raiz.cor.borda
            border.width: @borda_px@
        }
    }

    component Campo: Rectangle {
        property bool focado: false
        radius: @raio_botao@
        color: raiz.cor.fundo
        border.color: focado ? raiz.cor.foco : raiz.cor.borda
        border.width: focado ? 2 : @borda_px@
    }

    Cartao {
        id: cartao
        width: 420
        anchors.centerIn: parent
        padding: 32

        ColumnLayout {
            anchors.left: parent.left
            anchors.right: parent.right
            spacing: 14

            Text {
                Layout.alignment: Qt.AlignHCenter
                text: Qt.formatTime(raiz.agora, "HH:mm")
                color: raiz.cor.texto
                font.family: raiz.fonte
                font.pixelSize: 56
                font.weight: Font.Light
            }
            Text {
                Layout.alignment: Qt.AlignHCenter
                Layout.bottomMargin: 10
                text: raiz.agora.toLocaleDateString(Qt.locale("pt_BR"), "dddd, d 'de' MMMM")
                color: raiz.cor.textoSecundario
                font.family: raiz.fonte
                font.pixelSize: 16
            }

            ComboBox {
                id: usuario
                Layout.fillWidth: true
                Layout.preferredHeight: 44
                model: userModel
                textRole: "name"
                currentIndex: userModel.lastIndex >= 0 ? userModel.lastIndex : 0
                background: Campo { focado: usuario.activeFocus }
                KeyNavigation.tab: senha
            }

            TextField {
                id: senha
                Layout.fillWidth: true
                Layout.preferredHeight: 44
                echoMode: TextInput.Password
                placeholderText: "Senha"
                color: raiz.cor.texto
                placeholderTextColor: raiz.cor.textoSecundario
                selectionColor: raiz.cor.primaria
                selectedTextColor: raiz.cor.textoSobrePrimaria
                leftPadding: 14
                background: Campo { focado: senha.activeFocus }
                onAccepted: raiz.entrar()
                KeyNavigation.tab: botao
            }

            Button {
                id: botao
                Layout.fillWidth: true
                Layout.preferredHeight: 44
                text: "Entrar"
                onClicked: raiz.entrar()
                contentItem: Text {
                    text: botao.text
                    color: raiz.cor.textoSobrePrimaria
                    font.family: raiz.fonte
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: @raio_botao@
                    color: botao.down ? raiz.cor.primariaPressionada : (botao.hovered ? raiz.cor.primariaHover : raiz.cor.primaria)
                    border.color: raiz.cor.foco
                    border.width: botao.visualFocus ? 2 : 0
                }
            }

            Text {
                id: mensagem
                Layout.fillWidth: true
                visible: text.length > 0
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                color: raiz.cor.negativo
                font.family: raiz.fonte
                font.pixelSize: 14
            }

            Row {
                Layout.alignment: Qt.AlignHCenter
                spacing: 8
                visible: typeof keyboard !== "undefined" && keyboard.capsLock
                Text { text: "⚠"; color: raiz.cor.aviso; font.pixelSize: 16 }
                Text { text: "Caps Lock ligado"; color: raiz.cor.texto; font.family: raiz.fonte; font.pixelSize: 14 }
            }
        }
    }

    Cartao {
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        anchors.margins: 32
        padding: 10

        RowLayout {
            spacing: 10
            Text {
                text: "Sessão"
                color: raiz.cor.textoSecundario
                font.family: raiz.fonte
                font.pixelSize: 14
            }
            ComboBox {
                id: sessao
                Layout.preferredWidth: 240
                Layout.preferredHeight: 36
                model: sessionModel
                textRole: "name"
                currentIndex: sessionModel.lastIndex >= 0 ? sessionModel.lastIndex : 0
                background: Campo { focado: sessao.activeFocus }
            }
        }
    }

    component BotaoEnergia: Button {
        id: be
        flat: true
        contentItem: Text {
            text: be.text
            color: raiz.cor.texto
            font.family: raiz.fonte
            font.pixelSize: 14
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            radius: @raio_botao@
            color: be.down || be.hovered ? raiz.cor.secundaria : "transparent"
            border.color: raiz.cor.foco
            border.width: be.visualFocus ? 2 : 0
        }
    }

    Cartao {
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 32
        padding: 6
        visible: sddm.canSuspend || sddm.canReboot || sddm.canPowerOff

        RowLayout {
            spacing: 4
            BotaoEnergia { text: "Suspender"; visible: sddm.canSuspend; onClicked: sddm.suspend() }
            BotaoEnergia { text: "Reiniciar"; visible: sddm.canReboot; onClicked: sddm.reboot() }
            BotaoEnergia { text: "Desligar"; visible: sddm.canPowerOff; onClicked: sddm.powerOff() }
        }
    }

    Component.onCompleted: senha.forceActiveFocus()
}
