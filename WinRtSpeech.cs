using System;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Speech.Recognition;
using System.Text;
using System.Threading;
using Microsoft.Win32;

class VoiceSpeechHelper
{
    static readonly object FileLock = new object();
    static readonly UTF8Encoding Utf8 = new UTF8Encoding(false);
    static string outFile = "";
    static string lastPartial = "";
    static double lastPartialConfidence = 0;
    static string lastLevelLine = "";
    static DateTime lastLevelAt = DateTime.MinValue;

    [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
    class MMDeviceEnumeratorComObject { }

    [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMMDeviceEnumerator
    {
        int EnumAudioEndpoints(int dataFlow, int stateMask, out IntPtr devices);
        int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice device);
    }

    [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMMDevice
    {
        int Activate(ref Guid iid, int clsCtx, IntPtr activationParams, out IntPtr iface);
        int OpenPropertyStore(int access, out IntPtr store);
        int GetId(out IntPtr id);
        int GetState(out int state);
    }

    static string Clean(string text)
    {
        return (text ?? "").Replace("\r", " ").Replace("\n", " ").Trim();
    }

    static void WriteLine(string line)
    {
        lock (FileLock)
        {
            File.AppendAllText(outFile, Clean(line) + "\n", Utf8);
        }
    }

    static void WriteError(string message)
    {
        WriteLine("__VOICE_ERROR__" + message);
    }

    static string DefaultCaptureName()
    {
        try
        {
            var enumerator = (IMMDeviceEnumerator)(new MMDeviceEnumeratorComObject());
            IMMDevice device;
            int hr = enumerator.GetDefaultAudioEndpoint(1, 0, out device);
            if (hr != 0 || device == null) return "";
            IntPtr pid;
            hr = device.GetId(out pid);
            if (hr != 0 || pid == IntPtr.Zero) return "";
            string id = Marshal.PtrToStringUni(pid) ?? "";
            Marshal.FreeCoTaskMem(pid);
            int brace = id.LastIndexOf('{');
            if (brace < 0) return id;
            string guid = id.Substring(brace).ToLowerInvariant();
            string keyPath = @"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Capture\" + guid + @"\Properties";
            using (var key = Registry.LocalMachine.OpenSubKey(keyPath))
            {
                if (key != null)
                {
                    object v = key.GetValue("{a45c254e-df1c-4efd-8020-67d146a850e0},2");
                    if (v == null) v = key.GetValue("{a45c254e-df1c-4efd-8020-67d146a850e0},14");
                    if (v != null) return Clean(Convert.ToString(v));
                }
            }
            return guid;
        }
        catch
        {
            return "";
        }
    }

    static string PickCulture(string wanted)
    {
        string want = (wanted ?? "").Trim();
        if (want.Length == 0) want = "zh-CN";
        foreach (var r in SpeechRecognitionEngine.InstalledRecognizers())
        {
            if (string.Equals(r.Culture.Name, want, StringComparison.OrdinalIgnoreCase))
                return r.Culture.Name;
        }
        string lang = want.Split('-')[0];
        foreach (var r in SpeechRecognitionEngine.InstalledRecognizers())
        {
            if (string.Equals(r.Culture.TwoLetterISOLanguageName, lang, StringComparison.OrdinalIgnoreCase))
                return r.Culture.Name;
        }
        return "";
    }

    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length < 2)
        {
            Console.Error.WriteLine("usage: WinRtSpeech <out_file> <stop_file> [culture] [--wav <audio.wav>]");
            return 2;
        }
        outFile = args[0];
        string stopFile = args[1];
        string culture = args.Length >= 3 ? args[2] : "zh-CN";
        string wavFile = "";
        for (int i = 3; i + 1 < args.Length; i++)
        {
            if (args[i] == "--wav") wavFile = args[i + 1];
        }
        SpeechRecognitionEngine rec = null;
        var completed = new ManualResetEventSlim(false);
        bool stopping = false;
        try
        {
            File.WriteAllText(outFile, "", Utf8);
            string deviceName = wavFile.Length > 0 ? "测试音频" : DefaultCaptureName();
            if (!string.IsNullOrEmpty(deviceName)) WriteLine("__VOICE_DEVICE__" + deviceName);
            string actual = PickCulture(culture);
            if (actual.Length == 0)
            {
                WriteError("no_culture:" + culture);
                return 3;
            }
            rec = new SpeechRecognitionEngine(new CultureInfo(actual));
            rec.LoadGrammar(new DictationGrammar());
            if (wavFile.Length > 0)
                rec.SetInputToWaveFile(wavFile);
            else
                rec.SetInputToDefaultAudioDevice();
            rec.InitialSilenceTimeout = TimeSpan.FromSeconds(15);
            rec.BabbleTimeout = TimeSpan.FromSeconds(15);
            rec.EndSilenceTimeout = TimeSpan.FromMilliseconds(650);
            rec.MaxAlternates = 1;

            rec.SpeechHypothesized += delegate(object s, SpeechHypothesizedEventArgs e)
            {
                try
                {
                    string t = Clean(e.Result != null ? e.Result.Text : "");
                    double conf = e.Result != null ? e.Result.Confidence : 0;
                    if (t.Length > 0 && conf >= 0.05 && t != lastPartial)
                    {
                        lastPartial = t;
                        lastPartialConfidence = conf;
                        WriteLine("__VOICE_PARTIAL__" + t);
                    }
                }
                catch { }
            };
            rec.SpeechRecognized += delegate(object s, SpeechRecognizedEventArgs e)
            {
                try
                {
                    string t = Clean(e.Result != null ? e.Result.Text : "");
                    double conf = e.Result != null ? e.Result.Confidence : 0;
                    if (t.Length > 0 && conf >= 0.08)
                    {
                        lastPartial = "";
                        lastPartialConfidence = 0;
                        WriteLine("__VOICE_FINAL__" + t);
                    }
                }
                catch { }
            };
            rec.AudioLevelUpdated += delegate(object s, AudioLevelUpdatedEventArgs e)
            {
                try
                {
                    int lv = Math.Max(0, Math.Min(100, e.AudioLevel));
                    string line = "__VOICE_LEVEL__" + lv;
                    DateTime now = DateTime.UtcNow;
                    if (line != lastLevelLine && (now - lastLevelAt).TotalMilliseconds >= 70)
                    {
                        lastLevelLine = line;
                        lastLevelAt = now;
                        WriteLine(line);
                    }
                }
                catch { }
            };
            rec.RecognizeCompleted += delegate(object s, RecognizeCompletedEventArgs e)
            {
                try
                {
                    if (e.Error != null)
                    {
                        WriteError("recognize:" + e.Error.Message);
                        completed.Set();
                        return;
                    }
                    if (stopping || wavFile.Length > 0 || File.Exists(stopFile))
                    {
                        completed.Set();
                        return;
                    }
                    lastPartial = "";
                    lastPartialConfidence = 0;
                    try { rec.RecognizeAsync(RecognizeMode.Multiple); } catch (Exception ex) { WriteError("restart:" + ex.Message); completed.Set(); }
                }
                catch { }
            };

            rec.RecognizeAsync(RecognizeMode.Multiple);
            WriteLine("__VOICE_READY__" + actual);
            if (wavFile.Length == 0)
            {
                while (!File.Exists(stopFile))
                {
                    Thread.Sleep(55);
                }
                stopping = true;
                try { rec.RecognizeAsyncStop(); } catch { }
                var sw = System.Diagnostics.Stopwatch.StartNew();
                while (!completed.IsSet && sw.ElapsedMilliseconds < 1600)
                {
                    Thread.Sleep(30);
                }
                if (!completed.IsSet)
                {
                    try { rec.RecognizeAsyncCancel(); } catch { }
                    Thread.Sleep(120);
                }
            }
            else
            {
                // 测试音频：等待识别完成或停止文件出现
                while (!completed.IsSet && !File.Exists(stopFile))
                {
                    Thread.Sleep(30);
                }
            }
            stopping = true;
            if (!string.IsNullOrEmpty(lastPartial))
            {
                bool trustworthy = lastPartialConfidence >= 0.12 || (lastPartial.Length >= 2 && lastPartialConfidence >= 0.06);
                if (trustworthy) WriteLine("__VOICE_FINAL__" + lastPartial);
                lastPartial = "";
                lastPartialConfidence = 0;
            }
            WriteLine("__VOICE_DONE__");
            return 0;
        }
        catch (Exception ex)
        {
            WriteError(ex.GetType().Name + ": " + ex.Message);
            return 1;
        }
        finally
        {
            try { if (rec != null) rec.Dispose(); } catch { }
        }
    }
}
