using System;
using System.Collections.Generic;
using System.Linq;
using Eto.Drawing;
using Eto.Forms;

namespace RhinoQgis
{
    // The panel's look: a dark, flat style with compact rows, drawn controls and underlined
    // tabs. Adapted from the DayKit panel (MIT, see THIRD_PARTY_NOTICES.md).

    /// <summary>Colours, fonts and layout pieces.</summary>
    internal static class Skin
    {
        public static readonly Color Bg = Color.FromArgb(0x2b, 0x2b, 0x2e), Card = Color.FromArgb(0x33, 0x33, 0x37),
            Ctl = Color.FromArgb(0x45, 0x45, 0x4a), CtlHover = Color.FromArgb(0x52, 0x52, 0x58),
            Active = Color.FromArgb(0x74, 0x74, 0x7d), Ink = Color.FromArgb(0xe4, 0xe4, 0xe8),
            Muted = Color.FromArgb(0x9b, 0x9b, 0xa4), Line = Color.FromArgb(0x40, 0x40, 0x45),
            Accent = Color.FromArgb(0xd8, 0xb4, 0x6a), Primary = Color.FromArgb(0x62, 0x62, 0x6c),
            PrimaryHover = Color.FromArgb(0x72, 0x72, 0x7d), Good = Color.FromArgb(0x7c, 0xc0, 0x8a),
            Bad = Color.FromArgb(0xe0, 0x78, 0x70);

        public static readonly Font Small = new Font(SystemFont.Default, 8.5f), Body = new Font(SystemFont.Default, 9f),
            Caps = new Font(SystemFont.Bold, 8f), Title = new Font(SystemFont.Bold, 13f);

        public const float Radius = 4f, RowHeight = 22f;

        public static GraphicsPath Round(RectangleF r, float radius = Radius)
        {
            var path = new GraphicsPath();
            var d = Math.Max(1f, Math.Min(radius * 2, Math.Min(r.Width, r.Height)));
            path.AddArc(r.X, r.Y, d, d, 180, 90);
            path.AddArc(r.Right - d, r.Y, d, d, 270, 90);
            path.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
            path.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
        }

        public static void Fill(Graphics g, RectangleF r, Color colour, float radius = Radius)
        {
            if (r.Width <= 0 || r.Height <= 0) return;
            using var path = Round(r, radius);
            g.FillPath(colour, path);
        }

        public static void Draw(Graphics g, string text, Font font, Color colour, RectangleF box, bool center = false,
            bool right = false)
        {
            var size = font.MeasureString(text);
            var x = center ? box.X + (box.Width - size.Width) / 2 : right ? box.Right - size.Width : box.X;
            g.DrawText(font, colour, x, box.Y + (box.Height - size.Height) / 2, text);
        }

        public static Label Note(string text = "") =>
            new Label { Text = text, Font = Small, TextColor = Muted, Wrap = WrapMode.Word };

        public static Label Value(string text = "") =>
            new Label { Text = text, Font = Body, TextColor = Ink, Wrap = WrapMode.Word };

        /// <summary>A section title with a thin line under it.</summary>
        public static Control Header(string text) => new StackLayout
        {
            Orientation = Orientation.Vertical, Spacing = 3, Padding = new Padding(0, 10, 0, 2),
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Items =
            {
                new Label { Text = text.ToUpperInvariant(), Font = Caps, TextColor = Muted },
                new Panel { Height = 1, BackgroundColor = Line },
            },
        };

        /// <summary>Label at the left, control at the right.</summary>
        public static Control Field(string label, Control control, string? tip = null)
        {
            var name = new Label { Text = label, Font = Body, TextColor = Muted, VerticalAlignment = VerticalAlignment.Center };
            if (tip != null) name.ToolTip = control.ToolTip = tip;
            return new TableLayout
            {
                Spacing = new Size(8, 0), Padding = new Padding(0, 1),
                Rows = { new TableRow(new TableCell(name, true), new TableCell(control, true)) },
            };
        }

        /// <summary>Controls side by side with equal width.</summary>
        public static Control Side(params Control[] items)
        {
            var row = new TableRow();
            foreach (var item in items) row.Cells.Add(new TableCell(item, true));
            return new TableLayout { Spacing = new Size(6, 0), Rows = { row } };
        }

        public static TextBox Input(string placeholder = "") => new TextBox
        {
            PlaceholderText = placeholder, BackgroundColor = Ctl, TextColor = Ink, ShowBorder = false, Font = Body,
            Height = (int)RowHeight,
        };
    }

    /// <summary>A flat button; primary ones are filled and taller.</summary>
    internal sealed class FlatBtn : Drawable
    {
        private string _text;
        private bool _hover, _down;
        public bool Primary;
        public event EventHandler? Click;

        public FlatBtn(string text, bool primary = false)
        {
            _text = text;
            Primary = primary;
            Height = primary ? 28 : (int)Skin.RowHeight;
            Cursor = Cursors.Pointer;
            MouseEnter += (s, e) => { _hover = true; Invalidate(); };
            MouseLeave += (s, e) => { _hover = false; _down = false; Invalidate(); };
            MouseDown += (s, e) => { _down = true; Invalidate(); };
            MouseUp += (s, e) =>
            {
                var was = _down;
                _down = false;
                Invalidate();
                if (was && _hover && Enabled) Click?.Invoke(this, EventArgs.Empty);
            };
            EnabledChanged += (s, e) => Invalidate();
        }

        public string Text { get => _text; set { if (value != _text) { _text = value; Invalidate(); } } }

        public void PerformClick() { if (Enabled) Click?.Invoke(this, EventArgs.Empty); }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            var colour = !Enabled ? Skin.Card : _down ? Skin.Active
                : Primary ? (_hover ? Skin.PrimaryHover : Skin.Primary) : (_hover ? Skin.CtlHover : Skin.Ctl);
            Skin.Fill(e.Graphics, new RectangleF(0, 0, Width, Height), colour);
            Skin.Draw(e.Graphics, _text, Primary ? Skin.Body : Skin.Small, Enabled ? Colors.White : Skin.Muted,
                new RectangleF(0, 0, Width, Height), true);
        }
    }

    /// <summary>One of a few options, side by side.</summary>
    internal sealed class Seg : Drawable
    {
        private readonly string[] _options;
        private int _index, _hover = -1;
        public event EventHandler? Changed;

        public Seg(params string[] options)
        {
            _options = options;
            Height = (int)Skin.RowHeight;
            Cursor = Cursors.Pointer;
            MouseMove += (s, e) => { var h = At(e.Location.X); if (h != _hover) { _hover = h; Invalidate(); } };
            MouseLeave += (s, e) => { _hover = -1; Invalidate(); };
            MouseDown += (s, e) => { if (Enabled) Index = At(e.Location.X); };
        }

        public int Index
        {
            get => _index;
            set { if (value != _index && value >= 0 && value < _options.Length) { _index = value; Invalidate(); Changed?.Invoke(this, EventArgs.Empty); } }
        }

        /// <summary>Shows a value without reporting it as the user's choice.</summary>
        public void SetSilently(int index) { _index = Math.Max(0, Math.Min(_options.Length - 1, index)); Invalidate(); }

        private int At(float x) => Math.Max(0, Math.Min(_options.Length - 1, (int)(x / Math.Max(1f, Width / (float)_options.Length))));

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            var g = e.Graphics;
            if (Width <= 0) return;
            Skin.Fill(g, new RectangleF(0, 0, Width, Height), Skin.Ctl);
            var step = Width / (float)_options.Length;
            for (var i = 0; i < _options.Length; i++)
            {
                var box = new RectangleF(i * step + 1, 1, step - 2, Height - 2);
                if (i == _index) Skin.Fill(g, box, Skin.Active);
                else if (i == _hover) Skin.Fill(g, box, Skin.CtlHover);
                Skin.Draw(g, _options[i], Skin.Small, i == _index ? Colors.White : Skin.Ink, box, true);
            }
        }
    }

    /// <summary>A drop-down that opens a menu.</summary>
    internal sealed class Pick : Drawable
    {
        private List<string> _options = new List<string>();
        private int _index;
        private bool _hover;
        public event EventHandler? Changed;

        public Pick(params string[] options)
        {
            _options.AddRange(options);
            Height = (int)Skin.RowHeight;
            Cursor = Cursors.Pointer;
            MouseEnter += (s, e) => { _hover = true; Invalidate(); };
            MouseLeave += (s, e) => { _hover = false; Invalidate(); };
            MouseDown += (s, e) => { if (Enabled) Open(); };
        }

        public int Index
        {
            get => _index;
            set { if (value != _index && value >= 0 && value < _options.Count) { _index = value; Invalidate(); Changed?.Invoke(this, EventArgs.Empty); } }
        }

        public string Selected => _index >= 0 && _index < _options.Count ? _options[_index] : "";

        public IReadOnlyList<string> Options => _options;

        public void SetOptions(IEnumerable<string> options)
        {
            var kept = Selected;
            _options = options.ToList();
            _index = Math.Max(0, _options.IndexOf(kept));
            Invalidate();
        }

        public void SetSilently(int index) { _index = Math.Max(0, Math.Min(Math.Max(0, _options.Count - 1), index)); Invalidate(); }

        private void Open()
        {
            var menu = new ContextMenu();
            for (var i = 0; i < _options.Count; i++)
            {
                var chosen = i;
                var item = new ButtonMenuItem { Text = _options[i] };
                item.Click += (s, e) => Index = chosen;
                menu.Items.Add(item);
            }
            if (menu.Items.Count > 0) menu.Show(this);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            Skin.Fill(e.Graphics, new RectangleF(0, 0, Width, Height), _hover ? Skin.CtlHover : Skin.Ctl);
            Skin.Draw(e.Graphics, Selected, Skin.Small, Skin.Ink, new RectangleF(8, 0, Width - 24, Height));
            Skin.Draw(e.Graphics, "▾", Skin.Small, Skin.Muted, new RectangleF(0, 0, Width - 8, Height), false, true);
        }
    }

    /// <summary>Text tabs with an underline under the current one.</summary>
    internal sealed class NavBar : Drawable
    {
        private string[] _tabs;
        private string[] _shown;
        private int _index, _hover = -1;
        public event EventHandler? Changed;

        public NavBar(params string[] tabs)
        {
            _tabs = tabs;
            _shown = (string[])tabs.Clone();
            Height = 28;
            Cursor = Cursors.Pointer;
            MouseMove += (s, e) => { var h = At(e.Location.X); if (h != _hover) { _hover = h; Invalidate(); } };
            MouseLeave += (s, e) => { _hover = -1; Invalidate(); };
            MouseDown += (s, e) => Index = At(e.Location.X);
        }

        public int Index
        {
            get => _index;
            set { if (value != _index && value >= 0 && value < _tabs.Length) { _index = value; Invalidate(); Changed?.Invoke(this, EventArgs.Empty); } }
        }

        /// <summary>A different set of tabs (Rhino on its own has fewer than Rhino inside QGIS); the first becomes current.</summary>
        public void SetTabs(string[] tabs)
        {
            _tabs = tabs; _shown = (string[])tabs.Clone(); _index = 0; _hover = -1; Invalidate();
        }

        public void SetBadge(int tab, int count)
        {
            var text = count > 0 ? $"{_tabs[tab]} {count}" : _tabs[tab];
            if (_shown[tab] != text) { _shown[tab] = text; Invalidate(); }
        }

        private int At(float x) => Math.Max(0, Math.Min(_tabs.Length - 1, (int)(x / Math.Max(1f, Width / (float)_tabs.Length))));

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            var g = e.Graphics;
            var step = Width / (float)_tabs.Length;
            g.FillRectangle(Skin.Line, 0, Height - 1, Width, 1);
            for (var i = 0; i < _tabs.Length; i++)
            {
                var box = new RectangleF(i * step, 0, step, Height - 2);
                Skin.Draw(g, _shown[i], Skin.Small, i == _index ? Colors.White : i == _hover ? Skin.Ink : Skin.Muted, box, true);
                if (i == _index) g.FillRectangle(Skin.Accent, i * step + 6, Height - 2, step - 12, 2);
            }
        }
    }

    /// <summary>A dark list: click to select, Ctrl-click to add (when Multi), arrows and wheel move.
    /// Only the visible rows are drawn, so long lists stay quick.</summary>
    internal sealed class RunList : Drawable
    {
        private const int Row = 20;
        private readonly SortedSet<int> _selected = new SortedSet<int>();
        private int _top, _hover = -1;
        public List<string> Items = new List<string>();
        public bool Multi;
        public event EventHandler? SelectionChanged;
        /// <summary>Double-click or Enter on a row.</summary>
        public event EventHandler? Activated;
        public event EventHandler? DeletePressed;

        // As a table: tab characters separate the cells of an item.
        public string[]? Headers;
        public float[]? Widths;
        public HashSet<int> Highlighted = new HashSet<int>(), Muted = new HashSet<int>();

        private int Head => Headers == null ? 0 : Row;

        public RunList(int height)
        {
            Height = height;
            CanFocus = true;
            Cursor = Cursors.Pointer;
            MouseMove += (s, e) => { var h = Hit(e.Location.Y); if (h != _hover) { _hover = h; Invalidate(); } };
            MouseLeave += (s, e) => { _hover = -1; Invalidate(); };
            MouseWheel += (s, e) => { Scroll(-Math.Sign(e.Delta.Height) * 3); e.Handled = true; };
            MouseDown += (s, e) =>
            {
                Focus();
                var i = Hit(e.Location.Y);
                if (i < 0) return;
                if (Multi && e.Modifiers.HasFlag(Keys.Control)) { if (!_selected.Remove(i)) _selected.Add(i); }
                else { _selected.Clear(); _selected.Add(i); }
                Invalidate();
                SelectionChanged?.Invoke(this, EventArgs.Empty);
            };
            MouseDoubleClick += (s, e) => { if (Hit(e.Location.Y) >= 0) Activated?.Invoke(this, EventArgs.Empty); };
            KeyDown += (s, e) =>
            {
                if (e.Key == Keys.Enter) { Activated?.Invoke(this, EventArgs.Empty); e.Handled = true; return; }
                if (e.Key == Keys.Delete) { DeletePressed?.Invoke(this, EventArgs.Empty); e.Handled = true; return; }
                if (e.Key != Keys.Down && e.Key != Keys.Up) return;
                var current = _selected.Count == 0 ? -1 : _selected.Min;
                if (Items.Count > 0) SelectRow(Math.Max(0, Math.Min(Items.Count - 1, current + (e.Key == Keys.Down ? 1 : -1))));
                e.Handled = true;
            };
        }

        public int SelectedIndex => _selected.Count == 0 ? -1 : _selected.Min;

        public IList<int> SelectedRows => _selected.ToList();

        private int Visible_ => Math.Max(1, (Height - Head) / Row);

        private int Hit(float y)
        {
            if (y < Head) return -1;
            var i = _top + (int)((y - Head) / Row);
            return i >= 0 && i < Items.Count ? i : -1;
        }

        /// <summary>One row's text, cell by cell when the list is a table.</summary>
        private void DrawCells(Graphics g, string text, Font font, Color colour, RectangleF box)
        {
            var cells = Widths == null ? new[] { text } : text.Split('\t');
            var left = box.X + 6;
            for (var c = 0; c < cells.Length; c++)
            {
                var width = Widths == null ? box.Width - 10 : (box.Width - 10) * Widths[Math.Min(c, Widths.Length - 1)];
                var shown = cells[c].Replace('\n', ' ');
                if (shown.Length > 200) shown = shown.Substring(0, 200);
                g.SaveTransform();
                g.SetClip(new RectangleF(left, box.Y, Math.Max(1, width - 6), box.Height));
                Skin.Draw(g, shown, font, colour, new RectangleF(left, box.Y, width, box.Height));
                g.ResetClip();
                g.RestoreTransform();
                left += width;
            }
        }

        private void Scroll(int by) { _top = Math.Max(0, Math.Min(Math.Max(0, Items.Count - Visible_), _top + by)); Invalidate(); }

        public void SetItems(IEnumerable<string> items)
        {
            var next = items.ToList();
            if (next.SequenceEqual(Items)) return;  // keeps the selection while nothing changed
            Items = next;
            _selected.Clear();
            _top = 0;
            Invalidate();
        }

        public void SelectRow(int index)
        {
            _selected.Clear();
            if (index >= 0 && index < Items.Count)
            {
                _selected.Add(index);
                if (index < _top) _top = index; else if (index >= _top + Visible_) _top = index - Visible_ + 1;
            }
            Invalidate();
            SelectionChanged?.Invoke(this, EventArgs.Empty);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            var g = e.Graphics;
            Skin.Fill(g, new RectangleF(0, 0, Width, Height), Skin.Ctl);
            if (Headers != null)
            {
                DrawCells(g, string.Join("\t", Headers), Skin.Caps, Skin.Muted, new RectangleF(2, 0, Width - 4, Row));
                g.FillRectangle(Skin.Line, 4, Row - 1, Width - 8, 1);
            }
            for (var k = 0; k * Row < Height - Head && _top + k < Items.Count; k++)
            {
                var i = _top + k;
                var box = new RectangleF(2, Head + k * Row, Width - 4, Row);
                if (_selected.Contains(i)) Skin.Fill(g, box, Skin.Active, 3);
                else if (i == _hover) Skin.Fill(g, box, Skin.CtlHover, 3);
                var colour = _selected.Contains(i) ? Colors.White : Highlighted.Contains(i) ? Skin.Accent
                    : Muted.Contains(i) ? Skin.Muted : Skin.Ink;
                DrawCells(g, Items[i], Skin.Small, colour, box);
            }
            if (Items.Count * Row <= Height - Head) return;
            var thumb = Math.Max(16, Height * Height / (float)(Items.Count * Row));
            Skin.Fill(g, new RectangleF(Width - 5, (Height - thumb) * _top / Math.Max(1, Items.Count - Visible_), 3, thumb),
                Skin.Muted, 1.5f);
        }
    }
}
