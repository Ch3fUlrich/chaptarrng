using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;

namespace NzbDrone.Common.Disk
{
    public static class NoReplaceRename
    {
        private const int CurrentDirectory = -100;
        private const uint RenameNoReplace = 1;

        internal static bool Try(string source, string destination)
        {
            if (!OperatingSystem.IsWindows())
            {
                return TryLinux(source, destination);
            }

            // No MOVEFILE_COPY_ALLOWED or MOVEFILE_REPLACE_EXISTING flags.
            if (MoveFileEx(source, destination, 0))
            {
                return true;
            }

            var error = Marshal.GetLastPInvokeError();
            return error switch
            {
                17 => false,
                80 or 183 => throw new DestinationAlreadyExistsException($"Cannot rename '{source}'. Destination '{destination}' already exists."),
                _ => throw new IOException($"Could not rename '{source}' to '{destination}'.", new Win32Exception(error))
            };
        }

        [DllImport("kernel32.dll", EntryPoint = "MoveFileExW", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool MoveFileEx(string source, string destination, uint flags);

        public static bool TryLinux(string source, string destination)
        {
            if (!OperatingSystem.IsLinux())
            {
                return false;
            }

            try
            {
                if (RenameAt2(CurrentDirectory, source, CurrentDirectory, destination, RenameNoReplace) == 0)
                {
                    return true;
                }

                var error = Marshal.GetLastPInvokeError();
                switch (error)
                {
                    case 17: // EEXIST
                    case 39: // ENOTEMPTY
                        throw new DestinationAlreadyExistsException($"Cannot rename '{source}'. Destination '{destination}' already exists.");
                    case 18: // EXDEV (caller handles a cross-mount transfer)
                    case 22: // EINVAL (filesystem does not support the flag)
                    case 38: // ENOSYS
                    case 95: // EOPNOTSUPP
                        return false;
                    default:
                        throw new IOException($"Could not rename '{source}' to '{destination}' without replacing a file.",
                            new Win32Exception(error));
                }
            }
            catch (EntryPointNotFoundException)
            {
                return false;
            }
        }

        [DllImport("libc", EntryPoint = "renameat2", SetLastError = true)]
        private static extern int RenameAt2(int oldDirectory, [MarshalAs(UnmanagedType.LPUTF8Str)] string source,
            int newDirectory, [MarshalAs(UnmanagedType.LPUTF8Str)] string destination, uint flags);
    }
}
