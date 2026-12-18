# MedInteli

Plataforma pessoal de estudos **100% local no PC**, feita para funcionar com baixo consumo de RAM, múltiplos perfis individuais, integração com Telegram (sem baixar vídeos no HD), revisão espaçada, simulados com correção pós-prova e agente de estudos com IA (Google Gemini).

---

## Principais Recursos

- **Múltiplos Perfis Individuais:** cada estudante tem seu próprio perfil, tema, cursos, cronograma, histórico de simulados, sessão do Telegram e chat com o Agente de Estudos.
- **Classificação por Nichos (1 ou mais):** configure cada perfil para **ENEM**, **Vestibular** e/ou **Carreira Militar** (ex.: só ENEM ou ENEM + Vestibular). Os modelos de prova e a aba de Simulados se adaptam automaticamente às classificações do perfil.
- **Questionário Estratégico e Cronograma Sob Demanda:** questionário guiado (1 pergunta por página) mapeando rotina real, concorrência, matérias prioritárias e obstáculos; analisa viabilidade de carga horária até a prova, gera alertas de tempo insuficiente e estima o nível de aprendizado a partir de simulados diagnósticos.
- **Telegram (Nuvem) sem ocupar o HD:** importe canais, grupos ou tópicos inteiros para **Meus Cursos** usando streaming HTTP 206 sob demanda. Faz pareamento automático de videoaulas com PDFs, DOCX, PPTX/slides, planilhas e imagens, preservando o progresso mesmo se você remover e reimportar um curso depois.
- **Player de Aulas Completo:** botões `-15s` / `+15s`, controle de velocidade, modo **Tela Dividida** (vídeo + material lado a lado), ferramentas de escrita/marca-texto/texto sobre o PDF salvas por página, navegação entre aulas com confirmação de conclusão e criação automática de tarefas diárias de revisão/questões ao concluir uma aula.
- **Revisão Espaçada (Curva de Ebbinghaus):** cada aula concluída agenda automaticamente revisões em **Horas depois**, **24h**, **1 semana** e **1 mês**, integradas aos blocos prioritários de erros de simulado.
- **Simulados + Correção de Simulado:**
  - Reconhecimento automático de tempo oficial e número de questões para **ENEM**, **27 vestibulares tradicionais do Brasil** (FUVEST, UNICAMP, UNESP, UERJ, UECE, UFRGS, UFPR, UFSC, UnB, UFU, UEL, UEM, UNEB, UEMA, UPE, FAMERP, FAMEMA, UNIFESP, Santa Casa, Albert Einstein, PUC, Mackenzie) e **10 provas Militares** (EsPCEx, AFA, ITA, IME, EFOMM, Escola Naval, EPCAR, Colégio Naval, ESA, EEAR).
  - Importação de provas por **URL da Internet (PDF)**, **Telegram** ou **Arquivo Local**, com escrita/cálculos direto no PDF e cartão-resposta.
  - O gabarito oficial **só é solicitado após finalizar a prova** (caso você queira corrigir), salvando seu cartão-resposta junto com a **cor da prova/caderno**.
  - Na tela **Correção de Simulado**, importe o gabarito oficial por **URL da internet**, **Telegram**, **arquivo local** (`.pdf`, `.txt`, `.csv`) ou **texto colado**, visualize acertos/erros e classifique as questões erradas com **prioridade** e **tática para não errar mais**, enviando tudo para blocos de revisão e para o cronograma.
- **Agente de Estudos (Gemini):** tira dúvidas com o contexto da aula e da página atual do PDF e pode montar/reagendar seu cronograma automaticamente.
- **Dois Temas Visuais:**
  - **Tema Escuro:** preto profundo, azul-escuro, branco e verde esmeralda.
  - **Tema Claro:** sálvia suave, verde-lima e rosa orquídea.
- **Controle de RAM & Coexistência Local:** cache em memória limitado a 20 MB com liberação automática ao trocar de aula/simulado, indicador de RAM na barra lateral e seleção automática de porta livre caso outro servidor local já esteja rodando na porta `8765`.

---

## Pré-requisitos

- **Python 3.10 ou superior** (recomendado 3.11 ou 3.12)
- **Navegador moderno** (Chrome, Edge, Firefox ou Brave)
- **Opcionais recomendados (Linux/macOS):**
  - `libreoffice` — para renderizar arquivos `.docx`, `.pptx` e planilhas como PDF na tela dividida.
  - `poppler-utils` (`pdftotext`) — para extrair automaticamente gabaritos de arquivos `.pdf` na Correção de Simulado.

No Ubuntu/Debian, você pode instalar os opcionais com:

```bash
sudo apt update && sudo apt install -y libreoffice poppler-utils
```

---

## Instalação Passo a Passo

### 1. Clone o repositório

```bash
git clone https://github.com/SEU_USUARIO/medinteli.git
cd medinteli
```

### 2. Crie e ative o ambiente virtual Python

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
```

### 3. (Opcional) Variáveis de ambiente

Você pode configurar sua chave do Gemini e credenciais do Telegram diretamente pela interface web em cada perfil, ou definir padrões globais copiando o arquivo de exemplo:

```bash
cp .env.example .env
```

---

## Como Executar

**Linux / macOS:**
```bash
./start.sh
```

**Ou diretamente com Python (Linux / macOS / Windows):**
```bash
.venv/bin/python run.py
```

Para escolher uma porta específica (se estiver ocupada, o MedInteli encontra automaticamente a próxima porta livre):

```bash
.venv/bin/python run.py --port 8765
```

Abra o endereço exibido no terminal (padrão: **http://127.0.0.1:8765**).

---

## Como Usar (Guia Rápido)

1. **Crie seu perfil:** informe apelido, escolha **1 ou mais classificações** (`ENEM`, `Vestibular`, `Carreira Militar`), avatar, modelo do agente e (opcionalmente) sua chave da API Gemini.
2. **Responda a Personalização de Estudos:** o questionário guiado calibra sua rotina, matérias prioritárias e nível atual para o Cronograma.
3. **Conecte o Telegram (opcional):**
   - Acesse [my.telegram.org](https://my.telegram.org), entre com seu número e crie um aplicativo em **API development tools** para obter `API_ID` e `API_HASH`.
   - Na aba **Telegram (Nuvem)** do MedInteli, informe `API_ID`, `API_HASH` e seu telefone com DDI (ex.: `+55...`), confirme o código recebido no Telegram e importe canais ou tópicos para **Meus Cursos**.
4. **Configure a IA (opcional):**
   - Gere uma chave gratuita/pessoal em [aistudio.google.com/apikey](https://aistudio.google.com/apikey) e cole em **Configurações do Perfil**.
5. **Gere seu Cronograma:** abra a aba **Cronograma** e clique em **Gerar Sob Demanda** (ou peça ao **Agente de Estudos** para adaptar sua rotina).
6. **Faça Simulados e Corrija:**
   - Na aba **Simulados**, clique em **Importar da Internet (URL)**, **Importar do Telegram** ou **+ Novo Simulado**.
   - Digite o nome da prova (ex.: `FUVEST 2025`, `ENEM Dia 2`, `UERJ EQ`, `EsPCEx`) para o app reconhecer o tempo oficial automaticamente.
   - Resolva no PDF (usando caneta/marca-texto/texto) e marque suas respostas no Cartão-Resposta.
   - Ao finalizar, escolha a **Cor da Prova** e abra a **Correção de Simulado** para importar o gabarito oficial (URL, Telegram, PC ou texto) e transformar seus erros em blocos de revisão com prioridade e tática anti-erro.

---

## Estrutura dos Arquivos do Projeto

| Caminho | Função |
| --- | --- |
| `run.py` | Ponto de entrada do servidor local (ativa `.venv` automaticamente e busca porta livre). |
| `start.sh` | Atalho de inicialização rápida para Linux/macOS. |
| `requirements.txt` | Dependências Python do projeto. |
| `pyproject.toml` | Configuração do `pytest`. |
| `.env.example` | Modelo opcional de variáveis de ambiente (sem credenciais). |
| `.gitignore` | Protege dados pessoais (`data/`, `sessions/`, `.env`, `.venv/`). |
| `app/main.py` | API REST FastAPI, proxy de PDFs, streaming HTTP 206, importação de gabarito e rotas de revisão/simulados. |
| `app/database.py` | Banco SQLite multi-perfil, pareamento de aulas/materiais, revisão Ebbinghaus, simulados e blocos de erro. |
| `app/schemas.py` | Modelos Pydantic de validação de entrada/saída. |
| `app/scheduler.py` | Motor de cronograma sob demanda, diagnóstico estratégico e análise de viabilidade de tempo. |
| `app/telegram_service.py` | Integração Telethon por perfil, listagem de canais/tópicos e streaming sob demanda. |
| `app/material_renderer.py` | Conversão/visualização de PDF, DOCX, PPTX, TXT, imagens e controle de cache LRU de baixa RAM. |
| `app/agent_service.py` | Agente de Estudos com Google Gemini (`google-genai`) e Function Calling + fallback offline. |
| `templates/index.html` | Interface SPA principal (Dashboard, Meus Cursos, Cronograma, Revisão, Simulados, Correção, Telegram, Player). |
| `static/css/style.css` | Estilos completos com suporte ao Tema Escuro e Tema Claro. |
| `static/js/app.js` | Lógica principal de perfis, cursos, player, tela dividida, Telegram e Agente IA. |
| `static/js/extras.js` | Anotações PDF.js, questionário guiado, Revisão Espaçada, Simulados e Correção de Simulado. |
| `tests/test_app.py` | Suíte de testes automatizados (API, streaming, revisões, simulados, correção e controle de RAM). |

---

## Executar os Testes

```bash
.venv/bin/pip install pytest
.venv/bin/pytest -v
```

---

## Privacidade e Segurança

- Todos os seus dados ficam **100% locais no seu computador** dentro das pastas `data/` (SQLite) e `sessions/` (sessão do Telegram).
- O arquivo `.gitignore` já está configurado para **nunca enviar** `data/`, `sessions/`, `.env` ou `.venv/` para o GitHub. Nunca compartilhe esses arquivos nem suas chaves de API publicamente.
