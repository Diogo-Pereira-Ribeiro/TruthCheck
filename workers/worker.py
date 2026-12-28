
import json
import os
import time
import re
from collections import Counter
from datetime import datetime, timezone
 
import pika
import psycopg
from psycopg.types.json import Jsonb

WORKER_ID = os.getenv("WORKER_ID", "worker1")
QUEUE_NAME = os.getenv("QUEUE_NAME", "news.analysis.worker1")
RABBITMQ_URL = os.environ["RABBITMQ_URL"]
DATABASE_URL = os.environ["DATABASE_URL"]


def connect_rabbitmq():
    params = pika.URLParameters(RABBITMQ_URL)

    while True:
        try:
            connection = pika.BlockingConnection(params)
            print(f"[{WORKER_ID}] Ligado ao RabbitMQ.", flush=True)
            return connection
        except pika.exceptions.AMQPConnectionError:
            print(f"[{WORKER_ID}] RabbitMQ indisponível. Nova tentativa em 3 segundos.", flush=True)
            time.sleep(3)


def analyze_news(task):
    title = task["title"].strip()
    content = task["content"].strip()
    text = f"{title} {content}"

    validation = validate_content(content)

    if not validation["is_valid"]:
        return {
            "score": None,
            "findings": {},
            "validation": validation,
            "description": (
                "Análise linguística inconclusiva. "
                "O conteúdo não tem características suficientes "
                "para uma avaliação fiável."
            )
        }

    sensational_words = [
        "chocante", "incrível", "escândalo", "urgente",
        "bomba", "milagre", "terrível", "surpreendente",
        "shocking", "incredible", "scandal", "urgent",
        "miracle", "terrible", "unbelievable"
    ]

    emotional_words = [
        "medo", "ódio", "pânico", "revolta", "desespero",
        "fear", "hate", "panic", "anger", "despair"
    ]

    absolute_expressions = [
        "sempre", "nunca", "todos", "ninguém",
        "sem dúvida", "garantido",
        "always", "never", "everyone", "nobody",
        "without a doubt", "guaranteed"
    ]

    findings = {
        "sensationalist_words": [
            word for word in sensational_words if word in text.lower()
        ],
        "emotional_words": [
            word for word in emotional_words if word in text.lower()
        ],
        "absolute_expressions": [
            expression for expression in absolute_expressions
            if expression in text.lower()
        ],
        "excessive_uppercase": (
            sum(1 for char in content if char.isupper()) /
            max(1, sum(1 for char in content if char.isalpha()))
        ) > 0.30,
    }

    penalty = (
        len(findings["sensationalist_words"]) * 5
        + len(findings["emotional_words"]) * 3
        + len(findings["absolute_expressions"]) * 4
        + (10 if findings["excessive_uppercase"] else 0)
    )

    score = max(0, 100 - penalty)

    return {
        "score": score,
        "findings": findings,
        "validation": validation,
        "description": "Análise linguística e de sensacionalismo."
}


def validate_content(content):
    normalized = content.strip().lower()

    letters = re.findall(
        r"[^\W\d_]",
        normalized,
        flags=re.UNICODE
    )

    words = re.findall(
        r"[^\W\d_]+",
        normalized,
        flags=re.UNICODE
    )

    reasons = []

    if len(letters) < 10:
        reasons.append("Poucas letras para uma análise linguística.")

    if re.search(r"(.)\1{11,}", normalized):
        reasons.append("Sequência excessiva de caracteres repetidos.")

    if len(words) >= 8:
        word_counts = Counter(words)

        unique_ratio = len(word_counts) / len(words)

        most_common_ratio = (
            word_counts.most_common(1)[0][1] / len(words)
        )

        if unique_ratio < 0.25:
            reasons.append("Vocabulário excessivamente repetitivo.")

        if most_common_ratio >= 0.60:
            reasons.append("Uma palavra aparece repetidamente.")

    return {
        "is_valid": len(reasons) == 0,
        "reasons": reasons,
        "word_count": len(words),
        "unique_words": len(set(words))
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
                datetime.now(timezone.utc),
            ),
        )


def save_failure(analysis_id, error):
    failure_result = {
        "error": str(error),
        "description": "O Worker não conseguiu concluir a análise."
    }

    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute(
            """
            INSERT INTO worker_results
                (analysis_id, worker_id, score, status, result, created_at)
            VALUES (%s, %s, NULL, %s, %s, %s)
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
                "failed",
                Jsonb(failure_result),
                datetime.now(timezone.utc),
            ),
        )



def handle_message(channel, method, properties, body):
    task = None

    try:
        task = json.loads(body.decode("utf-8"))

        print(
            f"[{WORKER_ID}] A analisar notícia {task['analysis_id']}.",
            flush=True
        )

        result = analyze_news(task)
        save_result(task["analysis_id"], result)

        print(
            f"[{WORKER_ID}] Análise concluída. Pontuação: {result['score']}/100.",
            flush=True
        )

        channel.basic_ack(delivery_tag=method.delivery_tag)

    except Exception as exc:
        print(f"[{WORKER_ID}] Erro: {exc}", flush=True)

        if task and task.get("analysis_id"):
            try:
                save_failure(task["analysis_id"], exc)
                channel.basic_ack(delivery_tag=method.delivery_tag)

                print(
                    f"[{WORKER_ID}] Falha registada na base de dados.",
                    flush=True
                )
            except Exception as db_error:
                print(
                    f"[{WORKER_ID}] Não foi possível registar a falha: {db_error}",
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

    print(f"[{WORKER_ID}] À espera na fila {QUEUE_NAME}.", flush=True)

    channel.start_consuming()


if __name__ == "__main__":
    main()