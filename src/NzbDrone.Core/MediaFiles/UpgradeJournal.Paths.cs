using System;
using System.IO;
using System.Linq;
using NzbDrone.Common.Extensions;
using NzbDrone.Common.Disk;
using IOPath = System.IO.Path;

namespace NzbDrone.Core.MediaFiles
{
    internal sealed partial class UpgradeJournal
    {
        internal static bool ContainsFilesUnder(string path, string folder)
        {
            var manifest = ReadManifest(path);
            return manifest.Incoming.Any(file => folder.IsParentPath(file.Final)) ||
                manifest.Old.Any(file => folder.IsParentPath(file.Original));
        }

        internal static string CanonicalPath(string path)
        {
            var absolute = IOPath.GetFullPath(path);
            var root = IOPath.GetPathRoot(absolute);
            var current = root;
            var components = absolute[root.Length..].Split(IOPath.DirectorySeparatorChar, StringSplitOptions.RemoveEmptyEntries);
            for (var i = 0; i < components.Length; i++)
            {
                current = IOPath.Combine(current, components[i]);
                if (i < components.Length - 1 && Directory.Exists(current))
                {
                    current = new DirectoryInfo(current).ResolveLinkTarget(returnFinalTarget: true)?.FullName ?? current;
                }
            }

            return current;
        }

        private static bool EntryExists(string path) =>
            File.Exists(path) || Directory.Exists(path) || new FileInfo(path).LinkTarget != null;

        private static void Move(string source, string destination)
        {
            if (!NoReplaceRename.TryLinux(source, destination))
            {
                File.Move(source, destination);
            }
        }
    }
}
