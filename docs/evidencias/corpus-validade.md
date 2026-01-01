# Corpus de arquivos — validade de cada arquivo

Gerado por `tests/validar-corpus.py` em `forja`. Cada arquivo é aberto por uma ferramenta de verdade do Ubuntu 26.04 (decodificar áudio/vídeo, converter documento, conferir assinatura...).

**164 válidos, 0 inválidos ou ausentes, 0 não conferidos** de 164.

| Arquivo | Bytes | Estado | Como foi conferido |
|---|---|---|---|
| `documentos/exemplo.pdf` | 727 | válido | qpdf: checking /tmp/corpus/documentos/exemplo.pdf; pdfinfo: Title:           GROS corpus |
| `documentos/exemplo.ai` | 723 | válido | qpdf: checking /tmp/corpus/documentos/exemplo.ai; pdfinfo: Title:           GROS corpus |
| `documentos/exemplo.odt` | 806 | válido | zipfile: 3 membros íntegros; soffice → PDF de 12229 bytes |
| `documentos/exemplo.ods` | 868 | válido | zipfile: 3 membros íntegros; soffice → PDF de 12106 bytes |
| `documentos/exemplo.odp` | 1301 | válido | zipfile: 4 membros íntegros; soffice → PDF de 12670 bytes |
| `documentos/exemplo.odg` | 1238 | válido | zipfile: 4 membros íntegros; soffice → PDF de 6944 bytes |
| `documentos/exemplo.docx` | 911 | válido | zipfile: 3 membros íntegros; soffice → PDF de 12334 bytes |
| `documentos/exemplo.xlsx` | 1500 | válido | zipfile: 5 membros íntegros; soffice → PDF de 9858 bytes |
| `documentos/exemplo.pptx` | 4287 | válido | zipfile: 11 membros íntegros; soffice → PDF de 12479 bytes |
| `documentos/exemplo.rtf` | 105 | válido | soffice → PDF de 11622 bytes |
| `documentos/tabela.csv` | 50 | válido | utf-8: UTF-8 válido; soffice → PDF de 14443 bytes |
| `documentos/tabela.tsv` | 41 | válido | utf-8: UTF-8 válido |
| `documentos/livro.epub` | 1546 | válido | zipfile: 5 membros íntegros |
| `documentos/diagrama.drawio` | 309 | válido | xml: XML válido, raiz <mxfile> |
| `documentos/livro.fb2` | 545 | válido | xml: XML válido, raiz <FictionBook> |
| `documentos/pagina.djvu` | 34 | válido | djvused: 1; ddjvu: código 0 |
| `documentos/pagina.xps` | 1357 | válido | zipfile: 5 membros íntegros; xpstopdf: código 0 |
| `documentos/quadrinho.cbz` | 400 | válido | zipfile: 2 membros íntegros |
| `documentos/leia-me.md` | 113 | válido | utf-8: UTF-8 válido |
| `documentos/artigo.tex` | 109 | válido | utf-8: UTF-8 válido |
| `documentos/referencias.bib` | 99 | válido | utf-8: UTF-8 válido |
| `documentos/notas.txt` | 63 | válido | utf-8: UTF-8 válido |
| `documentos/registro.log` | 93 | válido | utf-8: UTF-8 válido |
| `documentos/dados.json` | 61 | válido | json: JSON válido |
| `documentos/dados.xml` | 75 | válido | xml: XML válido, raiz <gros> |
| `documentos/config.yaml` | 41 | válido | yaml: YAML válido |
| `documentos/config.toml` | 42 | válido | tomllib: TOML válido |
| `documentos/config.ini` | 22 | válido | utf-8: UTF-8 válido |
| `documentos/mensagem.eml` | 262 | válido | email: assunto: GROS - corpus de teste |
| `documentos/caixa.mbox` | 241 | válido | mailbox: 2 mensagens |
| `documentos/evento.ics` | 224 | válido | ics: VCALENDAR com VEVENT |
| `documentos/contato.vcf` | 80 | válido | vcard: VCARD |
| `documentos/fonte.ttf` | 784 | válido | fontTools: GROS Corpus Regular: 11 tabelas, 2 glifos; fc-scan: GROS Corpus |
| `documentos/fonte.woff` | 648 | válido | fontTools: GROS Corpus Regular: 11 tabelas, 2 glifos; fc-scan: GROS Corpus |
| `documentos/certificado.crt` | 753 | válido | openssl: subject=O=GROS, CN=GROS corpus de teste (sem valor); openssl: /tmp/corpus/documentos/certificado.crt: OK |
| `documentos/chave-publica.pem` | 272 | válido | openssl: código 0 |
| `documentos/chave-publica.gpg` | 386 | válido | gpg: importada; autoassinatura confere (sig:!) |
| `imagem/foto.jpg` | 177 | válido | magick: /tmp/corpus/imagem/foto.jpg JPEG 16x16 16x16+0+0 8-bit Grayscale Gray 256c 177B 0.000u 0:00.040 |
| `imagem/figura.png` | 102 | válido | magick: /tmp/corpus/imagem/figura.png PNG 16x16 16x16+0+0 8-bit sRGB 102B 0.010u 0:00.000 |
| `imagem/animacao.gif` | 88 | válido | magick: /tmp/corpus/imagem/animacao.gif GIF 8x8 8x8+0+0 8-bit sRGB 4c 88B 0.000u 0:00.000 |
| `imagem/bitmap.bmp` | 246 | válido | magick: /tmp/corpus/imagem/bitmap.bmp BMP3 8x8 8x8+0+0 8-bit sRGB 246B 0.000u 0:00.000 |
| `imagem/digitalizacao.tiff` | 372 | válido | magick: /tmp/corpus/imagem/digitalizacao.tiff TIFF 8x8 8x8+0+0 8-bit sRGB 372B 0.010u 0:00.020 |
| `imagem/figura.webp` | 32 | válido | magick: /tmp/corpus/imagem/figura.webp WEBP 4x4 4x4+0+0 8-bit sRGB 32B 0.000u 0:00.000; dwebp: Decoded /tmp/corpus/imagem/figura.webp. Dimensions: 4 x 4 . Format: lossless. Now saving... |
| `imagem/foto.avif` | 539 | válido | magick: /tmp/corpus/imagem/foto.avif AVIF 64x64 64x64+0+0 8-bit sRGB 539B 0.000u 0:00.042 |
| `imagem/foto.heic` | 813 | válido | magick: /tmp/corpus/imagem/foto.heic HEIC 64x64 64x64+0+0 8-bit sRGB 813B 0.000u 0:00.000 |
| `imagem/foto.jxl` | 703 | válido | djxl: JPEG XL decoder v0.11.1 [SSE4,SSE2] |
| `imagem/icone.ico` | 124 | válido | magick: /tmp/corpus/imagem/icone.ico PNG 16x16 16x16+0+0 8-bit sRGB 124B 0.000u 0:00.000 |
| `imagem/textura.tga` | 236 | válido | magick: /tmp/corpus/imagem/textura.tga TGA 8x8 8x8+0+0 8-bit sRGB 236B 0.000u 0:00.000 |
| `imagem/desenho.svg` | 182 | válido | rsvg-convert: código 0; xml: XML válido, raiz <svg> |
| `imagem/camadas.psd` | 232 | válido | magick: /tmp/corpus/imagem/camadas.psd PSD 8x8 8x8+0+0 8-bit sRGB 232B 0.000u 0:00.000 |
| `imagem/camadas.ora` | 959 | válido | zipfile: 5 membros íntegros |
| `imagem/vetor.eps` | 209 | válido | magick: /tmp/corpus/imagem/vetor.eps EPS 72x72 72x72+0+0 16-bit sRGB 352B 0.000u 0:00.000 |
| `imagem/vetor.wmf` | 80 | válido | soffice → PDF de 6900 bytes |
| `imagem/vetor.emf` | 152 | válido | soffice → PDF de 6896 bytes |
| `imagem/camera.dng` | 3432 | válido | raw-identify: /tmp/corpus/imagem/camera.dng is a GROS corpus image. |
| `imagem/hdr.exr` | 569 | válido | magick: /tmp/corpus/imagem/hdr.exr EXR 4x4 4x4+0+0 16-bit sRGB 569B 0.000u 0:00.004 |
| `imagem/hdr.hdr` | 136 | válido | magick: /tmp/corpus/imagem/hdr.hdr HDR 4x4 4x4+0+0 16-bit RGB 136B 0.000u 0:00.000 |
| `imagem/textura.dds` | 192 | válido | magick: /tmp/corpus/imagem/textura.dds DDS 4x4 4x4+0+0 8-bit sRGB 192B 0.000u 0:00.000 |
| `audio/tom.wav` | 1644 | válido | ffmpeg: código 0 |
| `audio/tom.aiff` | 1654 | válido | ffmpeg: código 0 |
| `audio/silencio.mp3` | 5004 | válido | ffmpeg: código 0 |
| `audio/silencio.flac` | 53 | válido | ffmpeg: código 0; flac: flac 1.5.0 |
| `audio/silencio.opus` | 169 | válido | ffmpeg: código 0; opusinfo: Processing file "/tmp/corpus/audio/silencio.opus"... |
| `audio/silencio.ogg` | 2663 | válido | ffmpeg: código 0 |
| `audio/silencio.m4a` | 782 | válido | ffmpeg: código 0 |
| `audio/silencio.wma` | 3644 | válido | ffmpeg: código 0 |
| `audio/melodia.mid` | 68 | válido | smf: SMF formato 0, 1 trilha(s), 96 tiques |
| `video/quadros.avi` | 1236 | válido | ffmpeg: código 0 |
| `video/quadros.mkv` | 1067 | válido | ffmpeg: código 0; mkvinfo: + EBML head |
| `video/cor.mp4` | 2000 | válido | ffmpeg: código 0 |
| `video/cor.webm` | 1635 | válido | ffmpeg: código 0 |
| `video/cor.mov` | 1952 | válido | ffmpeg: código 0 |
| `video/cor.ogv` | 4040 | válido | ffmpeg: código 0 |
| `video/cor.mpg` | 2048 | válido | ffmpeg: código 0 |
| `video/cor.wmv` | 3825 | válido | ffmpeg: código 0 |
| `video/legenda.srt` | 58 | válido | ffmpeg: 1 |
| `video/legenda.vtt` | 57 | válido | ffmpeg: 1 |
| `video/legenda.ass` | 547 | válido | ffmpeg: 1 |
| `video/lista.m3u` | 48 | válido | utf-8: UTF-8 válido |
| `compactados/pacote.zip` | 174 | válido | unzip: No errors detected in compressed data of /tmp/corpus/compactados/pacote.zip. |
| `compactados/pacote.tar` | 10240 | válido | tar: leia-me.txt |
| `compactados/pacote.tar.gz` | 171 | válido | gzip: código 0 |
| `compactados/notas.gz` | 72 | válido | gzip: código 0 |
| `compactados/notas.bz2` | 99 | válido | bzip2: código 0 |
| `compactados/notas.xz` | 116 | válido | xz: código 0 |
| `compactados/notas.zst` | 70 | válido | zstd: código 0 |
| `compactados/notas.lz4` | 76 | válido | lz4: Decompressed : 0 MiB   |
| `compactados/pacote.7z` | 151 | válido | 7z: 7-Zip 26.00 (x64) : Copyright (c) 1999-2026 Igor Pavlov : 2026-02-12 |
| `compactados/pacote.cab` | 141 | válido | cabextract: Testing cabinet: /tmp/corpus/compactados/pacote.cab |
| `compactados/disco.iso` | 45056 | válido | xorriso: '/LEIAME.TXT'; 7z: 7-Zip 26.00 (x64) : Copyright (c) 1999-2026 Igor Pavlov : 2026-02-12 |
| `compactados/disquete.img` | 32768 | válido | fsck.fat: fsck.fat 4.2 (2021-01-31); mdir: Volume in drive : is GROS CORPUS |
| `compactados/exemplo.deb` | 746 | válido | dpkg-deb: dpkg-deb lê o controle e 6 entradas |
| `compactados/programa.exe` | 1024 | válido | objdump: /tmp/corpus/compactados/programa.exe:     file format pei-x86-64; file: /tmp/corpus/compactados/programa.exe: PE32+ executable for MS Windows 6.00 (console), x86-64 |
| `compactados/programa.jar` | 409 | válido | java: código 0 |
| `compactados/disco.qcow2` | 1792 | válido | qemu-img: No errors were found on the image. |
| `compactados/disco.vdi` | 1024 | válido | qemu-img: No errors were found on the image. |
| `compactados/disco.vmdk` | 6144 | válido | qemu-img: No errors were found on the image. |
| `compactados/disco.vhd` | 2560 | válido | qemu-img: image: /tmp/corpus/compactados/disco.vhd |
| `compactados/maquina.ova` | 10240 | válido | tar+qemu-img: tar com ['maquina.ovf', 'disco.vmdk']; disco confere no qemu-img |
| `compactados/arquivo.torrent` | 192 | válido | bencode: bencode ok, peça confere (61 bytes) |
| `cad/desenho.dxf` | 140 | válido | soffice → PDF de 6904 bytes |
| `cad/peca.step` | 1406 | válido | utf-8: UTF-8 válido |
| `cad/ponto.igs` | 648 | válido | utf-8: UTF-8 válido |
| `cad/peca.stl` | 284 | válido | assimp: Launching asset import ...           OK |
| `cad/peca.obj` | 116 | válido | assimp: Launching asset import ...           OK |
| `cad/peca.3mf` | 986 | válido | assimp: Launching asset import ...           OK |
| `cad/peca.ply` | 257 | válido | assimp: Launching asset import ...           OK |
| `cad/peca.off` | 93 | válido | assimp: Launching asset import ...           OK |
| `cad/peca.gltf` | 691 | válido | assimp: Launching asset import ...           OK; json: JSON válido |
| `cad/peca.glb` | 428 | válido | assimp: Launching asset import ...           OK |
| `cad/peca.dae` | 898 | válido | assimp: Launching asset import ...           OK |
| `cad/peca.scad` | 105 | válido | utf-8: UTF-8 válido |
| `cad/peca.gcode` | 92 | válido | utf-8: UTF-8 válido |
| `cad/predio.ifc` | 510 | válido | utf-8: UTF-8 válido |
| `cad/projeto.FCStd` | 279 | válido | zipfile: 1 membros íntegros |
| `eletronica/placa.kicad_sch` | 202 | válido | kicad-cli: código 0 |
| `eletronica/placa.kicad_pcb` | 413 | válido | kicad-cli: [33;1mThis command has deprecated behavior as of KiCad 9.0, the default behavior of this command will change  |
| `eletronica/placa.kicad_pro` | 104 | válido | json: JSON válido |
| `eletronica/cobre.gbr` | 172 | válido | gerbv: ** (process:255033): CRITICAL **: 17:31:00.911: Unknown RS-274X extension found %TF% at line 1 in file "/tmp/c |
| `eletronica/furos.drl` | 73 | válido | gerbv: código 0 |
| `eletronica/circuito.cir` | 75 | válido | ngspice: Note: No compatibility mode selected! |
| `eletronica/ondas.vcd` | 169 | válido | vcd2fst: código 0 |
| `eletronica/contador.v` | 94 | válido | iverilog: código 0 |
| `eletronica/contador.vhdl` | 189 | válido | ghdl: código 0 |
| `eletronica/captura.sr` | 428 | válido | sigrok-cli: Samplerate: 1000000 |
| `eletronica/firmware.hex` | 56 | válido | objcopy: código 0 |
| `eletronica/blink.ino` | 129 | válido | utf-8: UTF-8 válido |
| `eletronica/projeto.fzz` | 229 | válido | zipfile: 1 membros íntegros |
| `gis/pontos.geojson` | 225 | válido | ogrinfo: INFO: Open of `/tmp/corpus/gis/pontos.geojson' |
| `gis/pontos.kml` | 236 | válido | ogrinfo: INFO: Open of `/tmp/corpus/gis/pontos.kml' |
| `gis/pontos.kmz` | 279 | válido | ogrinfo: INFO: Open of `/tmp/corpus/gis/pontos.kmz' |
| `gis/trilha.gpx` | 238 | válido | ogrinfo: INFO: Open of `/tmp/corpus/gis/trilha.gpx' |
| `gis/pontos.gml` | 407 | válido | ogrinfo: INFO: Open of `/tmp/corpus/gis/pontos.gml' |
| `gis/pontos.shp` | 156 | válido | ogrinfo: INFO: Open of `/tmp/corpus/gis/pontos.shp' |
| `gis/pontos.shx` | 116 | válido | ogrinfo: INFO: Open of `/tmp/corpus/gis/pontos.shx' |
| `gis/pontos.dbf` | 108 | válido | ogrinfo: INFO: Open of `/tmp/corpus/gis/pontos.dbf' |
| `gis/pontos.prj` | 132 | válido | gdalsrsinfo: PROJ.4 : +proj=longlat +datum=WGS84 +no_defs |
| `gis/pontos.gpkg` | 36864 | válido | ogrinfo: INFO: Open of `/tmp/corpus/gis/pontos.gpkg' |
| `gis/geotiff.tif` | 512 | válido | magick: /tmp/corpus/gis/geotiff.tif TIFF 8x8 8x8+0+0 8-bit sRGB 512B 0.010u 0:00.034; gdalinfo: Driver: GTiff/GeoTIFF |
| `gis/nuvem.las` | 287 | válido | las: LAS 1.2, formato 0, 3 pontos |
| `dados/banco.sqlite` | 8192 | válido | sqlite3: ok |
| `dados/despejo.sql` | 105 | válido | sqlite3: código 0 |
| `dados/medidas.nc` | 484 | válido | ncdump: netcdf medidas {; gdalinfo: Driver: netCDF/Network Common Data Format |
| `dados/matriz.mat` | 208 | válido | scipy: x = [[1.0, 2.0, 3.0]] |
| `dados/medidas.h5` | 2072 | válido | h5py: conjuntos: ['temperatura']; h5dump: HDF5 "/tmp/corpus/dados/medidas.h5" { |
| `dados/caderno.ipynb` | 461 | válido | nbformat: nbformat 4.5 validado |
| `dados/analise.R` | 31 | válido | utf-8: UTF-8 válido |
| `dados/linhas.ndjson` | 38 | válido | ndjson: 2 linhas JSON |
| `ros/gravacao.db3` | 24576 | válido | sqlite3: 2 |
| `ros/gravacao.mcap` | 449 | válido | mcap: mágica no começo e no fim |
| `ros/gravacao.bag` | 4109 | válido | rosbag 2.0: registro de cabeçalho do bag 2.0 com 4096 bytes |
| `ros/robo.urdf` | 857 | válido | xml: XML válido, raiz <robot> |
| `ros/robo.urdf.xacro` | 527 | válido | xml: XML válido, raiz <robot> |
| `ros/mundo.sdf` | 749 | válido | xml: XML válido, raiz <sdf> |
| `ros/arena.world` | 748 | válido | xml: XML válido, raiz <sdf> |
| `ros/visao.rviz` | 427 | válido | yaml: YAML válido |
| `ros/teste.launch.py` | 255 | válido | python: Python compila |
| `ros/teste.launch.xml` | 65 | válido | xml: XML válido, raiz <launch> |
| `ros/teste.launch.yaml` | 62 | válido | yaml: YAML válido |
| `ros/parametros.yaml` | 70 | válido | yaml: YAML válido |
| `ros/mapa.pgm` | 442 | válido | pgm: P5 20x20; magick: /tmp/corpus/ros/mapa.pgm PGM 20x20 20x20+0+0 8-bit Grayscale Gray 442B 0.000u 0:00.004 |
| `ros/mapa.yaml` | 123 | válido | yaml: YAML válido |
| `ros/nuvem.pcd` | 187 | válido | pcd: PCD 0.7, 4 pontos |
| `ros/arvore.xml` | 136 | válido | xml: XML válido, raiz <root> |
