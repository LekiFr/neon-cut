// © 2026 LekiFr – NEON CUT. Všechna práva vyhrazena. Viz LICENSE.
// NEON CUT launcher: starts the app (pythonw -m neoncut) in the project folder – its own window, no console, no browser.
// Missing libraries are installed by the app itself in a visible window (neoncut/__main__.py).
// Build (icon from launcher/ikona.py): C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe -codepage:65001 -target:winexe
//   -win32icon:launcher\neoncut.ico -out:"%USERPROFILE%\Desktop\NEON CUT.exe" -r:System.Windows.Forms.dll launcher\NeonCut.cs
using System;
using System.Reflection;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;
[assembly: AssemblyTitle("NEON CUT")]
[assembly: AssemblyProduct("NEON CUT")]
[assembly: AssemblyCompany("LekiFr")]
[assembly: AssemblyCopyright("© 2026 LekiFr. Všechna práva vyhrazena.")]

class NeonCut {
    static void Main() {
        string here = AppDomain.CurrentDomain.BaseDirectory;
        string own = Path.Combine(here, "python", "pythonw.exe");
        if (File.Exists(own) && File.Exists(Path.Combine(here, "neoncut", "__main__.py"))) {   // installed by Setup: its own Python
            if (Directory.GetFiles(Path.Combine(here, "data", "models"), "gemma-4-*.gguf").Length == 0) {
                MessageBox.Show("NEON CUT je nainstalovaný, ale chybí mu AI modely.\n\nSpusť instalátor NEON CUT Setup znovu – " +
                                "chybějící modely si stáhne sám (je potřeba internet). Nebo je zkopíruj do:\n\n" + Path.Combine(here, "data"), "NEON CUT – chybí modely");
                Process.Start("explorer.exe", "\"" + Path.Combine(here, "data") + "\"");
                return;
            }
            Process.Start(new ProcessStartInfo(own, "-m neoncut") { WorkingDirectory = here, UseShellExecute = false });
            return;
        }
        string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "neon cut");   // the same on every PC: Desktop\neon cut
        if (!File.Exists(Path.Combine(dir, "neoncut", "__main__.py"))) {
            MessageBox.Show("Nenašel jsem NEON CUT ve složce:\n" + dir, "NEON CUT");
            return;
        }
        try {
            Process.Start(new ProcessStartInfo("pythonw.exe", "-m neoncut") { WorkingDirectory = dir, UseShellExecute = false });
        } catch (Win32Exception) {           // pythonw not on PATH: the old way with a console
            Process.Start(new ProcessStartInfo("cmd.exe", "/c \"\"" + Path.Combine(dir, "run.bat") + "\"\"") { WorkingDirectory = dir, UseShellExecute = true });
        }
    }
}
