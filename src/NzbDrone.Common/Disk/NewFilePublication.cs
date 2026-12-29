using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

namespace NzbDrone.Common.Disk
{
    internal sealed class NewFilePublication : IDisposable
    {
        private readonly string _destination;
        private readonly string _temporary;
        private readonly Mutex _lease;

        public NewFilePublication(string destination, string identity)
        {
            _destination = destination;
            var key = OperatingSystem.IsWindows() ? identity.ToUpperInvariant() : identity;
            var id = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(key)));
            _temporary = Path.Combine(Path.GetDirectoryName(destination), $".chaptarr-import-{id}.partial~");
            _lease = new Mutex(false, $"chaptarr-import-{id}", new NamedWaitHandleOptions
            {
                CurrentSessionOnly = false,
                CurrentUserOnly = false
            });

            try
            {
                _lease.WaitOne();
            }
            catch (AbandonedMutexException)
            {
                // A killed importer can leave its copy behind. This process now owns the lease.
            }

            try
            {
                DeleteTemporary();
            }
            catch
            {
                Dispose();
                throw;
            }
        }

        public void Copy(IDiskProvider disk, string source, long size, bool tryClone)
        {
            try
            {
                if (!tryClone || !disk.TryCreateRefLink(source, _temporary))
                {
                    disk.CopyFile(source, _temporary);
                }

                var copied = disk.GetFileSize(_temporary);
                if (copied != size)
                {
                    throw new IOException($"Incomplete copy of '{source}'. Copied {copied} of {size} bytes.");
                }

                FlushCopy();
                if (!NoReplaceRename.Try(_temporary, _destination) && !disk.TryCreateHardLink(_temporary, _destination))
                {
                    throw new IOException($"Unable to publish '{_destination}' atomically without replacing a file.");
                }
            }
            finally
            {
                DeleteTemporary();
            }
        }

        private void DeleteTemporary()
        {
            if (OperatingSystem.IsWindows() && File.Exists(_temporary))
            {
                File.SetAttributes(_temporary, File.GetAttributes(_temporary) & ~FileAttributes.ReadOnly);
            }

            File.Delete(_temporary);
        }

        private void FlushCopy()
        {
            var access = OperatingSystem.IsWindows() ? FileAccess.ReadWrite : FileAccess.Read;
            var attributes = File.GetAttributes(_temporary);
            var readOnly = OperatingSystem.IsWindows() && attributes.HasFlag(FileAttributes.ReadOnly);
            if (readOnly)
            {
                File.SetAttributes(_temporary, attributes & ~FileAttributes.ReadOnly);
            }

            using var handle = File.OpenHandle(_temporary, FileMode.Open, access);
            RandomAccess.FlushToDisk(handle);
        }

        public void Dispose()
        {
            _lease.ReleaseMutex();
            _lease.Dispose();
        }
    }
}
