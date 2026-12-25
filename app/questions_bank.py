"""Curated multi-level exam archive (ENEM Fácil, Vestibulares Médio, Militar Difícil), importers, and 5-question lesson practice."""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

import httpx

from app import database as db

try:
    from google import genai

    GENAI_AVAILABLE = True
except ImportError:  # pragma: no cover
    GENAI_AVAILABLE = False
    genai = None  # type: ignore[assignment]


# Crisp vector SVG diagrams for Physics & Geometry questions (always sharp when zoomed!)
SVG_TOWER_SHADOW = """<svg viewBox="0 0 420 170" xmlns="http://www.w3.org/2000/svg" style="background:#f8fafc;border-radius:10px;width:100%;max-width:540px;">
  <rect x="0" y="138" width="420" height="14" fill="#cbd5e1" stroke="#334155" stroke-width="1.5"/>
  <rect x="28" y="28" width="40" height="110" fill="#e2e8f0" stroke="#1e293b" stroke-width="2"/>
  <rect x="38" y="42" width="12" height="16" fill="#fff" stroke="#334155" stroke-width="1.2"/>
  <rect x="38" y="68" width="12" height="16" fill="#fff" stroke="#334155" stroke-width="1.2"/>
  <rect x="38" y="96" width="12" height="16" fill="#fff" stroke="#334155" stroke-width="1.2"/>
  <polygon points="68,28 248,138 68,138" fill="#64748b" fill-opacity="0.45" stroke="#0f172a" stroke-width="2"/>
  <rect x="68" y="128" width="10" height="10" fill="none" stroke="#0f172a" stroke-width="1.5"/>
  <polygon points="295,102 355,138 295,138" fill="#64748b" fill-opacity="0.45" stroke="#0f172a" stroke-width="2"/>
  <rect x="295" y="128" width="10" height="10" fill="none" stroke="#0f172a" stroke-width="1.5"/>
  <line x1="295" y1="102" x2="295" y2="138" stroke="#0f172a" stroke-width="2.5"/>
  <text x="16" y="88" font-size="13" font-family="sans-serif" fill="#0f172a" transform="rotate(-90 16,88)">torre (H)</text>
  <text x="144" y="164" font-size="13" font-weight="700" font-family="sans-serif" fill="#0f172a">30 m</text>
  <text x="313" y="164" font-size="13" font-weight="700" font-family="sans-serif" fill="#0f172a">2 m</text>
  <text x="275" y="124" font-size="12" font-weight="700" font-family="sans-serif" fill="#0f172a">1 m</text>
  <rect x="278" y="68" width="54" height="22" rx="4" fill="#e2e8f0" stroke="#334155"/>
  <text x="288" y="83" font-size="12" font-weight="700" font-family="sans-serif" fill="#0f172a">haste</text>
</svg>"""

SVG_INCLINED_PLANE = """<svg viewBox="0 0 420 175" xmlns="http://www.w3.org/2000/svg" style="background:#f8fafc;border-radius:10px;width:100%;max-width:540px;">
  <polygon points="45,148 365,148 365,38" fill="#e2e8f0" stroke="#1e293b" stroke-width="2"/>
  <g transform="translate(205,93) rotate(-19)">
    <rect x="-26" y="-22" width="52" height="28" rx="3" fill="#10b981" fill-opacity="0.28" stroke="#065f46" stroke-width="2"/>
    <text x="-10" y="-4" font-size="13" font-weight="700" font-family="sans-serif" fill="#064e3b">m</text>
    <line x1="-26" y1="-8" x2="-74" y2="-8" stroke="#dc2626" stroke-width="2.2"/>
    <polygon points="-78,-8 -68,-13 -68,-3" fill="#dc2626"/>
    <text x="-80" y="-16" font-size="12" font-weight="700" font-family="sans-serif" fill="#dc2626">P·sen(30°)</text>
  </g>
  <path d="M 95 148 A 50 50 0 0 0 90 132" fill="none" stroke="#0f172a" stroke-width="1.8"/>
  <text x="102" y="143" font-size="13" font-weight="700" font-family="sans-serif" fill="#0f172a">30°</text>
  <text x="275" y="166" font-size="12" font-family="sans-serif" fill="#334155">g = 10 m/s² • sem atrito</text>
</svg>"""

SVG_CIRCUIT_MIXED = """<svg viewBox="0 0 420 165" xmlns="http://www.w3.org/2000/svg" style="background:#f8fafc;border-radius:10px;width:100%;max-width:540px;">
  <line x1="50" y1="35" x2="145" y2="35" stroke="#0f172a" stroke-width="2.2"/>
  <rect x="145" y="25" width="54" height="20" fill="#fef3c7" stroke="#b45309" stroke-width="2"/>
  <text x="158" y="39" font-size="12" font-weight="700" fill="#78350f">R₁=4Ω</text>
  <line x1="199" y1="35" x2="255" y2="35" stroke="#0f172a" stroke-width="2.2"/>
  <line x1="255" y1="18" x2="255" y2="62" stroke="#0f172a" stroke-width="2.2"/>
  <line x1="255" y1="18" x2="280" y2="18" stroke="#0f172a" stroke-width="2.2"/>
  <rect x="280" y="8" width="54" height="20" fill="#dbeafe" stroke="#1d4ed8" stroke-width="2"/>
  <text x="291" y="22" font-size="12" font-weight="700" fill="#1e3a8a">R₂=6Ω</text>
  <line x1="334" y1="18" x2="365" y2="18" stroke="#0f172a" stroke-width="2.2"/>
  <line x1="255" y1="62" x2="280" y2="62" stroke="#0f172a" stroke-width="2.2"/>
  <rect x="280" y="52" width="54" height="20" fill="#dbeafe" stroke="#1d4ed8" stroke-width="2"/>
  <text x="291" y="66" font-size="12" font-weight="700" fill="#1e3a8a">R₃=3Ω</text>
  <line x1="334" y1="62" x2="365" y2="62" stroke="#0f172a" stroke-width="2.2"/>
  <line x1="365" y1="18" x2="365" y2="132" stroke="#0f172a" stroke-width="2.2"/>
  <line x1="50" y1="132" x2="365" y2="132" stroke="#0f172a" stroke-width="2.2"/>
  <line x1="50" y1="35" x2="50" y2="75" stroke="#0f172a" stroke-width="2.2"/>
  <line x1="36" y1="75" x2="64" y2="75" stroke="#0f172a" stroke-width="3"/>
  <line x1="43" y1="86" x2="57" y2="86" stroke="#0f172a" stroke-width="2"/>
  <line x1="50" y1="86" x2="50" y2="132" stroke="#0f172a" stroke-width="2.2"/>
  <text x="66" y="88" font-size="13" font-weight="700" fill="#0f172a">U = 24 V</text>
</svg>"""


SEED_QUESTIONS: list[dict[str, Any]] = [
    # ================= FÁCIL (ENEM) =================
    {
        "code": "EN2024-F01",
        "exam_name": "ENEM",
        "exam_year": 2024,
        "exam_category": "enem",
        "difficulty": "facil",
        "subject": "Física",
        "topic": "Mecânica — Cinemática",
        "statement": "Um automóvel percorre uma rodovia retilínea de 180 km em 2 horas e 30 minutos para entregar vacinas em uma cidade vizinha. Qual foi a velocidade escalar média desenvolvida pelo automóvel nesse percurso?",
        "options": {"A": "60 km/h", "B": "72 km/h", "C": "80 km/h", "D": "90 km/h", "E": "108 km/h"},
        "correct_option": "B",
        "bizu_solution": "Bizu: 2h30 = 2,5 h. Faça Vm = ΔS / Δt = 180 / 2,5. Dobre cima e baixo: 360 / 5 = 72 km/h!",
        "detailed_solution": "1) Converta o tempo para horas decimais: 30 min = 0,5 h, logo Δt = 2,5 h.\n2) Aplique a definição de velocidade escalar média: Vm = ΔS / Δt = 180 / 2,5.\n3) Multiplicando numerador e denominador por 2 para facilitar a conta mental: 360 / 5 = 72 km/h.\nGabarito: B.",
    },
    {
        "code": "EN2023-F02",
        "exam_name": "ENEM",
        "exam_year": 2023,
        "exam_category": "enem",
        "difficulty": "facil",
        "subject": "Física",
        "topic": "Ondulatória",
        "statement": "Uma emissora de rádio transmite suas ondas eletromagnéticas com frequência de 100 MHz (1,0 × 10⁸ Hz). Sabendo que a velocidade da luz no vácuo é de 3,0 × 10⁸ m/s, qual é o comprimento de onda dessa transmissão?",
        "options": {"A": "0,3 m", "B": "1,5 m", "C": "3,0 m", "D": "30 m", "E": "300 m"},
        "correct_option": "C",
        "bizu_solution": "Bizu: 'Vem Lamber Ferida' → v = λ · f. Como as potências de 10⁸ se cancelam, sobra λ = 3 / 1 = 3,0 m!",
        "detailed_solution": "1) Pela equação fundamental da ondulatória: v = λ · f.\n2) Substituindo os valores: 3,0 × 10⁸ = λ · (1,0 × 10⁸).\n3) Dividindo ambos os lados por 10⁸: λ = 3,0 m.\nGabarito: C.",
    },
    {
        "code": "EN2024-F03",
        "exam_name": "ENEM",
        "exam_year": 2024,
        "exam_category": "enem",
        "difficulty": "facil",
        "subject": "Física",
        "topic": "Eletromagnetismo — Eletrodinâmica",
        "statement": "Um chuveiro elétrico de potência 5.500 W é ligado diariamente durante 12 minutos por uma família. Considerando um mês de 30 dias e a tarifa de energia a R$ 0,80 por kWh, qual o gasto mensal com esse chuveiro?",
        "options": {"A": "R$ 16,50", "B": "R$ 22,00", "C": "R$ 26,40", "D": "R$ 33,00", "E": "R$ 44,00"},
        "correct_option": "C",
        "bizu_solution": "Bizu: 12 min/dia × 30 dias = 360 min = 6 horas no mês. Energia = 5,5 kW × 6 h = 33 kWh. Custo = 33 × 0,80 = R$ 26,40.",
        "detailed_solution": "1) Converta a potência para kW: 5.500 W = 5,5 kW.\n2) Calcule o tempo total mensal em horas: 12 min × 30 = 360 min = 6 horas.\n3) Energia consumida: E = P · Δt = 5,5 kW × 6 h = 33 kWh.\n4) Valor em reais: 33 × 0,80 = R$ 26,40.\nGabarito: C.",
    },
    {
        "code": "EN2023-M01",
        "exam_name": "ENEM",
        "exam_year": 2023,
        "exam_category": "enem",
        "difficulty": "facil",
        "subject": "Matemática",
        "topic": "Porcentagem e Razão",
        "statement": "Um curso preparatório custava R$ 400,00. Durante uma campanha promocional, recebeu um desconto de 25% e, no mês seguinte, sofreu um reajuste de 20% sobre o valor promocional. Qual passou a ser o preço final do curso?",
        "options": {"A": "R$ 340,00", "B": "R$ 360,00", "C": "R$ 380,00", "D": "R$ 390,00", "E": "R$ 400,00"},
        "correct_option": "B",
        "bizu_solution": "Bizu: Nunca some porcentagens! Use fatores: 400 × 0,75 = 300; depois 300 × 1,20 = R$ 360,00.",
        "detailed_solution": "1) Desconto de 25% equivale a multiplicar por (1 − 0,25) = 0,75 → 400 × 0,75 = R$ 300,00.\n2) Aumento de 20% sobre o novo preço equivale a multiplicar por 1,20 → 300 × 1,20 = R$ 360,00.\nGabarito: B.",
    },
    {
        "code": "EN2022-M02",
        "exam_name": "ENEM",
        "exam_year": 2022,
        "exam_category": "enem",
        "difficulty": "facil",
        "subject": "Matemática",
        "topic": "Estatística — Média e Mediana",
        "statement": "As notas de um estudante em cinco simulados consecutivos foram: 640, 720, 680, 790 e 720. Qual é a mediana dessas pontuações?",
        "options": {"A": "680", "B": "700", "C": "710", "D": "720", "E": "790"},
        "correct_option": "D",
        "bizu_solution": "Bizu: SEMPRE ordene primeiro! 640, 680, [720], 720, 790 → o termo central (3º) é 720.",
        "detailed_solution": "1) Coloque os valores em ordem crescente: 640, 680, 720, 720, 790.\n2) Como há 5 valores (quantidade ímpar), a mediana é exatamente o termo central (posição (5+1)/2 = 3ª posição).\n3) O 3º valor é 720.\nGabarito: D.",
    },
    {
        "code": "EN2024-Q01",
        "exam_name": "ENEM",
        "exam_year": 2024,
        "exam_category": "enem",
        "difficulty": "facil",
        "subject": "Química",
        "topic": "Ácidos, Bases e pH",
        "statement": "Para corrigir a acidez excessiva de um solo agrícola com pH igual a 4,5, um agrônomo recomenda a técnica de calagem, que consiste na adição de calcário (rico em CaCO₃). Qual é o papel químico do carbonato de cálcio nesse processo?",
        "options": {
            "A": "Aumentar a concentração de íons H⁺ no solo.",
            "B": "Atuar como sal de caráter básico, neutralizando o excesso de H⁺ e elevando o pH.",
            "C": "Oxidar a matéria orgânica liberando ácido sulfúrico.",
            "D": "Reduzir o pH do solo para valores próximos de 2,0.",
            "E": "Precipitar todo o nitrogênio atmosférico em forma de gás.",
        },
        "correct_option": "B",
        "bizu_solution": "Bizu: Solo ácido (pH baixo) → precisa de BASE para subir o pH! CaCO₃ (calcário) tem caráter básico (hidrólise básica do CO₃²⁻).",
        "detailed_solution": "1) Solos ácidos apresentam excesso de íons H⁺ (pH < 7).\n2) O carbonato de cálcio (CaCO₃) é um sal derivado de base forte (Ca(OH)₂) e ácido fraco (H₂CO₃), conferindo caráter básico ao reagir com a água e neutralizar o H⁺.\n3) Com a neutralização, o pH sobe para a faixa ideal de absorção de nutrientes (entre 6,0 e 6,5).\nGabarito: B.",
    },
    {
        "code": "EN2023-B01",
        "exam_name": "ENEM",
        "exam_year": 2023,
        "exam_category": "enem",
        "difficulty": "facil",
        "subject": "Biologia",
        "topic": "Ecologia — Eutrofização",
        "statement": "O despejo contínuo de esgoto doméstico sem tratamento em um lago provocou intensa proliferação de algas na superfície (floração), seguida pela morte em massa de peixes. A causa direta da morte dos peixes nesse fenômeno é:",
        "options": {
            "A": "O aumento súbito de oxigênio dissolvido durante a noite.",
            "B": "A redução drástica do oxigênio dissolvido devido à proliferação de bactérias aeróbicas decompositoras.",
            "C": "A elevação da salinidade da água causada pela fotossíntese.",
            "D": "A diminuição da temperatura da água superficial.",
            "E": "O bloqueio total da absorção de gás carbônico pelas algas.",
        },
        "correct_option": "B",
        "bizu_solution": "Bizu da Eutrofização: +Nutrientes (N/P) → +Algas → bloqueia luz → algas morrem → +Bactérias aeróbicas consomem o O₂ → peixes morrem asfixiados!",
        "detailed_solution": "1) O excesso de matéria orgânica e fosfatos/nitratos provoca eutrofização (proliferação de algas na lâmina d'água).\n2) A camada densa impede a entrada de luz, causando morte de organismos fotossintetizantes no fundo.\n3) Bactérias aeróbicas se multiplicam para decompor essa matéria orgânica, consumindo rapidamente o O₂ dissolvido (elevando a DBO) e provocando a morte dos peixes por anoxia.\nGabarito: B.",
    },
    {
        "code": "EN2024-ART01",
        "exam_name": "ENEM",
        "exam_year": 2024,
        "exam_category": "enem",
        "difficulty": "facil",
        "subject": "Artes",
        "topic": "Vanguardas e Arte Moderna",
        "subtopic": "Modernismo Brasileiro e Vanguardas",
        "statement": "Na Semana de Arte Moderna de 1922, artistas como Tarsila do Amaral, Anita Malfatti e Oswald de Andrade propuseram uma ruptura com o academicismo europeu. Qual característica sintetiza o projeto estético do movimento antropofágico nas artes brasileiras?",
        "options": {
            "A": "A cópia fiel e rigorosa das proporções clássicas greco-romanas.",
            "B": "A assimilação crítica de influências estrangeiras para recriar uma arte genuinamente brasileira.",
            "C": "A proibição de qualquer diálogo com as vanguardas europeias do século XX.",
            "D": "O retorno exclusivo à pintura religiosa barroca do século XVII.",
            "E": "A substituição total da pintura pela fotografia documental.",
        },
        "correct_option": "B",
        "bizu_solution": "Antropofagia = 'deglutir' criticamente as vanguardas europeias (cubismo, surrealismo) e transformá-las em arte com identidade brasileira (como no quadro Abaporu, de Tarsila do Amaral).",
        "detailed_solution": "O Manifesto Antropófago (1928) e a fase antropofágica da pintura de Tarsila do Amaral propõem devorar simbolicamente as técnicas das vanguardas europeias sem subserviência, fundindo-as às raízes indígenas, africanas e populares para criar uma estética brasileira autêntica. Por isso, a alternativa correta é B.",
    },
    {
        "code": "EN2023-LIT01",
        "exam_name": "ENEM",
        "exam_year": 2023,
        "exam_category": "enem",
        "difficulty": "medio",
        "subject": "Literatura",
        "topic": "Escolas Literárias",
        "subtopic": "Realismo, Naturalismo e Parnasianismo",
        "statement": "Em 'Memórias Póstumas de Brás Cubas' e 'Dom Casmurro', Machado de Assis consolidou o Realismo brasileiro ao romper com a idealização romântica. Qual recurso narrativo é marca registrada dessa fase machadiana?",
        "options": {
            "A": "Heróis idealizados, natureza exuberante e nacionalismo ufanista.",
            "B": "Narrador em primeira pessoa irônico, metalinguagem e aprofundamento psicológico das hipocrisias sociais.",
            "C": "Linguagem exclusivamente regionalista voltada à vida sertaneja.",
            "D": "Versos alexandrinos perfeitos focados apenas na descrição objetiva de objetos.",
            "E": "Narrativa linear em terceira pessoa sem qualquer intervenção sobre o ato de escrever.",
        },
        "correct_option": "B",
        "bizu_solution": "Fase Realista de Machado de Assis = ironia fina, metalinguagem (diálogo direto com o leitor), narrador não confiável (Brás Cubas / Bentinho) e crítica mordaz à elite escravocrata.",
        "detailed_solution": "Na fase realista inaugurada em 1881 com 'Memórias Póstumas de Brás Cubas', Machado de Assis abandona o sentimentalismo idealizado do Romantismo e adota narradores em primeira pessoa irônicos e parciais, que dialogam com o leitor (metalinguagem) e expõem as contradições morais e psicológicas da sociedade carioca do Segundo Reinado. Gabarito: B.",
    },
    {
        "code": "EN2024-FIL01",
        "exam_name": "ENEM",
        "exam_year": 2024,
        "exam_category": "enem",
        "difficulty": "medio",
        "subject": "Filosofia",
        "topic": "Filosofia Moderna e Contemporânea",
        "subtopic": "Epistemologia e Ética",
        "statement": "Na ética de Immanuel Kant, o imperativo categórico funciona como critério racional universal para avaliar a moralidade de uma ação. Segundo essa formulação, uma ação é moralmente válida quando:",
        "options": {
            "A": "Gera o máximo de prazer imediato para quem a pratica.",
            "B": "É realizada por dever e sua máxima pode ser universalizada como lei para todos os seres racionais.",
            "C": "Obedece apenas aos costumes tradicionais de uma época específica.",
            "D": "Evita qualquer punição legal imposta pelo Estado.",
            "E": "Resulta em vantagem material ou reconhecimento social.",
        },
        "correct_option": "B",
        "bizu_solution": "Ética deontológica de Kant = agir POR DEVER (autonomia da razão), nunca por interesse ou medo, seguindo uma máxima que possa valer como lei universal (imperativo categórico).",
        "detailed_solution": "Para Kant, a moralidade não depende das consequências nem de interesses pessoais (imperativos hipotéticos), mas da intenção guiada pela razão autônoma. O imperativo categórico determina: 'Age apenas segundo uma máxima tal que possas ao mesmo tempo querer que ela se torne lei universal', tratando a humanidade sempre como fim e nunca apenas como meio. Gabarito: B.",
    },
    {
        "code": "EN2023-SOC01",
        "exam_name": "ENEM",
        "exam_year": 2023,
        "exam_category": "enem",
        "difficulty": "facil",
        "subject": "Sociologia",
        "topic": "Teoria Sociológica",
        "subtopic": "Clássicos da Sociologia",
        "statement": "Para Émile Durkheim, o objeto específico de estudo da Sociologia são os fatos sociais. Quais três características definem rigorosamente um fato social na teoria durkheimiana?",
        "options": {
            "A": "Subjetividade, improviso individual e herança biológica.",
            "B": "Coercitividade, exterioridade e generalidade.",
            "C": "Luta de classes, mais-valia e alienação do trabalho.",
            "D": "Ação afetiva, carisma e desencantamento do mundo.",
            "E": "Espontaneidade, isolamento e ausência de sanções.",
        },
        "correct_option": "B",
        "bizu_solution": "Fato Social em Durkheim = 'C-E-G': Coercitivo (impõe-se com sanções), Exterior (existe fora da consciência individual) e Geral (repete-se na coletividade).",
        "detailed_solution": "Na obra 'As Regras do Método Sociológico', Émile Durkheim define os fatos sociais como maneiras de agir, pensar e sentir exteriores ao indivíduo (existem antes e independentemente dele), dotadas de poder de coerção (impõem-se por sanções legais ou morais) e gerais (comuns à média da sociedade). Gabarito: B.",
    },
    {
        "code": "EN2023-L01",
        "exam_name": "ENEM",
        "exam_year": 2023,
        "exam_category": "enem",
        "difficulty": "facil",
        "subject": "Linguagens e Interpretação",
        "topic": "Funções da Linguagem",
        "statement": "Em uma campanha publicitária de vacinação, lê-se a frase: 'Vacine-se hoje mesmo! Proteja quem você ama e procure o posto de saúde mais próximo.' A função da linguagem predominante nesse enunciado é a:",
        "options": {
            "A": "Metalinguística, pois explica o código linguístico.",
            "B": "Fática, pois testa o canal de comunicação.",
            "C": "Conativa (apelativa), pois busca convencer e orientar o comportamento do receptor.",
            "D": "Emotiva, pois expressa sentimentos íntimos do emissor.",
            "E": "Poética, pois prioriza rimas e sonoridade.",
        },
        "correct_option": "C",
        "bizu_solution": "Bizu: Verbos no imperativo ('Vacine-se', 'Proteja', 'procure') + foco no leitor/consumidor = Função Conativa (Apelativa)!",
        "detailed_solution": "1) A função conativa (ou apelativa) centra-se no receptor da mensagem, com o objetivo de persuadir ou induzir uma ação.\n2) É marcada pelo uso de verbos no modo imperativo e pronomes de tratamento voltados ao interlocutor ('você').\nGabarito: C.",
    },
    {
        "code": "EN2023-H01",
        "exam_name": "ENEM",
        "exam_year": 2023,
        "exam_category": "enem",
        "difficulty": "facil",
        "subject": "História",
        "topic": "Era Vargas",
        "statement": "Durante o Estado Novo (1937–1945), o governo de Getúlio Vargas criou o Departamento de Imprensa e Propaganda (DIP). A principal finalidade desse órgão era:",
        "options": {
            "A": "Garantir liberdade irrestrita de imprensa aos jornais de oposição.",
            "B": "Promover o culto à imagem do presidente e exercer censura sobre meios de comunicação e cultura.",
            "C": "Organizar eleições diretas para governadores estaduais.",
            "D": "Privatizar emissoras de rádio estrangeiras no Brasil.",
            "E": "Substituir o Congresso Nacional na elaboração das leis trabalhistas.",
        },
        "correct_option": "B",
        "bizu_solution": "Bizu: DIP = Dupla função no Estado Novo → Censura (calar críticos) + Propaganda (exaltar Vargas como 'Pai dos Pobres').",
        "detailed_solution": "1) O DIP foi instituído em 1939 sob a ditadura do Estado Novo.\n2) Controlava rádio ('Hora do Brasil'), cinema, teatro e jornais, censurando opositores e difundindo propaganda estatal para construir legitimidade popular ao regime.\nGabarito: B.",
    },
    {
        "code": "EN2024-G01",
        "exam_name": "ENEM",
        "exam_year": 2024,
        "exam_category": "enem",
        "difficulty": "facil",
        "subject": "Geografia",
        "topic": "Climatologia — Ilhas de Calor",
        "statement": "Em grandes metrópoles brasileiras, registra-se frequentemente temperatura até 4 °C maior nas regiões centrais em comparação às áreas periféricas arborizadas. Esse fenômeno climático urbano é conhecido como:",
        "options": {
            "A": "Inversão térmica",
            "B": "Efeito Coriolis",
            "C": "Ilha de calor",
            "D": "Chuva orográfica",
            "E": "El Niño",
        },
        "correct_option": "C",
        "bizu_solution": "Bizu: Centro asfaltado/concretado mais quente que a periferia verde = Ilha de Calor (menor albedo + menos vegetação + retenção de calor).",
        "detailed_solution": "1) A substituição de cobertura vegetal por asfalto e concreto aumenta a absorção de radiação solar e reduz a evapotranspiração.\n2) Somada à verticalização que dificulta a circulação de ventos e ao calor de veículos/indústrias, forma-se uma 'ilha de calor' nas zonas centrais urbanas.\nGabarito: C.",
    },

    # ================= MÉDIO (VESTIBULARES TRADICIONAIS) =================
    {
        "code": "FUV2024-F01",
        "exam_name": "FUVEST",
        "exam_year": 2024,
        "exam_category": "vestibular",
        "difficulty": "medio",
        "subject": "Física",
        "topic": "Mecânica — Dinâmica",
        "statement": "Um bloco de massa m = 4 kg é abandonado a partir do repouso no topo de um plano inclinado perfeitamente liso (sem atrito) que forma um ângulo de 30° com a horizontal, conforme ilustra a figura. Adotando g = 10 m/s² e sen(30°) = 0,5, qual será a velocidade do bloco após percorrer 10 metros descendo o plano?",
        "image_svg": SVG_INCLINED_PLANE,
        "options": {"A": "5 m/s", "B": "8 m/s", "C": "10 m/s", "D": "14 m/s", "E": "20 m/s"},
        "correct_option": "C",
        "bizu_solution": "Bizu: Sem atrito no plano inclinado → a = g·sen(θ) = 10·0,5 = 5 m/s² (independe da massa!). Torricelli: v² = 0 + 2·5·10 = 100 → v = 10 m/s!",
        "detailed_solution": "1) Decompondo o peso na direção paralela ao plano: Px = m·g·sen(30°).\n2) Pela 2ª Lei de Newton (sem atrito): m·a = m·g·sen(30°) → a = g·sen(30°) = 10 × 0,5 = 5 m/s².\n3) Aplicando a Equação de Torricelli com v₀ = 0 e ΔS = 10 m: v² = v₀² + 2·a·ΔS = 0 + 2·5·10 = 100 → v = √100 = 10 m/s.\nGabarito: C.",
    },
    {
        "code": "UNI2024-F02",
        "exam_name": "UNICAMP",
        "exam_year": 2024,
        "exam_category": "vestibular",
        "difficulty": "medio",
        "subject": "Física",
        "topic": "Eletromagnetismo — Circuitos Elétricos",
        "statement": "No circuito misto representado na figura, uma fonte ideal de 24 V alimenta o resistor R₁ = 4 Ω em série com a associação em paralelo de R₂ = 6 Ω e R₃ = 3 Ω. Qual é a intensidade da corrente elétrica total fornecida pela fonte?",
        "image_svg": SVG_CIRCUIT_MIXED,
        "options": {"A": "2,0 A", "B": "3,0 A", "C": "4,0 A", "D": "6,0 A", "E": "8,0 A"},
        "correct_option": "C",
        "bizu_solution": "Bizu: Paralelo de 6 Ω e 3 Ω → 'produto pela soma' = (6×3)/(6+3) = 18/9 = 2 Ω. Em série com 4 Ω → Req = 6 Ω. Logo i = U/Req = 24/6 = 4,0 A!",
        "detailed_solution": "1) Resolva primeiro a associação em paralelo (R₂ || R₃): Rp = (R₂ · R₃) / (R₂ + R₃) = (6 · 3) / (6 + 3) = 18 / 9 = 2 Ω.\n2) Agora some com o resistor em série R₁: Req = R₁ + Rp = 4 + 2 = 6 Ω.\n3) Pela 1ª Lei de Ohm: U = Req · i → 24 = 6 · i → i = 4,0 A.\nGabarito: C.",
    },
    {
        "code": "UNE2023-M01",
        "exam_name": "UNESP",
        "exam_year": 2023,
        "exam_category": "vestibular",
        "difficulty": "medio",
        "subject": "Matemática",
        "topic": "Logaritmos e Funções",
        "statement": "Uma colônia de bactérias dobra sua população a cada 3 horas. Sabendo que log₁₀(2) ≈ 0,30 e log₁₀(5) ≈ 0,70, após quantas horas a população inicial terá se multiplicado por 10?",
        "options": {"A": "6 horas", "B": "8 horas", "C": "9 horas", "D": "10 horas", "E": "12 horas"},
        "correct_option": "D",
        "bizu_solution": "Bizu: 2^(t/3) = 10 → aplica log₁₀: (t/3)·0,30 = 1 → t/3 = 10/3 → t = 10 horas!",
        "detailed_solution": "1) A lei de crescimento é N(t) = N₀ · 2^(t/3).\n2) Queremos N(t) = 10·N₀, logo 2^(t/3) = 10.\n3) Aplicando log₁₀ dos dois lados: (t/3)·log₁₀(2) = log₁₀(10) → (t/3)·0,30 = 1.\n4) Resolvendo: 0,10·t = 1 → t = 10 horas.\nGabarito: D.",
    },
    {
        "code": "UECE2024-M02",
        "exam_name": "UECE",
        "exam_year": 2024,
        "exam_category": "vestibular",
        "difficulty": "medio",
        "subject": "Matemática",
        "topic": "Análise Combinatória",
        "statement": "Quantos anagramas distintos podem ser formados com todas as letras da palavra ESTUDO de modo que as vogais permaneçam sempre juntas em qualquer ordem?",
        "options": {"A": "72", "B": "120", "C": "144", "D": "240", "E": "720"},
        "correct_option": "C",
        "bizu_solution": "Bizu do 'Bloco': Amarre as 3 vogais (E, U, O) num único bloco! Ficam 4 elementos para permutar (bloco + S, T, D) → 4! = 24. Depois permute dentro do bloco: 3! = 6. Total = 24 × 6 = 144!",
        "detailed_solution": "1) A palavra ESTUDO tem 6 letras distintas: 3 vogais (E, U, O) e 3 consoantes (S, T, D).\n2) Agrupando as 3 vogais em um único bloco [EUO], passamos a ter 4 elementos: [EUO], S, T, D.\n3) O número de permutações desses 4 elementos é P₄ = 4! = 24.\n4) As 3 vogais dentro do bloco podem permutar entre si de P₃ = 3! = 6 formas.\n5) Pelo Princípio Fundamental da Contagem: 24 × 6 = 144 anagramas.\nGabarito: C.",
    },
    {
        "code": "FUV2023-Q01",
        "exam_name": "FUVEST",
        "exam_year": 2023,
        "exam_category": "vestibular",
        "difficulty": "medio",
        "subject": "Química",
        "topic": "Físico-Química — Equilíbrio Químico",
        "statement": "Na síntese da amônia (processo Haber-Bosch): N₂(g) + 3 H₂(g) ⇌ 2 NH₃(g), com ΔH = −92 kJ/mol. Segundo o Princípio de Le Chatelier, quais alterações favorecem simultaneamente o deslocamento do equilíbrio para aumentar a produção de NH₃?",
        "options": {
            "A": "Aumentar a temperatura e diminuir a pressão.",
            "B": "Diminuir a temperatura e aumentar a pressão.",
            "C": "Aumentar a temperatura e adicionar um catalisador.",
            "D": "Diminuir a pressão e remover H₂ do reator.",
            "E": "Manter pressão baixa e aquecer o sistema.",
        },
        "correct_option": "B",
        "bizu_solution": "Bizu: ΔH < 0 (exotérmica) → ESFRIAR favorece a ida! Pressão alta → vai pro lado de MENOR volume gasoso (4 mols → 2 mols). Logo: ↓T e ↑P!",
        "detailed_solution": "1) Como ΔH = −92 kJ/mol < 0, a reação direta é exotérmica (libera calor); logo, diminuir a temperatura desloca o equilíbrio no sentido direto para repor calor.\n2) Nos reagentes há 1 + 3 = 4 mols de gás, e nos produtos há 2 mols de gás; aumentar a pressão desloca o equilíbrio para o lado de menor número de mols gasosos (produtos).\n3) Obs.: catalisadores apenas aceleram a velocidade para atingir o equilíbrio, sem deslocá-lo.\nGabarito: B.",
    },
    {
        "code": "UERJ2024-B01",
        "exam_name": "UERJ",
        "exam_year": 2024,
        "exam_category": "vestibular",
        "difficulty": "medio",
        "subject": "Biologia",
        "topic": "Genética — Herança Autossômica",
        "statement": "Um casal fenotipicamente normal para uma doença autossômica recessiva teve seu primeiro filho afetado pela condição. Qual é a probabilidade de o segundo filho desse casal nascer menino e também afetado pela mesma doença?",
        "options": {"A": "1/2", "B": "1/4", "C": "1/8", "D": "3/8", "E": "1/16"},
        "correct_option": "C",
        "bizu_solution": "Bizu: Pais normais + filho afetado = pais heterozigotos (Aa × Aa)! Chance de afetado (aa) = 1/4. Chance de ser menino = 1/2. Regra do 'E' (multiplica): 1/4 × 1/2 = 1/8!",
        "detailed_solution": "1) Como a condição é autossômica recessiva (aa) e os pais são normais com um filho afetado, ambos os pais obrigatoriamente possuem genótipo heterozigoto (Aa).\n2) No cruzamento Aa × Aa (AA, Aa, Aa, aa), a probabilidade de nascer uma criança afetada (aa) é 1/4.\n3) A probabilidade de nascer do sexo masculino é 1/2.\n4) Eventos independentes: P = (1/4) × (1/2) = 1/8.\nGabarito: C.",
    },
    {
        "code": "FUV2024-R01",
        "exam_name": "FUVEST",
        "exam_year": 2024,
        "exam_category": "vestibular",
        "difficulty": "medio",
        "subject": "Linguagens e Interpretação",
        "topic": "Sintaxe e Coesão",
        "statement": "No período 'Embora os investimentos em inteligência artificial tenham crescido exponencialmente, a desigualdade no acesso à educação básica persiste no país', a oração iniciada por 'Embora' estabelece relação semântica de:",
        "options": {
            "A": "Consequência lógica.",
            "B": "Concessão (oposição que não anula o fato principal).",
            "C": "Condição indispensável.",
            "D": "Finalidade ou propósito.",
            "E": "Proporcionalidade direta.",
        },
        "correct_option": "B",
        "bizu_solution": "Bizu: 'Embora', 'conquanto', 'ainda que', 'mesmo que' = sempre CONCESSÃO (excelente conectivo argumentativo para contrapor teses na redação!).",
        "detailed_solution": "1) A conjunção subordinativa 'embora' introduz uma oração subordinada adverbial concessiva.\n2) Na argumentação, a concessão admite um fato contrário (crescimento dos investimentos), mas demonstra que ele não é suficiente para impedir a tese principal (persistência da desigualdade).\nGabarito: B.",
    },
    {
        "code": "UNI2023-H01",
        "exam_name": "UNICAMP",
        "exam_year": 2023,
        "exam_category": "vestibular",
        "difficulty": "medio",
        "subject": "História",
        "topic": "Brasil Colônia — Economia Açucareira",
        "statement": "No período colonial brasileiro, a economia açucareira nordestina estruturava-se no sistema de plantation. Qual conjunto de características define corretamente esse modelo produtivo?",
        "options": {
            "A": "Pequena propriedade, policultura, trabalho livre assalariado e mercado interno.",
            "B": "Latifúndio, monocultura voltada à exportação e mão de obra escravizada.",
            "C": "Minifúndio familiar, indústria têxtil e comércio exclusivamente intracolonial.",
            "D": "Cooperativas indígenas, extrativismo vegetal e livre comércio internacional.",
            "E": "Propriedade estatal, trabalho servil medieval e produção de subsistência.",
        },
        "correct_option": "B",
        "bizu_solution": "Bizu da Plantation: 'LA-MO-ES-EX' → LAtifúndio + MOnocultura + EScravidão + EXportação!",
        "detailed_solution": "1) O modelo de plantation implantado pelos portugueses a partir do século XVI baseava-se em quatro pilares: grandes extensões de terra (latifúndio), cultivo predominante de um único produto (monocultura da cana), trabalho compulsório (escravidão africana em larga escala) e destino ao mercado externo europeu (agroexportação).\nGabarito: B.",
    },

    # ================= DIFÍCIL (RAMO MILITAR) =================
    {
        "code": "EEAR-F0992",
        "exam_name": "EEAR",
        "exam_year": 2022,
        "exam_category": "militar",
        "difficulty": "dificil",
        "subject": "Matemática",
        "topic": "Geometria Plana — Semelhança de Triângulos",
        "statement": "Um aluno da Escola de Especialistas de Aeronáutica que participaria de uma instrução de rapel ficou impressionado com a altura da torre para treinamento. Para tentar estimar a altura da torre, fincou uma haste perpendicular ao solo, deixando-a com 1 m de altura. Observou que a sombra da haste tinha 2 m e a sombra da torre tinha 30 m. Desta forma, estimou que a altura da torre, em metros, seria de:",
        "image_svg": SVG_TOWER_SHADOW,
        "options": {"A": "10", "B": "15", "C": "20", "D": "25"},
        "correct_option": "B",
        "bizu_solution": "Bizu: Raios solares paralelos → triângulos semelhantes! A altura da haste (1 m) é METADE da sombra (2 m). Logo a torre é METADE da sombra dela: 30 / 2 = 15 m!",
        "detailed_solution": "1) Como os raios solares chegam paralelos e tanto a torre quanto a haste formam 90° com o solo, os dois triângulos retângulos são semelhantes (caso AA).\n2) Montando a proporção: H / 30 = 1 / 2.\n3) Multiplicando em cruz: 2H = 30 → H = 15 metros.\nGabarito: B.",
    },
    {
        "code": "ITA2024-F01",
        "exam_name": "ITA",
        "exam_year": 2024,
        "exam_category": "militar",
        "difficulty": "dificil",
        "subject": "Física",
        "topic": "Mecânica — Cinemática e Lançamento Oblíquo",
        "statement": "Um projétil é lançado obliquamente no vácuo a partir do solo horizontal com velocidade inicial v₀ e ângulo θ com a horizontal. Para qual valor da tangente de θ o alcance horizontal máximo R será numericamente igual ao quádruplo da altura máxima H atingida pelo projétil?",
        "options": {"A": "tg(θ) = 1/2", "B": "tg(θ) = 1", "C": "tg(θ) = 2", "D": "tg(θ) = 4", "E": "tg(θ) = √3"},
        "correct_option": "B",
        "bizu_solution": "Bizu clássico de ITA/IME: decore a relação de ouro do lançamento oblíquo → tg(θ) = 4H / R! Se R = 4H, então tg(θ) = 4H / 4H = 1 (θ = 45°)!",
        "detailed_solution": "1) Fórmulas no vácuo: H = (v₀²·sen²θ) / (2g) e R = (v₀²·sen(2θ)) / g = (2·v₀²·senθ·cosθ) / g.\n2) Dividindo H por R: H / R = (sen²θ / 2) / (2·senθ·cosθ) = tg(θ) / 4 → logo tg(θ) = 4H / R.\n3) Como o enunciado impõe R = 4H, substituímos: tg(θ) = 4H / (4H) = 1 (o que corresponde ao ângulo de alcance máximo θ = 45°).\nGabarito: B.",
    },
    {
        "code": "AFA2023-F02",
        "exam_name": "AFA",
        "exam_year": 2023,
        "exam_category": "militar",
        "difficulty": "dificil",
        "subject": "Física",
        "topic": "Eletromagnetismo — Lei de Faraday",
        "statement": "Uma espira circular condutora de resistência elétrica R = 5 Ω e área A = 0,2 m² encontra-se imersa perpendicularmente em um campo magnético uniforme que varia linearmente de 1,0 T para 6,0 T em um intervalo de 0,5 s. Qual é a intensidade da corrente elétrica induzida na espira durante esse intervalo?",
        "options": {"A": "0,2 A", "B": "0,4 A", "C": "0,8 A", "D": "1,0 A", "E": "2,0 A"},
        "correct_option": "B",
        "bizu_solution": "Bizu: |ε| = ΔΦ/Δt = (ΔB · A) / Δt = (5 · 0,2) / 0,5 = 1 / 0,5 = 2 V. Corrente induzida: i = ε / R = 2 / 5 = 0,4 A!",
        "detailed_solution": "1) Variação do campo magnético: ΔB = 6,0 − 1,0 = 5,0 T.\n2) Como o campo é perpendicular ao plano da espira (cos 0° = 1), a variação do fluxo magnético é ΔΦ = ΔB · A = 5,0 × 0,2 = 1,0 Wb.\n3) Pela Lei de Faraday-Neumann: |ε| = ΔΦ / Δt = 1,0 / 0,5 = 2,0 V.\n4) Pela Lei de Ohm: i = |ε| / R = 2,0 / 5 = 0,4 A.\nGabarito: B.",
    },
    {
        "code": "IME2024-M01",
        "exam_name": "IME",
        "exam_year": 2024,
        "exam_category": "militar",
        "difficulty": "dificil",
        "subject": "Matemática",
        "topic": "Números Complexos e Polinômios",
        "statement": "Seja o número complexo z = 1 + i, onde i² = −1. Qual é o valor da potência z⁸?",
        "options": {"A": "8", "B": "16", "C": "−16", "D": "16i", "E": "−16i"},
        "correct_option": "B",
        "bizu_solution": "Bizu de ouro para concursos militares: (1 + i)² = 2i! Logo (1 + i)⁸ = [(1 + i)²]⁴ = (2i)⁴ = 16 · i⁴ = 16 · 1 = 16!",
        "detailed_solution": "1) Calcule primeiro o quadrado: (1 + i)² = 1 + 2i + i² = 1 + 2i − 1 = 2i.\n2) Reescreva a potência: z⁸ = [(1 + i)²]⁴ = (2i)⁴ = 2⁴ · i⁴.\n3) Como 2⁴ = 16 e i⁴ = (i²)² = (−1)² = 1, temos z⁸ = 16.\nGabarito: B.",
    },
    {
        "code": "ESP2024-Q01",
        "exam_name": "EsPCEx",
        "exam_year": 2024,
        "exam_category": "militar",
        "difficulty": "dificil",
        "subject": "Química",
        "topic": "Estequiometria e Gases",
        "statement": "Em um recipiente fechado, 4,8 g de magnésio metálico (M = 24 g/mol) reagem completamente com excesso de ácido clorídrico segundo a reação: Mg(s) + 2 HCl(aq) → MgCl₂(aq) + H₂(g). Considerando o volume molar dos gases igual a 22,4 L/mol nas CNTP, qual é o volume de gás hidrogênio produzido?",
        "options": {"A": "2,24 L", "B": "4,48 L", "C": "8,96 L", "D": "11,20 L", "E": "22,40 L"},
        "correct_option": "B",
        "bizu_solution": "Bizu: n(Mg) = 4,8 / 24 = 0,2 mol. Proporção 1:1 com H₂ → gera 0,2 mol de H₂. Volume = 0,2 × 22,4 = 4,48 L!",
        "detailed_solution": "1) Calcule o número de mols de Mg: n = m / M = 4,8 / 24 = 0,2 mol.\n2) Pela equação balanceada, 1 mol de Mg produz 1 mol de H₂; logo 0,2 mol de Mg produz 0,2 mol de H₂.\n3) Nas CNTP (1 mol = 22,4 L): V = 0,2 × 22,4 = 4,48 L.\nGabarito: B.",
    },
    {
        "code": "EFOMM2023-L01",
        "exam_name": "EFOMM",
        "exam_year": 2023,
        "exam_category": "militar",
        "difficulty": "dificil",
        "subject": "Linguagens e Interpretação",
        "topic": "Sintaxe e Coesão",
        "statement": "Assinale a alternativa em que o emprego do acento indicativo de crase está rigorosamente correto de acordo com a norma-padrão exigida nos concursos militares:",
        "options": {
            "A": "O cadete dedicou-se à estudar física quântica.",
            "B": "Entregamos os relatórios àquela oficial responsável pela escala.",
            "C": "Ficamos frente à frente durante a formatura.",
            "D": "O navio chegou à um porto seguro antes da tempestade.",
            "E": "Referiu-se à todas as normas do regulamento interno.",
        },
        "correct_option": "B",
        "bizu_solution": "Bizu: Proibido crase antes de verbo ('estudar'), palavras repetidas ('frente a frente'), artigo indefinido ('um') e 'a' no singular antes de plural ('todas'). Em 'àquela', quem entrega, entrega A + aquela = crase obrigatória!",
        "detailed_solution": "1) A) Incorreta: não ocorre crase antes de verbo no infinitivo ('estudar').\n2) B) Correta: o verbo 'entregar' exige preposição 'a' (entregar algo a alguém), que se funde com o 'a' inicial do pronome demonstrativo 'aquela' → 'àquela'.\n3) C) Incorreta: não há crase entre palavras repetidas ('frente a frente').\n4) D) Incorreta: não há crase antes de artigo indefinido masculino ('um').\n5) E) Incorreta: 'a' no singular antes de palavra no plural ('todas') não leva crase.\nGabarito: B.",
    },
    {
        "code": "ESP2023-H01",
        "exam_name": "EsPCEx",
        "exam_year": 2023,
        "exam_category": "militar",
        "difficulty": "dificil",
        "subject": "História",
        "topic": "Segundo Reinado — Política Externa",
        "statement": "A assinatura do Tratado da Tríplice Aliança (1865), que uniu Brasil, Argentina e Uruguai na Guerra do Paraguai, teve como estopim imediato:",
        "options": {
            "A": "A proclamação da República brasileira por Deodoro da Fonseca.",
            "B": "O apresamento do navio brasileiro Marquês de Olinda e a invasão do Mato Grosso pelas tropas de Solano López.",
            "C": "A abolição imediata da escravidão pela Lei Áurea.",
            "D": "A disputa pela posse do território do Acre com a Bolívia.",
            "E": "O fechamento do Canal do Panamá aos navios sul-americanos.",
        },
        "correct_option": "B",
        "bizu_solution": "Bizu: Estopim da Guerra do Paraguai (1864) = Solano López apreende o vapor Marquês de Olinda no Rio Paraguai e invade o Mato Grosso!",
        "detailed_solution": "1) Em retaliação à intervenção brasileira no Uruguai (contra o partido Blanco, aliado paraguaio), o presidente paraguaio Francisco Solano López aprisionou o navio mercante brasileiro Marquês de Olinda em novembro de 1864 e invadiu a província de Mato Grosso.\n2) Em 1865, ao cruzar território argentino sem autorização, provocou a formação da Tríplice Aliança (Brasil, Argentina e Uruguai).\nGabarito: B.",
    },
    {
        "code": "ITA2023-B01",
        "exam_name": "IME",
        "exam_year": 2023,
        "exam_category": "militar",
        "difficulty": "dificil",
        "subject": "Biologia",
        "topic": "Citologia e Metabolismo Energético",
        "statement": "Em células eucarióticas sob condições aeróbicas, qual etapa da respiração celular ocorre exclusivamente na matriz mitocondrial e é a principal responsável pela liberação de CO₂ e produção das coenzimas reduzidas NADH e FADH₂?",
        "options": {
            "A": "Glicólise",
            "B": "Fermentação lática",
            "C": "Ciclo de Krebs (Ciclo do Ácido Cítrico)",
            "D": "Cadeia transportadora de elétrons",
            "E": "Fotofosforilação acíclica",
        },
        "correct_option": "C",
        "bizu_solution": "Bizu dos locais: Glicólise = Citosol; Ciclo de Krebs = Matriz mitocondrial (libera CO₂ + NADH/FADH₂); Cadeia Respiratória = Cristas mitocondriais (maior produção de ATP).",
        "detailed_solution": "1) A glicólise ocorre no citosol (anaeróbica).\n2) O Ciclo de Krebs ocorre na matriz mitocondrial, oxidando o acetil-CoA com liberação de CO₂ e geração de NADH e FADH₂.\n3) A cadeia transportadora de elétrons ocorre nas cristas (membrana interna) mitocondriais, usando NADH e FADH₂ para sintetizar a maior parte do ATP.\nGabarito: C.",
    },
]


def ensure_seed_questions() -> int:
    """Seeds the built-in multi-level exam archive if not already present."""
    return db.insert_questions_bulk(SEED_QUESTIONS, profile_id=None)


# ---------------------------------------------------------------------------
# Public ENEM API Importer & PDF Exam Archive Importer
# ---------------------------------------------------------------------------

_ENEM_DISCIPLINE_MAP = {
    "ciencias-humanas": "História",
    "ciencias-natureza": "Física",
    "linguagens": "Linguagens e Interpretação",
    "matematica": "Matemática",
}


async def import_enem_archive_year(year: int = 2023, limit: int = 30) -> dict[str, Any]:
    """Imports real official ENEM exam questions from the open api.enem.dev archive."""
    year = max(2009, min(2024, int(year)))
    limit = max(5, min(90, int(limit)))
    url = f"https://api.enem.dev/v1/exams/{year}/questions?limit={min(limit, 50)}&offset=1"

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=25.0) as client:
            resp = await client.get(url, headers={"User-Agent": "Legacy/1.0"})
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:
        raise ValueError(f"Não foi possível conectar ao acervo público ENEM ({year}): {exc}")

    raw_qs = payload.get("questions") if isinstance(payload, dict) else []
    parsed: list[dict[str, Any]] = []
    for q in raw_qs[:limit]:
        ctx = (q.get("context") or "").strip()
        intro = (q.get("alternativesIntroduction") or "").strip()
        stmt = "\n\n".join(p for p in [ctx, intro] if p).strip()
        if len(stmt) < 15:
            continue
        opts = {}
        for alt in q.get("alternatives") or []:
            letter = str(alt.get("letter") or "").strip().upper()
            text = str(alt.get("text") or "").strip()
            if letter and text:
                opts[letter] = text
        if len(opts) < 4:
            continue
        files = q.get("files") or []
        img_url = str(files[0]) if files else ""
        disc = str(q.get("discipline") or "").lower()
        subj = _ENEM_DISCIPLINE_MAP.get(disc, "Geral")
        idx = q.get("index") or 0
        ans = str(q.get("correctAlternative") or "A").upper()
        parsed.append(
            {
                "code": f"ENEM{year}-Q{idx}",
                "exam_name": "ENEM",
                "exam_year": year,
                "exam_category": "enem",
                "difficulty": "facil",
                "subject": subj,
                "topic": q.get("title") or f"ENEM {year}",
                "statement": stmt,
                "image_url": img_url,
                "options": opts,
                "correct_option": ans,
                "bizu_solution": f"Bizu ENEM {year}: Identifique o comando central em '{intro[:90] or 'enunciado'}' e elimine distratores que extrapolam o texto-base. Gabarito oficial: {ans}.",
                "detailed_solution": f"Questão oficial #{idx} do ENEM {year} ({subj}). A alternativa correta é a letra {ans}, pois responde diretamente ao comando proposto com base nos dados do enunciado.",
                "source": "enem_api",
            }
        )

    inserted = db.insert_questions_bulk(parsed, profile_id=None)
    return {"year": year, "fetched": len(parsed), "inserted": inserted}


def parse_questions_from_text(
    raw_text: str,
    exam_name: str = "Vestibular",
    exam_year: int = 2024,
    exam_category: str = "vestibular",
    difficulty: str = "medio",
    subject: str = "Geral",
) -> list[dict[str, Any]]:
    """Extracts structured multiple-choice questions from exam PDF text."""
    if not raw_text:
        return []
    blocks = re.split(r"(?im)^\s*(?:QUEST[AÃ]O|Q\.?)\s*0*(\d{1,3})\b[:.\-)]*", raw_text)
    parsed: list[dict[str, Any]] = []
    for i in range(1, len(blocks) - 1, 2):
        qnum = blocks[i].strip()
        body = blocks[i + 1].strip()
        if len(body) < 30:
            continue
        # Split options A) .. E)
        opt_splits = re.split(r"(?m)^\s*[\(\[]?([A-E])[\)\].\-]\s+", body)
        if len(opt_splits) < 9:
            continue
        statement = opt_splits[0].strip()
        opts: dict[str, str] = {}
        for j in range(1, len(opt_splits) - 1, 2):
            letter = opt_splits[j].upper()
            val = opt_splits[j + 1].strip()
            # Cut trailing answer key hint if embedded
            val = re.split(r"(?i)\b(?:gabarito|resposta)\s*[:\-]", val)[0].strip()
            if letter in "ABCDE" and val:
                opts[letter] = val[:400]
        if len(opts) < 4 or len(statement) < 15:
            continue
        gab_m = re.search(r"(?i)\b(?:gabarito|resposta)\s*[:\-]\s*([A-E])\b", body)
        ans = gab_m.group(1).upper() if gab_m else "A"
        parsed.append(
            {
                "code": f"{re.sub(r'[^A-Z0-9]', '', exam_name.upper())[:6]}{exam_year}-Q{qnum}",
                "exam_name": exam_name,
                "exam_year": int(exam_year),
                "exam_category": exam_category,
                "difficulty": difficulty,
                "subject": subject,
                "topic": f"{exam_name} {exam_year}",
                "statement": statement[:2200],
                "options": opts,
                "correct_option": ans,
                "bizu_solution": f"Bizu ({exam_name} {exam_year}): Leia primeiro o comando final e destaque os dados numéricos/palavras-chave. Gabarito: {ans}.",
                "detailed_solution": f"Questão #{qnum} importada do acervo {exam_name} ({exam_year}). Revise o enunciado e confira a alternativa correta ({ans}).",
                "source": "pdf",
            }
        )
    return parsed


def import_questions_from_local_pdf(
    pdf_path: str,
    exam_name: str,
    exam_year: int,
    exam_category: str,
    difficulty: str,
    subject: str,
    profile_id: int | None = None,
) -> dict[str, Any]:
    from pathlib import Path

    p = Path(pdf_path.strip()).expanduser()
    if not p.is_file():
        raise ValueError(f"Arquivo não encontrado: {p}")
    raw = p.read_bytes()
    if raw[:4] == b"%PDF" or p.suffix.lower() == ".pdf":
        pdftotext_bin = shutil.which("pdftotext")
        if not pdftotext_bin:
            raise ValueError("pdftotext não instalado para leitura de PDF.")
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
            tmp.write(raw)
            tmp.flush()
            proc = subprocess.run([pdftotext_bin, tmp.name, "-"], capture_output=True, timeout=30, check=False)
            text = proc.stdout.decode("utf-8", errors="ignore")
    else:
        text = raw.decode("utf-8", errors="ignore")

    items = parse_questions_from_text(
        text,
        exam_name=exam_name,
        exam_year=exam_year,
        exam_category=exam_category,
        difficulty=difficulty,
        subject=subject,
    )
    inserted = db.insert_questions_bulk(items, profile_id=profile_id)
    return {"parsed": len(items), "inserted": inserted}


# ---------------------------------------------------------------------------
# Automatic 5 Questions at End of Lesson (2 Fácil + 2 Média + 1 Difícil)
# ---------------------------------------------------------------------------

_SUBJECT_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("Física", ("fisica", "mecanica", "cinematica", "dinamica", "onda", "ondulatoria", "eletromag", "circuito", "optica", "termologia", "forca", "energia", "eletricidade")),
    ("Matemática", ("matematica", "funcao", "geometria", "algebra", "trigonometria", "logaritmo", "estatistica", "probabilidade", "combinatoria", "matriz", "complexo", "porcentagem", "triangulo")),
    ("Química", ("quimica", "estequiometria", "organica", "atomo", "acido", "base", "equilibrio", "termoquimica", "eletroquimica", "solucoes", "ph")),
    ("Biologia", ("biologia", "citologia", "genetica", "ecologia", "fisiologia", "evolucao", "botanica", "zoologia", "celula", "mitocondria", "dna")),
    ("Redação", ("redacao", "proposta", "paragrafo", "introducao", "desenvolvimento", "conclusao", "repertorio", "argumentacao", "intervencao", "dissertacao")),
    ("Linguagens e Interpretação", ("linguagens", "literatura", "portugues", "gramatica", "comunicacao", "generos", "funcoes da linguagem", "barroco", "quinhentismo", "crase", "sintaxe")),
    ("História", ("historia", "vargas", "colonia", "imperio", "republica", "paraguai", "revolucao", "idade media", "guerra")),
    ("Geografia", ("geografia", "clima", "relevo", "urbanizacao", "geopolitica", "cartografia", "bioma", "solo")),
]


def infer_lesson_subject(lesson: dict[str, Any]) -> str:
    blob = db._normalize_text(
        f"{lesson.get('course_name', '')} {lesson.get('module_title', '')} {lesson.get('title', '')}"
    )
    for subj, kws in _SUBJECT_KEYWORDS:
        if any(k in blob for k in kws):
            return subj
    return "Geral"


def _build_gemini_lesson_questions_sync(
    api_key: str,
    model: str,
    lesson: dict[str, Any],
    subject: str,
    missing_slots: list[tuple[str, str]],
) -> list[dict[str, Any]]:
    client = genai.Client(api_key=api_key)
    slots_desc = ", ".join(f"{d} (banca {c.upper()})" for d, c in missing_slots)
    prompt = (
        f"Crie exatamente {len(missing_slots)} questões de múltipla escolha em português sobre o tema da aula:\n"
        f"Curso: {lesson.get('course_name', '')}\n"
        f"Aula: {lesson.get('title', '')}\n"
        f"Matéria: {subject}\n"
        f"Distribuição obrigatória: {slots_desc}.\n"
        "Regras:\n"
        "- difficulty='facil' → estilo ENEM (contextualizada e acessível)\n"
        "- difficulty='medio' → estilo Vestibular tradicional (FUVEST/UNICAMP/UNESP/UERJ, mais capciosa)\n"
        "- difficulty='dificil' → estilo Militar (ITA/IME/AFA/EsPCEx, detalhista e rigorosa)\n"
        "- Cada item JSON DEVE conter: exam_name, exam_year (inteiro ex: 2024), exam_category ('enem'|'vestibular'|'militar'), "
        "difficulty ('facil'|'medio'|'dificil'), subject, topic, statement, options (dict A..E), correct_option ('A'..'E'), "
        "bizu_solution (resolução curta com bizu prático), detailed_solution (resolução passo a passo detalhada).\n"
        "Responda SOMENTE com um array JSON válido."
    )
    inter = client.interactions.create(
        model=model,
        input=prompt,
        generation_config={"temperature": 0.4, "max_output_tokens": 3000},
    )
    texts = [
        getattr(o, "text", "")
        for o in (getattr(inter, "outputs", None) or [])
        if getattr(o, "type", None) == "text" and getattr(o, "text", "")
    ]
    raw = "\n".join(texts).strip()
    m = re.search(r"\[[\s\S]*\]", raw)
    if not m:
        return []
    try:
        arr = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    return [x for x in arr if isinstance(x, dict) and x.get("statement") and x.get("options")]


async def get_lesson_practice_5pack(profile_id: int, lesson_id: int) -> dict[str, Any]:
    """
    Returns exactly 5 practice questions for the end of a lesson:
    2 Fáceis (ENEM) + 2 Médias (Vestibular) + 1 Difícil (Militar),
    matched to the lesson's theme/subject.
    """
    ensure_seed_questions()
    lesson = db.get_lesson(profile_id, lesson_id)
    if not lesson:
        raise ValueError("Aula não encontrada.")
    subject = infer_lesson_subject(lesson)
    lesson_tokens = db._meaningful_tokens(f"{lesson.get('title', '')} {lesson.get('module_title', '')}")

    all_q = db.list_questions(profile_id, subject=subject if subject != "Geral" else None, limit=250)["items"]
    if len(all_q) < 15:
        all_q = db.list_questions(profile_id, limit=400)["items"]

    def score_question(q: dict[str, Any]) -> tuple[int, int]:
        q_subj = db._normalize_text(q.get("subject", ""))
        subj_match = 2 if db._normalize_text(subject) in q_subj or q_subj in db._normalize_text(subject) else 0
        q_tokens = db._meaningful_tokens(f"{q.get('topic', '')} {q.get('statement', '')}")
        overlap = len(lesson_tokens & q_tokens)
        lesson_link = 5 if q.get("lesson_id") == lesson_id else 0
        return (lesson_link + subj_match * 3 + overlap, int(q.get("exam_year") or 2024))

    selected: list[dict[str, Any]] = []
    used_ids: set[int] = set()
    target_plan = [("facil", 2, "enem"), ("medio", 2, "vestibular"), ("dificil", 1, "militar")]
    missing_slots: list[tuple[str, str]] = []

    for diff, needed, cat in target_plan:
        pool = [q for q in all_q if q["difficulty"] == diff and q["id"] not in used_ids]
        # Prefer same-subject matches first
        pool.sort(key=score_question, reverse=True)
        chosen = [q for q in pool if score_question(q)[0] >= 3][:needed]
        if len(chosen) < needed:
            # Check if Gemini can generate topic-specific ones for the exact lesson theme
            for _ in range(needed - len(chosen)):
                missing_slots.append((diff, cat))
        for q in chosen:
            selected.append(q)
            used_ids.add(q["id"])

    # Try Gemini for any missing exact-theme slots when API key is configured
    if missing_slots and GENAI_AVAILABLE:
        profile = db.get_profile(profile_id, include_secrets=True)
        api_key = ((profile or {}).get("gemini_api_key") or os.getenv("GEMINI_API_KEY") or "").strip()
        model = (profile or {}).get("gemini_model") or os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")
        if api_key:
            try:
                ai_qs = await asyncio.to_thread(
                    _build_gemini_lesson_questions_sync, api_key, model, lesson, subject, missing_slots
                )
                for q in ai_qs:
                    q["lesson_id"] = lesson_id
                    q["source"] = "ia"
                    created = db.create_question(profile_id, q)
                    created["last_attempt"] = None
                    created["in_error_notebook"] = False
                    created["list_ids"] = []
                    selected.append(created)
                    used_ids.add(created["id"])
            except Exception:
                pass

    # Fill any still-missing slots from the general archive at the exact required difficulty
    for diff, needed, _cat in target_plan:
        cur_diff = [q for q in selected if q["difficulty"] == diff]
        if len(cur_diff) < needed:
            pool = [q for q in all_q if q["difficulty"] == diff and q["id"] not in used_ids]
            pool.sort(key=score_question, reverse=True)
            for q in pool[: needed - len(cur_diff)]:
                selected.append(q)
                used_ids.add(q["id"])

    diff_order = {"facil": 0, "medio": 1, "dificil": 2}
    selected.sort(key=lambda q: (diff_order.get(q["difficulty"], 9), q["id"]))

    return {
        "lesson_id": lesson_id,
        "lesson_title": lesson["title"],
        "detected_subject": subject,
        "distribution": {
            "facil": sum(1 for q in selected if q["difficulty"] == "facil"),
            "medio": sum(1 for q in selected if q["difficulty"] == "medio"),
            "dificil": sum(1 for q in selected if q["difficulty"] == "dificil"),
        },
        "questions": selected[:5],
    }


# ---------------------------------------------------------------------------
# Full Official Brazilian Exams Archive Importer (30,000+ Real Questions)
# ---------------------------------------------------------------------------

BSVAZ_PARQUET_URL = (
    "https://huggingface.co/datasets/bsvaz/banco-de-questoes/resolve/main/texto/train-00000-of-00001.parquet"
)
BUNDLED_ARCHIVE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "assets",
    "acervo_questoes_oficial.parquet",
)

_BANCA_META: dict[str, tuple[str, str]] = {
    "enem_inep": ("ENEM", "enem"),
    "fuvest": ("FUVEST", "vestibular"),
    "unicamp": ("UNICAMP", "vestibular"),
    "unesp": ("UNESP", "vestibular"),
    "uerj": ("UERJ", "vestibular"),
    "uece": ("UECE", "vestibular"),
    "ufrgs": ("UFRGS", "vestibular"),
    "ufpr": ("UFPR", "vestibular"),
    "ufsc": ("UFSC", "vestibular"),
    "unb": ("UnB", "vestibular"),
    "pas_unb": ("PAS/UnB", "vestibular"),
    "uel": ("UEL", "vestibular"),
    "uem": ("UEM", "vestibular"),
    "upe": ("UPE", "vestibular"),
    "ueg": ("UEG", "vestibular"),
    "unifesp": ("UNIFESP", "vestibular"),
    "ufrj_calculo": ("UFRJ", "vestibular"),
    "fempar": ("FEMPAR", "vestibular"),
    "encceja": ("ENCCEJA", "enem"),
    "cefetmg": ("CEFET-MG", "vestibular"),
    "cotil": ("COTIL", "vestibular"),
    "cotuca": ("COTUCA", "vestibular"),
    "cp2": ("Colégio Pedro II", "vestibular"),
    "etec": ("ETEC", "vestibular"),
    "ifes": ("IFES", "vestibular"),
    "iffar": ("IFFar", "vestibular"),
    "ifg": ("IFG", "vestibular"),
    "ifpa": ("IFPA", "vestibular"),
    "ifpe": ("IFPE", "vestibular"),
    "ifsc": ("IFSC", "vestibular"),
    "ifsul": ("IFSul", "vestibular"),
    "obmep": ("OBMEP", "vestibular"),
    "obf": ("OBF", "vestibular"),
    "obq": ("OBQ", "vestibular"),
    # Bancas Militares
    "ita": ("ITA", "militar"),
    "ime": ("IME", "militar"),
    "afa": ("AFA", "militar"),
    "espcex": ("EsPCEx", "militar"),
    "escola_naval": ("Escola Naval", "militar"),
    "epcar": ("EPCAR", "militar"),
    "efomm": ("EFOMM", "militar"),
    "colegio_naval": ("Colégio Naval", "militar"),
    "esa": ("ESA", "militar"),
    "eear": ("EEAR", "militar"),
}

_RAW_MATERIA_MAP: dict[str, str] = {
    "matematica": "Matemática",
    "fisica": "Física",
    "quimica": "Química",
    "biologia": "Biologia",
    "portugues": "Linguagens e Interpretação",
    "lingua portuguesa": "Linguagens e Interpretação",
    "linguagens": "Linguagens e Interpretação",
    "literatura": "Literatura",
    "artes": "Artes",
    "arte": "Artes",
    "historia": "História",
    "geografia": "Geografia",
    "filosofia": "Filosofia",
    "sociologia": "Sociologia",
    "ingles": "Inglês",
    "espanhol": "Espanhol",
    "educacao_fisica": "Linguagens e Interpretação",
}

# Hierarchical Curriculum Taxonomy: Subject -> [(Primary Topic, [(Secondary Subtopic, [whole-word keywords])])]
SUBJECT_TAXONOMY: dict[str, list[tuple[str, list[tuple[str, tuple[str, ...]]]]]] = {
    "Linguagens e Interpretação": [
        ("Interpretação e Gêneros Textuais", [
            ("Compreensão e Inferência Textual", (
                "enunciado", "leitor", "argumento", "argumentacao", "tese", "inferir", "inferencia",
                "intencao comunicativa", "charge", "tirinha", "editorial", "cronica", "reportagem",
                "texto publicitario", "propaganda", "artigo de opiniao", "discurso", "enunciador",
                "interlocutor", "sentido figurado", "ambiguidade", "polifonia", "pressuposto", "subentendido",
            )),
            ("Funções e Variação Linguística", (
                "funcao da linguagem", "funcoes da linguagem", "funcao conativa", "funcao apelativa",
                "funcao emotiva", "funcao fatica", "funcao metalinguistica", "funcao poetica",
                "funcao referencial", "variacao linguistica", "norma culta", "norma padrao",
                "coloquial", "regionalismo", "gira", "giria", "neologismo", "genero textual",
                "generos textuais", "intertextualidade", "parodia", "parafrase", "linguagem verbal",
                "linguagem nao verbal", "comunicacao", "lingua portuguesa", "dialeto", "estrangeirismo",
            )),
        ]),
        ("Estilística e Semântica", [
            ("Figuras de Linguagem", (
                "figura de linguagem", "figuras de linguagem", "metafora", "metonimia", "hiperbole",
                "antitese", "paradoxo", "oximoro", "eufemismo", "personificacao", "prosopopeia",
                "hipalage", "hiperbato", "anacoluto", "anastrofe", "litotes", "sinestesia",
                "pleonasmo", "zeugma", "elipse", "aliteracao", "assonancia", "onomatopeia",
                "ironia", "catacrese", "antonimasia", "gradação", "gradacao", "polissindeto", "assindeto",
            )),
            ("Semântica e Sentido das Palavras", (
                "polissemia", "sinonimo", "antonimo", "homonimo", "paronimo", "denotacao",
                "conotacao", "campo semantico", "valor semantico", "efeito de sentido",
            )),
        ]),
        ("Sintaxe e Coesão", [
            ("Morfologia e Classes Gramaticais", (
                "verbo", "verbos", "pronome", "pronomes", "conjuncao", "conjuncoes", "preposicao",
                "substantivo", "adjetivo", "adverbio", "artigo", "morfologia", "prefixo", "sufixo",
                "tempo verbal", "modo subjuntivo", "imperativo", "voz passiva", "voz ativa",
            )),
            ("Sintaxe, Concordância, Regência e Coesão", (
                "sujeito", "predicado", "oracao subordinada", "oracao coordenada", "periodo composto",
                "crase", "concordancia verbal", "concordancia nominal", "regencia verbal", "regencia nominal",
                "pontuacao", "virgula", "coesao", "coerencia", "conectivo", "conectivos",
                "adjunto adverbial", "objeto direto", "objeto indireto", "aposto", "vocativo", "colocacao pronominal",
            )),
        ]),
    ],
    "Literatura": [
        ("Escolas Literárias Brasileiras", [
            ("Quinhentismo, Barroco e Arcadismo", (
                "quinhentismo", "carta de caminha", "barroco", "gregorio de matos", "padre vieira",
                "antonio vieira", "cultismo", "conceptismo", "arcadismo", "claudio manuel da costa",
                "tomas antonio gonzaga", "marilia de dirceu", "carpe diem", "bucolismo", "inconfidencia literaria",
            )),
            ("Romantismo", (
                "romantismo", "romantico", "jose de alencar", "iracema", "o guarani", "senhora",
                "goncalves dias", "cancao do exilio", "castro alves", "navio negreiro", "alvares de azevedo",
                "indianismo", "ultrarromantismo", "mal do seculo", "condoreirismo", "casimiro de abreu",
            )),
            ("Realismo, Naturalismo, Parnasianismo e Simbolismo", (
                "realismo", "machado de assis", "dom casmurro", "memorias postumas", "bras cubas",
                "quincas borba", "capitu", "bentinho", "naturalismo", "aluisio azevedo", "o cortico",
                "raul pompeia", "o ateneu", "parnasianismo", "olavo bilac", "arte pela arte",
                "simbolismo", "cruz e sousa", "alphonsus de guimaraens", "pre-modernismo", "euclides da cunha",
                "os sertoes", "lima barreto", "policarpo quaresma", "monteiro lobato", "augusto dos anjos",
            )),
            ("Modernismo e Literatura Contemporânea", (
                "modernismo", "modernista", "semana de 22", "mario de andrade", "macunaima",
                "oswald de andrade", "antropofagia", "manuel bandeira", "carlos drummond", "drummond",
                "cecilia meireles", "rachel de queiroz", "graciliano ramos", "vidas secas",
                "jorge amado", "capitaes da areia", "erico verissimo", "clarice lispector",
                "a hora da estrela", "guimaraes rosa", "grande sertao", "joao cabral", "morte e vida severina",
                "vinicius de moraes", "ferreira gullar", "concretismo", "conceicao evaristo", "carolina maria de jesus",
                "literatura brasileira", "literatura portuguesa", "camoes", "os lusiadas", "fernando pessoa",
                "eca de queiros", "jose saramago", "gil vicente",
            )),
        ]),
        ("Teoria e Gêneros Literários", [
            ("Poesia, Narrativa e Dramaturgia", (
                "eu lirico", "soneto", "estrofe", "versos", "verso livre", "metrica", "rima",
                "narrador", "foco narrativo", "discurso indireto livre", "romance", "novela",
                "conto", "poema", "poesia", "lirismo", "prosa", "personagem", "enredo", "literario", "literaria",
            )),
        ]),
    ],
    "Artes": [
        ("História da Arte e Vanguardas", [
            ("Arte Clássica, Renascimento e Barroco", (
                "historia da arte", "pintura", "escultura", "arquitetura", "renascimento artistico",
                "leonardo da vinci", "michelangelo", "botticelli", "barroco mineiro", "aleijadinho",
                "mestre ataide", "afresco", "chiaroscuro", "perspectiva renascentista", "neoclassicismo",
                "arte rupestre", "arte grega", "arte egipcia", "gotico", "vitral",
            )),
            ("Vanguardas Europeias e Arte Moderna", (
                "vanguarda", "vanguardas", "impressionismo", "monet", "van gogh", "expressionismo",
                "cubismo", "picasso", "guernica", "surrealismo", "salvador dali", "magritte",
                "futurismo", "dadaismo", "duchamp", "ready made", "abstracionismo", "kandinsky",
                "mondrian", "bauhaus", "pop art", "andy warhol", "tarsila do amaral", "abaporu",
                "anita malfatti", "portinari", "di cavalcanti", "lasar segall", "semana de arte moderna",
            )),
            ("Arte Contemporânea e Cultura Visual", (
                "arte contemporanea", "instalacao artistica", "performance artistica", "intervencao urbana",
                "grafite", "arte urbana", "arte conceitual", "helio oiticica", "lygia clark",
                "vik muniz", "bispo do rosario", "museu", "bienal", "curadoria", "xilogravura",
                "gravura", "fotografia", "arte popular", "artesanato", "patrimonio cultural", "estetica",
            )),
        ]),
        ("Música, Teatro, Dança e Cinema", [
            ("Linguagens Cênicas, Musicais e Audiovisuais", (
                "musica", "musical", "partitura", "melodia", "harmonia", "ritmo", "sinfonia",
                "bossa nova", "tropicalia", "samba", "choro", "mpb", "villa lobos", "teatro",
                "teatral", "dramaturgia", "encenacao", "cenografia", "brecht", "boal", "teatro do oprimido",
                "danca", "coreografia", "bale", "cinema", "cinematografico", "filme", "documentario",
                "montagem cinematografica", "cinema novo", "glauber rocha", "audiovisual",
            )),
        ]),
    ],
    "Filosofia": [
        ("Filosofia Antiga e Medieval", [
            ("Pré-Socráticos e Grécia Clássica", (
                "filosofia", "filosofo", "filosofica", "socrates", "maieutica", "sofistas",
                "platao", "mundo das ideias", "alegoria da caverna", "aristoteles", "etica a nicomaco",
                "eudaimonia", "pre-socratico", "heraclito", "parmenides", "tales de mileto",
                "democrito", "estoicismo", "epicurismo", "ceticismo", "helenismo", "metafisica",
                "ontologia", "logos", "mito", "polis",
            )),
            ("Patrística e Escolástica", (
                "patristica", "escolastica", "santo agostinho", "agostinho", "tomas de aquino",
                "fe e razao", "livre-arbitrio", "teologia",
            )),
        ]),
        ("Filosofia Moderna e Contemporânea", [
            ("Teoria do Conhecimento (Epistemologia)", (
                "epistemologia", "racionalismo", "empirismo", "descartes", "cogito", "duvida metodica",
                "david hume", "john locke", "francis bacon", "immanuel kant", "kant", "criticismo",
                "juizo sintetico", "razao pura", "iluminismo filosofico", "spinoza", "leibniz",
                "positivismo", "auguste comte", "karl popper", "thomas kuhn", "fenomenologia",
            )),
            ("Ética, Política e Existencialismo", (
                "imperativo categorico", "deontologia", "utilitarismo", "bentham", "stuart mill",
                "contratualismo", "contrato social", "hobbes", "leviata", "rousseau", "vontade geral",
                "montesquieu", "maquiavel", "o principe", "virtu", "fortuna", "nietzsche",
                "niilismo", "vontade de potencia", "existencialismo", "sartre", "simone de beauvoir",
                "heidegger", "foucault", "biopoder", "vigiar e punir", "hannah arendt", "banalidade do mal",
                "habermas", "john rawls", "escola de frankfurt", "adorno", "horkheimer", "walter benjamin",
                "etica", "moralidade", "virtude", "autonomia", "heteronomia",
            )),
        ]),
    ],
    "Sociologia": [
        ("Teoria Sociológica Clássica e Contemporânea", [
            ("Clássicos da Sociologia (Durkheim, Weber e Marx)", (
                "sociologia", "sociologico", "sociologica", "durkheim", "fato social", "anomia",
                "solidariedade mecanica", "solidariedade organica", "max weber", "weber", "acao social",
                "tipo ideal", "desencantamento do mundo", "etica protestante", "burocracia",
                "karl marx", "marxismo", "luta de classes", "mais-valia", "materialismo historico",
                "alienacao", "fetichismo da mercadoria", "ideologia", "burguesia", "proletariado",
                "pierre bourdieu", "habitus", "capital cultural", "zygmunt bauman", "modernidade liquida",
                "gilberto freyre", "casa-grande", "sergio buarque", "homem cordial", "caio prado", "florestan fernandes",
            )),
        ]),
        ("Sociedade, Cultura, Trabalho e Cidadania", [
            ("Cultura, Identidade e Indústria Cultural", (
                "industria cultural", "cultura de massa", "etnocentrismo", "relativismo cultural",
                "aculturacao", "identidade cultural", "antropologia", "multiculturalismo",
                "meios de comunicacao de massa", "consumismo", "estratificacao social", "mobilidade social",
            )),
            ("Desigualdade, Estado, Cidadania e Movimentos Sociais", (
                "desigualdade social", "exclusao social", "cidadania", "direitos civis", "direitos politicos",
                "direitos sociais", "direitos humanos", "democracia", "movimento social", "movimentos sociais",
                "movimento feminista", "movimento negro", "racismo estrutural", "preconceito", "discriminacao",
                "questao de genero", "violencia simbolica", "estado de bem-estar", "neoliberalismo",
                "mundo do trabalho", "uberizacao", "precarizacao", "fordismo", "toyotismo", "taylorismo",
            )),
        ]),
    ],
    "Física": [
        ("Mecânica", [
            ("Cinemática", ("velocidade", "aceleracao", "mru", "mruv", "queda livre", "lancamento obliquo", "trajetoria", "movimento circular", "deslocamento", "cinematica", "velocidade media")),
            ("Dinâmica e Leis de Newton", ("newton", "forca resultante", "atrito", "plano inclinado", "tracao", "polia", "inercia", "forca peso", "centripeta", "dinamica")),
            ("Energia, Trabalho e Impulso", ("energia cinetica", "energia potencial", "energia mecanica", "trabalho mecanico", "potencia mecanica", "impulso", "quantidade de movimento", "colisao elastica")),
            ("Estática e Hidrostática", ("torque", "momento de uma forca", "alavanca", "empuxo", "pressao hidrostatica", "densidade", "arquimedes", "principio de pascal", "hidrostatica", "vasos comunicantes")),
            ("Gravitação Universal", ("gravitacao", "kepler", "orbita", "satelite", "gravidade", "campo gravitacional")),
        ]),
        ("Termologia", [
            ("Calorimetria e Termometria", ("calor", "temperatura", "celsius", "kelvin", "fahrenheit", "calor especifico", "calor latente", "dilatacao termica", "conducao termica", "conveccao", "calorimetria")),
            ("Gases e Termodinâmica", ("termodinamica", "gases ideais", "isotermica", "isobarica", "isocorica", "adiabatica", "carnot", "entropia", "maquina termica")),
        ]),
        ("Ondulatória e Óptica", [
            ("Ondas e Acústica", ("onda", "ondas", "ondulatoria", "frequencia", "comprimento de onda", "ressonancia", "doppler", "decibel", "acustica", "interferencia", "difracao", "polarizacao", "hertz")),
            ("Óptica Geométrica", ("espelho", "espelhos", "lente", "lentes", "refracao", "reflexao total", "snell", "miopia", "hipermetropia", "prisma optico", "optica", "indice de refracao")),
        ]),
        ("Eletromagnetismo", [
            ("Eletrodinâmica e Circuitos", ("resistor", "resistores", "resistencia eletrica", "corrente eletrica", "tensao eletrica", "ohm", "circuito eletrico", "potencia eletrica", "kwh", "gerador eletrico", "capacitor", "amperimetro", "voltimetro")),
            ("Eletrostática", ("carga eletrica", "coulomb", "campo eletrico", "potencial eletrico", "eletrizacao", "eletrostatica")),
            ("Magnetismo e Indução", ("campo magnetico", "eletromagnetismo", "faraday", "lenz", "forca magnetica", "inducao eletromagnetica", "transformador", "solenoide", "espira")),
        ]),
        ("Física Moderna", [
            ("Quântica e Relatividade", ("foton", "fotoeletrico", "bohr", "relatividade", "radioatividade", "fissao nuclear", "fusao nuclear", "constante de planck", "fisica quantica")),
        ]),
    ],
    "Química": [
        ("Química Geral e Inorgânica", [
            ("Atomística e Tabela Periódica", ("atomo", "atomos", "atomistica", "estrutura atomica", "eletron", "eletrons", "proton", "neutron", "eletronegatividade", "tabela periodica", "isotopo", "distribuicao eletronica", "numero atomico", "moleculas", "modelos atomicos")),
            ("Ligações e Polaridade", ("ligacao ionica", "ligacao covalente", "ligacao metalica", "ligacoes quimicas", "polaridade", "forcas intermoleculares", "ligacao de hidrogenio", "geometria molecular")),
            ("Funções Inorgânicas e Reações", ("acido", "acidos", "hidroxido", "oxido", "funcoes inorganicas", "quimica inorganica", "neutralizacao", "nox", "oxirreducao", "reacao quimica", "balanceamento")),
        ]),
        ("Físico-Química", [
            ("Estequiometria e Mol", ("estequiometria", "estequiometrica", "mols", "massa molar", "rendimento da reacao", "reagente limitante", "avogadro", "cntp")),
            ("Soluções e Concentração", ("solucao aquosa", "molaridade", "concentracao molar", "diluicao", "solubilidade", "titulacao", "propriedade coligativa", "osmometria")),
            ("Termoquímica", ("entalpia", "exotermica", "endotermica", "lei de hess", "energia de ligacao", "calor de combustao", "termoquimica")),
            ("Cinética e Equilíbrio Químico", ("cinetica quimica", "catalisador", "velocidade da reacao", "equilibrio quimico", "le chatelier", "poh", "hidrolise salina", "solucao tampao", "kps", "acidez")),
            ("Eletroquímica", ("pilha", "eletrolise", "catodo", "anodo", "potencial de reducao", "oxidacao", "corrosao", "eletroquimica")),
        ]),
        ("Química Orgânica", [
            ("Funções Orgânicas e Nomenclatura", ("alcool", "aldeido", "cetona", "ester", "amina", "amida", "acido carboxilico", "hidrocarboneto", "anel aromatico", "cadeia carbonica")),
            ("Isomeria e Reações Orgânicas", ("isomeria", "carbono quiral", "polimero", "saponificacao", "esterificacao", "reacao de substituicao", "reacao de adicao", "reacao de eliminacao")),
        ]),
        ("Química Ambiental", [
            ("Poluição e Energia", ("chuva acida", "efeito estufa", "camada de ozonio", "biocombustivel", "petroleo", "tratamento de agua")),
        ]),
    ],
    "Biologia": [
        ("Ecologia", [
            ("Cadeias e Ciclos Biogeoquímicos", ("ecossistema", "ecologia", "cadeia alimentar", "teia alimentar", "nivel trofico", "ciclo do carbono", "ciclo do nitrogenio", "eutrofizacao", "sucessao ecologica")),
            ("Relações Ecológicas e Biomas", ("mutualismo", "parasitismo", "predacao", "comensalismo", "bioma", "cerrado", "amazonia", "mata atlantica", "caatinga", "pantanal", "desmatamento", "biodiversidade")),
        ]),
        ("Citologia e Bioquímica", [
            ("Célula e Organelas", ("celula", "celulas", "citologia", "mitocondria", "ribossomo", "cloroplasto", "membrana plasmatica", "osmose", "lisossomo", "eucarionte", "procarionte")),
            ("Metabolismo Energético", ("fotossintese", "respiracao celular", "fermentacao", "atp", "enzima", "enzimas", "proteina", "proteinas", "lipidio", "carboidrato", "ciclo de krebs")),
            ("Divisão Celular", ("mitose", "meiose", "cromossomo", "cromossomos", "ciclo celular", "crossing over")),
        ]),
        ("Genética e Evolução", [
            ("Genética Clássica e Molecular", ("dna", "rna", "genetica", "alelo", "alelos", "mendel", "heredograma", "mutacao", "biotecnologia", "transgenico", "pcr", "crispr", "genotipo", "fenotipo")),
            ("Evolução Biológica", ("darwin", "lamarck", "selecao natural", "especiacao", "ancestral comum", "filogenia", "evolucao biologica")),
        ]),
        ("Fisiologia e Saúde", [
            ("Fisiologia Humana", ("hormonio", "insulina", "coracao", "pulmao", "nefron", "neuronio", "sinapse", "digestao", "sangue", "anticorpo", "sistema imunologico", "sistema nervoso", "sistema endocrino")),
            ("Microbiologia e Doenças", ("virus", "bacteria", "bacterias", "fungo", "protozoario", "vacina", "soro antiofidico", "dengue", "malaria", "doenca de chagas", "antibiotico", "parasita")),
        ]),
        ("Botânica e Zoologia", [
            ("Reino Vegetal e Animal", ("angiosperma", "gimnosperma", "briofita", "pteridofita", "xilema", "floema", "artropode", "vertebrado", "mamifero", "anfibio", "botanica", "zoologia")),
        ]),
    ],
    "Matemática": [
        ("Aritmética e Matemática Básica", [
            ("Porcentagem, Razão e Proporção", ("porcentagem", "razao e proporcao", "razoes e proporcoes", "regra de tres", "juros compostos", "juros simples", "desconto", "lucro", "proporcional", "calendario", "aritmetica")),
            ("Divisibilidade e Conjuntos", ("mmc", "mdc", "numero primo", "divisor", "divisores", "multiplos", "diagrama de venn", "fracao", "fracoes", "radiciacao", "potenciacao", "subconjunto", "subconjuntos", "conjuntos", "teoria dos conjuntos", "cardinalidade", "intervalos reais", "logica", "proposicao", "proposicoes", "silogismo", "tabela verdade", "dizima")),
        ]),
        ("Álgebra e Funções", [
            ("Funções (1º, 2º Grau, Exp. e Log.)", ("funcao", "funcoes", "parabola", "vertice", "exponencial", "exponenciais", "logaritmo", "logaritmos", "logaritmica", "inequacao", "inequacoes", "equacao do primeiro grau", "equacao do segundo grau", "equacao do 1", "equacao do 2", "desigualdades", "produtos notaveis", "dominio da funcao", "algebra")),
            ("Progressões (PA e PG)", ("progressao aritmetica", "progressao geometrica", "progressoes", "pa", "pg", "termo geral", "sequencia numerica", "sequencias", "soma dos termos", "soma de termos")),
            ("Matrizes, Sistemas e Polinômios", ("matriz", "matrizes", "determinante", "sistema linear", "sistemas de equacoes", "polinomio", "polinomios", "numero complexo", "numeros complexos")),
        ]),
        ("Geometria", [
            ("Geometria Plana", ("triangulo", "triangulos", "quadrado", "circunferencia", "circulo", "poligono", "pitagoras", "perimetro", "semelhanca de triangulos", "angulo", "angulos", "retangulo", "trapezio")),
            ("Geometria Espacial", ("prisma", "cilindro", "cone", "esfera", "piramide", "cubo", "poliedro", "volume do")),
            ("Geometria Analítica", ("plano cartesiano", "equacao da reta", "distancia entre pontos", "elipse", "hiperbole", "coordenadas cartesianas", "geometria analitica")),
            ("Trigonometria", ("seno", "cosseno", "tangente", "trigonometria", "radiano", "radianos", "lei dos senos", "lei dos cossenos")),
        ]),
        ("Probabilidade e Estatística", [
            ("Estatística (Média, Mediana, Moda)", ("media aritmetica", "mediana", "desvio padrao", "variancia", "histograma", "estatistica")),
            ("Análise Combinatória e Probabilidade", ("probabilidade", "analise combinatoria", "combinacao", "permutacao", "arranjo", "fatorial", "anagramas", "sorteio")),
        ]),
    ],
    "História": [
        ("História do Brasil", [
            ("Brasil Colônia e Império", ("brasil colonia", "escravidao", "engenho", "inconfidencia mineira", "segundo reinado", "primeiro reinado", "d pedro", "abolicao", "lei aurea", "ciclo do ouro", "ciclo do acucar", "capitanias hereditarias")),
            ("República, Era Vargas e Ditadura", ("republica velha", "era vargas", "getulio vargas", "estado novo", "ditadura militar", "golpe de 1964", "redemocratizacao", "ai-5", "juscelino kubitschek", "proclamacao da republica", "guerra de canudos")),
        ]),
        ("História Geral", [
            ("Antiguidade e Idade Média", ("grecia antiga", "roma antiga", "imperio romano", "feudalismo", "idade media", "egito antigo", "mesopotamia", "cruzadas", "imperio bizantino")),
            ("Idade Moderna e Revoluções", ("reforma protestante", "contrarreforma", "iluminismo", "revolucao francesa", "revolucao industrial", "absolutismo", "mercantilismo", "grandes navegacoes", "expansao maritima")),
            ("Idade Contemporânea", ("primeira guerra mundial", "segunda guerra mundial", "guerra fria", "nazismo", "fascismo", "revolucao russa", "descolonizacao", "imperialismo", "crise de 1929", "muro de berlim")),
        ]),
    ],
    "Geografia": [
        ("Geografia Física", [
            ("Clima, Relevo e Hidrografia", ("clima", "climatologia", "relevo", "bacia hidrografica", "hidrografia", "erosao", "placa tectonica", "vulcanismo", "el nino", "ilha de calor", "inversao termica", "moncoes", "latitude", "longitude")),
            ("Meio Ambiente e Cartografia", ("cartografia", "escala cartografica", "fuso horario", "coordenada geografica", "sustentabilidade", "aquecimento global", "projecao cartografica")),
        ]),
        ("Geografia Humana e Geopolítica", [
            ("Urbanização e Demografia", ("urbanizacao", "migracao", "exodo rural", "piramide etaria", "gentrificacao", "metropole", "conurbacao", "transicao demografica", "demografia")),
            ("Agropecuária, Indústria e Geopolítica", ("agronegocio", "reforma agraria", "globalizacao", "bloco economico", "geopolitica", "industrializacao", "matriz energetica", "mercosul", "uniao europeia")),
        ]),
    ],
    "Inglês": [
        ("Leitura e Interpretação", [
            ("Compreensão de Textos em Inglês", ("according", "headline", "cartoon", "english", "passage", "sentence")),
        ]),
    ],
    "Espanhol": [
        ("Leitura e Interpretação", [
            ("Compreensão de Textos em Espanhol", ("segun", "espanol", "historieta", "fragmento", "palabras")),
        ]),
    ],
}

# Precompiled whole-word keyword matcher cache for blazing speed & zero false substrings
_KW_REGEX_CACHE: dict[str, re.Pattern[str]] = {}


def _kw_matches(kw: str, padded_norm: str, token_set: set[str]) -> bool:
    if " " not in kw:
        return kw in token_set
    return f" {kw} " in padded_norm


def canonicalize_topic_subtopic(
    subject: str,
    topic: str = "",
    subtopic: str = "",
    statement: str = "",
    options: dict[str, str] | None = None,
) -> tuple[str, str]:
    """
    Maps any fragmented or AI-invented (topic, subtopic) into the clean canonical
    SUBJECT_TAXONOMY pair for `subject`, preserving exact canonical pairs untouched.
    """
    tax_list = SUBJECT_TAXONOMY.get(subject)
    if not tax_list:
        return (topic or "Geral").strip(), (subtopic or "").strip()

    t_clean = str(topic or "").strip()
    s_clean = str(subtopic or "").strip()
    t_norm = db._normalize_text(t_clean)
    s_norm = db._normalize_text(s_clean)

    # 1) Already an exact canonical (topic, subtopic) pair -> return with exact canonical casing!
    for canon_t, sub_list in tax_list:
        if db._normalize_text(canon_t) == t_norm:
            for canon_s, _kws in sub_list:
                if db._normalize_text(canon_s) == s_norm:
                    return canon_t, canon_s

    # 2) Score against SUBJECT_TAXONOMY[subject], giving extra weight to topic/subtopic hints
    opts_blob = " ".join(str(v) for v in (options or {}).values()) if options else ""
    hint_norm = db._normalize_text(f"{t_clean} {s_clean}")
    hint_padded = f" {hint_norm} "
    hint_tokens = set(hint_norm.split())

    body_norm = db._normalize_text(f"{statement[:1500]} {opts_blob[:500]}")
    body_padded = f" {body_norm} "
    body_tokens = set(body_norm.split())

    best_t, best_s = tax_list[0][0], (tax_list[0][1][0][0] if tax_list[0][1] else "")
    best_score = -1
    for canon_t, sub_list in tax_list:
        ct_norm = db._normalize_text(canon_t)
        base_t_bonus = 4 if (ct_norm and (ct_norm in hint_norm or (t_norm and t_norm in ct_norm))) else 0
        for canon_s, kws in sub_list:
            score = base_t_bonus
            cs_norm = db._normalize_text(canon_s)
            if cs_norm and s_norm and (cs_norm in hint_norm or s_norm in cs_norm):
                score += 6
            for kw in kws:
                if _kw_matches(kw, hint_padded, hint_tokens):
                    score += 6 if " " in kw else 4
                if _kw_matches(kw, body_padded, body_tokens):
                    score += 2 if " " in kw else 1
            if score > best_score:
                best_score = score
                best_t = canon_t
                best_s = canon_s
    return best_t, best_s


def normalize_all_questions_taxonomy() -> dict[str, int]:
    """Reclassifies all non-canonical/fragmented question topics & subtopics in SQLite into clean SUBJECT_TAXONOMY pairs."""
    canonical_pairs: dict[str, set[tuple[str, str]]] = {}
    for subj, tax_list in SUBJECT_TAXONOMY.items():
        pairs: set[tuple[str, str]] = set()
        for canon_t, sub_list in tax_list:
            for canon_s, _ in sub_list:
                pairs.add((canon_t, canon_s))
        canonical_pairs[subj] = pairs

    updated = 0
    checked = 0
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT id, subject, topic, subtopic, statement, options_json FROM questions"
        ).fetchall()
        checked = len(rows)
        updates: list[tuple[str, str, int]] = []
        for r in rows:
            subj = str(r["subject"] or "")
            t_cur = str(r["topic"] or "")
            s_cur = str(r["subtopic"] or "")
            if subj in canonical_pairs and (t_cur, s_cur) in canonical_pairs[subj]:
                continue
            try:
                opts = json.loads(r["options_json"] or "{}") if r["options_json"] else {}
            except Exception:
                opts = {}
            new_t, new_s = canonicalize_topic_subtopic(
                subj, t_cur, s_cur, str(r["statement"] or ""), opts if isinstance(opts, dict) else {}
            )
            if new_t != t_cur or new_s != s_cur:
                updates.append((new_t, new_s, int(r["id"])))
        if updates:
            conn.executemany("UPDATE questions SET topic = ?, subtopic = ? WHERE id = ?", updates)
            updated = len(updates)
    return {"checked": checked, "updated": updated}


def _classify_subject_topic_subtopic(
    raw_materias: list[str] | None,
    raw_area: str | None,
    text: str,
    banca: str,
    options: dict[str, str] | None = None,
) -> tuple[str, str, str]:
    """
    Whole-word classifier returning (subject, primary_topic, secondary_subtopic).
    Never outputs 'Redação' or 'Língua Portuguesa' (consolidated into 'Linguagens e Interpretação',
    with distinct 'Literatura', 'Artes', 'Sociologia', and 'Filosofia').
    """
    subject = ""
    for m in (raw_materias or []):
        m_low = db._normalize_text(str(m))
        if m_low in ("redacao", "redação"):
            continue
        mapped = _RAW_MATERIA_MAP.get(m_low)
        if mapped:
            subject = mapped
            break

    if not subject:
        if banca in ("obmep", "ufrj_calculo"):
            subject = "Matemática"
        elif banca == "obf":
            subject = "Física"
        elif banca == "obq":
            subject = "Química"

    opts_blob = " ".join(str(v) for v in (options or {}).values()) if options else ""
    full_blob = f"{text[:1500]} {opts_blob[:600]}"
    norm = db._normalize_text(full_blob)
    padded = f" {norm} "
    token_set = set(norm.split())

    area_candidates: list[str] | None = None
    if not subject and raw_area:
        a = str(raw_area).lower()
        if "natureza" in a:
            area_candidates = ["Física", "Química", "Biologia"]
        elif "humanas" in a:
            area_candidates = ["História", "Geografia", "Filosofia", "Sociologia"]
        elif "linguagens" in a:
            area_candidates = ["Linguagens e Interpretação", "Literatura", "Artes", "Inglês", "Espanhol"]
        elif "matematica" in a:
            subject = "Matemática"

    if not subject:
        en_hits = sum(1 for w in ("the", "and", "that", "with", "from", "which", "have", "this", "their", "would") if w in token_set)
        pt_only = {"nao", "sao", "tambem", "voce", "voces", "pelo", "pela", "pelos", "pelas", "isso", "atraves", "entao", "estao", "foram", "numa", "desta", "deste", "alem", "apos"}
        es_markers = {"los", "las", "del", "pero", "muy", "tambien", "segun", "espanol", "hacia", "ella", "ellos", "ellas", "nosotros", "estan", "tiene", "tienen", "puede", "pueden", "hacer", "solo", "uno", "una", "unos", "unas", "porque", "desde", "todo", "todos", "espanola", "habla", "esta", "este", "estos", "estas", "quien", "donde", "cuando", "sino", "aunque", "mientras"}
        es_strong = {"los", "las", "pero", "muy", "tambien", "segun", "espanol", "hacia", "ellos", "nosotros", "estan", "tiene", "tienen", "puede", "pueden", "hacer", "unos", "unas", "sino", "aunque", "mientras", "espanola", "quien", "donde"}
        es_hits = sum(1 for w in es_markers if w in token_set)
        es_strong_hits = sum(1 for w in es_strong if w in token_set)
        has_pt = bool(pt_only & token_set)
        if en_hits >= 4:
            subject = "Inglês"
        elif (es_strong_hits >= 2 and not has_pt) or (es_strong_hits >= 4 and es_hits >= 6):
            subject = "Espanhol"

    if not subject:
        candidates = area_candidates or list(SUBJECT_TAXONOMY.keys())
        best_subj = ""
        best_score = 0
        for cand in candidates:
            score = 0
            for _pt, sub_list in SUBJECT_TAXONOMY.get(cand, []):
                for _st, kws in sub_list:
                    for kw in kws:
                        if _kw_matches(kw, padded, token_set):
                            # Multi-word specific terms weigh more than single words
                            score += 2 if " " in kw else 1
            if score > best_score:
                best_score = score
                best_subj = cand
        if best_subj and best_score > 0:
            subject = best_subj
        elif area_candidates:
            subject = area_candidates[0]
        else:
            subject = "Linguagens e Interpretação"

    # Match primary topic & secondary subtopic inside chosen subject
    best_topic = "Geral"
    best_subtopic = ""
    best_score = 0
    for pt, sub_list in SUBJECT_TAXONOMY.get(subject, []):
        for st, kws in sub_list:
            score = sum((2 if " " in kw else 1) for kw in kws if _kw_matches(kw, padded, token_set))
            if score > best_score:
                best_score = score
                best_topic = pt
                best_subtopic = st

    if best_topic == "Geral" and subject in SUBJECT_TAXONOMY and SUBJECT_TAXONOMY[subject]:
        best_topic = SUBJECT_TAXONOMY[subject][0][0]
        if SUBJECT_TAXONOMY[subject][0][1]:
            best_subtopic = SUBJECT_TAXONOMY[subject][0][1][0][0]

    return subject, best_topic, best_subtopic


# ---------------------------------------------------------------------------
# Rich Pedagogical Content Resolution Engine (Offline Concept Encyclopedia + AI)
# ---------------------------------------------------------------------------

_CONCEPT_GLOSSARY: dict[str, tuple[str, str]] = {
    # Figuras de Linguagem & Estilística
    "hipalage": ("Hipálage", "Atribui a um termo da frase uma qualidade ou característica que, logicamente, pertence a outro termo próximo no contexto (ex.: 'soberbo terno', transferindo a soberba da pessoa para a roupa)."),
    "litotes": ("Lítotes", "Suaviza uma afirmação negando o seu contrário (ex.: 'não é nada bobo' para dizer que alguém é muito esperto)."),
    "hiperbato": ("Hipérbato", "Inverte drasticamente a ordem direta dos termos da oração (sujeito + verbo + complementos), comum na poesia clássica e no Hino Nacional."),
    "anacoluto": ("Anacoluto", "Quebra a estrutura sintática da frase deixando um termo solto, sem função sintática ligada ao restante da oração."),
    "anastrofe": ("Anástrofe", "Inversão suave de termos imediatamente vizinhos na frase (como antepor o determinante/complemento ao termo determinado)."),
    "metafora": ("Metáfora", "Estabelece uma comparação implícita por semelhança de sentido, sem usar conectivo comparativo ('como', 'tal qual')."),
    "metonimia": ("Metonímia", "Substitui uma palavra por outra com relação de contiguidade lógica (ex.: autor pela obra, parte pelo todo, marca pelo produto)."),
    "ironia": ("Ironia", "Afirma o oposto do que realmente se pretende comunicar, produzindo efeito crítico ou humorístico dependente do contexto."),
    "paradoxo": ("Paradoxo", "Reúne ideias logicamente contraditórias em um mesmo enunciado para expressar uma verdade complexa."),
    "antitese": ("Antítese", "Aproxima palavras ou expressões de sentidos opostos para reforçar contraste."),
    "eufemismo": ("Eufemismo", "Suaviza uma expressão desagradável, dura ou chocante usando termos mais brandos."),
    "hiperbole": ("Hipérbole", "Exagera intencionalmente uma ideia ou característica para dar ênfase expressiva."),
    "sinestesia": ("Sinestesia", "Mistura percepções ligadas a diferentes órgãos dos sentidos (ex.: 'voz doce', 'cores quentes')."),
    "personificacao": ("Personificação (Prosopopeia)", "Atribui características, sentimentos ou ações humanas a seres inanimados ou irracionais."),
    "prosopopeia": ("Prosopopeia (Personificação)", "Atribui características ou ações humanas a seres inanimados ou não humanos."),
    "pleonasmo": ("Pleonasmo", "Repete uma ideia já contida em outro termo da frase, com efeito estilístico (ou vício, se desnecessário)."),
    "elipse": ("Elipse", "Omissão de um termo facilmente identificável pelo contexto ou pela desinência verbal."),
    "zeugma": ("Zeugma", "Tipo de elipse em que se omite um termo que já foi expresso anteriormente na frase."),
    "crase": ("Crase", "Fusão da preposição 'a' com o artigo definido feminino 'a(s)' ou com o 'a' inicial dos pronomes demonstrativos aquele(s)/aquela(s)/aquilo."),
    "intertextualidade": ("Intertextualidade", "Diálogo explícito ou implícito entre dois ou mais textos (por citação, paródia, paráfrase ou alusão)."),
    "variacao linguistica": ("Variação Linguística", "Mudanças naturais da língua conforme região, contexto social, época histórica ou grau de formalidade."),
    # Literatura
    "barroco": ("Barroco", "Movimento do século XVII marcado pelo conflito entre o espiritual e o terreno (antropocentrismo × teocentrismo), uso intenso de antíteses, paradoxos, cultismo e conceptismo."),
    "arcadismo": ("Arcadismo", "Estilo do século XVIII ligado ao Iluminismo, que valoriza simplicidade, natureza idealizada (bucolismo), fuga da cidade (fugere urbem) e equilíbrio clássico (carpe diem)."),
    "romantismo": ("Romantismo", "Movimento do século XIX centrado na subjetividade, emoção, idealização amorosa/nacionalista (indianismo), escapismo e crítica abolicionista na 3ª geração."),
    "realismo": ("Realismo", "Escola literária do final do século XIX que rompe com a idealização romântica, priorizando análise psicológica, objetividade, ironia e crítica às hipocrisias burguesas (Machado de Assis)."),
    "naturalismo": ("Naturalismo", "Vertente radical do Realismo influenciada pelo determinismo biológico e social, retratando personagens moldados pelo meio, raça e momento histórico (Aluísio Azevedo)."),
    "parnasianismo": ("Parnasianismo", "Poesia do final do século XIX voltada ao rigor formal ('arte pela arte'), métrica perfeita, rimas ricas e descritivismo impessoal."),
    "simbolismo": ("Simbolismo", "Poesia voltada ao mistério, espiritualidade, musicalidade (aliterações/assonâncias) e sinestesia, reagindo ao racionalismo cientificista."),
    "modernismo": ("Modernismo", "Movimento inaugurado em 1922 que rompe com o academicismo, adota verso livre, linguagem coloquial brasileira, antropofagia cultural e engajamento social na 2ª fase."),
    # Artes
    "cubismo": ("Cubismo", "Vanguarda (Picasso/Braque) que fragmenta objetos em formas geométricas e apresenta múltiplos pontos de vista simultâneos na mesma superfície."),
    "surrealismo": ("Surrealismo", "Vanguarda inspirada na psicanálise de Freud que explora o inconsciente, os sonhos e o automatismo psíquico (Dalí, Magritte)."),
    "expressionismo": ("Expressionismo", "Vanguarda focada na deformação subjetiva da realidade para exteriorizar angústias, emoções intensas e críticas sociais."),
    "impressionismo": ("Impressionismo", "Movimento pictórico que capta as variações instantâneas da luz natural e das cores com pinceladas soltas, geralmente ao ar livre (Monet)."),
    "dadaismo": ("Dadaísmo", "Vanguarda antiarte nascida durante a 1ª Guerra Mundial que questiona o conceito tradicional de obra de arte com ironia e objetos prontos (ready-mades de Duchamp)."),
    "arte contemporanea": ("Arte Contemporânea", "Produção artística que ultrapassa os suportes tradicionais, incorporando instalações, performances, participação do público e crítica social/conceitual."),
    # Filosofia
    "socrates": ("Sócrates", "Método dialético baseado na ironia (desconstruir falsas certezas) e na maiêutica (conduzir o interlocutor a construir o conhecimento racional por si mesmo)."),
    "platao": ("Platão", "Dualismo entre o Mundo Sensível (aparências mutáveis captadas pelos sentidos) e o Mundo Inteligível (Ideias/Formas eternas e perfeitas alcançadas pela razão)."),
    "aristoteles": ("Aristóteles", "Conhecimento parte da experiência sensível; ética baseada na busca da felicidade (eudaimonia) pela virtude como justa medida (meio-termo) e política voltada ao bem comum."),
    "descartes": ("René Descartes", "Racionalismo moderno fundamentado na dúvida metódica e no 'Penso, logo existo' (cogito), tomando a razão clara e distinta como base segura da ciência."),
    "kant": ("Immanuel Kant", "Revolução copernicana na epistemologia (síntese entre razão e experiência) e ética deontológica guiada pelo dever racional universal (imperativo categórico)."),
    "maquiavel": ("Nicolau Maquiavel", "Separa a política da moral religiosa tradicional; o governante deve aliar habilidade (virtù) à leitura das circunstâncias (fortuna) para manter a estabilidade do Estado."),
    "nietzsche": ("Friedrich Nietzsche", "Crítica radical à moral tradicional e à metafísica platônico-cristã, propondo a transvaloração dos valores e a afirmação ativa da vida."),
    "foucault": ("Michel Foucault", "Analisa como o poder circula em microrelações sociais, instituições disciplinares (escolas, prisões, hospitais) e discursos que produzem saberes e subjetividades."),
    "hannah arendt": ("Hannah Arendt", "Reflete sobre o totalitarismo, a esfera pública política e a 'banalidade do mal' — quando indivíduos cometem atrocidades pela ausência de pensamento crítico."),
    # Sociologia
    "durkheim": ("Émile Durkheim", "Define os fatos sociais como objeto da Sociologia — dotados de coercitividade, exterioridade e generalidade — e distingue solidariedade mecânica e orgânica."),
    "weber": ("Max Weber", "Sociologia compreensiva centrada na ação social dotada de sentido subjetivo, tipos ideais, racionalização burocrática e desencantamento do mundo."),
    "marx": ("Karl Marx", "Materialismo histórico-dialético: a história move-se pela luta de classes ligada aos meios de produção, geração de mais-valia e alienação do trabalhador."),
    "industria cultural": ("Indústria Cultural", "Conceito da Escola de Frankfurt (Adorno e Horkheimer) que descreve a padronização da cultura como mercadoria voltada ao consumo massivo e à conformidade social."),
    "etnocentrismo": ("Etnocentrismo", "Tendência de julgar outras culturas tomando os valores do próprio grupo como padrão único ou superior, em oposição ao relativismo cultural."),
    "bourdieu": ("Pierre Bourdieu", "Analisa a reprodução das desigualdades por meio do habitus (disposições incorporadas) e dos capitais econômico, social, cultural e simbólico."),
    # Ciências da Natureza & Matemática
    "cinematica": ("Cinemática", "Estuda o movimento sem considerar suas causas: velocidade média (Vm = ΔS/Δt), aceleração (a = Δv/Δt), MRU, MRUV e equação de Torricelli (v² = v₀² + 2aΔS)."),
    "newton": ("Leis de Newton", "1ª Lei (Inércia), 2ª Lei (F_R = m·a) e 3ª Lei (Ação e Reação, forças de mesmo módulo e sentidos opostos em corpos distintos)."),
    "empuxo": ("Princípio de Arquimedes (Empuxo)", "Todo corpo imerso em um fluido sofre uma força vertical para cima igual ao peso do volume de fluido deslocado (E = d_fluido · V_submerso · g)."),
    "ohm": ("Leis de Ohm e Circuitos", "U = R·i (1ª Lei de Ohm); potência elétrica P = U·i = R·i² = U²/R; em série somam-se as resistências, em paralelo soma-se o inverso."),
    "estequiometria": ("Estequiometria", "Relaciona quantitativamente reagentes e produtos por meio da equação química balanceada e das proporções molares (n = m/M)."),
    "equilibrio quimico": ("Equilíbrio Químico e Le Chatelier", "No equilíbrio dinâmico, as velocidades direta e inversa se igualam; perturbações de concentração, pressão ou temperatura deslocam o equilíbrio para minimizar a alteração."),
    "eutrofizacao": ("Eutrofização", "Excesso de nutrientes (N e P) na água causa proliferação de algas, bloqueio da luz, morte de organismos e aumento de bactérias aeróbicas que consomem o O₂ dissolvido."),
    "fotossintese": ("Fotossíntese", "Processo autótrofo nos cloroplastos que converte CO₂ e H₂O em glicose e O₂ usando energia luminosa (fase fotoquímica + ciclo de Calvin)."),
    "probabilidade": ("Probabilidade", "Razão entre o número de casos favoráveis e o número total de casos igualmente possíveis (P = favoráveis / totais), aplicando regras do 'E' (multiplicação) e do 'OU' (soma)."),
}

_TOPIC_CONCEPT_GUIDE: dict[str, str] = {
    "Interpretação e Gêneros Textuais": "Nas questões de interpretação e gêneros textuais, identifique primeiro o objetivo comunicativo do texto, o público-alvo e os marcadores linguísticos (verbos, conectivos e tom do enunciador) que sustentam a ideia central sem extrapolar o que está escrito.",
    "Estilística e Semântica": "A estilística analisa os recursos expressivos e figuras de linguagem usados para produzir efeitos de sentido, enquanto a semântica observa escolhas lexicais, conotação, denotação e relações de significado no contexto.",
    "Sintaxe e Coesão": "Na análise sintática e de coesão, observe as relações de dependência entre orações, a regência dos verbos/nomes, a concordância e o papel lógico dos conectivos (causa, concessão, consequência, oposição).",
    "Escolas Literárias Brasileiras": "Relacione o trecho ao contexto histórico-cultural do movimento literário: observe a postura do eu lírico ou narrador, o tratamento formal da linguagem e os temas característicos do período.",
    "Teoria e Gêneros Literários": "Observe os elementos estruturais da obra (foco narrativo, voz poética, tempo, espaço e construção estilística) para compreender como a forma reforça o sentido literário.",
    "História da Arte e Vanguardas": "Analise a obra considerando seu contexto histórico, as rupturas técnicas/estéticas propostas pelo movimento artístico e o diálogo entre forma, suporte e crítica cultural.",
    "Música, Teatro, Dança e Cinema": "Nas linguagens cênicas, musicais e audiovisuais, observe como ritmo, encenação, montagem e contexto sociocultural constroem sentidos e identidades coletivas.",
    "Filosofia Antiga e Medieval": "Identifique o problema filosófico central (origem do conhecimento, ética, política ou relação fé/razão) e o conceito específico defendido pelo pensador citado.",
    "Filosofia Moderna e Contemporânea": "Relacione a tese do texto ao debate filosófico moderno/contemporâneo (epistemologia, contrato social, autonomia moral ou relações de poder) diferenciando a posição do autor das visões opostas.",
    "Teoria Sociológica Clássica e Contemporânea": "Identifique o conceito sociológico mobilizado (fato social, ação social, estrutura de classes, habitus ou modernidade líquida) e como ele explica o comportamento coletivo.",
    "Sociedade, Cultura, Trabalho e Cidadania": "Analise o fenômeno social evitando explicações de senso comum: relacione cultura, instituições, relações de trabalho e direitos de cidadania às estruturas históricas.",
    "Mecânica": "Identifique os dados fornecidos, padronize as unidades no SI, desenhe o diagrama de forças ou trajetória e aplique as equações de Cinemática, Leis de Newton, Conservação de Energia ou Hidrostática.",
    "Termologia": "Diferencie calor sensível (Q = m·c·ΔT) de calor latente (Q = m·L) e verifique as transformações gasosas (PV = nRT) e leis da Termodinâmica.",
    "Ondulatória e Óptica": "Aplique a equação fundamental da ondulatória (v = λ·f) e verifique os fenômenos envolvidos (reflexão, refração, difração, interferência ou formação de imagens em espelhos/lentes).",
    "Eletromagnetismo": "Analise se o circuito está em série ou paralelo, aplique U = R·i e P = U·i, ou verifique as leis de Coulomb, força magnética e indução de Faraday.",
    "Química Geral e Inorgânica": "Verifique a estrutura atômica, polaridade das ligações e o comportamento ácido-base ou de oxirredução (variação de NOX) das substâncias envolvidas.",
    "Físico-Química": "Monte e balanceie a equação química, converta massas/volumes para mols e analise a variação de entalpia, concentração, equilíbrio (Le Chatelier) ou potenciais eletroquímicos.",
    "Química Orgânica": "Identifique a cadeia principal, os grupos funcionais presentes, o tipo de isomeria (plana ou espacial) e o mecanismo da reação orgânica descrita.",
    "Ecologia": "Relacione as interações entre organismos, o fluxo unidirecional de energia, a ciclagem de matéria e os impactos antrópicos sobre os ecossistemas.",
    "Citologia e Bioquímica": "Conecte a estrutura da organela ou biomolécula à sua função metabólica específica (respiração, fotossíntese, síntese proteica ou transporte de membrana).",
    "Genética e Evolução": "Determine os genótipos a partir do padrão de herança (dominante, recessivo, ligado ao sexo) ou aplique o princípio da seleção natural sobre variações pré-existentes.",
    "Fisiologia e Saúde": "Identifique o sistema fisiológico ou agente etiológico envolvido, relacionando o mecanismo biológico às formas de prevenção e homeostase.",
    "Aritmética e Matemática Básica": "Traduza o problema para razões, proporções ou fatores multiplicativos percentuais, mantendo atenção rigorosa às unidades de medida.",
    "Álgebra e Funções": "Modele a situação por uma função ou equação, identifique coeficientes, raízes, vértice ou propriedades de logaritmos/progressões.",
    "Geometria": "Identifique as relações métricas, semelhança de figuras, teorema de Pitágoras, trigonometria ou fórmulas de área/volume compatíveis com o enunciado.",
    "Probabilidade e Estatística": "Organize os dados (ordenando para mediana ou separando casos favoráveis e totais) e verifique se os eventos são independentes ou mutuamente exclusivos.",
    "História do Brasil": "Situe o acontecimento no período histórico brasileiro (Colônia, Império ou República) e relacione interesses econômicos, estrutura social e projetos políticos da época.",
    "História Geral": "Conecte o evento histórico às suas causas estruturais e desdobramentos políticos, econômicos e culturais no cenário internacional.",
    "Geografia Física": "Relacione fatores naturais (clima, relevo, latitude, massas de ar e hidrografia) aos processos ambientais e espaciais descritos no enunciado.",
    "Geografia Humana e Geopolítica": "Analise a dinâmica espacial considerando urbanização, redes econômicas, fluxos migratórios e relações geopolíticas contemporâneas.",
}


_CALC_SUBJECTS = {"Física", "Química", "Matemática"}

_QUANTITY_RE = re.compile(
    r"(?<!\w)(?:R\$\s*)?\d+(?:[.,]\d+)?(?:\s*[×x]\s*10\^?[-−+]?\d+)?\s*"
    r"(?:km/h|m/s²|m/s2|m/s|cm/s|kg/m³|g/cm³|g/mol|mol/L|mol|mL|cm³|m³|cm²|m²|km²|"
    r"kWh|kW|MW|mW|W|kJ|J|kcal|cal|kPa|Pa|atm|mmHg|MHz|kHz|Hz|mA|A|kV|V|kΩ|Ω|"
    r"kN|N|kg|mg|g|km|cm|mm|nm|m|h|min|ms|s|°C|K|%|L|rad|°)(?![A-Za-zÀ-ÿ])",
    flags=re.IGNORECASE,
)


def _extract_statement_quantities(statement: str, limit: int = 8) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for m in _QUANTITY_RE.finditer(statement or ""):
        token = re.sub(r"\s+", " ", m.group(0)).strip()
        key = token.lower()
        if key not in seen:
            seen.add(key)
            found.append(token)
            if len(found) >= limit:
                break
    return found


def build_pedagogical_resolution(
    subject: str,
    topic: str,
    subtopic: str,
    statement: str,
    options: dict[str, str],
    correct_option: str,
    exam_name: str,
    exam_year: int,
) -> tuple[str, str]:
    """
    Generates an informative, content-explaining (bizu_solution, detailed_solution) pair
    grounded in the actual concepts present in the statement and alternatives.
    Includes structured step-by-step calculation blocks for Física, Química, and Matemática.
    """
    corr = str(correct_option or "A").strip().upper()[:1]
    corr_text = (options or {}).get(corr, "").strip()
    if corr_text.lower().startswith("alternativa "):
        corr_text = ""

    combined_norm = db._normalize_text(f"{statement[:1500]} {' '.join((options or {}).values())}")
    padded = f" {combined_norm} "
    tokens = set(combined_norm.split())
    corr_norm = db._normalize_text(corr_text)
    corr_tokens = set(corr_norm.split())

    # 1) Find concepts directly matching the correct alternative first, then the statement/other options
    corr_concepts: list[tuple[str, str]] = []
    other_concepts: list[tuple[str, str]] = []
    for kw, (title, desc) in _CONCEPT_GLOSSARY.items():
        if corr_norm and _kw_matches(kw, f" {corr_norm} ", corr_tokens):
            corr_concepts.append((title, desc))
        elif _kw_matches(kw, padded, tokens):
            other_concepts.append((title, desc))

    topic_guide = _TOPIC_CONCEPT_GUIDE.get(
        topic,
        f"Para resolver questões de {subject} sobre {topic}"
        + (f" ({subtopic})" if subtopic else "")
        + ", relacione diretamente os conceitos centrais do tema às evidências apresentadas no enunciado.",
    )

    is_calc_subject = subject in _CALC_SUBJECTS
    quantities = _extract_statement_quantities(statement) if is_calc_subject else []

    lines: list[str] = []
    lines.append(f"Conteúdo cobrado: {subject} — {topic}" + (f" ({subtopic})" if subtopic else "") + ".")

    if corr_concepts:
        c_title, c_desc = corr_concepts[0]
        lines.append(f"Explicação do conteúdo ({c_title}): {c_desc}")
        bizu = f"Bizu ({c_title}): {c_desc} Gabarito oficial: {corr}."
    elif other_concepts:
        c_title, c_desc = other_concepts[0]
        lines.append(f"Explicação do conteúdo ({c_title}): {c_desc}")
        bizu = f"Bizu ({c_title}): {c_desc}"
    else:
        lines.append(f"Explicação do conteúdo: {topic_guide}")
        bizu = f"Bizu ({subtopic or topic}): {topic_guide}"

    if is_calc_subject and quantities:
        calc_block = [
            "Roteiro organizado do cálculo:",
            f"1. Dados identificados no enunciado: {', '.join(quantities)}.",
            f"2. Relação / Princípio aplicado: {topic_guide}",
            (
                f"3. Substituição e verificação: padronize as unidades de medida, substitua os dados na relação de {subtopic or topic} "
                f"e confira o resultado correspondente à alternativa {corr}"
                + (f' ("{corr_text}").' if corr_text else ".")
            ),
        ]
        lines.append("\n".join(calc_block))

    if corr_text:
        lines.append(f"Análise da alternativa correta ({corr}): \"{corr_text}\" atende diretamente ao comando da questão segundo o gabarito oficial ({exam_name} {exam_year}).")
    else:
        lines.append(f"Gabarito oficial ({exam_name} {exam_year}): alternativa {corr}.")

    # Contrast distractor concepts when options name specific concepts (e.g. figuras de linguagem, filosofos, escolas)
    distractor_notes: list[str] = []
    for letter, opt_val in sorted((options or {}).items()):
        if letter == corr or not opt_val:
            continue
        o_norm = db._normalize_text(opt_val)
        o_toks = set(o_norm.split())
        for kw, (title, desc) in _CONCEPT_GLOSSARY.items():
            if _kw_matches(kw, f" {o_norm} ", o_toks):
                distractor_notes.append(f"• {letter}) {title}: {desc}")
                break
    if distractor_notes:
        lines.append("Por que as demais alternativas não se aplicam:\n" + "\n".join(distractor_notes[:4]))
    elif corr_concepts and not (is_calc_subject and quantities):
        lines.append(f"Dica de revisão: {topic_guide}")

    return bizu[:600], "\n\n".join(lines)[:3200]


def _explain_question_gemini_sync(api_key: str, model: str, q: dict[str, Any]) -> tuple[str, str]:
    client = genai.Client(api_key=api_key)
    opts_str = "\n".join(f"{k}) {v}" for k, v in sorted((q.get("options") or {}).items()))
    subj = str(q.get("subject") or "").strip()
    is_calc = subj in _CALC_SUBJECTS

    if is_calc:
        detailed_instructions = (
            '- "detailed_solution": explicação didática completa e organizada em blocos claros, usando texto limpo (sem LaTeX quebrado; use símbolos legíveis como ·, ², ³, √, Δ, °, →, ÷):\n'
            "  Conteúdo cobrado: <Disciplina> — <Assunto> (<Subassunto>)\n\n"
            "  Explicação do conteúdo: <resumo teórico objetivo do princípio físico, químico ou matemático>\n\n"
            "  1. Dados fornecidos:\n"
            "  - Liste cada grandeza/valor dado com sua unidade e eventuais conversões (ex.: km/h → m/s, g → mol).\n\n"
            "  2. Fórmula / Princípio aplicado:\n"
            "  - Apresente claramente a fórmula ou relação utilizada.\n\n"
            "  3. Cálculos passo a passo:\n"
            "  - Desenvolva cada substituição e operação linha por linha, de maneira muito organizada e sem pular etapas, mantendo as unidades.\n\n"
            "  4. Análise da alternativa correta (<Letra>):\n"
            "  - Relacione o resultado final à alternativa correta e comente brevemente os erros mais comuns nos distratores.\n"
        )
    else:
        detailed_instructions = (
            '- "detailed_solution": explicação didática completa estruturada assim:\n'
            "  Conteúdo cobrado: <Disciplina> — <Assunto> (<Subassunto>)\n\n"
            "  Explicação do conteúdo: <explicação teórica clara do conceito cobrado na questão>\n\n"
            "  Análise da alternativa correta (<Letra>): <por que ela responde exatamente ao comando>\n\n"
            "  Por que as demais alternativas não se aplicam: <análise breve dos principais distratores>.\n"
        )

    prompt = (
        f"Você é um professor especialista em vestibulares brasileiros e concursos ({q.get('exam_name')} {q.get('exam_year')}).\n"
        f"Disciplina: {subj} | Assunto: {q.get('topic')} / {q.get('subtopic', '')}\n"
        f"Enunciado:\n{q.get('statement')}\n\n"
        f"Alternativas:\n{opts_str}\n\n"
        f"Gabarito oficial: {q.get('correct_option')}\n\n"
        "Responda em JSON válido com exatamente duas chaves:\n"
        '- "bizu_solution": resumo curto e direto (2 a 3 linhas) explicando o conceito-chave ou atalho de cálculo para acertar rápido.\n'
        f"{detailed_instructions}"
        "Responda SOMENTE com o objeto JSON."
    )
    inter = client.interactions.create(
        model=model,
        input=prompt,
        generation_config={"temperature": 0.25, "max_output_tokens": 1800},
    )
    raw = str(getattr(inter, "output_text", "") or "").strip()
    if not raw:
        texts = [
            getattr(o, "text", "")
            for o in (getattr(inter, "outputs", None) or [])
            if getattr(o, "type", None) == "text" and getattr(o, "text", "")
        ]
        raw = "\n".join(texts).strip()
    m = re.search(r"\{[\s\S]*\}", raw)
    if not m:
        raise ValueError("A IA não retornou JSON válido.")
    parsed = json.loads(m.group(0))
    return str(parsed.get("bizu_solution") or "").strip(), str(parsed.get("detailed_solution") or "").strip()


async def explain_question_with_ai(profile_id: int, question_id: int) -> dict[str, Any]:
    """Generates a deep pedagogical explanation for a question (uses Gemini when configured, else enriched concept engine) and caches it in SQLite."""
    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
    if not row:
        raise ValueError("Questão não encontrada.")
    q = db._decode_question_row(row)

    used_ai = False
    bizu, detailed = "", ""
    if GENAI_AVAILABLE:
        profile = db.get_profile(profile_id, include_secrets=True)
        api_key = ((profile or {}).get("gemini_api_key") or os.getenv("GEMINI_API_KEY") or "").strip()
        model = (profile or {}).get("gemini_model") or os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")
        if api_key:
            try:
                bizu, detailed = await asyncio.to_thread(_explain_question_gemini_sync, api_key, model, q)
                used_ai = bool(detailed)
            except Exception:
                used_ai = False

    if not detailed:
        bizu, detailed = build_pedagogical_resolution(
            subject=q.get("subject", "Geral"),
            topic=q.get("topic", "Geral"),
            subtopic=q.get("subtopic", ""),
            statement=q.get("statement", ""),
            options=q.get("options") or {},
            correct_option=q.get("correct_option", "A"),
            exam_name=q.get("exam_name", "ENEM"),
            exam_year=int(q.get("exam_year") or 2024),
        )

    with db.get_conn() as conn:
        conn.execute(
            "UPDATE questions SET bizu_solution = ?, detailed_solution = ? WHERE id = ?",
            (bizu, detailed, question_id),
        )
    return {
        "question_id": question_id,
        "used_ai": used_ai,
        "bizu_solution": bizu,
        "detailed_solution": detailed,
    }


# ---------------------------------------------------------------------------
# Real Binary PDF Export (fpdf2) — Clean Header (No Author/Time), Gabarito + Resolução Only (No Bizu)
# ---------------------------------------------------------------------------


def _find_unicode_fonts() -> tuple[str | None, str | None]:
    candidates = [
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/TTF/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"),
        ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
        ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ]
    for reg, bold in candidates:
        if os.path.exists(reg):
            return reg, (bold if os.path.exists(bold) else reg)
    return None, None


_MINIMAL_LOGO_PNG_CACHE: bytes | None = None
_PDF_FONT_CMAP_CACHE: dict[str, set[int]] = {}


def _get_font_cmap(font_path: str | None) -> set[int] | None:
    if not font_path:
        return None
    if font_path in _PDF_FONT_CMAP_CACHE:
        return _PDF_FONT_CMAP_CACHE[font_path]
    try:
        from fontTools.ttLib import TTFont

        with TTFont(font_path, lazy=True) as tt:
            cmap = set(tt.getBestCmap().keys())
        _PDF_FONT_CMAP_CACHE[font_path] = cmap
        return cmap
    except Exception:
        return None


def _get_minimal_logo_png_bytes() -> bytes | None:
    """Returns a compact, softly rounded PNG of the Legacy logo for crisp minimalist PDF headers."""
    global _MINIMAL_LOGO_PNG_CACHE
    if _MINIMAL_LOGO_PNG_CACHE is not None:
        return _MINIMAL_LOGO_PNG_CACHE or None

    logo_path = db.BASE_DIR / "static" / "img" / "logo-legacy.png"
    if not logo_path.exists():
        _MINIMAL_LOGO_PNG_CACHE = b""
        return None
    try:
        from PIL import Image, ImageDraw

        with Image.open(logo_path) as img:
            im = img.convert("RGBA").resize((160, 160), Image.Resampling.LANCZOS)
            mask = Image.new("L", im.size, 0)
            draw = ImageDraw.Draw(mask)
            draw.rounded_rectangle([(0, 0), (159, 159)], radius=32, fill=255)
            im.putalpha(mask)
            buf = io.BytesIO()
            im.save(buf, format="PNG", optimize=True)
            _MINIMAL_LOGO_PNG_CACHE = buf.getvalue()
            return _MINIMAL_LOGO_PNG_CACHE
    except Exception:
        try:
            _MINIMAL_LOGO_PNG_CACHE = logo_path.read_bytes()
            return _MINIMAL_LOGO_PNG_CACHE
        except Exception:
            _MINIMAL_LOGO_PNG_CACHE = b""
            return None


def _pdf_safe_text(text: str, unicode_ready: bool, font_cmap: set[int] | None = None) -> str:
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\t", "  ")
    # Strip PDF-scrape artifacts and normalize math alphanumerics so fpdf2 never renders stray symbols
    s = re.sub(r"[\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]", "", s)
    s = s.replace("\u00a0", " ").replace("¬", "")
    s = re.sub(r"\s*#{3,}\s*", " ", s)
    s = re.sub(
        r"[\U0001d400-\U0001d7ff]",
        lambda m: unicodedata.normalize("NFKC", m.group(0)),
        s,
    )
    # Remove any non-BMP characters (e.g. emojis / supplementary PUA) unsupported by DejaVuSans
    s = re.sub(r"[\U00010000-\U0010ffff]", "", s)
    if unicode_ready:
        if font_cmap:
            out_chars: list[str] = []
            for ch in s:
                cp = ord(ch)
                if cp < 32 or cp in font_cmap:
                    out_chars.append(ch)
                else:
                    # Try NFKC decomposition (e.g. ligatures/math forms) before dropping unsupported glyphs
                    decomposed = unicodedata.normalize("NFKC", ch)
                    for dch in decomposed:
                        if ord(dch) < 32 or ord(dch) in font_cmap:
                            out_chars.append(dch)
            s = "".join(out_chars)
        return s
    return s.encode("latin-1", errors="replace").decode("latin-1")


QUESTION_IMAGES_ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets" / "question_images"
QUESTION_IMAGES_CACHE_DIR = db.BASE_DIR / "data" / "question_images"


def _detect_image_mime(raw: bytes) -> str:
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return "image/png"


def resolve_question_image_bytes(image_url: str, timeout: float = 12.0) -> tuple[bytes, str] | None:
    """
    Resolves a question's image_url to (image_bytes, mime_type) using bundled assets or persistent local cache:
    - /api/question-images/local/<filename> -> assets/question_images/<filename> (100% offline)
    - /api/question-images/bsvaz/<row_idx>  -> cached from bsvaz/banco-de-questoes (com_imagem)
    - /api/question-images/unesp/<filename> -> cached from lubashima/UNESP-University_Entrance_Exam-PTBR
    """
    url = str(image_url or "").strip()
    if not url:
        return None

    m_local = re.match(r"^/api/question-images/local/([A-Za-z0-9._-]+)$", url)
    if m_local:
        fp = QUESTION_IMAGES_ASSETS_DIR / Path(m_local.group(1)).name
        if fp.exists() and fp.is_file():
            raw = fp.read_bytes()
            return raw, _detect_image_mime(raw)
        return None

    m_bsvaz = re.match(r"^/api/question-images/bsvaz/(\d+)$", url)
    if m_bsvaz:
        row_idx = int(m_bsvaz.group(1))
        if row_idx < 0 or row_idx > 200000:
            return None
        QUESTION_IMAGES_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_fp = QUESTION_IMAGES_CACHE_DIR / f"bsvaz_{row_idx}.img"
        if cache_fp.exists() and cache_fp.stat().st_size > 200:
            raw = cache_fp.read_bytes()
            return raw, _detect_image_mime(raw)
        try:
            with httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": "LegacyStudyApp/3.0"}) as client:
                meta_url = (
                    "https://datasets-server.huggingface.co/rows"
                    f"?dataset=bsvaz/banco-de-questoes&config=com_imagem&split=train&offset={row_idx}&length=1"
                )
                r = client.get(meta_url)
                if r.status_code != 200:
                    return None
                rows = (r.json() or {}).get("rows") or []
                if not rows:
                    return None
                img_obj = (rows[0].get("row") or {}).get("imagem")
                src_url = img_obj.get("src") if isinstance(img_obj, dict) else None
                if not src_url:
                    return None
                r_img = client.get(src_url)
                if r_img.status_code != 200 or len(r_img.content) < 200:
                    return None
                cache_fp.write_bytes(r_img.content)
                return r_img.content, _detect_image_mime(r_img.content)
        except Exception:
            return None

    m_unesp = re.match(r"^/api/question-images/unesp/([A-Za-z0-9._-]+)$", url)
    if m_unesp:
        fname = Path(m_unesp.group(1)).name
        QUESTION_IMAGES_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_fp = QUESTION_IMAGES_CACHE_DIR / f"unesp_{fname}"
        if cache_fp.exists() and cache_fp.stat().st_size > 200:
            raw = cache_fp.read_bytes()
            return raw, _detect_image_mime(raw)
        try:
            remote = f"https://huggingface.co/datasets/lubashima/UNESP-University_Entrance_Exam-PTBR/resolve/main/images/{fname}"
            with httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": "LegacyStudyApp/3.0"}) as client:
                r_img = client.get(remote)
                if r_img.status_code != 200 or len(r_img.content) < 200:
                    return None
                cache_fp.write_bytes(r_img.content)
                return r_img.content, _detect_image_mime(r_img.content)
        except Exception:
            return None

    return None


def generate_questions_pdf_bytes(
    title: str,
    questions: list[dict[str, Any]],
    include_answers: bool = True,
) -> bytes:
    """
    Generates a real downloadable PDF of filtered questions with:
    - Minimalist Legacy logo header + subtle 'LEGACY • BANCO DE QUESTÕES' diagonal watermark
    - NO author/student name and NO generation date/timestamp
    - Clean Gabarito Oficial & Resolução section ONLY (NO Bizu)
    """
    try:
        from fpdf import FPDF
    except ImportError as exc:
        raise ValueError("Instale fpdf2 (.venv/bin/pip install fpdf2) para exportar PDFs.") from exc

    reg_font, bold_font = _find_unicode_fonts()
    unicode_ready = bool(reg_font)
    font_cmap = _get_font_cmap(reg_font) if unicode_ready else None
    font_name = "LegacySans" if unicode_ready else "Helvetica"
    diff_labels = {"facil": "Fácil", "medio": "Médio", "dificil": "Difícil"}
    logo_bytes = _get_minimal_logo_png_bytes()

    def _safe(txt: str) -> str:
        return _pdf_safe_text(txt, unicode_ready, font_cmap)

    class _LegacyPDF(FPDF):
        def header(self) -> None:
            # Subtle diagonal watermark on every page (sized so it NEVER clips at page borders)
            with self.rotation(32, self.w / 2, self.h / 2):
                self.set_font(font_name, "B", 24)
                self.set_text_color(238, 238, 242)
                self.set_xy(0, self.h / 2 - 10)
                self.cell(self.w, 14, "LEGACY  •  BANCO DE QUESTOES" if not unicode_ready else "LEGACY  •  BANCO DE QUESTÕES", align="C")
            self.set_text_color(20, 20, 24)
            self.set_xy(self.l_margin, 14)

        def footer(self) -> None:
            self.set_xy(self.l_margin, -13)
            self.set_font(font_name, "", 8)
            self.set_text_color(125, 125, 136)
            footer_txt = f"Legacy  •  Página {self.page_no()}" if unicode_ready else f"Legacy - Pagina {self.page_no()}"
            self.cell(self.epw, 8, footer_txt, align="C")

    pdf = _LegacyPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.set_margins(16, 16, 16)
    if unicode_ready and reg_font:
        pdf.add_font(font_name, "", reg_font)
        pdf.add_font(font_name, "B", bold_font or reg_font)

    pdf.add_page()
    clean_title = _safe(db.sanitize_question_text(title or "Lista do Banco de Questões"))

    # Minimalist document header with compact Legacy logo (NO author name, NO date/time!)
    header_top_y = pdf.get_y()
    logo_size = 10.5
    text_x = pdf.l_margin
    text_w = pdf.epw
    if logo_bytes:
        pdf.image(io.BytesIO(logo_bytes), x=pdf.l_margin, y=header_top_y + 0.5, w=logo_size, h=logo_size)
        text_x = pdf.l_margin + logo_size + 3.5
        text_w = pdf.epw - logo_size - 3.5

    pdf.set_xy(text_x, header_top_y)
    pdf.set_font(font_name, "B", 7.5)
    pdf.set_text_color(115, 115, 128)
    pdf.cell(text_w, 4.0, "LEGACY", new_x="LMARGIN", new_y="NEXT")

    pdf.set_x(text_x)
    pdf.set_font(font_name, "B", 13.5)
    pdf.set_text_color(17, 17, 21)
    pdf.multi_cell(text_w, 6.2, clean_title, new_x="LMARGIN", new_y="NEXT")

    pdf.set_x(text_x)
    pdf.set_font(font_name, "", 8.8)
    pdf.set_text_color(100, 100, 112)
    pdf.cell(text_w, 4.8, _safe(f"{len(questions)} questão(ões)"), new_x="LMARGIN", new_y="NEXT")

    divider_y = max(pdf.get_y(), header_top_y + logo_size + 1.5) + 1.5
    pdf.set_draw_color(40, 40, 48)
    pdf.set_line_width(0.35)
    pdf.line(16, divider_y, pdf.w - 16, divider_y)
    pdf.set_y(divider_y + 5.0)

    for idx, q in enumerate(questions, start=1):
        raw_stmt = db.sanitize_question_text(q.get("statement", ""))
        raw_opts = {k: db.sanitize_question_text(v) for k, v in (q.get("options") or {}).items()}
        stmt_clean, opts_clean = db._extract_embedded_options(raw_stmt, raw_opts)
        opts_clean = db.repair_merged_options(opts_clean)
        placeholder_opts = db.is_placeholder_options(opts_clean)
        q_img_url = str(q.get("image_url") or "").strip()
        prefer_img = bool(q.get("prefer_image_render") or q_img_url.startswith("/api/question-images/bsvaz/"))

        def _choice_letters() -> list[str]:
            exam_up = str(q.get("exam_name") or "").strip().upper()
            four_opt_exams = {"AFA", "UNICAMP", "EPCAR", "EEAR", "UECE", "UERJ", "UNB", "UFMG"}
            if placeholder_opts and exam_up in four_opt_exams:
                return ["A", "B", "C", "D"]
            keys = sorted(opts_clean.keys()) if opts_clean else ["A", "B", "C", "D", "E"]
            return keys

        # Resolve image BEFORE drawing header so we know its exact height and NEVER orphan a header at page bottom!
        resolved_img = resolve_question_image_bytes(q_img_url, timeout=8.0) if q_img_url else None
        prepared_img: tuple[io.BytesIO, float, float] | None = None
        if resolved_img:
            try:
                from PIL import Image as _PILImage

                raw_img_bytes, _mime = resolved_img
                with _PILImage.open(io.BytesIO(raw_img_bytes)) as pil_im:
                    rgb_im = pil_im.convert("RGB")
                    iw, ih = rgb_im.size
                    png_buf = io.BytesIO()
                    rgb_im.save(png_buf, format="PNG")
                    png_buf.seek(0)
                max_w_mm = min(170.0, pdf.epw - 2.0) if prefer_img else min(142.0, pdf.epw - 6.0)
                max_h_mm = 152.0 if prefer_img else 96.0
                aspect = (ih / iw) if iw > 0 else 0.6
                draw_w = max_w_mm
                draw_h = draw_w * aspect
                if draw_h > max_h_mm:
                    draw_h = max_h_mm
                    draw_w = draw_h / aspect
                prepared_img = (png_buf, draw_w, draw_h)
            except Exception:
                prepared_img = None

        code_txt = str(q.get("code") or q.get("id") or "").strip()
        header_h = 10.6 if code_txt else 7.2
        needed_h = (header_h + 2.4 + prepared_img[2] + 12.0) if (prefer_img and prepared_img) else 46.0
        if pdf.get_y() + needed_h > (pdf.h - 18.0):
            pdf.add_page()

        diff_txt = diff_labels.get(str(q.get("difficulty", "")).lower(), str(q.get("difficulty", "")))
        ed_display = q.get("exam_edition_display")
        if ed_display is None:
            ed_display = db.format_exam_edition(q.get("exam_edition"))
        ed_txt = f" • {ed_display}" if ed_display else ""
        exam_label = f"{q.get('exam_name', 'ENEM')} ({q.get('exam_year', '')}){ed_txt}"
        subj_label = str(q.get("subject") or "").strip()
        meta_left = f"QUESTÃO {idx:02d}  •  {exam_label}"
        if subj_label:
            meta_left += f"  •  {subj_label}"
        if diff_txt:
            meta_left += f"  •  {diff_txt}"

        # Clean editorial question header strip with subtle left accent bar
        box_y = pdf.get_y()
        pdf.set_fill_color(244, 245, 248)
        pdf.set_draw_color(224, 226, 234)
        pdf.set_line_width(0.2)
        pdf.rect(pdf.l_margin, box_y, pdf.epw, header_h, style="DF")
        pdf.set_fill_color(30, 32, 40)
        pdf.rect(pdf.l_margin, box_y, 1.3, header_h, style="F")

        pdf.set_xy(pdf.l_margin + 3.4, box_y + 1.3)
        pdf.set_font(font_name, "B", 8.8)
        pdf.set_text_color(24, 24, 30)
        pdf.cell(pdf.epw - 5.0, 4.4, _safe(meta_left[:112]), new_x="LMARGIN", new_y="NEXT")
        if code_txt:
            pdf.set_x(pdf.l_margin + 3.4)
            pdf.set_font(font_name, "", 7.3)
            pdf.set_text_color(110, 112, 126)
            pdf.cell(pdf.epw - 5.0, 3.6, _safe(f"Cód. {code_txt[:64]}"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_y(box_y + header_h + 2.4)

        def _draw_prepared_image() -> bool:
            if not prepared_img:
                return False
            png_buf, draw_w, draw_h = prepared_img
            if pdf.get_y() + draw_h + 4.0 > (pdf.h - 18.0):
                pdf.add_page()
            img_x = pdf.l_margin + (pdf.epw - draw_w) / 2.0
            img_y = pdf.get_y()
            pdf.image(png_buf, x=img_x, y=img_y, w=draw_w, h=draw_h)
            pdf.set_draw_color(220, 222, 230)
            pdf.set_line_width(0.2)
            pdf.rect(img_x - 0.6, img_y - 0.6, draw_w + 1.2, draw_h + 1.2)
            pdf.set_y(img_y + draw_h + 3.2)
            return True

        # When we have a complete official PDF crop (bsvaz), render the crisp image cleanly without duplicating OCR text!
        if prefer_img and _draw_prepared_image():
            letters = _choice_letters()
            pdf.set_x(pdf.l_margin + 2.0)
            pdf.set_font(font_name, "B", 8.8)
            pdf.set_text_color(65, 68, 82)
            strip_txt = "Marque:   " + "      ".join(f"(   ) {lt.upper()}" for lt in letters)
            pdf.cell(pdf.epw - 2.0, 5.2, _safe(strip_txt), new_x="LMARGIN", new_y="NEXT")
        else:
            # Render statement paragraphs with clean editorial spacing
            pdf.set_font(font_name, "", 9.7)
            pdf.set_text_color(22, 22, 28)
            paragraphs = [p.strip() for p in re.split(r"\n{2,}", stmt_clean) if p.strip()]
            if not paragraphs and stmt_clean:
                paragraphs = [stmt_clean]
            for p_idx, para in enumerate(paragraphs):
                pdf.set_x(pdf.l_margin)
                pdf.multi_cell(pdf.epw, 5.0, _safe(para), new_x="LMARGIN", new_y="NEXT")
                if p_idx < len(paragraphs) - 1:
                    pdf.ln(1.4)
            pdf.ln(1.6)

            if prepared_img:
                _draw_prepared_image()

            # Render options with hanging indent (or compact choice strip if figure-only placeholders)
            if placeholder_opts:
                letters = _choice_letters()
                pdf.set_x(pdf.l_margin + 2.0)
                pdf.set_font(font_name, "B", 8.8)
                pdf.set_text_color(65, 68, 82)
                strip_txt = "Marque:   " + "      ".join(f"(   ) {lt.upper()}" for lt in letters)
                pdf.cell(pdf.epw - 2.0, 5.2, _safe(strip_txt), new_x="LMARGIN", new_y="NEXT")
            else:
                opt_indent = 8.5
                for letter, opt_text in sorted(opts_clean.items()):
                    if pdf.get_y() > (pdf.h - 20):
                        pdf.add_page()
                    row_y = pdf.get_y()
                    pdf.set_xy(pdf.l_margin + 1.5, row_y)
                    pdf.set_font(font_name, "B", 9.2)
                    pdf.set_text_color(32, 34, 44)
                    pdf.cell(opt_indent - 1.5, 4.8, _safe(f"{letter.upper()})"))
                    pdf.set_xy(pdf.l_margin + opt_indent, row_y)
                    pdf.set_font(font_name, "", 9.3)
                    pdf.set_text_color(26, 26, 32)
                    pdf.multi_cell(pdf.epw - opt_indent, 4.8, _safe(opt_text), new_x="LMARGIN", new_y="NEXT")
                    pdf.ln(0.8)

        pdf.ln(2.8)
        if idx < len(questions):
            pdf.set_draw_color(222, 224, 232)
            pdf.set_line_width(0.2)
            pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
            pdf.ln(3.8)

    if include_answers and questions:
        pdf.add_page()
        gab_y = pdf.get_y()
        if logo_bytes:
            pdf.image(io.BytesIO(logo_bytes), x=pdf.l_margin, y=gab_y + 0.5, w=7.5, h=7.5)
            pdf.set_xy(pdf.l_margin + 10.0, gab_y + 0.4)
        else:
            pdf.set_x(pdf.l_margin)
        pdf.set_font(font_name, "B", 13)
        pdf.set_text_color(17, 17, 21)
        pdf.cell(pdf.epw - (10.0 if logo_bytes else 0.0), 8, _safe("Gabarito Oficial & Resolução"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_y(max(pdf.get_y(), gab_y + 9.0) + 2.0)

        # Compact answer-key grid (5 columns)
        col_w = pdf.epw / 5.0
        pdf.set_font(font_name, "B", 9.2)
        for i, q in enumerate(questions):
            label = f"Q{i + 1:02d}: {str(q.get('correct_option', 'A')).upper()}"
            pdf.set_fill_color(246, 247, 250)
            pdf.set_draw_color(205, 208, 218)
            pdf.set_text_color(24, 24, 30)
            pdf.cell(col_w - 1.5, 7, _safe(label), border=1, align="C", fill=True)
            if (i + 1) % 5 == 0:
                pdf.ln(8.2)
            else:
                pdf.cell(1.5, 7, "")
        if len(questions) % 5 != 0:
            pdf.ln(9.2)
        else:
            pdf.ln(3.5)

        # Detailed resolutions ONLY (NO Bizu!)
        for idx, q in enumerate(questions, start=1):
            if pdf.get_y() > (pdf.h - 32):
                pdf.add_page()
            corr = str(q.get("correct_option", "A")).upper()
            res_text = db.sanitize_question_text((q.get("detailed_solution") or "").strip())
            if not res_text:
                _, res_text = build_pedagogical_resolution(
                    subject=q.get("subject", "Geral"),
                    topic=q.get("topic", "Geral"),
                    subtopic=q.get("subtopic", ""),
                    statement=db.sanitize_question_text(q.get("statement", "")),
                    options={k: db.sanitize_question_text(v) for k, v in (q.get("options") or {}).items()},
                    correct_option=corr,
                    exam_name=q.get("exam_name", "ENEM"),
                    exam_year=int(q.get("exam_year") or 2024),
                )
                res_text = db.sanitize_question_text(res_text)
            pdf.set_x(pdf.l_margin)
            pdf.set_font(font_name, "B", 9.3)
            pdf.set_text_color(24, 24, 32)
            pdf.multi_cell(
                pdf.epw,
                5.0,
                _safe(
                    f"Questão {idx:02d} — Gabarito: {corr}  •  {q.get('exam_name', '')} ({q.get('exam_year', '')})",
                ),
                new_x="LMARGIN",
                new_y="NEXT",
            )
            pdf.set_x(pdf.l_margin + 2.0)
            pdf.set_font(font_name, "", 8.9)
            pdf.set_text_color(48, 50, 62)
            pdf.multi_cell(pdf.epw - 2.0, 4.7, _safe(res_text), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2.8)

    out = pdf.output()
    return bytes(out)


def _estimate_question_difficulty(text: str, exam_category: str, banca: str) -> str:
    """
    Classifies difficulty ('facil' | 'medio' | 'dificil') INDEPENDENT of banca
    so ENEM, Vestibulares, and Military exams each have Fácil, Médio, and Difícil questions.
    """
    t = text or ""
    low = t.lower()
    score = 0

    if len(t) > 950:
        score += 2
    elif len(t) > 520:
        score += 1

    if re.search(r"\bI\.\s+.+\bII\.\s+", t, flags=re.S) or re.search(r"\b(?:I|II|III)\s*[-–)]", t):
        score += 2
    if any(k in low for k in ("incorret", "exceto", "falso", "errad", "julgue os itens", "somente est")):
        score += 1

    math_signals = sum(
        1
        for pat in (r"\d+\s*[×x·/*]\s*10", r"sen\s|cos\s|tg\s|log\s", r"√|∫|∑|π|Δ|θ|λ|ω", r"[a-z]\^2|[a-z]²|m/s²|mol/l|kwh")
        if re.search(pat, low)
    )
    score += min(3, math_signals)

    if banca in ("ita", "ime", "escola_naval"):
        score += 1
    elif banca in ("encceja", "etec", "cotil"):
        score -= 1

    if score <= 1:
        return "facil"
    if score <= 3:
        return "medio"
    return "dificil"


def _parse_options_from_raw_text(raw_text: str) -> tuple[str, dict[str, str]]:
    """Splits a raw exam question text into (clean_statement, options_dict A..E)."""
    text = (raw_text or "").strip()
    if not text:
        return "", {}

    pattern = re.compile(
        r"(?:^|\n)\s*\(?([A-Ea-e])\s*[).:\-]\s+",
        flags=re.MULTILINE,
    )
    matches = list(pattern.finditer(text))
    if len(matches) >= 3:
        best_seq: list[re.Match[str]] = []
        for idx, m in enumerate(matches):
            if m.group(1).upper() != "A":
                continue
            seq = [m]
            expected = ["B", "C", "D", "E"]
            for m2 in matches[idx + 1 :]:
                ch = m2.group(1).upper()
                if expected and ch == expected[0]:
                    seq.append(m2)
                    expected.pop(0)
                elif len(seq) >= 4:
                    break
            if len(seq) >= 4:
                best_seq = seq
        if best_seq:
            stmt = text[: best_seq[0].start()].strip()
            opts: dict[str, str] = {}
            for i, m in enumerate(best_seq):
                letter = m.group(1).upper()
                start = m.end()
                end = best_seq[i + 1].start() if i + 1 < len(best_seq) else len(text)
                val = re.sub(r"\s+", " ", text[start:end]).strip()
                if val:
                    opts[letter] = val
            if len(opts) >= 4 and len(stmt) >= 20:
                return stmt, opts

    if re.search(r"\b(?:certo|errado)\b", text.lower()):
        return text, {"C": "Certo", "E": "Errado"}

    return text, {"A": "Alternativa A", "B": "Alternativa B", "C": "Alternativa C", "D": "Alternativa D", "E": "Alternativa E"}


def _infer_enem_edition(prova: str, prova_desc: str) -> str:
    blob = f"{prova or ''} {prova_desc or ''}".lower()
    if "ppl" in blob or "2a" in blob or "2ª" in blob or "reaplic" in blob or "segunda" in blob:
        return "PPL / 2ª Aplicação"
    if "libras" in blob:
        return "Libras"
    if "ledor" in blob:
        return "Ledor / Acessível"
    if "digital" in blob:
        return "Digital"
    return "Tradicional"


def _is_junk_cover_question(text: str) -> bool:
    low = (text or "").strip().lower()
    if len(low) < 40:
        return True
    junk_starts = (
        "1. confira a prova",
        "confira a prova",
        "leia atentamente as instruções",
        "instruções para a prova",
        "instrucoes para a prova",
        "caderno de questões",
        "folha de redação",
        "proposta de redação",
        "proposta de redacao",
    )
    return any(low.startswith(js) for js in junk_starts)


async def import_official_brazilian_archive(
    target_count: int = 60000,
    cache_path: str | None = None,
) -> dict[str, Any]:
    """
    Loads ALL real official Brazilian exam questions directly from the project's bundled
    `assets/acervo_questoes_oficial.parquet` (100% offline, 40 official bancas, 50,000+ unique
    questions). Supports both pre-classified Legacy Parquet (instant ~2s load!) and raw bsvaz Parquet.
    """
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise ValueError("Instale pyarrow (.venv/bin/pip install pyarrow) para carregar o acervo.") from exc

    if cache_path:
        dest = cache_path
    elif os.path.exists(BUNDLED_ARCHIVE_PATH) and os.path.getsize(BUNDLED_ARCHIVE_PATH) >= 1_000_000:
        dest = BUNDLED_ARCHIVE_PATH
    else:
        dest = os.path.join("data", "question_bank_cache", "bsvaz_texto.parquet")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if not os.path.exists(dest) or os.path.getsize(dest) < 1_000_000:
            async with httpx.AsyncClient(timeout=90.0, follow_redirects=True) as client:
                async with client.stream("GET", BSVAZ_PARQUET_URL) as resp:
                    resp.raise_for_status()
                    with open(dest, "wb") as f:
                        async for chunk in resp.aiter_bytes(262144):
                            f.write(chunk)

    def _process_parquet() -> dict[str, Any]:
        pf = pq.ParquetFile(dest)
        schema_names = set(pf.schema_arrow.names)

        # Fast path: pre-classified Legacy bundled Parquet (~2 seconds for 50,000+ questions!)
        if {"code", "statement", "options_json", "detailed_solution"}.issubset(schema_names):
            now_iso = db.utc_now()
            inserted = 0
            enriched = 0
            total_proc = 0
            with db.get_conn() as conn:
                existing_meta: dict[str, tuple[int, str, str, str]] = {
                    str(r[1]): (int(r[0]), str(r[2] or ""), str(r[3] or ""), str(r[4] or ""))
                    for r in conn.execute(
                        "SELECT id, code, subtopic, bizu_solution, detailed_solution FROM questions WHERE code != ''"
                    ).fetchall()
                }
                for batch in pf.iter_batches(batch_size=5000):
                    d = batch.to_pydict()
                    n = len(d["code"])
                    rows_to_insert: list[tuple[Any, ...]] = []
                    rows_to_enrich: list[tuple[Any, ...]] = []
                    for i in range(n):
                        if total_proc >= target_count:
                            break
                        subj = str(d["subject"][i] or "").strip()
                        if subj.lower() in ("redação", "redacao"):
                            continue
                        code = str(d["code"][i] or "").strip()
                        new_sub = str(d["subtopic"][i] or "")
                        new_bizu = str(d["bizu_solution"][i] or "")
                        new_det = str(d["detailed_solution"][i] or "")
                        if code and code in existing_meta:
                            qid, old_sub, old_bizu, old_det = existing_meta[code]
                            upd_sub = old_sub or new_sub
                            upd_bizu = new_bizu if (new_bizu and (not old_bizu or len(new_bizu) > len(old_bizu) + 30)) else old_bizu
                            upd_det = new_det if (new_det and (not old_det or len(new_det) > len(old_det) + 80)) else old_det
                            if (upd_sub, upd_bizu, upd_det) != (old_sub, old_bizu, old_det):
                                rows_to_enrich.append((upd_sub, upd_bizu, upd_det, qid))
                                existing_meta[code] = (qid, upd_sub, upd_bizu, upd_det)
                                enriched += 1
                            continue
                        if code:
                            existing_meta[code] = (-1, new_sub, new_bizu, new_det)
                        total_proc += 1
                        rows_to_insert.append(
                            (
                                None,
                                code,
                                str(d["exam_name"][i] or "ENEM"),
                                int(d["exam_year"][i] or 2024),
                                str(d["exam_category"][i] or "enem"),
                                str(d["exam_edition"][i] or ""),
                                str(d["difficulty"][i] or "medio"),
                                subj or "Linguagens e Interpretação",
                                str(d["topic"][i] or ""),
                                new_sub,
                                str(d["statement"][i] or ""),
                                "",
                                "",
                                str(d["options_json"][i] or "{}"),
                                str(d["correct_option"][i] or "A"),
                                new_bizu,
                                new_det,
                                str(d["source"][i] or "bsvaz"),
                                str(d["source_url"][i] or ""),
                                None,
                                now_iso,
                            )
                        )
                    if rows_to_insert:
                        conn.executemany(
                            """
                            INSERT INTO questions (
                                profile_id, code, exam_name, exam_year, exam_category, exam_edition, difficulty,
                                subject, topic, subtopic, statement, image_url, image_svg, options_json,
                                correct_option, bizu_solution, detailed_solution, source, source_url, lesson_id, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            rows_to_insert,
                        )
                        inserted += len(rows_to_insert)
                    if rows_to_enrich:
                        conn.executemany(
                            "UPDATE questions SET subtopic = ?, bizu_solution = ?, detailed_solution = ? WHERE id = ?",
                            rows_to_enrich,
                        )
            return {
                "inserted": inserted,
                "enriched": enriched,
                "processed": total_proc,
                "source": "assets/acervo_questoes_oficial.parquet",
            }

        # Raw bsvaz Parquet path: classify ALL unique valid questions (no 30k cap!)
        cols = [
            "id", "banca", "ano", "prova", "prova_descricao", "formato",
            "area", "materias", "texto", "gabarito", "tem_gabarito",
            "duplicata_de", "pdf_url",
        ]
        all_rows: list[dict[str, Any]] = []
        enem_count = 0

        for batch in pf.iter_batches(batch_size=4000, columns=cols):
            d = batch.to_pydict()
            n = len(d["id"])
            for i in range(n):
                if d["duplicata_de"][i]:
                    continue
                raw_text = (d["texto"][i] or "").strip()
                if _is_junk_cover_question(raw_text):
                    continue
                raw_mats = [str(m).lower() for m in (d["materias"][i] or [])]
                if any(m in ("redacao", "redação") for m in raw_mats):
                    continue

                banca_key = str(d["banca"][i] or "").strip().lower()
                exam_name, exam_cat = _BANCA_META.get(banca_key, (banca_key.upper() or "VESTIBULAR", "vestibular"))
                year = int(d["ano"][i] or 2024)
                prova = str(d["prova"][i] or "")
                prova_desc = str(d["prova_descricao"][i] or "")
                edition = _infer_enem_edition(prova, prova_desc) if exam_cat == "enem" else (prova_desc[:40] if prova_desc else "")
                gab = str(d["gabarito"][i] or "").strip().upper()
                has_gab = bool(d["tem_gabarito"][i]) and bool(gab) and gab[0] in ("A", "B", "C", "D", "E")

                stmt, opts = _parse_options_from_raw_text(raw_text)
                if len(stmt) < 25:
                    continue
                if has_gab and gab[0] not in opts:
                    if gab[0] in ("C", "E") and len(opts) == 2:
                        pass
                    else:
                        opts.setdefault(gab[0], f"Alternativa {gab[0]}")

                subj, topic, subtopic = _classify_subject_topic_subtopic(
                    d["materias"][i], d["area"][i], stmt, banca_key, options=opts
                )
                if subj.lower() in ("redação", "redacao"):
                    continue
                diff = _estimate_question_difficulty(stmt, exam_cat, banca_key)
                correct_opt = gab[0] if has_gab else "A"
                bizu_text, sol_text = build_pedagogical_resolution(
                    subject=subj,
                    topic=topic,
                    subtopic=subtopic,
                    statement=stmt,
                    options=opts,
                    correct_option=correct_opt,
                    exam_name=exam_name,
                    exam_year=year,
                )

                rec = {
                    "code": str(d["id"][i]).upper()[:40],
                    "exam_name": exam_name,
                    "exam_year": year,
                    "exam_category": exam_cat,
                    "exam_edition": edition,
                    "difficulty": diff,
                    "subject": subj,
                    "topic": topic,
                    "subtopic": subtopic,
                    "statement": stmt[:6000],
                    "options": opts,
                    "correct_option": correct_opt,
                    "bizu_solution": bizu_text,
                    "detailed_solution": sol_text,
                    "source": "bsvaz",
                    "source_url": str(d["pdf_url"][i] or "")[:500],
                }
                all_rows.append(rec)
                if exam_cat == "enem":
                    enem_count += 1

        if len(all_rows) > target_count:
            all_rows = all_rows[:target_count]

        inserted = db.bulk_insert_questions(all_rows, profile_id=None)
        return {
            "inserted": inserted,
            "processed": len(all_rows),
            "enem_processed": enem_count,
            "source": "assets/acervo_questoes_oficial.parquet" if dest == BUNDLED_ARCHIVE_PATH else "bsvaz/banco-de-questoes",
        }

    return await asyncio.to_thread(_process_parquet)


def export_sqlite_questions_to_prebuilt_parquet(dest_path: str | None = None) -> dict[str, Any]:
    """Exports the pre-classified global question bank from SQLite into a compact ZSTD Parquet inside assets/ for instant ~2s offline startup."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    out_path = dest_path or BUNDLED_ARCHIVE_PATH
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    cols = [
        "code", "exam_name", "exam_year", "exam_category", "exam_edition", "difficulty",
        "subject", "topic", "subtopic", "statement", "options_json", "correct_option",
        "bizu_solution", "detailed_solution", "source", "source_url",
    ]
    data: dict[str, list[Any]] = {c: [] for c in cols}
    with db.get_conn() as conn:
        rows = conn.execute(
            f"SELECT {', '.join(cols)} FROM questions WHERE profile_id IS NULL AND LOWER(subject) NOT IN ('redação', 'redacao') ORDER BY exam_year DESC, id ASC"
        ).fetchall()
        for r in rows:
            for c in cols:
                data[c].append(r[c])
    table = pa.table(data)
    pq.write_table(table, out_path, compression="zstd", compression_level=9)
    size_mb = round(os.path.getsize(out_path) / (1024 * 1024), 2)
    return {"rows": len(rows), "path": out_path, "size_mb": size_mb}


def _bundled_archive_signature(path: str | None = None) -> tuple[str, int]:
    """Reads Parquet footer metadata (<1ms, zero data load) to detect archive updates."""
    target = path or BUNDLED_ARCHIVE_PATH
    if not os.path.exists(target):
        return "", 0
    try:
        import pyarrow.parquet as pq

        pf = pq.ParquetFile(target)
        num_rows = int(pf.metadata.num_rows)
        size = os.path.getsize(target)
        return f"{num_rows}:{size}", num_rows
    except Exception:
        return "", 0


def sync_internal_archive_and_version_config(
    dest_path: str | None = None,
    version_file: str | None = None,
) -> dict[str, Any]:
    """
    Exports the full SQLite question bank into assets/acervo_questoes_oficial.parquet
    and updates version.json (`question_bank_total` + highlight count) so the next
    GitHub update automatically delivers the new total of questions to all users.
    """
    exp = export_sqlite_questions_to_prebuilt_parquet(dest_path=dest_path)
    total_rows = int(exp.get("rows") or 0)
    sig, _ = _bundled_archive_signature(dest_path or BUNDLED_ARCHIVE_PATH)
    if sig:
        try:
            db.set_app_setting("bundled_archive_sig", sig)
        except Exception:
            pass

    ver_path = version_file or os.path.join(os.path.dirname(os.path.dirname(__file__)), "version.json")
    version_updated = False
    if os.path.exists(ver_path):
        try:
            with open(ver_path, "r", encoding="utf-8") as f:
                ver_data = json.load(f)
            if isinstance(ver_data, dict):
                ver_data["question_bank_total"] = total_rows
                formatted_total = f"{total_rows:,}".replace(",", ".")
                hl_text = (
                    f"Banco de Questões com {formatted_total} questões oficiais pré-carregadas na abertura, "
                    "resoluções pedagógicas com cálculos passo a passo e exportação de listas em PDF"
                )
                highlights = list(ver_data.get("highlights") or [])
                replaced = False
                for idx, h in enumerate(highlights):
                    if "banco de questões" in str(h).lower():
                        highlights[idx] = hl_text
                        replaced = True
                        break
                if not replaced:
                    highlights.append(hl_text)
                ver_data["highlights"] = highlights
                with open(ver_path, "w", encoding="utf-8") as f:
                    json.dump(ver_data, f, ensure_ascii=False, indent=2)
                    f.write("\n")
                version_updated = True
        except Exception:
            version_updated = False

    return {
        "rows": total_rows,
        "path": exp["path"],
        "size_mb": exp["size_mb"],
        "version_updated": version_updated,
        "signature": sig,
    }


def ensure_bundled_archive_loaded_sync() -> int:
    """
    Synchronously ensures the bundled pre-classified archive is loaded/synced on startup
    (takes ~2s with pre-built Parquet, skipped during pytest).
    """
    if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("LEGACY_AUTO_IMPORT_ARCHIVE") == "0":
        return 0
    if not os.path.exists(BUNDLED_ARCHIVE_PATH):
        return 0
    try:
        sig, num_rows = _bundled_archive_signature(BUNDLED_ARCHIVE_PATH)
        with db.get_conn() as conn:
            cnt = int(conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0])
        saved_sig = db.get_app_setting("bundled_archive_sig") or ""
        if cnt < 1000 or (sig and saved_sig != sig):
            res = asyncio.run(
                import_official_brazilian_archive(
                    target_count=max(250000, num_rows + 5000),
                    cache_path=BUNDLED_ARCHIVE_PATH,
                )
            )
            if sig:
                db.set_app_setting("bundled_archive_sig", sig)
            return int(res.get("inserted", 0))
    except Exception:
        pass
    return 0


async def maybe_autoload_bundled_archive() -> None:
    """Automatically loads or incrementally syncs the bundled official questions on server startup (skipped in pytest)."""
    if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("LEGACY_AUTO_IMPORT_ARCHIVE") == "0":
        return
    if not os.path.exists(BUNDLED_ARCHIVE_PATH):
        return
    try:
        sig, num_rows = _bundled_archive_signature(BUNDLED_ARCHIVE_PATH)
        with db.get_conn() as conn:
            cnt = int(conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0])
        saved_sig = db.get_app_setting("bundled_archive_sig") or ""
        if cnt < 1000 or (sig and saved_sig != sig):
            await import_official_brazilian_archive(
                target_count=max(250000, num_rows + 5000),
                cache_path=BUNDLED_ARCHIVE_PATH,
            )
            if sig:
                db.set_app_setting("bundled_archive_sig", sig)
    except Exception:
        pass
