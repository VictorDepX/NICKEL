# ADR 0009: Pastas conectadas, com trabalho guiado por contexto

29/12/2026 · aceita. Vem dos rascunhos de dezembro: uma tela que mostra o NICKEL lendo e escrevendo num projeto, em tempo real.

## Decisões

- **A ordem fica no código, não no modelo:** contexto → especificação → plano → código → revisão. O modelo escreve textos e arquivos; `core/workshop.py` decide a etapa, marca as tarefas, roda os testes e grava. Com 16 mil tokens de contexto, uma conversa que só cresce não chega ao fim de um trabalho.
- **Cada tarefa começa numa conversa nova**, com o contexto do projeto, a especificação, o plano e a lista de arquivos. O que uma tarefa leu não pesa na seguinte.
- **O contexto mora no projeto**, em `conductor/`: `product.md`, `tech-stack.md`, `workflow.md`, `tracks.md` e uma pasta por trabalho. São Markdown comuns: dá para ler, corrigir e versionar sem o NICKEL.
- **Duas aprovações.** Contexto e plano são propostas editáveis, e nada é gravado antes do "sim". Depois de aprovar um plano, as mudanças de código não pedem confirmação uma a uma: cada uma guarda uma cópia (`data/pastas`, 30 dias) e pode ser desfeita, por arquivo ou o trabalho inteiro.
- **Desfazer recusa se o arquivo mudou depois**, para não apagar uma edição do usuário, e não desfaz pela metade.
- **`core/folders.py` decide o que pode ser aberto**, sem depender do que o modelo pede: nada fora da pasta (links e junções são seguidos antes de conferir), nada de segredos (`.env`, chaves, credenciais, bancos), nada em `.git`, dependências ou pastas ocultas. Disco inteiro, pasta do sistema, pasta de usuário e o vault não podem ser conectados.
- **Quem dá acesso é o usuário, no PC.** Conectar, mudar a permissão e escolher o comando de teste são recusados pelo endereço do celular; de lá dá para acompanhar, aprovar e pedir trabalho.
- **O modelo não escolhe comandos.** O único que roda é o de teste, escrito pelo usuário, sem as chaves do NICKEL no ambiente e com limite de tempo. Vazio, nada roda. Ele executa o código que o modelo acabou de escrever, e a tela diz isso.
- **A vez do modelo é por chamada, não por trabalho.** Uma mensagem no chat entra entre um passo e outro, em vez de esperar vários minutos. O custo é reler o pedido do trabalho depois.
- **Contexto desatualizado é comparação, não palpite.** Ao aprovar o `tech-stack.md`, o NICKEL guarda as versões das dependências; se elas mudam, a tela mostra a diferença.
- **A tela consulta o estado a cada segundo** enquanto há trabalho. O texto chegando do modelo não vira evento de auditoria, que encheria o banco.

## Descartado

- **Dar um terminal ao modelo.** Um modelo local pequeno erra comandos, e um comando errado não tem "desfazer".
- **Editar por `diff`.** Modelos deste tamanho erram o formato; trocar um trecho exato, que precisa aparecer uma vez só, falha de um jeito que ele consegue corrigir.
- **Vários trabalhos ao mesmo tempo.** O modelo é um só.
