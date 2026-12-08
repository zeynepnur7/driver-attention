import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from statistics import median

import cv2 as cv
import mediapipe as mp
import numpy as np

from .geometry import ear, rotation_to_euler, wrap180

BaseOptions = mp.tasks.BaseOptions
FaceLandmarker = mp.tasks.vision.FaceLandmarker
FaceLandmarkerOptions = mp.tasks.vision.FaceLandmarkerOptions
RunningMode = mp.tasks.vision.RunningMode

RIGHT_EYE = [33, 160, 158, 133, 153, 144]
LEFT_EYE = [362, 385, 387, 263, 373, 380]

DEFAULT_MODEL = Path(__file__).resolve().parent.parent / "models" / "face_landmarker.task"


@dataclass
class MonitorConfig:
    model_path: str = str(DEFAULT_MODEL)
    # kalibrasyon
    calib_seconds: float = 5.0
    calib_min_samples: int = 30
    ear_threshold_ratio: float = 0.65
    # göz
    min_blink_seconds: float = 0.06
    microsleep_seconds: float = 1.0
    perclos_window_seconds: float = 30.0
    perclos_min_fill_seconds: float = 10.0
    # baş
    head_down_pitch: float = 15.0
    look_away_yaw: float = 25.0
    head_hold_seconds: float = 1.5
    angle_smoothing: float = 0.3


class HoldTimer:
    """Koşul kesintisiz ne kadar süredir doğru?"""

    def __init__(self):
        self.since = None

    def update(self, condition, t):
        if condition:
            if self.since is None:
                self.since = t
            return t - self.since
        self.since = None
        return 0.0

    def reset(self):
        self.since = None


class PerclosWindow:
    """Son N saniyedeki kapalı göz süresinin oranı (zaman ağırlıklı)."""

    def __init__(self, window_seconds):
        self.window = window_seconds
        self.items = deque()  # (zaman, dt, kapalı_mı)

    def add(self, t, dt, closed):
        self.items.append((t, dt, closed))
        while self.items and t - self.items[0][0] > self.window:
            self.items.popleft()

    def covered(self):
        return sum(dt for _, dt, _ in self.items)

    def value(self):
        total = self.covered()
        if total <= 0:
            return 0.0
        return sum(dt for _, dt, c in self.items if c) / total


class FatigueMonitor:
    def __init__(self, config=None):
        self.cfg = config or MonitorConfig()
        options = FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=self.cfg.model_path),
            running_mode=RunningMode.VIDEO,
            num_faces=1,
            output_facial_transformation_matrixes=True,
        )
        self._landmarker = FaceLandmarker.create_from_options(options)
        self._t_start = None
        self._last_ts_ms = -1      # MediaPipe zaman damgası hep artmalı
        self.reset()

    # --- yaşam döngüsü ---
    def close(self):
        self._landmarker.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def reset(self):
        """Kalibrasyondan itibaren her şeyi sıfırlar."""
        self._calibrating = True
        self._calib_start = None
        self._ear_samples = []
        self._angle_samples = []
        self.ear_threshold = None
        self._neutral = (0.0, 0.0, 0.0)
        self._smooth = None
        self._perclos = PerclosWindow(self.cfg.perclos_window_seconds)
        self._closed_since = None
        self._in_microsleep = False
        self._blink_count = 0
        self._microsleep_count = 0
        self._down_timer = HoldTimer()
        self._away_timer = HoldTimer()
        self._last_t = None

    # --- yardımcılar ---
    def _calib_progress(self, t):
        if not self._calibrating:
            return 1.0
        if self._calib_start is None:
            return 0.0
        return min((t - self._calib_start) / self.cfg.calib_seconds, 1.0)

    def _on_face_lost(self):
        # yüz yokken "göz kapalı" ya da "baş eğik" sayma
        self._closed_since = None
        self._in_microsleep = False
        self._down_timer.reset()
        self._away_timer.reset()
        self._smooth = None

    # --- ana fonksiyon ---
    def process(self, frame_bgr, timestamp_s=None):
        """Bir kare işler, JSON'a çevrilebilir bir sözlük döndürür.

        frame_bgr: OpenCV'den gelen AYNALANMAMIŞ kare.
        timestamp_s: saniye cinsinden zaman (video dosyası için videonun zamanı).
        """
        if timestamp_s is None:
            timestamp_s = time.perf_counter()
        if self._t_start is None:
            self._t_start = timestamp_s
        t = timestamp_s - self._t_start

        ts_ms = max(self._last_ts_ms + 1, int(t * 1000))
        self._last_ts_ms = ts_ms
        dt = 0.0 if self._last_t is None else min(max(t - self._last_t, 0.0), 0.2)
        self._last_t = t

        h, w = frame_bgr.shape[:2]
        rgb = cv.cvtColor(frame_bgr, cv.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = self._landmarker.detect_for_video(mp_image, ts_ms)

        out = {
            "t": round(t, 3),
            "status": "no_face",
            "face_detected": False,
            "eyes": {"ear": None, "closed": False, "closed_duration": 0.0},
            "perclos": {"value": 0.0, "ready": False, "covered_seconds": 0.0},
            "head": {"pitch": None, "yaw": None, "roll": None,
                     "head_down": False, "head_down_duration": 0.0,
                     "look_away": False, "look_away_duration": 0.0},
            "landmarks": None,
        }

        mats = result.facial_transformation_matrixes
        if result.face_landmarks and mats:
            lms = result.face_landmarks[0]
            right = [(lms[i].x * w, lms[i].y * h) for i in RIGHT_EYE]
            left = [(lms[i].x * w, lms[i].y * h) for i in LEFT_EYE]
            cur_ear = (ear(right) + ear(left)) / 2.0
            raw = rotation_to_euler(np.array(mats[0])[:3, :3])
            out["face_detected"] = True
            out["eyes"]["ear"] = round(cur_ear, 4)
            out["landmarks"] = {   # 0-1 normalize, çizim için
                "right_eye": [[lms[i].x, lms[i].y] for i in RIGHT_EYE],
                "left_eye": [[lms[i].x, lms[i].y] for i in LEFT_EYE],
            }

            if self._calibrating:
                out["status"] = "calibrating"
                if self._calib_start is None:
                    self._calib_start = t
                self._ear_samples.append(cur_ear)
                self._angle_samples.append(raw)
                if t - self._calib_start >= self.cfg.calib_seconds:
                    if len(self._ear_samples) >= self.cfg.calib_min_samples:
                        self.ear_threshold = (median(self._ear_samples)
                                              * self.cfg.ear_threshold_ratio)
                        self._neutral = tuple(
                            median(a[i] for a in self._angle_samples) for i in range(3))
                        self._calibrating = False
                    else:                      # az örnek, baştan başla
                        self._ear_samples.clear()
                        self._angle_samples.clear()
                        self._calib_start = None
            else:
                out["status"] = "tracking"
                self._update_eyes(out, cur_ear, t, dt)
                self._update_head(out, raw, t)
        else:
            self._on_face_lost()

        out["eyes"]["blink_count"] = self._blink_count
        out["eyes"]["microsleep"] = self._in_microsleep
        out["eyes"]["microsleep_count"] = self._microsleep_count
        out["calibration"] = {
            "active": self._calibrating,
            "progress": round(self._calib_progress(t), 2),
            "ear_threshold": None if self.ear_threshold is None
            else round(self.ear_threshold, 4),
        }
        return out

    def _update_eyes(self, out, cur_ear, t, dt):
        cfg = self.cfg
        closed = cur_ear < self.ear_threshold
        self._perclos.add(t, dt, closed)

        closed_dur = 0.0
        if closed:
            if self._closed_since is None:
                self._closed_since = t
            closed_dur = t - self._closed_since
            if closed_dur >= cfg.microsleep_seconds and not self._in_microsleep:
                self._in_microsleep = True
                self._microsleep_count += 1   # olay başına bir kez
        else:
            if self._closed_since is not None:
                dur = t - self._closed_since
                if cfg.min_blink_seconds <= dur < cfg.microsleep_seconds:
                    self._blink_count += 1
            self._closed_since = None
            self._in_microsleep = False

        covered = self._perclos.covered()
        out["eyes"]["closed"] = closed
        out["eyes"]["closed_duration"] = round(closed_dur, 2)
        out["perclos"] = {
            "value": round(self._perclos.value(), 3),
            "ready": covered >= cfg.perclos_min_fill_seconds,
            "covered_seconds": round(covered, 1),
        }

    def _update_head(self, out, raw, t):
        cfg = self.cfg
        cur = tuple(wrap180(raw[i] - self._neutral[i]) for i in range(3))
        if self._smooth is None:
            self._smooth = cur
        else:
            a = cfg.angle_smoothing
            self._smooth = tuple(a * cur[i] + (1 - a) * self._smooth[i]
                                 for i in range(3))
        pitch, yaw, roll = self._smooth

        down_t = self._down_timer.update(pitch > cfg.head_down_pitch, t)
        away_t = self._away_timer.update(abs(yaw) > cfg.look_away_yaw, t)

        out["head"] = {
            "pitch": round(pitch, 1), "yaw": round(yaw, 1), "roll": round(roll, 1),
            "head_down": down_t >= cfg.head_hold_seconds,
            "head_down_duration": round(down_t, 2),
            "look_away": away_t >= cfg.head_hold_seconds,
            "look_away_duration": round(away_t, 2),
        }