// ArmSpace layout for the Client Tracker.
// The tracker's own code (calculations, drawing, forms, saving) is untouched: this only MOVES its existing sections into
// a top bar, a summary strip and four tabs. Every element keeps its id and data-draw attributes, so the tracker keeps
// finding and filling them wherever they are.
(function () {
  var $ = function (sel) { return document.querySelector(sel); };
  var adv = $('#adv');
  if (!adv) return;

  var TABS = [
    { id: 'today', label: 'Today', hint: 'Meetings, reminders and the calls to make',
      sections: ['#meeting-area', '#actions'] },
    { id: 'status', label: 'Follow-ups & reviews', hint: 'Where every client stands',
      sections: ['#today', '#reviews', '#meetings', '#charts'] },
    { id: 'clients', label: 'Clients', hint: 'Client card, conversation log and the full list',
      sections: ['#client-card', '#all-clients'] },
    { id: 'book', label: 'Book & references', hint: 'AUM, SIPs and referrals',
      sections: ['#book', '#references'] },
  ];

  // ---- top bar: title + save status + toolbar --------------------------------------------------------------
  var bar = document.querySelector('.trk-bar');
  var top = document.createElement('header');
  top.className = 'as-top';
  top.innerHTML = '<div class="as-head-row"><div class="as-title"><h1>Client Tracker</h1>' +
    '<span class="as-status-slot"></span></div><div class="as-tools"></div></div>';
  if (bar) {
    var status = bar.querySelector('#trk-status');
    if (status) top.querySelector('.as-status-slot').appendChild(status);
    bar.querySelectorAll('button, label.btn').forEach(function (b) { top.querySelector('.as-tools').appendChild(b); });
    bar.remove();
  }

  // ---- summary strip: the numbers to act on, each opening the right tab -------------------------------------
  var STATS = [
    { field: 'overdue', label: 'Follow-ups overdue', tone: 'bad', tab: 'today', target: '#actions' },
    { field: 'dueToday', label: 'Calls due today', tone: 'warn', tab: 'today', target: '#actions' },
    { field: 'meetToday', label: 'Meetings today', tone: 'accent', tab: 'today', target: '#meeting-area' },
    { field: 'remOverdue', label: 'Reminders overdue', tone: 'bad', tab: 'today', target: '#reminder-list' },
    { field: 'reviewOverdue', label: 'Reviews overdue', tone: 'warn', tab: 'status', target: '#reviews' },
    { field: 'aum', label: 'Current AUM', tone: 'ok', tab: 'book', target: '#book', fmt: 'inr' },
  ];
  var strip = document.createElement('section');
  strip.className = 'as-strip';
  strip.setAttribute('aria-label', 'Summary');
  STATS.forEach(function (s) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'as-stat is-' + s.tone;
    b.innerHTML = '<span class="as-stat-val" data-draw="kpi" data-source="kpis" data-field="' + s.field + '" data-row="0"' +
      (s.fmt ? ' data-fmt="' + s.fmt + '"' : '') + '>—</span><span class="as-stat-lbl">' + s.label + '</span>';
    b.addEventListener('click', function () { show(s.tab, s.target); });
    strip.appendChild(b);
  });

  // ---- tabs ---------------------------------------------------------------------------------------------------
  var nav = document.createElement('nav');
  nav.className = 'as-tabs';
  nav.setAttribute('role', 'tablist');
  var panels = {};
  var wrap = document.createElement('div');
  wrap.className = 'as-panels';
  TABS.forEach(function (t) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'as-tab';
    b.id = 'as-tab-' + t.id;
    b.setAttribute('role', 'tab');
    b.setAttribute('aria-controls', 'as-panel-' + t.id);
    b.dataset.tab = t.id;
    b.innerHTML = '<span>' + t.label + '</span>';
    b.addEventListener('click', function () { show(t.id); });
    nav.appendChild(b);

    var p = document.createElement('section');
    p.className = 'as-panel';
    p.id = 'as-panel-' + t.id;
    p.setAttribute('role', 'tabpanel');
    p.setAttribute('aria-labelledby', b.id);
    p.innerHTML = '<p class="as-panel-hint">' + t.hint + '</p>';
    t.sections.forEach(function (sel) { var el = $(sel); if (el) p.appendChild(el); });
    panels[t.id] = p;
    wrap.appendChild(p);
  });

  // the old page header: keep its one-line summary (and the "nothing logged yet" note) under the title
  var head = $('#overview');
  if (head) {
    var oldH1 = head.querySelector('h1');
    if (oldH1) oldH1.remove();
    head.classList.add('as-take');
  }

  top.appendChild(nav); // tabs live in the sticky header, under the title row
  adv.prepend(wrap);
  adv.prepend(strip);
  if (head) adv.prepend(head);
  adv.prepend(top);

  // A count of 0 isn't a problem: only colour overdue / due-soon numbers when they are above zero.
  function markZeros() {
    document.querySelectorAll('.as-stat, .adv-tile').forEach(function (cell) {
      var v = cell.querySelector('.as-stat-val, .val');
      cell.classList.toggle('is-zero', !!v && v.textContent.trim() === '0');
    });
  }
  new MutationObserver(markZeros).observe(adv, { subtree: true, childList: true, characterData: true });
  markZeros();

  // whatever is left over (should be nothing) goes to the end of the first tab, so nothing is ever lost
  Array.prototype.slice.call(adv.children).forEach(function (el) {
    if ([top, head, strip, nav, wrap].indexOf(el) < 0 && el.tagName !== 'SCRIPT') panels.today.appendChild(el);
  });

  var KEY = 'armspace-tracker-tab';
  function show(id, target) {
    if (!panels[id]) id = 'today';
    Object.keys(panels).forEach(function (k) {
      var on = k === id;
      panels[k].hidden = !on;
      var tab = document.getElementById('as-tab-' + k);
      tab.classList.toggle('is-on', on);
      tab.setAttribute('aria-selected', on ? 'true' : 'false');
      tab.tabIndex = on ? 0 : -1;
    });
    try { sessionStorage.setItem(KEY, id); } catch (e) {}
    var el = target && document.querySelector(target);
    if (el) nativeScroll.call(el, { behavior: 'smooth', block: 'start' });
    else window.scrollTo({ top: 0 });
  }
  window.ArmSpaceTracker = { show: show };

  // Arrow keys move between tabs (tablist pattern)
  nav.addEventListener('keydown', function (e) {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    var ids = TABS.map(function (t) { return t.id; });
    var cur = ids.indexOf((nav.querySelector('.is-on') || {}).dataset ? nav.querySelector('.is-on').dataset.tab : 'today');
    var next = ids[(cur + (e.key === 'ArrowRight' ? 1 : ids.length - 1)) % ids.length];
    show(next);
    document.getElementById('as-tab-' + next).focus();
  });

  // The tracker scrolls to a section when you click a client (client card) or a status bar (all clients).
  // If that section is in another tab, switch to it first.
  var nativeScroll = Element.prototype.scrollIntoView;
  Element.prototype.scrollIntoView = function () {
    var panel = this.closest && this.closest('.as-panel');
    if (panel && panel.hidden) show(panel.id.replace('as-panel-', ''));
    return nativeScroll.apply(this, arguments);
  };

  var start = 'today';
  try { start = sessionStorage.getItem(KEY) || 'today'; } catch (e) {}
  show(start);
})();
