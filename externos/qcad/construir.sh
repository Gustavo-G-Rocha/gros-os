#!/bin/bash
# Compila o QCAD (edição comunitária, Qt 6) — mesmo caminho do pacote oficial do Arch Linux.
# Chamado por tools/externos.py dentro do chroot de compilação, com:
#   FONTES  pasta com qcad-$VERSAO/, qtjsapi-$VERSAO/ e qcadjsapi-$VERSAO/ extraídos (é o diretório atual)
#   DESTINO onde deixar a árvore final (vira /opt/gros-extras/qcad)
#   VERSAO, JOBS, CFLAGS/CXXFLAGS/LDFLAGS (do Ubuntu, x86-64 básico — nada de -march=native)
set -euo pipefail
cd "$FONTES"
ln -sfn "qcad-$VERSAO" qcad
ln -sfn "qtjsapi-$VERSAO" qtjsapi
ln -sfn "qcadjsapi-$VERSAO" qcadjsapi

comum=(-G Ninja -DCMAKE_BUILD_TYPE=Release
       -DCMAKE_INSTALL_RPATH=/opt/gros-extras/qcad -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON)

echo ">> qtjsapi"
(cd qtjsapi && cmake "${comum[@]}" . && ninja -j "$JOBS")
echo ">> qcad"
(cd qcad && cmake "${comum[@]}" -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DBUILD_QT6=ON . && ninja -j "$JOBS")
echo ">> qcadjsapi"
(cd qcadjsapi && cmake "${comum[@]}" . && ninja -j "$JOBS")

echo ">> árvore final"
cd qcad
cp -a examples fonts libraries linetypes patterns scripts themes ts plugins release/
cp readme.txt LICENSE.txt gpl-3.0.txt gpl-3.0-exceptions.txt cc-by-3.0.txt qcad.desktop qcad.1 release/ 2>/dev/null \
    || cp readme.txt LICENSE.txt qcad.desktop qcad.1 release/
cp -a release/. "$DESTINO/"
# sobras de compilação que não servem para rodar
find "$DESTINO" \( -name '*.a' -o -name '*.o' -o -name 'CMakeFiles' -o -name '*.cmake' -o -name 'Makefile' \
    -o -name '.gitignore' -o -name '*.pro' -o -name '*.pri' \) -prune -exec rm -rf {} +
ls "$DESTINO"
