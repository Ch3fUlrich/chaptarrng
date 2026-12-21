namespace Chaptarr.Api.V1.Books
{
    public class WantedVersionRejectionResource
    {
        public string Reason { get; set; }
        public string Message { get; set; }
        public int BookId { get; set; }
        public string MediaType { get; set; }
        public string Language { get; set; }
    }
}
