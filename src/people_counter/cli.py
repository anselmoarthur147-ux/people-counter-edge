"""Linha de comando: `people-counter run | export | benchmark`."""

from __future__ import annotations

import argparse
import logging
import shutil
import signal
import statistics
import threading
import time
from pathlib import Path

from people_counter import __version__
from people_counter.config import load_config, mask_credentials


def _cmd_run(args: argparse.Namespace) -> int:
    import uvicorn

    from people_counter.api import create_app
    from people_counter.capture import open_source
    from people_counter.debug import DebugVideoWriter
    from people_counter.detector import OpenVinoDetector
    from people_counter.pipeline import Pipeline
    from people_counter.status import RuntimeStatus
    from people_counter.storage import CountStorage
    from people_counter.sync import PostgresSink, SyncWorker
    from people_counter.tracker import PersonTracker

    log = logging.getLogger("people_counter")
    cfg = load_config(args.config)
    log.info("Câmera %s: %s", cfg.camera.id, mask_credentials(cfg.camera.source))

    storage = CountStorage(cfg.storage.path, cfg.storage.timezone)
    status = RuntimeStatus()
    detector = OpenVinoDetector(
        cfg.model.path, cfg.model.device, cfg.model.conf, cfg.model.iou, cfg.model.person_class_id
    )
    pipeline = Pipeline(
        cfg,
        open_source(cfg.camera),
        detector,
        PersonTracker(cfg.tracker, cfg.tracker.frame_rate),
        storage,
        status,
        DebugVideoWriter(args.debug_video, cfg.tracker.frame_rate) if args.debug_video else None,
    )

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    sink = None
    if cfg.sync.enabled:
        if not cfg.sync.dsn:
            raise SystemExit("sync.enabled=true exige sync.dsn (ou a variável PC_SYNC_DSN)")
        sink = PostgresSink(cfg.sync.dsn)
    worker = SyncWorker(storage, sink, cfg.sync.interval_s, cfg.storage.retention_days)
    worker.start()

    server = None
    if cfg.api.enabled:
        app = create_app(storage, status, cfg.camera.id, cfg.api.api_key)
        server = uvicorn.Server(
            uvicorn.Config(app, host=cfg.api.host, port=cfg.api.port, log_level="warning")
        )
        threading.Thread(target=server.run, name="api", daemon=True).start()
        log.info("API em http://%s:%d/docs", cfg.api.host, cfg.api.port)

    try:
        pipeline.run(stop, max_frames=args.max_frames)
    finally:
        worker.stop()
        if sink is not None:
            try:
                worker.sync_once()
            except Exception as exc:  # noqa: BLE001
                log.warning("Sincronização final falhou: %s", exc)
        if server is not None:
            server.should_exit = True
        storage.close()
    log.info(
        "Encerrado. Quadros: %d | entradas: %d | saídas: %d",
        status.frames_processed,
        pipeline.entries,
        pipeline.exits,
    )
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    try:
        from ultralytics import YOLO
    except ImportError:
        raise SystemExit('Instale o extra de exportação: pip install -e ".[export]"') from None

    options: dict = {"format": "openvino", "imgsz": args.imgsz, "half": args.half}
    if args.int8:
        options |= {"int8": True, "data": args.data}
    exported = Path(YOLO(args.weights).export(**options))
    target = Path(args.output) / exported.name
    if exported.resolve() != target.resolve():
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(exported), str(target))
    print(f"Modelo OpenVINO em: {target}")
    return 0


def _cmd_benchmark(args: argparse.Namespace) -> int:
    import numpy as np

    from people_counter.detector import OpenVinoDetector

    detector = OpenVinoDetector(args.model, args.device)
    width, height = (int(v) for v in args.resolution.lower().split("x"))
    rng = np.random.default_rng(0)
    image = rng.integers(0, 255, (height, width, 3), dtype=np.uint8)
    for _ in range(args.warmup):
        detector.detect(image)
    times = []
    for _ in range(args.frames):
        started = time.perf_counter()
        detector.detect(image)
        times.append((time.perf_counter() - started) * 1000)
    times.sort()
    mean = statistics.fmean(times)
    print(f"modelo      : {args.model}")
    print(f"dispositivo : {args.device} | entrada {width}x{height} | {args.frames} quadros")
    print(
        f"latência    : média {mean:.1f} ms | p50 {times[len(times) // 2]:.1f} ms"
        f" | p95 {times[int(len(times) * 0.95) - 1]:.1f} ms"
    )
    print(f"vazão       : {1000 / mean:.1f} FPS (pré-processamento + inferência + NMS)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="people-counter", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--log-level", default="INFO")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="inicia a contagem")
    run.add_argument("-c", "--config", default="config.yaml")
    run.add_argument("--max-frames", type=int, help="para depois de N quadros (testes)")
    run.add_argument("--debug-video", help="grava vídeo anotado e pixelado (só para calibração)")
    run.set_defaults(func=_cmd_run)

    export = sub.add_parser("export", help="exporta os pesos YOLO para OpenVINO")
    export.add_argument("--weights", default="yolo11n.pt")
    export.add_argument("--imgsz", type=int, default=640)
    export.add_argument("--half", action="store_true", help="pesos em FP16 (modelo menor)")
    export.add_argument("--int8", action="store_true", help="quantiza para INT8 (mais rápido)")
    export.add_argument("--data", default="coco8.yaml", help="dataset de calibração do INT8")
    export.add_argument("-o", "--output", default="models")
    export.set_defaults(func=_cmd_export)

    bench = sub.add_parser("benchmark", help="mede a latência do detector nesta máquina")
    bench.add_argument("-m", "--model", default="models/yolo11n_openvino_model/yolo11n.xml")
    bench.add_argument("--device", default="CPU")
    bench.add_argument("--resolution", default="1280x720")
    bench.add_argument("--frames", type=int, default=200)
    bench.add_argument("--warmup", type=int, default=20)
    bench.set_defaults(func=_cmd_benchmark)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    return args.func(args)
