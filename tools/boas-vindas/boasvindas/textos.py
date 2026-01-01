"""Tudo que o usuário lê no assistente. Português do Brasil, simples e direto.

A tela de riscos do nível 3 segue a seção 5.4 do plano mestre (piso fixo e "o que o nível 3 não resolve").
Mudou o piso no plano ou no classificador? Mude aqui também — tests/test_boas_vindas.py confere as categorias.
"""

TITULO_JANELA = "Boas-vindas ao GROS"

# ------------------------------------------------------------------ passos (plano mestre, Fase 6)
# (chave, nome curto na lateral, título, subtítulo)
PASSOS = [
    ("tema", "Aparência", "Aparência e máquina",
     "Escolha o tema e diga se este computador é modesto. Dá para mudar depois."),
    ("git", "Git e GitHub", "Git e GitHub",
     "Seu nome e e-mail entram em cada commit. O login no GitHub você faz no terminal."),
    ("claude", "Claude", "Conta Claude",
     "O Claude é o operador do GROS. O login é seu, no terminal; este assistente não vê senha nem token."),
    ("nivel", "Autonomia", "Quanto o Claude pode fazer sozinho?",
     "Dá para mudar aqui e a qualquer hora."),
    ("remoto", "Remoto e rotinas", "Remote Control e rotinas",
     "Controlar esta máquina pelo celular e deixar o agente cuidar dela sozinho."),
    ("ros", "ROS 2", "Rede do ROS 2",
     "Número do domínio e até onde os nós do ROS se enxergam."),
    ("backup", "Backup", "Backup da pasta pessoal",
     "Os snapshots protegem o sistema. Seus arquivos precisam de uma cópia fora deste disco."),
    ("hardware", "Hardware", "Varredura do hardware",
     "O que o GROS encontrou nesta máquina e o que vale instalar."),
]
CHAVES = [p[0] for p in PASSOS]

INTRO_TITULO = "Bem-vindo ao GROS"
INTRO_TEXTO = (
    "Vamos deixar o sistema do seu jeito em 8 passos curtos, uns 5 minutos.\n\n"
    "Nada aqui é definitivo: tudo pode ser mudado depois pelo comando gros ou pelas Configurações. "
    "Qualquer passo pode ser pulado."
)
INTRO_ITENS = [
    "aparência e perfil da máquina",
    "git, GitHub e a conta Claude",
    "o nível de autonomia do agente",
    "rede do ROS 2, backup e hardware",
]

FIM_TITULO = "Tudo pronto"
FIM_TEXTO = "Resumo do que foi feito. O que ficou pendente aparece aqui e no gros doctor."
FIM_RODAPE = ("Para abrir este assistente de novo: menu → Boas-vindas do GROS. "
              "Para falar com o Claude: gros claude.")

# ------------------------------------------------------------------ botões
VOLTAR = "Voltar"
PULAR = "Pular"
AVANCAR = "Avançar"
COMECAR = "Começar"
CONCLUIR = "Concluir"
APLICANDO = "Aplicando…"
SEGUIR_ASSIM = "Seguir mesmo assim"
TENTAR_DE_NOVO = "Tentar de novo"

# ------------------------------------------------------------------ passo 1
TEMA_ROTULO = "Tema"
TEMAS = [
    ("escuro", "Escuro", "o tempo todo"),
    ("claro", "Claro", "o tempo todo; para ambiente bem iluminado"),
    ("auto", "Automático", "o padrão do GROS: claro de dia, escuro à noite"),
]
PERFIL_ROTULO = "Esta máquina é…"
PERFIS = [
    ("normal", "Normal", "8 GB de RAM ou mais, processador recente"),
    ("fraca", "Modesta", "pouca RAM ou processador antigo: simulação e Nav2 em modo leve"),
]
PERFIL_SUGESTAO = "Sugestão pela varredura: {perfil} ({motivo})."
PERFIL_NOTA = ("O gros sim usa este perfil: Modesta roda a simulação e o Nav2 em modo leve; Normal, no padrão. "
               "O gros bench mede sempre o mesmo cenário (leve), para os números se compararem.")

# ------------------------------------------------------------------ passo 2
GIT_NOME = "Nome"
GIT_EMAIL = "E-mail"
GIT_NOME_EXEMPLO = "como aparece nos commits"
GIT_EMAIL_EXEMPLO = "voce@exemplo.com"
GIT_DICA = ("Dica: o GitHub dá um e-mail \"noreply\" (Configurações → E-mails) "
            "para não deixar o seu e-mail público nos commits.")
GIT_EMAIL_INVALIDO = "Esse e-mail não parece válido."
GITHUB_ROTULO = "Login no GitHub"
GITHUB_BOTAO = "Entrar no GitHub (abre o terminal)"
GITHUB_JA = "Já existe um login do GitHub nesta conta."
GITHUB_SEM_GH = "O gh (GitHub CLI) não está instalado. Para instalar depois: gros install dev-native."
GITHUB_EXPLICA = "O terminal roda gh auth login. Você escolhe a conta e confirma no navegador."

# ------------------------------------------------------------------ passo 3 (o que sai da máquina: plano 5.12)
CLAUDE_NUVEM_TITULO = "Antes de entrar: o que vai para a Anthropic"
CLAUDE_NUVEM = ("O Claude roda na nuvem da Anthropic. Vão para lá o que você escreve, os arquivos que o Claude lê e a "
                "saída dos comandos que ele roda. O resto do disco não vai.")
CLAUDE_NUVEM_CUIDADO = "Não aponte o Claude para uma pasta com dado de cliente sem pensar."
CLAUDE_BOTAO = "Entrar no Claude (abre o terminal)"
CLAUDE_EXPLICA = (
    "O terminal abre o Claude na pasta do operador (/var/lib/gros/agent/trabalho). Na primeira vez ele pede o "
    "login (abre o navegador) e pergunta se você confia na pasta: responda que sim. "
    "Precisa de plano Pro ou Max. Para sair do Claude: /exit."
)
CLAUDE_JA = "Já existe um login do Claude nesta conta."
CLAUDE_SEM = ("O Claude Code ainda não está instalado nesta máquina. Pule este passo; "
              "o GROS funciona sem ele, e o login pode ser feito depois com: gros claude.")
CLAUDE_PULAR = "Sem login, o agente e as rotinas com IA ficam parados. Todo o resto do GROS funciona."

# ------------------------------------------------------------------ passo 4 (plano 5.4)
NIVEIS = {
    3: ("Controle total", "padrão do GROS",
        "Instala, configura e conserta sem perguntar. Tira snapshot antes e registra tudo."),
    2: ("Supervisionado", "",
        "Faz o comum sozinho; o que não dá para desfazer pede um clique seu."),
    1: ("Consulta", "",
        "Pergunta antes de cada ação e pede a sua senha para o sudo."),
    0: ("Desligado", "",
        "O agente fica parado. O resto do GROS funciona normalmente."),
}
NIVEL_ATUAL = "Hoje esta máquina está no nível {n}."
# a máquina nasce no 3 (decisão 2B do dono, 22/12/2026): a tela conta o que já vale, em vez de pedir para ligar
NIVEL_LIGADO_SUB = "O nível 3 já está ligado nesta máquina. Você baixa com um clique, sem senha."
NIVEL_LIGADO = ("Sem perguntar, o Claude instala e remove programas, muda o sistema, mexe nos seus projetos, cria conta de "
                "administrador e manda arquivos para outra máquina da sua rede local.")
NIVEL_BAIXAR = "Baixar para o nível 1 agora"
NIVEL_BAIXOU = "Pronto: agora o Claude pergunta antes de cada ação."
NIVEL_OUTRA_CONTA = ("Quem muda é uma conta que administra o computador. Na sua, o Claude pergunta antes de cada ação, seja "
                     "qual for o nível da máquina.")
AVISO_NIVEL_TITULO = "O Claude está no nível {n} ({nome})"
AVISO_NIVEL = "{faz} Para mudar: menu → Boas-vindas do GROS → Autonomia, ou gros agent level 1 num terminal."
AVISO_REMOTO = "O Remote Control também está ligado e sobe quando você entra na conta do Claude."

RISCO_TITULO = "No nível 3 ninguém revisa cada ação. Continua barrado sempre (o piso fixo):"
# (categoria do plano 5.4, texto simples) — test_boas_vindas confere que as 6 categorias estão aqui
PISO = [
    ("disco", "Disco: formatar, particionar, gravar direto no disco."),
    ("boot", "Boot e firmware: GRUB, EFI, BIOS."),
    ("agente", "O próprio agente: as travas, o nível, a auditoria e os snapshots."),
    ("saida", "Mandar arquivos seus para fora da sua rede local (nuvem, upload); senhas e chaves, nem dentro dela."),
    ("publicacao", "Publicar: push na main do gros-os, repositório APT, versão nova."),
    ("credenciais", "Dinheiro e senhas: compras, digitar senha ou token."),
]
PISO_LIBERAR = "Para liberar uma dessas uma única vez: gros agent liberar (pede a sua senha, vale 10 minutos)."
NAO_RESOLVE_TITULO = "O que o nível 3 não resolve:"
NAO_RESOLVE = [
    "Uma página, um README ou um pacote malicioso lido pelo Claude pode virar comando com sudo. "
    "O piso limita o estrago, mas não impede instalar um pacote ruim ou mexer nos seus projetos.",
    "Um programa que o Claude roda pode chamar o sudo por dentro: o piso confere o comando que ele "
    "pede, não tudo o que esse programa faz depois.",
    "Snapshot desfaz o sistema, não traz de volta um arquivo que já saiu da máquina.",
    "O que o Claude lê vai para a Anthropic, como no passo 3.",
    "O Remote Control vem ligado (passo 5): quem controla a sua conta Claude controla esta máquina.",
]
FREIO = "Freio de emergência: gros agent stop. Baixar o nível depois: gros agent level 2."
ACEITE = "Li e aceito os riscos do nível 3."
ACEITE_FALTA = "Para ficar no nível 3, marque \"li e aceito\". Ou escolha outro nível."
NIVEL_SENHA = "Ao avançar, o sistema pede a sua senha."
NIVEL_DESCER = "Baixar o nível não pede senha; subir de novo pede."
NIVEL_FALTA_GRUPO = "Falta liberar o seu usuário: sem isso, o Claude não consegue usar o sudo sozinho."
NIVEL_SUDO_SENHA = "Por enquanto, o sudo do Claude pede a sua senha também neste nível."
NIVEL_GRUPO = "Saia e entre de novo na sessão para o nível {n} valer por completo."
NIVEL_SEM_AGENTE = "O pacote gros-agent não está instalado: a escolha só fica guardada."
NIVEL_SEM_PKEXEC = "Sem o pkexec nesta máquina. Troque o nível num terminal: gros agent level {n}"
NIVEL_SEM_PKEXEC_GRUPO = NIVEL_SEM_PKEXEC + " && sudo gpasswd -a $USER gros-agent"

# ------------------------------------------------------------------ passo 5
REMOTO_ROTULO = "Remote Control"
REMOTO_TEXTO = ("Conduz o Claude desta máquina pelo app do celular ou por claude.ai/code. Nenhuma porta é "
                "aberta, mas quem controla a sua conta Claude controla esta máquina com sudo.")
REMOTO_CAIXA = "Remote Control ligado"
REMOTO_JA = ("Já vem ligado: sobe sozinho quando você entra no Claude. Desmarque para desligar; fica desligado mesmo depois de "
             "atualizar. Ative \"dispositivos confiáveis\" na sua conta Claude: assim só um aparelho seu comanda.")
REMOTO_ESPERA = "Está ligado, esperando o login do Claude (passo 3). "
REMOTO_OUTRA_CONTA = "Só para a conta que administra o computador."
REMOTO_DICA = ("Ao avançar, abre um terminal para você confirmar. Antes, ative \"dispositivos confiáveis\" "
               "na sua conta Claude.")
REMOTO_SEM_LOGIN = "Precisa do login do Claude (passo 3)."
ROTINAS_ROTULO = "Rotinas do agente"
ROTINAS_TEXTO = ("Checagem diária só de leitura, diagnóstico quando algo falha e atualização semanal com "
                 "rollback. Não rodam no Modo ROS, na bateria nem com o freio de emergência puxado.")
ROTINAS_CAIXA = "Ligar as rotinas"
ROTINAS_NAO_INSTALADAS = "O pacote gros-agent não está instalado: a escolha só fica guardada."
ROTINAS_SENHA = ("Desligar ou religar a checagem diária, o diagnóstico e a atualização semanal pede a sua senha "
                 "(são rotinas do sistema). Desligadas, ficam desligadas até você religar.")
# parar ANTES de mascarar (mascarar um timer ativo e depois pará-lo deixa o timer "failed" até o próximo boot); a
# mesma sequência do ajudante aplicar-rotinas, com o diagnóstico de falha junto (tests/test_boas_vindas.py confere)
ROTINAS_SEM_PKEXEC = ("Sem o pkexec nesta máquina: as rotinas do sistema não mudam por aqui. Para desligar, num "
                      "terminal: sudo systemctl stop gros-agent-saude-diaria.timer gros-agent-atualizacao-semanal.timer "
                      "gros-agent-revisao-da-distro.timer"
                      " && sudo systemctl mask gros-agent-saude-diaria.timer gros-agent-atualizacao-semanal.timer "
                      "gros-agent-revisao-da-distro.timer gros-agent-diagnostico@.service")
# o mensageiro (gros-agent-mensageiro) é rotina de usuário: desligado, também cala os avisos de pendência do portão
ROTINAS_AVISOS = ("Desligadas, os avisos do agente na área de trabalho também param, inclusive os de pendência "
                  "(o que o agente pediu e foi barrado). As pendências continuam guardadas e o Claude mostra na "
                  "próxima conversa.")
ROTINAS_MEIO_A_MEIO = "Algumas rotinas foram desligadas à mão. Marcado, religa todas; desmarcado, desliga todas."

# ------------------------------------------------------------------ passo 6
ROS_DOMINIO = "ROS_DOMAIN_ID"
ROS_DOMINIO_TEXTO = ("Máquinas com o mesmo número conversam entre si. Sorteamos um para não cruzar com "
                     "outros robôs do laboratório; use o mesmo número no robô e no seu PC.")
ROS_SORTEAR = "Sortear outro"
ROS_ALCANCE = "Alcance da descoberta"
ROS_ALCANCES = [
    ("local", "Só esta máquina", "padrão e mais seguro: simulação e nós locais"),
    ("lan", "Rede local", "para falar com um robô ou outro PC na mesma rede"),
]
ROS_NOTA = ("Vale para terminais novos. Para mudar depois: gros ros domain <número> "
            "e gros ros net local (ou lan).")

# ------------------------------------------------------------------ passo 7
BACKUP_OPCOES = [
    ("depois", "Configurar depois", "nenhum backup por enquanto"),
    ("disco", "Disco externo", "uma pasta num HD ou SSD externo"),
    ("nuvem", "Nuvem (rclone)", "Google Drive, OneDrive, S3 e outros — você configura no terminal"),
]
BACKUP_PASTA = "Escolher pasta…"
BACKUP_PASTA_TITULO = "Pasta de destino do backup"
BACKUP_SEM_PASTA = "Nenhuma pasta escolhida."
BACKUP_RCLONE = "Configurar o rclone (abre o terminal)"
BACKUP_SEM_RCLONE = "O rclone não está instalado. Para instalar depois: gros install files."
BACKUP_NOTA = ("Disco externo: uma cópia por dia quando ele estiver ligado, com as versões antigas guardadas. "
               "Nuvem: depois de criar o remoto, termine no terminal com gros backup configurar nuvem. "
               "Para ver a última cópia ou trazer um arquivo de volta: gros backup.")

# ------------------------------------------------------------------ passo 8
HW_RODANDO = "Examinando a máquina…"
HW_DOCTOR = "gros doctor"
HW_SUGESTOES = "Sugestões"
HW_NADA = "Nada a sugerir: o que o GROS precisa já está aqui."
HW_INSTALAR = "Instalar os marcados (abre o terminal)"
HW_SEM_DOCTOR = "O gros doctor não rodou nesta máquina."

# ------------------------------------------------------------------ resultado das ações
ESTADOS = {
    "ok": "feito",
    "aberto": "aberto no terminal",
    "pendente": "guardado (recurso ainda não construído)",
    "falhou": "não deu certo",
    "pulado": "pulado",
}

# ------------------------------------------------------------------ fechar no meio
FECHAR_APLICANDO = "Ainda aplicando. Responda ou cancele o pedido de senha e feche depois."
SAIR_TITULO = "Sair do assistente?"
SAIR_TEXTO = "O que já foi aplicado fica. O assistente aparece de novo no próximo login."
SAIR_SIM = "Sair"
SAIR_NUNCA = "Sair e não mostrar mais"
SAIR_NAO = "Continuar"

# ------------------------------------------------------------------ sessão ao vivo
VIVO_TITULO = "Este é o GROS ao vivo"
VIVO_TEXTO = (
    "Tudo roda da memória: nada do que você fizer aqui fica salvo, e o disco do computador não é tocado.\n\n"
    "Para instalar, conecte à internet (ícone de rede na bandeja) e clique em Instalar o GROS. "
    "Depois da instalação, um assistente curto deixa o sistema do seu jeito."
)
VIVO_INSTALAR = "Instalar o GROS"
VIVO_EXPERIMENTAR = "Experimentar"
VIVO_DICA = "O instalador também está na área de trabalho e no menu."
VIVO_SEM_INSTALADOR = "O instalador não foi encontrado nesta sessão."

# ------------------------------------------------------------------ erros
ERRO_ROOT = "Rode o gros-boas-vindas como o seu usuário, não como root."
ERRO_SEM_QT = "Falta o PyQt6 (pacote python3-pyqt6)."
