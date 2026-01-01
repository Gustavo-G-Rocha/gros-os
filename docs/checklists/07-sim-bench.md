# 07 — `gros sim` e `gros bench`

**Onde:** numa VM com o GROS instalado pelo [roteiro 01](01-instalar-iso-em-vm.md). No PC de verdade, só depois do
Portão de Instalação Real, dentro dos roteiros [05](05-pc-a-real.md) e [06](06-note-b.md).
**Tempo:** uns 40 minutos. Antes dos passos 7 e 8, feche navegador e programas pesados: o bench mede a máquina inteira.

O ROS e o simulador 2D já vêm nas duas edições. Se o `gros doctor` disser que o ROS não está instalado, a ISO veio
errada: me avise.

**Aviso esperado em VM:** aparece "DWB no lugar do MPPI". Nenhuma VM deste laboratório enxerga o AVX do processador, e o
MPPI precisa dele. Não é defeito. No PC A de verdade o aviso não deve aparecer.

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| 1 | `gros sim tb3 --meta 0.5 1.8` e depois `echo $?` | Termina com **CHEGOU à meta (0.5, 1.8)**, e o `echo` responde `0` | Mande a pasta de registros que o comando mostra | [ ] |
| 2 | `gros sim tb3 --level 1 --meta 0.5 1.8` (simulador 2D) | Idem | Idem | [ ] |
| 3 | `gros hw gpu` e depois `gros sim tb3 --level 2 --meta 0.5 1.8` (Gazebo sem janela) | Idem. Com placa de vídeo em uso, no começo aparece `render ogre2 (gros hw gpu)` | Idem. Em VM é lento: dê até 10 minutos | [ ] |
| 4 | Num **Konsole comum** (não o "GROS ROS"): `gros sim tb3 --level 2 --gui` | O RViz abre com mapa, robô e laser. **Ctrl+C** no terminal fecha tudo em até uns 20 s; um segundo Ctrl+C apressa | Idem | [ ] |
| 5 | Num Konsole comum: `gros sim tb3 --level 3` | A janela do Gazebo, com o TurtleBot no mundo hexagonal | Idem | [ ] |
| 6 | `gros sim tb3 --meta 5 5 --tempo 180` e depois `echo $?`. A meta fica fora das paredes, de propósito | **NÃO chegou à meta**, e o `echo` responde `1` | Disse que chegou: **é falha** | [ ] |
| 7 | `gros bench --perfil lite --saida lite.json` | Uns 4 minutos. No fim, "metas N/N" com 4 ou mais, e "JSON em lite.json" | Idem | [ ] |
| 8 | `gros bench --perfil padrao --saida padrao.json` | Idem, com `padrao.json` | Idem | [ ] |
| 9 | `gros bench --comparar padrao.json --atual lite.json` | Uma tabela com as diferenças e o aviso "não são do mesmo cenário (perfil padrao → lite)", esperado aqui | Captura. Me mande os dois arquivos: eles vão para `docs/bench/` | [ ] |
| 10 | Escolha **Modesta** nas Boas-vindas e rode `gros sim tb3 --tempo 240`. Repita com **Normal**. Leu a primeira linha, pode dar Ctrl+C | A primeira linha diz `perfil lite da máquina`; com Normal, `perfil padrao da máquina` | Captura da primeira linha | [ ] |
| 11 | `gros hw gpu --motor software`, depois `gros sim tb3 --level 2 --tempo 240` (Ctrl+C depois de ler a primeira linha). Para voltar: `gros hw gpu` | A primeira linha diz `render software (gros hw gpu)` | Captura da primeira linha | [ ] |
| 12 | `gros sim tb3` num Konsole; quando disser "rodando", **feche a janela** do Konsole. Espere 30 s e, em outro, rode `pgrep -af "ros2 launch"` | Nada na lista: fechar o terminal desliga a simulação | Mande o que apareceu na lista | [ ] |

Sobre o passo 10: `--perfil lite` na linha de comando sempre vence a escolha das Boas-vindas, e o `gros bench` usa
`lite` nos dois casos, para os números se compararem.

O arquivo do bench anota quanto o PC já estava ocupado (`carga_antes`), então dá para saber se a medida valeu.
