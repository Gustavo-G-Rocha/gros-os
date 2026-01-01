#!/bin/bash
# Fumaça das linguagens, bancos e placas (portão da Fase 5, ADR 0027): um "olá mundo" de verdade por item, compilado e
# rodado, com a saída conferida. É um arquivo só, roda como usuário comum e não muda nada fora de uma pasta temporária
# em /tmp (exceção: "embarcado" desliga e religa uma placa nos atalhos da própria conta, para provar que dá para voltar).
#
#   bash toolchains-roteiro.sh [grupo...]      # na VM com a Full, sem argumento: todos os grupos
#
# Grupos: nativo web banco embarcado eletrica controle ciencia estatistica texto ros servicos
# Só o "nativo" usa internet (Maven Central e, se o uv não estiver instalado, o PyPI).
# GROS_RELATORIO=arquivo.tsv acrescenta uma linha por item: grupo, item, resultado, versão, segundos.
# Num chroot, quem prepara e chama é o tests/fumaca-toolchains.sh.
set -u
GRUPOS="nativo web banco embarcado eletrica controle ciencia estatistica texto ros servicos"
[ $# -gt 0 ] || set -- $GRUPOS
for g in "$@"; do case " $GRUPOS " in *" $g "*) ;; *) echo "grupo desconhecido: $g (conheço: $GRUPOS)" >&2; exit 2 ;; esac; done
[ "$(id -u)" != 0 ] || { echo "rode como usuário comum: é assim que os programas vão ser usados" >&2; exit 2; }

export LC_ALL=C.UTF-8 DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 DOTNET_CLI_UI_LANGUAGE=en
T="$(mktemp -d /tmp/toolchains.XXXXXX)"      # /tmp: o perfil AppArmor do mysqld só aceita pasta temporária
parar_tudo() { [ -z "${PIDS:-}" ] || kill $PIDS 2>/dev/null; }
trap 'chmod -R u+w "$T" 2>/dev/null; rm -rf "$T"' EXIT
falhas=0 grupo=""

# prova "item" função: roda numa pasta e num bash próprios, com set -e; versão pelo descritor 3
prova() {
    local item="$1" f="$2" d="$T/$2" r=0 ini=$SECONDS
    mkdir -p "$d"
    ( set -eo pipefail; cd "$d"; PIDS=""; trap parar_tudo EXIT; exec 3>"$d.versao" >"$d.log" 2>&1 </dev/null; "$f" )
    r=$?                                      # nunca "( ... ) || r=1": dentro de um || o bash ignora o set -e
    local v; v="$(head -n 1 "$d.versao" 2>/dev/null | tr '\t' ' ')"
    if [ $r = 0 ]; then echo "  ok    $item${v:+ ($v)}, $((SECONDS - ini)) s"
    else
        echo "  FALHA $item${v:+ ($v)}"; tail -n 25 "$d.log" | sed 's/^/        /'; falhas=$((falhas + 1))
    fi
    [ -z "${GROS_RELATORIO:-}" ] || printf '%s\t%s\t%s\t%s\t%s\n' "$grupo" "$item" "$([ $r = 0 ] && echo ok || echo FALHA)" \
        "$v" "$((SECONDS - ini))" >> "$GROS_RELATORIO"
    chmod -R u+w "$d" 2>/dev/null; rm -rf "$d"
}
versao() { echo "$*" >&3; }
igual() { [ "$1" = "$2" ] || { echo "esperava «$2», veio «$1»"; return 1; }; }
tem() { grep -qF -- "$2" <<<"$1" || { echo "esperava achar «$2» em:"; echo "$1"; return 1; }; }
porta() { python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }
baixar() { python3 -c 'import sys, urllib.request as u; print(u.urlopen(sys.argv[1], timeout=20).read().decode())' "$1"; }
esperar() { local i; for i in $(seq 120); do "$@" >/dev/null 2>&1 && return 0; sleep 0.5; done; echo "não respondeu: $*"; return 1; }

# ------------------------------------------------------------------ nativo: C, C++, Java, C#, Python
fonte_c() { printf '#include <stdio.h>\nint main(void) { int s = 0; for (int i = 1; i <= 10; i++) s += i; printf("ola C %%d\\n", s); return 0; }\n' > ola.c; }
c_gcc() { versao "$(gcc -dumpfullversion)"; fonte_c; gcc -Wall -Werror -O2 ola.c -o ola; igual "$(./ola)" "ola C 55"; }
c_clang() { versao "$(clang -dumpversion)"; fonte_c; clang -Wall -Werror -O2 ola.c -o ola; igual "$(./ola)" "ola C 55"; }
fonte_cpp() {
    cat > ola.cpp <<'EOF'
#include <iostream>
#include <numeric>
#include <vector>
int main() { std::vector<int> v{1, 2, 3, 4}; std::cout << "ola C++ " << std::accumulate(v.begin(), v.end(), 0) << "\n"; }
EOF
}
cpp_gcc() { versao "$(g++ -dumpfullversion)"; fonte_cpp; g++ -std=c++20 -Wall -Werror ola.cpp -o ola; igual "$(./ola)" "ola C++ 10"; }
cpp_clang() { versao "$(clang++ -dumpversion)"; fonte_cpp; clang++ -std=c++20 -Wall -Werror ola.cpp -o ola; igual "$(./ola)" "ola C++ 10"; }
cmake_ninja() {
    versao "cmake $(cmake --version | awk 'NR==1{print $3}'), ninja $(ninja --version), $(mold --version | cut -d' ' -f1,2)"
    fonte_cpp
    printf 'cmake_minimum_required(VERSION 3.20)\nproject(ola CXX)\nadd_executable(ola ola.cpp)\n' > CMakeLists.txt
    export CCACHE_DIR="$PWD/ccache"
    for b in um dois; do
        cmake -S . -B $b -G Ninja -DCMAKE_CXX_COMPILER_LAUNCHER=ccache -DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=mold
        cmake --build $b
        igual "$(./$b/ola)" "ola C++ 10"
    done
    tem "$(readelf -p .comment um/ola)" mold                     # foi mesmo o mold que ligou
    ccache --print-stats | grep -qE '^(direct|preprocessed)_cache_hit[[:space:]]+[1-9]'       # a segunda veio do ccache
}
fonte_java() {
    mkdir -p src/main/java
    echo 'public class Ola { public static void main(String[] a) { System.out.println("ola Java " + java.util.stream.IntStream.rangeClosed(1, 4).sum()); } }' > src/main/java/Ola.java
}
java_javac() { versao "$(javac -version 2>&1)"; fonte_java; javac -d saida src/main/java/Ola.java; igual "$(java -cp saida Ola)" "ola Java 10"; }
java_maven() {
    versao "$(mvn -v | awk 'NR==1{print $3}')"; fonte_java
    cat > pom.xml <<'EOF'
<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion>
<groupId>gros</groupId><artifactId>ola</artifactId><version>1</version>
<properties><maven.compiler.release>21</maven.compiler.release><project.build.sourceEncoding>UTF-8</project.build.sourceEncoding></properties></project>
EOF
    mvn -B -q -Dmaven.repo.local="$PWD/repo" package
    igual "$(java -cp target/ola-1.jar Ola)" "ola Java 10"
}
java_gradle() {
    export GRADLE_USER_HOME="$PWD/casa"
    versao "$(gradle --version | awk '/^Gradle/{print $2}')"; fonte_java
    printf "plugins { id 'application' }\nmainClassName = 'Ola'\n" > build.gradle; echo "rootProject.name = 'ola'" > settings.gradle
    gradle --no-daemon build
    igual "$(java -cp build/libs/ola.jar Ola)" "ola Java 10"
}
csharp_console() {
    export DOTNET_CLI_HOME="$PWD" NUGET_PACKAGES="$PWD/nuget"
    versao "$(dotnet --version)"
    dotnet new console -o ola
    echo 'Console.WriteLine($"ola C# {Enumerable.Range(1, 4).Sum()}");' > ola/Program.cs
    dotnet build ola -o saida --disable-build-servers
    igual "$(dotnet saida/ola.dll)" "ola C# 10"
}
csharp_aspnet() {
    export DOTNET_CLI_HOME="$PWD" NUGET_PACKAGES="$PWD/nuget"
    local p; p="$(porta)"
    versao "$(dotnet --list-runtimes | awk '/AspNetCore/{print $2; exit}')"
    dotnet new web -o ola
    printf 'var app = WebApplication.CreateBuilder(args).Build();\napp.MapGet("/ola/{n:int}", (int n) => $"ola ASP.NET {n * 2}");\napp.Run();\n' > ola/Program.cs
    dotnet build ola -o saida --disable-build-servers
    ( cd saida && exec dotnet ola.dll --urls "http://127.0.0.1:$p" ) & PIDS="$!"
    esperar baixar "http://127.0.0.1:$p/ola/1"
    igual "$(baixar "http://127.0.0.1:$p/ola/21")" "ola ASP.NET 42"
}
python_uv() {
    export PIPX_HOME="$PWD/pipx" PIPX_BIN_DIR="$PWD/bin" UV_CACHE_DIR="$PWD/cache" UV_PYTHON_DOWNLOADS=never
    export PATH="$PATH:$HOME/.local/bin:$PWD/bin"
    command -v uv || pipx install uv                             # na Full ele já vem (pacote k06)
    versao "$(uv --version | cut -d' ' -f2), $(python3 --version)"
    uv init --no-workspace --vcs none ola
    printf 'import sys\nprint("ola Python", sum(range(5)), sys.prefix != sys.base_prefix)\n' > ola/main.py
    igual "$(cd ola && uv run main.py)" "ola Python 10 True"     # True: num ambiente próprio, não no Python do sistema
}

# ------------------------------------------------------------------ web: Node, TypeScript, Elixir
node_ola() {
    versao "$(node --version)"
    echo 'const { createHash } = require("crypto"); Promise.resolve([1, 2, 3, 4]).then(v => console.log("ola Node", v.reduce((a, b) => a + b), createHash("sha256").update("").digest("hex").slice(0, 8)))' > ola.js
    igual "$(node ola.js)" "ola Node 10 e3b0c442"
}
npm_ola() {
    versao "$(npm --version)"
    echo '{"name": "ola", "version": "1.0.0", "scripts": {"ola": "node -p 6*7"}}' > package.json
    igual "$(npm run --silent ola)" "42"
}
typescript_ola() {
    versao "$(tsc --version)"
    echo 'interface Robo { nome: string; rodas: number } const r: Robo = { nome: "ola TypeScript", rodas: 4 }; console.log(`${r.nome} ${r.rodas}`);' > ola.ts
    tsc --strict --target es2022 ola.ts; igual "$(node ola.js)" "ola TypeScript 4"
    echo 'const n: number = "x";' > ruim.ts
    if tsc --strict --noEmit ruim.ts; then echo "não acusou o erro de tipo"; return 1; fi
}
elixir_mix() {
    export MIX_HOME="$PWD/mix" HEX_HOME="$PWD/hex"
    versao "$(elixir --version | grep '^Elixir')"
    mix new ola; cd ola
    printf 'defmodule Ola do\n  def hello, do: :world\n  def soma(n), do: Enum.sum(1..n)\nend\n' > lib/ola.ex
    igual "$(mix run -e 'IO.puts("ola Elixir #{Ola.soma(4)}")' | tail -n 1)" "ola Elixir 10"
    mix test
}

# ------------------------------------------------------------------ banco
postgres_ola() {
    local b p; b="$(ls -d /usr/lib/postgresql/*/bin | tail -n 1)"; p="$(porta)"
    versao "$("$b/postgres" --version | awk '{print $3}')"
    "$b/initdb" -D dados -U ola --auth=trust --no-sync
    "$b/pg_ctl" -D dados -w -t 120 -l pg.log -o "-p $p -c listen_addresses=127.0.0.1 -c unix_socket_directories=$PWD" start
    local r=0
    psql -h 127.0.0.1 -p "$p" -U ola -d postgres -v ON_ERROR_STOP=1 -qtAc \
        "create table robo (id serial primary key, nome text); insert into robo (nome) values ('um'), ('dois'); select count(*) || ' ' || max(nome) from robo" > saida || r=1
    "$b/pg_ctl" -D dados -m fast -w stop
    [ $r = 0 ]; igual "$(cat saida)" "2 um"
    if "$b/pg_ctl" -D dados status; then echo "não parou"; return 1; fi
}
mysql_ola() {
    versao "$(mysqld --version | awk '{print $3}')"
    mysqld --no-defaults --initialize-insecure --datadir="$PWD/dados" --log-error="$PWD/erro.log" || { cat erro.log; return 1; }
    mysqld --no-defaults --datadir="$PWD/dados" --socket="$PWD/s" --pid-file="$PWD/pid" --log-error="$PWD/erro.log" \
        --skip-networking --mysqlx=OFF & PIDS="$!"
    esperar mysqladmin --no-defaults -u root -S "$PWD/s" ping || { cat erro.log; return 1; }
    igual "$(mysql --no-defaults -u root -S "$PWD/s" -N -B -e "create database ola; use ola; create table robo (id int auto_increment primary key, nome varchar(20)); insert into robo (nome) values ('um'), ('dois'); select count(*), max(nome) from robo")" "2	um"
    mysqladmin --no-defaults -u root -S "$PWD/s" shutdown
    wait "$PIDS"; PIDS=""
}
sqlite_ola() {
    versao "$(sqlite3 --version | cut -d' ' -f1)"
    igual "$(sqlite3 ola.db "create table robo (id integer primary key, nome); insert into robo (nome) values ('um'), ('dois'); select count(*), max(nome) from robo")" "2|um"
    igual "$(sqlite3 ola.db 'select nome from robo where id = 2')" "dois"
}

# ------------------------------------------------------------------ embarcado
# simavr escreve o que sai na serial do chip; o programa em assembly dorme com as interrupções desligadas e ele termina
na_serial() { timeout 60 simavr -m atmega328p -f 16000000 "$1" 2>&1 | tr -d '\r' | sed 's/\x1b\[[0-9;]*m//g'; }
avr_avra() {
    versao "$(avra --version 2>&1 | grep -om1 '[0-9]\+\.[0-9]\+\.[0-9]\+')"
    cat > ola.asm <<'EOF'
.device ATmega328P
.cseg
.org 0
    ldi r16, 8          ; TXEN0
    sts 0xC1, r16
    ldi r30, low(texto * 2)
    ldi r31, high(texto * 2)
proximo:
    lpm r17, Z+
    tst r17
    breq fim
espera:
    lds r16, 0xC0       ; UCSR0A: UDRE0
    sbrs r16, 5
    rjmp espera
    sts 0xC6, r17
    rjmp proximo
fim:
    cli
    sleep
    rjmp fim
texto: .db "ola avra", 10, 0
EOF
    avra ola.asm; tem "$(na_serial ola.hex)" "ola avra"
}
avr_gas() {
    versao "$(avr-gcc -dumpversion)"
    cat > soma.S <<'EOF'
.global soma
soma:
    add r24, r22
    adc r25, r23
    ret
EOF
    cat > ola.c <<'EOF'
#include <avr/interrupt.h>
#include <avr/io.h>
#include <avr/sleep.h>
#include <stdio.h>
extern int soma(int, int);
static int poe(char c, FILE *f) { (void)f; loop_until_bit_is_set(UCSR0A, UDRE0); UDR0 = c; return 0; }
static FILE serial = FDEV_SETUP_STREAM(poe, NULL, _FDEV_SETUP_WRITE);
int main(void) { UCSR0B = _BV(TXEN0); stdout = &serial; printf("ola avr-gcc %d\n", soma(40, 2)); cli(); sleep_mode(); }
EOF
    avr-gcc -mmcu=atmega328p -DF_CPU=16000000UL -Os ola.c soma.S -o ola.elf; tem "$(na_serial ola.elf)" "ola avr-gcc 42"
}
mosquitto_ola() {
    local p m=mosquitto; p="$(porta)"; command -v mosquitto || m=/usr/sbin/mosquitto
    versao "$($m -h | awk 'NR==1{print $3}')"
    $m -p "$p" & PIDS="$!"
    esperar mosquitto_pub -h 127.0.0.1 -p "$p" -t robo/teste -m x
    mosquitto_sub -h 127.0.0.1 -p "$p" -t robo/ola -C 1 -W 60 > saida & local s=$!
    for _ in $(seq 60); do mosquitto_pub -h 127.0.0.1 -p "$p" -t robo/ola -m "ola MQTT"; kill -0 $s 2>/dev/null || break; sleep 0.5; done
    wait $s; igual "$(cat saida)" "ola MQTT"
}
PLACA_UNO=arduino:avr:uno PLACA_ESP32=esp32:esp32:esp32 PLACA_C3=esp32:esp32:esp32c3
PLACA_HELTEC=Heltec-esp32:esp32:heltec_wifi_lora_32_V3
CLI_DA_IDE=/opt/gros-extras/arduino-ide/resources/app/lib/backend/resources/arduino-cli
fonte_blink() {
    mkdir -p Blink
    printf 'void setup() { pinMode(%s, OUTPUT); Serial.begin(115200); }\nvoid loop() { digitalWrite(%s, !digitalRead(%s)); Serial.println("ola pisca"); delay(200); }\n' "$1" "$1" "$1" > Blink/Blink.ino
}
imagem_esp32() { tem "$(/opt/gros/arduino/packages/esp32/tools/esptool_py/*/esptool image-info "$1" 2>&1)" "Validation hash: "; }
placas_prontas() {
    versao "arduino-cli $(arduino-cli version | grep -om1 '[0-9]\+\.[0-9]\+\.[0-9]\+')"
    gros dev arduino status
    local l; l="$(arduino-cli core list)"; echo "$l"
    for p in arduino:avr esp32:esp32 Heltec-esp32:esp32; do tem "$l" "$p"; done
    l="$(arduino-cli lib list)"; echo "$l"
    for b in RadioLib "Heltec ESP32"; do tem "$l" "$b"; done
}
placa_uno() {
    versao "$PLACA_UNO"; fonte_blink LED_BUILTIN
    arduino-cli compile -b $PLACA_UNO --output-dir saida Blink
    tem "$(timeout 20 simavr -m atmega328p -f 16000000 saida/Blink.ino.elf 2>&1 | head -c 4000 || true)" "ola pisca"
}
placa_esp32() { versao "$PLACA_ESP32"; fonte_blink 2; arduino-cli compile -b $PLACA_ESP32 --output-dir saida Blink; imagem_esp32 saida/Blink.ino.bin; }
placa_esp32c3() { versao "$PLACA_C3"; fonte_blink 8; arduino-cli compile -b $PLACA_C3 --output-dir saida Blink; imagem_esp32 saida/Blink.ino.bin; }
placa_heltec() {
    versao "$PLACA_HELTEC"; mkdir -p LoRa
    cat > LoRa/LoRa.ino <<'EOF'
#include "Arduino.h"
#include "LoRaWan_APP.h"
static RadioEvents_t eventos;
static uint8_t pacote[] = "ola LoRa";
static void enviado() { Serial.println("enviado"); }
void setup() {
  Serial.begin(115200);
  Mcu.begin(HELTEC_BOARD, SLOW_CLK_TPYE);
  eventos.TxDone = enviado;
  Radio.Init(&eventos);
  Radio.SetChannel(915000000);
  Radio.SetTxConfig(MODEM_LORA, 14, 0, 0, 7, 1, 8, false, true, 0, 0, false, 3000);
}
void loop() { Radio.Send(pacote, sizeof pacote); delay(1000); Radio.IrqProcess(); }
EOF
    arduino-cli compile -b $PLACA_HELTEC --output-dir saida LoRa; imagem_esp32 saida/LoRa.ino.bin
}
placa_radiolib() {
    versao "RadioLib em $PLACA_ESP32"; mkdir -p Radio
    cat > Radio/Radio.ino <<'EOF'
#include <RadioLib.h>
SX1262 radio = new Module(8, 14, 12, 13);
void setup() { Serial.begin(115200); Serial.println(radio.begin(915.0)); }
void loop() { String s = "ola LoRa"; Serial.println(radio.transmit(s)); delay(1000); }
EOF
    arduino-cli compile -b $PLACA_ESP32 --output-dir saida Radio; imagem_esp32 saida/Radio.ino.bin
}
placa_ide() {      # o arduino-cli que a IDE 2 traz, com o arquivo de configuração que ela cria na primeira vez
    [ -x $CLI_DA_IDE ]
    versao "arduino-cli $($CLI_DA_IDE version | grep -om1 '[0-9]\+\.[0-9]\+\.[0-9]\+') da Arduino IDE"
    $CLI_DA_IDE config init --dest-dir "$PWD/arduinoIDE"
    local l; l="$($CLI_DA_IDE --config-file "$PWD/arduinoIDE/arduino-cli.yaml" core list)"; echo "$l"
    for p in arduino:avr esp32:esp32 Heltec-esp32:esp32; do tem "$l" "$p"; done
    fonte_blink LED_BUILTIN
    $CLI_DA_IDE --config-file "$PWD/arduinoIDE/arduino-cli.yaml" compile -b $PLACA_UNO --output-dir saida Blink
    [ -s saida/Blink.ino.hex ]
}
placa_ferramentas() {      # o que grava e depura: tem de rodar também na CPU sem AVX2
    local f n=0
    for f in /opt/gros/arduino/packages/*/tools/{esptool_py/*/esptool,*gdb/*/bin/*-gdb,openocd-esp32/*/bin/openocd,avrdude/*/bin/avrdude,mklittlefs/*/mklittlefs,mkspiffs/*/mkspiffs}; do
        case "$f" in */avrdude) "$f" '-?' ;; *esptool) "$f" version ;; *) "$f" --version ;; esac || { echo "não roda: $f"; return 1; }
        n=$((n + 1))
    done
    versao "$n programas"; [ $n -ge 10 ]
}
placa_devolver() {      # remover pelo arduino-cli só tira o atalho desta conta; o preparar põe de volta, sem senha
    arduino-cli core uninstall esp32:esp32
    if arduino-cli core list | grep -q '^esp32:esp32'; then echo "não saiu"; return 1; fi
    ls /opt/gros/arduino/packages/esp32/hardware/esp32/*/boards.txt
    gros dev arduino preparar
    tem "$(arduino-cli core list)" esp32:esp32
}

# ------------------------------------------------------------------ eletrônica, controle, ciência, estatística
spice_ola() {
    versao "$(ngspice --version | grep -om1 'ngspice-[0-9.]*')"
    printf 'divisor\nV1 a 0 10\nR1 a b 1k\nR2 b 0 3k\n.control\nop\nprint v(b)\nquit\n.endc\n.end\n' > ola.cir
    tem "$(ngspice -b ola.cir)" "v(b) = 7.500000e+00"
}
ghdl_ola() {
    versao "$(ghdl --version | awk 'NR==1{print $2}')"
    printf 'entity ola is end;\narchitecture a of ola is begin\n  process\n    variable s : integer := 0;\n  begin\n    for i in 1 to 4 loop s := s + i; end loop;\n    report "ola VHDL " & integer%simage(s); wait;\n  end process;\nend;\n' "'" > ola.vhd
    ghdl -a ola.vhd; ghdl -e ola; tem "$(ghdl -r ola 2>&1)" "ola VHDL 10"
}
fonte_verilog() { printf 'module ola;\n  integer i, s = 0;\n  initial begin for (i = 1; i <= 4; i = i + 1) s = s + i; $display("ola Verilog %%0d", s); $finish; end\nendmodule\n' > ola.v; }
icarus_ola() { versao "$(iverilog -V 2>/dev/null | awk 'NR==1{print $4}')"; fonte_verilog; iverilog -o ola ola.v; tem "$(vvp ola)" "ola Verilog 10"; }
verilator_ola() { versao "$(verilator --version | cut -d' ' -f2)"; fonte_verilog; verilator --binary -Wno-fatal -j 2 ola.v; tem "$(./obj_dir/Vola)" "ola Verilog 10"; }
octave_ola() {
    versao "$(octave-cli --version | awk 'NR==1{print $4}')"
    igual "$(octave-cli --norc --eval 'x = [2 1; 1 3] \ [3; 5]; printf("ola Octave %.1f %.1f\n", x)')" "ola Octave 0.8 1.4"
    tem "$(octave-cli --norc --eval 'pkg load control; p = pole(tf(1, [1 3 2])); printf("polos %g %g\n", sort(p))')" "polos -2 -1"
}
scilab_ola() {
    versao "$(dpkg-query -W -f='${Version}' scilab-cli)"
    echo 'x = [2 1; 1 3] \ [3; 5]; mprintf("ola Scilab %.1f %.1f\n", x(1), x(2)); exit(0)' > ola.sce
    tem "$(timeout 300 scilab-cli -nb -f ola.sce)" "ola Scilab 0.8 1.4"
}
maxima_ola() {
    versao "$(maxima --version | awk '{print $2}')"
    tem "$(maxima --very-quiet --batch-string='print("ola Maxima", integrate(x^2, x, 0, 3))$')" "ola Maxima 9"
}
r_ola() {
    versao "$(R --version | awk 'NR==1{print $3}')"
    echo 'm <- lm(y ~ x, data.frame(x = 1:4, y = 2 * (1:4) + 1)); cat("ola R", round(coef(m)), "\n")' > ola.R
    tem "$(Rscript ola.R)" "ola R 1 2"
}

# ------------------------------------------------------------------ texto e ROS
latex_abntex() {
    versao "$(pdflatex --version | head -n 1)"
    cat > ola.tex <<'EOF'
\documentclass[12pt,a4paper,brazil]{abntex2}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage[alf]{abntex2cite}
\titulo{Olá, ABNT}\autor{GROS}\local{São Paulo}\data{2026}
\begin{document}
\imprimircapa
\textual
\chapter{Introdução}
Ação e reação, segundo \cite{newton}.
\bibliography{ola}
\end{document}
EOF
    echo '@book{newton, author = {Isaac Newton}, title = {Principia}, publisher = {Royal Society}, address = {Londres}, year = {1687}}' > ola.bib
    latexmk -pdf -interaction=nonstopmode -halt-on-error ola.tex
    [ "$(head -c 5 ola.pdf)" = "%PDF-" ]; grep -qE 'Output written on ola.pdf \([2-9] pages' ola.log
    grep -q NEWTON ola.bbl; if grep -q 'undefined citations\|undefined references' ola.log; then return 1; fi
}
ros_colcon() {
    set +u; . /opt/ros/lyrical/setup.bash; set -u
    versao "ROS 2 $ROS_DISTRO"
    export ROS_LOG_DIR="$PWD/log-ros" ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
    mkdir -p src/ola_cpp/src src/ola_py/ola_py src/ola_py/resource
    cat > src/ola_cpp/CMakeLists.txt <<'EOF'
cmake_minimum_required(VERSION 3.20)
project(ola_cpp)
find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
add_executable(ola src/ola.cpp)
target_link_libraries(ola rclcpp::rclcpp)
install(TARGETS ola DESTINATION lib/${PROJECT_NAME})
ament_package()
EOF
    cat > src/ola_cpp/src/ola.cpp <<'EOF'
#include <rclcpp/rclcpp.hpp>
int main(int c, char **v) { rclcpp::init(c, v); auto n = std::make_shared<rclcpp::Node>("ola_cpp"); RCLCPP_INFO(n->get_logger(), "ola ROS C++"); rclcpp::shutdown(); }
EOF
    pacote_ros() { printf '<package format="3"><name>%s</name><version>1.0.0</version><description>ola</description><maintainer email="ola@example.com">ola</maintainer><license>MIT</license>%s<depend>%s</depend><export><build_type>%s</build_type></export></package>\n' "$@"; }
    pacote_ros ola_cpp '<buildtool_depend>ament_cmake</buildtool_depend>' rclcpp ament_cmake > src/ola_cpp/package.xml
    pacote_ros ola_py '' rclpy ament_python > src/ola_py/package.xml
    touch src/ola_py/ola_py/__init__.py src/ola_py/resource/ola_py
    printf 'import rclpy\ndef main():\n    rclpy.init(); n = rclpy.create_node("ola_py"); n.get_logger().info("ola ROS Python"); rclpy.shutdown()\n' > src/ola_py/ola_py/ola.py
    printf '[develop]\nscript_dir=$base/lib/ola_py\n[install]\ninstall_scripts=$base/lib/ola_py\n' > src/ola_py/setup.cfg
    cat > src/ola_py/setup.py <<'EOF'
from setuptools import setup
setup(name="ola_py", version="1.0.0", packages=["ola_py"], install_requires=["setuptools"],
      data_files=[("share/ament_index/resource_index/packages", ["resource/ola_py"]), ("share/ola_py", ["package.xml"])],
      entry_points={"console_scripts": ["ola = ola_py.ola:main"]})
EOF
    colcon build --executor sequential --event-handlers console_direct+
    set +u; . install/setup.bash; set -u
    tem "$(timeout 120 ros2 run ola_cpp ola 2>&1)" "ola ROS C++"; tem "$(timeout 120 ros2 run ola_py ola 2>&1)" "ola ROS Python"
}

# ------------------------------------------------------------------ "instalado não é rodando" (plano 7.1)
# o "desligar" do packages/metapacotes.ini (tests/test_toolchains.py confere) e o pcscd, que só o soquete liga;
# "usuario:x.service" é a unidade de usuário, desligada para todas as contas
SERVICOS="postgresql.service mysql.service mosquitto.service pcscd.service docker.service docker.socket containerd.service
    ubuntu-fan.service open-iscsi.service iscsid.service iscsid.socket epmd.service epmd.socket iperf3.service
    cups-browsed.service saned.socket gdomap.service lttng-sessiond.service podman.service podman.socket
    podman-auto-update.service podman-auto-update.timer podman-restart.service podman-clean-transient.service
    netavark-dhcp-proxy.service netavark-dhcp-proxy.socket usuario:podman.service usuario:podman.socket
    usuario:podman-auto-update.service usuario:podman-auto-update.timer usuario:podman-restart.service
    usuario:podman-clean-transient.service usuario:mosquitto.service usuario:fluidsynth.service usuario:jupyter-notebook.service
    sysstat.service sysstat-collect.timer sysstat-summary.timer sysstat-rotate.timer ckb-next-daemon.service
    usuario:openrazer-daemon.service"
servicos_desligados() {
    local s u r=0 n=0 todos meu
    for s in $SERVICOS; do
        u="${s#usuario:}" todos=() meu=()
        [ "$u" = "$s" ] || { todos=(--global); meu=(--user); }
        case "$(systemctl "${todos[@]}" is-enabled "$u" 2>/dev/null)" in ""|not-found) continue ;; enabled*) echo "liga sozinho: $s"; r=1 ;; esac
        n=$((n + 1))
        if [ -d /run/systemd/system ] && systemctl "${meu[@]}" is-active -q "$u" 2>/dev/null; then echo "rodando: $s"; r=1; fi
    done
    if ps -eo user:32,comm | awk '$2 ~ /^(postgres|mysqld|mosquitto|dockerd|containerd|pcscd)$/' | grep .; then echo "processo de pé"; r=1; fi
    versao "$n conferidos"; return $r
}

for grupo in "$@"; do
    echo ">> $grupo"
    case "$grupo" in
        nativo)
            prova "C com gcc" c_gcc; prova "C com clang" c_clang; prova "C++ com gcc" cpp_gcc; prova "C++ com clang" cpp_clang
            prova "CMake, Ninja, ccache e mold" cmake_ninja; prova "Java com javac" java_javac; prova "Java com Maven" java_maven
            prova "Java com Gradle" java_gradle; prova "C# de console" csharp_console; prova "ASP.NET responde" csharp_aspnet
            prova "Python com uv" python_uv ;;
        web) prova "Node.js" node_ola; prova "npm" npm_ola; prova "TypeScript" typescript_ola; prova "Elixir com mix" elixir_mix ;;
        banco) prova "PostgreSQL" postgres_ola; prova "MySQL" mysql_ola; prova "SQLite" sqlite_ola ;;
        embarcado)
            prova "Assembly AVR com avra, no simavr" avr_avra; prova "Assembly e C com avr-gcc, no simavr" avr_gas
            prova "Mosquitto publica e recebe" mosquitto_ola; prova "placas e bibliotecas na conta" placas_prontas
            prova "Blink no Uno, rodando no simavr" placa_uno; prova "Blink no ESP32" placa_esp32
            prova "Blink no ESP32-C3 (RISC-V)" placa_esp32c3; prova "LoRa da Heltec no WiFi LoRa 32 V3" placa_heltec
            prova "LoRa com a RadioLib" placa_radiolib; prova "pela Arduino IDE 2" placa_ide
            prova "gravadores e depuradores rodam" placa_ferramentas; prova "remover e devolver uma placa" placa_devolver ;;
        eletrica) prova "ngspice" spice_ola; prova "VHDL com GHDL" ghdl_ola; prova "Verilog com Icarus" icarus_ola; prova "Verilog com Verilator" verilator_ola ;;
        controle) prova "Octave e o pacote control" octave_ola; prova "Scilab" scilab_ola ;;
        ciencia) prova "Maxima" maxima_ola ;;
        estatistica) prova "R" r_ola ;;
        texto) prova "LaTeX com abnTeX2 vira PDF" latex_abntex ;;
        ros) prova "colcon: pacote C++ e pacote Python" ros_colcon ;;
        servicos) prova "nenhum serviço ligado" servicos_desligados ;;
    esac
done
echo
if [ $falhas = 0 ]; then echo "TOOLCHAINS: tudo certo ($*)"; else echo "TOOLCHAINS: $falhas falha(s) ($*)"; exit 1; fi
