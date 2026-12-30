// Elements and text nodes only: nothing here parses HTML.
export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs || {})) {
    if (name.startsWith('on')) el.addEventListener(name.slice(2), value);
    else if (name === 'value') el.value = String(value);
    else if (name === 'checked') el.checked = Boolean(value);
    else if (value === true) el.setAttribute(name, '');
    else if (value !== false && value !== null && value !== undefined)
      el.setAttribute(name, String(value));
  }
  for (const child of children.flat(Infinity)) {
    if (child !== null && child !== undefined && child !== false && child !== '') el.append(child);
  }
  return el;
}

/** A select whose options are {value, label}; `value` is the chosen one. */
export function select(attrs, options, value) {
  const el = h(
    'select',
    attrs,
    options.map((o) => h('option', { value: o.value }, o.label)),
  );
  el.value = String(value);
  return el;
}
