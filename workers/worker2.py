
import json
import os
import re
import time
from datetime import datetime, timezone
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


WORKER_ID = "worker2"
QUEUE_NAME = "news.analysis.worker2"

RABBITMQ_URL = os.environ["RABBITMQ_URL"]
DATABASE_URL = os.environ["DATABASE_URL"]
TAVILY_API_KEY = os.environ["TAVILY_API_KEY"]

MIN_RELEVANCE = 0.45
MAX_SOURCES_PER_DOMAIN = 2

tavily = TavilyClient(api_key=TAVILY_API_KEY)


def connect_rabbitmq():
    params = pika.URLParameters(RABBITMQ_URL)

    while True:
        try:
            connection = pika.BlockingConnection(params)
            print("[worker2] Ligado ao RabbitMQ.", flush=True)
            return connection
        except pika.exceptions.AMQPConnectionError:
            print(
                "[worker2] RabbitMQ indisponível. Nova tentativa em 3 segundos.",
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
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            if not key.lower().startswith("utm_")
            and key.lower() not in tracking_parameters
        ]

        normalized = urlunparse((
            parsed.scheme.lower(),
            hostname,
            path,
            "",
            urlencode(query_parameters),
            ""
        ))

        return normalized

    except Exception:
        return None


def domain_matches(domain, known_domains):
    return any(
        domain == known
        or domain.endswith("." + known)
        for known in known_domains
    )


def classify_source(domain):
    domain = normalize_domain(domain)

    official_domains = [
        "gov.pt",
        "gov",
        "gov.uk",
        "gov.br",
        "gouv.fr",
        "europa.eu",
        "parlamento.pt",
        "dgeg.gov.pt",
        "diariodarepublica.pt",
        "dre.pt",
        "who.int",
        "un.org",
        "oecd.org",
        "ecb.europa.eu"
    ]

    media_domains = [
        "publico.pt",
        "jn.pt",
        "tsf.pt",
        "sicnoticias.pt",
        "rtp.pt",
        "observador.pt",
        "expresso.pt",
        "cnnportugal.iol.pt",
        "reuters.com",
        "bbc.com",
        "apnews.com",
        "theguardian.com",
        "nytimes.com",
        "washingtonpost.com",
        "france24.com",
        "dw.com",
        "euronews.com",
        "jornalptgreen.pt",
        "greensavers.sapo.pt",
        "ambienteonline.pt",
        "jornaleconomico.sapo.pt"
    ]

    academic_domains = [
        "edu",
        "edu.pt",
        "ac.uk",
        "ac.pt",
        "edu.au",
        "edu.br",
        "edu.cn",
        "arxiv.org",
        "nature.com",
        "science.org",
        "sciencedirect.com",
        "springer.com",
        "pubmed.ncbi.nlm.nih.gov"
    ]

    if domain_matches(domain, official_domains):
        return "official"

    if domain_matches(domain, media_domains):
        return "media"

    if domain_matches(domain, academic_domains):
        return "academic"

    return "other"


def normalize_published_date(value):
    if not value:
        return None

    if not isinstance(value, str):
        return None

    value = value.strip()

    if not value:
        return None

    try:
        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )
        return parsed.date().isoformat()
    except ValueError:
        pass

    date_formats = [
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%Y/%m/%d"
    ]

    for date_format in date_formats:
        try:
            parsed = datetime.strptime(value, date_format)
            return parsed.date().isoformat()
        except ValueError:
            continue

    return None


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


def calculate_quality(sources):
    if not sources:
        return 0

    domain_relevance = {}

    for source in sources:
        domain = source["domain"]
        relevance = source["relevance"]

        domain_relevance[domain] = max(
            domain_relevance.get(domain, 0),
            relevance
        )

    relevance_values = list(domain_relevance.values())

    relevance_score = (
        sum(relevance_values) / len(relevance_values) * 100
        if relevance_values else 0
    )

    domain_categories = {
        source["domain"]: source["source_type"]
        for source in sources
    }

    categories = set(domain_categories.values())
    diversity_score = min(100, len(categories) * 25)

    dated_domains = {
        source["domain"]
        for source in sources
        if source["published_date"]
    }

    total_domains = len(domain_categories)

    date_score = (
        len(dated_domains) / total_domains * 100
        if total_domains else 0
    )

    quality_score = round(
        relevance_score * 0.70
        + diversity_score * 0.20
        + date_score * 0.10
    )

    return max(0, min(100, quality_score))


def limit_sources_per_domain(sources):
    grouped_sources = {}

    for source in sources:
        grouped_sources.setdefault(
            source["domain"], []
        ).append(source)

    accepted = []
    excluded = 0

    for domain_sources in grouped_sources.values():
        domain_sources.sort(
            key=lambda source: source["relevance"],
            reverse=True
        )

        accepted.extend(
            domain_sources[:MAX_SOURCES_PER_DOMAIN]
        )

        excluded += max(
            0,
            len(domain_sources) - MAX_SOURCES_PER_DOMAIN
        )

    accepted.sort(
        key=lambda source: source["relevance"],
        reverse=True
    )

    return accepted, excluded


def analyze_sources(task):
    title = task["title"]
    content = task["content"]

    claims = extract_claims(content)

    queries = [
        {
            "type": "title",
            "query": title
        }
    ]

    for claim in claims:
        queries.append({
            "type": "claim",
            "query": claim
        })

    print(
        f"[worker2] A executar {len(queries)} pesquisas.",
        flush=True
    )

    sources_by_url = {}

    excluded_low_relevance = 0
    excluded_invalid_url = 0
    excluded_empty_content = 0

    for search in queries:
        response = tavily.search(
            query=search["query"],
            search_depth="basic",
            topic="general",
            max_results=5
        )

        for item in response.get("results", []):
            url = item.get("url", "")
            normalized_url = normalize_url(url)

            if not normalized_url:
                excluded_invalid_url += 1
                continue

            relevance = item.get("score")

            if (
                not isinstance(relevance, (int, float))
                or relevance < MIN_RELEVANCE
            ):
                excluded_low_relevance += 1
                continue

            source_title = (item.get("title") or "").strip()
            source_content = (item.get("content") or "").strip()

            if not source_content:
                excluded_empty_content += 1
                continue

            parsed = urlparse(normalized_url)
            domain = normalize_domain(parsed.hostname)

            published_date = normalize_published_date(
                item.get("published_date")
            )

            if normalized_url not in sources_by_url:
                sources_by_url[normalized_url] = {
                    "title": source_title,
                    "url": normalized_url,
                    "domain": domain,
                    "source_type": classify_source(domain),
                    "content": source_content,
                    "relevance": float(relevance),
                    "published_date": published_date,
                    "date_status": (
                        "available"
                        if published_date
                        else "unknown"
                    ),
                    "matched_queries": []
                }

            source = sources_by_url[normalized_url]

            if search["type"] not in source["matched_queries"]:
                source["matched_queries"].append(search["type"])

            if relevance > source["relevance"]:
                source["relevance"] = float(relevance)

            if published_date and not source["published_date"]:
                source["published_date"] = published_date
                source["date_status"] = "available"

            if len(source_content) > len(source["content"]):
                source["content"] = source_content

            if not source["title"] and source_title:
                source["title"] = source_title

    all_sources = list(sources_by_url.values())

    sources, excluded_domain_limit = limit_sources_per_domain(
        all_sources
    )

    domains = {
        source["domain"]
        for source in sources
    }

    official_count = sum(
        1 for source in sources
        if source["source_type"] == "official"
    )

    media_count = sum(
        1 for source in sources
        if source["source_type"] == "media"
    )

    academic_count = sum(
        1 for source in sources
        if source["source_type"] == "academic"
    )

    other_count = sum(
        1 for source in sources
        if source["source_type"] == "other"
    )

    coverage_score = min(
        100,
        len(sources) * 10 + len(domains) * 10
    )

    quality_score = calculate_quality(sources)

    excluded_results = {
        "low_relevance": excluded_low_relevance,
        "invalid_url": excluded_invalid_url,
        "empty_content": excluded_empty_content,
        "domain_limit": excluded_domain_limit
    }

    return {
        "score": quality_score,
        "source_quality_score": quality_score,
        "coverage_score": coverage_score,
        "search_queries": queries,
        "claims_searched": claims,
        "total_sources": len(sources),
        "unique_domains": len(domains),
        "excluded_results": excluded_results,
        "source_categories": {
            "official": official_count,
            "media": media_count,
            "academic": academic_count,
            "other": other_count
        },
        "sources": sources,
        "evidence_status": "requires_verification",
        "description": (
            "A pontuação avalia a relevância dos resultados, "
            "a diversidade das categorias de fontes e a "
            "disponibilidade de datas. São excluídos resultados "
            "com relevância inferior a 0.45, sem conteúdo ou "
            "acima do limite de fontes por domínio. A classificação "
            "dos domínios não garante a credibilidade das fontes "
            "nem a veracidade das afirmações."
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
                "completed",
                Jsonb(result),
                datetime.now(timezone.utc)
            )
        )


def save_failure(analysis_id, error):
    failure_result = {
        "error": str(error),
        "description": "O Worker 2 não conseguiu concluir a pesquisa de fontes."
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

        print(
            f"[worker2] A analisar notícia {task['analysis_id']}.",
            flush=True
        )

        result = analyze_sources(task)
        save_result(task["analysis_id"], result)

        excluded_total = sum(
            result["excluded_results"].values()
        )

        print(
            f"[worker2] Pesquisa concluída. "
            f"{result['total_sources']} fontes aceites. "
            f"Qualidade: {result['score']}/100. "
            f"Cobertura: {result['coverage_score']}/100. "
            f"Excluídas: {excluded_total}.",
            flush=True
        )

        channel.basic_ack(
            delivery_tag=method.delivery_tag
        )

    except Exception as exc:
        print(f"[worker2] Erro: {exc}", flush=True)

        if task and task.get("analysis_id"):
            try:
                save_failure(task["analysis_id"], exc)

                channel.basic_ack(
                    delivery_tag=method.delivery_tag
                )

                print(
                    "[worker2] Falha registada na base de dados.",
                    flush=True
                )

            except Exception as db_error:
                print(
                    f"[worker2] Não foi possível registar a falha: {db_error}",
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
        f"[worker2] À espera na fila {QUEUE_NAME}.",
        flush=True
    )

    channel.start_consuming()


if __name__ == "__main__":
    main()
