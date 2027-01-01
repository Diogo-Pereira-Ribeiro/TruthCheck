
import io
import os

import cv2
import numpy as np
from PIL import Image, ExifTags, ImageChops, ImageEnhance


def analyze_image(image_path):
    result = {
        "metadata": {},
        "image_info": {},
        "ela": {},
        "indicators": [],
        "status": "completed"
    }

    try:
        with Image.open(image_path) as image:
            image.load()

            result["image_info"] = {
                "format": image.format,
                "width": image.width,
                "height": image.height,
                "mode": image.mode,
                "file_size": os.path.getsize(image_path)
            }

            exif_data = image.getexif()

            for tag_id, value in exif_data.items():
                tag_name = ExifTags.TAGS.get(tag_id, str(tag_id))

                if isinstance(value, bytes):
                    value = value.decode("utf-8", errors="replace")

                result["metadata"][tag_name] = str(value)[:500]

            if not exif_data:
                result["indicators"].append(
                    "A imagem não contém metadados EXIF."
                )

            ela_buffer = io.BytesIO()

            image.convert("RGB").save(
                ela_buffer,
                format="JPEG",
                quality=90
            )

            ela_buffer.seek(0)

            recompressed = Image.open(ela_buffer)
            difference = ImageChops.difference(
                image.convert("RGB"),
                recompressed
            )

            enhanced = ImageEnhance.Contrast(difference)
            enhanced = enhanced.enhance(10)

            ela_array = np.asarray(enhanced, dtype=np.float32)

            result["ela"] = {
                "mean_difference": round(
                    float(np.mean(ela_array)), 3
                ),
                "maximum_difference": round(
                    float(np.max(ela_array)), 3
                )
            }

            if result["ela"]["mean_difference"] > 15:
                result["indicators"].append(
                    "Diferenças elevadas na análise ELA."
                )

            if image.width < 256 or image.height < 256:
                result["indicators"].append(
                    "Resolução reduzida. A análise pode ser limitada."
                )

    except Exception as exc:
        result["status"] = "failed"
        result["error"] = str(exc)

    return result
