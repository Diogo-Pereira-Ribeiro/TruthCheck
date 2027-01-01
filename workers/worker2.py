
import json
import os
import re
import time
from datetime import datetime, timezone

import pika
import psycopg
from pika.exceptions import AMQPConnectionError
from psycopg.types.json import Jsonb

from claim_verifier import analyze_evidence, compare_sources


WORKER_ID = "worker2"
QUEUE_NAME = "news.analysis.worker2"

RABBITMQ_URL = os.environ["RABBITMQ_URL"]
DATABASE_URL = os.environ["DATABASE_URL"]

WORKER1_WAIT_SECONDS = 180
WORKER1_POLL_INTERVAL = 3
MAX_SOURCES = 15


def connect_rabbitmq():
    params = pika.URLParameters(RABBITMQ_URL)

    while True:
        try:
            connection = pika.BlockingConnection(params)
            print("[worker2] Ligado ao RabbitMQ.", flush=True)
            return connection
        except AMQPConnectionError:
            print(
                "[worker2] RabbitMQ indisponível. "
                "Nova tentativa em 3 segundos.",
                flush=True
            )
            time.sleep(3)


def get_worker1_result(analysis_id):
    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute(
            """
            SELECT status, result
            FROM worker_results
            WHERE analysis_id = %s
              AND worker_id = 'worker1'
            """,
            (analysis_id,)
        ).fetchone()

    if not row:
        return None

    result = row[1]

    if isinstance(result, str):
        result = json.loads(result)

    return {
        "status": row[0],
        "result": result or {}
    }


def wait_for_worker1(analysis_id):
    print(
        f"[worker2] À espera dos resultados do Worker1: {analysis_id}.",
        flush=True
    )

    elapsed = 0

    while elapsed < WORKER1_WAIT_SECONDS:
        worker1 = get_worker1_result(analysis_id)

        if worker1:
            status = worker1["status"]

            if status in ("completed", "inconclusive", "failed"):
                return worker1

        time.sleep(WORKER1_POLL_INTERVAL)
        elapsed += WORKER1_POLL_INTERVAL

    raise TimeoutError(
        "O Worker1 não terminou a pesquisa dentro do tempo limite."
    )


def extract_claims(content):
    sentences = re.split(r"(?<=[.!?])\s+", content or "")
    claims = []

    for sentence in sentences:
        sentence = sentence.strip()

        if len(sentence.split()) >= 8:
            claims.append(sentence)

        if len(claims) >= 10:
            break

    return claims


def prepare_sources(sources):
    prepared = []
    seen_urls = set()

    for source in sources:
        url = source.get("url")

        if not url or url in seen_urls:
            continue

        content = (source.get("content") or "").strip()

        if not content:
            continue

        seen_urls.add(url)

        prepared.append({
            "title": source.get("title") or "",
            "url": url,
            "domain": source.get("domain") or "",
            "source_type": source.get("source_type") or "other",
            "content": content[:1500],
            "published_date": source.get("published_date"),
            "relevance": source.get("relevance", 0)
        })

        if len(prepared) >= MAX_SOURCES:
            break

    return prepared


def calculate_source_independence(sources):
    domains = {
        source["domain"]
        for source in sources
        if source.get("domain")
    }

    total = len(sources)

    if total == 0:
        return {
            "total_sources": 0,
            "unique_domains": 0,
            "independence_ratio": 0
        }

    return {
        "total_sources": total,
        "unique_domains": len(domains),
        "independence_ratio": round(
            len(domains) / total,
            3
        )
    }


def normalize_claim_results(claim_results):
    agreements = []
    contradictions = []
    unverified = []

    for claim in claim_results:
        verdict = (
            claim.get("verdict")
            or claim.get("status")
            or "insufficient"
        ).lower()

        if verdict == "supported":
            agreements.append(claim)

        elif verdict == "contradicted":
            contradictions.append(claim)

        else:
            unverified.append(claim)

    return agreements, contradictions, unverified


def analyze_news(task):
    analysis_id = task["analysis_id"]

    worker1 = wait_for_worker1(analysis_id)

    if worker1["status"] == "failed":
        raise RuntimeError(
            "O Worker1 falhou. Não existem fontes para comparar."
        )

    worker1_result = worker1["result"]

    sources = prepare_sources(
        worker1_result.get("sources") or []
    )

    if not sources:
        return {
            "score": None,
            "confidence": 0,
            "status": "inconclusive",
            "claims_compared": 0,
            "agreements": 0,
            "contradictions": 0,
            "omissions": [],
            "unverified_claims": [],
            "source_independence": calculate_source_independence([]),
            "sources_analyzed": 0,
            "claims": [],
            "summary": (
                "Não existem fontes suficientes para comparar "
                "a notícia."
            ),
            "limitations": [
                "O Worker1 não encontrou fontes utilizáveis."
            ]
        }

    claims = extract_claims(task.get("content", ""))

    if not claims:
        return {
            "score": None,
            "confidence": 0,
            "status": "inconclusive",
            "claims_compared": 0,
            "agreements": 0,
            "contradictions": 0,
            "omissions": [],
            "unverified_claims": [],
            "source_independence": calculate_source_independence(sources),
            "sources_analyzed": len(sources),
            "claims": [],
            "summary": (
                "Não foram identificadas afirmações suficientes "
                "para comparação."
            ),
            "limitations": [
                "O conteúdo não contém afirmações analisáveis."
            ]
        }

    print(
        f"[worker2] A comparar {len(claims)} afirmações "
        f"com {len(sources)} fontes.",
        flush=True
    )

    try:
        source_comparison = compare_sources(task, sources)

    except Exception as exc:
        print(
            f"[worker2] Falha na comparação entre fontes: {exc}",
            flush=True
        )

        source_comparison = {
            "status": "failed",
            "agreements": [],
            "contradictions": [],
            "omissions": [],
            "factual_differences": [],
            "summary": "A comparação entre fontes falhou.",
            "limitations": [
                "Não foi possível comparar as versões dos veículos."
            ]
        }

    verification = analyze_evidence(
        task,
        sources,
        claims
    )

    claim_results = verification.get("claims") or []

    agreements, contradictions, unverified = (
        normalize_claim_results(claim_results)
    )

    score = verification.get("score")
    confidence = verification.get("analysis_confidence", 0)
    coverage = verification.get("coverage", 0)
    supported_ratio = verification.get("supported_ratio")

    limitations = list(
        verification.get("limitations") or []
    )

    limitations.extend(
        source_comparison.get("limitations", [])
    )

    if score is None:
        status = "inconclusive"
    else:
        status = "completed"

    source_independence = calculate_source_independence(
        sources
    )

    return {
        "score": score,
        "confidence": confidence,
        "coverage": coverage,
        "supported_ratio": supported_ratio,
        "status": status,
        "claims_compared": len(claim_results),
        "agreements": len(agreements),
        "contradictions": len(contradictions),
        "omissions": source_comparison.get("omissions", []),
        "factual_differences": source_comparison.get(
            "factual_differences", []
        ),
        "source_agreements": source_comparison.get(
            "agreements", []
        ),
        "source_contradictions": source_comparison.get(
            "contradictions", []
        ),
        "source_comparison": source_comparison,
        "unverified_claims": unverified,
        "source_independence": source_independence,
        "sources_analyzed": len(sources),
        "claims": claim_results,
        "verification": verification,
        "summary": (
            f"Foram analisadas {len(claim_results)} afirmações. "
            f"{len(agreements)} corroboradas, "
            f"{len(contradictions)} contraditadas e "
            f"{len(unverified)} sem evidência suficiente."
        ),
        "limitations": limitations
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
        "description": (
            "O Worker2 não conseguiu concluir a comparação factual."
        )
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
    processing_success = False
    failure_saved = False

    try:
        task = json.loads(body.decode("utf-8"))
        analysis_id = task["analysis_id"]

        print(
            f"[worker2] A iniciar comparação factual: {analysis_id}.",
            flush=True
        )

        result = analyze_news(task)
        save_result(analysis_id, result)

        print(
            f"[worker2] Estado: {result['status']}. "
            f"Pontuação: {result['score']}. "
            f"Concordâncias: {result['agreements']}. "
            f"Contradições: {result['contradictions']}.",
            flush=True
        )

        processing_success = True

    except Exception as exc:
        print(f"[worker2] Erro: {exc}", flush=True)

        if task and task.get("analysis_id"):
            try:
                save_failure(task["analysis_id"], exc)
                failure_saved = True

                print(
                    "[worker2] Falha registada na base de dados.",
                    flush=True
                )

            except Exception as db_error:
                print(
                    f"[worker2] Não foi possível registar a falha: {db_error}",
                    flush=True
                )

    if not channel.is_open:
        print(
            "[worker2] Canal RabbitMQ fechado. "
            "A mensagem ficará sem confirmação e será reentregue.",
            flush=True
        )
        return

    try:
        if processing_success or failure_saved:
            channel.basic_ack(
                delivery_tag=method.delivery_tag
            )
        else:
            channel.basic_nack(
                delivery_tag=method.delivery_tag,
                requeue=bool(task and task.get("analysis_id"))
            )

    except Exception as ack_error:
        print(
            f"[worker2] Erro ao confirmar a mensagem: {ack_error}",
            flush=True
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
