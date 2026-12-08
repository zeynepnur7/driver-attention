"""Telemetry sources.

A source runs in its own thread and keeps the most recent result of the CV
pipeline. The web server only ever *reads* the latest result, so a slow client
or a slow network can never slow the CV loop down.

- CameraSource:    real webcam -> FatigueMonitor -> StateEstimator
- SimulatedSource: no camera needed; plays a scripted scenario through the
                   real StateEstimator (useful for the Unity side, demos, tests)
"""
import math
import threading
import time


class BaseSource:
    def __init__(self):
        self._lock = threading.Lock()
        self._latest = None
        self._last_update = None
        self._stop = threading.Event()
        self._restart = threading.Event()
        self._thread = None
        self.error = None

    # --- lifecycle ---
    def start(self):
        self._thread = threading.Thread(
            target=self._guarded_run, daemon=True, name=type(self).__name__)
        self._thread.start()

    def _guarded_run(self):
        try:
            self._run()
        except Exception as e:  # keep the server alive, report via /health
            self.error = f"{type(e).__name__}: {e}"

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)

    def restart_calibration(self):
        self._restart.set()

    # --- data access ---
    def _publish(self, res):
        with self._lock:
            self._latest = res
            self._last_update = time.monotonic()

    def get_latest(self):
        with self._lock:
            return self._latest

    def latest_age(self):
        """Seconds since the last result (None if there never was one)."""
        with self._lock:
            if self._last_update is None:
                return None
            return time.monotonic() - self._last_update

    def _run(self):
        raise NotImplementedError


class CameraSource(BaseSource):
    kind = "camera"

    def __init__(self, camera_index=0):
        super().__init__()
        self.camera_index = camera_index

    def _run(self):
        # imported here so simulator mode works without a camera or mediapipe
        import cv2 as cv
        from fatigue import FatigueMonitor, StateEstimator

        cap = cv.VideoCapture(self.camera_index)
        if not cap.isOpened():
            raise RuntimeError(f"camera {self.camera_index} could not be opened")

        estimator = StateEstimator()
        try:
            with FatigueMonitor() as monitor:
                while not self._stop.is_set():
                    if self._restart.is_set():
                        self._restart.clear()
                        monitor.reset()
                        estimator.reset()

                    ret, frame = cap.read()
                    if not ret:
                        time.sleep(0.01)
                        continue

                    res = estimator.update(monitor.process(frame))
                    res.pop("landmarks", None)   # not part of the contract
                    self._publish(res)
        finally:
            cap.release()


class SimulatedSource(BaseSource):
    """Scripted scenario, repeats forever after a 5 s calibration.

    Cycle (seconds, after calibration):
       0-8 normal | 8-14 looking away (DISTRACTED) | 14-22 normal
      22-32 fatigue builds (DROWSY) | 32-36 eyes closed (microsleep, CRITICAL)
      36-42 recovery | 42-48 head down (CRITICAL) | 48-54 face lost (NO_FACE)
      54-70 normal (stays DROWSY for the 30 s hold that follows a microsleep)
    """
    kind = "sim"
    CAL = 5.0
    CYCLE = 70.0

    def __init__(self, speed=1.0, fps=30):
        super().__init__()
        self.speed = speed      # >1 plays the scenario faster (for testing)
        self.fps = fps

    def _run(self):
        from fatigue import StateEstimator

        estimator = StateEstimator()
        t0 = time.perf_counter()
        period = 1.0 / self.fps
        next_tick = t0
        while not self._stop.is_set():
            if self._restart.is_set():
                self._restart.clear()
                estimator.reset()
                t0 = time.perf_counter()
            t = (time.perf_counter() - t0) * self.speed
            self._publish(estimator.update(self._frame(t)))
            next_tick += period
            self._stop.wait(max(0.0, next_tick - time.perf_counter()))

    def _frame(self, t):
        calibrating = t < self.CAL
        c = (t - self.CAL) % self.CYCLE
        n = int((t - self.CAL) // self.CYCLE) if not calibrating else 0
        wobble = math.sin(t * 3.0)

        face = calibrating or not (48 <= c < 54)

        # eyes
        closed_dur = (c - 32) if (not calibrating and 32 <= c < 36) else 0.0
        closed = closed_dur > 0
        if closed:
            ear = 0.09
        elif not calibrating and 22 <= c < 32:
            ear = 0.25 + 0.01 * wobble          # heavy eyelids
        else:
            ear = 0.33 + 0.01 * wobble

        if calibrating:
            perclos = 0.0
        elif 22 <= c < 32:
            perclos = 0.04 + (c - 22) / 10 * 0.26
        elif 32 <= c < 36:
            perclos = 0.32
        elif 36 <= c < 42:
            perclos = 0.32 - (c - 36) / 6 * 0.28
        else:
            perclos = 0.04
        covered = 0.0 if calibrating else min(30.0, t - self.CAL)

        # head
        la = (c - 8) if (not calibrating and 8 <= c < 14) else 0.0
        hd = (c - 42) if (not calibrating and 42 <= c < 48) else 0.0
        pitch = 25.0 if hd > 0 else 3.0 + 2.0 * wobble
        yaw = -35.0 if la > 0 else 2.0 * wobble
        roll = 1.5 * wobble

        res = {
            "t": round(t, 3),
            "status": "calibrating" if calibrating else ("tracking" if face else "no_face"),
            "face_detected": face,
            "eyes": {
                "ear": round(ear, 4) if face else None,
                "closed": closed if face else False,
                "closed_duration": round(closed_dur, 2) if face else 0.0,
                "blink_count": int(t // 4),
                "microsleep": closed_dur >= 1.0 if face else False,
                "microsleep_count": 0 if calibrating else n + (1 if c >= 33 else 0),
            },
            "perclos": {
                "value": round(perclos, 3),
                "ready": covered >= 10.0,
                "covered_seconds": round(covered, 1),
            },
            "head": {
                "pitch": None, "yaw": None, "roll": None,
                "head_down": False, "head_down_duration": 0.0,
                "look_away": False, "look_away_duration": 0.0,
            },
            "calibration": {
                "active": calibrating,
                "progress": round(min(t / self.CAL, 1.0), 2),
                "ear_threshold": None if calibrating else 0.2275,
            },
        }
        if face and not calibrating:
            res["head"] = {
                "pitch": round(pitch, 1), "yaw": round(yaw, 1), "roll": round(roll, 1),
                "head_down": hd >= 1.5, "head_down_duration": round(hd, 2),
                "look_away": la >= 1.5, "look_away_duration": round(la, 2),
            }
        return res
