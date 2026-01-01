// O motor "executable" de mentira: só anota o que foi pedido. O teste responde chamando newData.
import QtQml
QtObject {
    property string engine
    property var connectedSources: []
    property var pedidos: []
    signal newData(string sourceName, var data)
    function connectSource(fonte) {
        if (connectedSources.includes(fonte))
            return;
        connectedSources = connectedSources.concat([fonte]);
        pedidos = pedidos.concat([fonte]);
    }
    function disconnectSource(fonte) {
        connectedSources = connectedSources.filter(f => f !== fonte);
    }
}
