# Verificação do assistente nacional

25 testes locais aprovados com `python -m unittest discover -s tests -v` no Windows com Python 3.14.3. Desse conjunto, 19 verificam a base anterior e seis cobrem a versão nacional.

| Cenário da versão nacional | Resultado observado |
|---|---|
| Pessoas, Serviço, Valores e prévia com os rótulos da gravação | Chromium preencheu as páginas simuladas e chegou à prévia. Com valor diferente, interrompeu antes da emissão. |
| Emissão, tela adicional de assinatura e recebimento de dois downloads | O executor se conectou por CDP a um Chromium local já aberto, clicou nos botões configurados e salvou ambos os arquivos de teste. |
| XML com assinatura real de teste e alteração posterior no conteúdo | Windows SignedXml verificou o XML original. A alteração do valor invalidou a assinatura. A chave de teste foi criada em memória. |
| Registro no CSV original e nova seleção do mesmo arquivo | A linha recebeu a data e o número do XML. A segunda execução manteve uma única chamada de emissão. |
| Falha durante envio ou edição da planilha durante o preenchimento | O envio incerto impediu uma segunda tentativa. A mudança na planilha interrompeu antes do clique. |
| Falha durante os downloads e retomada no XLSX | O executor recuperou os arquivos a partir da mesma chave de recibo e atualizou o original, preservando a fórmula de outra aba. |

As páginas fiscais desses testes são respostas locais interceptadas. A gravação foi examinada no computador, sem upload. Os testes não utilizaram conta fiscal, certificado pessoal, PIN ou chamadas ao Emissor Nacional. A presença de uma assinatura verificável em um XML de teste não comprova a disponibilidade de assinatura sem interação para um dispositivo específico. A correspondência real entre os localizadores e o DOM autenticado depende da versão do portal.
