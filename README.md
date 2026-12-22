<p align="center">
  <img src="static/img/logo-legacy.png" alt="Logo Legacy" width="104" style="border-radius:18px;" />
</p>

<h1 align="center">Legacy</h1>

Plataforma pessoal de estudos **100% local no PC**, feita para funcionar com baixo consumo de RAM, múltiplos perfis individuais, banco embutido com **30.800+ questões oficiais brasileiras**, integração com Telegram (sem baixar vídeos no HD), revisão espaçada, simulados com correção pós-prova e agente de estudos com IA (Google Gemini).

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
- **Dois Temas Visuais Exclusivos (Obsidiana Cromada & Platina):**
  - **Tema Escuro (Obsidiana Cromada):** preto profundo (`#080708`), cartões grafite (`#121215`) e prata líquida (`#cbd5e1` → `#f8fafc`).
  - **Tema Claro (Platina & Grafite):** platina suave (`#f4f4f6`), cartões brancos e destaque grafite escuro (`#18181b`).
- **Banco de Questões Embutido (30.800+ questões oficiais):** o acervo (`assets/acervo_questoes_oficial.parquet`) já vem diretamente no projeto e é indexado automaticamente de forma 100% offline na primeira execução — cobrindo 40 bancas brasileiras (4.100+ ENEM, FUVEST, UNICAMP, UERJ, UFRGS, UnB, PAS, UPE, ITA, IME, AFA, EsPCEx, EFOMM, EPCAR, Escola Naval e mais), com painel de filtros por Disciplina, Assuntos Primários/Secundários, Status, Banca/Edição e Dificuldade independente da banca.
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
git clone https://github.com/bentonydev/MedInteli.git
cd MedInteli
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

## Como Atualizar o Legacy (sem perder seus dados)

O próprio Legacy verifica automaticamente o arquivo `version.json` no GitHub e exibe um **aviso de nova versão** no topo da tela (e na barra lateral) mostrando as **principais mudanças** e o tutorial passo a passo. Ao atualizar e reiniciar, cursos importados do Telegram são automaticamente reordenados na ordem original preservando todo o seu progresso.

> **Seus dados nunca são apagados:** seus perfis, cursos, progresso, flashcards, banco de questões, simulados, XP, metas e sessão do Telegram ficam salvos nas pastas locais `data/`, `sessions/` e `.env` (ignoradas pelo Git).

### Opção 1 — Via Git (Recomendado)

1. Pare o servidor local apertando `Ctrl + C` no terminal.
2. Baixe as novidades e atualize as dependências:

**Linux / macOS:**
```bash
git pull origin main
.venv/bin/pip install -r requirements.txt
./start.sh
```

**Windows (PowerShell):**
```powershell
git pull origin main
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

### Opção 2 — Se baixou o ZIP do GitHub (sem Git)

1. Feche o servidor atual (`Ctrl + C`).
2. Baixe o novo ZIP em [github.com/bentonydev/MedInteli](https://github.com/bentonydev/MedInteli) (**Code → Download ZIP**) e extraia.
3. Copie suas pastas antigas `data/`, `sessions/` e o arquivo `.env` (se existir) para a pasta nova.
4. Execute `pip install -r requirements.txt` no ambiente `.venv` e inicie com `./start.sh` (ou `python run.py`).

### Para mantenedores — Como avisar os usuários de uma nova atualização

Sempre que publicar novidades no repositório:
1. Edite o arquivo [`version.json`](version.json) na raiz do projeto, aumente o número em `"version"` (ex.: `"1.5.0"` → `"1.6.0"`), atualize `"released_at"` e liste as mudanças em `"highlights"`.
2. Faça `git add . && git commit -m "v1.6.0: ..." && git push origin main`.
3. Todos os usuários que já utilizam o MedInteli verão automaticamente o banner de atualização com a nova versão, a lista de mudanças e o tutorial de atualização.

---

## Estrutura dos Arquivos do Projeto

| Caminho | Função |
| --- | --- |
| `assets/acervo_questoes_oficial.parquet` | Acervo oficial embutido no projeto com 30.800+ questões brasileiras (40 bancas + 4.100+ ENEM) carregado 100% offline. |
| `version.json` | Versão atual e lista de principais mudanças usada pelo verificador automático de atualizações. |
| `run.py` | Ponto de entrada do servidor local (ativa `.venv` automaticamente e busca porta livre). |
| `start.sh` | Atalho de inicialização rápida para Linux/macOS. |
| `requirements.txt` | Dependências Python do projeto. |
| `pyproject.toml` | Configuração do `pytest`. |
| `.env.example` | Modelo opcional de variáveis de ambiente (sem credenciais). |
| `.gitignore` | Protege dados pessoais (`data/`, `sessions/`, `.env`, `.venv/`). |
| `app/main.py` | API REST FastAPI, verificador de atualizações, proxy de PDFs, streaming HTTP 206, simulados, banco de questões e metas. |
| `app/database.py` | Banco SQLite multi-perfil, cursos, revisão Ebbinghaus, flashcards, simulados, questões, XP/medalhas e metas/hábitos. |
| `app/questions_bank.py` | Acervo curado multi-banca (ENEM, Vestibulares e Militar), gerador do pacote de 5 questões por aula e importadores. |
| `app/flashcards_service.py` | Geração automática de flashcards a partir de PDF, DOCX, PPTX e anotações da aula. |
| `app/course_organizer.py` | Leitura de sumários e organização inteligente de aulas por frentes/tópicos. |
| `app/schemas.py` | Modelos Pydantic de validação de entrada/saída. |
| `app/scheduler.py` | Motor de cronograma sob demanda, diagnóstico estratégico, filtro por concurso e viabilidade de tempo. |
| `app/telegram_service.py` | Integração Telethon por perfil, listagem em ordem original e streaming sob demanda. |
| `app/material_renderer.py` | Conversão/visualização de PDF, DOCX, PPTX, TXT, imagens e controle de cache LRU de baixa RAM. |
| `app/agent_service.py` | Agente de Estudos com Google Gemini (`google-genai`) e Function Calling + fallback offline. |
| `templates/index.html` | Interface SPA principal (Dashboard, Meus Cursos, Banco de Questões, Metas, Cronograma, Revisão, Simulados, Telegram, Player). |
| `static/img/logo-legacy.png` | Logotipo oficial do Legacy (Pégaso Cromado). |
| `static/css/style.css` | Estilos completos com paletas unificadas (Obsidiana Cromada & Platina/Grafite). |
| `static/js/app.js` | Lógica principal de perfis, cursos, player, tela dividida, Telegram e Agente IA. |
| `static/js/extras.js` | Anotações PDF.js, questionário guiado, Revisão Espaçada, Flashcards, Simulados e Correção. |
| `static/js/hub.js` | Banco de Questões, Rascunho, Caderno de Erros, Impressão, Metas & Hábitos, XP/Medalhas e Notificador de Atualizações. |
| `tests/test_app.py` | Suíte de testes automatizados (API, streaming, revisões, simulados, questões, metas, XP, RAM e atualizações). |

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
