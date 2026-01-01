# shellcheck shell=sh
# GROS: deixa escolhido o tema global da hora ANTES de existir janela (ADR 0052). O startplasma lê este arquivo com "." antes
# do kwin e depois aplica o tema; sem isto, quem escolhe é o kded no meio da subida, e metade da tela fica no tema velho.
# O corpo é um subshell: nada vaza para a sessão, e nenhuma falha daqui a impede.
gros_tema_da_hora() (
    ler() { kreadconfig6 --file "$1" --group "$2" --key "$3"; }
    # no máximo 2 s. Sem o "timeout": o do Ubuntu 26.04 (uutils) demora 0,1 s por chamada, mesmo com o programa já pronto
    gravar() {
        kwriteconfig6 --file kdeglobals "$@" & grava=$!
        { sleep 2; kill "$grava"; } & vigia=$!
        wait "$grava"; cod=$?
        kill "$vigia"
        return "$cod"
    }
    segundos() { IFS=:; set -- $1; echo $(((1$1 - 100) * 3600 + (1$2 - 100) * 60 + 1${3:-00} - 100)); }

    case "$(ler kdeglobals KDE AutomaticLookAndFeel)" in true | 1 | yes | on) ;; *) return 0 ;; esac
    # KDE 511740: a troca com a sessão aberta muda as cores sem atualizar este hash, e o startplasma pularia a aplicação
    gravar --group General --key ColorSchemeHash --delete || return 0

    nascer='' por='' dura=''
    if [ "$(ler knighttimerc General Source)" = Times ]; then
        nascer=$(ler knighttimerc Times SunriseStart) por=$(ler knighttimerc Times SunsetStart)
        dura=$(ler knighttimerc Times TransitionDuration)
    elif grep -qs '^SerializedSchedule=.' "${XDG_STATE_HOME:-$HOME/.local/state}/lookandfeelautoswitcherstaterc"; then
        return 0    # pelo sol: a hora está na agenda salva, e é por ela que o startplasma escolhe
    fi
    # a regra do Plasma 6.6 (KDarkLightTransition::test): vira quando a transição acaba, com 1 min de folga
    nascer=$(segundos "${nascer:-06:00:00}") por=$(segundos "${por:-18:00:00}")
    desde=$((($(segundos "$(date +%H:%M:%S)") - nascer - ${dura:-1800} + 60 + 172800) % 86400))
    if [ "$desde" -lt $(((por - nascer + 86400) % 86400)) ]; then tema=DefaultLightLookAndFeel; else tema=DefaultDarkLookAndFeel; fi
    tema=$(ler kdeglobals KDE "$tema")
    [ -z "$tema" ] || gravar --group KDE --key LookAndFeelPackage "$tema"
)
gros_tema_da_hora > /dev/null 2>&1 || :
unset -f gros_tema_da_hora
