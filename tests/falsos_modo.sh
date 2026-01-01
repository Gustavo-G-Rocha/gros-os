# Comandos falsos (shims) para testar `gros mode` sem sistema de verdade. Em sh de propósito: o gros chama uns 25
# por troca de modo, e um interpretador Python por chamada fazia deste o teste mais lento da suíte.
#
# Cada shim é um arquivo com duas linhas (ver Amb em test_modo_ros.py):  NOME=systemctl; . tests/falsos_modo.sh
# Só builtins: o PATH dos testes não tem mais nada além dos próprios shims.
#
# O "sistema" é a pasta $FALSO_ESTADO:
#   user_units/<unidade>  sys_units/<unidade>   estado da unidade (active, activating, inactive)
#   user_env/<VARIAVEL>                         valor no ambiente do systemd de usuário
#   efeitos/<efeito>  processos/<nome>          existe se o arquivo não estiver vazio
#   perfil  perfis  tcp  unix  conteineres      texto (uma entrada por linha)
#   sem_usuario  negar_sistema  sem_kwin  ppd_dbus  negar_energia   chaves: ligada se não estiver vazia
#   konsole_painel  número do painel que o Konsole mostra no D-Bus (vazio: o Konsole não responde)
#   segurar_stop    parar serviço do SISTEMA espera (como na janela de senha do polkit) até existir "liberar"
# Arquivo vazio = não existe (apagar exigiria um rm). Toda chamada vira uma linha em $FALSO_LOG, com ␟ entre os args.

linha=$NOME
for a; do linha="$linha␟$a"; done
printf '%s\n' "$linha" >> "$FALSO_LOG"

ler() { V=; [ -f "$FALSO_ESTADO/$1" ] && IFS= read -r V < "$FALSO_ESTADO/$1"; [ -n "$V" ]; }
gravar() { printf '%s\n' "$2" > "$FALSO_ESTADO/$1"; }
existentes() {              # nomes dos arquivos não vazios da pasta, um por linha
    for f in "$FALSO_ESTADO/$1"/*; do [ -s "$f" ] && printf '%s\n' "${f##*/}"; done
}
json() {                    # linhas da entrada -> prefixo"linha"sufixo separados por vírgula
    s=; while IFS= read -r l; do printf '%s%s"%s"%s' "$s" "$1" "$l" "$2"; s=', '; done
}

f_systemctl() {
    onde=sys_units; estados=active
    for a; do
        shift
        case $a in
            --user) onde=user_units ;;
            --state=*) estados=${a#--state=} ;;
            -*) ;;
            *) set -- "$@" "$a" ;;
        esac
    done
    if [ $onde = user_units ] && ler sem_usuario; then
        echo "Failed to connect to bus: No medium found" >&2; return 1
    fi
    verbo=$1; shift
    case $verbo in
        show-environment)
            for f in "$FALSO_ESTADO/user_env"/*; do
                k=${f##*/}; ler "user_env/$k" && printf '%s=%s\n' "$k" "$V"
            done ;;
        set-environment) for a; do gravar "user_env/${a%%=*}" "${a#*=}"; done ;;
        unset-environment) for a; do : > "$FALSO_ESTADO/user_env/$a"; done ;;
        list-units)
            for f in "$FALSO_ESTADO/$onde"/*; do
                u=${f##*/}; ler "$onde/$u" || continue
                case ",$estados," in *",$V,"*) ;; *) continue ;; esac
                # shellcheck disable=SC2254  # $p é curinga de propósito
                for p; do case $u in $p) echo "$u loaded $V running $u"; break ;; esac; done
            done ;;
        stop|start)
            if [ $onde = sys_units ]; then
                if ler negar_sistema; then
                    echo "Failed to $verbo: Interactive authentication required." >&2; return 1
                fi
                if [ $verbo = stop ] && ler segurar_stop; then
                    until ler liberar; do /bin/sleep 0.02; done
                fi
            fi
            [ $verbo = stop ] && novo=inactive || novo=active
            for a; do gravar "$onde/$a" $novo; done ;;
        reset-failed) ;;
        *) return 1 ;;
    esac
    return 0
}

f_busctl() {
    sistema=; em_json=
    for a; do
        shift
        case $a in
            --system) sistema=1 ;;
            --json=short) em_json=1 ;;
            -*) ;;
            *) set -- "$@" "$a"; ultimo=$a ;;
        esac
    done
    if [ -n "$sistema" ]; then
        ler ppd_dbus || return 1
        case "$1 $ultimo" in
            "get-property ActiveProfile")
                ler perfil
                [ -n "$em_json" ] && printf '{"type": "s", "data": "%s"}\n' "$V" || printf 's "%s"\n' "$V" ;;
            "get-property Profiles")
                printf '{"type": "aa{sv}", "data": ['
                json '{"Profile": {"type": "s", "data": ' '}}' < "$FALSO_ESTADO/perfis"
                echo ']}' ;;
            set-property*) ler negar_energia && return 1; gravar perfil "$ultimo" ;;
        esac
        return 0
    fi
    case "$*" in *org.kde.KWin*)
        if ler sem_kwin; then echo "Failed to get property: The name is not activatable" >&2; return 1; fi ;;
    esac
    case "$*" in
        "get-property org.kde.KWin /Effects org.kde.kwin.Effects loadedEffects")
            printf '{"type": "as", "data": ['; existentes efeitos | json; echo ']}' ;;
        "call org.kde.KWin /Effects org.kde.kwin.Effects unloadEffect s "*) : > "$FALSO_ESTADO/efeitos/$ultimo"; echo "b true" ;;
        "call org.kde.KWin /Effects org.kde.kwin.Effects loadEffect s "*) gravar "efeitos/$ultimo" 1; echo "b true" ;;
        "call org.kde.KWin /KWin org.kde.KWin reconfigure") ;;
        "call org.kde.konsole-"*" /Windows/1 org.kde.konsole.Window viewHierarchy") ler konsole_painel && printf 'as 1 "(0)[%s]"\n' "$V" ;;
        "call org.kde.konsole-"*" /Windows/1 org.kde.konsole.Window createSplit ib "*" true") echo "b true" ;;
        "call org.freedesktop.Notifications "*|"emit "*) ;;
        "call org.kde.kdeconnect "*) gravar processos/kdeconnectd 1 ;;
        *) return 1 ;;
    esac
    return 0
}

f_powerprofilesctl() {
    ler perfil; atual=$V
    case $1 in
        get) echo "$atual" ;;
        list)
            while read -r p; do
                [ "$p" = "$atual" ] && m='*' || m=' '
                printf '%s %s:\n    CpuDriver:\tintel_pstate\n    PlatformDriver:\tplaceholder\n\n' "$m" "$p"
            done < "$FALSO_ESTADO/perfis" ;;
        set)
            ler negar_energia && return 1
            while read -r p; do [ "$p" = "$2" ] && { gravar perfil "$2"; return 0; }; done < "$FALSO_ESTADO/perfis"
            return 1 ;;
    esac
    return 0
}

f_kwriteconfig6() {
    while [ $# -gt 0 ]; do
        case $1 in
            --file) arq=$XDG_CONFIG_HOME/$2; shift ;;
            --group) grupo=$2; shift ;;
            --key) chave=$2; shift ;;
            --notify) ;;
            --*) return 1 ;;
            *) valor=$1 ;;
        esac
        shift
    done
    [ -f "$arq" ] || : > "$arq"
    novo=; dentro=; feito=
    while IFS= read -r l || [ -n "$l" ]; do
        case $l in
            "[$grupo]") dentro=1; feito=1; l="$l
$chave=$valor" ;;
            "["*) dentro= ;;
            "$chave="*|"$chave["*) [ -n "$dentro" ] && continue ;;
        esac
        novo="$novo$l
"
    done < "$arq"
    [ -n "$feito" ] || novo="${novo}[$grupo]
$chave=$valor
"
    printf '%s' "$novo" > "$arq"
}

f_ss() {
    case " $* " in *" -Htn "*) arq=tcp ;; *) arq=unix ;; esac
    while IFS= read -r l; do printf '%s\n' "$l"; done < "$FALSO_ESTADO/$arq"
}

f_pgrep() { for a; do ultimo=$a; done; ler "processos/$ultimo"; }

f_pkill() { f_pgrep "$@" && : > "$FALSO_ESTADO/processos/$ultimo"; }

f_docker() { [ "$1" = ps ] || return 1; ler conteineres; printf '%s\n' "$V"; }

case $NOME in
    systemctl|busctl|powerprofilesctl|kwriteconfig6|ss|pgrep|pkill|docker) "f_$NOME" "$@"; exit $? ;;
    *) exit 0 ;;            # balooctl6, notify-send, konsole, rviz2: basta ter sido chamado
esac
