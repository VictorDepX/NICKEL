# ADR 0007: MCP, prompts salvos, conversa temporária e configurações

23/12/2026 · aceita. Última etapa do *Plano de expansão* (documento de evolução), menos o cliente MCP.

## Decisões

- **O servidor MCP é um processo fino que repassa à API local**, por stdin/stdout, aberto pelo próprio cliente. Abrir o banco e o índice de notas num segundo processo duplicaria RAM e arriscaria conflito de escrita. Se o NICKEL está fechado, a ferramenta responde isso.
- **Sete ferramentas (oito desde o [ADR 0008](0008-grafo-das-notas.md)), com o mesmo contrato das do modelo local** (`EXPOSED` em `nickel/mcp_server.py`). Ficam de fora as que pedem confirmação no NICKEL (gravar e apagar memória, por exemplo) e o que o Claude já tem por outros meios: e-mail, agenda, música e internet.
- **O registro no app do Claude é um comando à parte.** Mexe em configuração de outro programa, então não roda sozinho na atualização. Guarda cópia e recusa arquivo que não entende.
- **Conversa temporária fora do banco**, e não com uma marca nas tabelas: assim nenhuma busca, cópia ou limpeza precisa lembrar de excluí-la. A auditoria (raciocínio, pedidos às ferramentas) é gravada durante a conversa, porque o Monitor e a resposta ao vivo dependem dela, e apagada ao sair. Uma cópia diária feita no meio pode conter esses eventos; as mensagens, nunca.
- **As ferramentas de memória continuam no prompt da conversa temporária** e são recusadas na execução. Tirá-las mudaria o começo do prompt e obrigaria o modelo a reler as instruções.
- **Ajustes em `data/ajustes.json`, por cima do `.env`.** Reescrever o `.env` pela GUI arriscaria os segredos. A lista de ajustes é fechada (`nickel/core/tuning.py`), com limites; segredo, endereço ou pasta não entra.
- **Comandos de área têm preferência sobre prompts** quando o texto depois da `/` é o nome de uma área.
