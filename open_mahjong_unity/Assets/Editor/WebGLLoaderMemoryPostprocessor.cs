using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using UnityEditor.Build;
using UnityEditor.Build.Reporting;

/// <summary>
/// Removes Unity's decoded-data copy from the generated WebGL loader.
/// The returned subarray keeps the one download buffer alive until MEMFS has
/// finished consuming it, but avoids holding the oversized buffer and a full
/// decoded copy at the same time.
/// </summary>
public sealed class WebGLLoaderMemoryPostprocessor : IPostprocessBuildWithReport
{
    private static readonly Regex DecodedCopy = new Regex(
        @"if\s*\(\s*h\s*<\s*l\s*\)\s*return\s+c\.slice\s*\(\s*0\s*,\s*h\s*\)\s*;",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    public int callbackOrder => 3000;

    public void OnPostprocessBuild(BuildReport report)
    {
        if (report.summary.platform != UnityEditor.BuildTarget.WebGL) return;

        string buildDirectory = Path.Combine(report.summary.outputPath, "Build");
        string[] loaders = Directory.Exists(buildDirectory)
            ? Directory.GetFiles(buildDirectory, "*.loader.js", SearchOption.TopDirectoryOnly)
            : Array.Empty<string>();

        if (loaders.Length != 1)
            throw new BuildFailedException($"WebGL loader patch expected one loader, found {loaders.Length} in {buildDirectory}.");

        string source = File.ReadAllText(loaders[0]);
        if (!source.Contains("createUnityInstance"))
            throw new BuildFailedException("WebGL loader is missing the createUnityInstance entry point.");

        // Minified identifiers differ across Unity versions and decompression modes.
        // Only optimize the known byte-buffer copy. Other slice calls can operate on strings.
        if (DecodedCopy.Matches(source).Count != 1)
        {
            UnityEngine.Debug.LogWarning("WebGL loader has no unique known decoded-data copy. Keeping Unity's original loader.");
            return;
        }

        string patched = DecodedCopy.Replace(source, "if(h<l)return c.subarray(0,h);");
        File.WriteAllText(loaders[0], patched, new UTF8Encoding(false));
    }
}
