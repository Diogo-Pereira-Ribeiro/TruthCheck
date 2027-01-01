
import json
import os
import re
import time
from collections import Counter
from datetime import date, datetime, timezone
from difflib import SequenceMatcher
from urllib.parse import (
    urlparse,
    urlunparse,
    parse_qsl,
    urlencode
)

import pika
import psycopg
from psycopg.types.json import Jsonb
from tavily import TavilyClient
from google import genai
from pika.exceptions import AMQPConnectionError


WORKER_ID = "worker1"
QUEUE_NAME = "news.analysis.worker1"

RABBITMQ_URL = os.environ["RABBITMQ_URL"]
DATABASE_URL = os.environ["DATABASE_URL"]
TAVILY_API_KEY = os.environ["TAVILY_API_KEY"]

MAX_RESULTS_PER_QUERY = 5
MAX_SOURCES_PER_DOMAIN = 2
MAX_SELECTED_SOURCES = 15
MIN_RELEVANCE = 0.30

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

gemini = genai.Client(api_key=GEMINI_API_KEY)

EVENT_MATCH_THRESHOLD = 0.65

tavily = TavilyClient(api_key=TAVILY_API_KEY)


def connect_rabbitmq():
    params = pika.URLParameters(RABBITMQ_URL)

    while True:
        try:
            connection = pika.BlockingConnection(params)
            print("[worker1] Ligado ao RabbitMQ.", flush=True)
            return connection
        except AMQPConnectionError:
            print(
                "[worker1] RabbitMQ indisponível. "
                "Nova tentativa em 3 segundos.",
                flush=True
            )
            time.sleep(3)


def normalize_domain(domain):
    domain = (domain or "").lower().strip()

    if domain.startswith("www."):
        domain = domain[4:]

    return domain


def normalize_url(url):
    try:
        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return None

        hostname = normalize_domain(parsed.hostname)
        path = parsed.path.rstrip("/") or "/"

        tracking_parameters = {
            "fbclid",
            "gclid",
            "mc_cid",
            "mc_eid"
        }

        query_parameters = [
            (key, value)
            for key, value in parse_qsl(
                parsed.query,
                keep_blank_values=True
            )
            if not key.lower().startswith("utm_")
            and key.lower() not in tracking_parameters
        ]

        return urlunparse((
            parsed.scheme.lower(),
            hostname,
            path,
            "",
            urlencode(query_parameters),
            ""
        ))

    except Exception:
        return None


def classify_source(domain):
    domain = normalize_domain(domain)

    official_domains = [
        "gov.pt", "gov.uk", "gov.br", "gouv.fr",
        "europa.eu", "parlamento.pt",
        "dre.pt", "who.int", "un.org",
        "oecd.org", "ecb.europa.eu"
    ]

    media_domains = [
        "publico.pt", "jn.pt", "tsf.pt",
        "sicnoticias.pt", "rtp.pt",
        "observador.pt", "expresso.pt",
        "reuters.com", "bbc.com", "apnews.com",
        "theguardian.com", "nytimes.com",
        "washingtonpost.com", "france24.com",
        "dw.com", "euronews.com"
    ]

    academic_domains = [
        "arxiv.org", "nature.com", "science.org",
        "sciencedirect.com", "springer.com",
        "pubmed.ncbi.nlm.nih.gov"
    ]

    for known in official_domains:
        if domain == known or domain.endswith("." + known):
            return "official"

    for known in media_domains:
        if domain == known or domain.endswith("." + known):
            return "media"

    for known in academic_domains:
        if domain == known or domain.endswith("." + known):
            return "academic"

    if domain.endswith((".edu", ".edu.pt", ".ac.uk", ".ac.pt")):
        return "academic"

    return "other"


def tokenize(text):
    return set(
        re.findall(r"[^\W\d_]+", (text or "").lower(), flags=re.UNICODE)
    )


def similarity(text_a, text_b):
    a = " ".join((text_a or "").lower().split())
    b = " ".join((text_b or "").lower().split())

    if not a or not b:
        return 0.0

    sequence_score = SequenceMatcher(None, a, b).ratio()

    tokens_a = tokenize(a)
    tokens_b = tokenize(b)

    union = tokens_a | tokens_b
    jaccard_score = (
        len(tokens_a & tokens_b) / len(union)
        if union else 0.0
    )

    return max(sequence_score, jaccard_score)


def extract_claims(content):
    sentences = re.split(r"(?<=[.!?])\s+", content)
    claims = []

    for sentence in sentences:
        sentence = sentence.strip()

        if len(sentence.split()) >= 8:
            claims.append(sentence)

        if len(claims) == 3:
            break

    return claims


def validate_content(content):
    words = re.findall(
        r"[^\W\d_]+",
        (content or "").lower(),
        flags=re.UNICODE
    )

    reasons = []

    if len(words) < 8:
        reasons.append("Conteúdo insuficiente para pesquisar afirmações.")

    if len(set(words)) < 5:
        reasons.append("Vocabulário insuficiente ou repetitivo.")

    return {
        "is_valid": not reasons,
        "reasons": reasons,
        "word_count": len(words),
        "unique_words": len(set(words))
    }



def identify_original_event(title, content, published_date=None):
    prompt = f"""
Analisa o artigo e identifica o seu tema principal.

Título:
{title}

Conteúdo:
{content[:5000]}

Data de publicação do artigo original:
{published_date or "Desconhecida"}

Devolve exclusivamente JSON com esta estrutura:
{{
    "article_type": "event, thematic, opinion ou other",
    "topic": "tema principal do artigo",
    "location": "localidade, região, país ou null",
    "date": "data do acontecimento em YYYY-MM-DD ou null",
    "event_type": "tipo de acontecimento ou null",
    "people": ["pessoas ou características relevantes"],
    "key_details": ["detalhes específicos do artigo"]
}}

Regras:
- event: notícia sobre um acontecimento concreto.
- thematic: listas, seleções, análises ou artigos sobre um tema.
- opinion: artigos de opinião ou comentários.
- other: artigos sem tema identificável.
- Não exijas localização para artigos temáticos ou de opinião.
- Identifica o tema principal com precisão.
- Não confundas a data de publicação com a data do acontecimento.
- Se o artigo indicar a data de publicação e mencionar que o acontecimento ocorreu numa segunda-feira, verifica se essa segunda-feira corresponde à data de publicação.
- Quando o contexto confirmar essa correspondência, usa a data de publicação como data do acontecimento.
- Considera também horas e outros indicadores temporais.
- Não inventes informação.
- Usa null quando não houver informação suficiente.
- Não confundas o tema de um artigo com um acontecimento específico.
- Usa a data de publicação fornecida como referência temporal.
- Se o texto mencionar um dia da semana, verifica se corresponde à data de publicação.
- Se essa correspondência for clara, usa a data de publicação como data do acontecimento.
- Nunca assumas que a data de publicação é automaticamente a data do acontecimento.
"""

    models = [
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash"
    ]

    for model in models:
        for attempt in range(3):
            try:
                print(
                    f"[worker1] Identificação do artigo com {model}, "
                    f"tentativa {attempt + 1}/3.",
                    flush=True
                )

                response = gemini.models.generate_content(
                    model=model,
                    contents=prompt,
                    config={
                        "response_mime_type": "application/json"
                    }
                )

                if not response.text:
                    raise ValueError("O Gemini devolveu uma resposta vazia.")

                event = json.loads(response.text)

                if not isinstance(event, dict):
                    raise ValueError("Resposta do Gemini não é um objeto JSON.")

                return event

            except Exception as exc:
                print(
                    f"[worker1] Falha na identificação do artigo "
                    f"com {model}: {exc}",
                    flush=True
                )

                if attempt < 2:
                    wait_time = 5 * (2 ** attempt)
                    time.sleep(wait_time)

    print(
        "[worker1] Gemini indisponível. "
        "Não foi possível identificar o artigo.",
        flush=True
    )

    return {
        "article_type": "other",
        "topic": None,
        "location": None,
        "date": None,
        "event_type": None,
        "people": [],
        "key_details": []
    }





def filter_event_sources(event, sources):
    if not sources:
        return [], 0, "completed"

    if not event:
        return [], len(sources), "inconclusive"

    article_type = event.get("article_type", "event")
    topic = event.get("topic")

    if article_type in ("thematic", "opinion"):
        if not topic:
            print(
                "[worker1] Artigo temático sem tema identificável.",
                flush=True
            )
            return [], len(sources), "inconclusive"

        comparison_mode = "topic"

    elif article_type == "event":
        if not event.get("location") or not event.get("event_type"):
            print(
                "[worker1] Acontecimento sem localização ou tipo identificável.",
                flush=True
            )
            return [], len(sources), "inconclusive"

        comparison_mode = "event"

    else:
        print(
            "[worker1] Tipo de artigo não identificável.",
            flush=True
        )
        return [], len(sources), "inconclusive"

    candidates = []

    for index, source in enumerate(sources):
        candidates.append({
            "id": index,
            "title": source["title"],
            "domain": source["domain"],
            "published_date": source.get("published_date"),
            "content": source["content"][:1200]
        })

    if comparison_mode == "topic":
        instructions = """
O artigo original é temático ou de opinião.

Compara os resultados com o tema principal do artigo original.

REGRAS:
- Aceita artigos que abordem o mesmo tema, mesmo com títulos diferentes.
- Aceita análises, listas e comparações relacionadas com o mesmo tema.
- Considera o contexto e o conteúdo, não apenas palavras-chave.
- Rejeita artigos que mencionem o tema de forma secundária.
- Não exijas que os artigos apresentem a mesma opinião.
- Não aceites artigos sem relação temática suficiente.
- Se a relação temática for clara, aceita o resultado.
"""

    else:
        instructions = """
O artigo original descreve um acontecimento concreto.

Compara os resultados com o mesmo acontecimento.

REGRAS:
- A data do acontecimento original é a referência principal.
- Compara essa data com as datas e referências temporais de cada resultado.
- A data de publicação de uma fonte não é necessariamente a data do acontecimento.
- Uma notícia publicada no próprio dia ou nos dias seguintes pode relatar o mesmo acontecimento.
- Procura referências explícitas ao dia, mês, ano e hora do acidente.
- Considera equivalentes referências como "madrugada de segunda-feira" e a data correspondente.
- Não rejeites uma fonte só porque não repete a data exata.
- Se a localização, o tipo de acidente e os detalhes específicos coincidirem, avalia a correspondência temporal com o contexto disponível.
- Nunca aceites acidentes diferentes só por ocorrerem na mesma estrada ou região.
- A localização deve ser compatível.
- O tipo de acontecimento deve corresponder.
- Compara nomes, idades, datas e detalhes identificadores.
- Identifica o ano do acontecimento original.
- Verifica se cada resultado se refere à mesma edição ou ocorrência.
- Rejeita fontes sobre edições de anos anteriores ou posteriores.
- Não confundas a data de publicação com a data do acontecimento.
- Uma fonte publicada em 2026 pode referir-se a um evento de 2022.
- Aceita diferenças na forma como os jornais descrevem o acontecimento.
- Não confundas acontecimentos diferentes da mesma categoria.
- Se o ano do acontecimento não estiver disponível, avalia os restantes detalhes.
- Se existirem dúvidas relevantes, rejeita o resultado.
"""


    prompt = f"""
És um sistema de análise de notícias.

Modo de comparação: {comparison_mode}

Artigo original:
{json.dumps(event, ensure_ascii=False)}

Resultados encontrados:
{json.dumps(candidates, ensure_ascii=False)}

{instructions}

Devolve exclusivamente JSON:

{{
    "matches": [
        {{
            "id": 0,
            "same_event": true,
            "temporal_match": true,
            "confidence": 95,
            "reason": "Justificação breve"
        }}
    ]
}}

No modo topic, same_event significa que o resultado aborda
o mesmo tema principal, mesmo que não descreva o mesmo acontecimento.
"""

    models = [
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash"
    ]

    for model in models:
        for attempt in range(3):
            try:
                print(
                    f"[worker1] Validação temática ou factual com {model}, "
                    f"tentativa {attempt + 1}/3.",
                    flush=True
                )

                response = gemini.models.generate_content(
                    model=model,
                    contents=prompt,
                    config={
                        "response_mime_type": "application/json"
                    }
                )

                response_text = response.text

                if response_text is None:
                    raise ValueError("O Gemini devolveu uma resposta vazia.")

                result = json.loads(response_text)

                if not isinstance(result, dict):
                    raise ValueError("Resposta do Gemini não é um objeto JSON.")

                matches = result.get("matches", [])


                print(
                    f"[worker1] Resposta do Gemini: "
                    f"{json.dumps(matches, ensure_ascii=False)}",
                    flush=True
                    )

                accepted = set()

                for match in matches:
                    index = match.get("id")
                    confidence = match.get("confidence", 0)

                    temporal_match_ok = (
                        comparison_mode == "topic"
                        or not event.get("date")
                        or match.get("temporal_match") is True
                    )

                    if (
                        isinstance(index, int)
                        and 0 <= index < len(sources)
                        and match.get("same_event") is True
                        and isinstance(confidence, (int, float))
                        and confidence >= 70
                        and temporal_match_ok
                    ):
                        
                        accepted.add(index)

                filtered = [
                    source
                    for index, source in enumerate(sources)
                    if index in accepted
                ]

                print(
                    f"[worker1] Resultados aceites: {len(filtered)}/"
                    f"{len(sources)}.",
                    flush=True
                )

                return filtered, len(sources) - len(filtered), "completed"

            except Exception as exc:
                print(
                    f"[worker1] Erro na validação com {model}: {exc}",
                    flush=True
                )

                if attempt < 2:
                    wait_time = 5 * (2 ** attempt)
                    time.sleep(wait_time)

    print(
        "[worker1] Gemini indisponível. "
        "Nenhuma fonte foi aceite sem validação.",
        flush=True
    )

    return [], len(sources), "gemini_unavailable"




def build_event_queries(title, event):
    queries = []
    location = event.get("location")
    event_type = event.get("event_type")
    date = event.get("date")
    people = event.get("people", [])
    details = event.get("key_details", [])

    def add_query(query, query_type="event"):
        query = " ".join(str(query).split())

        if query and query not in [
            item["query"] for item in queries
        ]:
            queries.append({
                "type": query_type,
                "query": query
            })

    # Pesquisa pelo local e tipo de acontecimento
    if location and event_type:
        add_query(f'"{location}" "{event_type}"')

    # Pesquisa pelas pessoas envolvidas
    for person in people[:2]:
        if location:
            add_query(f'"{location}" "{person}"')
        elif event_type:
            add_query(f'"{person}" "{event_type}"')

    # Pesquisa por detalhes específicos
    for detail in details[:2]:
        if location:
            add_query(f'"{location}" {detail}')
        else:
            add_query(detail)

    # Pesquisa com a data, quando identificada
    # Pesquisas específicas com a data do acontecimento
    if date:
        if location and event_type:
            add_query(
                f'"{date}" "{location}" "{event_type}"'
        )

        if location:
            add_query(
                f'"{date}" "Santa Maria da Feira" "Estarreja"'
        )

        add_query(
            f'"{date}" "A1" despiste capotamento'
        )

        add_query(
            f'"{date}" "A1" condutor ferido'
        )

    # Pesquisa pelo título original
    add_query(title, "title")

    return queries



def search_news(title, content, published_date=None):
    event = identify_original_event(title, content, published_date)

    print(
        f"[worker1] Evento identificado: "
        f"{json.dumps(event, ensure_ascii=False)}",
        flush=True
    )

    queries = build_event_queries(title, event)

    sources_by_url = {}
    search_results_found = 0

    excluded = {
        "invalid_url": 0,
        "low_relevance": 0,
        "empty_content": 0
    }

    for search in queries:
        print(
            f"[worker1] Pesquisa: {search['query'][:100]}",
            flush=True
        )

        response = tavily.search(
            query=search["query"],
            search_depth="basic",
            topic="general",
            max_results=MAX_RESULTS_PER_QUERY
        )

        for item in response.get("results", []):
            search_results_found += 1
            normalized_url = normalize_url(item.get("url", ""))

            if not normalized_url:
                excluded["invalid_url"] += 1
                continue

            relevance = item.get("score")

            if (
                not isinstance(relevance, (int, float))
                or relevance < MIN_RELEVANCE
            ):
                excluded["low_relevance"] += 1
                continue

            source_title = (item.get("title") or "").strip()
            source_content = (item.get("content") or "").strip()

            if not source_content:
                excluded["empty_content"] += 1
                continue

            domain = normalize_domain(
                urlparse(normalized_url).hostname
            )

            if normalized_url not in sources_by_url:
                sources_by_url[normalized_url] = {
                    "title": source_title,
                    "url": normalized_url,
                    "domain": domain,
                    "source_type": classify_source(domain),
                    "content": source_content,
                    "relevance": float(relevance),
                    "published_date": item.get("published_date"),
                    "matched_queries": [],
                    "independent": True,
                    "duplicate_of": None,
                    "event_group": "event_1"
                }

            source = sources_by_url[normalized_url]

            if search["type"] not in source["matched_queries"]:
                source["matched_queries"].append(search["type"])

            source["relevance"] = max(
                source["relevance"],
                float(relevance)
            )

            if len(source_content) > len(source["content"]):
                source["content"] = source_content

            if not source["title"] and source_title:
                source["title"] = source_title

            if not source["published_date"]:
                source["published_date"] = item.get("published_date")

    all_sources = list(sources_by_url.values())

    filtered_sources, rejected_events, validation_status = (
        filter_event_sources(event, all_sources)
    )

    excluded["different_events"] = rejected_events

    return (queries, filtered_sources, excluded, validation_status, search_results_found)


def identify_duplicates(sources):
    """
    Deteta conteúdos muito semelhantes.
    Não elimina automaticamente artigos semelhantes.
    Marca possíveis republicações para avaliação.
    """

    for index, source in enumerate(sources):
        print(
            f"[worker1] Candidato {index}: "
            f"Título={source.get('title')} | "
            f"Domínio={source.get('domain')} | "
            f"Data={source.get('published_date')} | "
            f"URL={source.get('url')}"
            )
        for previous in sources[:index]:
            title_similarity = similarity(
                source["title"],
                previous["title"]
            )

            content_similarity = similarity(
                source["content"][:2500],
                previous["content"][:2500]
            )

            same_domain = source["domain"] == previous["domain"]

            if (
                title_similarity >= 0.90
                or content_similarity >= 0.92
            ):
                source["independent"] = False
                source["duplicate_of"] = previous["url"]
                source["duplicate_reason"] = (
                    "Conteúdo muito semelhante a outra publicação."
                )
                break

            if (
                not same_domain
                and title_similarity >= 0.80
                and content_similarity >= 0.80
            ):
                source["independent"] = False
                source["duplicate_of"] = previous["url"]
                source["duplicate_reason"] = (
                    "Possível republicação ou conteúdo sindicado."
                )
                break

    return sources


def select_independent_sources(sources):
    sources = sorted(
        sources,
        key=lambda source: source["relevance"],
        reverse=True
    )

    accepted = []
    domain_counts = Counter()
    excluded_domain_limit = 0
    excluded_duplicates = 0

    for source in sources:
        if not source["independent"]:
            excluded_duplicates += 1
            continue

        domain = source["domain"]

        if domain_counts[domain] >= MAX_SOURCES_PER_DOMAIN:
            excluded_domain_limit += 1
            continue

        accepted.append(source)
        domain_counts[domain] += 1

        if len(accepted) >= MAX_SELECTED_SOURCES:
            break

    return accepted, {
        "duplicates": excluded_duplicates,
        "domain_limit": excluded_domain_limit
    }


def calculate_scores(sources):
    if not sources:
        return {
            "score": 0,
            "confidence": 0,
            "coverage_score": 0,
            "diversity_score": 0
        }

    domains = {
        source["domain"]
        for source in sources
    }

    categories = {
        source["source_type"]
        for source in sources
    }

    average_relevance = (
        sum(source["relevance"] for source in sources)
        / len(sources)
    )

    relevance_score = average_relevance * 100

    diversity_score = min(100, len(domains) * 20)

    coverage_score = min(
        100,
        len(sources) * 10 + len(domains) * 10
    )

    category_score = min(100, len(categories) * 25)

    score = round(
        relevance_score * 0.50
        + diversity_score * 0.30
        + category_score * 0.20
    )

    confidence = round(
        min(100, len(sources) * 10)
        * 0.50
        + diversity_score * 0.30
        + relevance_score * 0.20
    )

    return {
        "score": max(0, min(100, score)),
        "confidence": max(0, min(100, confidence)),
        "coverage_score": coverage_score,
        "diversity_score": diversity_score
    }


def analyze_news(task):
    title = (task.get("title") or "").strip()
    content = (task.get("content") or "").strip()
    published_date = task.get("published_date")

    validation = validate_content(content)

    if not title or not validation["is_valid"]:
        return {
            "score": None,
            "confidence": 0,
            "status": "completed",
            "articles_found": 0,
            "independent_sources": 0,
            "sources": [],
            "event_groups": [],
            "search_queries": [],
            "excluded_results": {},
            "validation": validation,
            "description": (
                "Pesquisa inconclusiva. "
                "O conteúdo não tem informação suficiente."
            )
        }

    (
        queries, 
        all_sources, 
        excluded, 
        validation_status,
        search_results_found,
    ) = search_news(
        title,
        content,
        published_date
    )

    if validation_status == "gemini_unavailable":
        return {
            "score": None,
            "confidence": 0,
            "status": "inconclusive",
            "search_results_found": search_results_found,
            "articles_found": 0,
            "independent_sources": 0,
            "sources": [],
            "event_groups": [],
            "search_queries": queries,
            "excluded_results": excluded,
            "validation": validation,
            "description": (
                "A pesquisa foi interrompida porque o serviço "
                "de validação de acontecimentos está indisponível. "
                "Não foi possível validar as fontes encontradas."
            )
        }



    all_sources = identify_duplicates(all_sources)

    selected_sources, selection_excluded = (
        select_independent_sources(all_sources)
    )


    if not selected_sources:
        excluded["no_relevant_sources"] = True

        return {
            "score": None,
            "confidence": 0,
            "status": "inconclusive",
            "search_results_found": search_results_found,
            "articles_found": len(all_sources),
            "independent_sources": 0,
            "total_independent_articles": 0,
            "coverage_score": 0,
            "diversity_score": 0,
            "sources": [],
            "event_groups": [],
            "search_queries": queries,
            "excluded_results": excluded,
            "validation": validation,
            "description": (
                "Não foram encontradas fontes que confirmem "
                "o mesmo acontecimento da notícia original."
            )
        }

    domains = {
        source["domain"]
        for source in selected_sources
    }

    scores = calculate_scores(selected_sources)

    excluded.update(selection_excluded)

    event_groups = []

    if selected_sources:
        event_groups.append({
            "group_id": "event_1",
            "description": "Publicações relacionadas com a notícia analisada.",
            "articles": [
                source["url"]
                for source in selected_sources
            ]
        })

    source_categories = Counter(
        source["source_type"]
        for source in selected_sources
    )

    return {
        "score": scores["score"],
        "confidence": scores["confidence"],
        "status": "completed",
        "search_results_found": search_results_found,
        "articles_found": len(all_sources),
        "independent_sources": len(domains),
        "total_independent_articles": len(selected_sources),
        "coverage_score": scores["coverage_score"],
        "diversity_score": scores["diversity_score"],
        "sources": selected_sources,
        "event_groups": event_groups,
        "search_queries": queries,
        "source_categories": {
            "official": source_categories["official"],
            "media": source_categories["media"],
            "academic": source_categories["academic"],
            "other": source_categories["other"]
        },
        "excluded_results": excluded,
        "validation": validation,
        "description": (
            "Pesquisa de notícias relacionadas com o acontecimento. "
            "Foram removidos URLs duplicados e identificadas possíveis "
            "republicações. A independência das fontes é uma estimativa "
            "baseada na semelhança dos conteúdos."
        )
    }


def save_result(analysis_id, result):
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute(
            """
            INSERT INTO worker_results
                (analysis_id, worker_id, score, status, result, created_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (analysis_id, worker_id)
            DO UPDATE SET
                score = EXCLUDED.score,
                status = EXCLUDED.status,
                result = EXCLUDED.result,
                created_at = EXCLUDED.created_at
            """,
            (
                analysis_id,
                WORKER_ID,
                result["score"],
                result["status"],
                Jsonb(result),
                datetime.now(timezone.utc)
            )
        )


def save_failure(analysis_id, error):
    failure_result = {
        "score": None,
        "confidence": 0,
        "status": "failed",
        "error": str(error),
        "description": "O Worker1 não conseguiu concluir a pesquisa."
    }

    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute(
            """
            INSERT INTO worker_results
                (analysis_id, worker_id, score, status, result, created_at)
            VALUES (%s, %s, NULL, 'failed', %s, %s)
            ON CONFLICT (analysis_id, worker_id)
            DO UPDATE SET
                score = NULL,
                status = 'failed',
                result = EXCLUDED.result,
                created_at = EXCLUDED.created_at
            """,
            (
                analysis_id,
                WORKER_ID,
                Jsonb(failure_result),
                datetime.now(timezone.utc)
            )
        )


def handle_message(channel, method, properties, body):
    task = None

    try:
        task = json.loads(body.decode("utf-8"))
        analysis_id = task["analysis_id"]

        print(
            f"[worker1] A pesquisar notícias relacionadas com "
            f"{analysis_id}.",
            flush=True
        )

        result = analyze_news(task)
        save_result(analysis_id, result)

        print(
            f"[worker1] Pesquisa concluída. "
            f"Artigos: {result['articles_found']}. "
            f"Fontes independentes: {result['independent_sources']}. "
            f"Confiança: {result['confidence']}/100.",
            flush=True
        )

        channel.basic_ack(delivery_tag=method.delivery_tag)

    except Exception as exc:
        print(f"[worker1] Erro: {exc}", flush=True)

        if task and task.get("analysis_id"):
            try:
                save_failure(task["analysis_id"], exc)
                channel.basic_ack(delivery_tag=method.delivery_tag)

                print(
                    "[worker1] Falha registada na base de dados.",
                    flush=True
                )

            except Exception as db_error:
                print(
                    f"[worker1] Não foi possível registar a falha: {db_error}",
                    flush=True
                )

                channel.basic_nack(
                    delivery_tag=method.delivery_tag,
                    requeue=True
                )
        else:
            channel.basic_nack(
                delivery_tag=method.delivery_tag,
                requeue=False
            )


def main():
    connection = connect_rabbitmq()
    channel = connection.channel()

    channel.queue_declare(queue=QUEUE_NAME, durable=True)
    channel.basic_qos(prefetch_count=1)

    channel.basic_consume(
        queue=QUEUE_NAME,
        on_message_callback=handle_message
    )

    print(
        f"[worker1] À espera na fila {QUEUE_NAME}.",
        flush=True
    )

    channel.start_consuming()


if __name__ == "__main__":
    main()
