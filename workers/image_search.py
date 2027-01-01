
import hashlib
import os
import requests

from urllib.parse import urlparse


API_URL = "https://vision.googleapis.com/v1/images:annotate"
API_KEY = os.getenv("GOOGLE_CLOUD_VISION_API_KEY")


def calculate_image_hash(image_path):
    digest = hashlib.sha256()

    with open(image_path, "rb") as image_file:
        for chunk in iter(lambda: image_file.read(8192), b""):
            digest.update(chunk)

    return digest.hexdigest()


def normalize_matches(matches):
    normalized = []
    seen_urls = set()

    for match in matches:
        url = match.get("url")

        if not url or url in seen_urls:
            continue

        seen_urls.add(url)

        domain = urlparse(url).netloc

        normalized.append({
            "title": match.get("title"),
            "url": url,
            "domain": domain,
            "source": match.get("source"),
            "match_type": match.get("match_type")
        })

    return normalized


def search_image(image_path):
    image_hash = calculate_image_hash(image_path)

    if not API_KEY:
        return {
            "status": "not_configured",
            "image_hash": image_hash,
            "matches": [],
            "description": "A chave da Google Cloud Vision API não está configurada."
        }

    try:
        with open(image_path, "rb") as image_file:
            image_content = image_file.read()

        import base64

        encoded_image = base64.b64encode(image_content).decode("utf-8")

        payload = {
            "requests": [
                {
                    "image": {
                        "content": encoded_image
                    },
                    "features": [
                        {
                            "type": "WEB_DETECTION",
                            "maxResults": 10
                        }
                    ]
                }
            ]
        }

        response = requests.post(
            API_URL,
            params={"key": API_KEY},
            json=payload,
            timeout=60
        )

        response.raise_for_status()

        data = response.json()
        annotations = data.get("responses", [{}])[0]

        if "error" in annotations:
            return {
                "status": "failed",
                "image_hash": image_hash,
                "matches": [],
                "description": annotations["error"].get(
                    "message", "Erro na Google Cloud Vision API."
                )
            }

        web_detection = annotations.get("webDetection", {})

        raw_matches = []

        for page in web_detection.get("pagesWithMatchingImages", []):
            raw_matches.append({
                "url": page.get("url"),
                "title": page.get("pageTitle"),
                "source": "Google Cloud Vision",
                "match_type": "page_match"
            })

        for image in web_detection.get("fullMatchingImages", []):
            raw_matches.append({
                "url": image.get("url"),
                "source": "Google Cloud Vision",
                "match_type": "exact"
            })

        for image in web_detection.get("partialMatchingImages", []):
            raw_matches.append({
                "url": image.get("url"),
                "source": "Google Cloud Vision",
                "match_type": "partial"
            })

        for image in web_detection.get("visuallySimilarImages", []):
            raw_matches.append({
                "url": image.get("url"),
                "source": "Google Cloud Vision",
                "match_type": "visually_similar"
            })

        matches = normalize_matches(raw_matches)

        entities = [
            {
                "description": entity.get("description"),
                "score": entity.get("score")
            }
            for entity in web_detection.get("webEntities", [])
            if entity.get("description")
        ]

        return {
            "status": "completed",
            "image_hash": image_hash,
            "matches": matches,
            "entities": entities,
            "description": (
                f"Pesquisa reversa concluída. "
                f"Foram encontradas {len(matches)} correspondências."
            )
        }

    except requests.exceptions.RequestException as exc:
        return {
            "status": "failed",
            "image_hash": image_hash,
            "matches": [],
            "description": f"Erro de comunicação com a Google Cloud Vision: {exc}"
        }

    except Exception as exc:
        return {
            "status": "failed",
            "image_hash": image_hash,
            "matches": [],
            "description": f"Erro na pesquisa reversa: {exc}"
        }
