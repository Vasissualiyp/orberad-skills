// Pure rules for the Skills page: sorting, filtering, form state, local checks and the route.
// No DOM, no network, no clock.
export const SEARCH_MIN = 8; // the filter box shows above this many skills
const ROOT = '/app/x/skills';

const clone = (v) => (v == null ? v : JSON.parse(JSON.stringify(v)));

export function sortSkills(skills) {
  return (skills || []).slice().sort((a, b) => {
    const as = !!(a && a.has_settings),
      bs = !!(b && b.has_settings);
    if (as !== bs) return as ? -1 : 1;
    const an = String((a && a.name) || '').toLowerCase(),
      bn = String((b && b.name) || '').toLowerCase();
    return an.localeCompare(bn);
  });
}

export function filterSkills(skills, q) {
  const needle = String(q == null ? '' : q)
    .trim()
    .toLowerCase();
  if (!needle) return sortSkills(skills);
  return sortSkills(
    (skills || []).filter(
      (s) =>
        String((s && s.name) || '')
          .toLowerCase()
          .includes(needle) ||
        String((s && s.description) || '')
          .toLowerCase()
          .includes(needle),
    ),
  );
}

export function same(a, b) {
  if (a === b) return true;
  if (a == null || b == null) return false;
  if (typeof a !== typeof b) return false;
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    return a.every((x, i) => same(x, b[i]));
  }
  if (typeof a === 'object') {
    const ak = Object.keys(a),
      bk = Object.keys(b);
    if (ak.length !== bk.length) return false;
    return ak.every((k) => Object.prototype.hasOwnProperty.call(b, k) && same(a[k], b[k]));
  }
  return false;
}

export function initialForm(detail) {
  const values = clone((detail && detail.values) || {});
  const fields = (detail && detail.fields) || [];
  return {
    name: (detail && detail.skill && detail.skill.name) || '',
    rev: (detail && detail.rev) || 0,
    group: (detail && detail.group) || '',
    base: clone(values),
    values: clone(values),
    inherited: clone((detail && detail.defaults) || {}),
    schemaDefaults: Object.fromEntries(fields.map((f) => [f.id, clone(f.schema_default)])),
    errors: {},
  };
}

export function changedIds(form) {
  const base = (form && form.base) || {},
    values = (form && form.values) || {};
  return Object.keys(base).filter((id) => !same(values[id], base[id]));
}

export function isDirty(form) {
  return changedIds(form).length > 0;
}

export function differs(field, value) {
  return !same(field && field.default, value);
}

export function modelSuggestions(field, kind) {
  const c = field && field.choices && field.choices[kind];
  return { ids: ((c && c.models) || []).map((m) => m.id), error: (c && c.error) || null };
}

// The value of an agent field after its kind changed: the model stays when the new kind suggests
// it, else the field's default model of that kind, else the first suggestion.
export function setKind(field, value, kind) {
  const { ids } = modelSuggestions(field, kind);
  const model = (value && value.model) || '';
  if (ids.includes(model)) return { kind, model };
  const def = (field && field.default) || {};
  if (def.kind === kind) return { kind, model: def.model || '' };
  return { kind, model: ids[0] || '' };
}

export function localCheck(field, value) {
  const type = field && field.type;
  if (type === 'agent') {
    if (!value || typeof value !== 'object') return 'must be {kind, model}';
    if (!Array.isArray(field.kinds) || !field.kinds.includes(value.kind)) {
      return `kind must be one of ${(field.kinds || []).join(', ')}`;
    }
    return String(value.model == null ? '' : value.model).trim() ? '' : 'model is required';
  }
  if (type === 'number') {
    if (typeof value === 'boolean' || value == null || value === '') return 'must be a number';
    const n = Number(value);
    if (!Number.isFinite(n)) return 'must be a number';
    if (field.integer && !Number.isInteger(n)) return 'must be a whole number';
    const hasMin = field.min != null,
      hasMax = field.max != null;
    if (hasMin && hasMax && (n < field.min || n > field.max))
      return `must be between ${field.min} and ${field.max}`;
    if (hasMin && n < field.min) return `must be at least ${field.min}`;
    if (hasMax && n > field.max) return `must be at most ${field.max}`;
    return '';
  }
  if (type === 'string') {
    const s = value == null ? '' : String(value);
    const max = field.max_len != null ? field.max_len : 200;
    if (s.length > max) return 'too long';
    return [...s].some((c) => c < ' ') ? 'control characters' : '';
  }
  if (type === 'enum')
    return (field.options || []).some((o) => same(o.value, value)) ? '' : 'not one of the options';
  if (type === 'bool') return typeof value === 'boolean' ? '' : 'must be true or false';
  return '';
}

export function payload(form) {
  const values = {};
  // a value equal to what would be inherited is dropped (null) instead of stored
  const fallback = form.group ? form.inherited : form.schemaDefaults;
  for (const id of changedIds(form))
    values[id] = same(form.values[id], (fallback || {})[id]) ? null : form.values[id];
  return { values, expect_rev: form.rev, ...(form.group ? { group: form.group } : {}) };
}

// Where the value now in the form comes from: 'group', 'general' or 'default'.
export function sourceOf(form, detail, id) {
  const value = form.values[id];
  const stored = (detail && detail.source && detail.source[id]) || 'default';
  const untouched = same(value, form.base[id]);
  const isDefault = same(value, form.schemaDefaults[id]);
  if (form.group) {
    if (!same(value, form.inherited[id]) || (untouched && stored === 'group')) return 'group';
    return !isDefault || stored === 'general' ? 'general' : 'default';
  }
  return !isDefault || (untouched && stored === 'general') ? 'general' : 'default';
}

// The project picker's rows: the general settings first, then the groups; a dot marks a project
// with its own values.
export function groupOptions(detail) {
  return [
    { value: '', label: 'All projects (general)' },
    ...((detail && detail.groups) || []).map((g) => ({
      value: g.id,
      label: g.name + (g.customized ? ' •' : ''),
    })),
  ];
}

export function routeFor(name, group) {
  const query = new URLSearchParams();
  if (name) query.set('skill', name);
  if (name && group) query.set('group', group);
  const text = query.toString();
  return text ? `${ROOT}?${text}` : ROOT;
}

export function parseRoute(route) {
  const query = (route && route.query) || {};
  const name = query.skill || '';
  return { name, group: (name && query.group) || '' };
}

export function fmtValue(field, v) {
  const type = field && field.type;
  if (type === 'agent')
    return v && typeof v === 'object' ? `${v.kind || ''} · ${v.model || ''}` : String(v);
  if (type === 'bool') return v ? 'on' : 'off';
  if (type === 'enum') {
    const o = (field.options || []).find((x) => same(x.value, v));
    return o ? o.label : String(v);
  }
  return v == null ? '' : String(v);
}
