using System;
using System.IO;
using System.Runtime.InteropServices;

namespace NzbDrone.Core.MediaFiles
{
    internal sealed record UpgradeFileIdentity(uint DeviceMajor, uint DeviceMinor, ulong Inode,
        long BirthSeconds, uint BirthNanoseconds, long ModifiedSeconds, uint ModifiedNanoseconds, ulong Size)
    {
        public static UpgradeFileIdentity Read(string path)
        {
            const uint required = 0x0b41; // Type, mtime, inode, size and birth time.
            if (!OperatingSystem.IsLinux() || Stat(-100, path, 0x100, required, out var stat) != 0 ||
                (stat.Mask & required) != required || (stat.Mode & 0xf000) != 0x8000)
            {
                throw new IOException($"Cannot verify the identity of upgrade file '{path}'. A regular file on a filesystem with stable file IDs and birth times is required.");
            }

            return new UpgradeFileIdentity(stat.DeviceMajor, stat.DeviceMinor, stat.Inode, stat.BirthSeconds,
                stat.BirthNanoseconds, stat.ModifiedSeconds, stat.ModifiedNanoseconds, stat.Size);
        }

        public static bool IsSameFile(string first, string second)
        {
            try
            {
                return Read(first) == Read(second);
            }
            catch (IOException)
            {
                return false;
            }
        }

        // Linux statx has the same explicitly sized ABI on supported Linux architectures.
        [StructLayout(LayoutKind.Explicit, Size = 256)]
        private struct StatInfo
        {
            [FieldOffset(0)] public uint Mask;
            [FieldOffset(28)] public ushort Mode;
            [FieldOffset(32)] public ulong Inode;
            [FieldOffset(40)] public ulong Size;
            [FieldOffset(80)] public long BirthSeconds;
            [FieldOffset(88)] public uint BirthNanoseconds;
            [FieldOffset(112)] public long ModifiedSeconds;
            [FieldOffset(120)] public uint ModifiedNanoseconds;
            [FieldOffset(136)] public uint DeviceMajor;
            [FieldOffset(140)] public uint DeviceMinor;
        }

        [DllImport("libc", EntryPoint = "statx")]
        private static extern int Stat(int directory, [MarshalAs(UnmanagedType.LPUTF8Str)] string path,
            int flags, uint mask, out StatInfo info);
    }
}
