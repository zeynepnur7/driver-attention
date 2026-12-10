
using System;
using UnityEngine;
using TMPro;
using Newtonsoft.Json.Linq;

public class TelemetrySimulator : MonoBehaviour
{
    public HeadRotationController headController;
    public AlertIndicatorController alertController;
    public TMP_Text telemetryText;

    [Header("Simulation Settings")]
    public float updateInterval = 2f;
    public bool useSimulation = false;

    private float timer;
    private int sampleIndex;

    private readonly string[] sampleStates =
    {
        "ALERT",
        "DISTRACTED",
        "DROWSY",
        "CRITICAL",
        "NO_FACE",
        "CALIBRATING"
    };

    void Start()
    {
        if (useSimulation)
            ApplySimulation();
    }

    void Update()
    {
        if (!useSimulation)
            return;

        timer += Time.deltaTime;

        if (timer >= updateInterval)
        {
            timer = 0f;
            sampleIndex = (sampleIndex + 1) % sampleStates.Length;
            ApplySimulation();
        }
    }

    private void ApplySimulation()
    {
        string state = sampleStates[sampleIndex];

        bool faceDetected = state != "NO_FACE";
        bool calibrating = state == "CALIBRATING";
        bool validHead = faceDetected && !calibrating;

        JObject message = new JObject
        {
            ["type"] = "telemetry",
            ["data"] = new JObject
            {
                ["state"] = state,
                ["face_detected"] = faceDetected,

                ["eyes"] = new JObject
                {
                    ["ear"] = faceDetected
                        ? new JValue(state == "CRITICAL" ? 0.09f : 0.30f)
                        : JValue.CreateNull()
                },

                ["perclos"] = new JObject
                {
                    ["value"] = state == "DROWSY" ? 0.30f : 0.04f,
                    ["ready"] = validHead
                },

                ["head"] = new JObject
                {
                    ["pitch"] = validHead
                        ? new JValue(state == "CRITICAL" ? 25f : 0f)
                        : JValue.CreateNull(),

                    ["yaw"] = validHead
                        ? new JValue(state == "DISTRACTED" ? -35f : 0f)
                        : JValue.CreateNull(),

                    ["roll"] = validHead
                        ? new JValue(0f)
                        : JValue.CreateNull()
                },

                ["scores"] = new JObject
                {
                    ["fatigue"] = validHead
                        ? new JValue(state == "DROWSY" ? 45 : 0)
                        : JValue.CreateNull(),

                    ["distraction"] = calibrating
                        ? JValue.CreateNull()
                        : new JValue(state == "DISTRACTED" || !faceDetected ? 100 : 0)
                },

                ["calibration"] = new JObject
                {
                    ["active"] = calibrating,
                    ["progress"] = calibrating ? 0.6f : 1f
                },

                ["alerts"] = new JArray()
            }
        };

        ApplyTelemetry(message.ToString());
    }

    public void ApplyTelemetry(string json)
    {
        try
        {
            JObject message = JObject.Parse(json);
            string type = (string)message["type"];

            if (type == "session_started")
            {
                Debug.Log("Session started: " + message["session_id"]);
                return;
            }

            if (type == "session_ended")
            {
                Debug.Log("Session ended.");
                return;
            }

            if (type != "telemetry")
                return;

            JToken data = message["data"];

            if (data == null)
                return;

            string state = (string)data["state"];
            bool faceDetected = (bool?)data["face_detected"] ?? false;

            bool calibrating =
                (bool?)data["calibration"]?["active"] ?? false;

            float progress =
                (float?)data["calibration"]?["progress"] ?? 0f;

            float? pitch = (float?)data["head"]?["pitch"];
            float? yaw = (float?)data["head"]?["yaw"];
            float? roll = (float?)data["head"]?["roll"];

            float? ear = (float?)data["eyes"]?["ear"];
            float? perclos = (float?)data["perclos"]?["value"];

            bool perclosReady =
                (bool?)data["perclos"]?["ready"] ?? false;

            int? fatigue = (int?)data["scores"]?["fatigue"];
            int? distraction = (int?)data["scores"]?["distraction"];

            bool validHead = faceDetected && !calibrating
                && pitch.HasValue && yaw.HasValue && roll.HasValue;

            if (headController != null && validHead)
            {
                headController.SetHeadRotation(
                    pitch.Value,
                    yaw.Value,
                    roll.Value
                );
            }

            if (alertController != null)
                alertController.SetAlertState(state);

            if (!faceDetected)
                ear = null;

            if (!faceDetected || !perclosReady || calibrating)
                perclos = null;

            string perclosText = perclos.HasValue
                ? $"{perclos.Value * 100:F0}%"
                : "--";

            string alerts = "--";

            if (data["alerts"] is JArray alertArray
                && alertArray.Count > 0)
            {
                alerts = string.Join(", ", alertArray.Values<string>());
            }

            if (telemetryText != null)
            {
                telemetryText.text =
                    $"DRIVER MONITORING\n\n" +
                    $"Status: {state}\n" +
                    $"Face: {(faceDetected ? "Detected" : "Not detected")}\n" +
                    (calibrating
                        ? $"Calibration: {progress * 100:F0}%\n"
                        : "") +
                    $"EAR: {FormatValue(ear, "F3")}\n" +
                    $"PERCLOS: {perclosText}\n\n" +
                    $"Fatigue: {fatigue?.ToString() ?? "--"}/100\n" +
                    $"Distraction: {distraction?.ToString() ?? "--"}/100\n\n" +
                    $"Pitch: {FormatValue(validHead ? pitch : null, "F1")}\n" +
                    $"Yaw: {FormatValue(validHead ? yaw : null, "F1")}\n" +
                    $"Roll: {FormatValue(validHead ? roll : null, "F1")}\n\n" +
                    $"Alerts: {alerts}";
            }
        }
        catch (Exception e)
        {
            Debug.LogError("Telemetry error: " + e.Message);
        }
    }

    private string FormatValue(float? value, string format)
    {
        return value.HasValue
            ? value.Value.ToString(format)
            : "--";
    }
}
