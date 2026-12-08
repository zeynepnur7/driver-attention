# CV ↔ 3D (Unity) JSON Contract

Version: 0.1 (draft) · Date: 2026-12-08 · Parties: CV/backend ↔ Unity

This document defines the shared data format that the CV/backend side sends to Unity. If a change is needed, this file is updated first, then the code.

---

## 1. Connection and message envelope

- Live stream: WebSocket at `ws://<server>:8000/ws/live` (address and port are proposals, to be finalized once the backend is up).
- Initial rate: **10 messages/s**. It can be raised to 15 if smoothness requires it. The CV pipeline computes per frame (about 30 Hz) internally; the server only throttles the broadcast.
- `blink_count` and `microsleep_count` are **cumulative counters**, so throttling or a dropped message does not lose information in these counters.
- Message types: `session_started`, `telemetry`, `session_ended`.
- Every message carries `type`, `schema_version` and `session_id`. `telemetry` messages also carry `seq` (an increasing sequence number, to detect loss and reordering) and `timestamp` (wall-clock time, ISO 8601).

### 1.1 `session_started`

Sent once when a session opens. It includes the thresholds, which Unity may display if it wants.

```json
{
  "type": "session_started",
  "schema_version": "0.1",
  "session_id": "b3f1c2a0-5d7e-4a8b-9c11-2f6e8d4a7c90",
  "timestamp": "2026-12-08T20:40:55.100+03:00",
  "config": {
    "update_hz": 10,
    "calibration_seconds": 5.0,
    "ear_threshold_ratio": 0.65,
    "head_down_pitch_deg": 15.0,
    "look_away_yaw_deg": 25.0,
    "head_hold_seconds": 1.5,
    "microsleep_seconds": 1.0,
    "perclos_window_seconds": 30.0,
    "perclos_min_fill_seconds": 10.0,
    "face_lost_seconds": 2.0
  }
}
```

### 1.2 `telemetry`

```json
{
  "type": "telemetry",
  "schema_version": "0.1",
  "session_id": "b3f1c2a0-5d7e-4a8b-9c11-2f6e8d4a7c90",
  "seq": 1284,
  "timestamp": "2026-12-08T20:41:03.512+03:00",
  "data": {
    "t": 128.4,
    "status": "tracking",
    "face_detected": true,
    "state": "CRITICAL",
    "scores": { "fatigue": 78, "distraction": 0 },
    "alerts": ["microsleep"],
    "eyes": {
      "ear": 0.081,
      "closed": true,
      "closed_duration": 1.4,
      "blink_count": 23,
      "microsleep": true,
      "microsleep_count": 1
    },
    "perclos": { "value": 0.183, "ready": true, "covered_seconds": 30.0 },
    "head": {
      "pitch": 4.2,
      "yaw": -12.5,
      "roll": 1.8,
      "head_down": false,
      "head_down_duration": 0.0,
      "look_away": false,
      "look_away_duration": 0.0
    },
    "calibration": { "active": false, "progress": 1.0, "ear_threshold": 0.2275 }
  }
}
```

### 1.3 `session_ended`

```json
{
  "type": "session_ended",
  "schema_version": "0.1",
  "session_id": "b3f1c2a0-5d7e-4a8b-9c11-2f6e8d4a7c90",
  "timestamp": "2026-12-08T21:10:55.100+03:00",
  "duration_seconds": 1800.0
}
```

---

## 2. `data` fields

| Field | Type | Range / unit | Description |
|---|---|---|---|
| `t` | float | seconds | Time elapsed since the **first processed frame** of the session. It is not reset on recalibration. Use the envelope `timestamp` for wall-clock time. |
| `status` | string | `calibrating`, `tracking`, `no_face` | Raw CV status. |
| `face_detected` | bool | | Whether a face was found in this frame. Equivalent to `status != "no_face"`, provided for convenience. |
| `state` | string | see 3.1 | Final state. **Unity uses it as-is and does not recompute it.** |
| `scores.fatigue` | int or null | 0–100 | Fatigue **risk** (higher = worse). |
| `scores.distraction` | int or null | 0–100 | Distraction risk (higher = worse). |
| `alerts` | list of strings | see 3.2 | Alerts that are **currently active**. |
| `eyes.ear` | float or null | roughly 0.05–0.40 | Eye Aspect Ratio, averaged over both eyes. Typically 0.25–0.35 when open, around 0.10 when closed. Varies per person. |
| `eyes.closed` | bool | | Whether EAR is below the person-specific threshold. |
| `eyes.closed_duration` | float | seconds | How long the eyes have been continuously closed (0.0 when open). |
| `eyes.blink_count` | int | cumulative | Number of blinks (closures between 0.06 s and 1 s). Reset on recalibration. |
| `eyes.microsleep` | bool | | Eyes have been closed for ≥ 1 s continuously, and it is still ongoing. |
| `eyes.microsleep_count` | int | cumulative | Number of microsleep events. Reset on recalibration. |
| `perclos.value` | float | **0.0–1.0** | Fraction of the last 30 s during which the eyes were closed. |
| `perclos.ready` | bool | | Whether the window holds at least 10 s of data. While `false`, `value` must not be used. |
| `perclos.covered_seconds` | float | 0–30 | Amount of data currently in the window. |
| `head.pitch`, `head.yaw`, `head.roll` | float or null | **degrees** | Head angles relative to the calibration pose (see section 4). |
| `head.head_down` | bool | | Head has dropped forward (pitch > 15° for ≥ 1.5 s). |
| `head.head_down_duration` | float | seconds | Continuous time the threshold has been exceeded. |
| `head.look_away` | bool | | Looking away (\|yaw\| > 25° for ≥ 1.5 s). |
| `head.look_away_duration` | float | seconds | Continuous time the threshold has been exceeded. |
| `calibration.active` | bool | | Whether calibration is in progress. |
| `calibration.progress` | float | 0.0–1.0 | Calibration progress (for a progress indicator in Unity). |
| `calibration.ear_threshold` | float or null | | Eye-closure threshold derived from calibration. |

---

## 3. Fixed value sets

### 3.1 `state`

| Value | Meaning | Suggested color |
|---|---|---|
| `CALIBRATING` | Calibration in progress, no scores | No color, progress indicator |
| `ALERT` | Normal | Green |
| `DISTRACTED` | Looking away | Yellow |
| `DROWSY` | Signs of fatigue | Orange |
| `CRITICAL` | Microsleep, head down, or very high fatigue | Red |
| `NO_FACE` | No face visible for ≥ 2 s | Gray |

### 3.2 `alerts` values

| Value | Active when |
|---|---|
| `microsleep` | Eyes have been continuously closed for ≥ 1 s, for as long as it continues |
| `head_down` | Pitch > 15° has lasted ≥ 1.5 s, for as long as it continues |
| `look_away` | \|Yaw\| > 25° has lasted ≥ 1.5 s, for as long as it continues |
| `face_lost` | No face visible for ≥ 2 s |

Notes:
- `alerts` describes a **state**, not an **event**: a value leaves the list when its condition ends. For event history see section 7.
- `DROWSY` can occur without any alert (it is score-based). After a microsleep the state stays at least `DROWSY` for about 30 s.
- The list may grow in the future; unknown values must be ignored.

---

## 4. Head angles

- Unit: **degrees**. Typical range ±45°, raw range −180..180.
- **Reference:** the median of the angles measured during the first 5 seconds of each session (calibration) is taken as the zero point. When the driver looks at the camera normally, all three angles are about 0. During calibration the angles are `null`. Recalibration refreshes the reference.
- The angles are lightly smoothed (exponential average, factor 0.3), so fast movements may lag by about 100 ms.

| Angle | Positive direction | Negative direction | Status |
|---|---|---|---|
| `pitch` | Tilting the head **forward** (looking down) | Lifting the head up | Tested |
| `yaw` | Turning toward the driver's **left** | Turning toward the driver's **right** | Tested |
| `roll` | Tilting the head toward the driver's **right** shoulder | Tilting toward the driver's **left** shoulder | Tested |

Directions are given from the **driver's point of view** (not the camera's). Unity's axis conventions may differ, so the mapping is done on the Unity side. Suggested check: make the model tilt its head forward with pitch +20° and turn right with yaw −20°.

---

## 5. `null` and empty-value rules

| Situation | `state` | `face_detected` | Fields that are `null` | Notes |
|---|---|---|---|---|
| Calibration, face present | `CALIBRATING` | true | `head.pitch/yaw/roll`, `scores.*`, `calibration.ear_threshold` | `eyes.ear` is filled. |
| Calibration, no face | `CALIBRATING` | false | All of the above + `eyes.ear` | `state` stays `CALIBRATING`. |
| Normal tracking | `ALERT` / `DISTRACTED` / `DROWSY` / `CRITICAL` | true | None | |
| Short face loss (< 2 s) | Previous state (held) | false | `eyes.ear`, `head.pitch/yaw/roll` | `scores` keep their previous values, `alerts` is empty. |
| Long face loss (≥ 2 s) | `NO_FACE` | false | `eyes.ear`, `head.pitch/yaw/roll`, `scores.fatigue` | `scores.distraction` = 100, `alerts` = `["face_lost"]`. |

Notes:
- While no face is visible, the `perclos` block comes with default values (`value` 0.0, `ready` false). This is not a real measurement and must not be used.
- Counters (`blink_count`, `microsleep_count`) are always present.
- **Note for Unity:** Unity's `JsonUtility` may read `null` numbers as `0`. Check `face_detected`, `calibration.active` and `state` before using the values, or use a JSON library that supports `null`. (To be verified on the Unity side.)

Example: the `data` field of a message during calibration:

```json
{
  "t": 1.503,
  "status": "calibrating",
  "face_detected": true,
  "state": "CALIBRATING",
  "scores": { "fatigue": null, "distraction": null },
  "alerts": [],
  "eyes": {
    "ear": 0.2005,
    "closed": false,
    "closed_duration": 0.0,
    "blink_count": 0,
    "microsleep": false,
    "microsleep_count": 0
  },
  "perclos": { "value": 0.0, "ready": false, "covered_seconds": 0.0 },
  "head": {
    "pitch": null,
    "yaw": null,
    "roll": null,
    "head_down": false,
    "head_down_duration": 0.0,
    "look_away": false,
    "look_away_duration": 0.0
  },
  "calibration": { "active": true, "progress": 0.3, "ear_threshold": null }
}
```

Example: the `data` field of a message during a long face loss:

```json
{
  "t": 210.2,
  "status": "no_face",
  "face_detected": false,
  "state": "NO_FACE",
  "scores": { "fatigue": null, "distraction": 100 },
  "alerts": ["face_lost"],
  "eyes": {
    "ear": null,
    "closed": false,
    "closed_duration": 0.0,
    "blink_count": 23,
    "microsleep": false,
    "microsleep_count": 1
  },
  "perclos": { "value": 0.0, "ready": false, "covered_seconds": 0.0 },
  "head": {
    "pitch": null,
    "yaw": null,
    "roll": null,
    "head_down": false,
    "head_down_duration": 0.0,
    "look_away": false,
    "look_away_duration": 0.0
  },
  "calibration": { "active": false, "progress": 1.0, "ear_threshold": 0.2275 }
}
```

---

## 6. Visual reactions (Unity side's decision)

Unity does **not** recompute the state; it uses the `state` value directly. Colors follow the table in 3.1. During calibration a separate progress indicator is shown using `calibration.progress`. Head angles can drive the model's head, and `eyes.closed` and `alerts` can drive icons and warnings.

---

## 7. Session recording and history (draft)

### 7.1 REST endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/sessions` | Starts a new session, returns `session_id` and `started_at` |
| POST | `/sessions/{id}/end` | Ends the session |
| GET | `/sessions` | Session list |
| GET | `/sessions/{id}` | Session info and summary (duration, time per state, microsleep count) |
| GET | `/sessions/{id}/telemetry?from=&to=&step=` | Telemetry for a time range (for the timeline curves) |
| GET | `/sessions/{id}/events` | Event list (state changes, alert starts and ends) |

Past sessions are not replayed over the WebSocket like the live stream. Unity fetches telemetry and events over REST and plays the timeline back on its own side. If Unity runs in the browser (WebGL), CORS will be enabled on the backend.

### 7.2 Database draft

Start with SQLite, move to PostgreSQL if needed.

| Table | Fields |
|---|---|
| `sessions` | `id`, `started_at`, `ended_at`, `ear_threshold`, `config_json` |
| `telemetry` | `id`, `session_id`, `t`, `ts`, `state`, `face_detected`, `fatigue`, `distraction`, `ear`, `perclos`, `pitch`, `yaw`, `roll`, `closed`, `blink_count`, `microsleep_count` |
| `events` | `id`, `session_id`, `t`, `ts`, `type`, `name`, `payload_json` |

`events.type` values: `state_change`, `alert_start`, `alert_end`, `calibration_done`.

Telemetry is stored at 10 Hz (about 36,000 rows per hour). Events are detected and written at frame level, so short events are not lost to throttling. The timeline uses `telemetry` for continuous curves and `events` for markers.

---

## 8. Open items

- [x] Verify the sign convention of `roll` (CV side): right tilt = positive, left tilt = negative
- [ ] Add the `face_detected` field to the code (CV side)
- [ ] `session_id` format: UUID proposed
- [ ] Telemetry storage rate: 10 Hz proposed, lowered if needed
- [ ] Assumption: camera and CV run on the same machine, and that machine hosts the server
- [ ] Broadcast rate starts at 10 Hz, 15 Hz to be tested depending on smoothness