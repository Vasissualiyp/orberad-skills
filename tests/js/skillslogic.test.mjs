import assert from 'node:assert/strict';
import test from 'node:test';
import * as L from '../../src/orberad_skills/static/skillslogic.js';

const agentField = (o = {}) => ({
  id: 'spec',
  label: 'Planner',
  type: 'agent',
  help: '',
  kinds: ['claude', 'codex', 'opencode'],
  default: { kind: 'claude', model: 'opus' },
  choices: {
    claude: {
      models: [
        { id: 'opus', label: 'Opus (opus)' },
        { id: 'sonnet', label: 'Sonnet (sonnet)' },
      ],
      error: null,
    },
    codex: { models: [], error: null },
    opencode: { models: [{ id: 'demo/small', label: 'small' }], error: null },
  },
  ...o,
});
const field = (o = {}) => ({
  id: 'n',
  label: 'N',
  type: 'number',
  help: '',
  min: 0,
  max: 5,
  integer: true,
  default: 1,
  ...o,
});

test('sortSkills: has_settings first, then name case-insensitive', () => {
  const rows = [
    { name: 'zeta', has_settings: false },
    { name: 'Beta', has_settings: false },
    { name: 'alpha', has_settings: true },
    { name: 'Gamma', has_settings: true },
  ];
  assert.deepEqual(
    L.sortSkills(rows).map((r) => r.name),
    ['alpha', 'Gamma', 'Beta', 'zeta'],
  );
  assert.deepEqual(
    rows.map((r) => r.name),
    ['zeta', 'Beta', 'alpha', 'Gamma'],
  );
});

test('filterSkills: name and description, trimmed case-insensitive, q empty returns all sorted', () => {
  const rows = [
    { name: 'relay-build', description: 'Parallel BUILDER', has_settings: true },
    { name: 'alpha', description: 'something else', has_settings: false },
    { name: 'bench', description: 'relay-build helper', has_settings: false },
  ];
  assert.deepEqual(
    L.filterSkills(rows, '  RELAY ').map((r) => r.name),
    ['relay-build', 'bench'],
  );
  assert.deepEqual(
    L.filterSkills(rows, 'else').map((r) => r.name),
    ['alpha'],
  );
  assert.deepEqual(
    L.filterSkills(rows, '   ').map((r) => r.name),
    ['relay-build', 'alpha', 'bench'],
  );
});

test('same: deep equality independent of key order', () => {
  assert.equal(L.same({ kind: 'claude', model: 'opus' }, { model: 'opus', kind: 'claude' }), true);
  assert.equal(L.same({ a: [1, { x: 2, y: 3 }] }, { a: [1, { y: 3, x: 2 }] }), true);
  assert.equal(L.same({ a: 1 }, { a: 1, b: 2 }), false);
  assert.equal(L.same('1', 1), false);
  assert.equal(L.same(null, null), true);
});

test('initialForm / changedIds / isDirty / payload round trip', () => {
  const detail = {
    skill: { name: 'relay-build' },
    rev: 1,
    values: {
      spec: { kind: 'claude', model: 'opus' },
      merge: { kind: 'opencode', model: 'small' },
    },
  };
  const form = L.initialForm(detail);
  assert.equal(form.name, 'relay-build');
  assert.equal(form.rev, 1);
  assert.equal(L.isDirty(form), false);
  assert.deepEqual(L.changedIds(form), []);
  form.values.merge = { model: 'small', kind: 'codex' };
  assert.equal(L.isDirty(form), true);
  assert.deepEqual(L.changedIds(form), ['merge']);
  assert.deepEqual(L.payload(form), {
    values: { merge: { model: 'small', kind: 'codex' } },
    expect_rev: 1,
  });
  form.values.merge = { kind: 'opencode', model: 'small' };
  assert.equal(L.isDirty(form), false);
  detail.values.spec.model = 'changed';
  assert.equal(form.base.spec.model, 'opus', 'base is a clone');
});

test('differs', () => {
  const f = agentField();
  assert.equal(L.differs(f, { model: 'opus', kind: 'claude' }), false);
  assert.equal(L.differs(f, { kind: 'claude', model: 'sonnet' }), true);
});

test('setKind: keeps a suggested model, else the default, else the first suggestion, else empty', () => {
  const f = agentField();
  const kept = { kind: 'claude', model: 'sonnet' };
  assert.deepEqual(L.setKind(f, kept, 'claude'), kept);
  assert.deepEqual(L.setKind(f, { kind: 'codex', model: 'x' }, 'claude'), {
    kind: 'claude',
    model: 'opus',
  });
  assert.deepEqual(L.setKind(f, kept, 'opencode'), { kind: 'opencode', model: 'demo/small' });
  assert.deepEqual(L.setKind(f, kept, 'codex'), { kind: 'codex', model: '' });
});

test('modelSuggestions: ids, a missing kind and an error', () => {
  const f = agentField();
  assert.deepEqual(L.modelSuggestions(f, 'claude'), { ids: ['opus', 'sonnet'], error: null });
  assert.deepEqual(L.modelSuggestions({ type: 'agent' }, 'claude'), { ids: [], error: null });
  const broken = agentField({
    choices: { codex: { models: [], error: 'model list unavailable' } },
  });
  assert.equal(L.modelSuggestions(broken, 'codex').error, 'model list unavailable');
});

test('localCheck agent', () => {
  const f = agentField();
  assert.equal(L.localCheck(f, { kind: 'claude', model: ' ' }), 'model is required');
  assert.equal(
    L.localCheck(f, { kind: 'gpt', model: 'opus' }),
    'kind must be one of claude, codex, opencode',
  );
  assert.equal(L.localCheck(f, { kind: 'claude', model: 'any-name' }), '');
  assert.equal(L.localCheck(f, null), 'must be {kind, model}');
});

test('localCheck number, string, enum and bool', () => {
  const n = field();
  assert.equal(L.localCheck(n, 3), '');
  assert.equal(L.localCheck(n, 1.5), 'must be a whole number');
  assert.equal(L.localCheck(n, NaN), 'must be a number');
  assert.equal(L.localCheck(n, ''), 'must be a number');
  assert.equal(L.localCheck(n, 9), 'must be between 0 and 5');
  assert.equal(L.localCheck(field({ max: null }), -1), 'must be at least 0');
  assert.equal(L.localCheck(field({ min: null }), 9), 'must be at most 5');
  const s = { id: 's', type: 'string', max_len: 4, default: '' };
  assert.equal(L.localCheck(s, 'abcd'), '');
  assert.equal(L.localCheck(s, 'abcde'), 'too long');
  assert.equal(L.localCheck(s, 'a\nb'), 'control characters');
  const e = {
    id: 'e',
    type: 'enum',
    options: [
      { value: 'a', label: 'A' },
      { value: 2, label: 'Two' },
    ],
    default: 'a',
  };
  assert.equal(L.localCheck(e, 'a'), '');
  assert.equal(L.localCheck(e, 2), '');
  assert.equal(L.localCheck(e, 'b'), 'not one of the options');
  assert.equal(L.localCheck({ id: 'b', type: 'bool', default: false }, true), '');
  assert.equal(
    L.localCheck({ id: 'b', type: 'bool', default: false }, 'yes'),
    'must be true or false',
  );
});

test('fmtValue', () => {
  const f = agentField();
  assert.equal(L.fmtValue(f, { kind: 'claude', model: 'opus' }), 'claude · opus');
  assert.equal(L.fmtValue({ id: 'b', type: 'bool' }, true), 'on');
  assert.equal(L.fmtValue({ id: 'b', type: 'bool' }, false), 'off');
  assert.equal(
    L.fmtValue({ id: 'e', type: 'enum', options: [{ value: 2, label: 'Two' }] }, 2),
    'Two',
  );
  assert.equal(L.fmtValue({ id: 'n', type: 'number' }, 4), '4');
});

test('a project form posts its group and drops an override equal to the general value', () => {
  const small = { kind: 'opencode', model: 'small' },
    other = { kind: 'claude', model: 'sonnet' };
  const form = L.initialForm({
    skill: { name: 'relay-build' },
    rev: 2,
    group: 'g-x',
    values: { implement: other, merge: small },
    defaults: { implement: small, merge: small },
  });
  form.values.implement = { ...small };
  form.values.merge = other;
  assert.deepEqual(L.payload(form), {
    values: { implement: null, merge: other },
    expect_rev: 2,
    group: 'g-x',
  });
});

test('the general form drops a value equal to the schema default', () => {
  const form = L.initialForm({
    skill: { name: 'relay-build' },
    rev: 1,
    values: { n: 4 },
    fields: [field({ schema_default: 3 })],
  });
  form.values.n = 3;
  assert.deepEqual(L.payload(form), { values: { n: null }, expect_rev: 1 });
});

test('sourceOf follows the value in the form', () => {
  const detail = {
    values: { n: 2 },
    defaults: { n: 3 },
    source: { n: 'general' },
    fields: [field({ schema_default: 3 })],
  };
  const general = L.initialForm(detail);
  assert.equal(L.sourceOf(general, detail, 'n'), 'general');
  general.values.n = 3;
  assert.equal(L.sourceOf(general, detail, 'n'), 'default');
  const grouped = L.initialForm({ ...detail, group: 'g-x', values: { n: 2 }, defaults: { n: 2 } });
  assert.equal(L.sourceOf(grouped, detail, 'n'), 'general');
  grouped.values.n = 5;
  assert.equal(L.sourceOf(grouped, detail, 'n'), 'group');
});

test('groupOptions: general first, a dot on projects with their own values', () => {
  assert.deepEqual(
    L.groupOptions({
      groups: [
        { id: 'g-a', name: 'A', customized: true },
        { id: 'g-b', name: 'B' },
      ],
    }).map((o) => [o.value, o.label]),
    [
      ['', 'All projects (general)'],
      ['g-a', 'A •'],
      ['g-b', 'B'],
    ],
  );
});

test('routeFor and parseRoute round trip', () => {
  const route = L.routeFor('relay-build', 'g-demo.project');
  const query = Object.fromEntries(new URL(route, 'http://x').searchParams);
  assert.deepEqual(L.parseRoute({ query }), { name: 'relay-build', group: 'g-demo.project' });
  assert.equal(L.routeFor('', 'g-x'), '/app/x/skills');
  assert.deepEqual(L.parseRoute({ query: { group: 'g-x' } }), { name: '', group: '' });
  assert.deepEqual(L.parseRoute(undefined), { name: '', group: '' });
});
