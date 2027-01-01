import json
import os
import uuid
from datetime import datetime, timezone

import pika
import psycopg
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from fastapi.middleware.cors import CORSMiddleware

import ipaddress
import socket
from pathlib import Path
from urllib.parse import urlparse, urljoin

import trafilatura
from trafilatura import extract_metadata
from bs4 import BeautifulSoup, Tag

import requests
from PIL import Image

DATABASE_URL = os.environ["DATABASE_URL"]
RABBITMQ_URL = os.environ["RABBITMQ_URL"]
QUEUES = ["news.analysis.worker1", "news.analysis.worker2", "news.analysis.worker3"]

IMAGE_STORAGE = Path("/shared/images")
MAX_IMAGE_SIZE = 10 * 1024 * 1024  # 10 MB
MAX_IMAGES = 30
MAX_IMAGE_PIXELS = 25_000_000
ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP"}




def validate_image_url(url):
    try:
        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            return False

        if not parsed.hostname or parsed.username or parsed.password:
            return False

        if parsed.port not in (None, 80, 443):
            return False

        addresses = socket.getaddrinfo(
            parsed.hostname,
            parsed.port or (443 if parsed.scheme == "https" else 80),
            type=socket.SOCK_STREAM
        )

        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])

            if not ip.is_global:
                return False

        return True

    except (ValueError, socket.gaierror, OSError):
        return False


def download_image(url, analysis_id):
    IMAGE_STORAGE.mkdir(parents=True, exist_ok=True)

    current_url = url

    try:
        with requests.Session() as session:
            session.trust_env = False

            for _ in range(6):
                if not validate_image_url(current_url):
                    return None

                response = session.get(
                    current_url,
                    stream=True,
                    allow_redirects=False,
                    timeout=(5, 15),
                    headers={"User-Agent": "TruthCheck/1.0"}
                )

                if response.is_redirect:
                    location = response.headers.get("Location")
                    response.close()

                    if not location:
                        return None

                    current_url = urljoin(current_url, location)
                    continue

                response.raise_for_status()

                content_length = response.headers.get("Content-Length")
                if content_length and int(content_length) > MAX_IMAGE_SIZE:
                    response.close()
                    return None

                image_data = bytearray()

                for chunk in response.iter_content(chunk_size=8192):
                    if not chunk:
                        continue

                    image_data.extend(chunk)

                    if len(image_data) > MAX_IMAGE_SIZE:
                        response.close()
                        return None

                response.close()

                from io import BytesIO

                with Image.open(BytesIO(image_data)) as image:
                    if image.format not in ALLOWED_IMAGE_FORMATS:
                        return None

                    if image.width * image.height > MAX_IMAGE_PIXELS:
                        return None

                    image.verify()

                filename = f"{analysis_id}_{uuid.uuid4().hex}.img"
                image_path = IMAGE_STORAGE / filename
                image_path.write_bytes(image_data)

                return str(image_path)

            return None

    except Exception:
        return None

def fetch_article_html(url):
    current_url = url
    max_page_size = 5 * 1024 * 1024

    try:
        with requests.Session() as session:
            session.trust_env = False

            for _ in range(6):
                if not validate_image_url(current_url):
                    raise ValueError("URL da notícia inválido ou não permitido.")

                response = session.get(
                    current_url,
                    stream=True,
                    allow_redirects=False,
                    timeout=(5, 15),
                    headers={
                        "User-Agent": "Mozilla/5.0 TruthCheck/1.0",
                        "Accept": "text/html"
                    }
                )

                if response.is_redirect:
                    location = response.headers.get("Location")
                    response.close()

                    if not location:
                        raise ValueError("Redirecionamento sem destino.")

                    current_url = urljoin(current_url, location)
                    continue

                response.raise_for_status()

                content_type = response.headers.get("Content-Type", "").lower()

                if "text/html" not in content_type:
                    response.close()
                    raise ValueError("O endereço não corresponde a uma página HTML.")

                html_data = bytearray()

                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        html_data.extend(chunk)

                    if len(html_data) > max_page_size:
                        response.close()
                        raise ValueError("A página da notícia excede o limite permitido.")

                response.close()

                encoding = response.encoding or "utf-8"
                html = html_data.decode(encoding, errors="replace")

                return html, current_url

            raise ValueError("Demasiados redirecionamentos.")

    except requests.RequestException as exc:
        raise ValueError(f"Falha ao obter a notícia: {exc}")

def get_string_attr(tag: Tag, name: str) -> str | None:
    value = tag.get(name)

    if isinstance(value, str):
        return value

    if isinstance(value, list):
        return " ".join(str(item) for item in value)

    return None

def extract_article_data(html, url):
    soup = BeautifulSoup(html, "html.parser")

    metadata = extract_metadata(html, default_url=url)
    published_date = (
        metadata.date.strip()[:10]
        if metadata and metadata.date
        else None
    )
    title = metadata.title if metadata else None

    if not title:
        og_title = soup.find("meta", property="og:title")
        title = get_string_attr(og_title, "content") if isinstance(og_title, Tag) else None

    if not title:
        h1 = soup.find("h1")
        title = h1.get_text(" ", strip=True) if h1 else None

    if not title and soup.title:
        title = soup.title.get_text(" ", strip=True)

    content = trafilatura.extract(
        html,
        url=url,
        include_comments=False,
        include_tables=True,
        favor_precision=True
    )

    if not title or not content:
        raise ValueError(
            "Não foi possível extrair o título ou o texto da notícia."
        )

    title = title.strip()[:500]
    content = content.strip()[:30000]

    image_urls = []

    # Imagens principais definidas nos metadados
    for tag in soup.find_all("meta"):
        if not isinstance(tag, Tag):
            continue

        property_name = (
            get_string_attr(tag, "property")
            or get_string_attr(tag, "name")
            or ""
        ).lower()

        if property_name in ("og:image", "twitter:image"):
            image_url = get_string_attr(tag, "content")

            if image_url:
                image_urls.append(urljoin(url, image_url))

    article_container = soup.find("article") or soup.find("main") or soup

    # Imagens do artigo
    for img in article_container.find_all("img"):
        if not isinstance(img, Tag):
            continue

        width = get_string_attr(img, "width")
        height = get_string_attr(img, "height")

        try:
            if width and int(width) < 250:
                continue
            if height and int(height) < 250:
                continue
        except (ValueError, TypeError):
            pass

        candidates = []
        srcset = get_string_attr(img, "srcset")

        if srcset:
            for candidate in srcset.split(","):
                parts = candidate.strip().split()

                if not parts:
                    continue

                image_url = parts[0]
                size = 0

                if len(parts) > 1:
                    descriptor = parts[1]

                    if descriptor.endswith("w"):
                        try:
                            size = int(descriptor[:-1])
                        except ValueError:
                            pass

                candidates.append((size, image_url))

        if candidates:
            image_url = max(candidates, key=lambda item: item[0])[1]
        else:
            image_url = (
                get_string_attr(img, "data-src")
                or get_string_attr(img, "data-lazy-src")
                or get_string_attr(img, "src")
            )

        if image_url:
            image_urls.append(urljoin(url, image_url))

    unique_images = list(dict.fromkeys(image_urls))


    return title, content, unique_images[:MAX_IMAGES], published_date



app = FastAPI(title="TruthCheck API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def db():
    return psycopg.connect(DATABASE_URL)


def init_database():
    with db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS analyses (
                analysis_id UUID PRIMARY KEY,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                url TEXT,
                language VARCHAR(2) NOT NULL,
                status VARCHAR(20) NOT NULL,
                created_at TIMESTAMPTZ NOT NULL
            )
            """
        )

        conn.execute(
            """
            ALTER TABLE analyses
            ADD COLUMN IF NOT EXISTS global_score INTEGER
            """
        )

        conn.execute(
            """
            ALTER TABLE analyses
            ADD COLUMN IF NOT EXISTS analysis_confidence INTEGER
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS worker_results (
                id SERIAL PRIMARY KEY,
                analysis_id UUID NOT NULL REFERENCES analyses(analysis_id),
                worker_id VARCHAR(20) NOT NULL,
                score INTEGER,
                status VARCHAR(20) NOT NULL,
                result JSONB,
                created_at TIMESTAMPTZ NOT NULL,
                UNIQUE (analysis_id, worker_id)
            )
            """
        )

        conn.execute(
            """
            



CREATE OR REPLACE FUNCTION update_analysis_score()
RETURNS TRIGGER AS $$
DECLARE
    w1_status TEXT;
    w2_status TEXT;
    w3_status TEXT;

    w2_score NUMERIC;
    w3_score NUMERIC;

    w1_confidence NUMERIC;
    w2_confidence NUMERIC;
    w3_confidence NUMERIC;

    calculated_score INTEGER;
    calculated_confidence INTEGER;
BEGIN
    SELECT
        MAX(status) FILTER (WHERE worker_id = 'worker1'),
        MAX(status) FILTER (WHERE worker_id = 'worker2'),
        MAX(status) FILTER (WHERE worker_id = 'worker3'),

        MAX(score) FILTER (WHERE worker_id = 'worker2'),
        MAX(score) FILTER (WHERE worker_id = 'worker3'),

        MAX(NULLIF(result->>'confidence', '')::NUMERIC)
            FILTER (WHERE worker_id = 'worker1'),

        MAX(NULLIF(result->>'confidence', '')::NUMERIC)
            FILTER (WHERE worker_id = 'worker2'),

        MAX(NULLIF(result->>'analysis_confidence', '')::NUMERIC)
            FILTER (WHERE worker_id = 'worker3')

    INTO
        w1_status,
        w2_status,
        w3_status,
        w2_score,
        w3_score,
        w1_confidence,
        w2_confidence,
        w3_confidence

    FROM worker_results
    WHERE analysis_id = NEW.analysis_id;

    IF w1_status IS NULL
       OR w2_status IS NULL
       OR w3_status IS NULL THEN
        RETURN NEW;
    END IF;

    IF 'failed' IN (w1_status, w2_status, w3_status) THEN
        UPDATE analyses
        SET status = 'failed',
            global_score = NULL,
            analysis_confidence = NULL
        WHERE analysis_id = NEW.analysis_id;

        RETURN NEW;
    END IF;

    IF w1_status NOT IN ('completed', 'inconclusive')
       OR w2_status NOT IN ('completed', 'inconclusive')
       OR w3_status NOT IN (
           'completed',
           'not_applicable',
           'inconclusive'
       ) THEN
        RETURN NEW;
    END IF;

        -- Calcula a pontuação global.
    IF w2_status = 'completed'
       AND w2_score IS NOT NULL
       AND w3_status = 'completed'
       AND w3_score IS NOT NULL THEN

        calculated_score := ROUND(
            (w2_score * 0.60) + (w3_score * 0.40)
        )::INTEGER;

    ELSIF w2_status = 'completed'
       AND w2_score IS NOT NULL
       AND w3_status IN ('inconclusive', 'not_applicable') THEN

        calculated_score := ROUND(w2_score)::INTEGER;

    ELSE
        calculated_score := NULL;
    END IF;

    -- Worker1 inconclusivo contribui com confiança zero.
    -- Workers inconclusivos também contribuem com confiança zero.
    IF w3_status = 'not_applicable' THEN
        calculated_confidence := ROUND(
            (
                CASE WHEN w1_status = 'completed'
                    THEN COALESCE(w1_confidence, 0)
                    ELSE 0
                END
                +
                CASE WHEN w2_status = 'completed'
                    THEN COALESCE(w2_confidence, 0)
                    ELSE 0
                END
            ) / 2
        )::INTEGER;
    ELSE
        calculated_confidence := ROUND(
            (
                CASE WHEN w1_status = 'completed'
                    THEN COALESCE(w1_confidence, 0)
                    ELSE 0
                END
                +
                CASE WHEN w2_status = 'completed'
                    THEN COALESCE(w2_confidence, 0)
                    ELSE 0
                END
                +
                CASE WHEN w3_status = 'completed'
                    THEN COALESCE(w3_confidence, 0)
                    ELSE 0
                END
            ) / 3
        )::INTEGER;
    END IF;

    UPDATE analyses
    SET status = CASE
            WHEN calculated_score IS NULL THEN 'inconclusive'
            ELSE 'completed'
        END,
        global_score = calculated_score,
        analysis_confidence = calculated_confidence
    WHERE analysis_id = NEW.analysis_id;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

            """
        )

        conn.execute(
            """
            DROP TRIGGER IF EXISTS worker_results_update_analysis
            ON worker_results;
            """
        )

        conn.execute(
            """
            CREATE TRIGGER worker_results_update_analysis
            AFTER INSERT OR UPDATE ON worker_results
            FOR EACH ROW
            EXECUTE FUNCTION update_analysis_score();
            """
        )


def publish_tasks(payload):
    connection = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
    try:
        channel = connection.channel()
        for queue in QUEUES:
            channel.queue_declare(queue=queue, durable=True)
            channel.basic_publish(
                exchange="", routing_key=queue,
                body=json.dumps(payload).encode("utf-8"),
                properties=pika.BasicProperties(delivery_mode=2, content_type="application/json"),
            )
    finally:
        connection.close()

class AnalysisRequest(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=500)
    content: str | None = Field(default=None, min_length=20, max_length=30000)
    url: str | None = None
    language: str = Field(default="pt", pattern="^(pt|en)$")
    image_urls: list[str] = Field(default_factory=list, max_length=30)

@app.post("/api/analyses", status_code=202)
def create_analysis(request: AnalysisRequest):
    analysis_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc)

    title = request.title
    content = request.content
    image_urls = request.image_urls
    article_url = request.url
    published_date = None

    try:
        if title and content:
            # Pedido enviado pela extensão.
            pass

        elif article_url:
            # Pedido enviado pelo website.
            html, article_url = fetch_article_html(article_url)

            title, content, extracted_images, published_date = extract_article_data(
                html,
                article_url
            )

            image_urls = list(dict.fromkeys(
                image_urls + extracted_images
            ))[:MAX_IMAGES]

        else:
            raise HTTPException(
                status_code=422,
                detail="É necessário fornecer um URL ou título e conteúdo."
            )

        image_paths = []

        for image_url in image_urls[:MAX_IMAGES]:
            image_path = download_image(image_url, analysis_id)

            if image_path:
                image_paths.append(image_path)

        payload = {
            "analysis_id": analysis_id,
            "title": title,
            "content": content,
            "url": article_url,
            "published_date": published_date,
            "language": request.language,
            "image_urls": image_urls,
            "image_paths": image_paths,
        }

        with db() as conn:
            conn.execute(
                "INSERT INTO analyses "
                "(analysis_id, title, content, url, language, status, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    analysis_id,
                    title,
                    content,
                    article_url,
                    request.language,
                    "processing",
                    created_at,
                ),
            )

        publish_tasks(payload)

    except HTTPException:
        raise

    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Falha ao iniciar análise: {exc}"
        )

    return {"analysis_id": analysis_id, "status": "processing"}


@app.on_event("startup")
def startup():
    init_database()


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "truthcheck-backend"}

@app.get("/api/analyses/{analysis_id}")
def get_analysis(analysis_id: str):
    try:
        parsed_id = uuid.UUID(analysis_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="ID inválido")

    with db() as conn:
        row = conn.execute(
            """
            SELECT analysis_id, title, url, language,
                status, created_at, global_score,
                analysis_confidence
            FROM analyses
            WHERE analysis_id = %s
            """,
            (parsed_id,)
        ).fetchone()

        if row is None:
            raise HTTPException(
                status_code=404,
                detail="Análise não encontrada"
            )

        worker_rows = conn.execute(
            """
            SELECT worker_id, score, status, result
            FROM worker_results
            WHERE analysis_id = %s
            ORDER BY worker_id
            """,
            (parsed_id,)
        ).fetchall()

    workers = {}

    for worker in worker_rows:
        workers[worker[0]] = {
            "score": worker[1],
            "status": worker[2],
            "result": worker[3]
        }

    return {
        "analysis_id": str(row[0]),
        "title": row[1],
        "url": row[2],
        "language": row[3],
        "status": row[4],
        "created_at": row[5].isoformat(),
        "global_score": row[6],
        "analysis_confidence": row[7],
        "workers": workers
    }
