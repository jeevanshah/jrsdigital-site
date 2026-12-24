/* Finishes every plan row on the site (deals, speed, mobile and provider pages)
   from the markup already there, then adds the details panel and side-by-side
   compare. No data of its own: everything shown is read from the row, so the
   price bot and the page scripts stay the single source. Safe to run on rows
   that were finished earlier and saved by scripts/prerender.py. */
(function () {
  'use strict';
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var txt = function (el) { return el ? el.textContent.replace(/\s+/g, ' ').trim() : ''; };
  var num = function (s) { var m = String(s || '').replace(/,/g, '').match(/\$?\s*(-?\d+(?:\.\d+)?)/); return m ? parseFloat(m[1]) : 0; };
  var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };
  var money = function (n) { return '$' + n.toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ','); };
  var whole = function (n) { return '$' + Math.floor(n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ','); };
  var split = function (s) { return s.replace(/^\$([\d,]+)(?:\.(\d\d))?$/, function (_, a, b) { return '<i>$</i>' + a.replace(/,/g, '').replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (b ? '<i><s>.</s>' + b + '</i>' : ''); }); };
  var UNIT = { '/mo': 'a month', '/month': 'a month', '/mth': 'a month', '/year': 'a year', '/yr': 'a year', '/wk': 'a week' };
  var unit = function (s) { s = (s || '').trim(); return UNIT[s] || (s ? s.replace(/^\/\s*(\d+)\s*mo$/, 'every $1 months').replace(/^\/\s*/, 'every ') : 'a month'); };
  /* what the visitor pays now: each page type keeps its own saved figure, and an
     internet bill is never compared with a SIM */
  function mine(sim) {
    var phone = document.body.hasAttribute('data-mobile-page'), tier = document.body.hasAttribute('data-speed-tier-page');
    if (!!sim !== phone) return 0;
    try { var n = parseFloat(window.localStorage.getItem(phone || tier ? 'jrs_user_cost' : 'dealsMyMonthlyPrice')); return n > 0 ? n : 0; } catch (e) { return 0; }
  }

  /* ---- read one row into plain facts ---- */
  function read(a) {
    var g = function (s) { return $(s, a); }, link = g('.deal-link'), p = g('.deal-cell-promo'), f = g('.deal-cell-after');
    var cap = p ? (p.getAttribute('data-was') || txt($('.deal-cell-caption', p))) : '', un = (p ? txt($('small', p)) : '/mo').replace(/^\/(month|mth)$/, '/mo');
    var d = { name: txt(g('.deal-provider-name')), plan: txt(g('.deal-plan-tier')), logo: g('.deal-provider-logo') ? g('.deal-provider-logo').getAttribute('src') : '', now: num(txt($('.deal-price-orange', p || a))), unit: un, cap: cap, after: num(txt($('.deal-price-navy', f || a))), afterUnit: f ? txt($('small', f)) : '/mo', afterCap: f ? (f.getAttribute('data-was') || txt($('.deal-cell-caption', f))) : '', avg: f ? txt($('.deal-cell-subnote', f)) : '', y1: num(txt(g('.deal-price-total'))), six: num(txt(g('.deal-cell-sixmonth .deal-price-navy'))), save: num(txt(g('.deal-savings-amt'))), pct: txt(g('.deal-savings-pct')).replace(/^Save /, ''), speed: txt(g('.deal-cell-speed .deal-cell-value')), speedCap: g('.deal-cell-speed') ? (g('.deal-cell-speed').getAttribute('data-was') || txt(g('.deal-cell-speed .deal-cell-caption'))) : '', chip: txt(g('.deal-tier-chip')), top: txt(g('.deal-top-badge')), cta: link ? txt(link) : '', href: link ? link.href : '' };
    var m = cap.match(/for (\d+) mo/); d.months = m ? +m[1] : 0; d.monthly = un === '/mo' && d.afterUnit === '/mo' && !/equiv/.test(d.afterCap); d.key = d.name + '|' + d.plan + '|' + d.now + '|' + d.y1;
    d.y2 = d.monthly && d.months <= 12 ? d.y1 + 12 * d.after : 0; return d;
  }
  function when(n) { var t = new Date(); t.setDate(1); t.setMonth(t.getMonth() + n); return t; }

  var picked = [];
  function label(d) { return '<label class="j-cmp"><input type="checkbox" data-j-cmp="' + esc(d.key) + '"><span class="j-vh">Compare<span class="j-pn"> ' + esc(d.name + ' ' + d.plan) + '</span></span></label>'; }

  function finish(a) {
    if (a.classList.contains('j-on')) { vs(a); return; }
    var d = read(a), row = $('.deal-row', a), p = $('.deal-cell-promo', a), f = $('.deal-cell-after', a), sp = $('.deal-cell-speed', a), t = $('.deal-cell-total', a), act = $('.deal-cell-action', a);
    if (!row || !p || !f || !t) return;
    a.classList.add('j-on');
    $$('.deal-price-orange,.deal-price-navy,.deal-price-total', a).forEach(function (el) { var n = el.firstChild; if (n && n.nodeType === 3 && /^\$[\d,]+(\.\d\d)?$/.test(n.nodeValue.trim())) { var s = document.createElement('span'); s.innerHTML = split(n.nodeValue.trim()); el.replaceChild(s, n); } });
    p.setAttribute('data-was', d.cap); p.setAttribute('data-j', 'Now'); t.setAttribute('data-j', 'First year');
    var pc = $('.deal-cell-caption', p); if (pc) { pc.textContent = unit(d.unit); pc.title = d.cap; }
    var fc = $('.deal-cell-caption', f); f.setAttribute('data-was', d.afterCap); if (fc) fc.textContent = /equiv/.test(d.afterCap) ? 'a month, averaged' : d.avg ? d.avg.replace(/^≈/, '').replace('/mo avg', ' a month') : unit(d.afterUnit);
    if (d.monthly) {
      var leaf = document.createElement('span'); leaf.className = 'j-leaf';
      if (d.after > d.now + .004) { a.classList.add('is-rise'); var w = when(d.months); leaf.innerHTML = d.months ? '<b>' + MON[w.getMonth()] + '</b><span aria-hidden="true">’' + String(w.getFullYear()).slice(2) + '</span>' : '<b>Then</b><span aria-hidden="true">↑</span>'; leaf.title = d.months ? 'Price goes up after ' + d.months + ' months' : 'Introductory price, end date not listed'; f.insertBefore(leaf, f.firstChild); }
      else if (Math.abs(d.after - d.now) < .005) { a.classList.add('is-flat'); leaf.innerHTML = '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9h12M4 15h16M17 12l3 3-3 3"/></svg>'; f.insertBefore(leaf, f.firstChild); }
    }
    if (sp) {
      sp.setAttribute('data-was', d.speedCap); var m = d.speed.match(/^~?([\d.]+)(?:\/\d+)?\s*Mbps/), v = $('.deal-cell-value', sp), c = $('.deal-cell-caption', sp), tier = (d.chip + ' ' + d.plan).match(/(\d{2,4})(?:\/\d+)?/);
      if (m) { var mb = Math.round(+m[1]), real = /evening/i.test(d.speedCap), r = tier ? Math.min(1, mb / +tier[1]) : 1; v.textContent = String(mb); c.textContent = 'Mbps'; sp.title = d.speed + (real ? ' in the evening' : ', speed tier only'); if (real && r < .9) sp.classList.add('is-slow'); v.insertAdjacentHTML('beforebegin', ''); sp.insertAdjacentHTML('afterbegin', '<svg class="j-dial" viewBox="0 0 48 28" aria-hidden="true"' + (real ? '' : ' style="opacity:.4"') + '><path d="M4 25a20 20 0 0 1 40 0" pathLength="100"/><path d="M4 25a20 20 0 0 1 40 0" pathLength="100" stroke-dasharray="' + Math.round(r * 100) + ' 100"/></svg>'); }
      else { sp.classList.add('is-words'); if (c) c.textContent = c.textContent.replace(/ Network$/, '').replace(/ • /, ', '); }
    }
    if (d.top) t.setAttribute('data-top', d.top);
    vs(a);
    row.insertAdjacentHTML('afterbegin', label(d));
    if (act) act.insertAdjacentHTML('beforeend', '<button type="button" class="j-more" aria-label="Show details: ' + esc(d.name + ' ' + d.plan) + '"><span>Details</span><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg></button>');
    sync(a);
  }
  /* line under the first-year price: lowest, and the gap to what you pay now */
  function vs(a) {
    var t = $('.deal-cell-total', a), body = t && $('.deal-cell-body', t); if (!body) return; var el = $('.j-vs', t), top = t.getAttribute('data-top') || '', y = mine(!!$('.is-words', a)) * 12, d = num(txt($('.deal-price-total', t))), sv = num(txt($('.deal-savings-amt', a)));
    if (!el) { el = document.createElement('span'); el.className = 'j-vs'; body.appendChild(el); }
    var lead = /^Lowest/.test(top) ? 'Lowest' : /^Cheapest/.test(top) ? 'Cheapest' : /^Biggest/.test(top) ? 'Top saving' : '';
    var g = y ? whole(Math.abs(d - y)) + (d <= y ? ' less' : ' more') : sv >= 1 ? 'Save ' + whole(sv) : lead ? '' : 'first year';
    el.className = 'j-vs' + ((y && d > y) || (!y && !(sv >= 1)) ? ' is-more' : ''); el.innerHTML = (lead ? '<b title="' + esc(top) + '">' + lead + (g ? ', ' : '') + '</b>' : '') + esc(g);
  }
  function sync(root) { $$('[data-j-cmp]', root || document).forEach(function (i) { var on = picked.some(function (p) { return p.key === i.getAttribute('data-j-cmp'); }); i.checked = on; i.disabled = !on && picked.length > 2; }); }

  function heads() { $$('.deals-table-body').forEach(function (b) { var w = b.parentNode; if (!$('.j-hd', w)) { var mob = /Mobile SIM|GB/.test(txt($('.deal-tier-chip', b))) || document.body.hasAttribute('data-mobile-page'); b.insertAdjacentHTML('beforebegin', '<div class="j-hd" aria-hidden="true"><span>Compare</span><span>Plan</span><span>Offer</span><span>Now</span><span data-j-then>' + (document.body.hasAttribute('data-mobile-page') ? 'Per month' : 'Then') + '</span><span data-j-speed>' + (mob ? 'Data' : 'Evening speed') + '</span><span>First year</span><span></span></div>'); } }); }
  function all() { $$('.deal-entry').forEach(finish); var e = $('.deals-table-body .deal-entry'), h = $('[data-j-speed]'); if (e && h) h.textContent = !$('.is-words', e) ? 'Evening speed' : /GB|Unlimited/i.test(txt($('.deal-cell-value', e))) ? 'Data' : 'Network, speed'; }

  /* ---- details panel ---- */
  var panel, openRow, back;
  function rows() { return openRow && openRow.parentNode ? $$('.deal-entry', openRow.parentNode) : []; }
  function show(a, from) {
    if (from) back = from; close(true); openRow = a; a.classList.add('is-shown');
    var d = read(a), L = rows(), i = L.indexOf(a), link = $('.deal-link', a).cloneNode(true), y = mine(!!$('.is-words', a)), h = '';
    var rise = d.after > d.now + .004, pr = function (n, k, r) { return '<div class="' + (r || '') + '"><span class="j-pr">' + split(money(n)) + '</span><span class="k">' + esc(k) + '</span></div>'; };
    panel = document.createElement('section'); panel.className = 'j-panel'; panel.tabIndex = -1; panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', 'Plan details: ' + d.name + ' ' + d.plan);
    h += '<div class="j-ph"><div class="j-pn1"><button type="button" data-go="-1"' + (i < 1 ? ' disabled' : '') + '>Previous</button><button type="button" data-go="1"' + (i > L.length - 2 ? ' disabled' : '') + '>Next</button><button type="button" class="j-x">Close</button></div><div class="j-pl">' + (d.logo ? '<img src="' + esc(d.logo) + '" alt="">' : '') + '<h2>' + esc(d.name) + '</h2><p>' + esc(d.plan) + '</p></div><div class="j-pp">' + pr(d.now, d.months ? unit(d.unit) + ' for ' + d.months + ' months' : unit(d.unit)) + (d.monthly ? (rise ? pr(d.after, 'a month after that', 'r') : '<div><span class="k" style="padding-top:22px">No rise listed</span></div>') : d.after ? pr(d.after, /equiv/.test(d.afterCap) ? 'a month, averaged' : unit(d.afterUnit) + ' ongoing') : '') + '</div><div class="j-pa"></div></div><div class="j-pb">';
    h += '<div><div class="j-y"><span>First year</span><span class="j-pr">' + split(money(d.y1)) + '</span></div>';
    if (d.monthly) { h += '<ol class="j-mo">'; for (var k = 0; k < 12; k++) { var up = rise && (!d.months || k >= d.months); h += '<li' + (up ? ' class="up"' : '') + '>' + MON[when(k).getMonth()] + '<b>' + money(up ? d.after : d.now) + '</b></li>'; } h += '</ol>'; }
    h += '<p class="j-ps">' + (d.six ? '<span>6 months <b>' + money(d.six) + '</b></span>' : '') + (d.y2 ? '<span>2 years <b>' + money(d.y2) + '</b></span>' : '') + (d.save ? '<span>Promo saves <b>' + money(d.save) + (d.pct ? ' (' + esc(d.pct) + ')' : '') + '</b></span>' : '') + '</p>';
    if (y && d.monthly) h += '<p>Ongoing, that is ' + money(Math.abs(d.after - y)) + '/mo ' + (d.after <= y ? 'less' : 'more') + ' than you pay now.</p>'; h += '</div>';
    var seen = {}, sp = $('.deal-cell-speed', a), fact = function (t, x, src) { if (!t || seen[t]) return; seen[t] = 1; h += x && x !== t ? '<details class="h"><summary>' + esc(t) + '</summary><p>' + esc(x) + (/^https?:/.test(src || '') ? ' <a href="' + esc(src) + '" target="_blank" rel="nofollow noopener">Source</a>' : '') + '</p></details>' : '<div class="h plain">' + esc(t) + '</div>'; };
    if (sp) fact(sp.classList.contains('is-words') ? d.speed : (sp.title || d.speed), d.speedCap);
    $$('.deal-provider-badges .deal-badge,.deal-offer-facts>button,.deal-offer-facts>span:not(.deal-offer-facts-sep),.deal-offer-fact-text--contract', a).forEach(function (b) { if (b.getAttribute('data-badge') === 'bundle') return; fact(txt(b), b.getAttribute('data-detail') || b.getAttribute('title') || '', b.getAttribute('data-source')); });
    h += '</div>'; panel.innerHTML = h; var pb = $('.j-pb', panel), pa = $('.j-pa', panel); link.removeAttribute('style'); pa.appendChild(link); pa.insertAdjacentHTML('beforeend', label(d));
    ['.deal-bundle-box', '.deal-offer-details'].forEach(function (s) { var n = $(s, a); if (n) { n = n.cloneNode(true); n.hidden = false; n.removeAttribute('id'); pb.appendChild(n); } });
    var foot = document.createElement('div'); foot.className = 'j-pf'; var rem = $('.deal-reminder-trigger', a); if (rem) foot.appendChild(rem.cloneNode(true));
    if (document.getElementById('audit-backdrop')) foot.insertAdjacentHTML('beforeend', '<button type="button" class="deal-audit-trigger" data-audit-provider="' + esc(d.name) + '" data-audit-tier="' + esc(d.plan) + '">Is this right?</button>');
    if (foot.children.length) pb.appendChild(foot);
    document.body.appendChild(panel); sync(panel); panel.focus({ preventScroll: true });
  }
  function close(keep) { if (panel) { panel.remove(); panel = null; } if (openRow) openRow.classList.remove('is-shown'); if (!keep) { openRow = null; if (back && back.isConnected) back.focus({ preventScroll: true }); back = null; } }

  /* ---- compare up to three ---- */
  var bar, view;
  function facts(a) { var o = {}; $$('.deal-badge[data-badge],.deal-offer-facts [data-badge]', a).forEach(function (b) { o[b.getAttribute('data-badge')] = b.getAttribute('data-badge') === 'bundle' ? txt(b) : b.getAttribute('data-detail') || txt(b); }); if (!o.notice && $('.deal-offer-fact-text--warn', a)) o.notice = txt($('.deal-offer-fact-text--warn', a)); return o; }
  function toggle(key, on, a) { if (!on) picked = picked.filter(function (p) { return p.key !== key; }); else if (picked.length < 3 && a) { var d = read(a); d.f = facts(a); d.sim = !!$('.is-words', a); d.link = $('.deal-link', a).outerHTML; if (!$('.is-words', a) && $('.deal-cell-speed', a)) d.speed = $('.deal-cell-speed', a).title.replace(/ in the evening|, speed tier only/, ''); picked.push(d); } drawBar(); sync(); if (view) picked.length > 1 ? drawView() : closeView(); }
  function drawBar() { if (bar) bar.remove(); bar = null; if (!picked.length) return; bar = document.createElement('div'); bar.className = 'j-bar'; bar.setAttribute('role', 'region'); bar.setAttribute('aria-label', 'Plans to compare'); bar.innerHTML = '<b>' + picked.length + ' of 3</b><div class="c">' + picked.map(function (p) { return '<button type="button" data-out="' + esc(p.key) + '" aria-label="Take out ' + esc(p.name + ' ' + p.plan) + '"><img src="' + esc(p.logo) + '" alt=""><span>' + esc(p.name) + '</span> ×</button>'; }).join('') + '</div>' + (picked.length > 1 ? '<button type="button" class="j-go" data-open>Compare</button>' : '<span style="font-size:14px;padding-top:3px">Pick one more</span>'); document.body.appendChild(bar); }
  function drawView() {
    var P = picked, y = mine(P.every(function (p) { return p.sim; })) * 12, R = function (t, f, best) { var v = P.map(f), n = best ? P.map(best) : [], lo = Math.min.apply(null, n), dif = n.some(function (x) { return x !== lo; }); return '<tr><th scope="row">' + t + '</th>' + v.map(function (s, i) { return '<td>' + (best && dif && n[i] === lo && isFinite(lo) ? '<mark>' + esc(s) + '</mark>' : esc(s)) + '</td>'; }).join('') + '</tr>'; };
    var mo = P.every(function (p) { return p.monthly; }), any = function (k) { return P.some(function (p) { return p.f[k]; }); }, h = '<header><h2>' + P.length + ' plans side by side</h2><p>The highlight marks the best number in each row.</p><button type="button" class="j-go j-go--ink j-x">Close</button></header><table><thead><tr><th></th>' + P.map(function (p) { return '<th scope="col">' + (p.logo ? '<img src="' + esc(p.logo) + '" alt="">' : '') + '<b>' + esc(p.name) + '</b><small>' + esc(p.plan) + '</small>' + p.link.replace('class="deal-link"', 'class="deal-link" style="width:auto"') + '<button type="button" class="j-tx" data-out="' + esc(p.key) + '">Take out</button></th>'; }).join('') + '</tr></thead><tbody>';
    h += R('You pay now', function (p) { return money(p.now) + ' ' + unit(p.unit); }, mo ? function (p) { return p.now; } : null) + R('For how long', function (p) { return p.months ? p.months + ' months' : p.monthly && p.after <= p.now + .004 ? 'No rise listed' : p.cap; }) + R('After that', function (p) { return money(p.after) + ' ' + unit(p.afterUnit); }, function (p) { return p.after; }) + R('First year', function (p) { return money(p.y1); }, function (p) { return p.y1; });
    if (y) h += R('Against what you pay now', function (p) { return money(Math.abs(p.y1 - y)) + (p.y1 <= y ? ' less' : ' more') + ' a year'; });
    if (mo) h += R('Two years', function (p) { return p.y2 ? money(p.y2) : 'Not listed'; }, function (p) { return p.y2 || Infinity; });
    h += R('First 6 months', function (p) { return p.six ? money(p.six) : 'Not listed'; }) + R('Promo saving', function (p) { return p.save ? money(p.save) + (p.pct ? ' (' + p.pct + ')' : '') : 'None'; }) + R(P.some(function (p) { return /Mbps/.test(p.speed); }) ? 'Evening speed' : 'Data', function (p) { return p.speed; }, P.every(function (p) { return /Mbps/.test(p.speed); }) ? function (p) { return -num(p.speed.replace('~', '')); } : null) + R('Measured as', function (p) { return p.speedCap; });
    [['cgnat', 'IP address'], ['poi', 'Internet exchanges'], ['network', 'Network'], ['notice', 'Notice to leave'], ['bundle', 'Bundle']].forEach(function (k) { if (any(k[0])) h += R(k[1], function (p) { return p.f[k[0]] || (k[0] === 'notice' ? 'No 30-day notice listed' : 'None listed'); }); });
    if (!view) { view = document.createElement('section'); view.className = 'j-cv'; view.tabIndex = -1; view.setAttribute('role', 'dialog'); view.setAttribute('aria-modal', 'true'); view.setAttribute('aria-label', 'Plans side by side'); document.body.appendChild(view); document.documentElement.style.overflow = 'hidden'; }
    view.innerHTML = h + '</tbody></table>'; view.focus();
  }
  function closeView() { if (view) { view.remove(); view = null; document.documentElement.style.overflow = ''; var b = bar && $('[data-open]', bar); if (b) b.focus(); } }

  document.addEventListener('click', function (e) {
    var t = e.target, c = function (s) { return t.closest ? t.closest(s) : null; }, b;
    if ((b = c('.j-more'))) { var a = b.closest('.deal-entry'); return openRow === a && panel ? close() : show(a, b); }
    if (panel && panel.contains(t)) { if (c('.j-x')) return close(); if ((b = c('[data-go]'))) { var L = rows(), n = L[L.indexOf(openRow) + (+b.getAttribute('data-go'))]; if (n) show(n); return; } if (c('.deal-reminder-trigger,.deal-audit-trigger')) setTimeout(function () { close(); }, 0); return; }
    if ((b = c('[data-out]'))) return toggle(b.getAttribute('data-out'), false);
    if (c('.j-bar [data-open]')) { close(); return drawView(); }
    if (view && view.contains(t)) { if (c('.j-x')) closeView(); return; }
    if ((b = c('[data-faq-all]'))) { var D = $$('.deals-faq-item'), o = D.some(function (x) { return !x.open; }); D.forEach(function (x) { x.open = o; }); b.textContent = o ? 'Close all' : 'Open all'; return; }
    if (panel && !c('.reminder-backdrop,.audit-backdrop,.j-bar,.j-cmp')) close();
  });
  document.addEventListener('change', function (e) { var i = e.target; if (i.matches && i.matches('[data-j-cmp]')) { var k = i.getAttribute('data-j-cmp'); toggle(k, i.checked, i.closest('.deal-entry') || openRow); } });
  document.addEventListener('keydown', function (e) {
    var box = view || panel; if (!box) return;
    if (e.key === 'Escape') { e.preventDefault(); return view ? closeView() : close(); }
    if (e.key === 'Tab' && view) { var F = $$('a[href],button:not(:disabled)', view), f = F[0], l = F[F.length - 1]; if (e.shiftKey && (document.activeElement === f || document.activeElement === view)) { e.preventDefault(); l.focus(); } else if (!e.shiftKey && document.activeElement === l) { e.preventDefault(); f.focus(); } }
  });
  document.addEventListener('input', function (e) { if (e.target.matches && e.target.matches('[data-mine-input]')) setTimeout(all, 0); });

  /* ---- search and quick filters on the provider table and the price log ---- */
  $$('[data-find]').forEach(function (root) {
    var kind = root.getAttribute('data-find'), bar2 = document.createElement('div'), items = kind === 'provider' ? $$('tbody tr', root) : $$('.home-change', root), pick = '', q = '';
    bar2.className = 'j-find'; bar2.innerHTML = '<input type="search" aria-label="' + (kind === 'provider' ? 'Find a provider' : 'Find a provider or plan') + '" placeholder="Find a provider">' + (kind === 'provider' ? [['', 'A to Z'], ['2', 'Cheapest broadband'], ['3', 'Cheapest SIM'], ['free', 'Free CGNAT opt-out'], ['none', 'No notice period']] : [['', 'All changes'], ['Ongoing rise', 'Ongoing rises'], ['Promo rise', 'Promo rises'], ['drop', 'Drops']]).map(function (b, i) { return '<button type="button" data-k="' + b[0] + '" aria-pressed="' + (i === 0) + '">' + b[1] + '</button>'; }).join('') + '<p aria-live="polite"></p>';
    (kind === 'provider' ? root.parentNode : root.firstElementChild).insertAdjacentElement('beforebegin', bar2);
    var body = $('tbody', root), order = items.slice(), cell = function (r, i) { return txt(r.children[i]); };
    function apply() {
      var n = 0;
      if (kind === 'provider') order.slice().sort(function (a, b) { var c = pick === '2' ? 2 : pick === '3' ? 3 : 0; return c ? (num(cell(a, c)) || 1e9) - (num(cell(b, c)) || 1e9) : 0; }).forEach(function (r) { body.appendChild(r); });
      items.forEach(function (r) { var ok = txt(r).toLowerCase().indexOf(q) !== -1; if (kind === 'provider') { if (pick === '2' || pick === '3') ok = ok && num(cell(r, +pick)) > 0; if (pick === 'free') ok = ok && cell(r, 4) === 'Free'; if (pick === 'none') ok = ok && cell(r, 5) === 'None'; } else if (pick) ok = ok && $$('.home-pill-badge', r).some(function (b) { return txt(b).indexOf(pick) !== -1; }); r.hidden = !ok; if (ok) n++; });
      $$('.provider-day', root).forEach(function (h) { var s = h.nextElementSibling, any = false; while (s && !s.classList.contains('provider-day')) { if (!s.hidden) any = true; s = s.nextElementSibling; } h.hidden = !any; });
      $('p', bar2).textContent = pick || q ? n + ' shown' : '';
    }
    $('input', bar2).addEventListener('input', function () { q = this.value.trim().toLowerCase(); apply(); });
    bar2.addEventListener('click', function (e) { var b = e.target.closest('[data-k]'); if (!b) return; pick = b.getAttribute('data-k'); $$('[data-k]', bar2).forEach(function (x) { x.setAttribute('aria-pressed', String(x === b)); }); apply(); });
  });

  heads(); all(); sync();
  $$('.deals-table-body').forEach(function (b) { new MutationObserver(all).observe(b, { childList: true }); });
  window.JRS = { money: money, split: split, whole: whole, months: MON, when: when, openRow: show };
})();
