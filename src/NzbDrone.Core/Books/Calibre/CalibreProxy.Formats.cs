using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using NzbDrone.Core.MediaFiles;

namespace NzbDrone.Core.Books.Calibre
{
    public partial class CalibreProxy
    {
        private void AddFormat(BookFile file, CalibreSettings settings)
        {
            var format = Path.GetExtension(file.Path);
            var existingFormats = GetBookData(file.CalibreId, settings)?.Input_formats;
            if (existingFormats == null || existingFormats.Contains(format.TrimStart('.'), StringComparer.OrdinalIgnoreCase))
            {
                throw new CalibreException($"Cannot add '{format}' to Calibre record {file.CalibreId}: the format already exists or could not be verified.");
            }

            var bookData = Convert.ToBase64String(File.ReadAllBytes(file.Path));

            var payload = new CalibreChangesPayload
            {
                LoadedBookIds = new List<int> { file.CalibreId },
                Changes = new CalibreChanges
                {
                    AddedFormats = new List<CalibreAddFormat>
                    {
                        new CalibreAddFormat
                        {
                            Ext = format,
                            Data = bookData
                        }
                    }
                }
            };

            ExecuteSetFields(file.CalibreId, payload, settings);
        }
    }
}
