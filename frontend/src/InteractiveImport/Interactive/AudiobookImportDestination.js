import PropTypes from 'prop-types';
import React from 'react';
import FormInputGroup from 'Components/Form/FormInputGroup';
import { inputTypes } from 'Helpers/Props';
import translate from 'Utilities/String/translate';

function AudiobookImportDestination({ value, onChange }) {
  return (
    <FormInputGroup
      type={inputTypes.PATH}
      name="destinationFolder"
      value={value}
      propagateValueOnChange={true}
      placeholder={translate('ui.manualImport.audiobookDestination')}
      helpText={translate('ui.manualImport.audiobookDestinationHelp')}
      onChange={onChange}
    />
  );
}

AudiobookImportDestination.propTypes = {
  value: PropTypes.string.isRequired,
  onChange: PropTypes.func.isRequired
};

export default AudiobookImportDestination;
