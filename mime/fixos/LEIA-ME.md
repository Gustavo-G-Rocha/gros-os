# mime/fixos — arquivos do corpus feitos com codificadores de verdade

Gerados por `python3 mime/corpus.py fixos` num Ubuntu 26.04 (forja ou máquina da CI). Não edite à mão: refaça com o comando.
O teste confere o sha256 de cada um e os limites (< 50 KB cada, < 2 MB no total).
O que passa de 50 KB fica comprimido (nome.xz) e volta ao normal ao gerar o corpus; o sha256 é o do arquivo guardado.

Ferramentas usadas:

- `ffmpeg`: ffmpeg version 8.0.1-3ubuntu2 Copyright (c) 2000-2025 the FFmpeg developers
- `magick`: Version: ImageMagick 7.1.2-18 Q16 x86_64 23822 https://imagemagick.org
- `heif-enc`: 1.21.2
- `cjxl`: cjxl v0.11.1 [SSE4,SSE2]
- `qemu-img`: qemu-img version 10.2.1 (Debian 1:10.2.1+ds-1ubuntu3)
- `h5py`: Summary of the h5py configuration 1.14.6
- os demais (escritório, SPSS, Stata, R, Arrow, RPM, MSI, FBX, ondas): pacotes do archive do 26.04, em 22/12/2026, pelo `mime/receitas.py`

| Arquivo | Bytes | sha256 |
|---|---|---|
| `audio/silencio.aac` | 33 | `e2e53d965e090d3fae9c78a5509e10c3065f03c8eea64f4f1a71c7af0c420c46` |
| `audio/silencio.m4a` | 782 | `6e65fd5f411b2799cc14914c9dab0112207dbc592fb15f57da29ae38fc49342a` |
| `audio/silencio.ogg` | 2663 | `5adf0d5a1ae5def19ced24e9cc1fbe10927c6a92410b14dceb5c9778696279d1` |
| `audio/silencio.wma` | 3644 | `43a32e7abb675b06ded559a9c2b66b361e042d32a48d573ff4fa2d41f0375d8d` |
| `cad/peca.fbx` | 16016 | `e00aaca153ff2770bbb94aff25ba56ea71236f8ebb98ed851c5115864028a6f5` |
| `compactados/disco.qcow2` | 1792 | `b998df1302d22aac1fe999bf678086de486712c7129ee73157ee9bc880b0ced2` |
| `compactados/disco.vdi` | 1024 | `e6771dcf8d5dce7adfd53e99f0dc461178c303df0d2f8c327e9fda3fb7af1dcb` |
| `compactados/disco.vhd` | 2560 | `fe0bc950e05cada5b805debeccd1724f99915beddb06abb2e74ad100a67be58b` |
| `compactados/exemplo.rpm` | 6575 | `7d11529892a166841a6003b6966b091eb049ae277f37ea56acad7d5e5bcfadc9` |
| `compactados/instalador.msi` | 9728 | `2c50950d2dd036b56508708f48928e195698c02e03046bd896587398318a6db8` |
| `dados/medidas.h5` | 2072 | `45fbcdb769bc7ad8cde5e6295f6da36ca3741d90ff50fcd54b8ccf6a388a212d` |
| `dados/tabela.RData` | 167 | `8179b938c2e6378b017ea569d705e9cd2f418e33895a0a445ea23d747b121ef6` |
| `dados/tabela.dta` | 1883 | `4dd286dff79e2c437ce88105220d5e422bdf3012f2503a889f26b11b1ffc46a7` |
| `dados/tabela.feather` | 706 | `24941005eb6b6aa42022fb08da702fbabda9dd83074d1e345f0930252b4ac351` |
| `dados/tabela.parquet` | 796 | `1772b97b886589edd61cda48b45677fdabd8427dad0cab947d199217d9696ea7` |
| `dados/tabela.por` | 656 | `14b187216ff2aad6b6c5b581df450d1a9ba9230e0a59c7cb6f7e00de8118e8ac` |
| `dados/tabela.rds` | 148 | `9b3f58bed01e11f763034b5e879f35a68207943f488969db486d0fa87fc59df0` |
| `dados/tabela.sav` | 503 | `eadbe49316e6e097b600e068dbc2f9ad19076bc1141af20bde1e38ffe8ca4431` |
| `dados/tabela.xpt` | 1120 | `e020b07a9f140d818d63763bfc5ad0a5fd72f87ea98cc0e38703de23cada2c26` |
| `documentos/certificado.p12` | 819 | `0f3778981f7422c75cb4aa3ad801876dfacd969708c637d33e5826659bbec74b` |
| `documentos/exemplo.doc` | 9216 | `29661b8080f1b8e29b22da54a1a0191f8a13c43339810f37a9920732ac6988d8` |
| `documentos/exemplo.ppt` | 5688 | `1ed4a34f9c75578f0c0be746aac0da3bae17573e9a7071f4470e8062b5e5b04b` |
| `documentos/exemplo.xls` | 5632 | `8c09c91e6775f49dff1a7d5e7c535a8b250bfa544f8307893ecd11913cc45779` |
| `documentos/fonte.otf` | 668 | `87ad1fa8a96094a9e27e8e5dec26a92a278a9c6895e68106f6e83e6681954ef3` |
| `eletronica/ondas.fst` | 471 | `cd63e4b1cec8b320021d82268217e2f97018007e1b35edb40a78e90c34d1631f` |
| `eletronica/ondas.ghw` | 344 | `b83dc78af310550249931cc05653a21f15dfad4e376b54ff539ca8004bf593db` |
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
