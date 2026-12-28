using System;
using System.Data;

namespace NzbDrone.Core.Datastore
{
    public partial class BasicRepository<TModel>
    {
        protected void UpdateExistingInTransaction(TModel model, IDbConnection connection, IDbTransaction transaction)
        {
            EnsureWritable(model);
            if (model.Id <= 0 || UpdateFields(connection, transaction, model, GetUpdateProperties()) != 1)
            {
                throw new InvalidOperationException($"The existing {typeof(TModel).Name} row {model.Id} could not be updated.");
            }
        }
    }
}
