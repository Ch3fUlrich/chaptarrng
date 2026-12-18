import { createSelector } from 'reselect';

function createBookSelector() {
  return createSelector(
    (state, { bookId }) => bookId == null ? undefined : String(bookId),
    (state) => state.books?.itemMap,
    (state) => state.books?.items,
    (state) => state.bookInfiniteScroll?.entities,
    (bookId, itemMap, allBooks, pagedBooks) => {
      if (bookId == null) {
        return undefined;
      }

      if (itemMap && Array.isArray(allBooks)) {
        const idx = itemMap[bookId];
        if (Number.isInteger(idx) && idx >= 0 && idx < allBooks.length) {
          return allBooks[idx];
        }
      }

      return pagedBooks?.[bookId];
    }
  );
}

export default createBookSelector;
