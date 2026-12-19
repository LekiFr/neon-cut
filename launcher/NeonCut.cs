// NEON CUT launcher: starts run.bat (installs what is missing, starts the app, opens the browser) in the project folder.
// Build (icon from launcher/ikona.py): C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe -target:winexe
//   -win32icon:launcher\neoncut.ico -out:"%USERPROFILE%\Desktop\NEON CUT.exe" -r:System.Windows.Forms.dll launcher\NeonCut.cs
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

class NeonCut {
    static void Main() {
        string dir = @"C:\Users\Honza\Desktop\neon cut";
        if (!File.Exists(Path.Combine(dir, "run.bat"))) {
            MessageBox.Show("Nenašel jsem NEON CUT ve složce:\n" + dir, "NEON CUT");
            return;
        }
        // full path: cmd may start elsewhere (AutoRun), "run.bat" alone was not found
        Process.Start(new ProcessStartInfo("cmd.exe", "/c \"\"" + Path.Combine(dir, "run.bat") + "\"\"") { WorkingDirectory = dir, UseShellExecute = true });
    }
}
