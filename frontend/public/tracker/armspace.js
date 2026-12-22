// ArmSpace layout for the Client Tracker.
// The tracker's own code (calculations, drawing, forms, saving) is untouched: this only MOVES its existing sections into
// a top bar, a summary strip and four tabs. Every element keeps its id and data-draw attributes, so the tracker keeps
// finding and filling them wherever they are.
(function () {
  var $ = function (sel) { return document.querySelector(sel); };
  var adv = $('#adv');
  if (!adv) return;

  var TABS = [
    // one page: today's meetings, reminders and calls, then where every client stands on follow-ups and reviews
    { id: 'today', label: 'Follow-ups & reviews', hint: 'Meetings, reminders, the calls to make and the reviews due',
      sections: ['#meeting-area', '#today', '#reviews', '#actions'] },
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
    { field: 'overdue', label: 'Follow-ups overdue', tone: 'bad', tab: 'today', target: '#reminder-list' },
    { field: 'dueToday', label: 'Calls due today', tone: 'warn', tab: 'today', target: '#reminder-list' },
    { field: 'meetToday', label: 'Meetings today', tone: 'accent', tab: 'today', target: '#meeting-area' },
    { field: 'remOverdue', label: 'Reminders overdue', tone: 'bad', tab: 'today', target: '#reminder-list' },
    { field: 'reviewOverdue', label: 'Reviews overdue', tone: 'warn', tab: 'today', target: '#reviews' },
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
  panels.today.insertBefore(strip, panels.today.firstChild); // the summary belongs to Today only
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

// ---------------------------------------------------------------------------------------------------------------
// Google Calendar (Relationship Managers' role app, connected under "Connected apps" in ArmSpace).
// GET /api/tracker/calendar sorts it: calendar entries with people, a video link or a meeting-like title are
// meetings; other calendar entries are reminders. Each load adds the new ones to the tracker by itself (a tracker
// meeting with calendarId, a tracker reminder with googleId), matched to a client where the name fits, and keeps
// them in step: moved in Calendar -> moved here; gone from Calendar -> Cancelled. What the RM changes here (client,
// type, agenda, status) is never overwritten. (Google Tasks is no longer used: reminders it made are hidden.)
// ---------------------------------------------------------------------------------------------------------------
(function () {
  if (!window.dash) return;
  var G = window.ASgoogle = { status: 'loading', data: null, loadedAt: 0 };
  var busy = false;
  G.load = function (refresh) {
    if (busy) return;
    busy = true;
    fetch('/api/tracker/calendar' + (refresh ? '?refresh=1' : ''), { cache: 'no-store', credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
      .then(function (d) { G.status = 'ok'; G.data = d; return (window.ASready || Promise.resolve()).then(function () { return G.sync(d); }); })
      .catch(function () { G.status = 'error'; })
      .then(function () { busy = false; G.loadedAt = Date.now(); dash.draw('meetings'); dash.draw('reminders'); });
  };
  // The tracker client a Google entry is about: a client whose full name is in its title or its people's names.
  G.client = function (text) {
    var c = dash.data('clients');
    var names = (c.status === 'ok' && c.data ? c.data : []).map(function (r) { return r.client; }).filter(Boolean)
      .sort(function (a, b) { return b.length - a.length; });
    var t = ' ' + String(text || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ') + ' ';
    return names.find(function (n) {
      var k = n.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
      return k.length > 2 && t.indexOf(' ' + k + ' ') >= 0;
    }) || '';
  };
  function iso(d) { return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
  G.sync = async function (d) {
    var res = await Promise.all([claude.use('db'), claude.use('user')]);
    var db = res[0], base = 'data/users/' + (await res[1].id()) + '/advisor/';
    var now = istNow(), today = iso(now);
    var end = new Date(now); end.setDate(end.getDate() + 30);
    var horizon = iso(end);  // what the feed covers: today .. +30 days
    var stamp = new Date().toISOString();
    var cal = d.calendar || {};

    if (cal.connected && !cal.error) {
      var meetings = (dash.data('meetings').data || []).slice();
      var byCal = {};
      meetings.forEach(function (m) { if (m.calendarId) byCal[m.calendarId] = m; });
      var seen = {};
      for (var g of d.meetings || []) {
        seen[g.id] = true;
        var m = byCal[g.id];
        var mode = g.link ? 'Online (Google Meet)' : /\bcall\b|phone/i.test(g.title) ? 'Phone call' : 'In person';
        if (!m) {
          await db.collection(base + 'meetings').add({
            client: G.client(g.title + ' ' + (g.people || []).join(' ')) || g.title, date: g.date, time: g.time,
            type: /review/i.test(g.title) ? 'Portfolio review' : 'Follow-up', mode: mode,
            agenda: [g.title, (g.people || []).map(function (p) { return p.replace(/\s*<.*>$/, ''); }).join(', '), g.location].filter(Boolean).join(' · '),
            status: 'Scheduled', calendarId: g.id, source: 'Google Calendar', createdAt: stamp });
        } else if ((m.status || 'Scheduled') === 'Scheduled' && (m.date !== g.date || (m.time || '') !== (g.time || ''))) {
          await db.doc(base + 'meetings/' + m.id).update({ date: g.date, time: g.time, updatedAt: stamp });  // moved in Calendar
        }
      }
      for (var id in byCal) {  // deleted in Google Calendar (or declined): cancel the upcoming copy
        var x = byCal[id];
        if (!seen[id] && (x.status || 'Scheduled') === 'Scheduled' && x.date >= today && x.date <= horizon)
          await db.doc(base + 'meetings/' + x.id).update({ status: 'Cancelled', closedAt: stamp, note: 'Removed from Google Calendar' });
      }
    }

    var gone = {};  // which sources answered, so a missing entry really means it's gone
    if (cal.connected && !cal.error) gone.Calendar = true;
    var reminders = (dash.data('reminders').data || []).slice();
    var byG = {};
    reminders.forEach(function (r) { if (r.googleId) byG[r.googleId] = r; });
    var have = {};
    for (var r of d.reminders || []) {
      var src = 'Calendar';
      if (r.source !== 'calendar' || !gone[src]) continue;
      have[r.id] = true;
      var mine = byG[r.id];
      var task = r.title + (r.time ? ' (' + r.time + ')' : '');
      if (!mine) {
        await db.collection(base + 'reminders').add({ client: G.client(r.title + ' ' + (r.notes || '')), date: r.date, task: task,
          status: 'Open', googleId: r.id, source: src, createdAt: stamp });
      } else if ((mine.status || 'Open') === 'Open' && mine.date !== r.date) {
        await db.doc(base + 'reminders/' + mine.id).update({ date: r.date, updatedAt: stamp });
      }
    }
    for (var gid in byG) {
      var y = byG[gid];
      if (have[gid] || (y.status || 'Open') !== 'Open' || !gone[y.source]) continue;
      // a calendar entry only counts as gone while upcoming
      if (y.date >= today && y.date <= horizon)
        await db.doc(base + 'reminders/' + y.id).update({ status: 'Done', closedAt: stamp, note: 'Done or removed in Google' });
    }
  };
  setTimeout(function () { G.load(false); }, 0);
  document.addEventListener('visibilitychange', function () {  // back to the tab: pick up new calendar entries
    if (document.visibilityState === 'visible' && Date.now() - G.loadedAt > 60000) G.load(true);
  });
})();

// ---------------------------------------------------------------------------------------------------------------
// Granola meetings: the RM's client meetings saved in the meeting history graph (Neo4j, GET /api/tracker/meetings)
// are logged once each as a conversation (mode Meeting) with the tracker client they were with: the executive
// summary as "What was discussed", the RM's own commitments as "Next step agreed". So they count as the last
// connect and move the next follow-up, like a conversation typed in. Each meeting is logged once (remembered in
// `loggedMeetings`): an entry the RM edits keeps their edits, one they delete stays deleted. A meeting whose
// client isn't in the tracker yet is logged once they are. When the RM already logged a conversation with that
// client on the meeting's day themselves, the meeting is not logged as well (it counts as logged).
// ---------------------------------------------------------------------------------------------------------------
(function () {
  if (!window.dash || !window.ASkept) return;
  var busy = false, loadedAt = 0;
  function trackerClient(m) {
    var G = window.ASgoogle;
    return (G && G.client([m.client, m.title].concat(m.people || []).join(' '))) || '';
  }
  async function sync(list, notClient) {
    var res = await Promise.all([claude.use('db'), claude.use('user')]);
    var base = 'data/users/' + (await res[1].id()) + '/advisor/';
    // marked "not a client meeting" in the Meetings tab: take out what was logged for it (unless the RM edited it)
    for (var gone of notClient || []) {
      for (var r of (dash.data('interactions').data || []).filter(function (x) { return x.granolaId === gone && !x.editedAt; }))
        await res[0].doc(base + 'interactions/' + r.id).delete();
      window.ASkept.remove('loggedMeetings', gone);
    }
    var interactions = dash.data('interactions').data || [];
    for (var m of list) {
      if (window.ASkept.has('loggedMeetings', m.id)) continue;
      if (interactions.some(function (r) { return r.granolaId === m.id; })) { window.ASkept.add('loggedMeetings', m.id); continue; }
      var client = trackerClient(m);
      if (!client) continue;  // not in the tracker (yet)
      if (interactions.some(function (r) { return !r.granolaId && r.client === client && r.date === m.date; })) {
        window.ASkept.add('loggedMeetings', m.id);  // the RM logged that day's conversation themselves: no duplicate
        continue;
      }
      await res[0].collection(base + 'interactions').add({
        client: client, date: m.date, mode: 'Meeting', outcome: '',
        discussion: m.summary || m.title, nextStep: m.next_step || '', followUp: '',
        source: 'Granola', granolaId: m.id, meetingTitle: m.title, savedAt: new Date().toISOString(),
      });
      window.ASkept.add('loggedMeetings', m.id);
    }
  }
  function load() {
    if (busy) return;
    busy = true;
    Promise.all([fetch('/api/tracker/meetings', { cache: 'no-store', credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); }), window.ASready])
      .then(function (both) { var d = both[0]; return d.enabled ? sync(d.meetings || [], d.not_client || []) : null; })
      .catch(function (e) { console.warn('Granola meetings for the tracker:', e); })
      .then(function () { busy = false; loadedAt = Date.now(); });
  }
  setTimeout(load, 0);
  document.addEventListener('visibilitychange', function () {  // back to the tab: log meetings saved meanwhile
    if (document.visibilityState === 'visible' && Date.now() - loadedAt > 60000) load();
  });
})();

// ---------------------------------------------------------------------------------------------------------------
// Meetings: add, edit, delete, and Upcoming / Completed / Cancelled views.
// Replaces only how the "Meetings & agenda" list is drawn. Every change goes through the tracker's own database API
// (claude.use('db')), so it is saved to the account and every count and list updates by itself. Mark done still uses
// the tracker's own ADVcloseMeeting (a portfolio review updates the client's last review date and opens the log form).
// ---------------------------------------------------------------------------------------------------------------
(function () {
  var list = document.querySelector('#meeting-list');
  if (!list || !window.dash) return;

  var TYPES = ['Portfolio review', 'Execution plan discussion', 'Onboarding', 'Goal planning', 'SIP review', 'Follow-up', 'Other'];
  var MODES = ['In person', 'Online (Google Meet)', 'Video call', 'Phone call'];
  var VIEWS = [['upcoming', 'Upcoming'], ['done', 'Completed'], ['cancelled', 'Cancelled']];
  var view = 'upcoming';
  var editing = null; // null = form closed, {} = new meeting, {id, ...} = editing that meeting

  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function today() { var d = istNow(); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
  function statusOf(m) { return m.status || 'Scheduled'; }
  async function db() {
    var res = await Promise.all([claude.use('db'), claude.use('user')]);
    return { db: res[0], uid: await res[1].id() };
  }
  function path(uid, id) { return 'data/users/' + uid + '/advisor/meetings' + (id ? '/' + id : ''); }

  // ---- header: title, Add button, view switch -------------------------------------------------------------------
  var h2 = list.querySelector('.adv-h2');
  var sub = list.querySelector('.adv-sub');
  var head = el('div', 'as-meet-head');
  var add = el('button', 'adv-btn small', '+ Add meeting');
  add.type = 'button';
  add.addEventListener('click', function () { editing = {}; dash.draw('meetings'); });
  if (h2) { h2.textContent = 'Meetings'; head.appendChild(h2); }
  head.appendChild(add);
  list.insertBefore(head, list.firstChild);
  if (sub) sub.textContent = 'Click a client to open their card. Mark a meeting done when it has happened; it moves to Completed.';
  var seg = el('div', 'as-seg');
  seg.setAttribute('role', 'tablist');
  VIEWS.forEach(function (v) {
    var b = el('button', 'as-seg-btn');
    b.type = 'button'; b.dataset.view = v[0]; b.setAttribute('role', 'tab');
    b.innerHTML = '<span>' + v[1] + '</span> <span class="as-seg-n"></span>';
    b.addEventListener('click', function () { view = v[0]; editing = null; dash.draw('meetings'); });
    seg.appendChild(b);
  });
  var form = el('div', 'as-meet-form');
  var ul = list.querySelector('ul[data-draw="meetings"]');
  list.insertBefore(seg, ul);
  list.insertBefore(form, ul);

  // ---- the add / edit form ----------------------------------------------------------------------------------------
  function options(values, current) {
    var all = values.slice();
    if (current && all.indexOf(current) < 0) all.unshift(current);
    return all.map(function (v) { return '<option' + (v === current ? ' selected' : '') + '>' + v.replace(/</g, '&lt;') + '</option>'; }).join('');
  }
  function drawForm(meetings) {
    form.replaceChildren();
    form.hidden = !editing;
    if (!editing) return;
    var m = editing;
    var types = TYPES.slice();
    meetings.forEach(function (x) { if (x.type && types.indexOf(x.type) < 0) types.push(x.type); });
    form.innerHTML =
      '<div class="as-form-title">' + (m.id ? 'Edit meeting' : 'New meeting') + '</div>' +
      '<div class="as-form-grid">' +
      '<label class="as-span2">Client<input class="adv-input" name="client" list="adv-client-list" autocomplete="off" required placeholder="Client name"></label>' +
      '<label>Date<input class="adv-input" name="date" type="date" required></label>' +
      '<label>Time<input class="adv-input" name="time" type="time"></label>' +
      '<label>Type<select class="dash-select adv-input" name="type">' + options(types, m.type || 'Portfolio review') + '</select></label>' +
      '<label>Mode<select class="dash-select adv-input" name="mode">' + options(MODES, m.mode || 'In person') + '</select></label>' +
      '<label class="as-span2">Agenda<textarea class="adv-area" name="agenda" rows="3" placeholder="What to cover"></textarea></label>' +
      '</div><div class="as-form-acts"><button type="button" class="adv-btn" data-act="save">' + (m.id ? 'Save changes' : 'Add meeting') +
      '</button><button type="button" class="adv-btn ghost" data-act="close">Cancel</button><span class="as-form-msg" role="status"></span></div>';
    var f = function (n) { return form.querySelector('[name="' + n + '"]'); };
    f('client').value = m.client || (window.ADV && window.ADV.selected) || '';
    f('date').value = m.date || today();
    f('time').value = m.time || '';
    f('agenda').value = m.agenda || '';
    form.querySelector('[data-act="close"]').addEventListener('click', function () { editing = null; dash.draw('meetings'); });
    form.querySelector('[data-act="save"]').addEventListener('click', async function (e) {
      var msg = form.querySelector('.as-form-msg');
      var row = { client: f('client').value.trim(), date: f('date').value, time: f('time').value, type: f('type').value,
                  mode: f('mode').value, agenda: f('agenda').value.trim() };
      if (m.calendarId) row.calendarId = m.calendarId;  // made from a Google Calendar entry: that copy hides now
      if (!row.client) { msg.textContent = 'Enter the client.'; f('client').focus(); return; }
      if (!/^\d{4}-\d{2}-\d{2}$/.test(row.date)) { msg.textContent = 'Pick a date.'; f('date').focus(); return; }
      e.target.disabled = true;
      try {
        var c = await db();
        if (m.id) await c.db.doc(path(c.uid, m.id)).update(Object.assign(row, { updatedAt: new Date().toISOString() }));
        else await c.db.collection(path(c.uid)).add(Object.assign(row, { status: 'Scheduled', createdAt: new Date().toISOString() }));
        view = m.id ? view : 'upcoming';
        editing = null;
        dash.draw('meetings');
      } catch (err) { e.target.disabled = false; msg.textContent = 'That wasn’t saved. Please try again.'; }
    });
    setTimeout(function () { (m.id ? f('date') : f('client')).focus(); }, 0);
  }

  // ---- the list ----------------------------------------------------------------------------------------------------
  function confirmButton(label, armedLabel, onGo) {
    var b = el('button', 'adv-btn small ghost', label);
    b.type = 'button';
    b.addEventListener('click', function () {
      if (b.dataset.armed !== '1') { b.dataset.armed = '1'; b.textContent = armedLabel; b.classList.add('is-armed'); return; }
      onGo(b);
    });
    return b;
  }
  async function update(m, patch, btn) {
    btn.disabled = true;
    try { var c = await db(); await c.db.doc(path(c.uid, m.id)).update(patch); }
    catch (e) { btn.disabled = false; btn.textContent = 'Could not update'; }
  }
  async function remove(m, btn) {
    btn.disabled = true;
    try { var c = await db(); await c.db.doc(path(c.uid, m.id)).delete(); if (editing && editing.id === m.id) editing = null; }
    catch (e) { btn.disabled = false; btn.textContent = 'Could not delete'; }
  }

  dash.draw('meetings', function (target) {
    var res = dash.data('meetings');
    var meetings = (res && res.data) || [];
    var t = today();
    var groups = { upcoming: [], done: [], cancelled: [] };
    meetings.forEach(function (m) {
      if (!m.date) return;
      var s = statusOf(m);
      (s === 'Done' ? groups.done : s === 'Cancelled' ? groups.cancelled : groups.upcoming).push(m);
    });
    var key = function (m) { return (m.date || '') + ' ' + (m.time || ''); };
    var G = window.ASgoogle, gnote = '';
    if (G && G.status === 'ok' && G.data) {
      var cal = G.data.calendar || {};
      if (cal.error) gnote = cal.error;
    }
    groups.upcoming.sort(function (a, b) { return key(a).localeCompare(key(b)); });
    groups.done.sort(function (a, b) { return key(b).localeCompare(key(a)); });
    groups.cancelled.sort(function (a, b) { return key(b).localeCompare(key(a)); });

    seg.querySelectorAll('.as-seg-btn').forEach(function (b) {
      var on = b.dataset.view === view;
      b.classList.toggle('is-on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
      b.querySelector('.as-seg-n').textContent = groups[b.dataset.view].length;
    });
    drawForm(meetings);

    target.replaceChildren();
    if (gnote && view === 'upcoming') target.appendChild(el('li', 'as-gnote', gnote));
    var rows = groups[view];
    if (!rows.length) {
      var empty = el('li', 'adv-empty', view === 'upcoming' ? 'No upcoming meetings. Use “Add meeting” to schedule one.'
        : view === 'done' ? 'No completed meetings yet. Mark a meeting done after it happens.' : 'No cancelled meetings.');
      target.appendChild(empty);
      return;
    }
    rows.forEach(function (m) {
      var past = m.date < t, isToday = m.date === t;
      var li = el('li', 'adv-meet' + (isToday && view === 'upcoming' ? ' is-today' : '') + (editing && editing.id === m.id ? ' is-editing' : ''));
      var d = new Date(m.date + 'T00:00:00Z');
      var when = el('div', 'when');
      when.append(el('div', 'day', d3.utcFormat('%d')(d)), el('div', 'mon', d3.utcFormat('%b %a')(d)), el('div', 'tm', m.time || ''));
      var body = el('div');
      var who = el('div', 'who', m.client);
      who.addEventListener('click', function () { if (window.ADVselect) window.ADVselect(m.client, true); });
      var tags = el('div', 'tags');
      var label = view === 'done' ? ['Completed', 's-ok'] : view === 'cancelled' ? ['Cancelled', 's-muted']
        : past ? ['Past, not closed', 's-bad'] : isToday ? ['Today', 's-warn'] : ['Upcoming', 's-ok'];
      tags.append(el('span', 'adv-pill ' + label[1], label[0]));
      if (m.calendarId) tags.append(el('span', 'as-gsrc', 'Google Calendar'));
      if (m.type) tags.append(el('span', null, m.type));
      if (m.mode) tags.append(el('span', null, '· ' + m.mode));
      var agenda = el('div', 'agenda', m.agenda || 'No agenda added.');
      var acts = el('div', 'acts adv-noprint');
      var edit = el('button', 'adv-btn small ghost', 'Edit');
      edit.type = 'button';
      edit.addEventListener('click', function () { editing = Object.assign({}, m); dash.draw('meetings'); form.scrollIntoView({ block: 'nearest' }); });
      if (view === 'upcoming') {
        var done = el('button', 'adv-btn small', 'Mark done');
        done.type = 'button';
        done.addEventListener('click', function () { window.ADVcloseMeeting({ id: m.id, client: m.client, date: m.date, type: m.type || '', mode: m.mode || '', agenda: m.agenda || '' }, 'Done', done); });
        acts.append(done, edit,
          confirmButton('Cancel', 'Click again to cancel', function (b) { update(m, { status: 'Cancelled', closedAt: new Date().toISOString() }, b); }));
      } else {
        var back = el('button', 'adv-btn small ghost', 'Move to upcoming');
        back.type = 'button';
        back.addEventListener('click', function () { update(m, { status: 'Scheduled', closedAt: '' }, back); });
        acts.append(edit, back);
      }
      // a Google Calendar meeting would come back on the next sync: it is cancelled here, or deleted in Calendar
      if (!m.calendarId) acts.append(confirmButton('Delete', 'Click again to delete', function (b) { remove(m, b); }));
      body.append(who, tags, agenda, acts);
      li.append(when, body);
      target.appendChild(li);
    });
  });
})();

// ---------------------------------------------------------------------------------------------------------------
// Dropdowns that open right under their field (instead of the browser's own select menus and datalist popups).
// - <select>: the real select stays in the page (hidden) and keeps the value; a button shows the choice and opens a
//   list under it. Picking sets the select's value and fires "change", so the tracker's code works unchanged. Values
//   the tracker sets from code (setVal) show up too.
// - <input list="...">: the suggestions become a filtered list under the input (type to narrow, arrows, Enter).
// Keyboard: Enter/Space/ArrowDown opens, arrows move, Enter picks, Escape closes, typing a letter jumps (selects).
// ---------------------------------------------------------------------------------------------------------------
(function () {
  var panel = document.createElement('div');
  panel.className = 'as-dd-panel';
  panel.setAttribute('role', 'listbox');
  panel.hidden = true;
  document.body.appendChild(panel);
  var owner = null;     // the control the panel belongs to: { anchor, items(), pick(i), current(), onClose }
  var active = -1;

  function place() {
    if (!owner) return;
    var r = owner.anchor.getBoundingClientRect();
    var below = window.innerHeight - r.bottom - 8, above = r.top - 8;
    var want = Math.min(panel.scrollHeight, 280);
    var up = below < Math.min(want, 160) && above > below; // only flip up when there's really no room below
    panel.style.left = Math.round(r.left) + 'px';
    panel.style.width = Math.round(r.width) + 'px';
    panel.style.maxHeight = Math.max(120, Math.min(280, up ? above : below)) + 'px';
    panel.style.top = up ? '' : Math.round(r.bottom + 4) + 'px';
    panel.style.bottom = up ? Math.round(window.innerHeight - r.top + 4) + 'px' : '';
  }
  function render() {
    var items = owner.items();
    panel.replaceChildren();
    if (!items.length) {
      var none = document.createElement('div');
      none.className = 'as-dd-empty';
      none.textContent = owner.emptyText || 'No matches';
      panel.appendChild(none);
    }
    var cur = owner.current();
    items.forEach(function (it, i) {
      var o = document.createElement('div');
      o.className = 'as-dd-opt' + (i === active ? ' is-active' : '') + (it.value === cur ? ' is-selected' : '');
      o.setAttribute('role', 'option');
      o.setAttribute('aria-selected', it.value === cur ? 'true' : 'false');
      o.id = 'as-dd-opt-' + i;
      o.textContent = it.label;
      o.addEventListener('mousedown', function (e) { e.preventDefault(); }); // keep focus in the field
      o.addEventListener('click', function () { owner.pick(it); close(); });
      o.addEventListener('mousemove', function () { if (active !== i) { active = i; mark(); } });
      panel.appendChild(o);
    });
    mark();
  }
  function mark() {
    panel.querySelectorAll('.as-dd-opt').forEach(function (o, i) { o.classList.toggle('is-active', i === active); });
    var a = panel.querySelector('.as-dd-opt.is-active');
    if (a) { a.scrollIntoView({ block: 'nearest' }); owner.anchor.setAttribute('aria-activedescendant', a.id); }
  }
  function open(o) {
    if (owner && owner !== o) close();
    owner = o;
    var items = o.items(), cur = o.current();
    active = Math.max(0, items.findIndex(function (it) { return it.value === cur; }));
    if (o.startUnselected) active = -1;
    panel.hidden = false;
    o.anchor.setAttribute('aria-expanded', 'true');
    o.anchor.classList.add('is-open');
    render();
    place();
  }
  function close() {
    if (!owner) return;
    owner.anchor.setAttribute('aria-expanded', 'false');
    owner.anchor.removeAttribute('aria-activedescendant');
    owner.anchor.classList.remove('is-open');
    owner = null;
    panel.hidden = true;
  }
  function move(step) {
    var n = owner.items().length;
    if (!n) return;
    active = (active + step + n) % n;
    mark();
  }
  document.addEventListener('mousedown', function (e) {
    if (owner && !panel.contains(e.target) && !owner.anchor.contains(e.target)) close();
  });
  window.addEventListener('resize', place);
  document.addEventListener('scroll', function () { if (owner) place(); }, true);

  // ---- select -> button + list ---------------------------------------------------------------------------------
  var desc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
  function enhanceSelect(sel) {
    if (sel.dataset.asDd) return;
    sel.dataset.asDd = '1';
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'as-dd-btn';
    btn.setAttribute('aria-haspopup', 'listbox');
    btn.setAttribute('aria-expanded', 'false');
    if (sel.getAttribute('aria-label')) btn.setAttribute('aria-label', sel.getAttribute('aria-label'));
    btn.innerHTML = '<span class="as-dd-label"></span><span class="as-dd-chev" aria-hidden="true"></span>';
    sel.after(btn);
    sel.classList.add('as-dd-native');
    sel.tabIndex = -1;
    sel.setAttribute('aria-hidden', 'true');
    var label = btn.querySelector('.as-dd-label');
    function sync() {
      var o = sel.options[sel.selectedIndex];
      label.textContent = o ? o.textContent : '';
      btn.classList.toggle('is-placeholder', !o || o.value === '');
    }
    // the tracker sets values from code (e.g. opening a client card): keep the button in step
    Object.defineProperty(sel, 'value', {
      configurable: true,
      get: function () { return desc.get.call(sel); },
      set: function (v) { desc.set.call(sel, v); sync(); },
    });
    sel.addEventListener('change', sync);
    new MutationObserver(sync).observe(sel, { childList: true, subtree: true, attributes: true, attributeFilter: ['selected'] });
    sync();
    // a <label> around the select should focus the button
    var lab = sel.closest('label');
    if (lab) lab.addEventListener('click', function (e) { if (e.target === lab) { e.preventDefault(); btn.focus(); } });

    var ctl = {
      anchor: btn,
      items: function () {
        return Array.prototype.map.call(sel.options, function (o) { return { value: o.value, label: o.textContent }; });
      },
      current: function () { return sel.value; },
      pick: function (it) {
        if (sel.value !== it.value) {
          sel.value = it.value;
          sel.dispatchEvent(new Event('input', { bubbles: true }));
          sel.dispatchEvent(new Event('change', { bubbles: true }));
        }
        btn.focus();
      },
    };
    btn.addEventListener('click', function () { if (owner === ctl) close(); else open(ctl); });
    btn.addEventListener('keydown', function (e) {
      var isOpen = owner === ctl;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!isOpen) open(ctl); else move(e.key === 'ArrowDown' ? 1 : -1);
      } else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        if (!isOpen) open(ctl); else { var it = ctl.items()[active]; if (it) ctl.pick(it); close(); }
      } else if (e.key === 'Escape' || e.key === 'Tab') {
        close();
      } else if (e.key.length === 1 && /\S/.test(e.key)) { // type-to-jump
        var items = ctl.items(), k = e.key.toLowerCase();
        var start = isOpen ? active + 1 : sel.selectedIndex + 1;
        for (var n = 0; n < items.length; n++) {
          var i = (start + n) % items.length;
          if (items[i].label.toLowerCase().indexOf(k) === 0) {
            if (isOpen) { active = i; mark(); } else ctl.pick(items[i]);
            break;
          }
        }
      }
    });
  }

  // ---- input[list] -> filtered suggestions -----------------------------------------------------------------------
  function enhanceInput(inp) {
    if (inp.dataset.asDd) return;
    var listId = inp.getAttribute('list');
    if (!listId) return;
    inp.dataset.asDd = '1';
    var picking = false;
    inp.removeAttribute('list'); // no browser popup
    inp.setAttribute('role', 'combobox');
    inp.setAttribute('aria-autocomplete', 'list');
    inp.setAttribute('aria-expanded', 'false');
    inp.setAttribute('autocomplete', 'off');
    var ctl = {
      anchor: inp,
      startUnselected: true,
      emptyText: 'No client matches',
      items: function () {
        var dl = document.getElementById(listId);
        var q = inp.value.trim().toLowerCase();
        var all = dl ? Array.prototype.map.call(dl.options, function (o) { return o.value; }) : [];
        var starts = [], has = [];
        all.forEach(function (v) {
          var l = v.toLowerCase();
          if (!q || l.indexOf(q) === 0 || l.split(/\s+/).some(function (w) { return w.indexOf(q) === 0; })) starts.push(v);
          else if (l.indexOf(q) >= 0) has.push(v);
        });
        return starts.concat(has).slice(0, 50).map(function (v) { return { value: v, label: v }; });
      },
      current: function () { return inp.value; },
      pick: function (it) {
        inp.value = it.value;
        picking = true; // our own "input" event: don't reopen the list
        inp.dispatchEvent(new Event('input', { bubbles: true }));
        picking = false;
        inp.dispatchEvent(new Event('change', { bubbles: true }));
      },
    };
    inp.addEventListener('focus', function () { open(ctl); });
    inp.addEventListener('input', function () {
      if (picking) return;
      if (owner !== ctl) open(ctl); else { active = -1; render(); place(); }
    });
    inp.addEventListener('blur', function () { setTimeout(function () { if (owner === ctl && document.activeElement !== inp) close(); }, 120); });
    inp.addEventListener('keydown', function (e) {
      var isOpen = owner === ctl;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!isOpen) open(ctl); else move(e.key === 'ArrowDown' ? 1 : -1);
      } else if (e.key === 'Enter' && isOpen && active >= 0) {
        var it = ctl.items()[active];
        if (it) { e.preventDefault(); ctl.pick(it); close(); }
        // Enter with nothing highlighted falls through to the tracker's own Enter handling (e.g. Open)
      } else if (e.key === 'Escape') {
        close();
      }
    });
  }

  function scan(root) {
    (root.querySelectorAll ? root : document).querySelectorAll('select').forEach(enhanceSelect);
    (root.querySelectorAll ? root : document).querySelectorAll('input[list]').forEach(enhanceInput);
  }
  scan(document);
  new MutationObserver(function (records) {
    records.forEach(function (r) {
      r.addedNodes.forEach(function (n) {
        if (n.nodeType !== 1) return;
        if (n.matches && n.matches('select')) enhanceSelect(n);
        else if (n.matches && n.matches('input[list]')) enhanceInput(n);
        else scan(n);
      });
    });
  }).observe(document.body, { childList: true, subtree: true });
})();

// ---------------------------------------------------------------------------------------------------------------
// Clients tab: no "All clients" table; pick a client and their card opens (no Open button needed).
// The client card is redrawn as a profile: header, key figures, status blocks, last discussion. Same data as before
// (the tracker's own calculations: book, details, upcoming, openReminders, refSummary).
// ---------------------------------------------------------------------------------------------------------------
(function () {
  if (!window.dash || !window.ADVfmt) return;
  var all = document.querySelector('#all-clients');
  if (all) all.hidden = true;
  // the follow-up / review charts used to filter that table: drop the hint, the bars just show the numbers now
  document.querySelectorAll('#chart-follow .adv-sub, #chart-review .adv-sub').forEach(function (p) {
    p.textContent = p.textContent.replace(/\s*Click a bar to filter the client list\.?/, '');
  });
  var native = Element.prototype.scrollIntoView;
  Element.prototype.scrollIntoView = function () {
    if (this.id === 'all-clients' && this.hidden) return; // nothing to scroll to any more
    return native.apply(this, arguments);
  };

  var card = document.querySelector('#client-card');
  if (card) {
    var h = card.querySelector('.adv-h2');
    if (h) h.textContent = 'Find a client';
    var none = card.querySelector('#card-none');
    if (none) none.textContent = 'Start typing a name and pick the client from the list to see their full profile.';
    var pick = card.querySelector('#adv-pick');
    if (pick) pick.placeholder = 'Search by client name…';
  }

  var F = window.ADVfmt;
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function initials(name) {
    var w = String(name || '').replace(/^(mr|mrs|ms|dr|shri|smt)\.?\s+/i, '').trim().split(/\s+/);
    return ((w[0] || '')[0] || '').toUpperCase() + ((w.length > 1 ? w[w.length - 1][0] : '') || '').toUpperCase();
  }
  function stat(label, value, sub) {
    var c = el('div', 'cp-stat');
    c.append(el('div', 'cp-stat-lbl', label), el('div', 'cp-stat-val', value || '—'));
    if (sub) c.append(el('div', 'cp-stat-sub', sub));
    return c;
  }
  function block(title, rows, pill) {
    var b = el('div', 'cp-block');
    var head = el('div', 'cp-block-head');
    head.append(el('span', 'cp-block-title', title));
    if (pill) head.append(F.pill(pill));
    b.append(head);
    rows.forEach(function (r) {
      var row = el('div', 'cp-row');
      row.append(el('span', 'cp-row-k', r[0]), el('span', 'cp-row-v', r[1] || '—'));
      b.append(row);
    });
    return b;
  }

  // SIP figures carry a pencil: click it to change the amount in place (Enter saves, Esc cancels).
  var PENCIL = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>';
  async function saveField(name, field, value) {
    var c = await Promise.all([claude.use('db'), claude.use('user')]);
    var rows = (dash.data('details').data || []).filter(function (x) { return x.client === name; });
    rows.sort(function (a, b) { return String(b.savedAt || '').localeCompare(String(a.savedAt || '')); });
    var cur = Object.assign({}, rows[0] || {});
    delete cur.id;
    cur.client = name; cur[field] = value; cur.savedAt = new Date().toISOString();
    if (field === 'sip' || field === 'aum') { cur[field + 'AsOf'] = cur.savedAt.slice(0, 10); cur[field + 'Source'] = 'Entered by hand'; }
    await c[0].doc('data/users/' + (await c[1].id()) + '/advisor/clients/' + F.slug(name)).set(cur);
  }
  function editable(box, name, field, value, what) {
    box.classList.add('cp-stat-edit');
    var lbl = box.querySelector('.cp-stat-lbl');
    var pen = el('button', 'cp-pen');
    pen.type = 'button';
    pen.innerHTML = PENCIL;
    pen.title = (value ? 'Edit ' : 'Add ') + what;
    pen.setAttribute('aria-label', pen.title);
    lbl.append(pen);
    pen.addEventListener('click', function () {
      var val = box.querySelector('.cp-stat-val'), sub = box.querySelector('.cp-stat-sub');
      var form = el('form', 'cp-stat-form');
      var inp = el('input', 'adv-input');
      inp.type = 'number'; inp.min = '0'; inp.step = '1'; inp.inputMode = 'numeric';
      inp.value = value ? String(value) : ''; inp.placeholder = '₹ per month';
      inp.setAttribute('aria-label', what + ' per month (₹)');
      var ok = el('button', 'adv-btn small', 'Save'); ok.type = 'submit';
      var no = el('button', 'adv-btn ghost small', 'Cancel'); no.type = 'button';
      var msg = el('div', 'cp-stat-msg');
      form.append(inp, ok, no, msg);
      val.hidden = true; if (sub) sub.hidden = true; pen.hidden = true;
      box.append(form);
      inp.focus(); inp.select();
      var cancel = function () { form.remove(); val.hidden = false; if (sub) sub.hidden = false; pen.hidden = false; };
      no.addEventListener('click', cancel);
      inp.addEventListener('keydown', function (e) { if (e.key === 'Escape') { e.stopPropagation(); e.preventDefault(); cancel(); } });
      form.addEventListener('submit', async function (e) {
        e.preventDefault();
        var n = inp.value.trim() === '' ? 0 : Number(inp.value);
        if (!isFinite(n) || n < 0) { msg.textContent = 'Enter an amount of 0 or more.'; return; }
        ok.disabled = no.disabled = inp.disabled = true; ok.textContent = 'Saving…';
        try { await saveField(name, field, Math.round(n)); /* the card redraws with the new figure */ }
        catch (err) { ok.disabled = no.disabled = inp.disabled = false; ok.textContent = 'Save'; msg.textContent = 'That wasn’t saved. Please try again.'; }
      });
    });
    return box;
  }

  dash.draw('card', function (root) {
    root.replaceChildren();
    var name = window.ADV && window.ADV.selected;
    if (!name) return;
    var book = dash.data('book');
    if (book.status !== 'ok' || !book.data) { root.append(el('p', 'adv-empty', 'Loading…')); return; }
    var r = book.data.find(function (x) { return x.client === name; });
    if (!r) return;
    var det = (dash.data('details').data || []).find(function (x) { return x.client === name; }) || {};
    var up = dash.data('upcoming'), orr = dash.data('openReminders'), rs = dash.data('refSummary');
    var meet = up.status === 'ok' && up.data ? up.data.find(function (m) { return m.client === name && m.when !== 'Past, not closed'; }) : null;
    var rem = orr.status === 'ok' && orr.data ? orr.data.find(function (x) { return x.client === name; }) : null;
    var refs = rs.status === 'ok' && rs.data ? rs.data.find(function (x) { return x.client === name; }) : null;

    var wrap = el('div', 'cp');

    // header
    var head = el('div', 'cp-head');
    var av = el('div', 'cp-avatar', initials(r.client));
    av.setAttribute('aria-hidden', 'true');
    var id = el('div', 'cp-id');
    id.append(el('h3', 'cp-name', r.client));
    var tags = el('div', 'cp-tags');
    if (r.stage) tags.append(el('span', 'cp-tag', r.stage));
    if (det.priority || r.priority) tags.append(el('span', 'cp-tag cp-tag-' + String(det.priority || r.priority).toLowerCase(), (det.priority || r.priority) + ' priority'));
    if (det.onboarded) tags.append(el('span', 'cp-tag cp-tag-quiet', 'Client since ' + det.onboarded));
    id.append(tags);
    head.append(av, id);
    if (r.mobile) {
      var call = el('a', 'cp-call');
      call.href = 'tel:' + String(r.mobile).replace(/[^\d+]/g, '');
      call.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8.1 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z"/></svg>';
      call.append(el('span', null, r.mobile));
      call.title = 'Call ' + r.client;
      head.append(call);
    }
    wrap.append(head);

    // key figures
    var figs = el('div', 'cp-stats');
    figs.append(
      stat('AUM', r.aum ? F.inrSym(r.aum) : '', r.aumAsOf ? 'As of ' + F.date(r.aumAsOf) : ''),
      editable(stat('SIP / month', r.sip ? F.inrSym(r.sip) : '', r.sipAsOf ? 'As of ' + F.date(r.sipAsOf) : ''), r.client, 'sip', r.sip, 'SIP'),
      editable(stat('Additional SIP / month', r.addSip ? F.inrSym(r.addSip) : '', r.addSip ? 'Pitched or agreed' : ''),
        r.client, 'addSip', r.addSip, 'additional SIP'),
      stat('Last connect', r.lastConnect ? F.date(r.lastConnect) : '', r.lastMode || ''));
    wrap.append(figs);

    // status blocks
    var grid = el('div', 'cp-grid');
    var coming = block('Coming up', [
      ['Next meeting', meet ? F.date(meet.date) + (meet.time ? ', ' + meet.time : '') + (meet.type ? ' · ' + meet.type : '') : ''],
      ['Next reminder', rem ? F.date(rem.date) + ' · ' + rem.task : ''],
      ['References', refs ? refs.received + ' received · ' + refs.promised + ' promised' : ''],
    ]);
    if (window.ADVaddReference) {  // opens the reference form (Book & references) with this client filled in
      var addRef = el('button', 'cp-link adv-noprint', '+ Add reference');
      addRef.type = 'button';
      addRef.addEventListener('click', function () { window.ADVaddReference(r.client); });
      coming.appendChild(addRef);
    }
    grid.append(
      block('Follow-up', [['Next follow-up', r.nextFollow ? F.date(r.nextFollow) : ''], ['Next step', r.nextStep]], r.followStatus),
      block('Quarterly review', [['Last review', r.lastReview ? F.date(r.lastReview) : ''], ['Next review', r.nextReview ? F.date(r.nextReview) : '']], r.reviewStatus),
      coming);
    wrap.append(grid);

    if (r.lastDiscussion) {
      var note = el('div', 'cp-note');
      note.append(el('div', 'cp-note-lbl', 'Last discussion' + (r.lastConnect ? ' · ' + F.date(r.lastConnect) : '')), el('p', 'cp-note-txt', r.lastDiscussion));
      wrap.append(note);
    }
    root.append(wrap);
  });
})();

// ---------------------------------------------------------------------------------------------------------------
// Today: "Follow-ups & reminders" work queue. Follow-up calls and reminders in one list with a timeframe filter
// (Overdue / Today / Tomorrow / This week / Next 30 days / All) and a type filter. Data: the tracker's own
// openReminders (open reminders + next follow-ups: overdue and the next 30 days). Actions use the tracker's own
// paths: "Log call" opens the client card's log form, "Mark done" closes the reminder.
// ---------------------------------------------------------------------------------------------------------------
(function () {
  var card = document.querySelector('#reminder-list');
  if (!card || !window.dash) return;
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var DAY = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  var RANGES = [
    ['overdue', 'Overdue', function (d) { return d < 0; }],
    ['today', 'Today', function (d) { return d === 0; }],
    ['week', 'This week', function (d) { return d >= 0 && d <= 7; }],
    ['all', 'All', function () { return true; }],
  ];
  var range = null;        // chosen on first draw: the most urgent view that has something in it
  var type = 'all';
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  // ---- header: title + count, timeframe tabs, type filter ---------------------------------------------------------
  card.querySelectorAll(':scope > .adv-h2, :scope > .adv-sub').forEach(function (n) { n.remove(); });
  var head = el('div', 'wq-head');
  var title = el('div', 'wq-title');
  title.append(el('h2', 'adv-h2', 'Follow-ups & reminders'), el('span', 'wq-total'));
  var typeSel = el('select', 'dash-select adv-input wq-type');
  typeSel.setAttribute('aria-label', 'Type');
  typeSel.innerHTML = '<option value="all">All types</option><option value="call">Follow-up calls</option><option value="reminder">Reminders</option>';
  typeSel.addEventListener('change', function () { type = typeSel.value; dash.draw('reminders'); });
  head.append(title);   // (type filter dropped: rows say "Reminder" where it matters)
  // List / Calendar: the calendar shows every open follow-up, reminder and scheduled meeting by date, at any date
  var VIEW_KEY = 'tracker-reminders-view';
  var mode = 'list';
  try { if (localStorage.getItem(VIEW_KEY) === 'calendar') mode = 'calendar'; } catch (e) { /* private mode */ }
  var viewSeg = el('div', 'wq-view');
  viewSeg.setAttribute('role', 'tablist');
  viewSeg.setAttribute('aria-label', 'View');
  [['list', 'List'], ['calendar', 'Calendar']].forEach(function (v) {
    var b = el('button', 'wq-view-btn', v[1]);
    b.type = 'button'; b.dataset.view = v[0]; b.setAttribute('role', 'tab');
    b.addEventListener('click', function () {
      if (mode === v[0]) return;
      mode = v[0];
      try { localStorage.setItem(VIEW_KEY, mode); } catch (e) { /* private mode */ }
      dash.draw('reminders');
    });
    viewSeg.append(b);
  });
  head.append(viewSeg);
  var calMonth = null;   // {y, m} shown; null = this month
  var calDay = null;     // the picked day (YYYY-MM-DD), or null for the whole month
  var LIMIT = 8, expanded = false;
  var tabs = el('div', 'wq-tabs');
  tabs.setAttribute('role', 'tablist');
  RANGES.forEach(function (r) {
    var b = el('button', 'wq-tab');
    b.type = 'button'; b.dataset.r = r[0]; b.setAttribute('role', 'tab');
    b.innerHTML = '<span>' + r[1] + '</span><span class="wq-n"></span>';
    b.addEventListener('click', function () { range = r[0]; expanded = false; dash.draw('reminders'); });
    tabs.append(b);
  });
  // column headings live inside the scrolling list, so they always line up with the rows (scrollbar or not)
  var cols = el('li', 'wq-cols');
  cols.setAttribute('aria-hidden', 'true');
  ['Due', 'Client', 'Task', 'Type', ''].forEach(function (c) { cols.append(el('span', null, c)); });
  card.insertBefore(tabs, card.firstChild);
  card.insertBefore(head, card.firstChild);
  var list = card.querySelector('ul[data-draw="reminders"]');
  if (list) list.className = 'wq-list';

  function dateLabel(iso) {
    var d = new Date(iso + 'T00:00:00Z');
    return DAY[d.getUTCDay()] + ', ' + d.getUTCDate() + ' ' + MON[d.getUTCMonth()];
  }
  function relLabel(days) {
    if (days < 0) return (-days) + (days === -1 ? ' day' : ' days') + ' overdue';
    if (days === 0) return 'Today';
    if (days === 1) return 'Tomorrow';
    return 'In ' + days + ' days';
  }
  function section(days) {
    return days < 0 ? 'Overdue' : days === 0 ? 'Today' : days === 1 ? 'Tomorrow' : days <= 7 ? 'Later this week' : 'Next 30 days';
  }

  // one row: due, client, task, action (the calendar's agenda uses the same rows; t: call / reminder / meeting)
  function row(r) {
    var li = el('li', 'wq-row' + (r.days < 0 ? ' is-overdue' : ''));
    var due = el('div', 'wq-due');
    due.append(el('span', 'wq-rel', relLabel(r.days) + (r.time ? ' · ' + r.time : '')));
    due.title = dateLabel(r.date);
    var who = el('button', 'wq-client', r.client || '—');
    who.type = 'button';
    who.title = 'Open client';
    if (r.client) who.addEventListener('click', function () { window.ADVselect && window.ADVselect(r.client, true); });
    else who.disabled = true;
    var lines = String(r.task || '').split('\n');
    var task = el('div', 'wq-task');
    var first = lines[0].replace(/^Follow-up call:?\s*/, '') || (r.t === 'call' ? 'Follow-up call' : r.t === 'meeting' ? 'Meeting' : '');
    if (r.t === 'reminder') task.append(el('span', 'wq-tag', 'Reminder'));
    if (r.t === 'meeting') task.append(el('span', 'wq-tag is-meeting', 'Meeting'));
    task.append(el('span', 'wq-task-main', first));
    var rest = lines.slice(1).join(' ').replace(/^Last discussion:\s*/, '');
    task.title = (first + (rest ? '\nLast discussion: ' + rest : '')).trim();
    var kind = el('span', 'wq-kind', r.t === 'call' ? 'Follow-up' : 'Reminder');
    var act = el('button', 'wq-act', r.t === 'call' ? 'Log call' : r.t === 'meeting' ? 'Open client' : 'Mark done');
    act.type = 'button';
    if (r.t === 'meeting') {
      if (r.client) act.addEventListener('click', function () { window.ADVselect && window.ADVselect(r.client, true); });
      else act.hidden = true;
    } else if (r.t === 'call') {
      act.addEventListener('click', function () {
        window.ADVselect && window.ADVselect(r.client, true);
        setTimeout(function () { var f = document.querySelector('#f-disc'); if (f) f.focus(); }, 350);
      });
    } else {
      act.addEventListener('click', async function () {
        act.disabled = true; act.textContent = 'Saving…';
        try {
          var c = await Promise.all([claude.use('db'), claude.use('user')]);
          await c[0].doc('data/users/' + (await c[1].id()) + '/advisor/reminders/' + r.id).update({ status: 'Done', closedAt: new Date().toISOString() });
        } catch (err) { act.disabled = false; act.textContent = 'Retry'; }
      });
    }
    li.append(due, who, task, act);
    return li;
  }

  // ---- calendar view ------------------------------------------------------------------------------------------------
  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  function isoOf(d) { return d.getUTCFullYear() + '-' + String(d.getUTCMonth() + 1).padStart(2, '0') + '-' + String(d.getUTCDate()).padStart(2, '0'); }
  function todayIso() { var n = istNow(); return isoOf(new Date(Date.UTC(n.getFullYear(), n.getMonth(), n.getDate()))); }
  function daysFrom(today, iso) { return Math.round((new Date(iso + 'T00:00:00Z') - new Date(today + 'T00:00:00Z')) / 864e5); }
  function tOf(kind) { return kind === 'Follow-up' ? 'call' : kind === 'Meeting' ? 'meeting' : 'reminder'; }

  function drawCalendar(ul) {
    var res = dash.data('calendarItems');
    if (res.status !== 'ok' || !res.data) { ul.append(el('li', 'wq-empty', res.status === 'error' ? 'Couldn’t load the calendar.' : 'Loading…')); return; }
    var today = todayIso();
    var items = res.data.map(function (r) { return Object.assign({}, r, { t: tOf(r.kind), days: daysFrom(today, r.date) }); });
    var byDay = {};
    items.forEach(function (r) { (byDay[r.date] = byDay[r.date] || []).push(r); });
    var tasks = items.filter(function (r) { return r.t !== 'meeting'; }).length;
    card.querySelector('.wq-total').textContent = tasks + ' open' + (items.length > tasks ? ' · ' + (items.length - tasks) + (items.length - tasks === 1 ? ' meeting' : ' meetings') : '');
    if (!calMonth) calMonth = { y: +today.slice(0, 4), m: +today.slice(5, 7) - 1 };
    var y = calMonth.y, m = calMonth.m;

    var box = el('li', 'cal');
    // month navigation
    var nav = el('div', 'cal-nav');
    function go(step) {
      var d = new Date(Date.UTC(y, m + step, 1));
      calMonth = { y: d.getUTCFullYear(), m: d.getUTCMonth() }; calDay = null; dash.draw('reminders');
    }
    var prev = el('button', 'cal-arrow', '‹'); prev.type = 'button'; prev.setAttribute('aria-label', 'Previous month');
    prev.addEventListener('click', function () { go(-1); });
    var next = el('button', 'cal-arrow', '›'); next.type = 'button'; next.setAttribute('aria-label', 'Next month');
    next.addEventListener('click', function () { go(1); });
    var now = el('button', 'cal-today', 'Today'); now.type = 'button';
    now.addEventListener('click', function () { calMonth = null; calDay = today; dash.draw('reminders'); });
    var legend = el('div', 'cal-legend');
    [['call', 'Follow-up'], ['reminder', 'Reminder'], ['meeting', 'Meeting']].forEach(function (k) {
      var s = el('span', 'cal-key is-' + k[0]); s.append(el('i'), document.createTextNode(k[1])); legend.append(s);
    });
    nav.append(prev, el('h3', 'cal-month', MONTHS[m] + ' ' + y), next, now, legend);
    box.append(nav);

    // the month grid, Monday first, whole weeks
    var grid = el('div', 'cal-grid');
    grid.setAttribute('role', 'grid');
    ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].forEach(function (d) { grid.append(el('div', 'cal-dow', d)); });
    var first = new Date(Date.UTC(y, m, 1));
    var lead = (first.getUTCDay() + 6) % 7;
    var inMonth = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
    var cells = Math.ceil((lead + inMonth) / 7) * 7;
    var monthFirst = isoOf(first), monthLast = isoOf(new Date(Date.UTC(y, m, inMonth)));
    for (var i = 0; i < cells; i++) {
      var d = new Date(Date.UTC(y, m, 1 - lead + i));
      var iso = isoOf(d), list = byDay[iso] || [];
      var cell = el('button', 'cal-day' + (d.getUTCMonth() !== m ? ' is-out' : '') + (iso === today ? ' is-today' : '')
        + (iso === calDay ? ' is-sel' : '') + (iso < today ? ' is-past' : '') + (list.length ? ' has-items' : ''));
      cell.type = 'button';
      cell.setAttribute('aria-label', dateLabel(iso) + (list.length ? ', ' + list.length + (list.length === 1 ? ' item' : ' items') : ', nothing due'));
      cell.append(el('span', 'cal-num', String(d.getUTCDate())));
      var chips = el('span', 'cal-chips');
      list.slice(0, 3).forEach(function (r) {
        var label = (r.time ? r.time + ' ' : '') + (r.client || String(r.task).split('\n')[0] || r.kind);
        var c = el('span', 'cal-chip is-' + r.t + (r.days < 0 && r.t !== 'meeting' ? ' is-overdue' : ''), label);
        c.title = r.kind + (r.client ? ' · ' + r.client : '') + (r.task ? '\n' + String(r.task).split('\n')[0] : '');
        chips.append(c);
      });
      if (list.length > 3) chips.append(el('span', 'cal-more', '+' + (list.length - 3) + ' more'));
      var dots = el('span', 'cal-dots');   // small screens: a dot per kind instead of the labels
      ['call', 'reminder', 'meeting'].forEach(function (k) { if (list.some(function (r) { return r.t === k; })) dots.append(el('i', 'is-' + k)); });
      cell.append(chips, dots);
      (function (iso) {
        cell.addEventListener('click', function () {
          calDay = calDay === iso ? null : iso;
          if (iso < monthFirst || iso > monthLast) calMonth = { y: +iso.slice(0, 4), m: +iso.slice(5, 7) - 1 };
          dash.draw('reminders');
        });
      })(iso);
      grid.append(cell);
    }
    box.append(grid);

    // agenda under the grid: the picked day, else the whole month
    var agenda = el('div', 'cal-agenda');
    var shown = calDay ? (byDay[calDay] || []) : items.filter(function (r) { return r.date >= monthFirst && r.date <= monthLast; });
    var ah = el('div', 'cal-agenda-head');
    ah.append(el('h3', 'cal-agenda-title', calDay ? dateLabel(calDay) + ' · ' + relLabel(daysFrom(today, calDay)) : 'All of ' + MONTHS[m]));
    if (calDay) {
      var all = el('button', 'lg-link', 'Show the whole month'); all.type = 'button';
      all.addEventListener('click', function () { calDay = null; dash.draw('reminders'); });
      ah.append(all);
    }
    agenda.append(ah);
    var al = el('ul', 'wq-list');
    if (!shown.length) al.append(el('li', 'wq-empty', calDay ? 'Nothing due on this day.' : 'Nothing due in ' + MONTHS[m] + '.'));
    var lastDay = null;
    shown.forEach(function (r) {
      if (!calDay && r.date !== lastDay) { al.append(el('li', 'wq-section' + (r.days < 0 && r.t !== 'meeting' ? ' is-alert' : ''), dateLabel(r.date))); lastDay = r.date; }
      al.append(row(r));
    });
    agenda.append(al);
    box.append(agenda);
    ul.append(box);
  }

  dash.draw('reminders', function (ul) {
    ul.replaceChildren();
    var res = dash.data('openReminders');
    if (res.status !== 'ok' || !res.data) { ul.append(el('li', 'wq-empty', res.status === 'error' ? 'Couldn’t load follow-ups and reminders.' : 'Loading…')); return; }
    var items = res.data.map(function (r) { return Object.assign({}, r, { t: r.kind === 'Follow-up' ? 'call' : 'reminder' }); });
    var typed = items.filter(function (r) { return type === 'all' || r.t === type; });
    viewSeg.querySelectorAll('.wq-view-btn').forEach(function (b) {
      var on = b.dataset.view === mode;
      b.classList.toggle('is-on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    card.classList.toggle('is-cal', mode === 'calendar');
    tabs.hidden = mode === 'calendar';
    if (mode === 'calendar') {
      drawCalendar(ul);
      return;
    }

    // counts per timeframe (for the chosen type), and the starting view
    var counts = {};
    RANGES.forEach(function (r) { counts[r[0]] = typed.filter(function (x) { return r[2](x.days); }).length; });
    if (!range) range = ['overdue', 'today', 'week'].find(function (k) { return counts[k]; }) || 'all';
    tabs.querySelectorAll('.wq-tab').forEach(function (b) {
      var on = b.dataset.r === range;
      b.classList.toggle('is-on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
      b.classList.toggle('is-alert', b.dataset.r === 'overdue' && counts.overdue > 0);
      b.querySelector('.wq-n').textContent = counts[b.dataset.r];
    });
    card.querySelector('.wq-total').textContent = items.length + ' open';

    var test = RANGES.find(function (r) { return r[0] === range; })[2];
    var rows = typed.filter(function (r) { return test(r.days); });
    var total = rows.length;
    if (!expanded && rows.length > LIMIT) rows = rows.slice(0, LIMIT);
    if (!rows.length) {
      var label = RANGES.find(function (r) { return r[0] === range; })[1].toLowerCase();
      ul.append(el('li', 'wq-empty', range === 'overdue' ? 'Nothing overdue.' : 'Nothing due ' + (range === 'all' ? 'in the next 30 days' : label) + '.'));
      return;
    }
    var last = null;
    rows.forEach(function (r) {
      if (range === 'all' || range === 'week') {
        var s = section(r.days);
        if (s !== last) { ul.append(el('li', 'wq-section' + (s === 'Overdue' ? ' is-alert' : ''), s)); last = s; }
      }
      ul.append(row(r));
    });
    if (total > rows.length || expanded && total > LIMIT) {
      var more = el('li', 'wq-more');
      var mb = el('button', 'lg-link', expanded ? 'Show fewer' : 'Show all ' + total);
      mb.type = 'button';
      mb.addEventListener('click', function () { expanded = !expanded; dash.draw('reminders'); });
      more.append(mb);
      ul.append(more);
    }
  });
})();

// ---------------------------------------------------------------------------------------------------------------
// Ledger layout: header (title + tabs + save status + More menu), and a Today page with a greeting, a one-line
// brief, the work queue on the left and the agenda + book figures on the right. Uses the tracker's own kpis.
// ---------------------------------------------------------------------------------------------------------------
(function () {
  if (!window.dash) return;
  var $ = function (s) { return document.querySelector(s); };
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  var top = $('.as-top'), nav = $('.as-tabs'), today = $('#as-panel-today');
  if (!top || !nav || !today) return;

  // ---- header: one row ----------------------------------------------------------------------------------------
  var row = top.querySelector('.as-head-row');
  var brand = el('div', 'lg-brand', 'Client Tracker');
  var tools = top.querySelector('.as-tools');
  var status = top.querySelector('#trk-status');
  var right = el('div', 'lg-right');
  if (status) right.append(status);
  var more = el('div', 'lg-more');
  var moreBtn = el('button', 'lg-more-btn');
  moreBtn.type = 'button';
  moreBtn.setAttribute('aria-haspopup', 'menu');
  moreBtn.setAttribute('aria-expanded', 'false');
  moreBtn.innerHTML = '<span>More</span><span class="lg-caret" aria-hidden="true"></span>';
  var menu = el('div', 'lg-menu');
  menu.setAttribute('role', 'menu');
  menu.hidden = true;
  if (tools) tools.querySelectorAll('button, label.btn').forEach(function (b) { b.setAttribute('role', 'menuitem'); menu.append(b); });
  menu.addEventListener('click', function (e) { if (e.target.closest('button')) close(); });
  function close() { menu.hidden = true; moreBtn.setAttribute('aria-expanded', 'false'); }
  moreBtn.addEventListener('click', function () { var open = menu.hidden; menu.hidden = !open; moreBtn.setAttribute('aria-expanded', String(open)); });
  document.addEventListener('mousedown', function (e) { if (!more.contains(e.target)) close(); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
  more.append(moreBtn, menu);
  right.append(more);
  row.replaceChildren(brand, nav, right);

  // ---- Today: greeting, brief, two columns -----------------------------------------------------------------------
  var strip = $('.as-strip');
  if (strip) strip.remove();
  var area = $('#meeting-area'), queue = $('#reminder-list'), agenda = $('#meeting-list');
  var intro = el('header', 'lg-intro');
  var hello = el('h1', 'lg-hello', 'Good day');
  var dateLine = el('p', 'lg-date');
  var d = istNow();
  dateLine.textContent = d.toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  var brief = el('p', 'lg-brief');
  brief.setAttribute('data-draw', 'lg-brief');
  intro.append(dateLine, hello, brief);
  var h = d.getHours();
  var part = h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
  hello.textContent = part;
  fetch('/api/me', { credentials: 'same-origin' }).then(function (r) { return r.ok ? r.json() : null; }).then(function (me) {
    var first = me && me.user_id ? me.user_id.split('@')[0].split(/[._\-+0-9]/)[0] : '';
    if (first) hello.textContent = part + ', ' + first.charAt(0).toUpperCase() + first.slice(1);
  }).catch(function () {});

  var grid = el('div', 'lg-grid');
  var main = el('div', 'lg-main');
  var aside = el('aside', 'lg-aside');
  if (queue) main.append(queue);
  if (agenda) aside.append(agenda);
  var book = el('section', 'lg-book');
  book.innerHTML = '<div class="lg-sec-head"><h2>Your book</h2><button type="button" class="lg-link">Details</button></div>' +
    '<div data-draw="lg-book"></div>';
  book.querySelector('.lg-link').addEventListener('click', function () { window.ArmSpaceTracker && window.ArmSpaceTracker.show('book'); });
  grid.append(main, aside);
  // where every client stands: the follow-up and review counts at the top, the reviews due under the day's work
  var counts = el('div', 'lg-counts');
  ['#today', '#reviews'].forEach(function (sel) { var s = $(sel); if (s) counts.append(s); });
  var standing = el('div', 'lg-standing');
  var due = $('#actions');
  if (due) standing.append(due);
  // top: the greeting across the page, then the counts on the left and your book on the right, starting level
  // (same columns as the work below)
  var head = el('div', 'lg-top');
  var headRow = el('div', 'lg-grid');
  headRow.append(counts, book);
  head.append(intro, headRow);
  today.replaceChildren(head, grid, standing);
  if (area) area.remove();

  // ---- numbers ------------------------------------------------------------------------------------------------------
  function k() { var r = dash.data('kpis'); return r && r.status === 'ok' && r.data ? (Array.isArray(r.data) ? r.data[0] : r.data) || {} : null; }
  function inrShort(v) {
    v = Number(v) || 0;
    if (v >= 1e7) return '₹' + (v / 1e7).toFixed(2).replace(/\.?0+$/, '') + ' Cr';
    if (v >= 1e5) return '₹' + (v / 1e5).toFixed(2).replace(/\.?0+$/, '') + ' L';
    return '₹' + new Intl.NumberFormat('en-IN').format(v);
  }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
  dash.draw('lg-brief', function (p) {
    var x = k();
    if (!x) { p.textContent = ''; return; }
    var parts = [];
    if (x.overdue) parts.push('<b class="is-bad">' + plural(x.overdue, 'follow-up is', 'follow-ups are') + ' overdue</b>');
    if (x.dueToday) parts.push('<b>' + plural(x.dueToday, 'call is', 'calls are') + ' due today</b>');
    if (x.meetToday) parts.push('<b>' + plural(x.meetToday, 'meeting', 'meetings') + '</b> on your calendar');
    if (x.remOverdue) parts.push(plural(x.remOverdue, 'reminder has', 'reminders have') + ' slipped');
    p.innerHTML = parts.length ? parts.join(', ').replace(/, ([^,]*)$/, ' and $1') + '.' : 'Nothing is overdue. A good day to get ahead on reviews.';
  });
  dash.draw('lg-book', function (box) {
    var x = k();
    box.replaceChildren();
    if (!x) return;
    var big = el('div', 'lg-aum');
    big.append(el('span', 'lg-aum-lbl', 'Assets under management'), el('span', 'lg-aum-val', inrShort(x.aum)));
    var exact = el('span', 'lg-aum-exact', window.ADVfmt ? window.ADVfmt.inrSym(x.aum) : '');
    big.append(exact);
    var asOf = (dash.data('details').data || []).reduce(function (m, d) {
      return d.aumSource === 'Investor report' && d.aumAsOf > m ? d.aumAsOf : m; }, '');
    if (asOf && window.ADVfmt) big.append(el('span', 'lg-aum-exact', 'From the investor report of ' + window.ADVfmt.date(asOf)));
    var list = el('dl', 'lg-figs');
    [['Monthly SIP', inrShort(x.sip)], ['Clients', String(x.clients || 0)]].forEach(function (f) {
      var r = el('div', 'lg-fig');
      r.append(el('dt', null, f[0]), el('dd', null, f[1]));
      list.append(r);
    });
    box.append(big, list);
  });
  dash.draw('lg-brief'); dash.draw('lg-book');
})();

// ---------------------------------------------------------------------------------------------------------------
// Clients: categories (Existing / Prospects) and a browse list; prospects can be added and edited here; and
// navigation: a Back link on the client card, Esc to go back, and the browser's Back button stepping through tabs
// and opened clients.
// A prospect is an entry in the client list whose details say category "prospect", so it gets everything a client
// gets (card, conversation log, meetings, follow-ups). Prospects stay out of the book figures (clients, AUM, SIP,
// reviews). "Onboarded" (on the row, the card and the edit form) turns one into an existing client.
// ---------------------------------------------------------------------------------------------------------------
(function () {
  if (!window.dash || !window.ArmSpaceTracker) return;
  var $ = function (s) { return document.querySelector(s); };
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  var STATUSES = ['New', 'Contacted', 'Meeting scheduled', 'Proposal shared', 'Not interested'];

  function details(name) {   // the most recently saved record for this client (there can be more than one)
    var rows = (dash.data('details').data || []).filter(function (r) { return r.client === name; });
    rows.sort(function (a, b) { return String(b.savedAt || '').localeCompare(String(a.savedAt || '')); });
    return rows[0] || {};
  }
  function category(name) { return details(name).category === 'prospect' ? 'prospect' : 'existing'; }
  window.ArmSpaceTracker.category = category;
  var LABEL = { existing: 'Existing client', prospect: 'Prospect' };

  async function ctx() {
    var c = await Promise.all([claude.use('db'), claude.use('user')]);
    return { db: c[0], base: 'data/users/' + (await c[1].id()) + '/advisor/' };
  }
  async function saveDetails(c, name, patch, from) {   // details are keyed by the client's name
    var cur = Object.assign({}, details(from || name));
    delete cur.id;
    await c.db.doc(c.base + 'clients/' + window.ADVfmt.slug(name)).set(Object.assign(cur, patch, { client: name, savedAt: new Date().toISOString() }));
  }

  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  async function onboard(name, btn) {   // prospect -> existing client, client since this month
    if (btn) { btn.disabled = true; btn.textContent = 'Saving…'; }
    try {
      var c = await ctx(), now = istNow();
      await saveDetails(c, name, { category: 'existing', onboarded: MONTHS[now.getMonth()] + ' ' + now.getFullYear(),
        convertedAt: now.toISOString().slice(0, 10) });
      if (editing && editing.client === name) editing = null;
      dash.draw('cl-browse');
    } catch (e) { if (btn) { btn.disabled = false; btn.textContent = 'Retry'; } }
  }

  // ---- category filter + browse list (shown when no client is open) ---------------------------------------------
  var card = $('#client-card'), pick = $('#adv-pick'), none = $('#card-none'), body = $('#card-body');
  if (!card || !pick || !body) return;
  var cat = 'all';
  var editing = null;   // the prospect form: null = closed, {} = new prospect, {client, ...} = editing that prospect
  var cats = el('div', 'cl-cats');
  cats.setAttribute('role', 'tablist');
  [['all', 'All'], ['existing', 'Existing clients'], ['prospect', 'Prospects']].forEach(function (c) {
    var b = el('button', 'cl-cat');
    b.type = 'button'; b.dataset.c = c[0]; b.setAttribute('role', 'tab');
    b.innerHTML = '<span>' + c[1] + '</span><span class="cl-cat-n"></span>';
    b.addEventListener('click', function () { cat = c[0]; editing = null; dash.draw('cl-browse'); });
    cats.append(b);
  });
  var searchRow = pick.closest('.adv-row');
  card.insertBefore(cats, searchRow);
  var browse = el('div', 'cl-browse');
  browse.setAttribute('data-draw', 'cl-browse');
  card.insertBefore(browse, body);
  if (none) none.remove();

  // the search suggestions follow the chosen category
  var listEl = document.getElementById('adv-client-list');
  var drawList = function () {
    if (!listEl) return;
    var names = (dash.data('clients').data || []).map(function (r) { return r.client; })
      .filter(function (n) { return cat === 'all' || category(n) === cat; }).sort(function (a, b) { return a.localeCompare(b); });
    listEl.replaceChildren.apply(listEl, names.map(function (n) { var o = document.createElement('option'); o.value = n; return o; }));
  };

  // ---- the prospect form ------------------------------------------------------------------------------------------
  function esc(v) { return String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;'); }
  function prospectForm() {
    var p = editing, d = p.client ? details(p.client) : {};
    var roster = (dash.data('clients').data || []).find(function (r) { return r.client === p.client; }) || {};
    var f = el('div', 'as-meet-form cl-pform');
    f.innerHTML =
      '<div class="as-form-title">' + (p.client ? 'Edit prospect' : 'New prospect') + '</div>' +
      '<div class="as-form-grid">' +
      '<label>Name<input class="adv-input" name="name" autocomplete="off" placeholder="Full name"></label>' +
      '<label>Mobile<input class="adv-input" name="mobile" autocomplete="off" inputmode="tel"></label>' +
      '<label>Email<input class="adv-input" name="email" type="email" autocomplete="off"></label>' +
      '<label>Status<select class="dash-select adv-input" name="status">' + STATUSES.map(function (s) {
        return '<option' + (s === (d.prospectStatus || 'New') ? ' selected' : '') + '>' + esc(s) + '</option>'; }).join('') + '</select></label>' +
      '<label>Source<input class="adv-input" name="source" autocomplete="off" placeholder="e.g. Referred by a client, event, walk-in"></label>' +
      '<label>Interested in<input class="adv-input" name="interest" autocomplete="off" placeholder="e.g. SIP, tax saving, PMS"></label>' +
      '<label>Potential investment (₹)<input class="adv-input" name="potential" type="number" min="0" step="1"></label>' +
      '<label class="as-span2">Note<textarea class="adv-area" name="note" rows="2"></textarea></label>' +
      '</div><div class="as-form-acts"><button type="button" class="adv-btn" data-act="save">' + (p.client ? 'Save changes' : 'Add prospect') + '</button>' +
      '<button type="button" class="adv-btn ghost" data-act="close">Cancel</button>' +
      (p.client ? '<span class="cl-pform-gap"></span><button type="button" class="adv-btn ghost" data-act="convert">Onboarded</button>' +
                  '<button type="button" class="adv-btn ghost" data-act="delete">Delete</button>' : '') +
      '<span class="as-form-msg" role="status"></span></div>';
    var q = function (n) { return f.querySelector('[name="' + n + '"]'); };
    q('name').value = p.client || ''; q('mobile').value = roster.mobile || ''; q('email').value = roster.email || d.email || '';
    q('source').value = d.source || ''; q('interest').value = d.interest || ''; q('potential').value = d.potential || ''; q('note').value = d.note || '';
    var msg = f.querySelector('.as-form-msg');
    var close = function () { editing = null; dash.draw('cl-browse'); };
    f.querySelector('[data-act="close"]').addEventListener('click', close);
    f.querySelector('[data-act="save"]').addEventListener('click', async function (e) {
      var name = q('name').value.trim().replace(/\s+/g, ' ');
      if (!name) { msg.textContent = 'Enter the prospect’s name.'; q('name').focus(); return; }
      var taken = (dash.data('clients').data || []).some(function (r) { return r.client.toLowerCase() === name.toLowerCase() && r.client !== p.client; });
      if (taken) { msg.textContent = 'There is already a client or prospect called “' + name + '”.'; q('name').focus(); return; }
      e.target.disabled = true;
      try {
        var c = await ctx();
        var info = { category: 'prospect', prospectStatus: q('status').value, source: q('source').value.trim(),
          interest: q('interest').value.trim(), potential: Number(q('potential').value) || 0, note: q('note').value.trim(), email: q('email').value.trim() };
        var row = { client: name, mobile: q('mobile').value.trim(), email: info.email };
        if (!p.client) {
          await c.db.collection(c.base + 'roster').add(Object.assign(row, { prospect: true, createdAt: new Date().toISOString() }));
          await saveDetails(c, name, info);
        } else {
          if (roster.id) await c.db.doc(c.base + 'roster/' + roster.id).update(row);
          await saveDetails(c, name, info, p.client);
          if (name !== p.client) await rename(c, p.client, name);
        }
        editing = null;
        dash.draw('cl-browse');
      } catch (err) { e.target.disabled = false; msg.textContent = 'That wasn’t saved. Please try again.'; }
    });
    var convert = f.querySelector('[data-act="convert"]');
    if (convert) convert.addEventListener('click', function () { onboard(p.client, convert); });
    var del = f.querySelector('[data-act="delete"]');
    if (del) del.addEventListener('click', async function () {
      if (del.dataset.armed !== '1') { del.dataset.armed = '1'; del.textContent = 'Click again to delete'; return; }
      del.disabled = true;
      try {
        var c = await ctx();
        if (roster.id) await c.db.doc(c.base + 'roster/' + roster.id).delete();
        await c.db.doc(c.base + 'clients/' + window.ADVfmt.slug(p.client)).delete();
        close();
      } catch (err) { del.disabled = false; msg.textContent = 'That wasn’t deleted. Please try again.'; }
    });
    setTimeout(function () { q('name').focus(); }, 0);
    return f;
  }
  async function rename(c, from, to) {   // a renamed prospect keeps their conversations, meetings, reminders, references
    await c.db.doc(c.base + 'clients/' + window.ADVfmt.slug(from)).delete();
    for (var coll of ['interactions', 'meetings', 'reminders', 'references']) {
      for (var r of (dash.data(coll).data || []).filter(function (x) { return x.client === from; }))
        await c.db.doc(c.base + coll + '/' + r.id).update({ client: to });
    }
  }

  var INR = function (v) { return v ? (window.ADVfmt ? window.ADVfmt.inrSym(v) : '₹' + v) : '—'; };
  dash.draw('cl-browse', function (box) {
    var book = dash.data('book').data || [];
    var counts = { all: book.length, existing: 0, prospect: 0 };
    book.forEach(function (r) { counts[category(r.client)]++; });
    cats.querySelectorAll('.cl-cat').forEach(function (b) {
      b.classList.toggle('is-on', b.dataset.c === cat);
      b.setAttribute('aria-selected', b.dataset.c === cat ? 'true' : 'false');
      b.querySelector('.cl-cat-n').textContent = counts[b.dataset.c];
    });
    drawList();
    box.replaceChildren();
    if (window.ADV && window.ADV.selected) { box.hidden = true; return; }
    box.hidden = false;
    var pros = cat === 'prospect';
    var rows = book.filter(function (r) { return cat === 'all' || category(r.client) === cat; });
    if (pros) rows.sort(function (a, b) { return String(details(b.client).savedAt || '').localeCompare(String(details(a.client).savedAt || '')); });
    else rows.sort(function (a, b) { return (Number(b.aum) || 0) - (Number(a.aum) || 0); });
    var head = el('div', 'cl-browse-head');
    head.append(el('p', 'cl-browse-note', pros ? 'People you are talking to who haven’t invested yet. Open one to log a conversation or set a follow-up.'
      : cat === 'existing' ? 'Your clients, largest first.' : 'Every client and prospect, largest first. Search above or pick one below.'));
    if (pros || cat === 'all') {
      var add = el('button', 'adv-btn small', '+ Add prospect');
      add.type = 'button';
      add.addEventListener('click', function () { cat = 'prospect'; editing = {}; dash.draw('cl-browse'); });
      head.append(add);
    }
    box.append(head);
    if (editing) box.append(prospectForm());
    if (!rows.length) {
      box.append(el('p', 'cl-empty', pros ? 'No prospects yet. Use “+ Add prospect” to add someone you are talking to.' : 'No clients here yet.'));
      return;
    }
    var table = el('div', 'cl-table' + (pros ? ' cl-table-p' : ''));
    var th = el('div', 'cl-tr cl-th');
    (pros ? ['Prospect', 'Status', 'Interested in', 'Mobile', 'Next follow-up', '', '']
      : ['Client', 'AUM', 'SIP / month', 'Next follow-up']).forEach(function (t) { th.append(el('span', null, t)); });
    table.append(th);
    rows.forEach(function (r) {
      var d = details(r.client);
      var tr = el('div', 'cl-tr');
      tr.setAttribute('role', 'button'); tr.tabIndex = 0;
      var name = el('span', 'cl-name', r.client);
      if (!pros && category(r.client) === 'prospect') name.append(el('span', 'cl-tag', 'Prospect'));
      var next = el('span', null, r.nextFollow && window.ADVfmt ? window.ADVfmt.date(r.nextFollow) : '—');
      if (pros) {
        var edit = el('button', 'cl-edit', 'Edit');
        edit.type = 'button';
        edit.addEventListener('click', function (e) { e.stopPropagation(); editing = { client: r.client }; dash.draw('cl-browse'); });
        var ob = el('button', 'adv-btn small cl-onboard', 'Onboarded');
        ob.type = 'button';
        ob.title = 'Now a client: move to Existing clients';
        ob.addEventListener('click', function (e) { e.stopPropagation(); onboard(r.client, ob); });
        tr.append(name, el('span', null, d.prospectStatus || 'New'), el('span', null, d.interest || '—'), el('span', null, r.mobile || '—'), next, edit, ob);
      } else {
        tr.append(name, el('span', 'cl-num', INR(r.aum)), el('span', 'cl-num', INR(r.sip)), next);
      }
      var open = function () { window.ADVselect(r.client, true); };
      tr.addEventListener('click', open);
      tr.addEventListener('keydown', function (e) { if (e.key === 'Enter') open(); });
      table.append(tr);
    });
    box.append(table);
  });

  // ---- category on the profile, and the choice in Client details ---------------------------------------------------
  function decorateProfile() {
    var name = window.ADV && window.ADV.selected;
    var tags = document.querySelector('.cp-tags');
    if (!name || !tags || tags.querySelector('.cp-tag-cat')) return;
    var c = category(name);
    var t = el('span', 'cp-tag cp-tag-cat' + (c === 'prospect' ? ' is-new' : ''), LABEL[c]);
    if (c === 'prospect') {   // edit the prospect from their card too
      var e = el('button', 'cp-link cl-card-edit', 'Edit prospect');
      e.type = 'button';
      e.addEventListener('click', function () { var n = name; window.ADV.selected = null; body.classList.add('adv-off');
        cat = 'prospect'; editing = { client: n }; dash.draw('card'); dash.draw('cl-browse'); });
      tags.insertBefore(e, tags.firstChild);
      var ob = el('button', 'adv-btn small cl-onboard', 'Onboarded');
      ob.type = 'button';
      ob.title = 'Now a client: move to Existing clients';
      ob.addEventListener('click', function () { onboard(name, ob).then(function () { dash.draw('card'); }); });
      tags.insertBefore(ob, tags.firstChild);
    }
    tags.insertBefore(t, tags.firstChild);
  }
  new MutationObserver(decorateProfile).observe(body, { childList: true, subtree: true });

  var form = $('#detail-form .adv-form');
  if (form) {
    var lab = el('label');
    lab.append(document.createTextNode('Category'));
    var sel = el('select', 'dash-select adv-input');
    sel.id = 'd-category';
    sel.innerHTML = '<option value="existing">Existing client</option><option value="prospect">Prospect</option>';
    lab.append(sel);
    var saveRow = form.querySelector('.full.adv-row');
    form.insertBefore(lab, saveRow);
    sel.addEventListener('change', async function () {
      var name = window.ADV && window.ADV.selected;
      if (!name) return;
      try { var c = await ctx(); await saveDetails(c, name, { category: sel.value }); }
      catch (e) { /* the save bar shows the error */ }
    });
  }

  // ---- navigation: back link, Esc, browser Back --------------------------------------------------------------------
  var back = el('button', 'cl-back');
  back.type = 'button';
  back.innerHTML = '<span aria-hidden="true">←</span> <span class="cl-back-lbl">Back to clients</span>';
  body.insertBefore(back, body.firstChild);
  var cameFrom = null;   // the tab the client was opened from, when it wasn't Clients

  var restoring = false;
  function currentTab() { var t = document.querySelector('.as-tab.is-on'); return t ? t.dataset.tab : 'today'; }
  function push(state) {
    if (restoring) return;
    var s = history.state && history.state.armspace;
    if (s && s.tab === state.tab && s.client === state.client) return;
    history.pushState({ armspace: state }, '');
  }

  function closeClient(opts) {
    window.ADV = window.ADV || {};
    window.ADV.selected = null;
    body.classList.add('adv-off');
    pick.value = '';
    dash.draw('card'); dash.draw('cl-browse');
    if (!opts || opts.focus !== false) pick.focus({ preventScroll: true });
  }
  function goBack() {
    if (history.state && history.state.armspace && history.state.armspace.client) { history.back(); return; }
    if (cameFrom) { var t = cameFrom; cameFrom = null; window.ArmSpaceTracker.show(t); }
    else { closeClient(); window.scrollTo({ top: 0 }); }
  }
  back.addEventListener('click', goBack);
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape' || !window.ADV || !window.ADV.selected || currentTab() !== 'clients') return;
    if (document.querySelector('.as-dd-panel:not([hidden])') || document.querySelector('.lg-menu:not([hidden])')) return;
    goBack();
  });

  var origShow = window.ArmSpaceTracker.show;
  window.ArmSpaceTracker.show = function (id, target) {
    origShow(id, target);
    push({ tab: id, client: id === 'clients' && window.ADV ? window.ADV.selected || null : null });
  };
  document.querySelectorAll('.as-tab').forEach(function (b) {
    b.addEventListener('click', function () { push({ tab: b.dataset.tab, client: null }); if (b.dataset.tab === 'clients') cameFrom = null; });
  });

  function wrapSelect() {
    if (!window.ADVselect || window.ADVselect.__armspace) return !!window.ADVselect;
    var orig = window.ADVselect;
    window.ADVselect = function (name, scroll) {
      var from = currentTab();
      var ok = orig.apply(this, arguments);
      if (ok) {
        cameFrom = from !== 'clients' ? from : cameFrom;
        back.querySelector('.cl-back-lbl').textContent = cameFrom ? 'Back to ' + (document.querySelector('#as-tab-' + cameFrom) || {}).textContent : 'Back to clients';
        if (currentTab() !== 'clients') origShow('clients');
        var dc = document.querySelector('#d-category');
        if (dc) dc.value = category(name);
        push({ tab: 'clients', client: name });
        dash.draw('cl-browse');
        window.scrollTo({ top: 0 });
      }
      return ok;
    };
    window.ADVselect.__armspace = true;
    return true;
  }
  if (!wrapSelect()) { var tries = 0, t = setInterval(function () { if (wrapSelect() || ++tries > 50) clearInterval(t); }, 100); }

  window.addEventListener('popstate', function (e) {
    var s = e.state && e.state.armspace;
    restoring = true;
    try {
      if (!s) { origShow('today'); closeClient({ focus: false }); return; }
      origShow(s.tab);
      if (s.tab === 'clients' && s.client) window.ADVselect(s.client, false);
      else if (s.tab === 'clients' || (window.ADV && window.ADV.selected)) { closeClient({ focus: false }); cameFrom = null; }
    } finally { restoring = false; }
  });
  history.replaceState({ armspace: { tab: currentTab(), client: null } }, '');
  dash.draw('cl-browse');
})();

// ---------------------------------------------------------------------------------------------------------------
// Less on screen: meetings show upcoming only (Completed / Cancelled behind a link), the duplicate charts and
// meeting tiles are parked out of sight, and Client details folds behind "Edit details".
// ---------------------------------------------------------------------------------------------------------------
(function () {
  if (!window.dash) return;
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  // meetings: footer link instead of the three-way switch
  var list = document.querySelector('#meeting-list'), seg = list && list.querySelector('.as-seg');
  if (list && seg) {
    var foot = el('div', 'mt-foot');
    list.append(foot);
    var btn = function (v) { return seg.querySelector('.as-seg-btn[data-view="' + v + '"]'); };
    var draw = function () {
      foot.replaceChildren();
      var on = seg.querySelector('.as-seg-btn.is-on');
      var cur = on ? on.dataset.view : 'upcoming';
      var n = function (v) { var b = btn(v); return b ? b.querySelector('.as-seg-n').textContent : '0'; };
      if (cur !== 'upcoming') {
        var head = el('p', 'mt-viewing', cur === 'done' ? 'Completed meetings' : 'Cancelled meetings');
        var back = el('button', 'lg-link', '← Upcoming');
        back.type = 'button';
        back.addEventListener('click', function () { btn('upcoming').click(); });
        foot.append(head, back);
        list.classList.add('is-history');
        return;
      }
      list.classList.remove('is-history');
      [['done', 'Completed'], ['cancelled', 'Cancelled']].forEach(function (v, i) {
        if (i) foot.append(el('span', 'mt-dot', '·'));
        var b = el('button', 'lg-link mt-link', v[1] + ' ' + n(v[0]));
        b.type = 'button';
        b.addEventListener('click', function () { btn(v[0]).click(); });
        foot.append(b);
      });
    };
    new MutationObserver(draw).observe(seg, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['class'] });
    draw();
  }
  // parked: the meeting tiles and the two status charts (Today and the figures above already say the same)
  ['#meetings', '#charts'].forEach(function (s) { var n = document.querySelector(s); if (n) n.hidden = true; });

  // client card: details fold away
  var det = document.querySelector('#detail-form');
  if (det) {
    var h = det.querySelector('.adv-h2');
    var tog = el('button', 'lg-link cd-toggle', 'Edit details');
    tog.type = 'button';
    tog.setAttribute('aria-expanded', 'false');
    if (h) { var row = el('div', 'cd-head'); h.replaceWith(row); row.append(h, tog); }
    det.classList.add('is-folded');
    tog.addEventListener('click', function () {
      var open = det.classList.toggle('is-folded') === false;
      tog.textContent = open ? 'Done' : 'Edit details';
      tog.setAttribute('aria-expanded', String(open));
    });
  }
})();

// Follow-ups & reviews: follow-ups are worked from the reminders at the top of the page, so the action list here is just "Reviews due".
(function () {
  var actions = document.querySelector('#actions');
  if (!actions) return;
  var rev = actions.querySelector('#tab-review');
  if (rev) rev.click();
  var tabs = actions.querySelector('.adv-tabs');
  if (tabs) tabs.hidden = true;
  var h = actions.querySelector('.adv-h2');
  if (h) h.textContent = 'Reviews due';
  var sub = actions.querySelector('.adv-sub');
  if (sub) sub.textContent = 'Clients whose quarterly review is due or past due. Click a name to open their card and book the review.';
})();

// ---------------------------------------------------------------------------------------------------------------
// Clients, simplified: no "Find a client" heading (the search box stays), no Client details form, and the
// conversation history sits beside "Log a conversation" where the details used to be. SIP is edited on the card.
// ---------------------------------------------------------------------------------------------------------------
(function () {
  var card = document.querySelector('#client-card');
  if (!card) return;
  var h = card.querySelector(':scope > .adv-h2');
  if (h) h.hidden = true;
  var det = card.querySelector('#detail-form');
  var hist = card.querySelector('#history'), list = card.querySelector('.adv-hist');
  if (det && hist && list) {
    var sep = hist.previousElementSibling;
    if (sep && sep.matches('hr.adv-sep')) sep.remove();
    var col = document.createElement('div');
    col.id = 'history-col';
    col.append(hist, list);
    det.replaceWith(col);
    det.hidden = true;
    col.after(det);  // kept (hidden) so the tracker's own code still finds its fields
  }
})();

// ---------------------------------------------------------------------------------------------------------------
// References: add, edit and delete them (the standalone page only shows totals). One row per reference:
// {client, referredName, status: Promised | Received | Converted, count, date, note}. The totals, "References by
// client" and the client card all read the same rows, so they update by themselves.
// ---------------------------------------------------------------------------------------------------------------
(function () {
  var section = document.querySelector('#references');
  if (!section || !window.dash) return;

  var STATUSES = ['Promised', 'Received', 'Converted'];
  var editing = null; // null = form closed, {} = new reference, {id, ...} = editing that reference

  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function today() { var d = istNow(); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
  async function db() {
    var res = await Promise.all([claude.use('db'), claude.use('user')]);
    return { db: res[0], uid: await res[1].id() };
  }
  function path(uid, id) { return 'data/users/' + uid + '/advisor/references' + (id ? '/' + id : ''); }
  function esc(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;'); }

  var card = el('div', 'adv-card');
  card.id = 'ref-list';
  card.style.marginTop = 'var(--cds-gap-md)';
  var head = el('div', 'as-meet-head');
  var h3 = el('h3', 'adv-h2', 'All references');
  var add = el('button', 'adv-btn small', '+ Add reference');
  add.type = 'button';
  add.addEventListener('click', function () { editing = {}; dash.draw('ref-list'); });
  head.append(h3, add);
  var form = el('div', 'as-meet-form');
  form.hidden = true;
  var scroll = el('div', 'adv-scroll');
  scroll.innerHTML = '<table class="adv-table as-ref-table"><thead><tr><th>Date</th><th>Client</th><th>Referred name</th>' +
    '<th>Status</th><th class="num">Count</th><th>Note</th><th></th></tr></thead><tbody data-draw="ref-list"></tbody></table>';
  card.append(head, form, scroll);
  var summary = section.querySelector('#ref-table');
  if (summary) summary.after(card); else section.appendChild(card);

  window.ADVaddReference = function (client) {  // from the client card: switch to Book & references, form open
    editing = { client: client || '' };
    dash.draw('ref-list');
    if (window.ArmSpaceTracker) window.ArmSpaceTracker.show('book', '#ref-list');
    else card.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  function options(values, current) {
    var all = values.slice();
    if (current && all.indexOf(current) < 0) all.unshift(current);
    return all.map(function (v) { return '<option' + (v === current ? ' selected' : '') + '>' + esc(v) + '</option>'; }).join('');
  }

  function drawForm() {
    form.replaceChildren();
    form.hidden = !editing;
    if (!editing) return;
    var r = editing;
    form.innerHTML =
      '<div class="as-form-title">' + (r.id ? 'Edit reference' : 'New reference') + '</div>' +
      '<div class="as-form-grid">' +
      '<label>Referred by (client)<input class="adv-input" name="client" list="adv-client-list" autocomplete="off" placeholder="Client name"></label>' +
      '<label>Referred name<input class="adv-input" name="referredName" autocomplete="off" placeholder="Who they referred"></label>' +
      '<label>Status<select class="dash-select adv-input" name="status">' + options(STATUSES, r.status || 'Received') + '</select></label>' +
      '<label>Date<input class="adv-input" name="date" type="date" min="2000-01-01" max="2100-12-31"></label>' +
      '<label>How many people<input class="adv-input" name="count" type="number" min="1" step="1"></label>' +
      '<label class="as-span2">Note<textarea class="adv-area" name="note" rows="2" placeholder="e.g. Colleague, interested in SIP"></textarea></label>' +
      '</div><div class="as-form-acts"><button type="button" class="adv-btn" data-act="save">' + (r.id ? 'Save changes' : 'Add reference') +
      '</button><button type="button" class="adv-btn ghost" data-act="close">Cancel</button><span class="as-form-msg" role="status"></span></div>';
    var f = function (n) { return form.querySelector('[name="' + n + '"]'); };
    f('client').value = r.client != null ? r.client : (window.ADV && window.ADV.selected) || '';
    f('referredName').value = r.referredName || '';
    f('date').value = r.date || today();
    f('count').value = r.count || 1;
    f('note').value = r.note || '';
    form.querySelector('[data-act="close"]').addEventListener('click', function () { editing = null; dash.draw('ref-list'); });
    form.querySelector('[data-act="save"]').addEventListener('click', async function (e) {
      var msg = form.querySelector('.as-form-msg');
      var row = { client: f('client').value.trim(), referredName: f('referredName').value.trim(), status: f('status').value,
                  date: f('date').value, count: Math.max(1, Math.round(Number(f('count').value) || 1)), note: f('note').value.trim() };
      if (!row.client) { msg.textContent = 'Enter the client who referred.'; f('client').focus(); return; }
      if (!/^\d{4}-\d{2}-\d{2}$/.test(row.date)) { msg.textContent = 'Pick a date.'; f('date').focus(); return; }
      e.target.disabled = true;
      try {
        var c = await db();
        if (r.id) await c.db.doc(path(c.uid, r.id)).update(Object.assign(row, { updatedAt: new Date().toISOString() }));
        else await c.db.collection(path(c.uid)).add(Object.assign(row, { createdAt: new Date().toISOString() }));
        editing = null;
        dash.draw('ref-list');
      } catch (err) { e.target.disabled = false; msg.textContent = 'That wasn’t saved. Please try again.'; }
    });
    setTimeout(function () { (r.client ? f('referredName') : f('client')).focus(); }, 0);
  }

  function confirmButton(label, armedLabel, onGo) {
    var b = el('button', 'adv-btn small ghost', label);
    b.type = 'button';
    b.addEventListener('click', function (e) {
      e.stopPropagation();
      if (b.dataset.armed !== '1') { b.dataset.armed = '1'; b.textContent = armedLabel; b.classList.add('is-armed'); return; }
      onGo(b);
    });
    return b;
  }

  dash.draw('ref-list', function (tbody) {
    drawForm();
    tbody.replaceChildren();
    var res = dash.data('references');
    var rows = ((res && res.data) || []).slice().sort(function (a, b) {
      return String(b.date || '').localeCompare(String(a.date || '')) || String(a.client || '').localeCompare(String(b.client || ''));
    });
    if (!rows.length) {
      var tr0 = el('tr'), td0 = el('td', 'adv-empty', 'No references yet. Use “+ Add reference” to record one.');
      td0.colSpan = 7; tr0.appendChild(td0); tbody.appendChild(tr0); return;
    }
    rows.forEach(function (r) {
      var tr = el('tr');
      if (editing && editing.id === r.id) tr.className = 'is-editing';
      var cell = function (text, cls) { var td = el('td', cls, text == null || text === '' ? '—' : String(text)); tr.appendChild(td); return td; };
      cell(r.date ? window.ADVfmt.date(r.date) : '', 'nowrap');
      var who = cell(r.client, 'nowrap');
      if (r.client) { who.classList.add('as-link'); who.addEventListener('click', function () { if (window.ADVselect) window.ADVselect(r.client, true); }); }
      cell(r.referredName, 'wrap');
      var st = el('td'); st.appendChild(window.ADVfmt.pill(r.status || 'Received'));
      st.firstChild.className = 'adv-pill ' + (r.status === 'Converted' ? 's-ok' : r.status === 'Promised' ? 's-warn' : 's-muted');
      tr.appendChild(st);
      cell(String(Number(r.count) || 1), 'num');
      cell(r.note, 'wrap');
      var acts = el('td', 'as-ref-acts adv-noprint');
      var edit = el('button', 'adv-btn small ghost', 'Edit');
      edit.type = 'button';
      edit.addEventListener('click', function () { editing = Object.assign({}, r); dash.draw('ref-list'); form.scrollIntoView({ block: 'nearest' }); });
      acts.append(edit, confirmButton('Delete', 'Click again to delete', async function (b) {
        b.disabled = true;
        try { var c = await db(); await c.db.doc(path(c.uid, r.id)).delete(); if (editing && editing.id === r.id) editing = null; }
        catch (e) { b.disabled = false; b.textContent = 'Could not delete'; }
      }));
      tr.appendChild(acts);
      tbody.appendChild(tr);
    });
  });
})();

// ---------------------------------------------------------------------------------------------------------------
// Conversation history: each logged conversation can be edited in place (date, mode, outcome, what was discussed,
// next step, the follow-up date the client asked for) as well as deleted. Replaces how the history is drawn.
// ---------------------------------------------------------------------------------------------------------------
(function () {
  if (!window.dash) return;
  var MODES = ['Call', 'Meeting', 'Video Call', 'WhatsApp', 'Email', 'SMS'];
  var OUTCOMES = ['', 'Interested', 'Needs Time', 'Callback Requested', 'Documents Pending', 'Invested', 'SIP', 'Lumpsum',
                  'No Response', 'Not Interested'];
  var editingId = null;

  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function esc(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;'); }
  function options(values, current) {
    var all = values.slice();
    if (current && all.indexOf(current) < 0) all.push(current);
    return all.map(function (v) { return '<option value="' + esc(v) + '"' + (v === (current || '') ? ' selected' : '') + '>' + (v ? esc(v) : '—') + '</option>'; }).join('');
  }
  async function db() {
    var res = await Promise.all([claude.use('db'), claude.use('user')]);
    return { db: res[0], uid: await res[1].id() };
  }
  function path(uid, id) { return 'data/users/' + uid + '/advisor/interactions/' + id; }

  function editForm(li, r) {
    var form = el('div', 'as-meet-form as-hist-form');
    form.innerHTML =
      '<div class="as-form-grid">' +
      '<label>Date of connect<input class="adv-input" name="date" type="date" min="2000-01-01" max="2100-12-31"></label>' +
      '<label>Mode<select class="dash-select adv-input" name="mode">' + options(MODES, r.mode || 'Call') + '</select></label>' +
      '<label>Outcome<select class="dash-select adv-input" name="outcome">' + options(OUTCOMES, r.outcome || '') + '</select></label>' +
      '<label>Follow-up date (if client asked)<input class="adv-input" name="followUp" type="date" min="2000-01-01" max="2100-12-31"></label>' +
      '<label class="as-span2">What was discussed<textarea class="adv-area" name="discussion" rows="3"></textarea></label>' +
      '<label class="as-span2">Next step agreed<input class="adv-input" name="nextStep"></label>' +
      '</div><div class="as-form-acts"><button type="button" class="adv-btn" data-act="save">Save changes</button>' +
      '<button type="button" class="adv-btn ghost" data-act="close">Cancel</button><span class="as-form-msg" role="status"></span></div>';
    var f = function (n) { return form.querySelector('[name="' + n + '"]'); };
    f('date').value = r.date || '';
    f('followUp').value = r.followUp || '';
    f('discussion').value = r.discussion || '';
    f('nextStep').value = r.nextStep || '';
    form.querySelector('[data-act="close"]').addEventListener('click', function () { editingId = null; dash.draw('history'); });
    form.querySelector('[data-act="save"]').addEventListener('click', async function (e) {
      var msg = form.querySelector('.as-form-msg');
      var row = { date: f('date').value, mode: f('mode').value, outcome: f('outcome').value, followUp: f('followUp').value,
                  discussion: f('discussion').value.trim(), nextStep: f('nextStep').value.trim() };
      if (!/^\d{4}-\d{2}-\d{2}$/.test(row.date)) { msg.textContent = 'Pick the date of the conversation.'; f('date').focus(); return; }
      if (row.followUp && !/^\d{4}-\d{2}-\d{2}$/.test(row.followUp)) { msg.textContent = 'Please enter a valid follow-up date.'; f('followUp').focus(); return; }
      e.target.disabled = true;
      try {
        var c = await db();
        editingId = null;
        await c.db.doc(path(c.uid, r.id)).update(Object.assign(row, { editedAt: new Date().toISOString() }));
      } catch (err) { editingId = r.id; e.target.disabled = false; msg.textContent = 'That wasn’t saved. Please try again.'; }
    });
    li.appendChild(form);
    setTimeout(function () { f('discussion').focus(); }, 0);
  }

  dash.draw('history', function (ul) {
    ul.replaceChildren();
    var name = window.ADV && window.ADV.selected; if (!name) return;
    var res = dash.data('interactions');
    var msgLi = function (t, cls) { var li = el('li', cls, t); ul.appendChild(li); };
    if (res.status !== 'ok') { msgLi(res.status === 'error' ? 'History could not load.' : 'Loading…'); return; }
    var list = res.data.filter(function (r) { return r.client === name; }).sort(function (a, b) {
      return String(b.date).localeCompare(String(a.date)) || String(b.savedAt || '').localeCompare(String(a.savedAt || ''));
    });
    if (editingId && !list.some(function (r) { return r.id === editingId; })) editingId = null; // another client opened
    if (!list.length) { msgLi('No conversations logged yet for this client.', 'adv-empty'); return; }
    list.forEach(function (r) {
      var li = el('li', editingId === r.id ? 'is-editing' : '');
      var meta = el('div', 'meta');
      meta.append(el('b', null, window.ADVfmt.date(r.date)), el('span', null, [r.mode, r.outcome].filter(Boolean).join(' · ')));
      if (r.followUp) meta.appendChild(el('span', null, 'Asked follow-up: ' + window.ADVfmt.date(r.followUp)));
      if (r.granolaId) {
        var src = el('span', 'as-gsrc', 'Granola meeting');
        if (r.meetingTitle) src.title = r.meetingTitle;
        meta.appendChild(src);
      }
      if (r.editedAt) meta.appendChild(el('span', 'as-edited', 'edited'));
      var acts = el('span', 'as-hist-acts adv-noprint');
      if (editingId !== r.id) {
        var edit = el('button', 'adv-btn ghost small', 'Edit');
        edit.type = 'button';
        edit.addEventListener('click', function () { editingId = r.id; dash.draw('history'); });
        acts.appendChild(edit);
      }
      var del = el('button', 'adv-btn ghost small as-del', 'Delete');
      del.type = 'button';
      del.addEventListener('click', async function () {
        if (del.dataset.armed !== '1') { del.dataset.armed = '1'; del.textContent = 'Click again to delete'; return; }
        del.disabled = true;
        try { var c = await db(); if (editingId === r.id) editingId = null; await c.db.doc(path(c.uid, r.id)).delete(); }
        catch (e) { del.disabled = false; del.textContent = 'Could not delete'; }
      });
      acts.appendChild(del);
      meta.appendChild(acts);
      li.appendChild(meta);
      if (editingId === r.id) { editForm(li, r); ul.appendChild(li); return; }
      if (r.discussion) li.appendChild(el('div', 'txt', r.discussion));
      // the next step isn't shown in the history (it stays saved, in Edit and on the client card)
      ul.appendChild(li);
    });
  });
})();

// ---- Update AUM / SIP from the back office's reports (.xlsx) -------------------------------------------------------
// More -> "Update AUM / SIP from report": pick the Investor Report (AUM) or the SIP Investor Report (total SIP per
// investor), see what would change (nothing is saved yet), then Apply. The server reads which report it is, matches
// each investor to a client in this RM's own tracker and saves the figures (backend/investor_report.py); the page then
// reloads the tracker so every card and total shows them.
(function () {
  var btn = document.getElementById('trk-aum');
  if (!btn) return;
  var URL_ = '/api/tracker/investor-report';
  var F = function () { return window.ADVfmt; };
  var inr = function (v) { return F() ? F().inrSym(v || 0) : String(v || 0); };
  var day = function (s) { return s && F() ? F().date(s) : ''; };
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }

  var picker = el('input');
  picker.type = 'file';
  picker.accept = '.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
  picker.hidden = true;
  document.body.append(picker);
  btn.addEventListener('click', function () { picker.value = ''; picker.click(); });

  var dlg = el('dialog', 'ir-dlg');
  dlg.setAttribute('aria-labelledby', 'ir-title');
  document.body.append(dlg);
  dlg.addEventListener('cancel', function (e) { if (dlg.dataset.busy === '1') e.preventDefault(); });

  async function send(file, apply, opts) {
    opts = opts || {};
    var body = new FormData();
    body.append('file', file);
    var q = '?apply=' + !!apply + '&add_new=' + !!opts.addNew + '&zero_missing=' + !!opts.zeroMissing;
    var r = await fetch(URL_ + q, { method: 'POST', body: body, credentials: 'same-origin' });
    var out = await r.json().catch(function () { return {}; });
    if (!r.ok) throw new Error(out.detail || ('The report could not be read (' + r.status + ').'));
    return out;
  }

  function shell(title, sub) {
    dlg.replaceChildren();
    var h = el('h2', null, title);
    h.id = 'ir-title';
    dlg.append(h, el('p', 'ir-sub', sub));
    return dlg;
  }

  picker.addEventListener('change', async function () {
    var file = picker.files && picker.files[0];
    if (!file) return;
    shell('Update from back-office report', file.name).append(el('p', 'ir-wait', 'Reading the report…'));
    if (!dlg.open) dlg.showModal();
    try { show(file, await send(file, false)); } catch (e) { fail(file, e.message); }
  });

  function fail(file, msg) {
    shell('Update from back-office report', file.name).append(el('p', 'ir-warn is-bad', msg), actions(null));
  }

  function actions(onApply, label) {
    var row = el('div', 'ir-acts');
    var msg = el('span', 'ir-msg');
    msg.setAttribute('role', 'status');
    if (onApply) {
      var go = el('button', 'adv-btn', label || 'Apply');
      go.type = 'button';
      go.addEventListener('click', function () { onApply(go, msg); });
      row.append(go);
    }
    var cancel = el('button', 'adv-btn ghost', onApply ? 'Cancel' : 'Close');
    cancel.type = 'button';
    cancel.addEventListener('click', function () { dlg.close(); });
    row.append(cancel, msg);
    return row;
  }

  function line(list, text, extra) {
    var li = el('li', null, text);
    if (extra) li.append(extra);
    list.append(li);
    return li;
  }

  function names(items, fmt) {
    var d = el('details', 'ir-names');
    d.append(el('summary', null, 'Show'));
    var ul = el('ul');
    items.forEach(function (x) { ul.append(el('li', null, fmt(x))); });
    d.append(ul);
    return d;
  }

  function check(text, on) {
    var box = el('input');
    box.type = 'checkbox';
    box.checked = !!on;
    var lab = el('label', 'ir-check');
    lab.append(box, document.createTextNode(' ' + text));
    return { box: box, label: lab };
  }

  function show(file, p) {
    var L = p.label, sip = p.kind === 'sip';
    var box = shell(sip ? 'Update SIP from SIP investor report' : 'Update AUM from investor report',
      file.name + (p.report_date ? ' · report date ' + day(p.report_date) : '') + ' · ' + plural(p.investors, 'investor', 'investors'));
    if (sip) box.append(el('p', 'ir-note-p', 'Each client’s SIP becomes the total of all their SIPs in the report.'));
    var matched = p.updated.length + p.unchanged;
    if (p.investors && p.match_rate < 0.5) {
      box.append(el('p', 'ir-warn is-bad', 'Only ' + matched + ' of the ' + p.investors + ' investors in this report are in ' +
        'your tracker. Check that this is your own report before you apply it.'));
    }
    if (p.older_than_last) {
      box.append(el('p', 'ir-warn', 'This report (' + day(p.report_date) + ') is older than the one you applied last (' +
        day(p.last_report_date) + '). Applying it puts the older figures back.'));
    }

    var ul = el('ul', 'ir-sum');
    line(ul, p.updated.length ? plural(p.updated.length, 'client gets', 'clients get') + ' a new ' + L
      : 'No ' + L + ' figures change');
    if (p.unchanged) line(ul, plural(p.unchanged, 'client is', 'clients are') + ' already up to date');
    if (p.converted.length) line(ul, plural(p.converted.length, 'prospect now has', 'prospects now have') + ' ' + L +
      ' and becomes an existing client', names(p.converted, String));
    var add = null, zero = null;
    if (p.new.length) {
      add = check('Add them to my client list', p.match_rate >= 0.5);
      line(ul, plural(p.new.length, 'investor isn’t', 'investors aren’t') + ' in your tracker (' + inr(p.total_new) + ')',
        names(p.new, function (x) { return x.name + ' · ' + inr(x.value); })).append(add.label);
    }
    if (p.missing_with_value.length) {
      zero = check(sip ? 'Their SIPs have stopped: set their SIP to ₹0' : 'Set their AUM to ₹0', false);
      line(ul, plural(p.missing_with_value.length, 'client has', 'clients have') + ' a ' + L + ' in your tracker but ' +
        (p.missing_with_value.length === 1 ? 'isn’t' : 'aren’t') + ' in this report (' + inr(p.total_missing) + ')',
        names(p.missing_with_value, function (x) { return x.client + ' · ' + inr(x.value); })).append(zero.label);
    }
    var others = p.missing.length - p.missing_with_value.length;
    if (others > 0) line(ul, plural(others, 'other client isn’t', 'other clients aren’t') + ' in this report' +
      (sip ? ' (no SIP recorded for them, nothing changes)' : ': their AUM stays as it is'),
      names(p.missing.filter(function (c) { return !p.missing_with_value.some(function (x) { return x.client === c; }); }), String));
    if (p.unclear.length) line(ul, plural(p.unclear.length, 'investor was', 'investors were') + ' left alone because the match is unclear',
      names(p.unclear, function (x) { return x.name + ': ' + x.reason; }));
    if (p.skipped.length) line(ul, plural(p.skipped.length, 'row was', 'rows were') + ' skipped',
      names(p.skipped, function (x) { return x.name + ': ' + x.reason; }));
    box.append(ul);

    var total = el('p', 'ir-total');
    var paint = function () {
      var after = p.total_after + (add && add.box.checked ? p.total_new : 0) - (zero && zero.box.checked ? p.total_missing : 0);
      total.textContent = (sip ? 'Total monthly SIP: ' : 'Total AUM: ') + inr(p.total_before) + ' → ' + inr(after);
    };
    paint();
    [add, zero].forEach(function (c) { if (c) c.box.addEventListener('change', paint); });
    box.append(total);

    if (p.updated.length) {
      var d = el('details', 'ir-changes');
      d.append(el('summary', null, 'See the ' + plural(p.updated.length, 'change', 'changes')));
      var wrap = el('div', 'ir-table');
      var t = el('table');
      var head = el('tr');
      ['Client', 'Now', 'From report', 'Change'].forEach(function (h, i) { head.append(el('th', i ? 'num' : null, h)); });
      var thead = el('thead');
      thead.append(head);
      t.append(thead);
      var tb = el('tbody');
      p.updated.forEach(function (x) {
        var tr = el('tr');
        var name = el('td', null, x.client);
        if (sip) name.append(el('span', 'ir-note', ' · ' + plural(x.count, 'SIP', 'SIPs')));
        if (x.matched_by === 'mobile') name.append(el('span', 'ir-note', ' (matched by mobile: ' + x.report_name + ')'));
        var diff = x.new - x.old;
        tr.append(name, el('td', 'num', inr(x.old)), el('td', 'num', inr(x.new)),
          el('td', 'num ' + (diff < 0 ? 'is-down' : 'is-up'), (diff < 0 ? '−' : '+') + inr(Math.abs(diff))));
        tb.append(tr);
      });
      t.append(tb);
      wrap.append(t);
      d.append(wrap);
      box.append(d);
    }

    var nothing = !p.updated.length && !p.converted.length && !p.new.length && !p.missing_with_value.length;
    box.append(actions(nothing ? null : async function (go, msg) {
      go.disabled = true; go.textContent = 'Saving…'; dlg.dataset.busy = '1'; msg.textContent = '';
      try {
        if (window.AStracker) await window.AStracker.idle();  // the page's own unsaved changes go first
        var res = await send(file, true, { addNew: add && add.box.checked, zeroMissing: zero && zero.box.checked });
        if (window.AStracker) await window.AStracker.reload();
        var bits = [plural(res.updated, 'client', 'clients') + ' updated'];
        if (res.added) bits.push(res.added + ' added');
        if (res.zeroed) bits.push(res.zeroed + ' set to ₹0');
        if (window.AStracker) window.AStracker.status(res.label + ' from the report of ' + day(res.report_date) + ': ' + bits.join(', '));
        dlg.dataset.busy = ''; dlg.close();
      } catch (e) {
        dlg.dataset.busy = ''; go.disabled = false; go.textContent = 'Try again'; msg.textContent = e.message;
      }
    }, 'Apply'));
  }
})();
