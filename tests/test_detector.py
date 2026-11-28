from pathlib import Path

import numpy as np
import pytest

from people_counter.detector import OpenVinoDetector, letterbox, postprocess


def raw_output(candidates: list[tuple[float, float, float, float, float, int]], classes: int = 80):
    out = np.zeros((1, 4 + classes, len(candidates)), np.float32)
    for i, (cx, cy, w, h, score, cls) in enumerate(candidates):
        out[0, :4, i] = (cx, cy, w, h)
        out[0, 4 + cls, i] = score
    return out


def test_letterbox_keeps_aspect_ratio():
    image = np.zeros((360, 640, 3), np.uint8)
    canvas, scale, pad = letterbox(image, (640, 640))
    assert canvas.shape == (640, 640, 3)
    assert scale == 1.0
    assert pad == (0, 140)
    assert (canvas[0, 0] == 114).all()


def test_postprocess_maps_boxes_back_to_original_image():
    out = raw_output([(320, 320, 100, 200, 0.9, 0)])
    dets = postprocess(out, 0.5, (0, 140), (720, 1280), conf=0.25, iou=0.5)
    assert len(dets) == 1
    np.testing.assert_allclose(dets.boxes[0], [540, 160, 740, 560], atol=1e-3)
    assert dets.scores[0] == pytest.approx(0.9)


def test_postprocess_filters_low_confidence_and_other_classes():
    out = raw_output([(100, 100, 50, 80, 0.05, 0), (300, 300, 50, 80, 0.95, 2)])
    assert len(postprocess(out, 1.0, (0, 0), (640, 640), conf=0.25, iou=0.5)) == 0


def test_postprocess_nms_merges_duplicates():
    out = raw_output(
        [(200, 200, 100, 200, 0.9, 0), (204, 202, 100, 200, 0.7, 0), (500, 200, 100, 200, 0.8, 0)]
    )
    dets = postprocess(out, 1.0, (0, 0), (640, 640), conf=0.25, iou=0.5)
    assert sorted(dets.scores.round(2).tolist()) == pytest.approx([0.8, 0.9])


def test_postprocess_clips_to_image():
    out = raw_output([(10, 10, 100, 100, 0.9, 0)])
    dets = postprocess(out, 1.0, (0, 0), (640, 640), conf=0.25, iou=0.5)
    assert dets.boxes.min() >= 0


def test_missing_model_gives_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="people-counter export"):
        OpenVinoDetector(tmp_path / "nao-existe.xml")


MODEL = Path(__file__).parent.parent / "models/yolo11n_openvino_model/yolo11n.xml"


@pytest.mark.model
@pytest.mark.skipif(not MODEL.exists(), reason="modelo não exportado")
def test_real_model_runs_and_finds_nothing_in_empty_frame():
    detector = OpenVinoDetector(MODEL, conf=0.25)
    dets = detector.detect(np.full((720, 1280, 3), 128, np.uint8))
    assert dets.boxes.shape == (len(dets), 4)
    assert len(dets) == 0
