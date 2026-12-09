"""
Utility helpers

Small helpers used across the project. Currently includes:
- `ensure_model_available(local_path, repo_id, filename)`: ensure a model file exists locally and
    download it from Hugging Face if needed.
- `yolo_imgsz(width, height)`: the YOLO inference size for an image.

Example usage:
    from utils import ensure_model_available
    local = ensure_model_available('models/train/weights/best.pt', 'emmabhl/yolov8m-ScalebarDetection', 'best.pt')
"""

import logging as log
import os

from huggingface_hub import hf_hub_download

# YOLO inference size limits (see `yolo_imgsz`)
YOLO_IMGSZ_FLOOR = 640  # never below the detector's usual size
YOLO_IMGSZ_CAP = 2560  # bounds GPU memory and run time on very large images


def yolo_imgsz(width: int, height: int) -> int:
    """Pick the YOLO inference size for an image, close to its native resolution.

    A scale bar has a fixed physical size, so letting YOLO shrink a large image to
    its default input size shrinks the bar below the detection threshold (a 4400 px
    image lost its bar entirely). Running near native resolution keeps it
    detectable. The size is the longer side, clamped to
    [YOLO_IMGSZ_FLOOR, YOLO_IMGSZ_CAP] and rounded to YOLO's stride of 32.

    Args:
        width (int): Image width in pixels.
        height (int): Image height in pixels.

    Returns:
        imgsz (int): Inference size to pass to ``YOLO.predict``.
    """
    size = min(max(width, height), YOLO_IMGSZ_CAP)
    size = max(size, YOLO_IMGSZ_FLOOR)
    return int(round(size / 32) * 32)


def handler(signum, frame):
    raise TimeoutError("Image loading timed out.")


def ensure_model_available(local_path: str, repo_id: str, filename: str) -> str:
    """
    Ensures that a model file exists locally.
    If not, downloads it from a Hugging Face model repository.

    Args:
        local_path (str): Final local path (e.g. 'models/train/weights/best.pt')
        repo_id (str): Hugging Face repo ID (e.g. 'yourname/my-private-yolov8m')
        filename (str): File inside the HF repo (e.g. 'best.pt')
    """

    # If already present, nothing to do
    if os.path.exists(local_path):
        return local_path

    # Ensure parent directory exists
    os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)

    # Download to HF cache
    downloaded_path = hf_hub_download(
        repo_id=repo_id,
        filename=filename,
    )

    # Copy from cache to your desired folder
    import shutil

    shutil.copy(downloaded_path, local_path)

    log.info(
        f"   Model downloaded from Hugging Face ({repo_id}/{filename}) and saved to {local_path}"
    )
    return local_path
