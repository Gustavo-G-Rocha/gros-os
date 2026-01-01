pragma Singleton
import QtQuick
QtObject {
    readonly property int gridUnit: 18
    readonly property int smallSpacing: 4
    readonly property int largeSpacing: 8
    readonly property int cornerRadius: 5
    readonly property QtObject iconSizes: QtObject {
        readonly property int smallMedium: 22
    }
}
