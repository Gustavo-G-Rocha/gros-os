# 00 — Coleta de hardware dos dois PCs

**Onde:** nos PCs de verdade, no sistema que já está neles (Windows no PC A, Ubuntu no note B).
**Risco:** nenhum. Estes comandos só leem. Não instalam nem mudam nada.
**Tempo:** 5 minutos em cada um. Faça uma vez só.

Cole o resultado nos espaços ou direto na conversa. **Nunca cole** a chave de recuperação do BitLocker, número de série
nem senha: nada disso é necessário aqui.

## PC A (Windows)

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| A1 | Clique com o botão direito no menu Iniciar e escolha **Terminal (Administrador)** | Uma janela azul ou preta com `PS` no começo da linha | Escolha **Windows PowerShell (Admin)** | [ ] |
| A2 | Copie e cole o bloco abaixo, Enter | O nome do processador, as placas de vídeo, a versão do Windows e o estado do BitLocker | "Acesso negado" no fim: o terminal não foi aberto como administrador | [ ] |
| A3 | Confira que na resposta **não** há chave de recuperação e cole no espaço | O texto colado | Mande uma captura | [ ] |

```powershell
Get-CimInstance Win32_Processor | Select Name,NumberOfCores,NumberOfLogicalProcessors
Get-CimInstance Win32_VideoController | Select Name,AdapterRAM
(Get-ComputerInfo).OsName, (Get-ComputerInfo).OsBuildNumber
manage-bde -status
```

Cole aqui:

```text

```

**O que já se sabe do PC A** (do [ADR 0006](../adr/0006-forja-e-laboratorio-no-virtualbox.md) e do plano 9.6)

| Item | Valor | Situação |
|---|---|---|
| Processador | Intel i5-10400: 6 núcleos, 12 threads, com AVX2 | confirmado |
| Vídeo da placa-mãe | Intel UHD 630, é o que esse processador traz | falta conferir se está ligado na BIOS |
| Placa de vídeo | GTX 1650 | falta colar |
| Memória | 16 GB | confirmado |
| Sistema | Windows 11 Home | falta colar a versão exata |
| Disco | SSD com uns 300 GB livres, e HD externo de 1 TB só para backup | falta conferir o espaço de hoje |
| BitLocker | — | **falta**: decide o passo de backup do [roteiro 05](05-pc-a-real.md) |

## Note B (Ubuntu)

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| B1 | Abra o terminal (Ctrl+Alt+T) | Uma janela com o cursor piscando | Procure "Terminal" no menu | [ ] |
| B2 | Reinicie o note, espere 2 minutos parado e então cole o bloco abaixo, Enter | Versão do Ubuntu, processador, vídeo, disco, memória e tempo de boot | Copie o erro que aparecer | [ ] |
| B3 | Procure `avx` na resposta | Aparece `avx` e **não** aparece `avx2`: é o esperado nesse processador | Apareceu `avx2`: me avise, a edição Lite pode ganhar mais programas | [ ] |

```bash
lsb_release -d; uname -r
lscpu | grep -E 'Model name|^CPU\(s\)|Thread|avx'
lspci | grep -Ei 'vga|3d'
lsblk -d -o NAME,ROTA,SIZE,MODEL
free -h; systemd-analyze
```

Se o Ubuntu estiver em português, a segunda linha pode sair vazia. Nesse caso rode só `LC_ALL=C lscpu`.

Cole aqui:

```text

```

**O que já se sabe do note B** (do plano 9.6): i7 de 3ª geração, 8 GB, vídeo Intel HD 4000, SSD de 500 GB, Ubuntu. O
modelo exato do processador **falta**.
