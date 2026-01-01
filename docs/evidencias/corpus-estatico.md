# Corpus de arquivos — conferência estática

Gerado por `tools/checar-mime.py estatico` com os índices do archive (Contents/AppStream). Não instala nada: confere o `mimeapps.list` do `gros-desktop`, os tipos do Ubuntu 26.04 (`mime/tipos-resolute.tsv`) e do `gros-ros.xml`, e de onde vem cada aplicativo (`mime/aplicativos.ini`).

**Resultado: 160/160 arquivos do corpus com tipo conhecido e aplicativo padrão vindo da edição Full.** 0 problema(s), 0 aviso(s).

Colunas: *pelo nome* = o que os globs do sistema dão só pelo nome ("=" bate; "conteúdo decide" = empate resolvido pelos bytes do arquivo, conferido no modo sistema); *declara* = o aplicativo lista o tipo no `.desktop`/AppStream ("não" ainda abre, porque o padrão do `mimeapps.list` vale assim mesmo).

## Documentos e escritório

| Arquivo | Tipo esperado | Pelo nome | Abre com | Origem | Declara | OK | Observação |
|---|---|---|---|---|---|---|---|
| `documentos/exemplo.pdf` | `application/pdf` | = | `org.kde.okular.desktop` | deb:okular | sim | sim |  |
| `documentos/exemplo.odt` | `application/vnd.oasis.opendocument.text` | = | `libreoffice-writer.desktop` | deb:libreoffice-writer | sim | sim |  |
| `documentos/exemplo.ods` | `application/vnd.oasis.opendocument.spreadsheet` | = | `libreoffice-calc.desktop` | deb:libreoffice-calc | sim | sim |  |
| `documentos/exemplo.odp` | `application/vnd.oasis.opendocument.presentation` | = | `libreoffice-impress.desktop` | deb:libreoffice-impress | sim | sim |  |
| `documentos/exemplo.odg` | `application/vnd.oasis.opendocument.graphics` | = | `libreoffice-draw.desktop` | deb:libreoffice-draw | sim | sim |  |
| `documentos/exemplo.docx` | `application/vnd.openxmlformats-officedocument.wordprocessingml.document` | = | `libreoffice-writer.desktop` | deb:libreoffice-writer | sim | sim |  |
| `documentos/exemplo.xlsx` | `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` | = | `libreoffice-calc.desktop` | deb:libreoffice-calc | sim | sim |  |
| `documentos/exemplo.pptx` | `application/vnd.openxmlformats-officedocument.presentationml.presentation` | = | `libreoffice-impress.desktop` | deb:libreoffice-impress | sim | sim |  |
| `documentos/exemplo.rtf` | `application/rtf` | = | `libreoffice-writer.desktop` | deb:libreoffice-writer | sim | sim |  |
| `documentos/tabela.csv` | `text/csv` | = | `libreoffice-calc.desktop` | deb:libreoffice-calc | sim | sim |  |
| `documentos/tabela.tsv` | `text/tab-separated-values` | = | `libreoffice-calc.desktop` | deb:libreoffice-calc | sim | sim |  |
| `documentos/livro.epub` | `application/epub+zip` | = | `org.kde.okular.desktop` | deb:okular | sim | sim |  |
| `documentos/diagrama.drawio` | `application/vnd.jgraph.mxfile` | = | `com.jgraph.drawio.desktop.desktop` | flatpak:com.jgraph.drawio.desktop | sim | sim | tipo do gros-arquivos.xml (o mesmo nome que o draw.io declara) |
| `documentos/livro.fb2` | `application/x-fictionbook+xml` | = | `calibre-ebook-viewer.desktop` | deb:calibre | sim | sim |  |
| `documentos/pagina.djvu` | `image/vnd.djvu` | conteúdo decide | `org.kde.okular.desktop` | deb:okular | sim | sim | página em branco (só o bloco INFO) |
| `documentos/pagina.xps` | `application/vnd.ms-xpsdocument` | = | `org.kde.okular.desktop` | deb:okular | sim | sim |  |
| `documentos/quadrinho.cbz` | `application/vnd.comicbook+zip` | = | `org.kde.okular.desktop` | deb:okular | sim | sim |  |
| `documentos/leia-me.md` | `text/markdown` | = | `org.kde.kate.desktop` | deb:kate | sim | sim |  |
| `documentos/artigo.tex` | `text/x-tex` | = | `texstudio.desktop` | deb:texstudio | sim | sim |  |
| `documentos/referencias.bib` | `text/x-bibtex` | = | `texstudio.desktop` | deb:texstudio | não | sim |  |
| `documentos/notas.txt` | `text/plain` | = | `org.kde.kate.desktop` | deb:kate | sim | sim |  |
| `documentos/registro.log` | `text/x-log` | = | `org.kde.kate.desktop` | deb:kate | sim | sim |  |
| `documentos/dados.json` | `application/json` | conteúdo decide | `org.kde.kate.desktop` | deb:kate | sim | sim |  |
| `documentos/dados.xml` | `application/xml` | = | `org.kde.kate.desktop` | deb:kate | sim | sim |  |
| `documentos/config.yaml` | `application/yaml` | = | `org.kde.kate.desktop` | deb:kate | sim | sim |  |
| `documentos/config.toml` | `application/toml` | = | `org.kde.kate.desktop` | deb:kate | sim | sim |  |
| `documentos/config.ini` | `text/plain` | texto | `org.kde.kate.desktop` | deb:kate | sim | sim | não há tipo próprio de INI no shared-mime-info 2.4: é texto puro (abre no Kate do mesmo jeito) |
| `documentos/mensagem.eml` | `message/rfc822` | = | `org.mozilla.thunderbird.desktop` | flatpak:org.mozilla.thunderbird | sim | sim |  |
| `documentos/caixa.mbox` | `application/mbox` | = | `org.mozilla.thunderbird.desktop` | flatpak:org.mozilla.thunderbird | não | sim |  |
| `documentos/evento.ics` | `text/calendar` | = | `org.mozilla.thunderbird.desktop` | flatpak:org.mozilla.thunderbird | sim | sim |  |
| `documentos/contato.vcf` | `text/vcard` | = | `org.mozilla.thunderbird.desktop` | flatpak:org.mozilla.thunderbird | sim | sim |  |
| `documentos/fonte.ttf` | `font/ttf` | = | `org.kde.kfontview.desktop` | deb:plasma-workspace | ? | sim |  |
| `documentos/fonte.woff` | `font/woff` | = | `org.kde.kfontview.desktop` | deb:plasma-workspace | ? | sim |  |
| `documentos/certificado.crt` | `application/x-x509-ca-cert` | application/pkix-cert | `org.kde.kleopatra.desktop` | deb:kleopatra | não | sim | autoassinado com chave de TESTE determinística (sem valor nenhum) |
| `documentos/chave-publica.pem` | `application/x-pem-file` | conteúdo decide | `org.kde.kleopatra.desktop` | deb:kleopatra | não | sim | chave pública de teste; sem o pacote gcr o 26.04 chama todo *.pem de certificado |
| `documentos/chave-publica.gpg` | `application/pgp-keys` | conteúdo decide | `org.kde.kleopatra.desktop` | deb:kleopatra | não | sim | chave pública OpenPGP de TESTE |

## Imagem

| Arquivo | Tipo esperado | Pelo nome | Abre com | Origem | Declara | OK | Observação |
|---|---|---|---|---|---|---|---|
| `documentos/exemplo.ai` | `application/illustrator` | = | `org.inkscape.Inkscape.desktop` | deb:inkscape | sim | sim | Illustrator moderno é um PDF por dentro; o Inkscape importa |
| `imagem/foto.jpg` | `image/jpeg` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim |  |
| `imagem/figura.png` | `image/png` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim |  |
| `imagem/animacao.gif` | `image/gif` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim |  |
| `imagem/bitmap.bmp` | `image/bmp` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim |  |
| `imagem/digitalizacao.tiff` | `image/tiff` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim |  |
| `imagem/figura.webp` | `image/webp` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim | WebP sem perda (VP8L) |
| `imagem/foto.avif` | `image/avif` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim |  |
| `imagem/foto.heic` | `image/heif` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim | o 26.04 chama HEIC de image/heif (image/heic é só apelido) |
| `imagem/foto.jxl` | `image/jxl` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim |  |
| `imagem/icone.ico` | `image/vnd.microsoft.icon` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim |  |
| `imagem/textura.tga` | `image/x-tga` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim |  |
| `imagem/desenho.svg` | `image/svg+xml` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim |  |
| `imagem/camadas.psd` | `image/vnd.adobe.photoshop` | = | `org.kde.krita.desktop` | deb:krita | não | sim |  |
| `imagem/camadas.ora` | `image/openraster` | = | `org.kde.krita.desktop` | deb:krita | sim | sim |  |
| `imagem/vetor.eps` | `image/x-eps` | = | `org.inkscape.Inkscape.desktop` | deb:inkscape | sim | sim |  |
| `imagem/vetor.wmf` | `image/wmf` | = | `org.inkscape.Inkscape.desktop` | deb:inkscape | sim | sim |  |
| `imagem/vetor.emf` | `image/emf` | = | `org.inkscape.Inkscape.desktop` | deb:inkscape | sim | sim |  |
| `imagem/camera.dng` | `image/x-adobe-dng` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim | DNG mínimo (LinearRaw 8 bits) |
| `imagem/hdr.exr` | `image/x-exr` | = | `org.kde.gwenview.desktop` | deb:gwenview | não | sim |  |
| `imagem/hdr.hdr` | `image/x-hdr` | = | `org.kde.gwenview.desktop` | deb:gwenview | não | sim | tipo do KDE Frameworks (kde6.xml): todo sistema com Plasma tem |
| `imagem/textura.dds` | `image/x-dds` | = | `org.kde.gwenview.desktop` | deb:gwenview | não | sim |  |

## Áudio e vídeo

| Arquivo | Tipo esperado | Pelo nome | Abre com | Origem | Declara | OK | Observação |
|---|---|---|---|---|---|---|---|
| `audio/tom.wav` | `audio/vnd.wave` | = | `org.kde.elisa.desktop` | deb:elisa | sim | sim | o 26.04 chama WAV de audio/vnd.wave |
| `audio/tom.aiff` | `audio/x-aiff` | = | `org.kde.elisa.desktop` | deb:elisa | não | sim |  |
| `audio/silencio.mp3` | `audio/mpeg` | = | `org.kde.elisa.desktop` | deb:elisa | sim | sim |  |
| `audio/silencio.flac` | `audio/flac` | = | `org.kde.elisa.desktop` | deb:elisa | sim | sim |  |
| `audio/silencio.opus` | `audio/x-opus+ogg` | conteúdo decide | `org.kde.elisa.desktop` | deb:elisa | sim | sim |  |
| `audio/silencio.ogg` | `audio/x-vorbis+ogg` | conteúdo decide | `org.kde.elisa.desktop` | deb:elisa | sim | sim | Ogg Vorbis |
| `audio/silencio.m4a` | `audio/mp4` | = | `org.kde.elisa.desktop` | deb:elisa | sim | sim | AAC em MP4 |
| `audio/silencio.wma` | `audio/x-ms-wma` | = | `org.kde.elisa.desktop` | deb:elisa | sim | sim |  |
| `audio/melodia.mid` | `audio/midi` | = | `vlc.desktop` | deb:vlc | sim | sim | toca pelo FluidSynth |
| `video/quadros.avi` | `video/vnd.avi` | = | `org.kde.haruna.desktop` | deb:haruna | sim | sim | MJPEG; o 26.04 chama AVI de video/vnd.avi |
| `video/quadros.mkv` | `video/x-matroska` | = | `org.kde.haruna.desktop` | deb:haruna | sim | sim | MJPEG em Matroska |
| `video/cor.mp4` | `video/mp4` | = | `org.kde.haruna.desktop` | deb:haruna | sim | sim | H.264 |
| `video/cor.webm` | `video/webm` | = | `org.kde.haruna.desktop` | deb:haruna | sim | sim | VP9 |
| `video/cor.mov` | `video/quicktime` | = | `org.kde.haruna.desktop` | deb:haruna | sim | sim |  |
| `video/cor.ogv` | `video/ogg` | = | `org.kde.haruna.desktop` | deb:haruna | sim | sim | Theora |
| `video/cor.mpg` | `video/mpeg` | = | `org.kde.haruna.desktop` | deb:haruna | sim | sim |  |
| `video/cor.wmv` | `video/x-ms-wmv` | = | `org.kde.haruna.desktop` | deb:haruna | sim | sim |  |
| `video/legenda.srt` | `application/x-subrip` | = | `org.kde.haruna.desktop` | deb:haruna | não | sim |  |
| `video/legenda.vtt` | `text/vtt` | = | `org.kde.haruna.desktop` | deb:haruna | não | sim |  |
| `video/legenda.ass` | `text/x-ssa` | = | `org.kde.haruna.desktop` | deb:haruna | não | sim | com todos os campos: o ffmpeg (mpv, Haruna) perde o texto se o Format vier encurtado |
| `video/lista.m3u` | `audio/x-mpegurl` | conteúdo decide | `org.kde.haruna.desktop` | deb:haruna | sim | sim |  |

## Compactados, instaladores e imagens de disco

| Arquivo | Tipo esperado | Pelo nome | Abre com | Origem | Declara | OK | Observação |
|---|---|---|---|---|---|---|---|
| `compactados/pacote.zip` | `application/zip` | = | `org.kde.ark.desktop` | deb:ark | sim | sim |  |
| `compactados/pacote.tar` | `application/x-tar` | = | `org.kde.ark.desktop` | deb:ark | sim | sim |  |
| `compactados/pacote.tar.gz` | `application/x-compressed-tar` | = | `org.kde.ark.desktop` | deb:ark | sim | sim |  |
| `compactados/notas.gz` | `application/gzip` | = | `org.kde.ark.desktop` | deb:ark | sim | sim |  |
| `compactados/notas.bz2` | `application/x-bzip2` | = | `org.kde.ark.desktop` | deb:ark | sim | sim |  |
| `compactados/notas.xz` | `application/x-xz` | = | `org.kde.ark.desktop` | deb:ark | sim | sim |  |
| `compactados/notas.zst` | `application/zstd` | = | `org.kde.ark.desktop` | deb:ark | sim | sim | bloco sem compressão |
| `compactados/notas.lz4` | `application/x-lz4` | = | `org.kde.ark.desktop` | deb:ark | sim | sim | bloco sem compressão |
| `compactados/pacote.7z` | `application/x-7z-compressed` | = | `org.kde.ark.desktop` | deb:ark | sim | sim | método Copy |
| `compactados/pacote.cab` | `application/vnd.ms-cab-compressed` | = | `org.kde.ark.desktop` | deb:ark | sim | sim |  |
| `compactados/disco.iso` | `application/vnd.efi.iso` | = | `org.kde.ark.desktop` | deb:ark | sim | sim | o 26.04 chama ISO de application/vnd.efi.iso (x-cd-image é apelido) |
| `compactados/disquete.img` | `application/vnd.efi.img` | = | `org.kde.isoimagewriter.desktop` | deb:isoimagewriter | sim | sim | FAT12 vazio de 32 KiB |
| `compactados/exemplo.deb` | `application/vnd.debian.binary-package` | = | `org.kde.ark.desktop` | deb:ark | sim | sim | pacote de exemplo; não instale |
| `compactados/programa.exe` | `application/x-msdownload` | = | `com.usebottles.bottles.desktop` | flatpak:com.usebottles.bottles | sim | sim | PE32+ de console que só sai com 0; o 26.04 chama .exe de application/x-msdownload |
| `compactados/programa.jar` | `application/java-archive` | = | `openjdk-25-java.desktop` | deb:openjdk-25-jre via openjdk-25-jdk | ? | sim | java -jar roda e sai |
| `compactados/disco.qcow2` | `application/x-qemu-disk` | = | `virt-manager.desktop` | deb:virt-manager | não | sim |  |
| `compactados/disco.vdi` | `application/x-vdi-disk` | = | `virt-manager.desktop` | deb:virt-manager | não | sim |  |
| `compactados/disco.vmdk` | `application/x-vmdk-disk` | = | `virt-manager.desktop` | deb:virt-manager | não | sim | streamOptimized de 1 MiB, vazio |
| `compactados/disco.vhd` | `application/x-vhd-disk` | conteúdo decide | `virt-manager.desktop` | deb:virt-manager | não | sim | *.vhd também é VHDL: decide o conteúdo |
| `compactados/maquina.ova` | `application/ovf` | = | `virt-manager.desktop` | deb:virt-manager | não | sim |  |
| `compactados/arquivo.torrent` | `application/x-bittorrent` | = | `org.kde.ktorrent.desktop` | deb:ktorrent | sim | sim |  |

## CAD, 3D e fabricação

| Arquivo | Tipo esperado | Pelo nome | Abre com | Origem | Declara | OK | Observação |
|---|---|---|---|---|---|---|---|
| `cad/desenho.dxf` | `image/vnd.dxf` | = | `librecad.desktop` | deb:librecad | sim | sim |  |
| `cad/peca.step` | `model/step` | = | `org.freecad.FreeCAD.desktop` | flatpak:org.freecad.FreeCAD | sim | sim | o 26.04 não define STEP: o tipo vem do gros-arquivos.xml (o mesmo nome que o FreeCAD declara) |
| `cad/ponto.igs` | `model/iges` | = | `org.freecad.FreeCAD.desktop` | flatpak:org.freecad.FreeCAD | sim | sim |  |
| `cad/peca.stl` | `model/stl` | = | `f3d.desktop` | deb:f3d | não | sim | STL binário: tetraedro |
| `cad/peca.obj` | `model/obj` | conteúdo decide | `f3d.desktop` | deb:f3d | não | sim | *.obj também é TGIF no shared-mime-info: decide o conteúdo |
| `cad/peca.3mf` | `model/3mf` | = | `f3d.desktop` | deb:f3d | não | sim |  |
| `cad/peca.ply` | `model/x-ply` | = | `f3d.desktop` | deb:f3d | não | sim | tipo definido pelo MeshLab (o F3D do 26.04 não traz XML de tipos) |
| `cad/peca.off` | `model/x-geomview-off` | = | `f3d.desktop` | deb:f3d | não | sim | tipo definido pelo MeshLab |
| `cad/peca.gltf` | `model/gltf+json` | = | `f3d.desktop` | deb:f3d | não | sim |  |
| `cad/peca.glb` | `model/gltf-binary` | = | `f3d.desktop` | deb:f3d | não | sim |  |
| `cad/peca.dae` | `model/vnd.collada+xml` | = | `f3d.desktop` | deb:f3d | não | sim | tipo definido pelo MeshLab |
| `cad/peca.scad` | `application/x-openscad` | = | `openscad.desktop` | deb:openscad | sim | sim | tipo definido pelo OpenSCAD |
| `cad/peca.gcode` | `text/x.gcode` | = | `PrusaGcodeviewer.desktop` | deb:prusa-slicer | ? | sim |  |
| `cad/predio.ifc` | `application/x-ifc` | = | `org.freecad.FreeCAD.desktop` | flatpak:org.freecad.FreeCAD | não | sim | tipo do gros-arquivos.xml |
| `cad/projeto.FCStd` | `application/x-extension-fcstd` | = | `org.freecad.FreeCAD.desktop` | flatpak:org.freecad.FreeCAD | sim | sim | documento vazio do FreeCAD; tipo do gros-arquivos.xml e do FreeCAD |

## Eletrônica e firmware

| Arquivo | Tipo esperado | Pelo nome | Abre com | Origem | Declara | OK | Observação |
|---|---|---|---|---|---|---|---|
| `eletronica/placa.kicad_sch` | `application/x-kicad-schematic` | = | `org.kicad.eeschema.desktop` | deb:kicad | ? | sim | tipo definido pelo KiCad |
| `eletronica/placa.kicad_pcb` | `application/x-kicad-pcb` | = | `org.kicad.pcbnew.desktop` | deb:kicad | ? | sim | tipo definido pelo KiCad |
| `eletronica/placa.kicad_pro` | `application/x-kicad-project` | = | `org.kicad.kicad.desktop` | deb:kicad | sim | sim | tipo definido pelo KiCad |
| `eletronica/cobre.gbr` | `application/vnd.gerber` | conteúdo decide | `org.kicad.gerbview.desktop` | deb:kicad | ? | sim | *.gbr também é pincel do GIMP: decide o conteúdo |
| `eletronica/furos.drl` | `application/x-excellon` | = | `org.kicad.gerbview.desktop` | deb:kicad | ? | sim |  |
| `eletronica/circuito.cir` | `text/plain` | texto | `org.kde.kate.desktop` | deb:kate | sim | sim | sem tipo próprio para netlist SPICE no 26.04: texto puro |
| `eletronica/ondas.vcd` | `application/vnd.gtkwave-vcd` | = | `gtkwave.desktop` | deb:gtkwave | sim | sim | tipo definido pelo GTKWave |
| `eletronica/contador.v` | `text/x-verilog` | = | `org.kde.kate.desktop` | deb:kate | sim | sim |  |
| `eletronica/contador.vhdl` | `text/x-vhdl` | = | `org.kde.kate.desktop` | deb:kate | sim | sim |  |
| `eletronica/captura.sr` | `application/vnd.sigrok.session` | = | `org.sigrok.PulseView.desktop` | deb:pulseview | sim | sim | o PulseView declara o tipo mas ninguém o define: vem do gros-arquivos.xml |
| `eletronica/firmware.hex` | `text/x-ihex` | conteúdo decide | `org.kde.okteta.desktop` | deb:okteta | não | sim | tipo definido pelo Okteta |
| `eletronica/blink.ino` | `text/x-arduino` | = | `org.kde.kate.desktop` | deb:kate | sim | sim | o tipo vem do pacote arduino, que a Full puxa como dependência; sem ele é texto puro |
| `eletronica/projeto.fzz` | `application/x-fritzing-fzz` | = | `org.fritzing.Fritzing.desktop` | deb:fritzing | sim | sim | tipo definido pelo Fritzing |

## GIS e levantamento

| Arquivo | Tipo esperado | Pelo nome | Abre com | Origem | Declara | OK | Observação |
|---|---|---|---|---|---|---|---|
| `gis/pontos.geojson` | `application/geo+json` | = | `org.qgis.qgis.desktop` | deb:qgis | não | sim |  |
| `gis/pontos.kml` | `application/vnd.google-earth.kml+xml` | = | `org.qgis.qgis.desktop` | deb:qgis | sim | sim |  |
| `gis/pontos.kmz` | `application/vnd.google-earth.kmz` | = | `org.qgis.qgis.desktop` | deb:qgis | sim | sim |  |
| `gis/trilha.gpx` | `application/gpx+xml` | = | `org.qgis.qgis.desktop` | deb:qgis | não | sim |  |
| `gis/pontos.gml` | `application/gml+xml` | = | `org.qgis.qgis.desktop` | deb:qgis | não | sim |  |
| `gis/pontos.shp` | `application/x-esri-shape` | = | `org.qgis.qgis.desktop` | deb:qgis | sim | sim | acompanha .shx, .dbf e .prj; tipo definido pelo QGIS |
| `gis/pontos.shx` | `application/x-esri-shape` | = | `org.qgis.qgis.desktop` | deb:qgis | sim | sim | o QGIS usa o mesmo tipo para .shp e .shx |
| `gis/pontos.dbf` | `application/vnd.dbf` | = | `libreoffice-calc.desktop` | deb:libreoffice-calc | sim | sim |  |
| `gis/pontos.prj` | `application/x-esri-crs` | = | `org.kde.kate.desktop` | deb:kate | não | sim | projeção do shapefile (texto WKT); tipo definido pelo QGIS |
| `gis/pontos.gpkg` | `application/geopackage+sqlite3` | = | `org.qgis.qgis.desktop` | deb:qgis | sim | sim | tipo definido pelo QGIS/GDAL; sem ele é SQLite |
| `gis/geotiff.tif` | `image/tiff` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim | GeoTIFF tem o mesmo tipo do TIFF comum: abre no Gwenview; QGIS fica no 'Abrir com' |
| `gis/nuvem.las` | `application/vnd.las` | = | `cloudcompare.desktop` | deb:cloudcompare | não | sim | o 26.04 não define LAS: vem do gros-arquivos.xml (nome da IANA) |

## Dados e ciência

| Arquivo | Tipo esperado | Pelo nome | Abre com | Origem | Declara | OK | Observação |
|---|---|---|---|---|---|---|---|
| `dados/banco.sqlite` | `application/vnd.sqlite3` | conteúdo decide | `sqlitebrowser.desktop` | deb:sqlitebrowser | sim | sim |  |
| `dados/despejo.sql` | `application/sql` | = | `io.dbeaver.DBeaverCommunity.desktop` | flatpak:io.dbeaver.DBeaverCommunity | sim | sim |  |
| `dados/caderno.ipynb` | `application/x-ipynb+json` | = | `jupyterlab.desktop` | deb:jupyterlab | sim | sim |  |
| `dados/analise.R` | `text/plain` | texto | `org.kde.kate.desktop` | deb:kate | sim | sim | sem tipo próprio de R no 26.04 até o RStudio entrar (Fase 5) |
| `dados/linhas.ndjson` | `text/plain` | texto | `org.kde.kate.desktop` | deb:kate | sim | sim | sem tipo próprio de NDJSON no 26.04: texto puro |

## ROS e robótica

| Arquivo | Tipo esperado | Pelo nome | Abre com | Origem | Declara | OK | Observação |
|---|---|---|---|---|---|---|---|
| `ros/gravacao.db3` | `application/x-rosbag2-sqlite3` | = | `gros-plotjuggler.desktop` | gros:gros-mime | sim | sim | rosbag2 (sqlite3, esquema 4) com 2 mensagens |
| `ros/gravacao.mcap` | `application/x-mcap` | = | `gros-plotjuggler.desktop` | gros:gros-mime | sim | sim | MCAP perfil ros2 com 2 mensagens e resumo |
| `ros/robo.urdf` | `application/x-urdf+xml` | = | `gros-abrir-robo.desktop` | gros:gros-mime | sim | sim |  |
| `ros/robo.urdf.xacro` | `application/x-xacro+xml` | = | `gros-abrir-robo.desktop` | gros:gros-mime | sim | sim |  |
| `ros/mundo.sdf` | `application/x-sdf+xml` | = | `org.kde.kate.desktop` | deb:kate | sim | sim | abre no Kate: um SDF pode carregar plugin .so; o Gazebo fica no botão direito e no 'Abrir com' |
| `ros/arena.world` | `application/x-sdf+xml` | = | `org.kde.kate.desktop` | deb:kate | sim | sim | .world é SDF por dentro (o mesmo tipo) |
| `ros/visao.rviz` | `application/x-rviz` | = | `gros-abrir-rviz.desktop` | gros:gros-mime | sim | sim |  |
| `ros/teste.launch.py` | `text/x-ros2-launch-python` | = | `org.kde.kate.desktop` | deb:kate | sim | sim |  |
| `ros/teste.launch.xml` | `application/x-ros2-launch+xml` | = | `org.kde.kate.desktop` | deb:kate | sim | sim |  |
| `ros/teste.launch.yaml` | `application/x-ros2-launch+yaml` | = | `org.kde.kate.desktop` | deb:kate | sim | sim |  |
| `ros/parametros.yaml` | `application/yaml` | = | `org.kde.kate.desktop` | deb:kate | sim | sim | parâmetros de nó: é YAML comum |
| `ros/mapa.pgm` | `image/x-portable-graymap` | = | `org.kde.gwenview.desktop` | deb:gwenview | sim | sim | mapa do Nav2 (20 x 20) |
| `ros/mapa.yaml` | `application/yaml` | = | `org.kde.kate.desktop` | deb:kate | sim | sim | metadados do mapa: YAML comum |
| `ros/nuvem.pcd` | `application/x-pcd` | = | `cloudcompare.desktop` | deb:cloudcompare | não | sim | *.pcd também é Kodak Photo CD no shared-mime-info: o gros-ros.xml ganha pelo peso do glob |
| `ros/arvore.xml` | `application/xml` | = | `org.kde.kate.desktop` | deb:kate | sim | sim | árvore de comportamento (BehaviorTree.CPP): XML comum |

## Lacunas conhecidas (decisão do Gustavo)

Arquivos do corpus cujo tipo a edição Full ainda não sabe abrir com dois cliques. Não contam como falha; a sugestão para cada um está no ADR 0019.

- `dados/medidas.nc` (`application/x-netcdf`): sem visualizador de netCDF na Full; o QGIS abre como raster georreferenciado (Abrir com)
- `dados/matriz.mat` (`application/octet-stream`): o 26.04 não define .mat e nenhum programa da Full abre com dois cliques (o Octave executaria o arquivo como script); hoje: Octave → load('matriz.mat')
- `dados/medidas.h5` (`application/x-hdf`): não há visualizador de HDF5 na Full (só o hdf5-tools, de terminal); o 26.04 tem o vitables
- `ros/gravacao.bag` (`application/x-ros-bag`): bag do ROS 1: o ROS 2 Lyrical não lê, nem o PlotJuggler; dois cliques mostram um aviso pedindo para converter para MCAP/rosbag2

## Problemas

- nenhum

## Avisos

- nenhum

## Tipos com padrão no mimeapps.list mas sem arquivo no corpus

`application/msword`, `application/oxps`, `application/pgp-encrypted`, `application/pgp-signature`, `application/pkcs12`, `application/pkix-cert+pem`, `application/postscript`, `application/sla`, `application/vnd.amazon.mobi8-ebook`, `application/vnd.android.package-archive`, `application/vnd.comicbook-rar`, `application/vnd.corel-draw`, `application/vnd.gtkwave-fst`, `application/vnd.gtkwave-ghw`, `application/vnd.gtkwave-gtkw`, `application/vnd.laszip`, `application/vnd.ms-excel`, `application/vnd.ms-powerpoint`, `application/vnd.ms-publisher`, `application/vnd.ms-visio.drawing.main+xml`, `application/vnd.oasis.opendocument.text-template`, `application/vnd.rar`, `application/vnd.visio`, `application/x-amf`, `application/x-apple-diskimage`, `application/x-arj`, `application/x-blender`, `application/x-bzip2-compressed-tar`, `application/x-fritzing-fz`, `application/x-gerber-job`, `application/x-krita`, `application/x-lha`, `application/x-lz4-compressed-tar`, `application/x-mobipocket-ebook`, `application/x-msi`, `application/x-pkcs12`, `application/x-qgis-project`, `application/x-rpm`, `application/x-spss-por`, `application/x-spss-sav`, `application/x-vhdx-disk`, `application/x-xz-compressed-tar`, `application/x-zstd-compressed-tar`, `audio/aac`, `audio/ogg`, `audio/x-ape`, `font/collection`, `font/otf`, `font/woff2`, `image/vnd.djvu+multipage`, `image/vnd.dwg`, `image/x-canon-cr2`, `image/x-canon-cr3`, `image/x-fuji-raf`, `image/x-nikon-nef`, `image/x-portable-bitmap`, `image/x-portable-pixmap`, `image/x-sony-arw`, `image/x-xcf`, `inode/directory`, `model/x-wavefront-obj`, `text/x-python`, `text/x-python3`, `text/x-srecord`, `text/x-svsrc`, `text/x-todo-txt`, `video/3gpp`, `video/mp2t`, `video/x-flv`, `video/x-theora+ogg`, `x-scheme-handler/magnet`

## De onde vem cada aplicativo citado

| .desktop | Origem | Confere |
|---|---|---|
| `PrusaGcodeviewer.desktop` | deb:prusa-slicer | sim |
| `blender.desktop` | deb:blender | sim |
| `calibre-ebook-viewer.desktop` | deb:calibre | sim |
| `cloudcompare.desktop` | deb:cloudcompare | sim |
| `com.github.jeromerobert.pdfarranger.desktop` | deb:pdfarranger | sim |
| `com.jgraph.drawio.desktop.desktop` | flatpak:com.jgraph.drawio.desktop | sim |
| `com.orcaslicer.OrcaSlicer.desktop` | flatpak:com.orcaslicer.OrcaSlicer | sim |
| `com.usebottles.bottles.desktop` | flatpak:com.usebottles.bottles | sim |
| `f3d.desktop` | deb:f3d | sim |
| `gimp.desktop` | deb:gimp | sim |
| `gros-abrir-mundo.desktop` | gros:gros-mime | sim |
| `gros-abrir-robo.desktop` | gros:gros-mime | sim |
| `gros-abrir-rviz.desktop` | gros:gros-mime | sim |
| `gros-bag-info.desktop` | gros:gros-mime | sim |
| `gros-plotjuggler.desktop` | gros:gros-mime | sim |
| `gtkwave.desktop` | deb:gtkwave | sim |
| `io.dbeaver.DBeaverCommunity.desktop` | flatpak:io.dbeaver.DBeaverCommunity | sim |
| `jabref.desktop` | deb:jabref | sim |
| `jupyterlab.desktop` | deb:jupyterlab | sim |
| `librecad.desktop` | deb:librecad | sim |
| `libreoffice-calc.desktop` | deb:libreoffice-calc | sim |
| `libreoffice-draw.desktop` | deb:libreoffice-draw | sim |
| `libreoffice-impress.desktop` | deb:libreoffice-impress | sim |
| `libreoffice-writer.desktop` | deb:libreoffice-writer | sim |
| `meshlab.desktop` | deb:meshlab | sim |
| `openjdk-25-java.desktop` | deb:openjdk-25-jre via openjdk-25-jdk | sim |
| `openscad.desktop` | deb:openscad | sim |
| `org.freecad.FreeCAD.desktop` | flatpak:org.freecad.FreeCAD | sim |
| `org.fritzing.Fritzing.desktop` | deb:fritzing | sim |
| `org.gnu.pspp.desktop` | deb:pspp | sim |
| `org.inkscape.Inkscape.desktop` | deb:inkscape | sim |
| `org.kde.ark.desktop` | deb:ark | sim |
| `org.kde.dolphin.desktop` | deb:dolphin | sim |
| `org.kde.elisa.desktop` | deb:elisa | sim |
| `org.kde.ghostwriter.desktop` | deb:ghostwriter | sim |
| `org.kde.gwenview.desktop` | deb:gwenview | sim |
| `org.kde.haruna.desktop` | deb:haruna | sim |
| `org.kde.isoimagewriter.desktop` | deb:isoimagewriter | sim |
| `org.kde.kate.desktop` | deb:kate | sim |
| `org.kde.kfontview.desktop` | deb:plasma-workspace | sim |
| `org.kde.kleopatra.desktop` | deb:kleopatra | sim |
| `org.kde.krita.desktop` | deb:krita | sim |
| `org.kde.ktorrent.desktop` | deb:ktorrent | sim |
| `org.kde.okteta.desktop` | deb:okteta | sim |
| `org.kde.okular.desktop` | deb:okular | sim |
| `org.kicad.eeschema.desktop` | deb:kicad | sim |
| `org.kicad.gerbview.desktop` | deb:kicad | sim |
| `org.kicad.kicad.desktop` | deb:kicad | sim |
| `org.kicad.pcbnew.desktop` | deb:kicad | sim |
| `org.mozilla.thunderbird.desktop` | flatpak:org.mozilla.thunderbird | sim |
| `org.qgis.qgis.desktop` | deb:qgis | sim |
| `org.sigrok.PulseView.desktop` | deb:pulseview | sim |
| `sqlitebrowser.desktop` | deb:sqlitebrowser | sim |
| `texstudio.desktop` | deb:texstudio | sim |
| `virt-manager.desktop` | deb:virt-manager | sim |
| `vlc.desktop` | deb:vlc | sim |
