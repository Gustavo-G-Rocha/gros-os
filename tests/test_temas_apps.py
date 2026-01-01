"""Temas dos aplicativos (ADR 0028): tudo sai dos tokens, passa no contraste e chega ao programa no lugar que ele lê.

O que só o programa de verdade prova (Konsole, Kate, VS Code, Firefox, RViz e Gazebo abertos) está em tests/temas-apps.sh.
"""
import configparser
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "theme"))

import aplicativos  # noqa: E402
import gerar  # noqa: E402

CONF = RAIZ / "distro.conf"
MODOS = ("escuro", "claro")


def carregar(nome, caminho):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


A = carregar("gros_tema_apps", RAIZ / "tools/gros/cli/_tema_apps.py")


def ini(caminho):
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str
    assert cp.read(caminho, encoding="utf-8"), caminho
    return cp


def fundo_rviz(modo):
    """A linha que o .rviz tem de ter, tirada do distro.conf de agora."""
    return "Background Color: " + "; ".join(map(str, A.rgb(gerar.ler_tokens(CONF)["temas"][modo]["fundo"])))


@pytest.fixture(scope="module")
def temas():
    return gerar.ler_tokens(CONF)["temas"]


@pytest.fixture(scope="module")
def saida(tmp_path_factory):
    d = tmp_path_factory.mktemp("tema")
    gerar.gerar(CONF, d, identidade_visual=False)
    return d


# ---------------------------------------------------------------- contraste e tokens

def test_todo_par_do_esquema_do_kde_e_conferido(temas):
    """Um token que piora qualquer texto de qualquer grupo derruba a geração, com o nome do par."""
    ruim = {m: dict(t) for m, t in temas.items()}
    ruim["claro"]["texto_secundario"] = "#6A6A68"             # o que valia antes: 4,15:1 em cima de botão
    falhas = gerar.checar({"temas": ruim})
    assert any("Colors:Button: ForegroundInactive sobre BackgroundNormal" in f for f in falhas), falhas
    ruim["claro"] = dict(temas["claro"], link_visitado=temas["claro"]["destaque"])
    assert any("ForegroundVisited" in f for f in gerar.checar({"temas": ruim}))
    ruim["claro"] = dict(temas["claro"], contorno=temas["claro"]["primaria"])
    assert any("DecorationHover" in f for f in gerar.checar({"temas": ruim}))
    for t in temas.values():
        conferidos = {(a, b) for a, b, _, _ in gerar.pares_obrigatorios(t)}
        for grupo, c in gerar.grupos_kde(t).items():
            for papel, cor in c.items():
                if not papel.startswith("Background"):
                    assert {(cor, c["BackgroundNormal"]), (cor, c["BackgroundAlternate"])} <= conferidos, (grupo, papel)


def test_terminal_vem_do_distro_conf(temas, tmp_path):
    e, c = temas["escuro"], temas["claro"]
    assert dict(zip(gerar.CORES_TERMINAL, e["_terminal"]))["amarelo"] == (e["primaria"], e["primaria_hover"])
    assert dict(zip(gerar.CORES_TERMINAL, c["_terminal"]))["amarelo"][0] == c["contorno"]
    ruim = tmp_path / "distro.conf"
    ruim.write_text(CONF.read_text(encoding="utf-8").replace("verde = positivo", "verde = verdinho", 1), encoding="utf-8")
    with pytest.raises(ValueError, match="verde = verdinho"):
        gerar.ler_tokens(ruim)


def _cores_json(d):
    if isinstance(d, dict):
        for v in d.values():
            yield from _cores_json(v)
    elif isinstance(d, list):
        for v in d:
            yield from _cores_json(v)
    elif isinstance(d, str) and d.startswith("#"):
        yield d


def test_so_cor_de_token_nos_aplicativos(saida, temas):
    vistos = 0
    for arq in [*(saida / "aplicativos").rglob("*.json"), *(saida / "aplicativos").rglob("*.theme")]:
        permitidas = {c for t in temas.values() for c in t.values() if isinstance(c, str) and c.startswith("#")}
        permitidas |= {c for t in temas.values() for par in t["_terminal"] for c in par}
        for cor in _cores_json(json.loads(arq.read_text(encoding="utf-8"))):
            # com transparência: #RRGGBBAA no VS Code, #AARRGGBB no Kate
            base = cor if len(cor) == 7 else "#" + cor[3:] if arq.suffix == ".theme" else cor[:7]
            assert base in permitidas, (arq.name, cor)
            vistos += 1
    assert vistos > 400


@pytest.mark.parametrize("token", ["fundo", "primaria"])
def test_mudar_um_token_muda_todos_os_aplicativos(tmp_path, saida, temas, token):
    velho, novo = temas["escuro"][token], "#123456" if token == "fundo" else "#FEDCBA"
    conf = tmp_path / "distro.conf"
    conf.write_text(CONF.read_text(encoding="utf-8").replace(f"\n{token} = {velho}", f"\n{token} = {novo}", 1), encoding="utf-8")
    gerar.gerar(conf, tmp_path / "s", identidade_visual=False)
    mudaram = {str(p.relative_to(tmp_path / "s")).replace(os.sep, "/") for p in (tmp_path / "s").rglob("*")
               if p.is_file() and p.read_bytes() != (saida / p.relative_to(tmp_path / "s")).read_bytes()}
    esperados = {"aplicativos/vscode/temas/escuro.json", "aplicativos/kate/gros-escuro.theme", "aplicativos/tema.json",
                 "aplicativos/firefox/tema/manifest.json", "konsole/GROS.colorscheme", "color-schemes/GrosDark.colors"}
    assert esperados <= mudaram


# ---------------------------------------------------------------- Konsole

def test_perfis_do_konsole(saida, temas):
    e = temas["escuro"]
    abas = {"GROS": None, "GROS-ROS": e["primaria"], "GROS-Claude": e["destaque"], "GROS-Embarcados": e["texto_secundario"]}
    for arq, aba in abas.items():
        cp = ini(saida / f"konsole/{arq}.profile")
        assert cp["Appearance"]["ColorScheme"] == "GROS"               # o que segue o tema
        assert cp["Appearance"].get("TabColor") == aba                 # o Konsole 25.12 só lê em [Appearance]
        assert "TabColor" not in cp["General"]
    assert ini(saida / "konsole/GROS-Claro.profile")["Appearance"]["ColorScheme"] == "GrosLight"
    # os dois lados do esquema GROS só diferem do fixo no nome
    for arq, fixo in (("konsole/GROS.colorscheme", "GrosDark"), ("aplicativos/konsole/GROS-claro.colorscheme", "GrosLight")):
        a, b = ini(saida / arq), ini(saida / f"konsole/{fixo}.colorscheme")
        a["General"].pop("Description"), b["General"].pop("Description")
        assert {s: dict(a[s]) for s in a} == {s: dict(b[s]) for s in b}
    nomes = {ini(p)["General"]["Name"] for p in (saida / "konsole").glob("*.profile")}
    assert set(A.FIXO.values()) <= nomes
    barra = ini(RAIZ / "packages/gros-desktop/raiz/etc/xdg/konsolerc")["TabBar"]["TabBarVisibility"]
    assert barra == "AlwaysShowTabBar"                                 # sem a barra a cor da aba não aparece


PERFIS = {"GROS.profile": "GROS", "GROS-ROS.profile": "GROS ROS", "GROS-Claude.profile": "GROS Claude",
          "GROS-Embarcados.profile": "GROS Embarcados"}


@pytest.fixture
def casa(tmp_path, monkeypatch, saida):
    """Um usuário com o gros-theme instalado."""
    tema = tmp_path / "tema"
    (tema / "konsole").mkdir(parents=True)
    shutil.copy(saida / "aplicativos/tema.json", tema)
    shutil.copy(saida / "aplicativos/konsole/GROS-claro.colorscheme", tema / "konsole")
    (tmp_path / "xdg").mkdir()
    (tmp_path / "xdg/kdeglobals").write_text("[General]\nColorScheme=GrosDark\n", encoding="utf-8")
    shutil.copytree(saida / "konsole", tmp_path / "usr/konsole")
    for k, v in {"GROS_TEMA": tema, "GROS_XDG_SISTEMA": tmp_path / "xdg", "XDG_CONFIG_HOME": tmp_path / "cfg", "HOME": tmp_path,
                 "USERPROFILE": tmp_path, "XDG_DATA_HOME": tmp_path / "dados"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "usr") if os.name == "posix" else "")
    if os.name != "posix":                                             # "C:\\..." tem dois-pontos: aponta direto
        monkeypatch.setattr(A, "perfis_que_seguem", lambda: dict(PERFIS))
    return tmp_path


def escolher(casa, esquema, onde="cfg"):
    p = casa / onde / "kdeglobals"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"[Colors:Header][Inactive]\nx=1\n[General]\nColorScheme={esquema}\n", encoding="utf-8")


def test_modo_em_uso_segue_a_ordem_do_plasma(casa):
    assert A.modo() == "escuro"                                        # só o /etc/xdg
    escolher(casa, "GrosLight", "cfg/kdedefaults")                     # onde o tema global grava
    assert A.modo() == "claro"
    escolher(casa, "GrosDark")                                         # o do usuário vence
    assert A.modo() == "escuro"
    (casa / "cfg/kdeglobals").write_text("[Colors:Window]\nBackgroundNormal=239,240,241\n[General]\nColorScheme=BreezeLight\n")
    assert A.modo() == "claro"                                         # tema de fora: pelo fundo das janelas
    (casa / "cfg/kdeglobals").write_text("[General]\nColorScheme=Outro\n[Colors:Window]\nBackgroundNormal=lixo\n")
    assert A.modo() == "escuro"


class KonsoleFalso:
    """As sessões de dois programas com terminal, como o busctl as mostra."""

    def __init__(self):
        self.sessoes = {("org.kde.konsole-10", "/Sessions/1"): "GROS ROS", ("org.kde.konsole-10", "/Sessions/2"): "Meu perfil",
                        ("org.kde.dolphin-7", "/Sessions/1"): "GROS"}
        self.trocas = []

    def __call__(self, *a):
        if a[-1] == "list":
            return "org.kde.konsole-10  10 konsole\norg.kde.dolphin-7 7 dolphin\norg.kde.konsole.outro 9 x\n:1.5 10 konsole\n"
        servico, caminho, _iface, metodo = a[1:5]
        if metodo == "Introspect":
            assert caminho == "/Sessions"
            return r's "<node>\n' + "".join(rf'  <node name=\"{c[10:]}\"/>\n' for s, c in self.sessoes if s == servico) + '</node>\n"\n'
        if metodo == "profile":
            return f's "{self.sessoes[servico, caminho]}"\n'
        self.trocas.append((servico, caminho, a[-1]))
        return ""


def test_konsole_troca_com_o_tema_inclusive_o_aberto(casa, monkeypatch):
    k = KonsoleFalso()
    monkeypatch.setattr(A, "busctl", k)
    meu = casa / "dados/konsole/GROS.colorscheme"
    A.seguir(0)
    assert not meu.exists() and not k.trocas                           # no escuro o do pacote já serve
    escolher(casa, "GrosLight")
    A.seguir(0)
    assert meu.read_bytes() == (casa / "tema/konsole/GROS-claro.colorscheme").read_bytes()
    # todos soltam o esquema antes de o primeiro voltar: enquanto um terminal o usa, o Konsole não relê
    assert [t[2] for t in k.trocas if t[0] == "org.kde.konsole-10"] == ["GROS Claro", "GROS ROS"]
    assert [t[2] for t in k.trocas if t[0] == "org.kde.dolphin-7"] == ["GROS Claro", "GROS"]
    k.trocas.clear()
    A.seguir(0)
    assert not k.trocas                                                # kdeglobals gravado sem trocar de tema
    escolher(casa, "GrosDark")
    A.seguir(0)
    assert not meu.exists() and ("org.kde.dolphin-7", "/Sessions/1", "GROS Escuro") in k.trocas


def test_caminho_xdg_relativo_e_ignorado(monkeypatch, tmp_path):
    """A imagem do GitHub põe XDG_CONFIG_HOME=$HOME/.config, sem expandir, no ambiente dos serviços do systemd."""
    monkeypatch.setenv("XDG_CONFIG_HOME", "$HOME/.config")
    monkeypatch.setenv("XDG_DATA_HOME", "dados")
    assert A.config_usuario() == os.path.expanduser("~/.config") and A.dados_usuario() == os.path.expanduser("~/.local/share")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert A.config_usuario() == str(tmp_path)


def test_esquema_editado_pelo_usuario_fica(casa, monkeypatch):
    monkeypatch.setattr(A, "busctl", lambda *a: pytest.fail("mexeu nas janelas"))
    meu = casa / "dados/konsole/GROS.colorscheme"
    meu.parent.mkdir(parents=True)
    meu.write_text("[Background]\nColor=1,2,3\n")                       # o Konsole tira o comentário ao salvar
    escolher(casa, "GrosLight")
    A.seguir(0)
    assert meu.read_text() == "[Background]\nColor=1,2,3\n"


@pytest.mark.skipif(os.name != "posix", reason="XDG_DATA_DIRS usa dois-pontos")
def test_perfil_do_usuario_com_o_esquema_do_gros_tambem_segue(casa):
    p = casa / "dados/konsole/Meu.profile"
    p.parent.mkdir(parents=True)
    p.write_text("[Appearance]\nColorScheme=GROS\n\n[General]\nName=Meu perfil\n")
    assert A.perfis_que_seguem() == {**PERFIS, "Meu.profile": "Meu perfil"}
    # o perfil do usuário com o nome de arquivo de um nosso vale no lugar dele: cor fixa não segue
    (p.parent / "GROS-ROS.profile").write_text("[Appearance]\nColorScheme=Breeze\n\n[General]\nName=GROS ROS\n")
    assert "GROS-ROS.profile" not in A.perfis_que_seguem()


@pytest.mark.parametrize("linha, perfil", [
    ("konsole --profile GROS-Claude.profile --workdir /x -e claude", "GROS Claude"),          # os menus do Dolphin
    ("konsole --profile=GROS-ROS -e ros2", "GROS ROS"),
    ("konsole --hold -e gros agent start", "GROS"),                                            # o widget: perfil padrão
    ("konsole -e prog --profile GROS-ROS.profile", "GROS"),                                    # depois do -e é do programa
    ("konsole --profile Meu.profile -e x", None),
    ("konsole -p ColorScheme=Breeze -e x", None),
])
def test_konsole_aberto_com_comando_tambem_segue(casa, monkeypatch, linha, perfil):
    """O perfil oculto do `-e` não tem nome no D-Bus; visto no Konsole 25.12: a janela ficava na cor antiga."""
    shutil.copy(RAIZ / "packages/gros-desktop/raiz/etc/xdg/konsolerc", casa / "xdg")
    monkeypatch.setattr(A, "argumentos_de", lambda pid: linha.split()[1:] if pid == "10" else [])
    k = KonsoleFalso()
    k.sessoes = {("org.kde.konsole-10", "/Sessions/1"): ""}
    monkeypatch.setattr(A, "busctl", k)
    escolher(casa, "GrosLight")
    A.seguir(0)
    assert [t[2] for t in k.trocas] == (["GROS Claro", perfil] if perfil else [])


def test_unidades_que_percebem_a_troca(tmp_path):
    u = RAIZ / "packages/gros-desktop/raiz/usr/lib/systemd/user"
    caminho = (u / "gros-tema-apps.path").read_text(encoding="utf-8")
    # um só: com um segundo caminho ausente, o systemd 259 perde a mudança do primeiro (medido na forja)
    assert re.findall(r"^Path\w+=.*", caminho, re.M) == ["PathChanged=%h/.config/kdeglobals"] and "Unit=gros-tema-apps.service" in caminho
    servico = (u / "gros-tema-apps.service").read_text(encoding="utf-8")
    assert "Type=oneshot" in servico and "StartLimitIntervalSec=0" in servico          # nada residente; rajada não derruba
    assert "_tema_apps.py seguir" in servico
    if os.name == "posix":
        shutil.copytree(u, tmp_path / "usr/lib/systemd/user")
        subprocess.run(["bash", str(RAIZ / "packages/gros-desktop/montar.d/tema-apps.sh"), str(tmp_path), str(RAIZ)], check=True)
        for alvo in ("default.target.wants/gros-tema-apps.path", "graphical-session.target.wants/gros-tema-apps.service"):
            assert (tmp_path / "usr/lib/systemd/user" / alvo).resolve().is_file(), alvo


# ---------------------------------------------------------------- RViz

RVIZ = [RAIZ / "ros/perfis/lite/rviz/nav2_leve.rviz", *(RAIZ / "packages/gros-mime/raiz/usr/share/gros/mime").glob("*.rviz")]


@pytest.mark.parametrize("arq", RVIZ, ids=lambda p: p.name)
@pytest.mark.parametrize("modo", MODOS)
def test_rviz_so_muda_fundo_e_grade(arq, modo, temas):
    yaml = pytest.importorskip("yaml")
    antes = arq.read_text(encoding="utf-8")
    depois = A.rviz_no_tema(antes, temas[modo])
    assert A.rviz_no_tema(depois, temas[modo]) == depois
    velho, novo = yaml.safe_load(antes), yaml.safe_load(depois)
    vm = novo["Visualization Manager"]
    fundo, grade = ("; ".join(map(str, A.rgb(temas[modo][k]))) for k in ("fundo", "texto_secundario"))
    assert vm["Global Options"].pop("Background Color") == fundo
    velho["Visualization Manager"]["Global Options"].pop("Background Color", None)
    grades = [d for d in vm["Displays"] if d["Class"] == "rviz_default_plugins/Grid"]
    assert grades and all(g.pop("Color") == grade for g in grades)
    for d in velho["Visualization Manager"]["Displays"]:
        if d["Class"] == "rviz_default_plugins/Grid":
            d.pop("Color", None)
    assert velho == novo


def test_rviz_do_menu_e_do_usuario_depois_que_ele_salva(casa, monkeypatch, temas):
    base = casa / "ros/lyrical/share/rviz_common/default.rviz"
    base.parent.mkdir(parents=True)
    base.write_text(RVIZ[1].read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("GROS_ROS_RAIZ", str(casa / "ros"))
    monkeypatch.setenv("ROS_DISTRO", "lyrical")
    meu = casa / ".rviz2/default.rviz"
    A.rviz_padrao()
    assert fundo_rviz("escuro") in meu.read_text(encoding="utf-8")
    escolher(casa, "GrosLight")
    A.rviz_padrao()
    assert fundo_rviz("claro") in meu.read_text(encoding="utf-8")
    meu.write_text("Panels: []\n")                                     # salvou no RViz: a marca sai
    A.rviz_padrao()
    assert meu.read_text() == "Panels: []\n"


def test_sem_o_gros_theme_ninguem_troca_nada(casa, monkeypatch):
    monkeypatch.setenv("GROS_TEMA", str(casa / "nada"))
    assert A.rviz(str(RVIZ[0]), str(casa / "x.rviz")) == str(RVIZ[0]) and not (casa / "x.rviz").exists()


# ---------------------------------------------------------------- VS Code, Kate e Firefox

def test_vscode(saida, temas):
    ext = saida / "aplicativos/vscode"
    pacote = json.loads((ext / "package.json").read_text(encoding="utf-8"))
    rotulos = {t["label"]: ext / t["path"] for t in pacote["contributes"]["themes"]}
    assert set(rotulos) == {"GROS Escuro", "GROS Claro"}
    padrao = pacote["contributes"]["configurationDefaults"]
    assert padrao["window.autoDetectColorScheme"] is True              # troca com o sistema
    assert (padrao["workbench.preferredDarkColorTheme"], padrao["workbench.preferredLightColorTheme"]) == ("GROS Escuro", "GROS Claro")
    for (nome, arq), modo, tipo in zip(rotulos.items(), MODOS, ("dark", "light")):
        tema = json.loads(arq.read_text(encoding="utf-8"))
        assert (tema["name"], tema["type"]) == (nome, tipo)
        assert tema["colors"]["editor.background"] == temas[modo]["fundo"]
        assert tema["colors"]["terminal.ansiBrightRed"] == temas[modo]["_terminal"][1][1]


def test_ambar_so_preenche_no_vscode_claro(saida, temas):
    """Regra 6.2: no claro o âmbar não é texto nem contorno, e o que vai em cima dele é sempre o texto escuro."""
    ambar = temas["claro"]["primaria"]
    tema = json.loads((saida / "aplicativos/vscode/temas/claro.json").read_text(encoding="utf-8"))
    em_ambar = {k for k, v in tema["colors"].items() if v == ambar}
    assert len(em_ambar) > 8
    assert not [k for k in em_ambar if not k.lower().endswith("background")]
    for k in em_ambar:
        frente = re.sub("Background$", "Foreground", k) if k.endswith("Background") else re.sub("background$", "foreground", k)
        assert tema["colors"].get(frente) == temas["claro"]["texto_sobre_primaria"], k
    assert ambar not in [r["settings"]["foreground"] for r in tema["tokenColors"]]


def test_kate_e_o_tema_que_o_kf6_escolhe_sozinho(saida, temas):
    for modo, esquema in (("escuro", "GrosDark"), ("claro", "GrosLight")):
        tema = json.loads((saida / f"aplicativos/kate/gros-{modo}.theme").read_text(encoding="utf-8"))
        kde = ini(saida / f"color-schemes/{esquema}.colors")
        # Repository::themeForPalette compara com a Base e a Highlight da paleta, bit a bit
        assert gerar.kde(tema["editor-colors"]["BackgroundColor"]) == kde["Colors:View"]["BackgroundNormal"]
        assert gerar.kde(tema["editor-colors"]["TextSelection"]) == kde["Colors:Selection"]["BackgroundNormal"]
        assert len(tema["text-styles"]) == 31 and len(tema["editor-colors"]) == 28          # todos os do KF 6.24
        assert {e["selected-text-color"] for e in tema["text-styles"].values()} == {temas[modo]["texto_sobre_primaria"]}
        assert tema["text-styles"]["Keyword"]["text-color"] == temas[modo]["_terminal"][3][0]


def test_firefox(saida):
    f = saida / "aplicativos/firefox"
    m = json.loads((f / "tema/manifest.json").read_text(encoding="utf-8"))
    cfg, pref = (f / "gros.cfg").read_text(encoding="utf-8"), (f / "gros.js").read_text(encoding="utf-8")
    assert m["theme"].keys() == m["dark_theme"].keys() and m["theme"] != m["dark_theme"]     # troca com o sistema
    assert m["browser_specific_settings"]["gecko"]["id"] in cfg and f'"{m["version"]}"' in cfg
    assert cfg.startswith("//")                                        # o Firefox joga fora a primeira linha
    assert 'pref("general.config.filename", "gros.cfg")' in pref
    # não trava a escolha: nem lockPref nem política, e só oferece uma vez
    assert "lockPref" not in cfg + pref and cfg.index("gros.tema.oferecido") < cfg.index(".enable()")


@pytest.mark.skipif(not shutil.which("node"), reason="sem node")
def test_firefox_nunca_deixa_de_abrir_e_so_oferece_uma_vez(saida, tmp_path):
    """Erro que escapa do gros.cfg impede o Firefox de abrir: num escopo vazio ele tem de sair calado."""
    prova = tmp_path / "prova.js"
    prova.write_text("""
const vm = require("vm"), cfg = require("fs").readFileSync(process.argv[2], "utf8");
vm.runInNewContext(cfg, {});
async function abrir(prefs) {
  let ligou = 0, vigia;
  const pega = {
    "network/io-service;1": {newURI: u => u, getProtocolHandler: () => ({QueryInterface: () => ({setSubstitution() {}})})},
    "preferences-service;1": {getBoolPref: (k, d) => prefs[k] ?? d, getStringPref: (k, d) => prefs[k] ?? d,
                              setBoolPref: (k, v) => { prefs[k] = v; }, setStringPref: (k, v) => { prefs[k] = v; }},
    "observer-service;1": {addObserver: v => { vigia = v; }, removeObserver() {}},
  };
  const Cc = new Proxy({}, {get: (_, n) => ({getService: () => pega[n.replace("@mozilla.org/", "")]})});
  const AddonManager = {maybeInstallBuiltinAddon: async () => {}, getAddonByID: async () => ({enable: async () => { ligou++; }})};
  vm.runInNewContext(cfg, {Cc, Ci: {}, ChromeUtils: {importESModule: () => ({AddonManager})}});
  vigia.observe();
  await new Promise(r => setTimeout(r, 20));
  return ligou;
}
(async () => {
  const novo = {};
  console.log(await abrir(novo), await abrir(novo), await abrir({"extensions.activeThemeID": "outro@x"}));
})();
""", encoding="utf-8")
    r = subprocess.run(["node", str(prova), str(saida / "aplicativos/firefox/gros.cfg")], capture_output=True, text=True, timeout=60)
    assert (r.returncode, r.stdout.strip()) == (0, "1 0 0"), r.stderr


@pytest.mark.skipif(os.name != "posix", reason="precisa do bash e do install")
def test_pacote_poe_cada_tema_onde_o_programa_le(tmp_path):
    repo, d = tmp_path / "repo", tmp_path / "deb"
    gerar.gerar(CONF, repo / "theme/saida", identidade_visual=False)
    subprocess.run(["bash", str(RAIZ / "packages/gros-theme/montar.d/aplicativos.sh"), str(d), str(repo)], check=True)
    postos = {str(p.relative_to(d)) for p in d.rglob("*") if p.is_file()}
    gerados = [p for p in (repo / "theme/saida/aplicativos").rglob("*") if p.is_file()]
    assert len(postos) == len(gerados)                                 # nada gerado fica de fora
    ext = "usr/share/code/resources/app/extensions/gros-tema"
    assert {f"{ext}/package.json", f"{ext}/temas/claro.json", "usr/lib/firefox/defaults/pref/gros.js", "usr/lib/firefox/gros.cfg",
            "usr/share/org.kde.syntax-highlighting/themes/gros-claro.theme", "usr/share/gros/tema/tema.json"} <= postos
    assert f"/{'/'.join('usr/share/gros/firefox/tema'.split('/'))}/" in (d / "usr/lib/firefox/gros.cfg").read_text(encoding="utf-8")


# ---------------------------------------------------------------- Gazebo e quem abre os programas

GUI_CONFIG = """<?xml version="1.0"?>
<dialog name="quick_start" show_again="true"/>
<window>
  <style
    material_theme="Light"
    material_primary="DeepOrange"
    toolbar_color_light="#f3f3f3"
  />
  <dialog_on_exit>true</dialog_on_exit>
</window>
<plugin filename="MinimalScene" name="3D View">
  <background_color>0.8 0.8 0.8</background_color>
</plugin>
"""


@pytest.fixture
def gazebo(casa, monkeypatch):
    base = casa / "ros/lyrical/opt/gz_sim_vendor/share/gz/gz-sim/gui/gui.config"
    base.parent.mkdir(parents=True)
    base.write_text(GUI_CONFIG)
    monkeypatch.setenv("GROS_ROS_RAIZ", str(casa / "ros"))
    monkeypatch.setenv("ROS_DISTRO", "lyrical")
    return casa


def test_gazebo_nas_cores_do_tema(gazebo, temas):
    novo = gazebo / "estado/gui.config"
    assert A.gz(str(novo)) == str(novo)
    e = novo.read_text()
    assert 'material_theme="Dark"' in e and f'material_primary="{temas["escuro"]["primaria"]}"' in e
    assert "<background_color>0.8 0.8 0.8</background_color>" in e     # a cena é do mundo: o Gazebo ignora este
    assert "DeepOrange" not in e and "#f3f3f3" not in e and "<dialog_on_exit>true" in e
    escolher(gazebo, "GrosLight")
    A.gz(str(novo))
    assert 'material_theme="Light"' in novo.read_text() and f'toolbar_color_light="{temas["claro"]["cartao"]}"' in novo.read_text()


def test_gazebo_respeita_o_que_o_usuario_salvou(gazebo):
    novo, meu = gazebo / "gui.config", gazebo / ".gz/sim/10/gui.config"
    meu.parent.mkdir(parents=True)
    meu.write_text(GUI_CONFIG.replace('show_again="true"', 'show_again="false"'))     # a cópia que o Gazebo faz sozinho
    assert A.gz(str(novo)) and 'show_again="false"' in novo.read_text()
    meu.unlink()
    A.gz(str(novo))
    assert 'show_again="false"' in novo.read_text()                    # gravado no nosso: também continua valendo
    meu.write_text(GUI_CONFIG + '<plugin filename="Plotting"/>\n')     # janela arrumada pelo usuário
    novo.unlink()
    assert A.gz(str(novo)) is None and not novo.exists()


@pytest.mark.skipif(os.name != "posix", reason="precisa do bash")
def test_wrappers_abrem_no_tema(gazebo):
    real, ros = gazebo / "bin", RAIZ / "packages/gros-desktop/raiz/usr/lib/gros/ros"
    real.mkdir()
    for n in ("rviz2", "gz"):
        (real / n).write_text('#!/bin/sh\necho "args=$*"\n')
        (real / n).chmod(0o755)
    base = gazebo / "ros/lyrical/share/rviz_common/default.rviz"
    base.parent.mkdir(parents=True)
    base.write_text(RVIZ[1].read_text(encoding="utf-8"), encoding="utf-8")
    env = dict(os.environ, PATH=f"{real}:/usr/bin:/bin", GROS_TEMA_APPS=str(RAIZ / "tools/gros/cli/_tema_apps.py"),
               XDG_STATE_HOME=str(gazebo / "estado"), GROS_ETC=str(gazebo))

    def abrir(*a, **mais):
        r = subprocess.run(["bash", str(ros / "abrir-gui"), *a], env={**env, **mais}, capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()
    config = gazebo / "estado/gros/gazebo/gui.config"
    assert abrir("gz", "sim", "a b.sdf") == f"args=sim a b.sdf --gui-config {config}"
    assert config.is_file()
    for a in (["sim", "-s", "x.sdf"], ["sim", "--gui-config", "meu.config"], ["topic", "-l"], []):
        assert abrir("gz", *a) == ("args=" + " ".join(a)).strip()
    assert abrir("gz", "sim", GROS_TEMA_APPS="/nao/existe") == "args=sim"       # sem o ajudante abre como sempre
    assert abrir("rviz2", "-d", "meu.rviz") == "args=-d meu.rviz" and not (gazebo / ".rviz2").exists()
    assert abrir("rviz2") == "args=" and fundo_rviz("escuro") in (gazebo / ".rviz2/default.rviz").read_text(encoding="utf-8")


def test_gros_sim_abre_rviz_e_gazebo_no_tema(gazebo):
    L = carregar("simlib_tema", RAIZ / "tools/gros/cli/_simlib.py")
    pasta = gazebo / "execucao"
    pasta.mkdir()
    plano = {"nivel": 3, "gz": {"servidor": ["gz", "sim", "-r"]},
             "lancar": ["ros2", "launch", "x", f"rviz_config_file:={RVIZ[0]}", "map:=m.yaml"]}
    L.por_no_tema(plano, str(pasta))
    assert plano["lancar"] == ["ros2", "launch", "x", f"rviz_config_file:={pasta / 'tema.rviz'}", "map:=m.yaml"]
    assert fundo_rviz("escuro") in (pasta / "tema.rviz").read_text(encoding="utf-8")
    assert plano["gz"]["servidor"][-2:] == ["--gui-config", str(pasta / "gui.config")]
    sem_janela = {"nivel": 2, "gz": {"servidor": ["gz", "sim", "-s"]}, "lancar": ["ros2"]}
    L.por_no_tema(sem_janela, str(pasta))
    assert sem_janela["gz"]["servidor"] == ["gz", "sim", "-s"]
    assert "por_no_tema(self.plano, self.pasta)" in (RAIZ / "tools/gros/cli/_simlib.py").read_text(encoding="utf-8")


@pytest.mark.skipif(os.name != "posix", reason="precisa do Linux")
@pytest.mark.parametrize("nome", ["mapa", "robo"])
def test_mapa_e_robo_do_dolphin_abrem_no_tema(casa, monkeypatch, nome):
    """O launch precisa do ROS para rodar inteiro: aqui roda só a função que veste o .rviz."""
    fonte = (RAIZ / f"packages/gros-mime/raiz/usr/share/gros/mime/{nome}.launch.py").read_text(encoding="utf-8")
    corpo = re.search(r"^def _no_tema\(.*?(?=^\S)", fonte, re.M | re.S).group(0)
    espaco = {}
    exec("import os, subprocess, tempfile\n" + corpo, espaco)
    monkeypatch.setenv("GROS_TEMA_APPS", str(RAIZ / "tools/gros/cli/_tema_apps.py"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(casa))
    origem = next(p for p in RVIZ if p.name == f"{nome}.rviz")
    copia = espaco["_no_tema"](str(origem))
    assert copia != str(origem) and fundo_rviz("escuro") in Path(copia).read_text(encoding="utf-8")
    monkeypatch.setenv("GROS_TEMA_APPS", "/nao/existe")
    assert espaco["_no_tema"](str(origem)) == str(origem)
    assert "_no_tema(" in fonte.split("def _nos(")[1]
