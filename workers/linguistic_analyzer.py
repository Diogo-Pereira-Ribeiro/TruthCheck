
import os
import sys
from functools import lru_cache

from huggingface_hub import snapshot_download


MODEL_ID = "abacusai/Smaug-AI-Image-Detector"


@lru_cache(maxsize=1)
def load_detector():
    model_path = snapshot_download(MODEL_ID)

    if model_path not in sys.path:
        sys.path.insert(0, model_path)

    from smaug_image_detect import SmaugImageDetect

    return SmaugImageDetect.from_pretrained(model_path)


def analyze_ai_image(image_path):
    if not os.path.isfile(image_path):
        return {
            "status": "failed",
            "error": "Ficheiro de imagem não encontrado."
        }

    try:
        detector = load_detector()

        probability = float(detector(image_path))

        probability = max(0.0, min(1.0, probability))

        if probability >= 0.5:
            verdict = "likely_ai_generated"
        else:
            verdict = "likely_real"

        return {
            "status": "completed",
            "ai_probability": round(probability, 4),
            "verdict": verdict,
            "model": MODEL_ID,
            "description": (
                "Estimativa automática. O resultado não "
                "constitui prova definitiva da origem da imagem."
            )
        }

    except Exception as exc:
        return {
            "status": "failed",
            "error": str(exc)
        }
