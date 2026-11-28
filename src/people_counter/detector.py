from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np


@dataclass(frozen=True)
class Detections:
    boxes: np.ndarray
    scores: np.ndarray

    def __len__(self) -> int:
        return len(self.scores)

    @staticmethod
    def empty() -> Detections:
        return Detections(np.zeros((0, 4), np.float32), np.zeros((0,), np.float32))


class Detector(Protocol):
    def detect(self, image: np.ndarray) -> Detections: ...


def letterbox(
    image: np.ndarray, size: tuple[int, int]
) -> tuple[np.ndarray, float, tuple[int, int]]:
    target_h, target_w = size
    h, w = image.shape[:2]
    scale = min(target_w / w, target_h / h)
    new_w, new_h = round(w * scale), round(h * scale)
    resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    pad_x, pad_y = (target_w - new_w) // 2, (target_h - new_h) // 2
    canvas = np.full((target_h, target_w, 3), 114, dtype=np.uint8)
    canvas[pad_y : pad_y + new_h, pad_x : pad_x + new_w] = resized
    return canvas, scale, (pad_x, pad_y)


def postprocess(
    output: np.ndarray,
    scale: float,
    pad: tuple[int, int],
    image_shape: tuple[int, int],
    conf: float,
    iou: float,
    class_id: int = 0,
) -> Detections:
    preds = output[0].T
    scores = preds[:, 4 + class_id]
    keep = scores >= conf
    preds, scores = preds[keep], scores[keep]
    if len(scores) == 0:
        return Detections.empty()

    cx, cy, w, h = preds[:, 0], preds[:, 1], preds[:, 2], preds[:, 3]
    boxes = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)
    boxes[:, [0, 2]] = (boxes[:, [0, 2]] - pad[0]) / scale
    boxes[:, [1, 3]] = (boxes[:, [1, 3]] - pad[1]) / scale
    img_h, img_w = image_shape
    boxes[:, [0, 2]] = boxes[:, [0, 2]].clip(0, img_w)
    boxes[:, [1, 3]] = boxes[:, [1, 3]].clip(0, img_h)

    xywh = np.stack(
        [boxes[:, 0], boxes[:, 1], boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1]], axis=1
    )
    selected = cv2.dnn.NMSBoxes(xywh.tolist(), scores.tolist(), conf, iou)
    selected = np.asarray(selected, dtype=int).reshape(-1)
    return Detections(boxes[selected].astype(np.float32), scores[selected].astype(np.float32))


class OpenVinoDetector:
    def __init__(
        self,
        model_path: str | Path,
        device: str = "CPU",
        conf: float = 0.10,
        iou: float = 0.50,
        class_id: int = 0,
    ) -> None:
        import openvino as ov

        model_path = Path(model_path)
        if not model_path.exists():
            raise FileNotFoundError(
                f"Modelo não encontrado em {model_path}. Rode `people-counter export` primeiro."
            )
        core = ov.Core()
        model = core.read_model(model_path)
        self._compiled = core.compile_model(model, device, {"PERFORMANCE_HINT": "LATENCY"})
        self._request = self._compiled.create_infer_request()
        _, _, in_h, in_w = self._compiled.input(0).shape
        self._size = (int(in_h), int(in_w))
        self._conf, self._iou, self._class_id = conf, iou, class_id
        self.device = device

    def detect(self, image: np.ndarray) -> Detections:
        canvas, scale, pad = letterbox(image, self._size)
        blob = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).transpose(2, 0, 1)[None]
        blob = np.ascontiguousarray(blob, dtype=np.float32) / 255.0
        output = self._request.infer({0: blob})[self._compiled.output(0)]
        return postprocess(
            output, scale, pad, image.shape[:2], self._conf, self._iou, self._class_id
        )
