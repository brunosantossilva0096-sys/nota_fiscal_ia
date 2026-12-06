# Assistente de NFS-e para Windows

Na rotina diária, abra o aplicativo sem janela de terminal (**Assistente NFS-e.vbs**, **iniciar.bat** ou pelo atalho na Área de Trabalho), selecione a planilha CSV/XLSX e acompanhe a emissão em tempo real. O assistente trabalha uma nota por vez na sessão autenticada, confere a prévia e aciona a emissão. Ao concluir, você pode escolher entre baixar e organizar XML/DANFSe por mês ou apenas emitir e registrar o número na planilha.

## Primeira utilização

1. Com Python 3.11+ instalado, execute **instalar.bat**.
2. Para abrir o aplicativo sem terminal, dê um duplo clique em **Assistente NFS-e.vbs** (ou **iniciar.bat**). No cabeçalho você também pode clicar em **Criar Atalho** para fixar o ícone na Área de Trabalho.
3. Na aba **Campos da Nota e Perfis**, confira o perfil ativo. O CNPJ padrão do emitente já vem configurado como **30.890.541/0001-01** (`30890541000101`). Se precisar alterar algum parâmetro ou cadastrar outro tipo de serviço, ajuste os campos e clique em **Salvar e Aprovar**.
4. Na aba **Emissão de Notas**, clique em **1. Abrir Navegador do Portal** (ou execute **preparar_sessao.bat**), faça login no Emissor Nacional e deixe apenas uma aba do portal aberta. O indicador no cabeçalho mudará para *Navegador conectado*.
5. Use **Planilha Modelo (.xlsx)** para gerar uma planilha já formatada como Texto (preservando zeros à esquerda). Quando quiser testar o fluxo antes da emissão real, clique em **Simular Teste Offline** (100% local, sem validade fiscal).

## Planilha

| Coluna | Conteúdo |
|---|---|
| ID_Nota | Identificador estável da cobrança, único para o emitente. Use o mesmo ID ao retomar um lote. |
| Emitente_CNPJ | Opcional quando usar o mesmo CNPJ do perfil (`30.890.541/0001-01`). Se preenchido, é conferido com o perfil e com o portal. |
| CPF_CNPJ | Documento do cliente (`CPF` ou `CNPJ` também são aceitos). Formate como Texto para preservar zeros. |
| Razao_Social | Nome a conferir com o cadastro retornado pelo portal. |
| Descricao | Descrição individual a incluir na NFS-e. |
| Valor | Ex.: 190,00. |
| Competencia | Data de competência da linha, em DD/MM/AAAA ou célula de data do Excel. |
| Email | Opcional. |

A primeira aba do XLSX contém as notas. A leitura do CSV aceita vírgula, ponto e vírgula ou tabulação. O primeiro registro gera uma cópia de segurança ao lado da planilha e grava **Status_NF, Numero_NF, Data_Emissao, XML_NF e PDF_NF**.

## Baixar ou não os arquivos das notas

Na aba **Emissão de Notas**, marque ou desmarque **Baixar arquivos da nota (XML e DANFSe PDF) e organizar por mês**:
- **Marcado (padrão):** baixa o XML e o PDF DANFSe, confere a assinatura XMLDSig via PowerShell, salva na pasta mensal e preenche `XML_NF` e `PDF_NF`.
- **Desmarcado:** emite a nota, confirma o recibo e a chave de acesso de 50 dígitos, extrai o número da NF e atualiza `Status_NF`, `Numero_NF` e `Data_Emissao` na planilha sem fazer downloads.

## Primeiro plano ou segundo plano

O assistente envia comandos diretamente ao navegador via CDP, sem tomar o controle do seu mouse ou teclado. Na aba **Emissão de Notas**, escolha em **Execução do navegador**:
- **1º Plano (visível na tela):** mantém o navegador restaurado e em destaque para acompanhar cada passo.
- **2º Plano (minimizado / invisível):** minimiza o navegador automaticamente na emissão real (com flags anti-throttling para manter velocidade total) e oculta a janela na simulação offline. Se o navegador já estava aberto antes desta atualização, feche-o e reabra por **1. Abrir Navegador do Portal** para ativar as flags em segundo plano.

## Editar campos e aprender novos serviços (Imagens / Vídeo)

- **Edição manual (aba Campos da Nota e Perfis):** permite criar múltiplos perfis nomeados e editar emitente, regime, município, código de tributação nacional, imunidade/exportação de ISSQN, NBS, retenção de ISSQN, PIS/COFINS, retenção PIS/COFINS/CSLL, modo de tributos, alíquota, prévia e **Campos Extras** por etapa (`Pessoas`, `Servico`, `Tributacao`).
- **Aprendizado por IA (aba Aprender Serviço):** envie prints em ordem passo a passo ou um vídeo gravado de outro serviço com sua `GEMINI_API_KEY`. Você pode escolher qualquer modelo da lista, digitar o ID de qualquer modelo (preview/novo/customizado) ou clicar em **Buscar Modelos ↻** para listar os modelos disponíveis na sua chave API. O assistente extrai os campos fiscais constantes e carrega o resultado na aba de edição para revisão e aprovação.

## Divergências e recuperação

- Campo, nome, valor ou tela diferente: o lote interrompe na linha correspondente. Confira a mensagem no painel antes de retomar.
- O envio fica registrado em SQLite antes do clique em **Emitir NFS-e**. Se o portal não confirmar a resposta, a mesma cobrança fica bloqueada para evitar duplicidade.
- A sessão e os perfis ficam salvos em `%LOCALAPPDATA%/AssistenteNFSe`.
- Para rodar os testes automatizados localmente: `.venv\Scripts\python.exe -m unittest discover -s tests -v`.
