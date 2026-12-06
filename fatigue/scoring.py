import math
from dataclasses import dataclass


def clip01(x):
    return max(0.0, min(1.0, x))


@dataclass
class ScoringConfig:
    # yorgunluk skoru bileşenleri
    perclos_low: float = 0.05
    perclos_high: float = 0.30
    w_perclos: float = 0.60
    w_microsleep: float = 0.25
    w_head_down: float = 0.15
    microsleep_decay_s: float = 20.0      # microsleep etkisinin sönme süresi
    microsleep_min_drowsy_s: float = 30.0 # microsleep sonrası en az DROWSY
    head_down_full_s: float = 3.0         # baş eğikliği bileşeni bu sürede 1 olur
    # durum eşikleri (histerezisli)
    drowsy_enter: float = 40.0
    drowsy_exit: float = 30.0
    critical_enter: float = 70.0
    critical_exit: float = 60.0
    # dikkat dağınıklığı
    look_away_full_s: float = 3.0
    face_lost_seconds: float = 2.0        # bundan uzun yüz kaybı = NO_FACE


class StateEstimator:
    """FatigueMonitor.process() çıktısına skor, durum ve uyarı listesi ekler."""

    def __init__(self, config=None):
        self.cfg = config or ScoringConfig()
        self.reset()

    def reset(self):
        self.level = 0                    # 0 normal, 1 DROWSY, 2 CRITICAL
        self._last_microsleep_t = None
        self._face_lost_since = None
        self._last_state = "ALERT"
        self._last_scores = {"fatigue": 0, "distraction": 0}

    def update(self, res):
        c = self.cfg
        t = res["t"]

        # kalibrasyon sürüyorsa skor üretme
        if res["calibration"]["active"]:
            res["scores"] = {"fatigue": None, "distraction": None}
            res["state"] = "CALIBRATING"
            res["alerts"] = []
            return res

        # yüz kaybı
        if res["status"] == "no_face":
            if self._face_lost_since is None:
                self._face_lost_since = t
            lost = t - self._face_lost_since
            if lost >= c.face_lost_seconds:
                res["scores"] = {"fatigue": None, "distraction": 100}
                res["state"] = "NO_FACE"
                res["alerts"] = ["face_lost"]
            else:                          # kısa kayıp: önceki durumu koru
                res["scores"] = dict(self._last_scores)
                res["state"] = self._last_state
                res["alerts"] = []
            return res
        self._face_lost_since = None

        eyes, perclos, head = res["eyes"], res["perclos"], res["head"]

        # yorgunluk bileşenleri (hepsi 0-1)
        if perclos["ready"]:
            p_c = clip01((perclos["value"] - c.perclos_low)
                         / (c.perclos_high - c.perclos_low))
        else:
            p_c = 0.0

        if eyes["microsleep"]:
            self._last_microsleep_t = t
        if self._last_microsleep_t is None:
            m_c = 0.0
        else:
            m_c = math.exp(-(t - self._last_microsleep_t) / c.microsleep_decay_s)

        h_c = clip01(head["head_down_duration"] / c.head_down_full_s)

        fatigue = 100 * (c.w_perclos * p_c + c.w_microsleep * m_c
                         + c.w_head_down * h_c)

        # dikkat dağınıklığı
        distraction = 100 * clip01(head["look_away_duration"] / c.look_away_full_s)

        # seviye: kural önceliği + histerezis
        override = eyes["microsleep"] or head["head_down"]
        recent_micro = (self._last_microsleep_t is not None and
                        t - self._last_microsleep_t < c.microsleep_min_drowsy_s)

        if override or fatigue >= c.critical_enter:
            self.level = 2
        elif self.level == 2 and fatigue >= c.critical_exit:
            self.level = 2
        elif fatigue >= c.drowsy_enter:
            self.level = 1
        elif self.level >= 1 and fatigue >= c.drowsy_exit:
            self.level = 1
        else:
            self.level = 0
        if recent_micro:
            self.level = max(self.level, 1)

        if self.level == 2:
            state = "CRITICAL"
        elif self.level == 1:
            state = "DROWSY"
        elif head["look_away"]:
            state = "DISTRACTED"
        else:
            state = "ALERT"

        alerts = []
        if eyes["microsleep"]:
            alerts.append("microsleep")
        if head["head_down"]:
            alerts.append("head_down")
        if head["look_away"]:
            alerts.append("look_away")

        hold_left = 0.0
        if self._last_microsleep_t is not None:
            hold_left = max(0.0, c.microsleep_min_drowsy_s - (t - self._last_microsleep_t))
        res["score_parts"] = {
            "perclos": round(100 * c.w_perclos * p_c),
            "microsleep": round(100 * c.w_microsleep * m_c),
            "head_down": round(100 * c.w_head_down * h_c),
            "hold_left": round(hold_left, 1),
        }
        res["scores"] = {"fatigue": round(fatigue), "distraction": round(distraction)}
        res["state"] = state
        res["alerts"] = alerts
        self._last_state = state
        self._last_scores = dict(res["scores"])
        return res