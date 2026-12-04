using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using Eto.Drawing;
using Eto.Forms;
using RhinoQgis.Gis;

namespace RhinoQgis
{
    /// <summary>The layout every window with a coordinate system picker uses: the buttons stay at the bottom, below content that takes the rest,
    /// and the window can be resized. (A fixed-size window pushed its buttons out of sight.)</summary>
    internal static class DialogShell
    {
        public static void Apply(Dialog dialog, Control body, Control buttons, int width, int height)
        {
            dialog.Resizable = true;
            dialog.ClientSize = new Size(width, height);
            dialog.MinimumSize = new Size(Math.Min(width, 480), 320);
            dialog.Content = new TableLayout
            {
                Spacing = new Size(0, 8),
                Rows =
                {
                    new TableRow(body) { ScaleHeight = true },
                    new TableRow(buttons),
                },
            };
        }
    }

    /// <summary>A coordinate system chooser for Rhino's own windows: type a number or words (32635, UTM 35N, TUREF) and pick
    /// from the matches. A full definition (EPSG:xxxx, well-known text, a PROJ string) can still be typed or pasted.
    /// <c>Text</c> is the chosen system, or empty while none is chosen.</summary>
    internal sealed class CrsPicker : DynamicLayout
    {
        private readonly TextBox _search = new TextBox();
        private readonly ListBox _matches = new ListBox { Height = 84 };
        private readonly Label _chosen = new Label { Wrap = WrapMode.Word };
        private readonly bool _geographic;
        private List<CrsCatalog.Entry> _found = new List<CrsCatalog.Entry>();
        private string _value = "";
        private bool _setting;
        public event EventHandler? TextChanged;

        public CrsPicker(bool includeGeographic, string placeholder = "Type a number or words, for example 32635 or UTM 35N")
        {
            _geographic = includeGeographic;
            _search.PlaceholderText = placeholder;
            Spacing = new Size(4, 4);
            AddRow(_search);
            AddRow(_matches);
            AddRow(_chosen);
            _search.TextChanged += (s, e) => { if (!_setting) Typed(); };
            _matches.SelectedIndexChanged += (s, e) => { if (!_setting) Pick(_matches.SelectedIndex); };
        }

        public string Text
        {
            get => _value;
            set
            {
                value = (value ?? "").Trim();
                _setting = true;
                _value = value;
                _search.Text = value.Length > 60 ? "(definition)" : value;
                _found = value.Length > 0 && value.Length <= 60 ? CrsCatalog.Search(value, _geographic, 12) : new List<CrsCatalog.Entry>();
                Fill(_found.FindIndex(e => e.Text.Equals(value, StringComparison.OrdinalIgnoreCase)));
                Describe();
                _setting = false;
                TextChanged?.Invoke(this, EventArgs.Empty);
            }
        }

        public new bool Enabled { get => base.Enabled; set => base.Enabled = value; }

        private void Fill(int select)
        {
            _matches.Items.Clear();
            foreach (var entry in _found) _matches.Items.Add(entry.ToString());
            if (select >= 0) _matches.SelectedIndex = select;
        }

        private void Typed()
        {
            var text = (_search.Text ?? "").Trim();
            var definition = Regex.IsMatch(text, @"^(EPSG|ESRI):\d+$", RegexOptions.IgnoreCase) || text.Contains("[") || text.StartsWith("+") || text.StartsWith("{");
            _setting = true;
            _found = definition && !Regex.IsMatch(text, @"^EPSG:\d+$", RegexOptions.IgnoreCase) ? new List<CrsCatalog.Entry>() : CrsCatalog.Search(text, _geographic);
            Fill(-1);
            _setting = false;
            // a typed definition, or just a number, is a choice at once; words wait for a click
            _value = definition ? text : Regex.IsMatch(text, @"^\d{4,6}$") ? "EPSG:" + text : "";
            Describe();
            TextChanged?.Invoke(this, EventArgs.Empty);
        }

        private void Pick(int index)
        {
            if (index < 0 || index >= _found.Count) return;
            _value = _found[index].Text;
            Describe();
            TextChanged?.Invoke(this, EventArgs.Empty);
        }

        private void Describe()
        {
            if (_value.Length == 0) { _chosen.Text = _found.Count > 0 ? "Click a coordinate system in the list." : (_search.Text ?? "").Trim().Length > 0 ? "Nothing matches. Try a number (32635) or other words." : ""; return; }
            var name = CrsCatalog.NameOf(_value);
            _chosen.Text = "Chosen: " + _value + (name.Length > 0 ? "  –  " + name : "");
        }
    }
}
