// GERADO por theme/gerar.py a partir de theme/modelos/lnf/layout.js — NÃO EDITE À MÃO.
// Layout do @nome@ (plano 6.6): painel inferior flutuante de @painel_px@ px com
// lançador · gerenciador de tarefas só com ícones · widget GROS · widget do agente · bandeja · relógio. Área de
// trabalho sem ícones.
// Roda uma vez, na primeira sessão do usuário (ou ao aplicar o tema global com "layout" marcado).
// Os favoritos do lançador ficam em /etc/xdg/kicker-extra-favoritesrc.

var painel = new Panel
painel.location = "bottom"
painel.height = @painel_px@
painel.floating = true
painel.opacity = "opaque"    // sem transparência (plano 6.5); a sombra pequena é do /etc/xdg/breezerc do gros-desktop

var lancador = painel.addWidget("org.kde.plasma.kickoff")
lancador.currentConfigGroup = ["General"]
lancador.writeConfig("icon", "gros")

var tarefas = painel.addWidget("org.kde.plasma.icontasks")
tarefas.currentConfigGroup = ["General"]
tarefas.writeConfig("launchers", ["applications:org.kde.konsole.desktop", "preferred://filemanager", "preferred://browser"])
tarefas.writeConfig("showOnlyCurrentDesktop", false)

painel.addWidget("org.kde.plasma.marginsseparator")
// ao lado da bandeja (plano 6.6): o widget GROS (gros-desktop: Modo ROS, tema, serviços) e o do agente (gros-agent:
// estado, pendências, emergência). O gros-theme não depende de nenhum dos dois: sem o plasmoide instalado, não entra
// (nada de widget quebrado).
var doGros = ["org.gros.sistema", "org.gros.agente"]
for (var w = 0; w < doGros.length; w++) {
    if (typeof knownWidgetTypes !== "undefined" && knownWidgetTypes.indexOf(doGros[w]) >= 0) {
        painel.addWidget(doGros[w])
    }
}
painel.addWidget("org.kde.plasma.systemtray")
painel.addWidget("org.kde.plasma.digitalclock")

var mesas = desktopsForActivity(currentActivity())
for (var i = 0; i < mesas.length; i++) {
    mesas[i].wallpaperPlugin = "org.kde.image"
}
