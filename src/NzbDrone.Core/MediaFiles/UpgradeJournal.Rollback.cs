using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using NzbDrone.Common;

namespace NzbDrone.Core.MediaFiles
{
    internal sealed partial class UpgradeJournal
    {
        private void RollBack(Phase state, Func<string, BookFile> getTrackedFile, bool recovering)
        {
            if (state == Phase.Committed)
            {
                throw new IOException("The committed upgrade has no matching database transaction.");
            }

            var backups = _manifest.Old.Where(old => EntryExists(old.Backup)).ToArray();
            var originals = _manifest.Old.ToDictionary(old => old.Original, PathEqualityComparer.Instance);
            var installed = new List<IncomingFile>();
            foreach (var file in _manifest.Incoming)
            {
                if (EntryExists(file.Temporary))
                {
                    if (recovering || state != Phase.Preparing)
                    {
                        RequireIdentity(file.Temporary, file.Identity);
                    }

                    RequireUntracked(file.Temporary, getTrackedFile);
                }

                if (state != Phase.Installing || !EntryExists(file.Final))
                {
                    continue;
                }

                originals.TryGetValue(file.Final, out var old);
                if (old?.Identity != null && !EntryExists(old.Backup) && old.Identity == UpgradeFileIdentity.Read(file.Final))
                {
                    // The original is already in place after a partially completed rollback.
                    continue;
                }

                if (EntryExists(file.Temporary))
                {
                    throw new IOException($"Both the staged and final paths exist for '{file.Final}'.");
                }

                RequireIdentity(file.Final, file.Identity);
                var tracked = TrackedFile.From(getTrackedFile?.Invoke(file.Final));
                if (tracked != null && (old?.Tracked != tracked || !EntryExists(old.Backup)))
                {
                    throw new IOException($"Upgrade file '{file.Final}' is tracked in the database.");
                }

                installed.Add(file);
            }

            if (recovering)
            {
                foreach (var file in installed.Concat(_manifest.Incoming.Where(file => EntryExists(file.Temporary))).Distinct())
                {
                    RequireIdentity(file.Source, file.SourceIdentity);
                }
            }

            if (state is Phase.Ready or Phase.Installing)
            {
                foreach (var old in _manifest.Old.Where(old => !EntryExists(old.Backup)))
                {
                    RequireIdentity(old.Original, old.Identity);
                }
            }

            var installedPaths = installed.Select(file => file.Final).ToHashSet(PathEqualityComparer.Instance);
            foreach (var old in backups)
            {
                RequireUntracked(old.Backup, getTrackedFile);
                RequireIdentity(old.Backup, old.Identity);
                var tracked = TrackedFile.From(getTrackedFile?.Invoke(old.Original));
                if (tracked != null && tracked != old.Tracked)
                {
                    throw new IOException($"Original upgrade path '{old.Original}' is now tracked by a different file.");
                }

                if (EntryExists(old.Original) && !installedPaths.Contains(old.Original))
                {
                    throw new IOException($"Original upgrade path '{old.Original}' is occupied.");
                }
            }

            foreach (var file in installed)
            {
                RequireIdentity(file.Final, file.Identity);
                Move(file.Final, file.Temporary);
            }

            foreach (var old in backups)
            {
                RequireIdentity(old.Backup, old.Identity);
                Move(old.Backup, old.Original);
            }

            if (state is Phase.Ready or Phase.Installing)
            {
                FlushFileDirectories(_manifest.Old.Select(old => old.Original).Concat(_manifest.Incoming.Select(file => file.Final)));
                SetPhase(Phase.Restored);
            }

            foreach (var file in _manifest.Incoming.Where(file => EntryExists(file.Temporary)))
            {
                if (recovering || state != Phase.Preparing)
                {
                    RequireIdentity(file.Temporary, file.Identity);
                }

                File.Delete(file.Temporary);
            }

            if (!recovering)
            {
                foreach (var old in _manifest.Old)
                {
                    UpgradeBackupRecovery.RemoveOriginalNameIfBackupGone(old.Backup);
                }
            }
        }

        private static void RequireIdentity(string path, UpgradeFileIdentity expected)
        {
            if (expected == null || UpgradeFileIdentity.Read(path) != expected)
            {
                throw new IOException($"Upgrade file '{path}' cannot be identified as the journal's file.");
            }
        }

        private static void RequireUntracked(string path, Func<string, BookFile> getTrackedFile)
        {
            if (getTrackedFile?.Invoke(path) != null)
            {
                throw new IOException($"Upgrade file '{path}' is tracked in the database.");
            }
        }
    }
}
