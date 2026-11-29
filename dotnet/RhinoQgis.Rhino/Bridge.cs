using System;
using System.Text.Json;

namespace RhinoQgis
{
    /// <summary>
    /// The only connection to QGIS: JSON text through a delegate that the QGIS plugin
    /// publishes as AppDomain data (see rhino_inside_qgis/app/bridge.py).
    /// </summary>
    internal static class Bridge
    {
        private const string Key = "RhinoQgis.Bridge";
        public const int Protocol = 1;

        private static Func<string, string, string>? Handler =>
            AppDomain.CurrentDomain.GetData(Key) as Func<string, string, string>;

        public static bool Connected => Handler != null;

        public static Reply Call(string command, object? arguments = null)
        {
            var handler = Handler;
            if (handler == null)
                return Reply.Failed("QGIS is not connected. Start Rhino from the QGIS Rhino.Inside panel.");
            try
            {
                var text = arguments == null ? "" : JsonSerializer.Serialize(arguments);
                return new Reply(JsonDocument.Parse(handler(command, text)).RootElement.Clone());
            }
            catch (Exception error)
            {
                return Reply.Failed(error.Message);
            }
        }
    }

    internal readonly struct Reply
    {
        public Reply(JsonElement data) => Data = data;

        public JsonElement Data { get; }

        public static Reply Failed(string message) =>
            new Reply(JsonSerializer.SerializeToElement(new { ok = false, error = message }));

        public bool Ok => Flag("ok");
        public string Error => Text("error");
        public string Confirm => Text("confirm");

        public bool Flag(string name) =>
            Data.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.True;

        public string Text(string name) => TextOf(Data, name);

        public static string TextOf(JsonElement element, string name) =>
            element.TryGetProperty(name, out var value) && value.ValueKind != JsonValueKind.Null
                ? value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : value.ToString()
                : "";
    }
}
