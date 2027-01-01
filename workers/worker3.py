
import json
import os
import time
from pathlib import Path
from datetime import datetime, timezone

import pika
import psycopg
from psycopg.types.json import Jsonb

from image_analyzer import analyze_ai_image
from image_forensics import analyze_image
from image_search import search_image


WORKER_ID = "worker3"
QUEUE_NAME = "news.analysis.worker3"

RABBITMQ_URL = os.environ["RABBITMQ_URL"]
DATABASE_URL = os.environ["DATABASE_URL"]

IMAGE_STORAGE = Path("/shared/images").resolve()


def connect_rabbitmq():
    params = pika.URLParameters(RABBITMQ_URL)

    while True:
        try:
            connection = pika.BlockingConnection(params)
            print("[worker3] Ligado ao RabbitMQ.", flush=True)
            return connection
        except pika.exceptions.AMQPConnectionError:
            print(
                "[worker3] RabbitMQ indisponível. Nova tentativa em 3 segundos.",
                flush=True
            )
            time.sleep(3)


def validate_image_path(path):
    try:
        resolved = Path(path).resolve(strict=True)

        if not resolved.is_relative_to(IMAGE_STORAGE):
            return None

        if not resolved.is_file():
            return None

        return resolved

    except (OSError, ValueError):
        return None





def calculate_image_score(image_result):
    ai_detection = image_result.get("ai_detection", {})
    forensics = image_result.get("forensics", {})

    if ai_detection.get("status") != "completed":
        return None

    ai_probability = ai_detection.get("ai_probability")

    if not isinstance(ai_probability, (int, float)):
        return None

    if not 0 <= ai_probability <= 1:
        return None

    score = 100 * (1 - ai_probability)

    ela = forensics.get("ela", {})
    mean_difference = ela.get("mean_difference")

    if (
        forensics.get("status") == "completed"
        and isinstance(mean_difference, (int, float))
        and mean_difference > 15
    ):
        score -= 5

    return round(max(0, min(100, score)))


def analyze_images(task):
    image_urls = task.get("image_urls") or []
    image_paths = task.get("image_paths") or []

    if not image_urls and not image_paths:
        return {
            "score": None,
            "analysis_confidence": 0,
            "status": "not_applicable",
            "images_found": 0,
            "images_analyzed": 0,
            "images": [],
            "original_matches": [],
            "manipulation_indicators": [],
            "summary": "O artigo não contém imagens para analisar.",
            "limitations": [
                "A verificação de imagens não se aplica a este artigo."
            ]
        }

    if not image_paths:
        return {
            "score": None,
            "analysis_confidence": 0,
            "status": "inconclusive",
            "images_found": len(image_urls),
            "images_analyzed": 0,
            "images": [],
            "original_matches": [],
            "manipulation_indicators": [],
            "summary": "Não foi possível descarregar as imagens do artigo.",
            "limitations": [
                "Os URLs foram recebidos, mas nenhuma imagem ficou disponível.",
                "Não foi possível executar a análise visual."
            ]
        }

    analyzed_images = []
    all_indicators = []
    original_matches = []
    limitations = []

    for index, raw_path in enumerate(image_paths, start=1):
        print(
            f"[worker3] A analisar imagem {index}/{len(image_paths)}.",
            flush=True
        )

        image_path = validate_image_path(raw_path)

        if image_path is None:
            limitations.append(
                f"Imagem {index}: ficheiro inexistente ou caminho inválido."
            )
            continue

        image_result = {
            "image": image_path.name,
            "ai_detection": {},
            "forensics": {},
            "reverse_search": {}
        }

        try:
            image_result["ai_detection"] = analyze_ai_image(str(image_path))

            if image_result["ai_detection"].get("status") == "failed":
                limitations.append(
                    f"Imagem {index}: falha na deteção de IA."
                )

        except Exception as exc:
            image_result["ai_detection"] = {
                "status": "failed",
                "error": str(exc)
            }
            limitations.append(
                f"Imagem {index}: erro na deteção de IA."
            )

        try:
            image_result["forensics"] = analyze_image(str(image_path))

            if image_result["forensics"].get("status") == "failed":
                limitations.append(
                    f"Imagem {index}: falha na análise forense."
                )

            all_indicators.extend(
                image_result["forensics"].get("indicators", [])
            )

        except Exception as exc:
            image_result["forensics"] = {
                "status": "failed",
                "error": str(exc)
            }
            limitations.append(
                f"Imagem {index}: erro na análise forense."
            )

        try:
            image_result["reverse_search"] = search_image(str(image_path))

            if image_result["reverse_search"].get("status") != "completed":
                limitations.append(
                    f"Imagem {index}: pesquisa reversa indisponível."
                )
            else:
                original_matches.extend(
                    image_result["reverse_search"].get("matches", [])
                )

        except Exception as exc:
            image_result["reverse_search"] = {
                "status": "failed",
                "error": str(exc)
            }
            limitations.append(
                f"Imagem {index}: erro na pesquisa reversa."
            )

        image_result["score"] = calculate_image_score(image_result)
        analyzed_images.append(image_result)


    image_scores = [
        image["score"]
        for image in analyzed_images
        if image.get("score") is not None
    ]

    global_score = (
        round(sum(image_scores) / len(image_scores))
        if image_scores
        else None
    )

    
    unique_indicators = list(dict.fromkeys(all_indicators))
    unique_limitations = list(dict.fromkeys(limitations))

    reverse_search_completed = sum(
        1 for image in analyzed_images
        if image.get("reverse_search", {}).get("status") == "completed"
    )

    exact_matches = [
        match
        for match in original_matches
        if match.get("match_type") == "exact"
    ]

    partial_matches = [
        match
        for match in original_matches
        if match.get("match_type") == "partial"
    ]

    return {
        "score": global_score,
        "analysis_confidence": round(
            (len(image_scores) / len(analyzed_images)) * 100
        ) if image_paths else 0,
        "status": "completed" if global_score is not None else "inconclusive",
        "images_found": len(image_paths),
        "images_analyzed": len(analyzed_images),
        "images": analyzed_images,
        "original_matches": exact_matches + partial_matches,
        "manipulation_indicators": unique_indicators,
        "summary": (
            f"Foram analisadas {len(analyzed_images)} imagens. "
            f"Pontuação estimada de autenticidade: "
            f"{global_score}/100. "
            f"Foram encontradas {len(exact_matches)} correspondências "
            f"exatas e {len(partial_matches)} parciais."
            if global_score is not None
                else (
                    f"Foram analisadas {len(analyzed_images)} imagens, "
                    "mas não foi possível calcular uma pontuação de autenticidade."
                )           
        ),
        "limitations": unique_limitations + [
            "Correspondências visuais semelhantes não provam reutilização da imagem.",
            "Correspondências de páginas não identificam necessariamente a origem.",
            "Uma correspondência exata no mesmo fornecedor de imagens do artigo "
            "não prova que a imagem tenha sido publicada anteriormente."
        ]
    }

def sanitize_json(value):
    if isinstance(value, str):
        return value.replace("\x00", "")

    if isinstance(value, dict):
        return {
            sanitize_json(key): sanitize_json(item)
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [sanitize_json(item) for item in value]

    return value

def save_result(analysis_id, result):
    result = sanitize_json(result)
    if not isinstance(result, dict):
        raise ValueError("O resultado do Worker3 tem de ser um dicionário.")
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
        "status": "failed",
        "error": str(error),
        "description": "O Worker3 não conseguiu analisar as imagens."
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


def cleanup_images(paths):
    for raw_path in paths:
        image_path = validate_image_path(raw_path)

        if image_path is None:
            continue

        try:
            image_path.unlink()
            print(
                f"[worker3] Imagem temporária eliminada: {image_path.name}",
                flush=True
            )
        except OSError as exc:
            print(
                f"[worker3] Não foi possível eliminar {image_path.name}: {exc}",
                flush=True
            )


def handle_message(channel, method, properties, body):
    task = None

    try:
        task = json.loads(body.decode("utf-8"))
        analysis_id = task["analysis_id"]

        print(
            f"[worker3] A analisar imagens da notícia {analysis_id}.",
            flush=True
        )

        result = analyze_images(task)
        save_result(analysis_id, result)

        cleanup_images(task.get("image_paths") or [])

        print(
            f"[worker3] Estado: {result['status']}. "
            f"Imagens analisadas: {result['images_analyzed']}.",
            flush=True
        )

        channel.basic_ack(delivery_tag=method.delivery_tag)

    except Exception as exc:
        print(f"[worker3] Erro: {exc}", flush=True)

        if task and task.get("analysis_id"):
            try:
                save_failure(task["analysis_id"], exc)

                cleanup_images(task.get("image_paths") or [])

                channel.basic_ack(delivery_tag=method.delivery_tag)

                print(
                    "[worker3] Falha registada na base de dados.",
                    flush=True
                )

            except Exception as db_error:
                print(
                    f"[worker3] Não foi possível registar a falha: {db_error}",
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
        f"[worker3] À espera na fila {QUEUE_NAME}.",
        flush=True
    )

    channel.start_consuming()


if __name__ == "__main__":
    main()
