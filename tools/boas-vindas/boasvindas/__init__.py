"""gros-boas-vindas — assistente de primeiro boot do GROS (plano mestre, Fase 6) e boas-vindas da sessão ao vivo.

Módulos:
  textos    tudo que o usuário lê (português do Brasil)
  tema      cores/fontes/forma lidas dos arquivos gerados por theme/gerar.py (nunca à mão)
  ambiente  o que se sabe da máquina: sessão ao vivo, comandos, hardware, estado atual
  logica    escolhas -> ações; preferências; marca de "já rodou"; execução das ações
  janela    a interface (PyQt6). É o único módulo que importa Qt.
"""
