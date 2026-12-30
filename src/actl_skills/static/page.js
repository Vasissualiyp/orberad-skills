export function register(sdk) {
  sdk.points.contribute('core.pages', {
    id: 'skills',
    title: 'Skills',
    icon: 'star',
    route: '/app/x/skills',
    section: 'more',
    order: 60,
    gate: (session) => Boolean(session) && session.role === 'owner',
    load: () => import('./skills.js').then((m) => m.createSkillsPage),
  });
  sdk.points.contribute('core.commands', {
    id: 'skills.filter',
    label: 'Filter skills',
    keys: ['/'],
    scope: 'page:skills',
    run: () => document.querySelector('.sk-search')?.focus(),
  });
}
