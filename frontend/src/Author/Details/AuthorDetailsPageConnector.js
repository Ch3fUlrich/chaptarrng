import { push } from 'connected-react-router';
import findIndex from 'lodash/findIndex';
import PropTypes from 'prop-types';
import React, { Component } from 'react';
import { connect } from 'react-redux';
import { createSelector } from 'reselect';
import LoadingIndicator from 'Components/Loading/LoadingIndicator';
import NotFound from 'Components/NotFound';
import PageContent from 'Components/Page/PageContent';
import PageContentBody from 'Components/Page/PageContentBody';
import { setSelectedMediaType } from 'Store/Actions/appActions';
import { fetchAuthor } from 'Store/Actions/authorActions';
import { setAuthorDetailsFilterValue } from 'Store/Actions/authorDetailsActions';
import getErrorMessage from 'Utilities/Object/getErrorMessage';
import translate from 'Utilities/String/translate';
import AuthorDetailsConnector from './AuthorDetailsConnector';
import styles from './AuthorDetails.css';

function createMapStateToProps() {
  return createSelector(
    (state, { match, location }) => ({ match, location }),
    (state) => state.authors,
    ({ match, location }, authors) => {
      const authorId = parseInt(match.params.id);
      const query = new URLSearchParams(location?.search || '');
      const mediaType = ['audiobook', 'ebook'].includes(query.get('mediaType')) ? query.get('mediaType') : null;
      const {
        isFetching,
        isPopulated,
        error,
        items
      } = authors;

      const authorIndex = findIndex(items, { id: authorId });

      if (authorIndex > -1) {
        return {
          isFetching,
          isPopulated,
          authorId,
          initialSelectedTabIndex: query.get('tab') === 'series' ? 1 : 0,
          focusSeriesId: query.get('seriesId'),
          mediaType
        };
      }

      return {
        isFetching,
        isPopulated,
        error,
        initialSelectedTabIndex: query.get('tab') === 'series' ? 1 : 0,
        focusSeriesId: query.get('seriesId'),
        mediaType
      };
    }
  );
}

const mapDispatchToProps = {
  push,
  fetchAuthor,
  setAuthorDetailsFilterValue,
  setSelectedMediaType
};

class AuthorDetailsPageConnector extends Component {

  //
  // Lifecycle

  componentDidMount() {
    const { authorId, isPopulated, mediaType } = this.props;

    this.props.setAuthorDetailsFilterValue('');
    if (mediaType) {
      this.props.setSelectedMediaType({ mediaType });
    }

    // If we have an authorId but authors aren't populated, fetch this specific author.
    // This supports deep-linking directly to the author details page.
    if (authorId && !isPopulated) {
      this.props.fetchAuthor({ id: authorId });
    }
  }

  componentDidUpdate(prevProps) {
    const { authorId, mediaType } = this.props;

    if (prevProps.mediaType !== mediaType && mediaType) {
      this.props.setSelectedMediaType({ mediaType });
    }

    if (!authorId) {
      this.props.push(`${window.Chaptarr.urlBase}/`);
      return;
    }

    // If the author ID changed, fetch the new author data
    if (prevProps.authorId !== authorId && authorId) {
      this.props.setAuthorDetailsFilterValue('');
      this.props.fetchAuthor({ id: authorId });
    }
  }

  //
  // Render

  render() {
    const {
      authorId,
      initialSelectedTabIndex,
      focusSeriesId,
      mediaType,
      isFetching,
      isPopulated,
      error
    } = this.props;

    if (isFetching && !isPopulated) {
      return (
        <PageContent title={translate('Loading')}>
          <PageContentBody>
            <LoadingIndicator />
          </PageContentBody>
        </PageContent>
      );
    }

    if (!isFetching && !!error) {
      return (
        <div className={styles.errorMessage}>
          {getErrorMessage(error, translate('ErrorPageAuthorUnavailable'))}
        </div>
      );
    }

    if (!authorId) {
      return (
        <NotFound
          message={translate('SorryThatAuthorCannotBeFound')}
        />
      );
    }

    return (
      <AuthorDetailsConnector
        key={authorId}
        id={authorId}
        initialSelectedTabIndex={initialSelectedTabIndex}
        focusSeriesId={focusSeriesId}
        mediaType={mediaType}
      />
    );
  }
}

AuthorDetailsPageConnector.propTypes = {
  authorId: PropTypes.number,
  initialSelectedTabIndex: PropTypes.number,
  focusSeriesId: PropTypes.string,
  mediaType: PropTypes.oneOf(['audiobook', 'ebook']),
  isFetching: PropTypes.bool.isRequired,
  isPopulated: PropTypes.bool.isRequired,
  error: PropTypes.object,
  match: PropTypes.shape({ params: PropTypes.shape({ id: PropTypes.string.isRequired }).isRequired }).isRequired,
  location: PropTypes.object,
  push: PropTypes.func.isRequired,
  fetchAuthor: PropTypes.func.isRequired,
  setAuthorDetailsFilterValue: PropTypes.func.isRequired,
  setSelectedMediaType: PropTypes.func.isRequired
};

export default connect(createMapStateToProps, mapDispatchToProps)(AuthorDetailsPageConnector);
