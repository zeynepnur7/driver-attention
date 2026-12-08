import time
# import json
# import os

import cv2 as cv

from fatigue import FatigueMonitor, MonitorConfig, StateEstimator, ScoringConfig

COLORS = {
    "ALERT": (0, 255, 0),
    "DISTRACTED": (0, 140, 255),
    "DROWSY": (0, 165, 255),
    "CRITICAL": (0, 0, 255),
    "NO_FACE": (150, 150, 150),
    "CALIBRATING": (0, 255, 255),
}


def put(frame, text, y, color=(255, 255, 255)):
    cv.putText(frame, text, (10, y), cv.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)


def main():
    cap = cv.VideoCapture(0)
    if not cap.isOpened():
        raise RuntimeError("Kamera açılamadı")

    estimator = StateEstimator()                    
    # saved_states = set()
    with FatigueMonitor(MonitorConfig(perclos_window_seconds=15)) as monitor:
        while True:
            ret, frame = cap.read()
            if not ret:
                break

            t0 = time.perf_counter()
            res = monitor.process(frame)              # aynalanmamış kare
            res = estimator.update(res)               
            # if res["state"] not in saved_states and res["state"] != "NO_FACE":
            #     saved_states.add(res["state"])
            #     os.makedirs("docs/examples", exist_ok=True)
            #     sample = {k: v for k, v in res.items() if k != "landmarks"}
            #     with open(f"docs/examples/{res['state'].lower()}.json", "w") as f:
            #         json.dump(sample, f, indent=2)
            latency_ms = (time.perf_counter() - t0) * 1000

            view = cv.flip(frame, 1)                  # aynalama sadece ekran için
            h, w = view.shape[:2]

            if res["landmarks"]:
                for pts in res["landmarks"].values():
                    for x, y in pts:
                        cv.circle(view, (int((1 - x) * w), int(y * h)), 2, (0, 255, 0), -1)

            status = res["status"]
            eyes, perclos, head = res["eyes"], res["perclos"], res["head"]

            if status == "no_face":
                put(view, "Yuz bulunamadi", 30, (0, 0, 255))
            elif status == "calibrating":
                put(view, "KALIBRASYON: duz bak, gozler ACIK", 30, (0, 255, 255))
                put(view, f"Ilerleme: %{res['calibration']['progress'] * 100:.0f}", 60,
                    (0, 255, 255))
            else:
                put(view, f"EAR {eyes['ear']:.3f}  Kirpma {eyes['blink_count']}  "
                          f"Microsleep {eyes['microsleep_count']}", 30,
                    (0, 0, 255) if eyes["closed"] else (0, 255, 0))
                if perclos["ready"]:
                    put(view, f"PERCLOS {perclos['value']:.2f}", 60)
                else:
                    put(view, f"PERCLOS dolunuyor ({perclos['covered_seconds']:.0f} sn)", 60,
                        (200, 200, 200))
                put(view, f"Pitch {head['pitch']:.0f}  Yaw {head['yaw']:.0f}  "
                          f"Roll {head['roll']:.0f}", 90)
                if eyes["microsleep"]:
                    put(view, "UYARI: MICROSLEEP", 130, (0, 0, 255))
                if head["head_down"]:
                    put(view, "UYARI: BAS ONE DUSTU", 160, (0, 0, 255))
                if head["look_away"]:
                    put(view, "UYARI: DIKKAT DAGINIK", 190, (0, 140, 255))

            # YENİ: durum ve skorlar
            sc = res["scores"]
            put(view, f"DURUM: {res['state']}", 220, COLORS[res["state"]])
            if sc["fatigue"] is not None:
                put(view, f"Yorgunluk {sc['fatigue']}  Dikkat dagin. {sc['distraction']}", 250)
            parts = res.get("score_parts")
            if parts:
                put(view, f"P{parts['perclos']} M{parts['microsleep']} B{parts['head_down']} "
                          f"bekleme {parts['hold_left']}s", 280, (200, 200, 200))
            put(view, f"{latency_ms:.1f} ms/kare", h - 40, (200, 200, 200))
            put(view, "r: yeniden kalibre et  q: cikis", h - 15, (200, 200, 200))
            cv.imshow("FatigueMonitor", view)

            key = cv.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord("r"):
                monitor.reset()
                estimator.reset()                     # YENİ

    cap.release()
    cv.destroyAllWindows()
    cv.waitKey(1)


if __name__ == "__main__":
    main()