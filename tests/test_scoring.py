from fatigue.scoring import StateEstimator


def make_res(t, status="tracking", calib=False, microsleep=False, perclos=0.0,
             ready=True, head_down=False, hd_dur=0.0, look_away=False, la_dur=0.0):
    return {
        "t": t, "status": status,
        "calibration": {"active": calib},
        "eyes": {"microsleep": microsleep},
        "perclos": {"value": perclos, "ready": ready},
        "head": {"head_down": head_down, "head_down_duration": hd_dur,
                 "look_away": look_away, "look_away_duration": la_dur},
    }


def test_calibrating():
    est = StateEstimator()
    assert est.update(make_res(0, calib=True))["state"] == "CALIBRATING"


def test_normal_is_alert():
    est = StateEstimator()
    out = est.update(make_res(0, perclos=0.03))
    assert out["state"] == "ALERT"
    assert out["scores"]["fatigue"] == 0


def test_microsleep_is_critical_then_drowsy_for_a_while():
    est = StateEstimator()
    assert est.update(make_res(10, microsleep=True))["state"] == "CRITICAL"
    assert est.update(make_res(12))["state"] == "DROWSY"      # hemen sönmez
    assert est.update(make_res(45))["state"] == "ALERT"       # 30 sn sonra normal


def test_head_down_is_critical():
    est = StateEstimator()
    out = est.update(make_res(0, head_down=True, hd_dur=2.0))
    assert out["state"] == "CRITICAL"
    assert "head_down" in out["alerts"]


def test_hysteresis_no_flicker():
    est = StateEstimator()
    # perclos 0.20 -> fatigue = 0.6*0.6*100 = 36: eşiğin altı, normal
    assert est.update(make_res(0, perclos=0.20))["state"] == "ALERT"
    # perclos 0.24 -> 0.6*0.76*100 = 45.6: DROWSY'ye girer
    assert est.update(make_res(1, perclos=0.24))["state"] == "DROWSY"
    # perclos 0.20 -> 36: çıkış eşiği 30'un üstünde, DROWSY kalır
    assert est.update(make_res(2, perclos=0.20))["state"] == "DROWSY"
    # perclos 0.15 -> 24: çıkış eşiğinin altı, normale döner
    assert est.update(make_res(3, perclos=0.15))["state"] == "ALERT"


def test_look_away_is_distracted():
    est = StateEstimator()
    out = est.update(make_res(0, look_away=True, la_dur=2.0))
    assert out["state"] == "DISTRACTED"


def test_short_face_loss_holds_state_long_loss_is_no_face():
    est = StateEstimator()
    est.update(make_res(0, perclos=0.03))
    assert est.update(make_res(1, status="no_face"))["state"] == "ALERT"
    assert est.update(make_res(4, status="no_face"))["state"] == "NO_FACE"