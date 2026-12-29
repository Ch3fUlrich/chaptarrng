using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;

namespace NzbDrone.Core.MediaFiles
{
    internal static class UpgradeJournalDurability
    {
        public static void FlushDirectory(string folder)
        {
            if (!OperatingSystem.IsLinux())
            {
                return;
            }

            var handle = Open(folder, 0);
            if (handle < 0)
            {
                throw Error(folder, Marshal.GetLastPInvokeError());
            }

            try
            {
                if (Sync(handle) != 0)
                {
                    var error = Marshal.GetLastPInvokeError();
                    if (error is not (22 or 95)) // Some mounts do not implement directory fsync.
                    {
                        throw Error(folder, error);
                    }
                }
            }
            finally
            {
                Close(handle);
            }
        }

        private static IOException Error(string folder, int error) =>
            new($"Cannot flush the upgrade directory '{folder}'.", new Win32Exception(error));

        [DllImport("libc", EntryPoint = "open", SetLastError = true)]
        private static extern int Open([MarshalAs(UnmanagedType.LPUTF8Str)] string path, int flags);

        [DllImport("libc", EntryPoint = "fsync", SetLastError = true)]
        private static extern int Sync(int file);

        [DllImport("libc", EntryPoint = "close")]
        private static extern int Close(int file);
    }
}
