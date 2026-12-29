using System;
using System.IO;
using System.Linq;

namespace NzbDrone.Core.MediaFiles
{
    internal sealed partial class UpgradeJournal
    {
        public void RecordStaged(IncomingFile incoming)
        {
            var index = Array.IndexOf(_manifest.Incoming, incoming);
            var identity = UpgradeFileIdentity.Read(incoming.Temporary);
            if (incoming.Size <= 0 || identity.Size != (ulong)incoming.Size)
            {
                throw new IOException($"Incomplete upgrade transfer from '{incoming.Source}' to '{incoming.Temporary}'.");
            }

            _manifest.Incoming[index] = incoming with { Identity = identity };
        }

        public void Seal()
        {
            foreach (var file in _manifest.Incoming)
            {
                if (file.Size <= 0 || new FileInfo(file.Temporary).Length != file.Size)
                {
                    throw new IOException($"Incomplete upgrade transfer from '{file.Source}' to '{file.Temporary}'.");
                }

                using var handle = File.OpenHandle(file.Temporary, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
                RandomAccess.FlushToDisk(handle);
            }

            foreach (var file in _manifest.Incoming)
            {
                if (file.Identity == null)
                {
                    RecordStaged(file);
                }
                else
                {
                    RequireIdentity(file.Temporary, file.Identity);
                }
            }

            FlushFileDirectories(_manifest.Incoming.Select(file => file.Temporary));
            SetPhase(Phase.Ready);
        }
    }
}
