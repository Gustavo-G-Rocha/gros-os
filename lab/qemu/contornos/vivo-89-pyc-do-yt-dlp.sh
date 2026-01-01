# shellcheck shell=bash
# contorno: sem o shahid.cpython-*.pyc do yt-dlp, que o vivo-90-sem-segredos.sh toma por segredo nosso
# A chave é do site, pública, e vem no .py do pacote; o .pyc nasce na instalação e nenhum pacote o lista. O Python o refaz sozinho.
# Sai daqui quando o tools/sem-segredos.py souber que o .pyc é do pacote dono do .py.
rm -f "$R"/usr/lib/python3/dist-packages/yt_dlp/extractor/__pycache__/shahid.cpython-*.pyc
