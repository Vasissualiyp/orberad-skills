// The form of one opened skill: the project picker, a block per field and the action row.
import { h, select } from './dom.js';
import * as L from './skillslogic.js';

const clone = (v) => JSON.parse(JSON.stringify(v));

/**
 * `page` is {form, detail, saving(), changed(), redraw(), save(via), reset(), pickGroup(id)}.
 * @returns {{el: HTMLElement, refresh(): void}}
 */
export function renderForm(page) {
  const { form, detail } = page;
  const refs = [];
  const press = (label, kind, run) =>
    h('button', { type: 'button', class: kind, onclick: run, 'data-key': label }, label);
  const save = press('Save', 'btn primary', (e) => page.save(e.detail === 0 ? 'key' : 'click'));
  const revert = press('Revert', 'btn', () => {
    form.values = clone(form.base);
    form.errors = {};
    page.redraw();
  });
  const reset = detail.stored
    ? press(form.group ? 'Use general settings' : 'Reset to defaults', 'btn sk-danger', (e) =>
        page.reset(e.detail === 0 ? 'key' : 'click'),
      )
    : null;

  function refresh() {
    let broken = false;
    for (const ref of refs) broken = !ref() || broken;
    const idle = !page.saving() && !detail.stale;
    const dirty = L.isDirty(form);
    save.disabled = !idle || !dirty || broken;
    revert.disabled = page.saving() || !dirty;
    if (reset) reset.disabled = !idle;
  }

  const api = {
    set(id, value) {
      form.values[id] = value;
      delete form.errors[id];
      refresh();
    },
    redraw: page.redraw,
  };
  const notes = [];
  if (detail.invalid.length) {
    const text = `Some stored values no longer fit the schema and are not used: ${detail.invalid.join(', ')}`;
    notes.push(h('div', { class: 'sk-note' }, text));
  }
  if (detail.stale) {
    const when = new Date(detail.fetched_at).toLocaleString();
    const text = `${detail.hub} cannot be reached: showing its answer from ${when}; saving is off`;
    notes.push(h('div', { class: 'sk-note' }, text));
  }
  const fields = detail.fields.map((field) => fieldBlock(field, form, detail, api, refs));
  const el = h(
    'form',
    {
      class: 'sk-form',
      novalidate: true,
      onsubmit: (e) => e.preventDefault(),
      onkeydown: (e) => {
        if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
          e.preventDefault();
          if (!save.disabled) page.save('key');
        }
      },
    },
    detail.title && h('h2', { class: 'sk-title' }, detail.title),
    h('div', { class: 'sk-path' }, detail.skill.path),
    groupPicker(page),
    form.group &&
      h(
        'div',
        { class: 'sk-help' },
        'Only for agents working in this project. Fields you do not change follow the general settings.',
      ),
    notes,
    fields,
    h('div', { class: 'sk-actions' }, save, revert, reset),
  );
  refresh();
  return { el, refresh };
}

function groupPicker(page) {
  const { detail, form } = page;
  if (!detail.groups.length) return null;
  const picker = select(
    {
      'data-key': 'project',
      disabled: page.saving(),
      onchange: (e) => page.pickGroup(e.target.value),
    },
    L.groupOptions(detail),
    form.group,
  );
  return h('label', { class: 'sk-group' }, h('span', { class: 'sk-label' }, 'Project'), picker);
}

function fieldBlock(field, form, detail, api, refs) {
  const id = `sk-f-${field.id}`;
  const source = h('span', { class: 'pill sk-source' });
  const fallback = h('span', { class: 'sk-help' });
  const undo = h(
    'button',
    {
      type: 'button',
      class: 'btn quiet sk-undo',
      'aria-label': form.group ? 'Use the inherited value' : 'Use the default',
      title: form.group ? 'Use the inherited value' : 'Use the default',
      'data-key': `undo-${field.id}`,
      onclick: () => {
        form.values[field.id] = clone(field.default);
        delete form.errors[field.id];
        api.redraw();
      },
    },
    '↺',
  );
  const error = h('div', { class: 'field-error', role: 'alert' });
  refs.push(() => {
    const value = form.values[field.id];
    const message = L.localCheck(field, value);
    const changed = L.differs(field, value);
    const text = message || form.errors[field.id] || '';
    error.textContent = text;
    error.hidden = !text;
    source.textContent = L.sourceOf(form, detail, field.id);
    fallback.textContent = `${form.group ? 'general' : 'default'}: ${L.fmtValue(field, field.default)}`;
    fallback.hidden = !changed;
    undo.hidden = !changed;
    return !message;
  });
  return h(
    'div',
    { class: 'sk-field', 'data-field': field.id },
    h('label', { class: 'sk-label', for: id }, field.label),
    h('div', { class: 'sk-ctl' }, control(field, id, form.values[field.id], api)),
    field.help && h('div', { class: 'sk-help' }, field.help),
    h('div', { class: 'sk-defrow' }, source, fallback, undo),
    error,
  );
}

function control(field, id, value, api) {
  const key = { id, 'data-key': id };
  if (field.type === 'bool') {
    return h('input', {
      ...key,
      type: 'checkbox',
      checked: value,
      onchange: (e) => api.set(field.id, e.target.checked),
    });
  }
  if (field.type === 'number') {
    return h('input', {
      ...key,
      type: 'number',
      value,
      min: field.min,
      max: field.max,
      step: field.integer ? '1' : 'any',
      oninput: (e) => api.set(field.id, e.target.value === '' ? '' : Number(e.target.value)),
    });
  }
  if (field.type === 'string') {
    return h('input', {
      ...key,
      type: 'text',
      value,
      maxlength: field.max_len,
      oninput: (e) => api.set(field.id, e.target.value),
    });
  }
  if (field.type === 'enum') {
    const options = field.options.map((o, i) => ({ value: i, label: o.label }));
    const chosen = field.options.findIndex((o) => L.same(o.value, value));
    const attrs = {
      ...key,
      onchange: (e) => api.set(field.id, field.options[Number(e.target.value)].value),
    };
    return select(attrs, options, chosen);
  }
  return agentControl(field, id, value, api);
}

function agentControl(field, id, value, api) {
  let current = { ...value };
  const { ids, error } = L.modelSuggestions(field, current.kind);
  const kind = select(
    {
      'aria-label': `${field.label}: kind`,
      'data-key': `${id}-kind`,
      onchange: (e) => {
        api.set(field.id, L.setKind(field, current, e.target.value));
        api.redraw();
      },
    },
    field.kinds.map((k) => ({ value: k, label: k })),
    current.kind,
  );
  const list = `${id}-models`;
  const model = h('input', {
    id,
    'data-key': id,
    type: 'text',
    value: current.model,
    list,
    placeholder: 'model',
    'aria-label': `${field.label}: model`,
    autocomplete: 'off',
    spellcheck: 'false',
    oninput: (e) => {
      current = { ...current, model: e.target.value };
      api.set(field.id, current);
    },
  });
  return h(
    'div',
    { class: 'sk-agent-wrap' },
    h('div', { class: 'sk-agent' }, kind, model),
    h(
      'datalist',
      { id: list },
      ids.map((m) => h('option', { value: m })),
    ),
    error &&
      h('div', { class: 'sk-help' }, 'model list unavailable: any name is accepted unless denied'),
  );
}
