import React from 'react';
import translate from 'Utilities/String/translate';
import FilterBuilderRowValue from './FilterBuilderRowValue';

function ProtocolFilterBuilderRowValue(props) {
  const protocols = [
    { id: 'direct', name: 'Direct' },
    { id: 'soulseek', name: translate('ui.protocol.soulseek') },
    { id: 'torrent', name: 'Torrent' },
    { id: 'usenet', name: 'Usenet' }
  ];

  return (
    <FilterBuilderRowValue
      tagList={protocols}
      {...props}
    />
  );
}

export default ProtocolFilterBuilderRowValue;
