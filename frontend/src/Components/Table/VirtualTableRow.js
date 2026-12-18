import PropTypes from 'prop-types';
import React from 'react';
import styles from './VirtualTableRow.css';

const VirtualTableRow = React.forwardRef(function VirtualTableRow(props, ref) {
  const {
    className,
    children,
    style,
    ...otherProps
  } = props;

  return (
    <div
      className={className}
      ref={ref}
      style={style}
      {...otherProps}
    >
      {children}
    </div>
  );
});

VirtualTableRow.propTypes = {
  className: PropTypes.string.isRequired,
  style: PropTypes.object.isRequired,
  children: PropTypes.node
};

VirtualTableRow.defaultProps = {
  className: styles.row
};

export default VirtualTableRow;
