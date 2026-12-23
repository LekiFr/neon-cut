// © 2026 LekiFr – NEON CUT. Všechna práva vyhrazena. Viz LICENSE.
// NEON CUT launcher: starts the app (pythonw -m neoncut) in the project folder – its own window, no console, no browser.
// Missing libraries are installed by the app itself in a visible window (neoncut/__main__.py).
// Build (icon from launcher/ikona.py): C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe -codepage:65001 -target:winexe
//   -win32icon:launcher\neoncut.ico -out:"%USERPROFILE%\Desktop\NEON CUT.exe" -r:System.Windows.Forms.dll -r:System.Core.dll launcher\NeonCut.cs
// Version 5: the same with -define:V5 and -out:"%USERPROFILE%\Desktop\NEON CUT 5.exe"
using System;
using System.Reflection;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Windows.Forms;
[assembly: AssemblyTitle("NEON CUT")]
[assembly: AssemblyProduct("NEON CUT")]
[assembly: AssemblyCompany("LekiFr")]
[assembly: AssemblyCopyright("© 2026 LekiFr. Všechna práva vyhrazena.")]

class NeonCut {
#if V5
    const string Pkg = "neon5";
#else
    const string Pkg = "neoncut";
#endif
    static void Main() {
        string here = AppDomain.CurrentDomain.BaseDirectory;
        string own = Path.Combine(here, "python", "pythonw.exe");
        if (File.Exists(own) && File.Exists(Path.Combine(here, Pkg, "__main__.py"))) {   // installed by Setup: its own Python
            string models = Path.Combine(here, "data", "models");
            if (!Directory.Exists(models) || Directory.GetFiles(models, "gemma-4-*.gguf").Length == 0) {
#if V5
                if (MessageBox.Show("Chybí AI modely. Bez nich NEON CUT vybírá scény jen podle zvuku a slov a video bude horší.\n\n" +
                                    "Doplní je instalátor NEON CUT Setup, když ho spustíš znovu (je potřeba internet).\n\nSpustit i bez nich?",
                                    "NEON CUT – chybí modely", MessageBoxButtons.YesNo) == DialogResult.No) return;
#else
                MessageBox.Show("NEON CUT je nainstalovaný, ale chybí mu AI modely.\n\nSpusť instalátor NEON CUT Setup znovu – " +
                                "chybějící modely si stáhne sám (je potřeba internet). Nebo je zkopíruj do:\n\n" + Path.Combine(here, "data"), "NEON CUT – chybí modely");
                Process.Start("explorer.exe", "\"" + Path.Combine(here, "data") + "\"");
                return;
#endif
            }
            Process.Start(new ProcessStartInfo(own, "-m " + Pkg) { WorkingDirectory = here, UseShellExecute = false });
            return;
        }
        // the project folder "neon cut": on the desktop, next to this file, or tidied up into one of the folders on the desktop
        string desk = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        string dir = new[] { desk, here }.Concat(Directory.GetDirectories(desk)).Select(d => Path.Combine(d, "neon cut"))
            .FirstOrDefault(d => File.Exists(Path.Combine(d, Pkg, "__main__.py")));
        if (dir == null) {
            MessageBox.Show("Nenašel jsem složku „neon cut“ na ploše ani v žádné složce na ní.", "NEON CUT");
            return;
        }
        try {
            Process.Start(new ProcessStartInfo("pythonw.exe", "-m " + Pkg) { WorkingDirectory = dir, UseShellExecute = false });
        } catch (Win32Exception) {           // pythonw not on PATH: the old way with a console
            Process.Start(new ProcessStartInfo("cmd.exe", Pkg == "neoncut" ? "/c run.bat" : "/c python -m neon5 || pause") { WorkingDirectory = dir, UseShellExecute = true });
        }
    }
}
