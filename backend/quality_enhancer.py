from __future__ import annotations

import base64
import io
import logging
from dataclasses import dataclass
from typing import Any, Dict, Literal, Tuple

import cv2
import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class QualityEnhancementResult:
    preview_image: str
    metrics: Dict[str, float]
    preview_meta: Dict[str, Any]


class QualityEnhancer:
    """Utility class providing lightweight but interpretable quality upgrades."""

    def _decode_image(self, image_bytes: bytes) -> np.ndarray:
        array = np.frombuffer(image_bytes, dtype=np.uint8)
        image = cv2.imdecode(array, cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError("Không thể giải mã ảnh để nâng cấp chất lượng")
        return image

    def _encode_png(self, image: np.ndarray) -> str:
        image = np.clip(image, 0, 255).astype(np.uint8)
        pil_img = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        buffer = io.BytesIO()
        pil_img.save(buffer, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")

    def _laplacian_variance(self, image: np.ndarray) -> float:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        return float(cv2.Laplacian(gray, cv2.CV_64F).var())

    def _estimate_noise(self, image: np.ndarray) -> float:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        return float(np.std(gray))

    def _apply_gray_world(self, image: np.ndarray) -> np.ndarray:
        b, g, r = cv2.split(image.astype(np.float32))
        avg_b, avg_g, avg_r = np.mean(b), np.mean(g), np.mean(r)
        avg_gray = (avg_b + avg_g + avg_r) / 3.0
        scale_b = avg_gray / (avg_b + 1e-6)
        scale_g = avg_gray / (avg_g + 1e-6)
        scale_r = avg_gray / (avg_r + 1e-6)
        balanced = cv2.merge(
            (
                np.clip(b * scale_b, 0, 255),
                np.clip(g * scale_g, 0, 255),
                np.clip(r * scale_r, 0, 255),
            )
        )
        return balanced.astype(np.uint8)

    def _super_resolution(self, image: np.ndarray, intensity: int) -> Tuple[np.ndarray, Dict[str, float]]:
        h, w = image.shape[:2]
        base_long_edge = max(h, w)
        target_long_edge = min(4096, int(base_long_edge * (1.2 + intensity / 150)))
        scale = max(1.0, target_long_edge / max(base_long_edge, 1))
        new_size = (int(w * scale), int(h * scale))
        upscaled = cv2.resize(image, new_size, interpolation=cv2.INTER_CUBIC)

        denoised = cv2.fastNlMeansDenoisingColored(upscaled, None, 6, 6, 7, 21)
        blurred = cv2.GaussianBlur(denoised, (0, 0), 0.9)
        sharpened = cv2.addWeighted(denoised, 1.25, blurred, -0.25, 0)

        lap_before = self._laplacian_variance(image)
        lap_after = self._laplacian_variance(sharpened)
        noise_before = self._estimate_noise(image)
        noise_after = self._estimate_noise(sharpened)

        metrics = {
            "qualityScaleFactor": round(scale, 2),
            "qualitySharpnessGain": round(lap_after / max(lap_before, 1e-3), 2),
            "qualityNoiseDrop": round((noise_before - noise_after) / max(noise_before, 1e-3), 2),
        }
        return sharpened, metrics

    def _restore_old_photo(self, image: np.ndarray, intensity: int) -> Tuple[np.ndarray, Dict[str, float]]:
        # Neutralize color cast
        balanced = self._apply_gray_world(image)

        # Apply CLAHE on luminance channel for contrast recovery
        lab = cv2.cvtColor(balanced, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        clip_limit = 2.0 + 0.02 * intensity
        clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(8, 8))
        l_clahe = clahe.apply(l)
        lab_clahe = cv2.merge((l_clahe, a, b))
        contrast_img = cv2.cvtColor(lab_clahe, cv2.COLOR_LAB2BGR)

        # Gentle scratch suppression via bilateral filter blended with original
        bilateral = cv2.bilateralFilter(contrast_img, d=9, sigmaColor=45, sigmaSpace=45)
        blend = cv2.addWeighted(contrast_img, 0.7, bilateral, 0.3, 0)

        # Subtle color vibrance boost
        hsv = cv2.cvtColor(blend, cv2.COLOR_BGR2HSV)
        h, s, v = cv2.split(hsv)
        s = np.clip(s * (1.05 + intensity / 400), 0, 255).astype(np.uint8)
        v = np.clip(v * (1.03 + intensity / 600), 0, 255).astype(np.uint8)
        restored = cv2.cvtColor(cv2.merge((h, s, v)), cv2.COLOR_HSV2BGR)

        # Metrics
        color_std_before = float(np.std(cv2.cvtColor(image, cv2.COLOR_BGR2LAB)[:, :, 1:3]))
        color_std_after = float(np.std(cv2.cvtColor(restored, cv2.COLOR_BGR2LAB)[:, :, 1:3]))
        lap_before = self._laplacian_variance(image)
        lap_after = self._laplacian_variance(restored)

        metrics = {
            "qualityColorBalanceGain": round(color_std_after / max(color_std_before, 1e-3), 2),
            "qualitySharpnessGain": round(lap_after / max(lap_before, 1e-3), 2),
        }
        return restored, metrics

    def enhance(
        self,
        image_bytes: bytes,
        mode: Literal["superres", "restore"],
        intensity: int = 75,
    ) -> QualityEnhancementResult:
        bgr = self._decode_image(image_bytes)

        if mode == "superres":
            processed, metrics = self._super_resolution(bgr, intensity)
            preview_meta = {
                "variant": "quality_superres",
                "badge": "Siêu phân giải",
                "description": "Nâng độ phân giải + giữ chi tiết, giảm nhiễu thông minh.",
                "accentColor": "#10b981",
            }
        else:
            processed, metrics = self._restore_old_photo(bgr, intensity)
            preview_meta = {
                "variant": "quality_restore",
                "badge": "Phục hồi ảnh cũ",
                "description": "Cân bằng màu, xoá ám màu và làm rõ ảnh cũ.",
                "accentColor": "#f97316",
            }

        metrics["qualityMode"] = mode
        preview_image = self._encode_png(processed)
        return QualityEnhancementResult(
            preview_image=preview_image,
            metrics=metrics,
            preview_meta=preview_meta,
        )


quality_enhancer = QualityEnhancer()

__all__ = ["quality_enhancer", "QualityEnhancer", "QualityEnhancementResult"]

