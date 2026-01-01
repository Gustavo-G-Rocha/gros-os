import QtQuick
Item {
    component Icone: QtObject {
        property string name
    }
    property string text
    property bool checkable
    property bool checked
    readonly property Icone icon: Icone {}
    signal clicked
}
