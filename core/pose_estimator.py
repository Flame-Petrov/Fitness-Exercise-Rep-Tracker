import os
from typing import Optional, Tuple

import cv2
import numpy as np
from ultralytics import YOLO


class PoseEstimator:
    """
    Runs YOLO pose inference on the fastest backend available.

    On machines with an Intel GPU (e.g. Iris Xe) the model is exported once to
    OpenVINO and run on the GPU, which is several times faster than PyTorch on
    the CPU. Anything else falls back to the regular PyTorch CPU model.
    """

    def __init__(self, model_path="yolo11n-pose.pt", imgsz=640):
        self.imgsz = imgsz
        self.model, self.device, backend = self._load(model_path)
        print(f"[INFO] Pose model running with {backend} on {self.device}.")

    def _load(self, model_path):
        openvino_dir = os.path.splitext(model_path)[0] + "_openvino_model"

        try:
            import openvino as ov

            if any(device.startswith("GPU") for device in ov.Core().available_devices):
                if not os.path.isdir(openvino_dir):
                    print("[INFO] Exporting pose model to OpenVINO (one-time step)...")
                    YOLO(model_path).export(format="openvino", imgsz=self.imgsz)

                model = YOLO(openvino_dir, task="pose")
                # The first GPU call compiles the network; do it now instead of on the first frame.
                model(np.zeros((self.imgsz, self.imgsz, 3), dtype=np.uint8),
                      device="intel:gpu", imgsz=self.imgsz, verbose=False)
                return model, "intel:gpu", "OpenVINO"
        except Exception as e:
            print(f"[WARN] OpenVINO GPU acceleration unavailable ({e}). Using PyTorch CPU.")

        return YOLO(model_path), "cpu", "PyTorch"

    def infer(self, frame):
        results = self.model(frame, device=self.device, imgsz=self.imgsz, verbose=False)
        return results[0]


def extract_primary_person_keypoints(result):
    if result.keypoints is None:
        return None, None

    xy = result.keypoints.xy
    conf = result.keypoints.conf

    if xy is None or len(xy) == 0:
        return None, None

    selected_idx = 0
    boxes = getattr(result, "boxes", None)

    if boxes is not None and getattr(boxes, "conf", None) is not None and len(boxes.conf) == len(xy):
        box_conf = boxes.conf.detach().cpu().numpy()
        selected_idx = int(np.argmax(box_conf))
    elif conf is not None and len(conf) == len(xy):
        mean_conf = conf.detach().cpu().numpy().mean(axis=1)
        selected_idx = int(np.argmax(mean_conf))

    kpts_xy = xy[selected_idx].cpu().numpy()
    if conf is not None:
        kpts_conf = conf[selected_idx].cpu().numpy()
    else:
        kpts_conf = np.ones((kpts_xy.shape[0],), dtype=np.float32)

    return kpts_xy, kpts_conf


def infer_keypoints_fast(estimator, frame, infer_max_width=960) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
    h, w = frame.shape[:2]
    if w <= 0 or h <= 0:
        return None, None

    if w > infer_max_width:
        scale = infer_max_width / float(w)
        infer_w = int(w * scale)
        infer_h = int(h * scale)
        frame_small = cv2.resize(frame, (infer_w, infer_h), interpolation=cv2.INTER_LINEAR)
    else:
        scale = 1.0
        frame_small = frame

    result = estimator.infer(frame_small)
    kpts_xy, kpts_conf = extract_primary_person_keypoints(result)

    if kpts_xy is None:
        return None, None

    if scale != 1.0:
        kpts_xy = kpts_xy / scale

    return kpts_xy, kpts_conf
