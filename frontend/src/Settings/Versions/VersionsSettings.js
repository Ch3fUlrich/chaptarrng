import PropTypes from 'prop-types';
import React, { Component } from 'react';
import { connect } from 'react-redux';
import { createSelector } from 'reselect';
import Alert from 'Components/Alert';
import FieldSet from 'Components/FieldSet';
import Form from 'Components/Form/Form';
import FormGroup from 'Components/Form/FormGroup';
import FormInputGroup from 'Components/Form/FormInputGroup';
import FormLabel from 'Components/Form/FormLabel';
import LoadingIndicator from 'Components/Loading/LoadingIndicator';
import PageContent from 'Components/Page/PageContent';
import PageContentBody from 'Components/Page/PageContentBody';
import { inputTypes, kinds, sizes } from 'Helpers/Props';
import SettingsToolbarConnector from 'Settings/SettingsToolbarConnector';
import { clearPendingChanges } from 'Store/Actions/baseActions';
import { fetchWantedVersions, saveWantedVersions, setWantedVersionsValue } from 'Store/Actions/settingsActions';
import createSettingsSectionSelector from 'Store/Selectors/createSettingsSectionSelector';
import translate from 'Utilities/String/translate';

const SECTION = 'wantedVersions';
const TAG_DELIMITERS = ['Tab', 'Enter', ','];

function createMapStateToProps() {
  return createSelector(
    createSettingsSectionSelector(SECTION),
    (sectionSettings) => sectionSettings
  );
}

const mapDispatchToProps = {
  dispatchFetch: fetchWantedVersions,
  dispatchSet: setWantedVersionsValue,
  dispatchSave: saveWantedVersions,
  dispatchClearPendingChanges: clearPendingChanges
};

class VersionsSettings extends Component {

  componentDidMount() {
    this.props.dispatchFetch();
  }

  componentWillUnmount() {
    this.props.dispatchClearPendingChanges({ section: 'settings.wantedVersions' });
  }

  onInputChange = ({ name, value }) => {
    this.props.dispatchSet({ name, value: Array.isArray(value) ? value.join(',') : value });
  };

  render() {
    const {
      isFetching,
      error,
      isSaving,
      saveError,
      settings,
      hasSettings,
      hasPendingChanges,
      dispatchSave
    } = this.props;

    return (
      <PageContent title={translate('ui.settings.versions.title')}>
        <SettingsToolbarConnector
          isSaving={isSaving}
          hasPendingChanges={hasPendingChanges}
          onSavePress={dispatchSave}
        />

        <PageContentBody>
          {isFetching && <LoadingIndicator />}

          {!isFetching && error &&
            <Alert kind={kinds.DANGER}>
              {translate('ui.settings.versions.loadFailed')}
            </Alert>
          }

          {hasSettings && !isFetching && !error &&
            <Form>
              {saveError &&
                <Alert kind={kinds.DANGER}>
                  {translate('ui.settings.versions.saveFailed')}
                </Alert>
              }
              <Alert kind={kinds.INFO}>
                {translate('ui.settings.versions.info')}
              </Alert>

              <FieldSet legend={translate('ui.settings.versions.languages')}>
                <FormGroup size={sizes.MEDIUM}>
                  <FormLabel>{translate('ui.settings.versions.languages')}</FormLabel>

                  <FormInputGroup
                    type={inputTypes.TEXT_TAG}
                    name="wantedVersionLanguages"
                    helpText={translate('ui.settings.versions.languagesHelp')}
                    placeholder="deu"
                    kind={kinds.SUCCESS}
                    delimiters={TAG_DELIMITERS}
                    onChange={this.onInputChange}
                    {...settings.wantedVersionLanguages}
                  />
                </FormGroup>
              </FieldSet>

              <FieldSet legend={translate('ui.settings.versions.formats')}>
                <FormGroup size={sizes.MEDIUM}>
                  <FormLabel>{translate('ui.settings.versions.ebookFormats')}</FormLabel>

                  <FormInputGroup
                    type={inputTypes.TEXT_TAG}
                    name="wantedVersionEbookFormats"
                    helpText={translate('ui.settings.versions.ebookFormatsHelp')}
                    placeholder="epub"
                    delimiters={TAG_DELIMITERS}
                    onChange={this.onInputChange}
                    {...settings.wantedVersionEbookFormats}
                  />
                </FormGroup>

                <FormGroup size={sizes.MEDIUM}>
                  <FormLabel>{translate('ui.settings.versions.audiobookFormats')}</FormLabel>

                  <FormInputGroup
                    type={inputTypes.TEXT_TAG}
                    name="wantedVersionAudiobookFormats"
                    helpText={translate('ui.settings.versions.audiobookFormatsHelp')}
                    placeholder="m4b"
                    delimiters={TAG_DELIMITERS}
                    onChange={this.onInputChange}
                    {...settings.wantedVersionAudiobookFormats}
                  />
                </FormGroup>
              </FieldSet>

              <FieldSet legend={translate('ui.settings.versions.automation')}>
                <FormGroup size={sizes.MEDIUM}>
                  <FormLabel>{translate('ui.settings.versions.fanOutOnMonitor')}</FormLabel>

                  <FormInputGroup
                    type={inputTypes.CHECK}
                    name="wantedVersionsFanOutOnMonitor"
                    helpText={translate('ui.settings.versions.fanOutOnMonitorHelp')}
                    onChange={this.onInputChange}
                    {...settings.wantedVersionsFanOutOnMonitor}
                  />
                </FormGroup>
              </FieldSet>
            </Form>
          }
        </PageContentBody>
      </PageContent>
    );
  }
}

VersionsSettings.propTypes = {
  isFetching: PropTypes.bool.isRequired,
  error: PropTypes.object,
  isSaving: PropTypes.bool.isRequired,
  saveError: PropTypes.object,
  hasPendingChanges: PropTypes.bool.isRequired,
  settings: PropTypes.object.isRequired,
  hasSettings: PropTypes.bool.isRequired,
  dispatchFetch: PropTypes.func.isRequired,
  dispatchSet: PropTypes.func.isRequired,
  dispatchSave: PropTypes.func.isRequired,
  dispatchClearPendingChanges: PropTypes.func.isRequired
};

export default connect(createMapStateToProps, mapDispatchToProps)(VersionsSettings);
