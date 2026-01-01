// PlasmoidItem de mentira: o teste troca "Plasmoid." (anexo que só o C++ do Plasma tem) por "anexo.".
import QtQuick
Item {
    id: item
    component Anexo: QtObject {
        property string icon
        property int status
    }
    readonly property Anexo anexo: Anexo {}
    property bool expanded: false
    property string toolTipMainText
    property string toolTipSubText
    property Component compactRepresentation
    property Component fullRepresentation
    Loader {
        sourceComponent: item.compactRepresentation
    }
    Loader {
        active: item.expanded
        sourceComponent: item.fullRepresentation
    }
}
