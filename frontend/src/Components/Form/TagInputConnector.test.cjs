const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { transformSync } = require('@babel/core');

const propType = () => propType;
propType.isRequired = propType;
propType.arrayOf = () => propType;
const PropTypes = new Proxy({}, { get: () => propType });

class Component {
  constructor(props, context) {
    this.props = props;
    this.context = context;
  }
}

const React = {
  Component,
  createElement(type, props, ...children) {
    return { type, props: { ...props, children: children.length === 1 ? children[0] : children } };
  }
};

function createSelector(...args) {
  const result = args.pop();
  return (state, props) => result(...args.map((selector) => selector(state, props)));
}

function loadConnector() {
  const filePath = path.join(__dirname, 'TagInputConnector.js');
  const { code } = transformSync(fs.readFileSync(filePath, 'utf8'), {
    filename: filePath,
    babelrc: false,
    configFile: false,
    presets: [['@babel/preset-env', { targets: { node: 'current' }, modules: 'commonjs' }], '@babel/preset-react']
  });
  const modules = new Map([
    ['lodash/filter', { __esModule: true, default: require('lodash/filter') }],
    ['lodash/find', { __esModule: true, default: require('lodash/find') }],
    ['lodash/indexOf', { __esModule: true, default: require('lodash/indexOf') }],
    ['lodash/sortBy', { __esModule: true, default: require('lodash/sortBy') }],
    ['prop-types', { __esModule: true, default: PropTypes }],
    ['react', { __esModule: true, default: React, Component }],
    ['react-redux', {
      connect: (mapStateToProps) => (component) => ({
        mapStateToProps,
        WrappedComponent: component
      })
    }],
    ['reselect', { createSelector }],
    ['Store/Actions/tagActions', { addTag() {} }],
    ['Store/Selectors/createTagsSelector', { __esModule: true, default: () => (state) => state.tagList }],
    ['./TagInput', { __esModule: true, default: 'TagInput' }]
  ]);
  const sandbox = {
    exports: {},
    require(moduleName) {
      return modules.get(moduleName) || { __esModule: true, default: moduleName };
    }
  };

  vm.runInNewContext(code, sandbox, { filename: filePath });
  return sandbox.exports.default;
}

test('a null value produces an empty controlled tag list instead of throwing', () => {
  const Connected = loadConnector();
  const TagInputConnector = Connected.WrappedComponent;
  const mapStateToProps = Connected.mapStateToProps();
  const props = mapStateToProps({ tagList: [{ id: 1, label: 'One' }] }, { value: null });

  assert.deepEqual(Array.from(props.tags), []);
  assert.equal(props.tagList[0].id, 1);

  const changes = [];
  const connector = new TagInputConnector({
    name: 'tags',
    value: null,
    allTags: [],
    onChange(change) {
      changes.push(change);
    }
  });

  connector.onTagAdd({ id: 7 });
  assert.deepEqual(JSON.parse(JSON.stringify(changes)), [{ name: 'tags', value: [7] }]);
  assert.deepEqual(Array.from(connector.render().props.value), []);
});
