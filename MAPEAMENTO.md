# Mapeamento da gravação de 26/11/2026

Duração de 55,7 s. A gravação já começa com o portal autenticado na emissão completa em /EmissorNacional/DPS/Pessoas. A sequência abaixo foi lida em quadros locais. Os URLs de rascunhos, dados pessoais e capturas da gravação não acompanham o projeto.

| Tempo | Tela e ação observada | Origem dos dados |
|---|---|---|
| 00–03 s | Pessoas. Selecionar data de competência no calendário. O portal carrega o emitente como prestador/fornecedor e o operador escolhe o regime de apuração. | Competencia e Emitente_CNPJ da linha. O município e cadastro do emitente vêm da sessão. O regime aparece no perfil. |
| 04–18 s | Tomador no Brasil. Informar CPF/CNPJ, clicar na lupa, conferir o nome retornado, avançar. Há uma tentativa de CPF inválido corrigida no vídeo. Intermediário não informado. | CPF_CNPJ e Razao_Social da planilha. Email somente quando fornecido. A automação interrompe diante de dado inválido. |
| 20–29 s | Serviço. Brasil, selecionar Paço do Lumiar/MA, pesquisar 040205 e selecionar o item 04.02.05. Marcar “Não” na pergunta sobre imunidade, exportação ou não incidência do ISSQN. | Município, código e opção fiscal do exemplo. |
| 30–38 s | Selecionar NBS 123019400, preencher a descrição e avançar. | NBS do perfil. Descricao vem de cada linha. |
| 39–46 s | Valores. O operador consulta outro aplicativo, volta ao portal, informa o valor e marca “Não” para retenção de ISSQN. | Valor da planilha. A prévia mostra operação tributável, regime especial nenhum e ausência de suspensão e benefício municipal. |
| 47–50 s | Selecionar situação PIS/COFINS 00, retenção 0, informar alíquota do Simples Nacional e avançar. | Opções do exemplo e alíquota exibida de 10,40%. |
| 51–53 s | Prévia de pessoas, serviço e valores. Clicar em “Emitir NFS-e”. | Conferência automática do tomador, descrição e valor da linha antes do clique. |
| 54–55,7 s | O portal exibe “A NFS-e foi gerada com sucesso” e disponibiliza “Baixar XML” e “Baixar DANFSe”. | O vídeo termina nessa tela. Os downloads e a organização são a extensão solicitada. |

A competência e o valor demonstrados pertencem àquela nota. Os parâmetros fiscais acima descrevem aquela operação. Na preparação inicial, confira se o perfil se aplica a todas as linhas do lote. O perfil permite lotes homogêneos. Para outro serviço ou regime, revise o perfil e aprove a nova configuração.

A aprovação do mapeamento ocorre uma vez. Nas execuções seguintes, selecionar a planilha autoriza a emissão do lote. O assistente processa uma linha por vez e interrompe em caso de divergência. Não consulta o aplicativo da clínica ou a área de transferência.

Assinatura: entre o clique em “Emitir NFS-e” e a mensagem de sucesso não aparece uma etapa independente de assinatura. O perfil usa a emissão da sessão autenticada e verifica a assinatura da NFS-e no XML devolvido. Uma implantação que apresente uma etapa HTML separada logo após emitir pode configurar sua rota e botão para clique automático. Para PIN, MFA ou aprovação obrigatória pelo dispositivo, a execução precisa da autorização fornecida pelo próprio mecanismo do certificado.
