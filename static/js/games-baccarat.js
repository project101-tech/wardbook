/* Baccarat (Punto Banco): the table. Two hands, Player and Banker, are dealt face up; everybody bets on which will finish
   closer to 9 (or on a tie or a pair). Anyone can press "Deal cards" only when they hold the shoe, which moves to the next
   seat every round. The rules live on the server (core/baccarat_engine.py); this file only draws what the server sends and
   sends back what the player pressed. Chips are play money; you can issue more any time and the net settles at the end. */
(function () {
  'use strict';
  var G = window.WBGame;
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  var SUIT = { S: '♠︎', H: '♥︎', D: '♦︎', C: '♣︎' };
  var RANK = { 1: 'A', 11: 'J', 12: 'Q', 13: 'K' };
  function rk(r) { return RANK[r] || String(r); }
  function n(v) { return Number(v || 0).toLocaleString('en-US'); }
  function sgn(v) { return !v ? '0' : (v > 0 ? '+' : '−') + n(Math.abs(v)); }
  function tone(v) { return v > 0 ? 'up' : v < 0 ? 'down' : ''; }
  var SHORT = { P: 'Player', B: 'Banker', T: 'Tie', PP: 'Player pair', BP: 'Banker pair' };
  var DENOMS = [20, 100, 500, 1000];

  function card(c, o) {
    o = o || {};
    var d = el('div', 'bj-card face' + ((c[1] === 'H' || c[1] === 'D') ? ' red' : ''));
    d.appendChild(el('span', 'cn', rk(c[0]) + SUIT[c[1]]));
    d.appendChild(el('span', 'cs', SUIT[c[1]]));
    if (o.fresh) { d.classList.add('deal'); d.style.animationDelay = (o.delay || 0) + 'ms'; }
    return d;
  }

  G.register('baccarat', {
    seen: {}, lastN: -1, lastRound: -1, fired: -1, denom: 100,

    init: function (ctx, p) {
      var self = this; this.ctx = ctx;
      var root = el('div', 'bj bc');
      this.bar = el('div', 'bj-bar');
      this.felt = el('div', 'bj-felt bc-felt');
      this.hands = el('div', 'bc-hands');
      this.banner = el('div', 'bj-banner');
      this.spots = el('div', 'bc-spots');
      this.felt.appendChild(this.hands); this.felt.appendChild(this.banner); this.felt.appendChild(this.spots);
      this.chipbar = this.buildChips();
      this.acts = el('div', 'bj-acts');
      this.seatsBox = el('div', 'bc-seats');
      this.wallet = el('div', 'bj-wallet bc-wallet');
      this.issue = this.buildIssue();
      this.road = el('div', 'bc-road');
      this.result = el('div', 'bj-result');
      this.score = el('div', 'bj-score');
      this.logBox = el('div', 'bj-log');
      this.rules = this.buildRules();
      [this.bar, this.felt, this.chipbar, this.acts, this.wallet, this.issue, this.seatsBox, this.road, this.result, this.score, this.logBox, this.rules]
        .forEach(function (x) { root.appendChild(x); });
      ctx.stage.appendChild(root); ctx.stage.classList.add('bj-stage');
      setInterval(function () { self.tick(); }, 250);
    },

    name: function (id) { var pl = this.ctx.player(id); return pl ? pl.name : 'Someone'; },
    seat: function (b, id) { return b.players.filter(function (x) { return x.id === id; })[0] || {}; },
    optMap: function (b) { var m = {}; (b.options || []).forEach(function (o) { m[o.a] = o; }); return m; },

    do: function (action, quiet) {
      var self = this, ctx = this.ctx;
      if (this.working) return; this.working = true;
      Array.prototype.forEach.call(this.acts.querySelectorAll('button'), function (x) { x.disabled = true; });
      if (action !== 'leave') { ctx.sfx(quiet ? 'tick' : 'hop'); if (!quiet) ctx.buzz(15); }
      ctx.send('bc', action).then(function () { self.working = false; if (self.p) self.render(self.p); });
    },

    /* ---------- a new payload from the server ---------- */
    update: function (p, prev, ctx) {
      this.p = p; this.working = false;
      var b = p.bc;
      if (b.phase === 'over' && b.summary) {
        var mine = b.summary.filter(function (r) { return r.id === p.you; })[0];
        if (mine) p.reason = (p.reason ? p.reason + ' · ' : '') + 'you finished with ' + n(mine.chips) + ' chips, ' + n(mine.invested) + ' issued: net ' + sgn(mine.net);
      }
      this.render(p);
      var self = this, fresh = (b.log || []).filter(function (e) { return e.n > self.lastN; });
      if (this.lastN >= 0) {
        fresh.forEach(function (e) {
          if (e.a === 'deal') ctx.sfx('move');
          else if (e.a === 'shuffle') ctx.sfx('dice');
          else if (e.a === 'bet' && e.u !== p.you) ctx.sfx('tick');
          else if (e.a === 'settle') self.settleSound(p);
        });
      }
      if (b.log && b.log.length) this.lastN = b.log[b.log.length - 1].n;
    },
    settleSound: function (p) {
      var row = ((p.bc.last || {}).rows || []).filter(function (r) { return r.id === p.you; })[0];
      if (!row) return;
      if (row.net > 0) { this.ctx.sfx('win'); this.ctx.buzz(20); } else if (row.net < 0) this.ctx.sfx('lose'); else this.ctx.sfx('tick');
    },

    status: function (p) {
      var b = p.bc, by = this.optMap(b);
      if (!p.active) return null;
      if (by.deal) return { text: 'Bets are in: press Deal cards', tone: 'you' };
      if (by.bet && !Object.keys(by.bet.mine).length && b.phase === 'bet') return { text: 'Place your bets', tone: 'you' };
      if (by.next) return { text: 'Round over', tone: '' };
      if (b.phase === 'bet') return { text: 'Waiting for ' + this.name(b.holder) + ' to deal…', tone: '' };
      return { text: 'Round ' + b.round_no + ' of ' + b.rounds, tone: '' };
    },
    help: function (p) {
      var by = this.optMap(p.bc);
      if (by.deal) return 'You hold the shoe this round. Anyone who has not bet sits it out.';
      if (by.bet) return 'Pick a chip, then tap Player, Banker, Tie or a pair. Banker wins pay 0.95 to 1.';
      return '';
    },

    /* ---------- drawing ---------- */
    render: function (p) {
      var b = p.bc;
      if (this.lastRound !== b.round_no) { this.seen = {}; this.lastRound = b.round_no; }
      this.delay = 0;
      this.renderBar(b); this.renderHands(b); this.renderBanner(b); this.renderSpots(p); this.renderChipbar(p); this.renderActs(p);
      this.renderWallet(p); this.renderIssue(p); this.renderSeats(p); this.renderRoad(b); this.renderResult(p); this.renderScore(p); this.renderLog(p);
      this.tick();
    },

    renderBar: function (b) {
      this.bar.replaceChildren();
      var left = el('div', 'bj-where');
      left.appendChild(el('b', '', b.phase === 'over' ? 'Baccarat' : 'Round ' + b.round_no + ' of ' + b.rounds));
      left.appendChild(el('span', '', b.phase === 'over' ? 'Finished' : this.name(b.holder) + ' holds the shoe'));
      this.bar.appendChild(left);
      this.timerBox = el('div', 'bj-timer'); this.timerBar = el('i'); this.timerTxt = el('span');
      this.timerBox.appendChild(this.timerBar); this.timerBox.appendChild(this.timerTxt);
      this.bar.appendChild(this.timerBox);
    },

    /* The two hands. Cards come out in dealing order: Player, Banker, Player, Banker, then any third cards. */
    renderHands: function (b) {
      var self = this, t = b.table;
      this.hands.replaceChildren();
      var order = { P: [0, 2, 4], B: [1, 3, 5] };                  // position of each card in the dealing order
      function hand(side, label, cls) {
        var box = el('div', 'bc-hand ' + cls + (t && t.res === side ? ' win' : t && t.res === 'T' ? ' tie' : ''));
        box.appendChild(el('div', 'bj-role', label.toUpperCase()));
        var cards = el('div', 'bj-cards ov0');
        var list = t ? t[side.toLowerCase()] : [];
        if (!list.length) cards.appendChild(el('div', 'bj-empty', b.phase === 'bet' ? 'Waiting for the deal' : ''));
        list.forEach(function (c, i) {
          var key = side + i, fresh = !self.seen[key];
          self.seen[key] = 1;
          var pos = order[side][i] + (i === 2 ? 0 : 0);
          var node = card(c, { fresh: fresh, delay: pos * 260 });
          if (i === 2) node.classList.add('third');
          cards.appendChild(node);
        });
        box.appendChild(cards);
        if (t) {
          var tot = el('div', 'bc-total', String(t[side.toLowerCase() === 'p' ? 'pt' : 'bt']));
          tot.style.animationDelay = ((list.length > 2 ? 5 : 3) * 260 + 200) + 'ms';
          box.appendChild(tot);
          var nat = (t[side.toLowerCase()].length === 2) && (t[side === 'P' ? 'pt' : 'bt'] >= 8);
          if (nat) box.appendChild(el('div', 'bc-tag', 'Natural ' + t[side === 'P' ? 'pt' : 'bt']));
          if (b.last && b.last.round === b.round_no && ((side === 'P' && b.last.pp) || (side === 'B' && b.last.bp))) box.appendChild(el('div', 'bc-tag pair', 'Pair'));
        }
        return box;
      }
      this.hands.appendChild(hand('P', 'Player', 'player'));
      this.hands.appendChild(el('div', 'bc-vs', 'vs'));
      this.hands.appendChild(hand('B', 'Banker', 'banker'));
    },

    renderBanner: function (b) {
      var t = '', tone = '', me = this.p.you, by = this.optMap(b), holder = this.name(b.holder), self = this;
      if (b.phase === 'bet') {
        var waiting = b.players.filter(function (x) { return x.bst === 'wait'; }).map(function (x) { return x.id === me ? 'you' : self.name(x.id); });
        var betting = b.players.filter(function (x) { return x.bst === 'bet'; }).length;
        if (by.deal) t = 'You hold the shoe. ' + betting + ' player' + (betting === 1 ? ' has' : 's have') + ' bet' + (waiting.length ? ' (still waiting for ' + waiting.join(', ') + ')' : '') + '. Press “Deal cards” when you are ready.';
        else if (by.bet && Object.keys(by.bet.mine).length) t = 'Your bets are in. Waiting for ' + holder + ' to deal.';
        else if (by.bet) t = 'Place your bets: tap Player, Banker, Tie or a pair. ' + holder + ' holds the shoe.';
        else t = 'Waiting for ' + holder + ' to deal.';
        if (b.round_no === 1) t += ' The shoe was given to ' + holder + ' at random.';
        if (b.shuffled) t += ' New shoe shuffled.';
      } else if (b.phase === 'result' && b.last) {
        var L = b.last, w = L.res === 'T' ? 'Tie ' + L.pt + ' – ' + L.bt : (L.res === 'P' ? 'Player' : 'Banker') + ' wins ' + Math.max(L.pt, L.bt) + ' to ' + Math.min(L.pt, L.bt);
        t = w + (L.natural ? ' (natural)' : '') + '. Chips are paid out.'; tone = 'on';
      } else if (b.phase === 'over') { t = 'Match over.'; tone = 'on'; }
      this.banner.className = 'bj-banner' + (tone ? ' ' + tone : '');
      this.banner.textContent = t;
    },

    /* The five bet spots. Tap one to put the selected chip on it. */
    renderSpots: function (p) {
      var self = this, b = p.bc, by = this.optMap(b), me = p.you, can = !!by.bet && b.phase === 'bet' && p.active;
      var mine = (by.bet && by.bet.mine) || {};
      if (!by.bet) mine = (this.seat(b, me).bets) || {};
      this.spots.replaceChildren();
      var open = b.phase === 'bet';
      var tableTotals = {}; b.spots.forEach(function (s) { tableTotals[s] = 0; });
      b.players.forEach(function (pl) { Object.keys(pl.bets || {}).forEach(function (s) { tableTotals[s] += pl.bets[s]; }); });
      var last = b.last, hit = {};
      if (b.phase === 'result' && last) { hit[last.res] = 1; if (last.pp) hit.PP = 1; if (last.bp) hit.BP = 1; }
      var layout = [['PP', 'T', 'BP'], ['P', 'B']];
      layout.forEach(function (row, ri) {
        var r = el('div', 'bc-row r' + ri);
        row.forEach(function (s) {
          var spot = el('button', 'bc-spot s-' + s + (mine[s] ? ' mine' : '') + (hit[s] ? ' hit' : '')); spot.type = 'button';
          spot.disabled = !can;
          spot.appendChild(el('span', 'nm', SHORT[s]));
          spot.appendChild(el('span', 'od', b.odds[s]));
          if (mine[s]) spot.appendChild(el('span', 'bj-coin bc-mybet', n(mine[s])));
          if (tableTotals[s] && tableTotals[s] !== (mine[s] || 0)) spot.appendChild(el('span', 'bc-all', 'table ' + n(tableTotals[s])));
          if (can) {
            spot.onclick = function () {
              var cur = mine[s] || 0, want = cur + self.denom;
              if (want > cur + (by.bet.avail || 0)) { self.ctx.sfx('error'); self.flash('Not enough chips: issue some below, or pick a smaller chip.'); return; }
              self.do('bet:' + s + ':' + want, true);
            };
            if (mine[s]) {
              var minus = el('span', 'bc-minus', '−'); minus.setAttribute('role', 'button'); minus.setAttribute('aria-label', 'Take chip off ' + SHORT[s]);
              minus.onclick = function (ev) { ev.stopPropagation(); var left = cur2(mine[s], self.denom); self.do('bet:' + s + ':' + left, true); };
              spot.appendChild(minus);
            }
          }
          r.appendChild(spot);
        });
        self.spots.appendChild(r);
      });
      function cur2(v, d) { var x = v - d; return x < 20 ? 0 : x; }
    },
    flash: function (msg) {
      var f = this.felt.querySelector('.bc-flash') || el('div', 'bc-flash'); f.textContent = msg; this.felt.appendChild(f);
      clearTimeout(this.flashT); this.flashT = setTimeout(function () { if (f.parentNode) f.parentNode.removeChild(f); }, 2600);
    },

    /* chip selector: built once so a custom amount you type is not lost when the table refreshes */
    buildChips: function () {
      var self = this, box = el('div', 'bc-chipbar');
      box.appendChild(el('span', 'cl', 'Chip'));
      this.chipBtns = DENOMS.map(function (d) {
        var b = el('button', 'bc-chip', n(d)); b.type = 'button';
        b.onclick = function () { self.denom = d; if (self.custom) self.custom.value = ''; self.renderChipbar(self.p); };
        box.appendChild(b); b.dataset.d = d; return b;
      });
      this.custom = el('input', 'bc-custom'); this.custom.type = 'number'; this.custom.inputMode = 'numeric'; this.custom.step = '20'; this.custom.min = '20';
      this.custom.placeholder = 'Custom'; this.custom.setAttribute('aria-label', 'Custom chip amount');
      this.custom.addEventListener('input', function () {
        var v = parseInt(self.custom.value, 10);
        if (v >= 20 && v % 20 === 0) { self.denom = v; self.customMsg.textContent = ''; }
        else self.customMsg.textContent = self.custom.value === '' ? '' : 'Use a multiple of 20.';
        self.renderChipbar(self.p);
      });
      box.appendChild(this.custom);
      this.customMsg = el('span', 'cm');
      box.appendChild(this.customMsg);
      return box;
    },
    renderChipbar: function (p) {
      if (!p) return;
      var b = p.bc, show = p.active && b.phase === 'bet' && !!this.optMap(b).bet, self = this;
      this.chipbar.style.display = show ? '' : 'none';
      this.chipBtns.forEach(function (x) { x.classList.toggle('on', +x.dataset.d === self.denom && !self.custom.value); });
      this.custom.classList.toggle('on', !!self.custom.value && self.denom === parseInt(self.custom.value, 10));
    },

    renderActs: function (p) {
      var self = this, b = p.bc, box = this.acts, by = this.optMap(b), me = p.you;
      box.replaceChildren();
      if (!p.active) return;
      function btn(cls, nodes, action, sub) {
        var x = el('button', 'bj-btn ' + cls); x.type = 'button';
        nodes.forEach(function (c) { x.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
        if (sub) x.appendChild(el('small', '', sub));
        x.onclick = function () { self.do(action); };
        box.appendChild(x); return x;
      }
      if (by.deal) btn('deal', [el('i', 'bi bi-suit-spade-fill'), 'Deal cards'], 'deal');
      if (by.repeat) btn('hit', ['Repeat last bets'], 'repeat');
      if (by.clear) btn('ghost', ['Clear my bets'], 'clear');
      if (by.sit && !(this.seat(b, me).bst === 'sit')) btn('ghost', ['Sit this round out'], 'sit');
      if (by.next) btn('stand', ['Next round'], 'next');
      var mine = this.seat(b, me);
      if (!box.children.length) {
        var t = mine.left ? 'You have left the table.' : b.phase === 'result' ? 'Next round starts in a moment…' : '';
        if (t) box.appendChild(el('div', 'bj-note', t));
      }
      if (!mine.left) {
        var leave = el('button', 'bj-btn leave'); leave.type = 'button'; leave.textContent = 'Leave table';
        var armed = false, timer;
        leave.onclick = function () {
          if (!armed) { armed = true; leave.classList.add('sure'); leave.textContent = 'Tap again to leave'; timer = setTimeout(function () { armed = false; leave.classList.remove('sure'); leave.textContent = 'Leave table'; }, 3500); return; }
          clearTimeout(timer); self.do('leave');
        };
        box.appendChild(leave);
      }
    },

    /* ---------- my account, always visible ---------- */
    renderWallet: function (p) {
      var b = p.bc, box = this.wallet, pl = this.seat(b, p.you);
      box.replaceChildren();
      if (!p.active || !pl.id) { box.className = 'bj-wallet bc-wallet'; return; }
      box.className = 'bj-wallet bc-wallet show';
      function cell(label, val, cls) { var c = el('div', 'wc'); c.appendChild(el('span', 'wl', label)); c.appendChild(el('b', cls || '', val)); box.appendChild(c); }
      cell('Your chips', n(pl.chips)); cell('On the table', n(pl.in_play)); cell('Issued', n(pl.invested)); cell('Net', sgn(pl.net), tone(pl.net));
    },

    /* "Issue chips": built once (an amount you type stays put). The chips go into your account as issued; at the end it
       shows chips, issued and net. */
    buildIssue: function () {
      var self = this, box = el('div', 'bc-issue');
      var head = el('div', 'is-head'); head.appendChild(el('b', '', 'Issue chips')); this.issueInfo = el('span', 'is-info');
      head.appendChild(this.issueInfo); box.appendChild(head);
      var row = el('div', 'is-row');
      [500, 1000, 2000].forEach(function (v) {
        var q = el('button', 'bc-q', '+' + n(v)); q.type = 'button'; q.onclick = function () { self.issueNow(v); }; row.appendChild(q);
      });
      this.issueIn = el('input', 'bc-custom'); this.issueIn.type = 'number'; this.issueIn.inputMode = 'numeric'; this.issueIn.step = '20'; this.issueIn.min = '20';
      this.issueIn.placeholder = 'Any amount'; this.issueIn.setAttribute('aria-label', 'Chips to issue');
      this.issueIn.addEventListener('keydown', function (e) { if (e.key === 'Enter') self.issueNow(parseInt(self.issueIn.value, 10)); });
      this.issueGo = el('button', 'bc-q go', 'Issue'); this.issueGo.type = 'button';
      this.issueGo.onclick = function () { self.issueNow(parseInt(self.issueIn.value, 10)); };
      row.appendChild(this.issueIn); row.appendChild(this.issueGo);
      box.appendChild(row);
      this.issueMsg = el('div', 'is-msg'); box.appendChild(this.issueMsg);
      return box;
    },
    issueNow: function (v) {
      if (!(v >= 20) || v % 20) { this.issueMsg.textContent = 'Issue a multiple of 20 chips (for example 500).'; return; }
      this.issueMsg.textContent = ''; this.issueIn.value = '';
      this.do('add:' + v, true);
    },
    renderIssue: function (p) {
      var b = p.bc, pl = this.seat(b, p.you), show = p.active && pl.id && !pl.left && b.phase !== 'over';
      this.issue.style.display = show ? '' : 'none';
      if (!show) return;
      this.issueInfo.textContent = 'You have issued ' + n(pl.invested) + ' so far (including your first ' + n(b.start) + '). Anything you issue goes into your account; the final result is chips minus issued.';
    },

    /* ---------- everyone at the table: me last (at the bottom), the others above in seat order ---------- */
    renderSeats: function (p) {
      var self = this, b = p.bc, me = p.you, box = this.seatsBox;
      box.replaceChildren();
      var ids = b.players.map(function (x) { return x.id; });
      var i = ids.indexOf(me);
      var ordered = i >= 0 ? ids.slice(i + 1).concat(ids.slice(0, i)).concat([me]) : ids;
      ordered.forEach(function (id) {
        var pl = self.seat(b, id), isMe = id === me;
        var s = el('div', 'bc-seat' + (isMe ? ' mine' : '') + (pl.left ? ' left' : '') + (id === b.holder && b.phase !== 'over' ? ' holder' : ''));
        var nm = el('div', 'bj-name'); nm.appendChild(el('span', '', self.name(id)));
        if (isMe) nm.appendChild(el('em', 'me-tag', 'YOU'));
        if (id === b.holder && b.phase !== 'over') nm.appendChild(el('em', 'shoe-tag', 'SHOE'));
        s.appendChild(nm);
        var meta = el('div', 'bj-meta');
        meta.appendChild(el('span', 'bj-hold', 'Chips ' + n(pl.hold)));
        meta.appendChild(el('span', 'bj-pts ' + tone(pl.net), sgn(pl.net)));
        s.appendChild(meta);
        var bets = el('div', 'bc-betline');
        var keys = Object.keys(pl.bets || {});
        if (keys.length) keys.forEach(function (k) { bets.appendChild(el('span', 'bc-pill s-' + k, k + ' ' + n(pl.bets[k]))); });
        else bets.appendChild(el('span', 'bc-nobet', pl.left ? 'Left the table' : ({ sit: 'Sitting out', wait: 'Betting…', out: 'Out of chips: issue some', bet: '' })[pl.bst] || ''));
        s.appendChild(bets);
        box.appendChild(s);
      });
    },

    /* ---------- the scoreboard ("bead plate"): every result so far, newest last ---------- */
    renderRoad: function (b) {
      var box = this.road; box.replaceChildren();
      if (!b.hist || !b.hist.length) { box.className = 'bc-road'; return; }
      box.className = 'bc-road show';
      var head = el('div', 'bc-road-head'); head.appendChild(el('b', '', 'Scoreboard'));
      var tl = b.tally;
      head.appendChild(el('span', 'rt', 'Banker ' + tl.B + ' · Player ' + tl.P + ' · Tie ' + tl.T + ' · pairs ' + (tl.PP + tl.BP) + ' · naturals ' + tl.N));
      box.appendChild(head);
      var grid = el('div', 'bc-beads');
      b.hist.forEach(function (h) {
        var d = el('span', 'bead w-' + h.w, h.w);
        d.title = (h.w === 'T' ? 'Tie' : h.w === 'P' ? 'Player' : 'Banker') + ' ' + h.pt + '–' + h.bt + (h.nat ? ' (natural)' : '');
        if (h.pp) d.appendChild(el('i', 'dot pp'));
        if (h.bp) d.appendChild(el('i', 'dot bp'));
        grid.appendChild(d);
      });
      box.appendChild(grid);
      box.appendChild(el('div', 'bc-key', 'Blue = Player, red = Banker, green = Tie. A blue dot on the top left is a Player pair, a red dot on the bottom right a Banker pair.'));
    },

    /* ---------- the round that just ended ---------- */
    renderResult: function (p) {
      var b = p.bc, L = b.last, box = this.result, self = this, me = p.you;
      box.replaceChildren();
      if (!L || (b.phase !== 'result' && b.phase !== 'over')) { box.className = 'bj-result'; return; }
      box.className = 'bj-result show';
      var mine = L.rows.filter(function (r) { return r.id === me; })[0];
      var net = mine ? mine.net : 0;
      box.classList.add(mine ? (net > 0 ? 'good' : net < 0 ? 'bad' : 'even') : 'even');
      box.appendChild(el('h3', '', 'Round ' + L.round + ': ' + (mine ? (net > 0 ? 'you won ' + n(net) : net < 0 ? 'you lost ' + n(-net) : 'you got your chips back') : 'you did not bet')));
      var line = el('div', 'rrow dealer');
      line.appendChild(el('span', 'nm', 'Hands'));
      line.appendChild(el('span', 'hs', 'Player ' + L.pt + ' · Banker ' + L.bt + ' · ' + (L.res === 'T' ? 'Tie' : (L.res === 'P' ? 'Player' : 'Banker') + ' wins') + (L.natural ? ' (natural)' : '') + (L.pp ? ' · Player pair' : '') + (L.bp ? ' · Banker pair' : '')));
      box.appendChild(line);
      L.rows.forEach(function (r) {
        var row = el('div', 'rrow' + (r.id === me ? ' me' : ''));
        row.appendChild(el('span', 'nm', r.id === me ? 'You' : self.name(r.id)));
        var hs = el('span', 'hs');
        r.bets.forEach(function (x) {
          var one = el('span', 'one ' + (x.tag === 'win' ? 'win' : x.tag === 'lose' ? 'lose' : ''));
          one.appendChild(document.createTextNode(SHORT[x.spot] + ' ' + n(x.amt) + ' · '));
          one.appendChild(el('b', '', x.tag === 'push' ? 'Push' : sgn(x.net)));
          hs.appendChild(one);
        });
        row.appendChild(hs); row.appendChild(el('span', 'net ' + tone(r.net), sgn(r.net)));
        box.appendChild(row);
      });
      if (!L.rows.length) box.appendChild(el('div', 'bj-note', 'Nobody had a bet on this round.'));
    },

    /* ---------- everybody's account ---------- */
    renderScore: function (p) {
      var b = p.bc, self = this, box = this.score, me = p.you, over = b.phase === 'over' && b.summary;
      box.replaceChildren();
      box.className = 'bj-score bc-score';
      box.appendChild(el('h3', '', over ? 'Final accounts' : 'Accounts'));
      var rows = over ? b.summary.map(function (r) { return { id: r.id, chips: r.chips, invested: r.invested, net: r.net, left: r.left }; })
        : b.players.map(function (x) { return { id: x.id, chips: x.hold, invested: x.invested, net: x.net, left: x.left }; }).sort(function (a, c) { return c.net - a.net; });
      var head = el('div', 'srow head');
      ['Player', 'Chips', 'Issued', 'Net'].forEach(function (t, i) { head.appendChild(el('span', i ? '' : 'nm', t)); });
      box.appendChild(head);
      rows.forEach(function (r) {
        var row = el('div', 'srow' + (r.id === me ? ' me' : '') + (r.left ? ' gone' : ''));
        var nm = el('span', 'nm'); nm.appendChild(el('span', 't', r.id === me ? 'You' : self.name(r.id)));
        if (r.left) nm.appendChild(el('em', 'dl', 'left'));
        if (over && b.winner === r.id) nm.appendChild(el('em', 'dl', 'winner'));
        row.appendChild(nm);
        row.appendChild(el('span', '', n(r.chips))); row.appendChild(el('span', '', n(r.invested)));
        row.appendChild(el('span', 'tot ' + tone(r.net), sgn(r.net)));
        box.appendChild(row);
      });
      box.appendChild(el('div', 'bj-shoe', 'Net = chips minus everything you issued. The house pays and collects. Shoe: ' + b.shoe + ' cards left · 8 decks'));
    },

    renderLog: function (p) {
      var b = p.bc, self = this, box = this.logBox, me = p.you;
      box.replaceChildren();
      var text = {
        start: function (nm) { return nm + ' got the shoe first'; }, deal: function (nm) { return nm + ' dealt the cards'; },
        bet: function (nm, e) { return nm + ' has ' + n(e.x) + ' on the table'; }, sit: function (nm) { return nm + ' sat the round out'; },
        add: function (nm, e) { return nm + ' issued ' + n(e.x) + ' chips'; }, no_bets: function () { return 'Nobody bet, round skipped'; },
        settle: function (nm, e) { return (e.x === 'T' ? 'Tie' : e.x === 'P' ? 'Player wins' : 'Banker wins') + ', chips paid out'; },
        timeout: function (nm) { return nm + ' ran out of time'; }, leave: function (nm) { return nm + ' left the table'; },
        shuffle: function () { return 'The shoe was shuffled'; }, over: function () { return 'The match is over'; }
      };
      (b.log || []).slice().reverse().slice(0, 8).forEach(function (e) {
        var f = text[e.a]; if (!f) return;
        box.appendChild(el('div', 'ln', f(e.u === me ? 'You' : (e.u ? self.name(e.u) : ''), e)));
      });
    },

    /* ---------- the countdown ---------- */
    tick: function () {
      var p = this.p; if (!p || !this.timerBar) return;
      var b = p.bc, total = b.total_ms, show = p.active && total > 0 && b.deadline_in > 0;
      this.timerBox.style.visibility = show ? 'visible' : 'hidden';
      if (!show) return;
      var left = Math.max(0, b.deadline_in - (performance.now() - (p._at || performance.now())));
      this.timerBar.style.width = (100 * left / total).toFixed(1) + '%';
      this.timerTxt.textContent = Math.ceil(left / 1000) + 's';
      this.timerBox.classList.toggle('low', left < 10000);
      if (left <= 0 && this.fired !== b.n) { this.fired = b.n; this.ctx.fetchState(); }       // let the server move things along
    },

    buildRules: function () {
      var d = el('details', 'bj-rules');
      d.appendChild(el('summary', '', 'How baccarat works here'));
      var ul = el('ul');
      [
        'Two hands are dealt: Player and Banker. Nobody plays them; you bet on which finishes closer to 9. Cards: Ace = 1, 2 to 9 = their number, 10, Jack, Queen and King = 0. A hand is the last digit of its total (7 + 8 = 15 is worth 5).',
        'Four cards come out: Player, Banker, Player, Banker. If either hand has 8 or 9 (a “natural”) nobody draws and the round is over.',
        'Otherwise the Player draws a third card on 0 to 5 and stands on 6 or 7. The Banker then follows the chart: if the Player stood, the Banker draws on 0 to 5 and stands on 6 or 7. If the Player drew, the Banker with 0 to 2 always draws; with 3 draws unless the Player’s card was an 8; with 4 draws on a 2 to 7; with 5 draws on a 4 to 7; with 6 draws on a 6 or 7; with 7 stands.',
        'Bets (multiples of 20): Player pays 1 to 1. Banker pays 1 to 1 minus a 5% commission (a bet of 100 wins 95). On a tie, Player and Banker bets are returned. Tie pays 8 to 1. Player pair and Banker pair pay 11 to 1 when that hand’s first two cards are the same rank (a King and a Queen are not a pair).',
        'You can bet on several spots in one round. Pick a chip (or type your own amount), tap a spot to add it, tap the − on a spot to take it off. “Repeat last bets” puts your previous bets back.',
        'Money: everyone starts with 1,000 play chips (no real money). Run low? Issue more chips any time: they go into your account as “issued”. At the end the table shows chips, issued and net (chips minus issued). The best net wins.',
        'The shoe (8 decks) moves to the next seat every round, and the player holding it presses Deal cards. Players who have not bet when the time is up sit that round out. Miss three rounds in a row and you are taken off the table.'
      ].forEach(function (t) { ul.appendChild(el('li', '', t)); });
      d.appendChild(ul);
      return d;
    }
  });
})();
