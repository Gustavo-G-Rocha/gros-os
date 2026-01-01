# k57-deb-e-bag: `.deb` com "Instalar" no botão direito e gravação do ROS no Foxglove

- Prioridade 2 · prova em VM: sim (da sessão principal)
- Arquivos: packages/gros-mime; mime/; packages/gros-desktop (menus do Dolphin); tools/gros/cli/files.py; docs/adr/0019; docs/checklists

## Tarefa

1. **40B:** dois cliques num `.deb` abrem no compactador (já é assim) e o botão direito tem **"Instalar"**. O item mostra o nome, a versão, o tamanho, de onde veio (se o arquivo tem a marca de baixado
   da internet) e o que ele puxa ou remove; pede a senha pelo polkit; instala com o apt (para resolver dependência) depois de um snapshot; e diz no fim se deu certo, em português. `.deb` de outra
   arquitetura, quebrado, já instalado ou mais velho que o instalado têm mensagem própria. O conteúdo do pacote é texto de fora: nome estranho não vira comando nem HTML na janela.
   O agente não ganha um caminho novo para virar root por aí: a ação do polkit pede senha sempre, também no nível 3.
2. **41A:** gravação do ROS (pasta com `metadata.yaml`, `.mcap`, `.db3`) abre no Foxglove do navegador. **Confira antes, no site e na documentação atual, se ele abre arquivo do PC sem conta.** Se pedir
   conta, não resolva por conta própria: deixe o RViz/PlotJuggler como padrão, prepare a alternativa livre (Lichtblick ou outro derivado mantido, com o tamanho e a forma de instalar) e devolva a
   pergunta em `decisoes_para_gustavo`. Arquivo da pessoa nunca é enviado para fora: o Foxglove do navegador lê local; prove.
3. O corpus (`mime/`) ganha os casos, com o conferidor do k14.

## Prova

`tests/test_tabela_8_3.py` e parentes, `sudo make fumaca-abrir`, `sudo make fumaca-sessao`, instalação de um `.deb` de teste num Ubuntu limpo (bom, quebrado, outra arquitetura, versão velha, nome com `;` e `<b>`).
