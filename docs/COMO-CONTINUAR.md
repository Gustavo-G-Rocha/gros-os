# Como continuar — do zip até a ISO completa

Este roteiro é para **você** (os passos marcados 👤) e para **o Claude que vai rodar no seu PC**
(os passos marcados 🤖). O que já foi feito e o que foi testado está em [`STATUS.md`](../STATUS.md).

## Por que ainda não existe "a ISO com tudo"

A primeira leva foi construída numa máquina da nuvem que **não alcança** os repositórios do ROS,
da Anthropic (Claude Code), da Mozilla (Firefox) nem o Flathub, e não tem KVM. Então:

- a ISO montada lá é a **Lite sem fornecedor**: Ubuntu 26.04 + Plasma + tema + CLI `gros` + travas do
  agente + instalador. **Sem ROS, sem Claude, sem Firefox.** Ela serviu para provar que a receita
  monta e dá boot. Tem 2,6 GB e ficou na nuvem (não cabe no zip);
- a ISO de verdade (**Lite com ROS** e **Full com tudo do plano**) sai do **mesmo comando**, rodado
  num lugar com internet normal: a forja no seu PC, ou a CI do GitHub.

Tudo que o plano cita está listado e conferido em `packages/metapacotes.ini`
(332 pacotes do Ubuntu e 41 do ROS conferidos um a um — ver `docs/adr/0004-catalogo-de-software.md`).

---

## Parte 1 — 👤 uma vez só (≈ 30 min)

1. **Extrair o zip** numa pasta qualquer e ler este arquivo e o `STATUS.md`.
   O zip não guarda permissões nem atalhos do Linux. Depois de extrair (no Linux/WSL), rode dentro da pasta:
   `git checkout -- .` — isso devolve os bits de execução e os links. O `.tar.gz` não precisa disso.
2. **Criar o repositório `gros-os` no GitHub** (vazio, pode ser privado) e mandar o conteúdo do zip:
   ```bash
   cd gros-os
   git remote add origin https://github.com/<sua-conta>/gros-os.git
   git push -u origin main
   ```
   O zip já vem com o histórico do git. Só com isso a CI roda os testes e monta os `.deb` sozinha.
3. **Montar a forja no PC A** seguindo [`forja/LEIA-ME.md`](../forja/LEIA-ME.md)
   (WSL2 isolado, sem enxergar o `C:\`).
4. **Instalar o Claude Code dentro da forja**, entrar em `~/gros-os`, rodar `claude` e dizer:

   > continue do STATUS.md e do docs/COMO-CONTINUAR.md, parte 2

5. Colocar uma cópia do `PLANO_MESTRE_GROS.md` (do Project no claude.ai) em `docs/`.

## Parte 2 — 🤖 na forja, nesta ordem

Cada passo tem o comando e o que conta como "passou". Parou em algum? Anote no `STATUS.md` e avise.

### 2.1 Conferir que o zip chegou inteiro
```bash
make teste && make lint && sudo make fumaca
```
Passou = suíte de travas 482/482, pytest verde, lintian sem erro, "FUMAÇA: tudo certo".

### 2.2 Preparar a forja e responder ao spike N (KVM aninhado)
```bash
bash forja/preparar-forja.sh
```
Passou = "FORJA PRONTA". Se `/dev/kvm` não existir: plano B do plano mestre (note B como laboratório).

### 2.3 Conferir o catálogo contra os repositórios de verdade
```bash
sudo tools/checar-pacotes.py --tamanho
```
Passou = nenhum "FALTA". Aqui a forja alcança o que a nuvem não alcançava; falta conferir:
`ros-dev-tools`, os 15 IDs de Flatpak, e os repositórios da Anthropic e da Mozilla.

### 2.4 ISO Lite com ROS
```bash
make deb                       # agora SEM GROS_SEM_FORNECEDOR: ROS vira dependência de verdade
sudo iso/construir.sh lite     # ~20-40 min; continua de onde parou se for interrompido
```
Passou = `/srv/gros-lab/iso/lite/gros-lite-<versão>-amd64.iso` existe. Detalhes em [`iso/LEIA-ME.md`](../iso/LEIA-ME.md).

### 2.5 Boot da ISO em VM, BIOS e UEFI
```bash
lab/testar-iso.sh /srv/gros-lab/iso/lite/gros-lite-*-amd64.iso uefi
lab/testar-iso.sh /srv/gros-lab/iso/lite/gros-lite-*-amd64.iso bios --cpu IvyBridge --ram 8192   # imita o note B
```
Passou = as capturas mostram a área de trabalho do Plasma com o tema escuro do GROS. Com KVM leva ~1 min.
**Isto ainda não foi comprovado**: na nuvem (sem KVM) o boot chegou à sessão gráfica, mas a área de trabalho
não apareceu a tempo. É o primeiro teste a refazer.

### 2.6 O que ainda precisa ser CONSTRUÍDO (não é só rodar)

| # | O quê | Fase do plano | Portão |
|---|---|---|---|
| a | Instalar pela ISO em VM (Calamares, btrfs + subvolumes) e conferir `gros-primeiro-boot` + snapper | 6 | VM instalada reinicia no disco; `gros snapshot list` mostra o primeiro snapshot |
| b | `grub-btrfs` (não existe no archive do 26.04): empacotar e testar rollback pelo GRUB | 1/6 | boot num snapshot pelo menu do GRUB |
| c | Repositórios apt da Anthropic e da Mozilla com chave conferida → `claude-code`, `firefox` | 4a/5 | `apt policy claude-code firefox` com candidato |
| d | Rodar a suíte de travas **através do Claude Code** (spikes B, I, J) e decidir o `sudo` (achado 2 do STATUS) | 4b | piso negado mesmo em `bypassPermissions` |
| e | `gros sim`, `gros bench`, `gros mode ros`, perfis `lite` medidos | 3 | metas da seção 7.7 do plano com números |
| f | `ldlidar_stl_ros2` e `micro_ros_agent` compilados (sem release para Lyrical) | 5 | `.deb` no repositório do GROS |
| g | `gros-mcp` (servidor MCP) e skills `/gros-*` | 4c | 10 tarefas-roteiro |
| h | Repositório APT assinado do GROS (hoje os `.deb` entram na ISO por um repositório local temporário) | 1 | `apt update` numa VM limpa enxerga `gros-*` |
| i | Identidade: SDDM, Plymouth (hoje aparece a marca Ubuntu no boot), GRUB, logo e wallpaper | 2 | galeria aprovada por você |
| j | Programas sem `.deb` nem Flatpak: Arduino IDE 2, RStudio, Quarto, ProjectLibre, DuckDB, Typst, Digital, QCAD | 5 | corpus de arquivos 100% |
| k | Assistente de primeiro boot (nível de autonomia, login do Claude, ROS_DOMAIN_ID) | 6 | checklist de instalação |

### 2.7 ISO Full
Depois de 2.4–2.6(a–c):
```bash
sudo iso/construir.sh full     # ~5.100 pacotes; reserve 60 GB livres e 1-2 h
```
Medido em 16/11/2026: só a parte do Ubuntu da Full são **5,6 GB de download** (≈ 5.100 pacotes novos sobre a
base), sem contar ROS e Flatpaks. O conjunto inteiro se resolve sem conflito de dependência.

### 2.8 Portão de Instalação Real
Só depois dos 10 critérios da seção 9.7 do plano o Gustavo grava pendrive. **Nada vai para hardware
real antes disso**, e quem grava o pendrive é ele, nunca o Claude.

---

## Referência rápida

| Quero… | Comando |
|---|---|
| rodar todos os testes | `make teste` |
| montar os `.deb` | `make deb` (ou `GROS_SEM_FORNECEDOR=1 make deb` sem internet completa) |
| instalar os `.deb` num Ubuntu 26.04 limpo e conferir | `sudo make fumaca` |
| conferir se todo pacote citado existe | `sudo make checar` |
| montar a ISO | `sudo iso/construir.sh lite` ou `full` |
| refazer só o fim da ISO | `sudo iso/construir.sh lite --refazer imagem` |
| dar boot na ISO em VM | `lab/testar-iso.sh <iso> uefi` |
| mudar uma cor do tema | editar `distro.conf` → `make tema` |
| acrescentar um programa | editar `packages/metapacotes.ini` → `sudo make checar` → `make deb` |
| ver o que o portão faria com um comando | `python3 agent/classificar.py Bash "<comando>"` |
