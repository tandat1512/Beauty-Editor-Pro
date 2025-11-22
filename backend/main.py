from __future__ import annotations

import json
import logging
from typing import Any, Optional

import cv2
import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from .ai_pro_service import ai_pro_engine
from .background_removal import background_remover
from .beauty_pipeline import BeautyPipeline
from .config import get_settings
from .color_transfer import color_clone_engine
from .quality_enhancer import quality_enhancer
from .models import AIProResponse, BeautyConfig, BeautyResponse, FaceAnalysisResponse

logger = logging.getLogger(__name__)

app = FastAPI(title="Beauty Editor Backend", version="1.0.0")
settings = get_settings()
pipeline = BeautyPipeline()

CUTOUT_MODULE_TARGET = {
    "ai_cutout_remove": "auto",
    "ai_cutout_people": "auto",
    "ai_cutout_objects": "auto",
}

QUALITY_MODULE_TARGET = {
    "ai_quality_superres": "superres",
    "ai_quality_restore": "restore",
}

COLOR_MATCH_MODULES = {"ai_color_clone"}

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok"}


def _load_image(upload: UploadFile) -> np.ndarray:
    data = upload.file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty image payload")
    array = np.frombuffer(data, np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(status_code=400, detail="Unsupported image format")
    return image


@app.post("/api/beauty/analyze", response_model=FaceAnalysisResponse)
async def analyze_face(image: UploadFile = File(...)) -> FaceAnalysisResponse:
    img = _load_image(image)
    meta = pipeline.analyze(img)
    if not meta:
        raise HTTPException(status_code=422, detail="Không phát hiện khuôn mặt hợp lệ")
    return FaceAnalysisResponse(faceMeta=meta)


@app.post("/api/beauty/apply", response_model=BeautyResponse)
async def apply_beauty(
    image: UploadFile = File(...),
    beautyConfig: str = Form(...),
) -> BeautyResponse:
    try:
        config = BeautyConfig.model_validate_json(beautyConfig)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid beautyConfig JSON: {exc}") from exc

    img = _load_image(image)
    processed, meta = pipeline.apply(img, config)
    data_url = pipeline.encode_image(processed)
    return BeautyResponse(image=data_url, faceMeta=meta)


@app.post("/api/ai-pro/run", response_model=AIProResponse)
async def run_ai_pro_module(
    moduleId: str = Form(...),
    intensity: int = Form(75),
    options: Optional[str] = Form(None),
    image: Optional[UploadFile] = File(None),
    reference: Optional[UploadFile] = File(None),
) -> AIProResponse:
    if intensity < 0 or intensity > 100:
        raise HTTPException(status_code=400, detail="Intensity must be between 0-100")

    extra_context: dict[str, Any] | None = None
    if options:
        try:
            extra_context = json.loads(options)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid options JSON: {exc}") from exc

    image_info: dict[str, Any] | None = None
    image_bytes: bytes | None = None
    if image is not None:
        try:
            image_bytes = image.file.read()
            image_info = {"filename": image.filename, "bytes": len(image_bytes)}
            logger.info("Read image for module %s: %d bytes", moduleId, len(image_bytes))
        except Exception as exc:  # pragma: no cover - safety guard
            logger.error("Failed to read uploaded image for AI PRO module %s: %s", moduleId, exc, exc_info=True)
            raise HTTPException(
                status_code=400,
                detail=f"Không thể đọc ảnh gốc: {str(exc)}",
            ) from exc

    reference_bytes: bytes | None = None
    if reference is not None:
        try:
            reference_bytes = reference.file.read()
            logger.info("Read reference image for module %s: %d bytes", moduleId, len(reference_bytes))
        except Exception as exc:  # pragma: no cover - safety guard
            logger.error("Failed to read reference image for AI PRO module %s: %s", moduleId, exc, exc_info=True)
            raise HTTPException(
                status_code=400,
                detail=f"Không thể đọc ảnh tham chiếu: {str(exc)}",
            ) from exc

    if image_bytes is not None:
        extra_context = extra_context or {}
        extra_context["hasImagePayload"] = bool(image_bytes)

    cutout_result = None
    cutout_target = CUTOUT_MODULE_TARGET.get(moduleId)
    if cutout_target and image_bytes:
        try:
            cutout_result = background_remover.remove_background(image_bytes, cutout_target)
            extra_context = extra_context or {}
            extra_context.setdefault("cutout", {})
            extra_context["cutout"]["alphaCoverage"] = cutout_result.metrics.get("cutoutAlphaCoverage")
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Background removal failed for module %s: %s", moduleId, exc)

    quality_result = None
    quality_target = QUALITY_MODULE_TARGET.get(moduleId)
    if quality_target and image_bytes:
        try:
            quality_result = quality_enhancer.enhance(image_bytes, quality_target, intensity)
            extra_context = extra_context or {}
            extra_context.setdefault("quality", {})
            extra_context["quality"].update(
                {
                    "mode": quality_target,
                    "scaleFactor": quality_result.metrics.get("qualityScaleFactor"),
                }
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Quality enhancement failed for module %s: %s", moduleId, exc)

    color_clone_result = None
    if moduleId in COLOR_MATCH_MODULES:
        if not image_bytes or not reference_bytes:
            logger.error("Color clone missing images: image_bytes=%s, reference_bytes=%s", 
                        bool(image_bytes), bool(reference_bytes))
            raise HTTPException(
                status_code=400,
                detail="AI sao chép màu cần cả ảnh gốc (Ảnh B) và ảnh tham chiếu (Ảnh A).",
            )
        try:
            logger.info("Starting color clone for module %s with intensity %d", moduleId, intensity)
            color_clone_result = color_clone_engine.clone(image_bytes, reference_bytes, intensity)
            logger.info("Color clone successful for module %s", moduleId)
            extra_context = extra_context or {}
            extra_context.setdefault("colorClone", {})
            extra_context["colorClone"]["palette"] = color_clone_result.palette
            extra_context["colorClone"]["hasReference"] = True
        except ValueError as exc:
            # ValueError từ color_transfer (decode error, etc.)
            logger.error("Color clone failed for module %s: %s", moduleId, exc, exc_info=True)
            raise HTTPException(
                status_code=400,
                detail=f"Sao chép màu thất bại: {str(exc)}",
            ) from exc
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Color clone failed for module %s", moduleId)
            raise HTTPException(
                status_code=500,
                detail=f"Sao chép màu gặp lỗi: {str(exc)}",
            ) from exc

    try:
        result = ai_pro_engine.run_module(
            module_id=moduleId,
            intensity=intensity,
            extra_context=extra_context,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("AI PRO module %s failed", moduleId)
        raise HTTPException(status_code=500, detail="AI PRO engine failed") from exc

    if image_info:
        result.setdefault("metrics", {})
        result["metrics"]["inputImageBytes"] = image_info["bytes"]

    if cutout_result:
        result.setdefault("metrics", {})
        result["metrics"].update(cutout_result.metrics)
        result["previewImage"] = cutout_result.preview_image
        result["maskImage"] = cutout_result.mask_image
        result["previewMeta"] = cutout_result.preview_meta

    if quality_result:
        result.setdefault("metrics", {})
        result["metrics"].update(quality_result.metrics)
        result["previewImage"] = quality_result.preview_image
        result["previewMeta"] = quality_result.preview_meta

    if color_clone_result:
        result.setdefault("metrics", {})
        result["metrics"].update(color_clone_result.metrics)
        result["previewImage"] = color_clone_result.preview_image
        result["previewMeta"] = color_clone_result.preview_meta
        existing_adjustments = result.get("adjustments") or {}
        for key, value in color_clone_result.adjustments.items():
            if key in existing_adjustments and isinstance(existing_adjustments[key], dict):
                existing_adjustments[key].update(value)  # type: ignore[index]
            else:
                existing_adjustments[key] = value  # type: ignore[index]
        result["adjustments"] = existing_adjustments

    return AIProResponse(**result)


