# Assistente de NFS-e para Windows

Na rotina diária, selecione a planilha CSV/XLSX. O assistente trabalha uma nota por vez na sessão autenticada, confere a prévia e aciona a emissão. Ao concluir, baixa o XML e o DANFSe, confere a assinatura do XML, organiza os documentos e atualiza a linha no arquivo original. Se encontrar uma divergência, mostra a etapa no painel e interrompe o lote.

## Primeira utilização

1. Extraia a pasta inteira em um local gravável. Com Python 3.11 ou superior instalado, execute **instalar.bat** e, depois, **iniciar.bat**.
2. Em **Mapeamento e configuração**, leia as etapas e os parâmetros extraídos da gravação. Confira se o perfil fiscal se aplica ao seu lote, escolha a pasta de destino e aprove o mapa. A aprovação fica salva para esse perfil.
3. Use **preparar_sessao.bat** para abrir a janela de trabalho no Edge ou Chrome. Entre no Emissor Nacional nessa janela e deixe uma aba do portal aberta. Se já usa uma sessão Chromium com CDP em 127.0.0.1:9222, poderá usá-la diretamente. Uma janela comum sem CDP precisa ser preparada uma vez. O programa não migra cookies, senhas nem chaves de outras sessões.
4. Preencha uma cópia de **examples/lote_nacional.xlsx** ou **examples/lote_nacional.csv**. Salve-a e feche-a no Excel. Só selecione o arquivo em **Selecionar planilha e emitir** quando quiser iniciar a emissão real das linhas pendentes. Lotes seguintes reutilizam o perfil e a sessão enquanto o portal mantiver a autenticação.

O aplicativo nacional é Tkinter e usa Playwright. A extração inicial da gravação foi feita localmente. A rotina diária dispensa chave Gemini e não envia a planilha a um modelo. Para analisar *outro* vídeo com Gemini, o laboratório Streamlit segue disponível pelo comando `python -m streamlit run app.py` no ambiente instalado. Seu JSON é um roteiro para revisão. O adaptador nacional incorpora o mapeamento da gravação entregue. O laboratório tem interface, histórico e modo de execução próprios, documentados em LABORATORIO.md. Use **iniciar.bat** para o fluxo de emissão e organização descrito aqui.

## Planilha

| Coluna | Conteúdo |
|---|---|
| ID_Nota | Identificador estável da cobrança, único para o emitente. Use o mesmo ID ao retomar um lote. |
| Emitente_CNPJ | CNPJ esperado da empresa autenticada, conferido antes de preencher o tomador. |
| CPF_CNPJ | Documento do cliente. Os títulos CPF ou CNPJ também são aceitos. Formate como Texto para preservar zeros. |
| Razao_Social | Nome a conferir com o cadastro retornado pelo portal. |
| Descricao | Descrição individual a incluir na NFS-e. |
| Valor | Ex.: 190,00. |
| Competencia | Data de competência da linha, em DD/MM/AAAA ou célula de data do Excel. |
| Email | Opcional. |

A primeira aba do XLSX contém as notas. As colunas usadas para emitir precisam conter valores. A leitura do CSV aceita vírgula, ponto e vírgula ou tabulação. Mantenha cópia da planilha e preserve os IDs das cobranças. O histórico do aplicativo anterior é independente: para migrar um lote já processado, reconcilie as notas no portal e marque as linhas já emitidas com Status_NF igual a Emitida antes da primeira execução.

O primeiro registro gera uma cópia de segurança ao lado da planilha. Para cada emissão concluída o programa grava **Status_NF, Numero_NF, Data_Emissao, XML_NF e PDF_NF** e passa à linha seguinte. O XLSX é regravado por openpyxl, portanto use uma planilha de dados simples, sem macros, assinaturas de pasta de trabalho ou recursos especiais do Excel. Uma alteração concorrente detectada interrompe a gravação.

## Assinatura e organização

No vídeo, o portal recebe **Emitir NFS-e** e já devolve a nota gerada. O programa usa essa mesma operação. Caso o seu portal apresente uma tela HTML intermediária de assinatura com certificado já autorizado, configure no perfil `"assinatura": {"tela": "ROTA_CONFIRMADA", "botao": "ROTULO_CONFIRMADO"}`. O clique ocorrerá entre a emissão e a confirmação final. Uma solicitação nativa obrigatória de PIN, toque ou MFA depende do provedor do certificado. O assistente não recebe senhas nem PIN.

O Windows PowerShell verifica a assinatura XMLDSig que referencia infNFSe, usando o certificado incluído no XML, e valida o digest do conteúdo. Essa verificação cobre a integridade da NFS-e devolvida pelo emissor. Ela não autentica a cadeia ICP-Brasil, não comprova que o titular assinou a DPS com uma chave pessoal e não cria uma assinatura local em nome dele. O XML precisa coincidir com a chave exibida no recibo, o emitente, o tomador, a competência, a descrição e o valor. A data e o número do arquivo vêm de dhProc e nNFSe no XML oficial. O PDF vem do botão DANFSe daquele mesmo recibo.

Exemplo de saída: **2026-12/2026-12-01 - Cliente de teste - NF 372.pdf**, junto ao XML de mesmo nome. O destino padrão é notas_emitidas, ao lado do programa. A subpasta .pendentes mantém os arquivos recebidos e o comprovante de tela, quando disponível. Use uma pasta local NTFS para permitir a publicação por links físicos sem substituir arquivos diferentes.

## Divergências e recuperação

- Campo, nome, valor ou tela diferente: o lote para na linha correspondente. Confira o painel, compare a tela ao MAPEAMENTO.md e corrija os dados ou o perfil antes de retomar.
- O envio fica registrado em SQLite antes do clique. Se o portal não confirmar a resposta, a mesma cobrança fica bloqueada para reemissão. Confira a situação diretamente no portal. Não troque o ID para contornar o bloqueio.
- Emissão confirmada e download incompleto: mantenha a aba da nota aberta e selecione a planilha novamente. O programa compara a chave em tela e retoma somente a organização. Os arquivos também podem ser restaurados a partir do mesmo recibo na pasta .pendentes indicada.
- Falha ao gravar a planilha: feche o arquivo no Excel e selecione-o novamente. O histórico permite completar o registro sem emitir outra nota.
- A sessão e o histórico local ficam em %LOCALAPPDATA%/AssistenteNFSe. Use a mesma máquina, conta do Windows e pasta de destino ao retomar. A proteção contra repetição é local e depende do ID estável de cada cobrança.

## Ajustes técnicos

O adaptador usa o domínio do Emissor Nacional, as rotas observadas e os rótulos das telas. Como o vídeo não contém o HTML, o portal real pode exigir ajuste de localizadores. Para controles de formulário, o perfil aceita CSS conferido, limitado à seção e à etapa. Exemplo de chave de configuração: `Pessoas/Buscar tomador`. A alteração do perfil exige nova aprovação. As opções do perfil são as observadas na gravação, não um enquadramento tributário universal.

As verificações locais e as limitações estão em VALIDACAO.md. Os comandos para reproduzir os testes são `python -m playwright install chromium` e `python -m unittest discover -s tests -v`, dentro da pasta do projeto com as dependências instaladas.
