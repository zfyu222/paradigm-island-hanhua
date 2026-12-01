using UnityEngine;
using UnityEngine.Video;
using TMPro;

internal static partial class ParadigmCinematicSubtitles
{
    private static GUIStyle style;

    private static Font GetChineseFont()
    {
        var fallbacks = TMP_Settings.fallbackFontAssets;
        if (fallbacks != null)
        {
            foreach (var asset in fallbacks)
            {
                if (asset && asset.name == "LiberationSans SDF - Fallback" && asset.sourceFontFile)
                    return asset.sourceFontFile;
            }
        }
        return Font.CreateDynamicFontFromOSFont("Microsoft YaHei", 32);
    }

    internal static void Draw(VideoPlayer player)
    {
        if (Event.current.type != EventType.Repaint || !player || !player.isPlaying ||
            !player.clip || player.clip.name != "full_cinematic_08")
            return;

        string subtitle = FindSubtitle(player.frame);
        if (subtitle == null)
            return;

        if (style == null)
        {
            style = new GUIStyle(GUI.skin.label);
            style.font = GetChineseFont();
            style.alignment = TextAnchor.MiddleCenter;
            style.wordWrap = false;
            style.normal.textColor = Color.white;
        }

        Rect viewport = player.targetCamera ? player.targetCamera.pixelRect
            : new Rect(0f, 0f, Screen.width, Screen.height);
        float videoHeight = Mathf.Min(viewport.height, viewport.width * 9f / 16f);
        float bottom = Screen.height - viewport.y - (viewport.height - videoHeight) * 0.5f;
        style.fontSize = Mathf.Max(14, Mathf.RoundToInt(videoHeight * 0.035f));
        var content = new GUIContent(subtitle);
        float width = style.CalcSize(content).x + style.fontSize;
        float height = style.fontSize * 1.6f;
        var bounds = new Rect(viewport.center.x - width * 0.5f, bottom - videoHeight * 0.035f - height,
                              width, height);

        Color previous = GUI.color;
        int depth = GUI.depth;
        try
        {
            GUI.depth = -100;
            GUI.color = new Color(0f, 0f, 0f, 0.76f);
            GUI.DrawTexture(bounds, Texture2D.whiteTexture);
            GUI.color = Color.white;
            GUI.Label(bounds, content, style);
        }
        finally
        {
            GUI.color = previous;
            GUI.depth = depth;
        }
    }
}
