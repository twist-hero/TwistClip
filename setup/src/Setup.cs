// TwistClip-Setup.exe: one file with TwistClip, Python and ffmpeg inside.
//
//   /quiet            install without a window
//   /dir "<folder>"   install somewhere else
//   /links "<folder>" put the icons there instead (for tests)
//   /noregister       leave it out of Installed apps in Windows (for tests)
using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Windows;

namespace TwistClip
{
    static class Setup
    {
        static readonly Options options = new Options();
        static Shell shell;
        static volatile bool stop;
        static bool working;

        static Stream Package() { return Shell.Open("package.zip"); }

        [STAThread]
        static int Main(string[] args)
        {
            bool quiet = false;
            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i].ToLowerInvariant();
                if (a == "/quiet") quiet = true;
                if (a == "/noregister") options.Register = false;
                if (a == "/dir" && i + 1 < args.Length) options.Folder = args[++i];
                if (a == "/links" && i + 1 < args.Length) { options.Desktop = Path.Combine(args[++i], "Desktop"); options.Menu = Path.Combine(args[i], "Menu"); }
            }
            if (quiet)
            {
                try { Copy.Install(Package, options, delegate { }, delegate { return false; }); return 0; }
                catch (Exception e) { Console.Error.WriteLine(e.Message); return 1; }
            }
            Application app = new Application();
            shell = new Shell("TwistClip Setup");
            shell.Tick.Content = "Put TwistClip on my desktop";
            shell.MayClose = delegate
            {
                if (!working) return true;
                stop = true; // it closes by itself once the files are cleaned up
                shell.Say("Stopping", "Removing what was copied so far.", null, null, null);
                return false;
            };
            Welcome();
            app.Run(shell.Window);
            return 0;
        }

        static void Welcome()
        {
            string dir = Copy.Own(options.Folder);
            bool again = File.Exists(Path.Combine(dir, Copy.Marker));
            shell.Tick.Visibility = Visibility.Collapsed;
            shell.Progress(0, false);
            shell.Say(again ? "Install TwistClip again" : "Turn long videos into short clips",
                again ? "TwistClip is already on this computer. This puts in a fresh copy. Your projects and settings stay."
                      : "Everything TwistClip needs is in this file. It is free and opens in your browser.",
                "Install", again ? null : "Change folder",
                "Goes in " + dir + "\nBy installing, you agree to the terms at twistclip.site/terms");
            shell.OnMain = Begin;
            shell.OnQuiet = delegate
            {
                using (System.Windows.Forms.FolderBrowserDialog d = new System.Windows.Forms.FolderBrowserDialog())
                {
                    d.Description = "Where should TwistClip go?";
                    if (d.ShowDialog() == System.Windows.Forms.DialogResult.OK) { options.Folder = Path.Combine(d.SelectedPath, "TwistClip"); Welcome(); }
                }
            };
        }

        static void Begin()
        {
            working = true; stop = false;
            shell.Say("Installing", "Getting ready", null, "Cancel", null);
            shell.OnQuiet = delegate { stop = true; shell.Say("Stopping", "Removing what was copied so far.", null, null, null); };
            Thread t = new Thread(delegate()
            {
                Exception failed = null;
                try { Copy.Install(Package, options, Tell, delegate { return stop; }); }
                catch (Exception e) { failed = e; }
                shell.Window.Dispatcher.BeginInvoke(new Action(delegate { Ended(failed); }));
            });
            t.IsBackground = true;
            t.Start();
        }

        static void Tell(double part, string text)
        {
            shell.Window.Dispatcher.BeginInvoke(new Action(delegate
            {
                if (stop) return;
                shell.Progress(part, true);
                shell.Detail(text);
            }));
        }

        static void Ended(Exception failed)
        {
            working = false;
            if (failed is OperationCanceledException) { shell.Window.Close(); return; }
            if (failed != null)
            {
                shell.Progress(0, false);
                shell.Say("It did not install", failed is Trouble ? failed.Message : "Windows said: " + failed.Message, "Try again", "Close", "Nothing was changed on this computer.");
                shell.OnMain = Welcome;
                shell.OnQuiet = delegate { shell.Window.Close(); };
                return;
            }
            shell.Progress(1, true);
            shell.Tick.Visibility = Visibility.Visible;
            shell.Say("TwistClip is ready", "New versions arrive by themselves when you open it. You can delete this setup file now.", "Open TwistClip", "Close", null);
            shell.OnMain = delegate { Icon(); Open(); shell.Window.Close(); };
            shell.OnQuiet = delegate { Icon(); shell.Window.Close(); };
        }

        static void Icon() { try { Copy.DesktopIcon(options, shell.Tick.IsChecked == true); } catch { } }

        static void Open()
        {
            string dir = Copy.Own(options.Folder);
            try { Process.Start(new ProcessStartInfo(Path.Combine(dir, Copy.Program)) { WorkingDirectory = dir, UseShellExecute = false }); }
            catch (Exception e) { MessageBox.Show("TwistClip is installed, but Windows did not open it: " + e.Message, "TwistClip"); }
        }
    }
}
