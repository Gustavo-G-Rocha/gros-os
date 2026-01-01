# mime/fixos — arquivos do corpus feitos com codificadores de verdade

Gerados por `python3 mime/corpus.py fixos` num Ubuntu 26.04 (forja ou máquina da CI). Não edite à mão: refaça com o comando.
O teste confere o sha256 de cada um e os limites (< 50 KB cada, < 2 MB no total).
O que passa de 50 KB fica comprimido (nome.xz) e volta ao normal ao gerar o corpus; o sha256 é o do arquivo guardado.

Ferramentas usadas:

- `ffmpeg`: ffmpeg version 8.0.1-3ubuntu2 Copyright (c) 2000-2025 the FFmpeg developers
- `magick`: Version: ImageMagick 7.1.2-18 Q16 x86_64 23822 https://imagemagick.org
- `heif-enc`: 1.21.2
- `cjxl`: cjxl v0.11.1 [AVX2,SSE4,SSE2]
- `qemu-img`: qemu-img version 10.2.1 (Debian 1:10.2.1+ds-1ubuntu3.4)
- `soffice`: LibreOffice 26.2.7.3 620(Build:3)
- `assimp`: ------------------------------------------------------ 
- `gdal_translate`: GDAL 3.12.2 "Chicoutimi", released 2026/02/03
- `Rscript`: Rscript (R) version 4.5.2 (2025-10-31)
- `pspp`: pspp (GNU PSPP) 2.0.1
- `ghdl`: GHDL 5.0.1 (Ubuntu 5.0.1+dfsg-1ubuntu1) [Dunoon edition]
- `ebook-convert`: ebook-convert (calibre 9.2.1)
- `blender`: Blender 5.0.1
- `h5py`: Summary of the h5py configuration 1.14.6

| Arquivo | Bytes | sha256 |
|---|---|---|
| `audio/silencio.aac` | 33 | `e2e53d965e090d3fae9c78a5509e10c3065f03c8eea64f4f1a71c7af0c420c46` |
| `audio/silencio.m4a` | 782 | `6e65fd5f411b2799cc14914c9dab0112207dbc592fb15f57da29ae38fc49342a` |
| `audio/silencio.ogg` | 2663 | `5adf0d5a1ae5def19ced24e9cc1fbe10927c6a92410b14dceb5c9778696279d1` |
| `audio/silencio.wma` | 3644 | `43a32e7abb675b06ded559a9c2b66b361e042d32a48d573ff4fa2d41f0375d8d` |
| `cad/cena.usdc` | 965 | `6db83510c1938fe7c9d95334b8d6f5a54686f1aac209d5c22da289063e315178` |
| `cad/desenho.dwg` | 22027 | `4b8d9b1396a6d0decaa328dfc7cf17a09f2afa716ff8f40e9ca62ad1f1504ffa` |
| `cad/peca.blend` | 47336 | `590590229db6ae629850c486b52e4b7dd0eb368952406ffc1de271e296be3c5c` |
| `cad/peca.fbx` | 16016 | `e00aaca153ff2770bbb94aff25ba56ea71236f8ebb98ed851c5115864028a6f5` |
| `compactados/disco.qcow2` | 1792 | `b998df1302d22aac1fe999bf678086de486712c7129ee73157ee9bc880b0ced2` |
| `compactados/disco.vdi` | 1024 | `e6771dcf8d5dce7adfd53e99f0dc461178c303df0d2f8c327e9fda3fb7af1dcb` |
| `compactados/disco.vhd` | 2560 | `fe0bc950e05cada5b805debeccd1724f99915beddb06abb2e74ad100a67be58b` |
| `compactados/exemplo.rpm` | 6575 | `7d11529892a166841a6003b6966b091eb049ae277f37ea56acad7d5e5bcfadc9` |
| `compactados/instalador.msi` | 9728 | `2c50950d2dd036b56508708f48928e195698c02e03046bd896587398318a6db8` |
| `compactados/programa.apk` | 628 | `beb9f8abe44300279f5236c27de47b69362243b35117f80d6f5dad854efd9d68` |
| `dados/medidas.h5` | 2072 | `45fbcdb769bc7ad8cde5e6295f6da36ca3741d90ff50fcd54b8ccf6a388a212d` |
| `dados/projeto.opj` | 27818 | `f612b87d53d5cfe92274998de57b245a7e0a69036d9ead1cdf94c39a04286e33` |
| `dados/tabela.RData` | 167 | `8179b938c2e6378b017ea569d705e9cd2f418e33895a0a445ea23d747b121ef6` |
| `dados/tabela.dta` | 1883 | `4dd286dff79e2c437ce88105220d5e422bdf3012f2503a889f26b11b1ffc46a7` |
| `dados/tabela.feather` | 706 | `24941005eb6b6aa42022fb08da702fbabda9dd83074d1e345f0930252b4ac351` |
| `dados/tabela.orc` | 460 | `b336c25ae07bad5890d924d01ecd972c5c868314974c557a8be418061bb80f77` |
| `dados/tabela.parquet` | 796 | `1772b97b886589edd61cda48b45677fdabd8427dad0cab947d199217d9696ea7` |
| `dados/tabela.por` | 656 | `14b187216ff2aad6b6c5b581df450d1a9ba9230e0a59c7cb6f7e00de8118e8ac` |
| `dados/tabela.rds` | 148 | `9b3f58bed01e11f763034b5e879f35a68207943f488969db486d0fa87fc59df0` |
| `dados/tabela.sas7bdat` | 16384 | `72dda3290823e8c98c3211da358eec3ced8ca6f55d095c337ef86688e4a23538` |
| `dados/tabela.sav` | 503 | `eadbe49316e6e097b600e068dbc2f9ad19076bc1141af20bde1e38ffe8ca4431` |
| `dados/tabela.xpt` | 1120 | `e020b07a9f140d818d63763bfc5ad0a5fd72f87ea98cc0e38703de23cada2c26` |
| `documentos/ajuda.chm` | 10649 | `7b95d424fdb2d596418695f954f7ccd76b336eed497d1449c5515b7519e36e8a` |
| `documentos/caixa.pst` | 28644 | `f6a492355b65070e0a63a9091eddc655be47b70ba8640e80f08b83c2f348e1c5` |
| `documentos/certificado.p12` | 819 | `0f3778981f7422c75cb4aa3ad801876dfacd969708c637d33e5826659bbec74b` |
| `documentos/desenho.vsd` | 11264 | `0be3bdd8b576ff28c280ac744a9538cee96cbc4b984cc796e8e12a155c9c6b77` |
| `documentos/exemplo.doc` | 9216 | `29661b8080f1b8e29b22da54a1a0191f8a13c43339810f37a9920732ac6988d8` |
| `documentos/exemplo.ppt` | 5688 | `1ed4a34f9c75578f0c0be746aac0da3bae17573e9a7071f4470e8062b5e5b04b` |
| `documentos/exemplo.xls` | 5632 | `8c09c91e6775f49dff1a7d5e7c535a8b250bfa544f8307893ecd11913cc45779` |
| `documentos/folheto.pub` | 10752 | `79f9a8d99ed18faa174fa7200dbe91627015e2b77439a20421119abc128d62f7` |
| `documentos/fonte.otf` | 668 | `87ad1fa8a96094a9e27e8e5dec26a92a278a9c6895e68106f6e83e6681954ef3` |
| `documentos/livro.azw3` | 10810 | `ff3d5ac102b138d9077539339f7217a039b3f75640c2ce589546c7611cdaf953` |
| `documentos/livro.mobi` | 9246 | `fe1cb0e02d8d49a19c8f7ffb701df8b2728c8523227ea1501a0652a76f9b3717` |
| `documentos/projeto.mpp` | 12604 | `12bb10b16507d1ec847348f9329bc21e5d7597a60659d695c8d030d6884d2af2` |
| `eletronica/altium.PcbDoc` | 22944 | `a81df5df2467294ee33d48fdc09a50a05c910fe0ff62473419c8507ed7ab2ee5` |
| `eletronica/altium.SchDoc` | 39424 | `c0c64f8ceb50e3086c72d6e6bcbb98081876bd84857ae85f40021a403d1e7e21` |
| `eletronica/ondas.fst` | 471 | `cd63e4b1cec8b320021d82268217e2f97018007e1b35edb40a78e90c34d1631f` |
| `eletronica/ondas.ghw` | 344 | `b83dc78af310550249931cc05653a21f15dfad4e376b54ff539ca8004bf593db` |
| `gis/nuvem.laz` | 376 | `61b15cc5ccb3896ef71f2b74e83c55dee2791cc276314113c7ccf5e16277ba18` |
| `imagem/cartaz.cdr` | 10755 | `88e62beb7a7ebe812f6ce06238017d07d215de9dbf76323dde93200f2d5dd348` |
| `imagem/foto.avif` | 539 | `b5dd8f01be42d175f3cd9d760225fdf0596aba13ce9a97d5e624ba347f73dddc` |
| `imagem/foto.heic` | 813 | `73439f83903daf1433ab9a61959deddc35816963b87b2489f01695b2d9b29ea5` |
| `imagem/foto.jxl` | 703 | `c3e313ea60e8adde7dfe793b6b9a3ab2c5a7fc92ff2a05c2ec7fb9796f103735` |
| `video/cor.3gp` | 3785 | `392dd51e1949b6b354c8f687ee90ee3e1e45410f17d18a95a959c36e7f33bddc` |
| `video/cor.flv` | 858 | `e2b81e424c3a2d2f2e9f34feefa57746e8271f8a54bc6b40fd8fa6fb96319ad9` |
| `video/cor.m4v` | 2009 | `ec2c813e9058b39fbf3ca276a36557e64062b2c0610c2fff4b72892e2097f00d` |
| `video/cor.mov` | 1952 | `493440e9868ca75b5b96278151f0ed0708ca0cd1e26e1ba0e9e146754d899d5e` |
| `video/cor.mp4` | 2000 | `1f16396304723a84ac559291186b4f249ea208dee9e1f84c4e34a25cb310d1d6` |
| `video/cor.mpg` | 2048 | `d35203a811dec0db440001ded21684c86cb3455e170959cf4bfd26ec8c602890` |
| `video/cor.ogv` | 4040 | `c0e4bedf5b521014bf39d0d285d3c1895656ebfcace7e22438d27dca90fae1aa` |
| `video/cor.ts` | 3948 | `8bb49317a685a2b1127015e277d803debb56d5b04ea4b5e54f785ca8f6089b6e` |
| `video/cor.webm` | 1635 | `8014f6d9831b43b1318348fc3b959a462949db616190da336733293529d49ca2` |
| `video/cor.wmv` | 3825 | `e4a8667a45c4b5f8e9292e1854d6e52fbafc180bbedbab140409d3454a636324` |

Estes vêm de outros projetos livres, porque nenhum programa livre grava o formato:

| Arquivo | Licença | De onde (o sha256 do original está em `mime/corpus.py`) |
|---|---|---|
| `cad/desenho.dwg` | GPL-3.0+ | https://raw.githubusercontent.com/LibreDWG/libredwg/95d9174b0854c1724a8a9511534467756985533a/test/test-data/sample_2000.dwg |
| `dados/projeto.opj` | GPL-2.0+ | https://raw.githubusercontent.com/KDE/labplot/ec07d501f8d968cdc9213300d2d694e5a6ab927b/tests/import_export/Project/data/origin8_test_workbook.opj |
| `documentos/caixa.pst` | Apache-2.0 | https://raw.githubusercontent.com/rjohnsondev/java-libpst/f158a64acf2a0e46ac3bd699bc7a5a8da6c40d26/src/test/resources/dist-list.pst |
| `documentos/desenho.vsd` | MPL-2.0 | https://raw.githubusercontent.com/LibreOffice/core/64bfa76308a00ae825e443f6ff257e3adb1065b6/writerperfect/qa/unit/data/draw/libvisio/pass/fdo57117-1.vsd |
| `documentos/folheto.pub` | MPL-2.0 | https://raw.githubusercontent.com/LibreOffice/core/64bfa76308a00ae825e443f6ff257e3adb1065b6/writerperfect/qa/unit/data/draw/libmspub/pass/fdo59355-1.pub |
| `documentos/projeto.mpp` | LGPL-2.1+ | https://raw.githubusercontent.com/joniles/mpxj/f94c3de33bcbb7cb69bc3c18b7e93d418cc85c53/junit/data/calendar/multi-day-exceptions/multi-day-exceptions-project2010-mpp14.mpp |
| `eletronica/altium.PcbDoc` | GPL-3.0+ | https://raw.githubusercontent.com/KiCad/kicad-source-mirror/22c42482ada0ae835fcdb2b299123b315ffe26ff/qa/data/pcbnew/plugins/altium/issue24847/PCB1.PcbDoc |
| `eletronica/altium.SchDoc` | GPL-3.0+ | https://raw.githubusercontent.com/KiCad/kicad-source-mirror/22c42482ada0ae835fcdb2b299123b315ffe26ff/qa/data/eeschema/plugins/altium/issue26009/EXAMPLE.SchDoc |
| `imagem/cartaz.cdr` | MPL-2.0 | https://raw.githubusercontent.com/LibreOffice/core/64bfa76308a00ae825e443f6ff257e3adb1065b6/writerperfect/qa/unit/data/draw/libcdr/pass/fdo65220-2.cdr |
