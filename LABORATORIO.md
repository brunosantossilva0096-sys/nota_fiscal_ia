# Laboratório Streamlit de aprendizagem de outros vídeos

Este manual documenta o módulo genérico da versão anterior. Para o fluxo nacional com assinatura pelo portal, planilha original e documentos mensais, consulte README.md. Inicie o laboratório com `python -m streamlit run app.py`; iniciar.bat abre o assistente nacional.

Aplicativo local em Streamlit com duas etapas: extrair um roteiro de um vídeo e executar esse roteiro revisado com dados de clientes. O navegador abre visível. Login, MFA, certificado e CAPTCHA ficam com o operador.

**O código está pronto para configuração e testes. O roteiro do seu portal ainda precisa ser extraído com sua chave e revisado.** O arquivo `examples/fluxo_demo.json` é uma demonstração escrita para o portal fictício incluído, não uma análise do vídeo enviado.

## Instalar e abrir

Use Python 3.11 ou superior. No Windows, extraia a pasta inteira e execute `instalar.bat`. O instalador cria `.venv` dentro do projeto. Para abrir o laboratório pelo terminal, dentro da pasta:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Comando direto de dependências solicitado:

```powershell
python -m pip install google-genai playwright streamlit pandas openpyxl pydantic
python -m playwright install chromium
```

Abra a URL local informada pelo Streamlit, normalmente `http://127.0.0.1:8501`. Execute na máquina em que você quer ver o Chromium; em servidor remoto a janela abre no servidor. A configuração mantém a interface restrita ao computador local.

## Etapa 1: aprender e revisar

1. Cole `GEMINI_API_KEY` na barra lateral e escolha `gemini-2.5-pro` ou `gemini-2.5-flash`. Também é possível definir a variável de ambiente `GEMINI_API_KEY` antes de iniciar.
2. Faça upload de MP4/MOV/AVI ou selecione **Arquivo neste computador**. Se existir, o caminho `C:\Users\bruno\Desktop\Gravando 2026-11-26 161702.mp4` já aparece preenchido. O original não é alterado.
3. Clique em **Analisar vídeo e aprender fluxo**. Esse clique envia o vídeo ao Google e utiliza a cota da sua API. A chave não é gravada pelo aplicativo. A cópia na Files API é removida ao final, quando possível; a política do provedor para dados enviados à API continua aplicável.
4. Revise o **Passo a Passo Aprendido**, o JSON, as URLs, os mapeamentos e as dúvidas. Edite diretamente o JSON para corrigir o roteiro e baixe uma cópia para reutilizar.
5. Confirme o fluxo. A confirmação é vinculada ao conteúdo exato do JSON; alterar o conteúdo exige nova confirmação.

O prompt pede uma análise cronológica dos quadros disponíveis, com timestamps. A API **amostra** o vídeo: pedir “quadro a quadro” não garante examinar todos os quadros originais. A interface permite 0,5 a 4 quadros/s; maior taxa aumenta o consumo e pode exceder a janela de contexto em vídeos longos. Divida gravações longas e mostre os rótulos, a barra de endereço e a mensagem final com clareza.

Textos, documentos, áudio e instruções que apareçam no vídeo são tratados como **evidências**, não como comandos do usuário. O executor aceita apenas ações declarativas do schema; não executa Python, JavaScript ou comandos produzidos pelo modelo.

## Etapa 2: clientes e execução

Preencha um cliente ou envie uma planilha com estas colunas exatas:

| Coluna | Conteúdo |
|---|---|
| `CNPJ` | 14 caracteres; use a célula como Texto para preservar zeros |
| `Razao_Social` | Nome do cliente |
| `Email` | Coluna obrigatória na planilha; conteúdo pode ficar vazio |
| `Descricao` | Descrição do serviço |
| `Valor` | Ex.: `1234,56`, `1234.56` ou `1.234,56` |

CSV aceita separador detectado automaticamente, UTF-8/BOM ou Windows-1252. XLSX usa a primeira aba. Valores são tratados com `Decimal`; valores ambíguos, não positivos e linhas inválidas bloqueiam a importação inteira. O CNPJ é validado pelo formato; não há consulta cadastral nem verificação de situação fiscal. O modelo CSV é fictício e serve somente para teste.

Informe uma referência consistente, como contrato + competência. Deixe **Modo de teste** ligado na primeira execução: ele preenche e para antes do primeiro clique marcado como emissão. O teste ainda interage com o portal e pode criar rascunhos. Ele depende da classificação correta dos botões no roteiro.

Clique em **Iniciar Emissão Automática**, faça login na janela aberta e clique em **Continuar após intervenção manual** na interface. Para emitir de fato, desative o modo de teste antes de iniciar. O executor reinicia o formulário de cada cliente pela `repeat_url`, aguarda os elementos por até 10 segundos e para o lote ao encontrar um erro. A carga inicial das páginas permite até 30 segundos.

Logs são atualizados a cada segundo. O botão **Interromper execução** age entre operações; ele não desfaz uma requisição já enviada. Operações HTTP do Gemini podem demorar até o timeout para devolver o controle.

## Ajustar o roteiro ao portal

O vídeo mostra pixels, não o DOM. Rótulos e nomes acessíveis inferidos podem exigir ajuste. Prefira `label`, `role`, `text` e `placeholder`. `css` e `iframe_css` estão disponíveis para seletores conferidos no portal; a IA é instruída a não inventá-los. Posições visuais ficam registradas em `visual_position`, sem cliques por coordenada.

Se necessário, use o inspetor oficial para conferir seletores:

```powershell
.\.venv\Scripts\python.exe -m playwright codegen "https://URL-DO-PORTAL"
```

Campos essenciais do JSON:

- `initial_url`: página de entrada para login.
- `repeat_url`: página que inicia uma nota nova, acessada para **cada** cliente; os passos devem partir dela.
- `steps`: sequência de ações com IDs únicos, descrição, timestamp e confiança.
- `field`: substituição pelos dados de `cnpj_cliente`, `nome_cliente`, `email_cliente`, `descricao_servico` ou `valor_nota`.
- `literal`: valor constante, somente quando não existe `field`. Constantes fiscais devem ser revisadas para a empresa e o serviço.
- `value_format`: `raw`, `cnpj_mask`, `brl` (1234,56) ou `decimal` (1234.56).
- `mapeamento_campos`: IDs dos passos de cada campo e dos botões de emissão.
- `irreversible`: `true` em cada clique que submete ou confirma emissão. Todos os preenchimentos e verificações devem vir antes do primeiro desses cliques.
- `success_target`: elemento exclusivo de emissão concluída. Deve estar ausente antes do envio e visível depois dele.
- `uncertainties`: pendências que bloqueiam a execução. Resolva-as na revisão.

`fill` preenche; `select` seleciona pelo texto de uma opção em um `<select>` nativo; `click` aciona um elemento; `check` marca checkbox; `wait` aguarda elemento ou até 10 segundos; `assert_value` verifica um input preenchido automaticamente; `manual` pausa para o operador. Não há fallback que selecione arbitrariamente o primeiro elemento quando existem vários resultados.

Para um nome retornado pelo portal a partir do CNPJ, use `assert_value` com `field: "nome_cliente"`, em vez de tentar preencher um campo somente leitura. A comparação é exata e respeita `value_format`; diferenças cadastrais precisam ser conferidas.

## Comprovantes e prevenção de duplicidade

Cada execução cria uma pasta `notas_emitidas/AAAAMMDD_HHMMSS_identificador/` contendo o fluxo aprovado, `relatorio.json` e os prints disponíveis. Prints de teste e erro têm nomes distintos. O print registra a tela; **não substitui XML, PDF/DANFSe ou protocolo oficial**. O aplicativo não baixa esses documentos automaticamente.

`notas_emitidas/historico.sqlite3` registra a tentativa antes do clique de envio. Uma chave combina origem do portal, referência e dados normalizados do cliente:

- `success`: evidência visual encontrada; nova tentativa idêntica é bloqueada.
- `submitting`, `unknown` ou `running`: resultado pendente/incerto; não repetir automaticamente.
- `failed_before_submit`: falha anterior ao envio; a mesma tentativa pode ser refeita.

A prevenção é local e limitada a essa chave; não substitui idempotência do portal. Alterar dados ou referência pode produzir outra chave. Compartilhe o mesmo histórico para reaproveitar a proteção e nunca altere a referência só para contornar uma falha. Se o portal recebeu a solicitação mas a mensagem não apareceu, o status é **resultado incerto**, não “falha de emissão”. Confira a nota no portal antes de qualquer recuperação.

Uma falha ao salvar screenshot não transforma uma emissão confirmada em falha. O lote informa isso no log. Falhas de armazenamento podem impedir relatório/print; o histórico marcado antes da submissão continua bloqueando uma nova tentativa, quando preservado.

Não existe botão para liberar automaticamente casos incertos. A reconciliação depende de verificar o portal. Após uma queda abrupta, `.execution.lock` pode permanecer: primeiro confirme que nenhum processo antigo está executando, confira o portal e o histórico, então remova **somente esse arquivo de trava**. Não apague o histórico para liberar reenvio.

## Teste sem Gemini e sem portal fiscal

Em um terminal, dentro do projeto:

```powershell
python -m http.server 8765 --bind 127.0.0.1 --directory examples
```

Abra o aplicativo, importe `examples/fluxo_demo.json`, confirme o roteiro e utilize `examples/clientes.csv`. O portal local exibe explicitamente que não tem validade fiscal. Depois do teste de preenchimento, também é possível desativar o modo de teste nesse portal fictício para exercitar a confirmação e o print.

Testes automatizados (não usam chave, não enviam vídeo nem emitem nota real):

```powershell
python -m unittest discover -s tests -v
```

Os testes de navegador usam Chromium headless apenas para a verificação automatizada. A interface usa sempre `headless=False`.

## Limites e diagnóstico

- A emissão real exige validar o fluxo no portal específico, incluindo dados fiscais que não constem das cinco colunas. O vídeo sozinho não resolve diferenças de regime, serviço, município ou regras do sistema.
- Esta implementação trabalha com uma aba, formulários HTML e iframe identificado por CSS. Portais com múltiplas abas, diálogos nativos de confirmação, campos em canvas, upload de certificado obrigatório ou desafios adicionais exigem adaptação. Diálogos nativos são dispensados e interrompem a execução; não são aceitos automaticamente.
- Login manual pode usar provedor externo. Depois dele, navegações são limitadas às origens revisadas. Inclua outras origens necessárias na seção avançada.
- Não há monitoramento contínuo do DOM por Gemini durante a execução: ele extrai o fluxo do vídeo; Playwright executa o roteiro revisado. Alterações de layout exigem revisão.
- Timeout após emissão: confira o portal; não presuma que nada aconteceu.
- Erro de autenticação/modelo/cota no Gemini: confira chave, conta, faturamento, disponibilidade dos modelos 2.5 e duração do vídeo. Não existe troca silenciosa de modelo.
- Vídeo rejeitado: confira o codec ou reexporte para MP4 H.264. A extensão do arquivo sozinha não garante codec compatível.
- Playwright sem navegador: execute `python -m playwright install chromium` no ambiente utilizado.
- Conexões externas exigem rede. A aplicação é local; não há autenticação de múltiplos usuários para implantação pública.
- JSONs, prints e histórico podem conter dados de clientes. Guarde a pasta de resultados em local com acesso adequado.

## Organização

```text
app.py                   interface Streamlit e monitoramento de workers
rpa/schema.py            modelos Pydantic e validação do roteiro
rpa/learning.py          prompt, Files API, processamento e JSON do Gemini
rpa/customers.py         CSV/XLSX, normalização e valores monetários
rpa/runner.py            navegador, ações, evidência e screenshots
rpa/journal.py           histórico persistente em SQLite
rpa/jobs.py              fila de eventos, pausa e cancelamento
examples/                portal fictício, fluxo e planilha de exemplo
tests/                   validação, integração simulada e teste de interface
```

## Referências técnicas

- [Google Gen AI SDK para Python](https://googleapis.github.io/python-genai/): `Client`, Files API, `generate_content` e `response_schema`.
- [Compreensão de vídeos no Gemini](https://ai.google.dev/gemini-api/docs/video-understanding): processamento e amostragem dos quadros.
- [Localizadores do Playwright](https://playwright.dev/python/docs/locators): rótulos, roles, texto, strictness e auto-wait.
- [Fragments do Streamlit](https://docs.streamlit.io/develop/api-reference/execution-flow/st.fragment): atualização periódica dos logs sem bloquear a interface.

As versões efetivamente utilizadas na verificação acompanham `VALIDACAO.md`. Não foi feita chamada real ao Gemini nem emissão real sem a chave e a sessão do portal.
