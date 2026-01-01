# k32-mcp-hardware: gros-mcp de hardware: ler serial, nome fixo por udev, gravar firmware, motor do Gazebo sozinho e tabela única de USB

- Prioridade 2 · uso da forja: leve · prova em VM: não
- Depende de: k13-mcp-base
- Arquivos principais: agent/mcp/gros_mcp/ferramentas/hardware_serial.py e hardware_placas.py (novos); packages/gros-core/raiz/usr/share/gros/hw/usb.tsv (novo); packages/gros-core/raiz/usr/lib/udev/rules.d/62-gros-realsense.rules (novo); tools/gros/cli/hw.py; tools/boas-vindas/boasvindas/ambiente.py; agent/skills/gros-hardware/SKILL.md; tests/test_mcp_hardware.py (novo); docs/adr/0035-mcp-de-hardware.md (novo)
- Lacunas que fecha: cli/8.6-doctor-perifericos, cli/7.5-doctor-motor, mcp/5.5-hw-serial-monitor, mcp/5.5-hw-udev-regra, mcp/5.5-hw-firmware-gravar, mcp/5.5-hw-gpu-teste, ros-desempenho/7.5-motor-automatico, programas/8.1-realsense-udev, programas/8.6-doctor-sugere-perifericos, instalador-e-riscos/10-6-passo8-sugestoes (tabela única)

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k32 -b wp/k32-mcp-hardware noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, docs/gros-mcp.md, os ADRs 0011, 0014 e 0017 e o plano (docs/PLANO_MESTRE_GROS.md) 2, 5.5 (tabela Hardware), 8.1 e 8.6. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k32 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01): use a classe de MCP_GROS e entregue um parágrafo para o STATUS. Regra 6: esquema, teste e classe. ADR: 0035.
PRÉ-REQUISITO: fx-boasvindas-tema junto (mexeu nas sugestões do passo 8). DEPENDE do k13: ctx.confirmar e ctx.tarefa.

CONTEXTO. O portão 4c cita 'meu LiDAR não aparece', e hoje o servidor só lista portas.
1. hw_serial_monitor, só com termios: aceita só porta que hw_serial_listar enxerga, recusa se estiver em uso e diz por quem, não mexe em DTR e RTS (para não reiniciar a placa), não escreve nada e testa as velocidades comuns quando o texto sai ilegível.
2. hw_udev_regra (criar, remover, listar): nome fixo em /etc/udev/rules.d/99-gros-<nome>.rules, escolhendo a porta USB física quando a série for genérica (o CP2102 do LD06 e o do RPLIDAR são iguais, série 0001), validada por `udevadm verify`, desfeita se o link não aparecer e sem nunca gerar RUN.
3. hw_gpu_teste em cima de `gros hw gpu --json --nao-gravar`; avisa se o gpu.env gravado difere do medido.
4. hw_firmware_gravar: detecta .ino, platformio.ini, .bin ou .hex, compila primeiro e grava com clique do dono na primeira vez de cada placa.
5. TABELA ÚNICA /usr/share/gros/hw/usb.tsv (fabricante, produto, nome, pacote gros-*), lida pelo doctor, pelo assistente (ambiente.py tem hoje a lista USB_SERIAL própria) e pelo gros-mcp; inclua Razer, Logitech, Corsair, Wacom, Elgato, Sony, Nintendo, rádio RTL e osciloscópio Hantek. O doctor sugere `gros install ...` só do que não está instalado.
6. MOTOR AUTOMÁTICO. Ninguém roda `gros hw gpu` pelo dono. O doctor completo, dentro de sessão gráfica, mede e grava quando não há gpu.env ou a placa ou o driver mudou (guarde os dois no arquivo); nunca no `--brief`, que roda dentro de um hook com prazo curto.
7. REALSENSE. O pacote ros-lyrical-librealsense2 não traz regra udev: leve a oficial da versão instalada, com uaccess e plugdev no lugar de permissão aberta a todos.
8. SKILL gros-hardware: diz que LD06, LD19 e micro-ROS não têm pacote (têm: ros-lyrical-ldlidar-stl-ros2 com /dev/ldlidar e ros-lyrical-micro-ros-agent) e cita ros-lyrical-rplidar-ros, que não existe (confira o nome no catálogo). Corrija e, se o k26 já estiver junto, tire a exceção dela em tests/test_skills.py.
No fim, `make mcp-doc`; docs/gros-mcp.md é gerado: em conflito, regenere. NÃO mexa no servidor (k13) nem no driver NVIDIA (WP 09). Sensor e placa reais só com USB liberado pelo Gustavo ou na Fase 8a.

## Prova

pytest: par de pty para a serial (ocupada, velocidade errada, sem escrever nada); regra aceita pelo `udevadm verify` com dois CP2102 iguais e nenhuma com RUN; gravar sem clique não acontece; /sys falso para a tabela USB; doctor grava o motor só com sessão gráfica e placa nova.
