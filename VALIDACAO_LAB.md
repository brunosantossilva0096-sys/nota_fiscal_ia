# Verificação da entrega

Verificação local realizada em 3 de dezembro de 2026 (America/Fortaleza).

## Resultado

19 testes automatizados aprovados:

- 8 testes de valores monetários, CSV/XLSX, zeros no CNPJ, linhas inválidas, URLs, schema, ordem de submissão e histórico SQLite.
- 5 testes reais de Chromium contra um servidor HTTP local fictício: emissão demonstrativa com screenshot e bloqueio de duplicidade; modo de teste sem submissão; dois clientes com formulários independentes; evidência de sucesso antiga bloqueada; timeout após submissão classificado como incerto e sem reenvio.
- 4 testes da integração Gemini com respostas simuladas: upload/limpeza, falha no processamento, JSON inválido e serialização efetiva do schema pelo SDK usando transporte HTTP em memória.
- 2 testes de interface com Streamlit AppTest: inicialização, bloqueio sem dados, habilitação após revisão e invalidação da confirmação quando o JSON muda.

## Ambiente utilizado

Windows, Python 3.14.3; google-genai 1.75.0; Playwright 1.65.2; Streamlit 1.68.0; pandas 3.0.3; openpyxl 3.1.5; Pydantic 2.14.3. O navegador Chromium estava instalado. Dependências de teste foram instaladas em ambiente virtual isolado.

## O que ainda depende do seu ambiente

O arquivo de vídeo indicado existe e tem 60.693.111 bytes. Ele não foi enviado ao Google durante a construção do programa. Não houve análise multimodal real, validação da disponibilidade dos modelos na sua conta, login no portal fiscal ou emissão real: isso depende da sua GEMINI_API_KEY, da revisão do fluxo extraído e da sessão autenticada.

Os testes locais não provam que um portal fiscal específico aceite os seletores ou os dados. O roteiro demonstrativo foi escrito manualmente para o portal fictício incluído. A chamada real ao Gemini pode exigir ajustes por limite de contexto, quota, modelo ou qualidade do vídeo.
