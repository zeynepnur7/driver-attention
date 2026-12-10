using UnityEngine;
using UnityEngine.UI;

public class AlertIndicatorController : MonoBehaviour
{
    public enum AlertState
    {
        Normal = 0,
        Caution = 1,
        Critical = 2,
        Calibrating = 3,
        Distracted = 4,
        Drowsy = 5,
        NoFace = 6
    }

    public Image indicatorImage;
    public AlertState currentState = AlertState.Normal;

    void Update()
    {
        if (indicatorImage == null)
            return;

        switch (currentState)
        {
            case AlertState.Normal:
                indicatorImage.color = Color.green;
                break;

            case AlertState.Caution:
            case AlertState.Distracted:
                indicatorImage.color = Color.yellow;
                break;

            case AlertState.Drowsy:
                indicatorImage.color = new Color(1f, 0.5f, 0f);
                break;

            case AlertState.Critical:
                indicatorImage.color = Color.red;
                break;

            case AlertState.NoFace:
                indicatorImage.color = Color.gray;
                break;

            case AlertState.Calibrating:
                indicatorImage.color = Color.clear;
                break;
        }
    }

    public void SetAlertState(string state)
    {
        switch (state?.ToUpperInvariant())
        {
            case "ALERT":
            case "NORMAL":
                currentState = AlertState.Normal;
                break;

            case "CAUTION":
                currentState = AlertState.Caution;
                break;

            case "DISTRACTED":
                currentState = AlertState.Distracted;
                break;

            case "DROWSY":
                currentState = AlertState.Drowsy;
                break;

            case "CRITICAL":
                currentState = AlertState.Critical;
                break;

            case "NO_FACE":
                currentState = AlertState.NoFace;
                break;

            case "CALIBRATING":
                currentState = AlertState.Calibrating;
                break;

            default:
                Debug.LogWarning("Unknown alert state: " + state);
                break;
        }
    }
}