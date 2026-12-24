# ADR 0006: Conversas, internet e rotinas

23/12/2026 · aceita. A pesquisa e a comparação com outros apps estão no documento de evolução, aba *Plano de expansão*.

## Decisões

- **Conversa contínua mantida.** WhatsApp, voz e lembretes precisam de um lugar fixo. As conversas avulsas são linhas novas em `conversations`; as mensagens continuam na mesma tabela.
- **Título sem o modelo.** É a primeira linha do primeiro pedido. Um título gerado custaria uma chamada a mais por conversa.
- **A resposta ao vivo vem no próprio `POST /api/chat`** (`stream: true`, um JSON por linha), e não pela auditoria, que grava cada evento no banco. O turno roda fora da resposta HTTP: fechar a aba não o derruba.
- **Refazer oculta, não apaga.** As versões trocadas ficam com `hidden = 1`. Ramos navegáveis ficaram de fora.
- **A confirmação é da conversa que pediu.** Um "sim" em outra conversa não executa a ação.
- **Endereços permitidos para `web_read`.** Só links do usuário ou de `web_search`. Notas privadas, texto de estranhos e saída para a rede, juntos, permitem vazamento; sem escolher o endereço, uma página maliciosa não tem para onde mandar os dados. O texto da consulta ainda vai para os buscadores.
- **Rotinas no próprio processo**, com a mesma janela de 3 h para PC ligado tarde e para falta de RAM. Quem liga o modelo o desliga.
- **O modelo cede a renderizações.** Em 23/12, modelo e vídeo juntos esgotaram a memória virtual e travaram o PC.
- **Cópia do banco antes da limpeza da auditoria.** Se a cópia falha, nada é apagado.
