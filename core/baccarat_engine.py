"""Baccarat (Punto Banco): the rules, with no Django in it (so they can be tested on their own).

THE GAME
  * Two hands are dealt, the PLAYER hand and the BANKER hand. Nobody "is" either hand: everyone at the table bets on
    which hand will finish closer to 9 (or that they will tie, or that a hand will start with a pair). There are no
    decisions to make once the cards are out: the third-card rules below decide everything.
  * 8 decks in a shoe. The shoe is shuffled, the first card is turned over and that many cards (10 for a ten or a
    face card) are burned with it. When fewer than CUT_AT cards are left at the start of a round, a new shoe is shuffled.
  * Card values: Ace = 1, 2 to 9 = their number, 10 / Jack / Queen / King = 0. A hand is worth the LAST DIGIT of the
    sum of its cards (7 + 8 = 15 is worth 5; 9 + 1 = 10 is worth 0). The best hand is 9.

THE ROUND
  1. Bets (everyone at once, any time before the deal). The shoe holder presses "Deal cards" when the bets are in.
     The shoe moves to the next seat every round.
  2. Four cards, face up, one at a time: Player, Banker, Player, Banker.
  3. NATURAL: if either hand is worth 8 or 9 with its first two cards, nobody draws any more and the round is over.
  4. PLAYER'S third card: the Player hand draws on 0 to 5 and stands on 6 or 7.
  5. BANKER'S third card:
       if the Player stood (no third card), the Banker draws on 0 to 5 and stands on 6 or 7;
       if the Player drew a third card (its value is v), the Banker with
            0, 1 or 2     always draws
            3             draws unless v is 8
            4             draws if v is 2, 3, 4, 5, 6 or 7
            5             draws if v is 4, 5, 6 or 7
            6             draws if v is 6 or 7
            7             stands
  6. The hand closer to 9 wins. Equal totals are a TIE.

THE BETS (chips; bets are multiples of BET_STEP so that every payout comes out in whole chips)
  Player         pays 1 to 1. A tie is a push (the bet is returned).
  Banker         pays 1 to 1 minus a 5% commission (a bet of 20 wins 19). A tie is a push.
  Tie            pays 8 to 1. Loses if there is no tie.
  Player Pair    pays 11 to 1 if the first two Player cards are a pair (same rank, e.g. two Kings; a King and a Queen
                 are not a pair). Loses otherwise. Banker Pair is the same for the Banker hand. Pair bets do not
                 depend on who wins.
  A player may bet on several spots in the same round.

MONEY
  The house pays and collects. Everybody sits down with START_CHIPS and can ISSUE more chips for themselves any time
  (ISSUE_STEP at a time, as often as they like). Every chip issued goes into that player's account as "invested", and
  at the end the table shows chips, invested and net (chips minus invested). The best net wins the match.

Everything the server knows (the shoe) lives in `state`; `public_view()` is the only thing that goes to a browser and it
never contains the shoe (the cards on the table are face up for everybody).
"""
import random

SUITS = "SHDC"
DECKS = 8
CUT_AT = 16                      # reshuffle at the start of a round when fewer cards than this are left (a round uses at most 6)
START_CHIPS = 1000
MIN_BET = 20
BET_STEP = 20                    # bets are multiples of 20 so the 5% commission is a whole number of chips
ISSUE_STEP = 20
ISSUE_MAX = 10_000               # most one issue can be
INVEST_CAP = 100_000             # most one player can put in over a whole match
SPOTS = ("P", "B", "T", "PP", "BP")
SPOT_NAME = {"P": "Player", "B": "Banker", "T": "Tie", "PP": "Player pair", "BP": "Banker pair"}
ODDS = {"P": "1 to 1", "B": "0.95 to 1", "T": "8 to 1", "PP": "11 to 1", "BP": "11 to 1"}
BET_MS = 45_000                  # time to bet, and for the shoe holder to press Deal
RESULT_MS = 9_000                # how long a result stays up before the next round
MAX_TIMEOUTS = 3                 # this many missed rounds in a row and you are taken off the table
HIST_KEEP = 78
LOG_KEEP = 16
_rng = random.SystemRandom()


# ---------------------------------------------------------------------------------------------
# Cards. A card is a number 0..51: suit = n // 13 (S H D C), rank = n % 13 + 1 (1 = Ace ... 13 = King).
# ---------------------------------------------------------------------------------------------
def cid(rank, suit):
    return SUITS.index(suit) * 13 + rank - 1


def rank(c):
    return c % 13 + 1


def suit(c):
    return SUITS[c // 13]


def value(c):
    """Baccarat value of a card: Ace 1, 2-9 face value, ten and court cards 0."""
    r = rank(c)
    return 0 if r >= 10 else r


def pair(c):
    """How a card is sent to the browser: [rank, suit]."""
    return [rank(c), suit(c)]


def total(cards):
    """A hand is worth the last digit of the sum of its cards."""
    return sum(value(c) for c in cards) % 10


def new_shoe():
    """A shuffled 8-deck shoe with the burn done: the first card is turned and that many cards are burned with it."""
    shoe = list(range(52)) * DECKS
    _rng.shuffle(shoe)
    first = shoe.pop()
    burn = 10 if rank(first) >= 10 else rank(first)
    del shoe[-burn:]
    return shoe


def is_natural(p_total, b_total):
    return p_total >= 8 or b_total >= 8


def player_draws(p_total):
    """The Player hand draws on 0 to 5, stands on 6 or 7 (8 and 9 are naturals)."""
    return p_total <= 5


def banker_draws(b_total, p3):
    """b_total: the Banker's two-card total. p3: the value of the Player's third card, or None if the Player stood."""
    if p3 is None:
        return b_total <= 5
    if b_total <= 2:
        return True
    if b_total == 3:
        return p3 != 8
    if b_total == 4:
        return 2 <= p3 <= 7
    if b_total == 5:
        return 4 <= p3 <= 7
    if b_total == 6:
        return p3 in (6, 7)
    return False


def deal_hand(draw):
    """Play one hand out of `draw()` (which gives the next card). Returns (player_cards, banker_cards)."""
    p, b = [draw()], [draw()]
    p.append(draw())
    b.append(draw())
    p3 = None
    if not is_natural(total(p), total(b)):
        if player_draws(total(p)):
            p.append(draw())
            p3 = value(p[2])
        if banker_draws(total(b[:2]), p3):
            b.append(draw())
    return p, b


def outcome(p, b):
    """'P', 'B' or 'T'."""
    pt, bt = total(p), total(b)
    return "P" if pt > bt else "B" if bt > pt else "T"


def has_pair(cards):
    return rank(cards[0]) == rank(cards[1])


def bet_net(spot, amt, res, pp, bp):
    """Chips won (+) or lost (-) on one bet, and a word for it. amt is a multiple of BET_STEP."""
    if spot == "P":
        return (amt, "win") if res == "P" else (0, "push") if res == "T" else (-amt, "lose")
    if spot == "B":
        return (amt * 19 // 20, "win") if res == "B" else (0, "push") if res == "T" else (-amt, "lose")
    if spot == "T":
        return (amt * 8, "win") if res == "T" else (-amt, "lose")
    hit = pp if spot == "PP" else bp
    return (amt * 11, "win") if hit else (-amt, "lose")


# ---------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------
def _log(state, uid, act, extra=None):
    state["n"] += 1
    entry = {"n": state["n"], "u": uid, "a": act}
    if extra is not None:
        entry["x"] = extra
    state["log"].append(entry)
    del state["log"][:-LOG_KEEP]


def _draw(state):
    if not state["shoe"]:                       # never happens in practice: CUT_AT leaves far more than a round needs
        state["shoe"] = new_shoe()
        state["reshuffles"] += 1
        _log(state, None, "shuffle")
    return state["shoe"].pop()


def _active(state):
    return [u for u in state["players"] if u not in state["left"]]


def _holder(state, after):
    """The shoe holder for round number `after` (1-based): seats take turns, skipping anybody who left."""
    seats = state["players"]
    for k in range(len(seats)):
        u = seats[(after - 1 + k) % len(seats)]
        if u not in state["left"]:
            return u
    return seats[0]


def committed(state, uid):
    rnd = state["rnd"]
    if not rnd or rnd.get("done"):
        return 0
    return sum(rnd["bets"].get(str(uid), {}).values())


def holdings(state, uid):
    """Chips in the stack plus chips on the table."""
    return state["chips"][str(uid)] + committed(state, uid)


def _eligible(state):
    """Players who could bet this round: they hold at least the minimum bet."""
    return [u for u in _active(state) if holdings(state, u) >= MIN_BET]


def _decided(state, u):
    rnd = state["rnd"]
    return bool(rnd["bets"].get(str(u))) or u in rnd["sit"]


def _undecided(state):
    return [u for u in _eligible(state) if not _decided(state, u)]


def _any_bets(state):
    return any(b for b in state["rnd"]["bets"].values())


def _refund(state, uid):
    """Take a player's bets off the table and put the chips back in their stack."""
    rnd, k = state["rnd"], str(uid)
    state["chips"][k] += sum(rnd["bets"].pop(k, {}).values())


# ---------------------------------------------------------------------------------------------
# Setting up
# ---------------------------------------------------------------------------------------------
def new_table(players, rounds, now):
    """players: user ids. Seats are shuffled; the first seat holds the shoe first (so the first shoe holder is random)."""
    seats = list(players)
    _rng.shuffle(seats)
    rounds = max(1, int(rounds))
    state = {"players": seats, "rounds": rounds, "round_no": 0, "left": [], "timeouts": {},
             "chips": {str(u): START_CHIPS for u in seats}, "invested": {str(u): START_CHIPS for u in seats},
             "lastbets": {}, "shoe": new_shoe(), "reshuffles": 0, "phase": "bet", "rnd": None, "last": None,
             "hist": [], "tally": {"P": 0, "B": 0, "T": 0, "PP": 0, "BP": 0, "N": 0}, "house": 0,
             "log": [], "n": 0, "deadline": 0, "summary": None, "winner": None, "reason": ""}
    _log(state, seats[0], "start")
    _next_round(state, now)
    _pump(state, now)
    return state


def _next_round(state, now):
    if len(_active(state)) < 2:
        return _finish(state, now, "Everyone else left the table")
    if state["round_no"] >= state["rounds"]:
        return _finish(state, now, f"All {state['rounds']} round{'s' if state['rounds'] != 1 else ''} played")
    state["round_no"] += 1
    shuffled = False
    if len(state["shoe"]) < CUT_AT:
        state["shoe"] = new_shoe()
        state["reshuffles"] += 1
        shuffled = True
        _log(state, None, "shuffle")
    holder = _holder(state, state["round_no"])
    state["rnd"] = {"no": state["round_no"], "holder": holder, "bets": {}, "sit": [], "p": [], "b": [],
                    "res": None, "done": False, "shuffled": shuffled}
    state["phase"] = "bet"
    state["deadline"] = now + BET_MS
    _log(state, holder, "round", state["round_no"])


def _finish(state, now, reason):
    rnd = state["rnd"]
    if rnd and not rnd.get("done"):
        for u in state["players"]:                     # a table closing in the middle of betting gives the bets back
            _refund(state, u)
        rnd["done"] = True
    state["phase"] = "over"
    state["deadline"] = 0
    rows = []
    for u in state["players"]:
        k = str(u)
        rows.append({"id": u, "chips": state["chips"][k], "invested": state["invested"][k],
                     "net": state["chips"][k] - state["invested"][k], "left": u in state["left"]})
    rows.sort(key=lambda r: -r["net"])
    state["summary"] = rows
    state["winner"] = rows[0]["id"] if rows and (len(rows) == 1 or rows[0]["net"] != rows[1]["net"]) else None
    state["reason"] = reason
    _log(state, None, "over")


# ---------------------------------------------------------------------------------------------
# Dealing and settling
# ---------------------------------------------------------------------------------------------
def _deal(state, now):
    rnd = state["rnd"]
    p, b = deal_hand(lambda: _draw(state))
    res = outcome(p, b)
    pp, bp = has_pair(p), has_pair(b)
    rnd["p"], rnd["b"], rnd["res"] = p, b, res
    _log(state, rnd["holder"], "deal")
    rows, total_net = [], 0
    for u in state["players"]:
        k = str(u)
        mine = rnd["bets"].get(k)
        if not mine:
            continue
        lines, net = [], 0
        for spot in SPOTS:
            amt = mine.get(spot, 0)
            if not amt:
                continue
            n, tag = bet_net(spot, amt, res, pp, bp)
            state["chips"][k] += amt + n                    # the stake comes back with the win (a loss leaves nothing)
            net += n
            lines.append({"spot": spot, "amt": amt, "net": n, "tag": tag})
        state["lastbets"][k] = dict(mine)
        rows.append({"id": u, "bets": lines, "net": net})
        total_net += net
    rnd["done"] = True
    state["house"] -= total_net
    state["tally"][res] += 1
    state["tally"]["PP"] += pp
    state["tally"]["BP"] += bp
    nat = is_natural(total(p[:2]), total(b[:2]))
    state["tally"]["N"] += nat
    state["hist"].append({"w": res, "pp": pp, "bp": bp, "nat": nat, "pt": total(p), "bt": total(b)})
    del state["hist"][:-HIST_KEEP]
    state["last"] = {"round": rnd["no"], "holder": rnd["holder"], "p": [pair(c) for c in p], "b": [pair(c) for c in b],
                     "pt": total(p), "bt": total(b), "res": res, "pp": pp, "bp": bp, "natural": nat, "rows": rows,
                     "house": -total_net}
    state["phase"] = "result"
    state["deadline"] = now + RESULT_MS
    _log(state, rnd["holder"], "settle", res)


def _skip_round(state, now):
    """Nobody is betting: the round is not dealt (it still counts)."""
    _log(state, state["rnd"]["holder"], "no_bets")
    state["rnd"]["done"] = True
    _next_round(state, now)


# ---------------------------------------------------------------------------------------------
# Players leaving, and things that happen by themselves
# ---------------------------------------------------------------------------------------------
def _leave(state, uid, now):
    if uid in state["left"] or state["phase"] == "over" or uid not in state["players"]:
        return
    state["left"].append(uid)
    _log(state, uid, "leave")
    if len(_active(state)) < 2:
        return _finish(state, now, "Everyone else left the table")
    rnd = state["rnd"]
    if state["phase"] == "bet":
        _refund(state, uid)                              # bets are only held until the deal
        if rnd["holder"] == uid:
            rnd["holder"] = _holder(state, state["round_no"])
    _pump(state, now)


def _pump(state, now):
    """Players who left sit out; a round in which nobody bets is skipped."""
    for _ in range(400):
        if state["phase"] != "bet":
            return
        rnd = state["rnd"]
        for u in _undecided(state):
            if u in state["left"]:
                rnd["sit"].append(u)
        if _undecided(state):
            return                                       # still waiting for somebody's bet
        if _any_bets(state):
            return                                       # the shoe holder presses Deal
        _skip_round(state, now)


def _miss(state, uid, now):
    """A timer ran out on somebody. Returns True when this player has now been taken off the table."""
    k = str(uid)
    state["timeouts"][k] = state["timeouts"].get(k, 0) + 1
    _log(state, uid, "timeout")
    return state["timeouts"][k] >= MAX_TIMEOUTS


def settle(state, now):
    """Deal with a timer that has run out. Returns True if the state changed."""
    changed = False
    for _ in range(40):
        if state["phase"] == "over" or not state["deadline"] or now < state["deadline"]:
            break
        changed = True
        rnd = state["rnd"]
        if state["phase"] == "result":
            _next_round(state, now)
            _pump(state, now)
            continue
        # Time is up for betting: whoever has not decided sits out (and misses a round), then the cards go out.
        und = _undecided(state)
        gone = []
        for u in und:
            rnd["sit"].append(u)
            if _miss(state, u, now):
                gone.append(u)
        if _any_bets(state):
            if not und and _miss(state, rnd["holder"], now):
                gone.append(rnd["holder"])               # everyone was ready and the shoe holder sat on the button
            _deal(state, now)
        else:
            _skip_round(state, now)
        for u in gone:
            _leave(state, u, now)
        _pump(state, now)
    return changed


# ---------------------------------------------------------------------------------------------
# What a player may do
# ---------------------------------------------------------------------------------------------
def options(state, uid):
    ph, rnd = state["phase"], state["rnd"]
    if ph == "over" or uid in state["left"] or uid not in state["players"]:
        return []
    k = str(uid)
    out = []
    if ph == "bet":
        if rnd["holder"] == uid and _any_bets(state):
            out.append({"a": "deal"})
        if uid in _eligible(state):
            mine = rnd["bets"].get(k, {})
            out.append({"a": "bet", "min": MIN_BET, "step": BET_STEP, "avail": state["chips"][k], "mine": dict(mine),
                        "last": dict(state["lastbets"].get(k, {}))})
            out.append({"a": "sit"})
            if mine:
                out.append({"a": "clear"})
            elif state["lastbets"].get(k) and sum(state["lastbets"][k].values()) <= state["chips"][k]:
                out.append({"a": "repeat"})
    elif ph == "result" and rnd["holder"] == uid:
        out.append({"a": "next"})
    out.append({"a": "add", "min": ISSUE_STEP, "max": ISSUE_MAX, "step": ISSUE_STEP})
    return out


def _set_bet(state, uid, spot, amt):
    """Put `amt` on one spot (replacing what was there; 0 takes it off). Returns an error sentence or None."""
    rnd, k = state["rnd"], str(uid)
    if spot not in SPOTS:
        return "Unknown bet."
    if amt != 0 and (amt < MIN_BET or amt % BET_STEP):
        return f"Bet a multiple of {BET_STEP} chips, at least {MIN_BET}."
    mine = rnd["bets"].setdefault(k, {})
    old = mine.get(spot, 0)
    if amt - old > state["chips"][k]:
        if not mine:
            rnd["bets"].pop(k, None)
        return "You do not have enough chips for that bet. You can issue more any time."
    state["chips"][k] += old - amt
    if amt:
        mine[spot] = amt
    else:
        mine.pop(spot, None)
    if not mine:
        rnd["bets"].pop(k, None)
    return None


def act(state, uid, action, now):
    """Do something. Returns an error sentence, or None when it worked."""
    ph = state["phase"]
    if ph == "over":
        return "This table is closed."
    if uid not in state["players"] or uid in state["left"]:
        return "You are not at this table."
    if action == "leave":
        _leave(state, uid, now)
        return None
    rnd = state["rnd"]
    k = str(uid)
    if action == "deal":
        if rnd["holder"] != uid:
            return "Only the shoe holder deals."
        if ph != "bet":
            return "The cards are already dealt."
        if not _any_bets(state):
            return "Wait for at least one bet before dealing."
        _deal(state, now)
    elif action.startswith("bet:"):
        if ph != "bet":
            return "Bets are closed for this round."
        if uid not in _eligible(state):
            return "You need at least %d chips to bet. Issue some chips first." % MIN_BET
        parts = action.split(":")
        try:
            spot, amt = parts[1], int(parts[2])
        except (IndexError, ValueError):
            return "Unknown bet."
        if amt < 0:
            return "Unknown bet."
        err = _set_bet(state, uid, spot, amt)
        if err:
            return err
        if rnd["bets"].get(k) and uid in rnd["sit"]:
            rnd["sit"].remove(uid)
        _log(state, uid, "bet", committed(state, uid))
    elif action in ("sit", "clear", "repeat"):
        if ph != "bet":
            return "Bets are closed for this round."
        if uid not in _eligible(state):
            return "You need at least %d chips to bet. Issue some chips first." % MIN_BET
        if action == "repeat":
            last = state["lastbets"].get(k)
            if not last:
                return "You have no earlier bets to repeat."
            if sum(last.values()) > state["chips"][k] + committed(state, uid):
                return "You do not have enough chips to repeat your last bets."
            _refund(state, uid)
            for spot, amt in last.items():
                _set_bet(state, uid, spot, amt)
            if uid in rnd["sit"]:
                rnd["sit"].remove(uid)
            _log(state, uid, "bet", committed(state, uid))
        else:
            _refund(state, uid)
            if action == "sit":
                if uid not in rnd["sit"]:
                    rnd["sit"].append(uid)
                _log(state, uid, "sit")
    elif action.startswith("add:"):
        try:
            amt = int(action[4:])
        except ValueError:
            return "Issue a whole number of chips."
        if amt < ISSUE_STEP or amt % ISSUE_STEP or amt > ISSUE_MAX:
            return f"Issue a multiple of {ISSUE_STEP} chips, up to {ISSUE_MAX:,} at a time."
        if state["invested"][k] + amt > INVEST_CAP:
            return f"You can put in {INVEST_CAP:,} chips over a whole match."
        state["chips"][k] += amt
        state["invested"][k] += amt
        _log(state, uid, "add", amt)
        return None                                      # issuing chips is not a move: it does not reset the missed-round count
    elif action == "next":
        if rnd["holder"] != uid:
            return "Only the shoe holder opens the next round."
        if ph != "result":
            return "The round is not over yet."
        _next_round(state, now)
    else:
        return "Unknown action."
    state["timeouts"][k] = 0
    _pump(state, now)
    return None


# ---------------------------------------------------------------------------------------------
# What leaves the server
# ---------------------------------------------------------------------------------------------
def info(state):
    """The same shape the other games return: who is up next, and whether the table is over."""
    ph, rnd = state["phase"], state["rnd"]
    nxt = (state["winner"] or state["players"][0]) if ph == "over" else rnd["holder"]
    return {"next": nxt, "winner": state["winner"], "finished": ph == "over", "reason": state["reason"],
            "nudge": ph == "bet"}


def owes_bet(state, uid):
    """True while this player has not yet bet or sat out the round."""
    return state["phase"] == "bet" and uid in _undecided(state)


def public_view(state, uid, now):
    rnd, ph = state["rnd"], state["phase"]
    players = []
    for u in state["players"]:
        k = str(u)
        hold = holdings(state, u)
        row = {"id": u, "left": u in state["left"], "chips": state["chips"][k], "in_play": committed(state, u),
               "hold": hold, "invested": state["invested"][k], "net": hold - state["invested"][k],
               "bets": dict(rnd["bets"].get(k, {})) if rnd and not rnd.get("done") else {}}
        if rnd and ph == "bet":
            row["bst"] = ("bet" if rnd["bets"].get(k) else "sit" if u in rnd["sit"]
                          else "wait" if u in _eligible(state) else "out")
        players.append(row)
    table = None
    if rnd and rnd.get("done") and rnd["res"]:
        table = {"p": [pair(c) for c in rnd["p"]], "b": [pair(c) for c in rnd["b"]], "pt": total(rnd["p"]),
                 "bt": total(rnd["b"]), "res": rnd["res"]}
    total_ms = {"bet": BET_MS, "result": RESULT_MS}.get(ph, 0)
    return {"phase": ph, "rounds": state["rounds"], "round_no": state["round_no"], "holder": rnd["holder"] if rnd else None,
            "players": players, "options": options(state, uid), "table": table,
            "deadline_in": max(0, state["deadline"] - now) if state["deadline"] else 0, "total_ms": total_ms,
            "log": state["log"][-10:], "last": state["last"], "hist": state["hist"], "tally": state["tally"],
            "summary": state["summary"], "winner": state["winner"], "shoe": len(state["shoe"]),
            "shuffled": bool(rnd and rnd.get("shuffled")), "n": state["n"], "start": START_CHIPS, "min_bet": MIN_BET,
            "step": BET_STEP, "spots": list(SPOTS), "odds": ODDS, "names": SPOT_NAME, "house": state["house"]}
