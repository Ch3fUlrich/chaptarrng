function getSeriesFocusState(series, currentState, focusSeriesId) {
  if (!Array.isArray(series) || !focusSeriesId) {
    return null;
  }

  const focusId = String(focusSeriesId);
  const focusedSeries = series.find((item) =>
    String(item.id) === focusId || String(item.localSeriesId) === focusId
  );

  if (!focusedSeries) {
    return null;
  }

  const currentExpandedState = currentState.expandedState || {};
  const expandedState = { ...currentExpandedState };

  series.forEach((item) => {
    if (!Object.prototype.hasOwnProperty.call(expandedState, item.id)) {
      expandedState[item.id] = false;
    }
  });
  expandedState[focusedSeries.id] = true;

  const allExpanded = series.length > 0 && series.every((item) => expandedState[item.id]);
  const allCollapsed = series.length > 0 && series.every((item) => !expandedState[item.id]);
  const expandedStateChanged = Object.keys(expandedState).length !== Object.keys(currentExpandedState).length ||
    series.some((item) => expandedState[item.id] !== currentExpandedState[item.id]);

  if (!expandedStateChanged &&
      currentState.allExpanded === allExpanded &&
      currentState.allCollapsed === allCollapsed) {
    return null;
  }

  return { expandedState, allExpanded, allCollapsed };
}

export default getSeriesFocusState;
