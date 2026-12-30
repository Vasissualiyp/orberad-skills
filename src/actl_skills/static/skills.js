// The Skills page: the list of skills, one of them opened in place with its settings form.
import { h } from './dom.js';
import { renderForm } from './form.js';
import * as L from './skillslogic.js';

const API = '/api/x/skills';
const skillPath = (name) => `${API}/skill/${encodeURIComponent(name)}`;

export function createSkillsPage(el, initial, api) {
  const { sdk } = api;
  const head = h('p', { class: 'sk-head-line', role: 'status' });
  const warning = h('div', { class: 'sk-note' });
  const search = h('input', {
    class: 'sk-search',
    type: 'search',
    placeholder: 'Filter skills',
    'aria-label': 'Filter skills',
    oninput: () => drawList(),
  });
  const list = h('div', { class: 'sk-list' });
  const root = h('div', { class: 'sk', onkeydown: escape }, head, warning, search, list);
  warning.hidden = search.hidden = true;
  el.append(root);

  const view = {
    data: null,
    failure: '',
    ...L.parseRoute(initial && initial.route),
    detail: null,
    form: null,
    error: '',
    saving: false,
  };
  let current = null; // the drawn form
  let listTurn = 0;
  let detailTurn = 0;
  let destroyed = false;

  const toast = (text, tone) => sdk.ui.toast(text, tone ? { tone } : {});
  const reason = (error) =>
    error.status === 403 ? "Skills are the owner's." : `Cannot load: ${error.message}`;
  const dirty = () => Boolean(view.form) && L.isDirty(view.form);
  const discard = () =>
    sdk.ui.confirm({
      title: 'Discard the changes?',
      body: 'They are not saved.',
      confirmLabel: 'Discard',
      danger: true,
    });

  async function loadList() {
    const turn = ++listTurn;
    try {
      const data = await sdk.api.get(`${API}/list`);
      if (destroyed || turn !== listTurn) return;
      view.data = data;
      view.failure = '';
      if (view.name && !known(view.name)) select('', '');
      else if (view.name && !view.detail) loadDetail(); // a route may name a skill that is not there
    } catch (error) {
      if (destroyed || turn !== listTurn) return;
      view.failure = reason(error);
    }
    drawHead();
    drawList();
  }

  const known = (name) => Boolean(view.data && view.data.skills.some((s) => s.name === name));

  async function loadDetail() {
    const turn = ++detailTurn;
    const { name, group } = view;
    try {
      const detail = await sdk.api.get(skillPath(name), { group });
      if (destroyed || turn !== detailTurn) return;
      use(detail);
    } catch (error) {
      if (destroyed || turn !== detailTurn) return;
      if (error.status === 404 && group) return select(name, '');
      view.detail = view.form = null;
      view.saving = false;
      view.error = reason(error);
      drawList();
    }
  }

  function use(detail) {
    view.detail = detail;
    view.form = L.initialForm(detail);
    view.error = '';
    view.saving = false;
    const rows = view.data && view.data.skills;
    const at = rows ? rows.findIndex((s) => s.name === detail.skill.name) : -1;
    if (at >= 0) rows[at] = detail.skill;
    drawList();
  }

  /** Open a skill (or none) for a project, and say so in the address. */
  function select(name, group, { route = true } = {}) {
    view.name = name;
    view.group = group;
    view.detail = view.form = null;
    view.error = '';
    view.saving = false;
    detailTurn += 1;
    if (route) sdk.nav.go(L.routeFor(name, group), { replace: true });
    drawList();
    if (name && known(name)) loadDetail();
  }

  async function toggle(name) {
    if (dirty() && !(await discard())) return;
    if (!destroyed) select(view.name === name ? '' : name, '');
    list.querySelector(`[data-skill="${CSS.escape(name)}"]`)?.focus();
  }

  async function pickGroup(group) {
    if (dirty() && !(await discard())) return drawList();
    if (!destroyed) select(view.name, group);
  }

  async function send(op, body, via, done) {
    const { name } = view;
    view.saving = true;
    current?.refresh();
    try {
      const detail = await sdk.api.post(`${skillPath(name)}/${op}`, body, { via });
      if (destroyed || view.name !== name) return;
      use(detail);
      if (done) toast(done);
    } catch (error) {
      if (destroyed || view.name !== name) return;
      view.saving = false;
      if (error.status === 409) {
        toast('Changed elsewhere: reloaded');
        select(name, view.group, { route: false });
      } else if (error.extra?.field) {
        view.form.errors[error.extra.field] = error.message;
        current?.refresh();
      } else {
        current?.refresh();
        toast(error.message, 'error');
      }
    }
  }

  function save(via) {
    if (view.saving || !dirty()) return;
    view.form.errors = {};
    send('save', L.payload(view.form), via, 'Saved');
  }

  async function reset(via) {
    if (view.saving) return;
    const { name, form } = view;
    const agreed = await sdk.ui.confirm({
      title: `Reset ${name}?`,
      body: form.group
        ? 'This project uses the general settings again.'
        : 'All fields go back to their defaults.',
      confirmLabel: 'Reset',
      danger: true,
    });
    if (!agreed || destroyed || view.form !== form) return;
    const body = { expect_rev: form.rev, ...(form.group ? { group: form.group } : {}) };
    send('reset', body, via);
  }

  function escape(event) {
    if (event.key !== 'Escape' || !view.name || dirty()) return;
    if (event.target.closest('.sk-open')) {
      event.preventDefault();
      toggle(view.name);
    }
  }

  function drawHead() {
    const { data, failure } = view;
    if (!data) {
      head.textContent = failure;
      return;
    }
    const cached = data.stale ? ` · cached ${new Date(data.fetched_at).toLocaleString()}` : '';
    head.textContent = failure || `${data.skills.length} skills · kept on ${data.hub}${cached}`;
    warning.textContent = data.hub_error || '';
    warning.hidden = !data.hub_error;
    search.hidden = data.skills.length <= L.SEARCH_MIN;
  }

  function drawList() {
    if (!view.data) return;
    const held = list.contains(document.activeElement) && document.activeElement.dataset.key;
    current = null;
    const all = view.data.skills;
    const shown = L.filterSkills(all, search.hidden ? '' : search.value);
    const empty = all.length ? 'No skills match.' : 'No skills found.';
    list.replaceChildren(
      ...(shown.length ? shown.map(item) : [h('p', { class: 'placeholder' }, empty)]),
    );
    if (held) list.querySelector(`[data-key="${CSS.escape(held)}"]`)?.focus();
  }

  function item(skill) {
    const open = view.name === skill.name;
    const chip = (kind, text, title) => h('span', { class: `sk-chip ${kind}`, title }, text);
    const row = h(
      'button',
      {
        type: 'button',
        class: 'sk-row',
        'data-skill': skill.name,
        'data-key': `row-${skill.name}`,
        'aria-expanded': String(open),
        onclick: () => toggle(skill.name),
      },
      h(
        'span',
        { class: 'sk-head' },
        h('span', { class: 'sk-name' }, skill.name),
        skill.harnesses.map((x) => h('span', { class: 'pill' }, x)),
        skill.has_settings && chip('set', 'settings'),
        skill.customized && chip('changed', 'changed'),
        skill.groups.length > 0 &&
          chip('projects', `${skill.groups.length} project${skill.groups.length === 1 ? '' : 's'}`),
        skill.settings_error && chip('bad', 'bad schema', skill.settings_error),
      ),
      skill.description && h('span', { class: 'sk-desc' }, skill.description),
    );
    return h('div', { class: `sk-item${open ? ' open' : ''}` }, row, open && openArea(skill));
  }

  function openArea(skill) {
    const area = (...children) => h('div', { class: 'sk-open' }, children);
    if (view.error) return area(h('div', { class: 'field-error' }, view.error));
    const { detail, form } = view;
    if (!detail || detail.skill.name !== skill.name)
      return area(h('p', { class: 'placeholder' }, 'Loading…'));
    const path = h('div', { class: 'sk-path' }, skill.path);
    if (detail.skill.settings_error) {
      const text = `settings.schema.json is invalid: ${detail.skill.settings_error}`;
      return area(path, h('div', { class: 'field-error' }, text));
    }
    if (!detail.skill.has_settings) {
      return area(path, h('p', { class: 'sk-help' }, 'This skill declares no settings.'));
    }
    current = renderForm({
      form,
      detail,
      saving: () => view.saving,
      redraw: drawList,
      save,
      reset,
      pickGroup,
    });
    return area(current.el);
  }

  loadList();

  return {
    update({ route } = {}) {
      if (!route) return;
      const { name, group } = L.parseRoute(route);
      if (name === view.name && group === view.group) return;
      if (name && view.data && !known(name)) return select('', '');
      select(name, group, { route: false });
    },
    focus() {
      list.querySelector('.sk-row')?.focus();
    },
    destroy() {
      destroyed = true;
      root.remove();
    },
  };
}
