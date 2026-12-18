const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { transformSync } = require('@babel/core');

function loadModule(filePath, modules) {
  const { code } = transformSync(fs.readFileSync(filePath, 'utf8'), {
    filename: filePath,
    babelrc: false,
    configFile: false,
    presets: [
      ['@babel/preset-env', { targets: { node: 'current' }, modules: 'commonjs' }],
      '@babel/preset-react'
    ]
  });
  const module = { exports: {} };
  vm.runInNewContext(code, {
    module,
    exports: module.exports,
    require(name) {
      assert.ok(Object.hasOwn(modules, name), 'Unexpected module: ' + name);
      return modules[name];
    }
  }, { filename: filePath });
  return module.exports.default;
}

const bookSelector = loadModule(
  path.join(__dirname, '../../Store/Selectors/createBookSelector.js'),
  { reselect: require('reselect') }
);
const author = { authorName: 'Frank Herbert' };

test('edit dialog can read a book loaded by the paged Books index', () => {
  const filePath = path.join(__dirname, 'EditBookModalContentConnector.js');
  const mappedComponent = loadModule(filePath, {
    'lodash/pick': require('lodash/pick'),
    'prop-types': require('prop-types'),
    react: require('react'),
    'react-redux': {
      connect: (mapStateFactory) => (Component) => ({ mapStateFactory, Component })
    },
    reselect: require('reselect'),
    'Store/Actions/bookActions': { saveBook: () => {}, setBookValue: () => {} },
    'Store/Actions/editionActions': { fetchEditions: () => {}, saveEditions: () => {} },
    'Store/Selectors/createAuthorSelector': () => () => author,
    'Store/Selectors/createBookSelector': bookSelector,
    'Store/Selectors/selectSettings': () => ({
      settings: {
        monitored: { value: true },
        anyEditionOk: { value: false }
      }
    }),
    './EditBookModalContent': function EditBookModalContent() {}
  });
  const book = {
    id: 42,
    authorId: 7,
    title: 'Dune',
    mediaType: 'audiobook',
    monitored: true,
    anyEditionOk: false,
    statistics: { bookFileCount: 1 }
  };
  const state = {
    books: { isSaving: false, saveError: null, pendingChanges: {} },
    editions: { isFetching: false, isPopulated: true, error: null, items: [] },
    bookInfiniteScroll: { entities: { 42: book } }
  };
  const mapState = mappedComponent.mapStateFactory();

  const result = mapState(state, { bookId: book.id, mediaType: book.mediaType });

  assert.equal(result.title, 'Dune');
  assert.equal(result.authorName, 'Frank Herbert');
  assert.equal(result.mediaType, 'audiobook');
});

test('saving a paged book keeps its loaded fields in the request payload', () => {
  const getProviderState = loadModule(
    path.join(__dirname, '../../Utilities/State/getProviderState.js'),
    {
      'lodash/find': require('lodash/find'),
      'lodash/reduce': require('lodash/reduce'),
      'Utilities/State/getSectionState': (state, section) => state[section] || {}
    }
  );
  const book = { id: 42, title: 'Dune', mediaType: 'audiobook' };
  const state = {
    books: { items: [], pendingChanges: {} },
    bookInfiniteScroll: { entities: { 42: book } }
  };

  const result = getProviderState(
    { id: book.id, monitored: false },
    () => state,
    'books'
  );

  assert.equal(result.id, book.id);
  assert.equal(result.title, 'Dune');
  assert.equal(result.monitored, false);
});
