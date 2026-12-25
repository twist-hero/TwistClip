// The window that TwistClip-Setup.exe and TwistClip.exe share.
// Built with the C# compiler that is part of Windows, so C# 5 only.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Shell;

namespace TwistClip
{
    public class Shell
    {
        public readonly Window Window;
        public readonly CheckBox Tick;
        public Action OnMain, OnQuiet;
        public Func<bool> MayClose; // false keeps the window open

        readonly TextBlock title, body, note;
        readonly Button main, quiet;
        readonly System.Windows.Shapes.Path fill;
        readonly double length;

        // The logo's own wave, and the same wave carried on to both edges of the window.
        const string Wave = "M 545 320 C 645 405 735 145 845 230";
        const string WholeWave = "M -4 404 C 140 384 250 356 350 318 C 420 292 478 263 545 320 C 645 405 735 145 845 230 L 868 248";

        public static readonly DependencyProperty DoneProperty = DependencyProperty.RegisterAttached(
            "Done", typeof(double), typeof(Shell), new PropertyMetadata(0.0, Drawn));

        public Shell(string name)
        {
            Window = (Window)XamlReader.Parse(Text("window.xaml"));
            Window.Title = name;
            Window.Icon = BitmapFrame.Create(Open("icon.ico"), BitmapCreateOptions.None, BitmapCacheOption.OnLoad);
            Tick = Find<CheckBox>("Tick");
            title = Find<TextBlock>("Title"); body = Find<TextBlock>("Body"); note = Find<TextBlock>("Note");
            main = Find<Button>("Main"); quiet = Find<Button>("Quiet");
            fill = Find<System.Windows.Shapes.Path>("Fill");

            string fonts = Fonts();
            if (fonts != null)
            {
                Uri at = new Uri(fonts + "/");
                Window.FontFamily = new FontFamily(at, "./#Plus Jakarta Sans, Segoe UI");
                title.FontFamily = new FontFamily(at, "./#Sora, Segoe UI");
            }
            else Window.FontFamily = new FontFamily("Segoe UI");

            Geometry line = Geometry.Parse(WholeWave);
            Find<System.Windows.Shapes.Path>("Track").Data = line;
            Find<System.Windows.Shapes.Path>("Cut").Data = Geometry.Parse(Wave);
            fill.Data = line;
            PathGeometry flat = line.GetFlattenedPathGeometry(0.05, ToleranceType.Absolute);
            foreach (PathFigure f in flat.Figures)
            {
                Point p = f.StartPoint;
                foreach (PathSegment s in f.Segments)
                {
                    PolyLineSegment many = s as PolyLineSegment;
                    if (many != null) foreach (Point q in many.Points) { length += (q - p).Length; p = q; }
                    LineSegment one = s as LineSegment;
                    if (one != null) { length += (one.Point - p).Length; p = one.Point; }
                }
            }
            fill.Tag = length;
            Drawn(fill, new DependencyPropertyChangedEventArgs(DoneProperty, 0.0, 0.0));

            main.Click += delegate { if (OnMain != null) OnMain(); };
            quiet.Click += delegate { if (OnQuiet != null) OnQuiet(); };
            Find<Button>("Min").Click += delegate { Window.WindowState = WindowState.Minimized; };
            Find<Button>("Close").Click += delegate { Window.Close(); };
            Find<Border>("Drag").MouseLeftButtonDown += delegate(object o, MouseButtonEventArgs e) { if (e.ButtonState == MouseButtonState.Pressed) Window.DragMove(); };
            Window.PreviewKeyDown += delegate(object o, KeyEventArgs e) { if (e.Key == Key.Escape) Window.Close(); };
            Window.Closing += delegate(object o, System.ComponentModel.CancelEventArgs e) { if (MayClose != null && !MayClose()) e.Cancel = true; };

            WindowChrome.SetWindowChrome(Window, new WindowChrome { CaptionHeight = 0, GlassFrameThickness = new Thickness(0, 0, 0, 1), ResizeBorderThickness = new Thickness(0), CornerRadius = new CornerRadius(0) });
            Window.SourceInitialized += delegate
            {
                int round = 2; // rounded corners on Windows 11, ignored on Windows 10
                try { DwmSetWindowAttribute(new WindowInteropHelper(Window).Handle, 33, ref round, 4); } catch { }
            };
        }

        /// <summary>Change what the window says. An empty button text hides that button.</summary>
        public void Say(string big, string text, string button, string other, string small)
        {
            title.Text = big; body.Text = text; note.Text = small ?? "";
            note.Visibility = string.IsNullOrEmpty(small) ? Visibility.Collapsed : Visibility.Visible;
            Show(main, button); Show(quiet, other);
            quiet.Margin = new Thickness(string.IsNullOrEmpty(button) ? -14 : 10, 0, 0, 0);
            Window.UpdateLayout();
            if (main.IsVisible && Window.IsActive) main.Focus();
        }

        public void Detail(string text) { body.Text = text; }
        public void Head(string text) { title.Text = text; }

        /// <summary>How much of the wave is filled, from 0 to 1.</summary>
        public void Progress(double to, bool smooth)
        {
            if (!smooth || !SystemParameters.ClientAreaAnimation)
            {
                fill.BeginAnimation(DoneProperty, null);
                fill.SetValue(DoneProperty, to);
                return;
            }
            fill.BeginAnimation(DoneProperty, new DoubleAnimation(to, TimeSpan.FromMilliseconds(500)) { EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut } });
        }

        /// <summary>For waiting without a known end: fills slowly and never quite finishes.</summary>
        public void Creep(double to, double seconds)
        {
            if (!SystemParameters.ClientAreaAnimation) { Progress(to, false); return; }
            fill.BeginAnimation(DoneProperty, new DoubleAnimation(to, TimeSpan.FromSeconds(seconds)) { EasingFunction = new ExponentialEase { EasingMode = EasingMode.EaseOut, Exponent = 3 } });
        }

        static void Drawn(DependencyObject o, DependencyPropertyChangedEventArgs e)
        {
            System.Windows.Shapes.Path p = o as System.Windows.Shapes.Path;
            if (p == null || p.Tag == null) return;
            double part = Math.Max(0, Math.Min(1, (double)e.NewValue)), whole = (double)p.Tag / p.StrokeThickness;
            p.Visibility = part <= 0 ? Visibility.Hidden : Visibility.Visible;
            p.StrokeDashArray = new DoubleCollection(new double[] { whole * part, whole * 2 });
        }

        static void Show(Button b, string text)
        {
            b.Content = text;
            b.Visibility = string.IsNullOrEmpty(text) ? Visibility.Collapsed : Visibility.Visible;
        }

        T Find<T>(string name) where T : class { return (T)Window.FindName(name); }

        public static Stream Open(string name) { return Assembly.GetExecutingAssembly().GetManifestResourceStream(name); }

        static string Text(string name) { using (StreamReader r = new StreamReader(Open(name))) return r.ReadToEnd(); }

        // Windows can only use a font from a file, so the ones in this program are written to the temp folder.
        static string Fonts()
        {
            try
            {
                string dir = System.IO.Path.Combine(System.IO.Path.GetTempPath(), "TwistClip-fonts");
                Directory.CreateDirectory(dir);
                foreach (string name in Assembly.GetExecutingAssembly().GetManifestResourceNames())
                {
                    if (!name.EndsWith(".ttf")) continue;
                    string file = System.IO.Path.Combine(dir, name);
                    using (Stream from = Open(name))
                    {
                        if (File.Exists(file) && new FileInfo(file).Length == from.Length) continue;
                        using (FileStream to = File.Create(file)) from.CopyTo(to);
                    }
                }
                return dir.Replace('\\', '/');
            }
            catch { return null; }
        }

        [DllImport("dwmapi.dll")]
        static extern int DwmSetWindowAttribute(IntPtr window, int what, ref int value, int size);
    }
}
