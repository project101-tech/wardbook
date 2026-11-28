"""Baccarat (Punto Banco): every rule, checked with rigged shoes, the official third-card chart, a million-hand style
simulation against the known odds, a fuzz test and the screens. Run with:
    python manage.py test core.test_baccarat
"""
import json
import random

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from . import baccarat_engine as bc
from .models import GameChallenge, GameParticipant, GameSession, ResidentProfile
from .testing import join

START = bc.START_CHIPS


def C(text):
    """'AS' '10H' 'KD' -> card number."""
    return bc.cid({"A": 1, "J": 11, "Q": 12, "K": 13}.get(text[:-1]) or int(text[:-1]), text[-1])


def go(st, uid, action, now=0):
    err = bc.act(st, uid, action, now)
    assert err is None, f"{action} by {uid}: {err}"


def fresh(n=3, rounds=5):
    st = bc.new_table(list(range(1, n + 1)), rounds, 0)
    return st, st["rnd"]["holder"]


def rig(st, *cards):
    """The next cards to be drawn, in order: Player, Banker, Player, Banker, then any third cards."""
    st["shoe"].extend(reversed([C(c) for c in cards]))


def net(st, uid):
    return bc.holdings(st, uid) - st["invested"][str(uid)]


def play(cards, bets, n=2):
    """One round with the given cards (draw order) and bets {spot: amount} by the first non-holder player.
    Returns (state, bettor)."""
    st, h = fresh(n)
    p = [u for u in st["players"] if u != h][0]
    rig(st, *cards)
    for spot, amt in bets.items():
        go(st, p, f"bet:{spot}:{amt}")
    go(st, h, "deal")
    return st, p


# ---------------------------------------------------------------------------------------------
class CardValueTests(SimpleTestCase):
    def test_card_values(self):
        self.assertEqual([bc.value(C(x)) for x in ("AS", "2H", "9D", "10C", "JS", "QH", "KD")], [1, 2, 9, 0, 0, 0, 0])

    def test_hand_is_the_last_digit_of_the_sum(self):
        self.assertEqual(bc.total([C("7S"), C("8H")]), 5)               # 15
        self.assertEqual(bc.total([C("9S"), C("AH")]), 0)               # 10
        self.assertEqual(bc.total([C("KS"), C("QH")]), 0)
        self.assertEqual(bc.total([C("9S"), C("9H"), C("9D")]), 7)      # 27
        self.assertEqual(bc.total([C("AS"), C("8H")]), 9)
        self.assertEqual(bc.total([C("5S"), C("4H"), C("JD")]), 9)

    def test_shoe_is_eight_decks_and_the_burn_is_taken(self):
        shoe = bc.new_shoe()
        total_cards = 52 * bc.DECKS
        burned = total_cards - len(shoe)
        self.assertGreaterEqual(burned, 2)                              # the turned card plus at least one more
        self.assertLessEqual(burned, 11)                                # a ten or a face card burns 10 more
        self.assertEqual(len(set(shoe)), 52)
        counts = {}
        for c in shoe:
            counts[c] = counts.get(c, 0) + 1
        self.assertLessEqual(max(counts.values()), bc.DECKS)


class ThirdCardRuleTests(SimpleTestCase):
    """The published Punto Banco chart, written out card by card (the cards the Banker DRAWS on)."""
    BANKER_DRAWS_ON = {0: range(10), 1: range(10), 2: range(10), 3: (0, 1, 2, 3, 4, 5, 6, 7, 9), 4: (2, 3, 4, 5, 6, 7),
                       5: (4, 5, 6, 7), 6: (6, 7), 7: ()}

    def test_banker_chart_when_the_player_drew(self):
        for bt, draws_on in self.BANKER_DRAWS_ON.items():
            for v in range(10):
                self.assertEqual(bc.banker_draws(bt, v), v in draws_on, (bt, v))

    def test_banker_when_the_player_stood(self):
        for bt in range(8):
            self.assertEqual(bc.banker_draws(bt, None), bt <= 5, bt)

    def test_player_draws_on_zero_to_five_and_stands_on_six_and_seven(self):
        self.assertEqual([bc.player_draws(t) for t in range(8)], [True] * 6 + [False] * 2)

    def test_naturals(self):
        self.assertTrue(bc.is_natural(8, 0) and bc.is_natural(9, 9) and bc.is_natural(3, 8) and bc.is_natural(9, 2))
        self.assertFalse(bc.is_natural(7, 7) or bc.is_natural(0, 5) or bc.is_natural(6, 7))

    def deal(self, *cards):
        shoe = [C(c) for c in cards]
        shoe.reverse()
        p, b = bc.deal_hand(shoe.pop)
        return p, b, len(shoe)

    def test_natural_player_8_stops_everything_even_if_banker_is_weak(self):
        p, b, left = self.deal("3S", "2H", "5D", "AC", "9H", "9S")      # P 8, B 3: banker would draw, but it is a natural
        self.assertEqual((len(p), len(b), left), (2, 2, 2))

    def test_natural_banker_9_stops_the_player_drawing(self):
        p, b, left = self.deal("2S", "4H", "3D", "5C", "9H", "9S")      # P 5, B 9
        self.assertEqual((len(p), len(b), left), (2, 2, 2))

    def test_player_draws_on_five_and_banker_follows_the_chart(self):
        p, b, _ = self.deal("2S", "2H", "3D", "AC", "4H", "9S")         # P 5 draws a 4; B 3 draws unless the 4 was an 8: draws
        self.assertEqual((len(p), len(b)), (3, 3))
        p, b, _ = self.deal("2S", "2H", "3D", "AC", "8H", "9S")         # P 5 draws an 8; B 3 must STAND on an 8
        self.assertEqual((len(p), len(b)), (3, 2))

    def test_player_stands_on_six_banker_draws_on_five(self):
        p, b, _ = self.deal("3S", "2H", "3D", "3C", "9H", "4S")         # P 6 stands; B 5 draws
        self.assertEqual((len(p), len(b)), (2, 3))
        self.assertEqual(bc.total(b), 4)                                # 5 + 9 = 14

    def test_player_stands_on_seven_banker_stands_on_six(self):
        p, b, left = self.deal("3S", "3H", "4D", "3C", "9H", "4S")      # P 7 stands; B 6 stands
        self.assertEqual((len(p), len(b), left), (2, 2, 2))

    def test_banker_seven_always_stands_after_a_player_draw(self):
        p, b, _ = self.deal("2S", "3H", "2D", "4C", "6H", "9S")         # P 4 draws 6; B 7 stands
        self.assertEqual((len(p), len(b)), (3, 2))

    def test_tens_and_faces_count_zero_for_the_chart(self):
        p, b, _ = self.deal("2S", "2H", "2D", "AC", "KH", "9S")         # P 4 draws a King (0); B 3 draws (not an 8)
        self.assertEqual((len(p), len(b)), (3, 3))
        p, b, _ = self.deal("2S", "3H", "3D", "3C", "10H", "9S")        # P 5 draws a 10 (0); B 6 stands (needs 6 or 7)
        self.assertEqual((len(p), len(b)), (3, 2))

    def test_the_banker_chart_uses_the_two_card_total_not_the_final_one(self):
        p, b, _ = self.deal("2S", "AH", "2D", "AC", "5H", "9S")         # P 4 draws 5 (=9); B 2 draws a 9 and ends on 1
        self.assertEqual((len(p), len(b)), (3, 3))
        self.assertEqual((bc.total(b), bc.outcome(p, b)), (1, "P"))

    def test_pairs_need_the_same_rank(self):
        self.assertTrue(bc.has_pair([C("KS"), C("KH")]))
        self.assertFalse(bc.has_pair([C("KS"), C("QH")]))               # both worth 0 but not a pair
        self.assertTrue(bc.has_pair([C("AS"), C("AD")]))

    def test_outcome(self):
        self.assertEqual(bc.outcome([C("5S"), C("2H")], [C("3D"), C("3C")]), "P")       # 7 v 6
        self.assertEqual(bc.outcome([C("5S"), C("2H")], [C("3D"), C("4C")]), "T")       # 7 v 7
        self.assertEqual(bc.outcome([C("KS"), C("2H")], [C("3D"), C("4C")]), "B")       # 2 v 7


class OddsSimulationTests(SimpleTestCase):
    """The rules above, played 200,000 times with real 8-deck shoes, must reproduce the textbook odds:
    Banker 45.86%, Player 44.62%, Tie 9.52%, house edge on Banker 1.06%, Player 1.24%, Tie 14.36%."""

    def test_the_rules_produce_the_known_probabilities(self):
        rng = random.Random(20261128)
        n = res_p = res_b = res_t = pp = bp = 0
        ev = {"P": 0, "B": 0, "T": 0, "PP": 0, "BP": 0}
        while n < 200_000:
            shoe = list(range(52)) * bc.DECKS
            rng.shuffle(shoe)
            first = shoe.pop()
            del shoe[-(10 if bc.rank(first) >= 10 else bc.rank(first)):]
            while len(shoe) >= bc.CUT_AT and n < 200_000:
                p, b = bc.deal_hand(shoe.pop)
                r = bc.outcome(p, b)
                a, c = bc.has_pair(p), bc.has_pair(b)
                n += 1
                res_p += r == "P"; res_b += r == "B"; res_t += r == "T"
                pp += a; bp += c
                for spot in ev:
                    ev[spot] += bc.bet_net(spot, 20, r, a, c)[0] / 20
        pct = lambda x: 100 * x / n
        self.assertAlmostEqual(pct(res_b), 45.86, delta=0.6)
        self.assertAlmostEqual(pct(res_p), 44.62, delta=0.6)
        self.assertAlmostEqual(pct(res_t), 9.52, delta=0.4)
        self.assertAlmostEqual(pct(pp), 7.47, delta=0.4)
        self.assertAlmostEqual(pct(bp), 7.47, delta=0.4)
        self.assertAlmostEqual(pct(ev["B"]), -1.06, delta=1.0)             # per unit bet, in percent
        self.assertAlmostEqual(pct(ev["P"]), -1.24, delta=1.0)
        self.assertAlmostEqual(pct(ev["T"]), -14.36, delta=2.5)
        self.assertAlmostEqual(pct(ev["PP"]), -10.36, delta=2.5)           # 11 to 1 on a pair: house edge about 10.4%


class PayoutTests(SimpleTestCase):
    # Player 7 (3+4), Banker 5 (2+3): the Banker draws on 5 only after a Player draw, and the Player stands on 7: no more cards
    PLAYER_WINS = ("3S", "2H", "4D", "3C")
    BANKER_WINS = ("2S", "4H", "3D", "5C")                  # P 5 draws... use naturals below to avoid drawing
    P_NAT = ("5S", "2H", "3D", "3C")                        # P 8 natural (5+3), B 5
    B_NAT = ("2S", "4H", "3D", "5C")                        # P 5 (draws), B 9 natural: nobody draws
    TIE_NAT = ("5S", "4H", "3D", "4C")                      # both 8

    def test_player_bet_pays_one_to_one(self):
        st, p = play(self.P_NAT, {"P": 100})
        self.assertEqual((st["rnd"]["res"], net(st, p)), ("P", 100))
        self.assertEqual(st["chips"][str(p)], START + 100)

    def test_banker_bet_pays_even_money_less_five_percent(self):
        st, p = play(self.B_NAT, {"B": 100})
        self.assertEqual((st["rnd"]["res"], net(st, p)), ("B", 95))
        st, p = play(self.B_NAT, {"B": 20})
        self.assertEqual(net(st, p), 19)

    def test_losing_bets_lose_the_stake(self):
        st, p = play(self.P_NAT, {"B": 100})
        self.assertEqual(net(st, p), -100)
        st, p = play(self.B_NAT, {"P": 40})
        self.assertEqual(net(st, p), -40)

    def test_tie_pushes_player_and_banker_bets_and_pays_eight_to_one(self):
        st, p = play(self.TIE_NAT, {"P": 100, "B": 60, "T": 20})
        self.assertEqual(st["rnd"]["res"], "T")
        self.assertEqual(net(st, p), 8 * 20)                              # P and B returned, Tie pays 8:1
        tags = {l["spot"]: l["tag"] for l in st["last"]["rows"][0]["bets"]}
        self.assertEqual(tags, {"P": "push", "B": "push", "T": "win"})

    def test_tie_bet_loses_when_there_is_no_tie(self):
        st, p = play(self.P_NAT, {"T": 100})
        self.assertEqual(net(st, p), -100)

    def test_pair_bets_pay_eleven_to_one_and_ignore_the_winner(self):
        # Player: K K (a pair, worth 0) then draws a 5 -> 5; Banker: 2 3 = 5 ... Player 0 draws; B 5 draws on 5? p3 = 5 -> yes
        st, p = play(("KS", "2H", "KH", "3C", "5D", "9S"), {"PP": 20, "BP": 20, "P": 20})
        lines = {l["spot"]: l for l in st["last"]["rows"][0]["bets"]}
        self.assertEqual((lines["PP"]["net"], lines["PP"]["tag"]), (220, "win"))
        self.assertEqual(lines["BP"]["net"], -20)
        self.assertEqual(net(st, p), 220 - 20 + (20 if st["rnd"]["res"] == "P" else -20 if st["rnd"]["res"] == "B" else 0))

    def test_banker_pair_pays_eleven_to_one(self):
        st, p = play(("2S", "5H", "3D", "5C"), {"BP": 40})                # P 5 (draws), B 0 = 5+5 (a pair)...
        self.assertTrue(st["last"]["bp"])
        self.assertEqual([l["net"] for l in st["last"]["rows"][0]["bets"]], [440])

    def test_pair_needs_equal_rank_not_equal_value(self):
        st, p = play(("KS", "2H", "QH", "3C", "5D", "9S"), {"PP": 20})   # K and Q are both worth 0 but are not a pair
        self.assertFalse(st["last"]["pp"])
        self.assertEqual(net(st, p), -20)

    def test_several_bets_in_one_round_add_up(self):
        st, p = play(self.P_NAT, {"P": 100, "B": 40, "T": 20})
        self.assertEqual(net(st, p), 100 - 40 - 20)

    def test_every_payout_is_a_whole_number_of_chips(self):
        for amt in range(bc.BET_STEP, 2001, bc.BET_STEP):
            for spot in bc.SPOTS:
                for res in "PBT":
                    for pr in (False, True):
                        n, _ = bc.bet_net(spot, amt, res, pr, pr)
                        self.assertIsInstance(n, int)

    def test_house_books_the_opposite_of_the_players(self):
        st, p = play(self.B_NAT, {"P": 100})
        self.assertEqual(st["house"], 100)
        st, p = play(self.P_NAT, {"P": 100})
        self.assertEqual(st["house"], -100)

    def test_natural_stops_third_cards_in_a_real_round(self):
        st, p = play(self.P_NAT + ("9H", "9S"), {"P": 20})
        self.assertEqual((len(st["rnd"]["p"]), len(st["rnd"]["b"])), (2, 2))
        self.assertEqual(st["last"]["natural"], True)


class BettingTests(SimpleTestCase):
    def test_bets_come_out_of_the_stack_but_holdings_do_not_change(self):
        st, h = fresh()
        p = [u for u in st["players"] if u != h][0]
        go(st, p, "bet:P:100")
        go(st, p, "bet:T:40")
        self.assertEqual((st["chips"][str(p)], bc.committed(st, p), bc.holdings(st, p)), (860, 140, START))

    def test_a_spot_can_be_changed_or_removed_until_the_deal(self):
        st, h = fresh()
        p = [u for u in st["players"] if u != h][0]
        go(st, p, "bet:P:100"); go(st, p, "bet:P:60")
        self.assertEqual((st["chips"][str(p)], st["rnd"]["bets"][str(p)]), (940, {"P": 60}))
        go(st, p, "bet:P:0")
        self.assertEqual((st["chips"][str(p)], str(p) in st["rnd"]["bets"]), (START, False))

    def test_bad_bets_are_refused_and_nothing_is_taken(self):
        st, h = fresh()
        p = [u for u in st["players"] if u != h][0]
        for bad in ("bet:P:10", "bet:P:30", "bet:P:25", "bet:X:100", "bet:P:-20", "bet:P:abc", "bet:P", "bet:", "bet:P:1000000"):
            self.assertTrue(bc.act(st, p, bad, 0), bad)
        self.assertEqual((st["chips"][str(p)], st["rnd"]["bets"]), (START, {}))

    def test_cannot_bet_more_than_you_hold_in_total_across_spots(self):
        st, h = fresh()
        p = [u for u in st["players"] if u != h][0]
        go(st, p, "bet:P:600")
        self.assertIn("enough chips", bc.act(st, p, "bet:B:420", 0))
        go(st, p, "bet:B:400")
        self.assertEqual(st["chips"][str(p)], 0)

    def test_the_shoe_holder_can_bet_too(self):
        st, h = fresh()
        go(st, h, "bet:B:100")
        self.assertEqual(bc.committed(st, h), 100)

    def test_only_the_shoe_holder_deals_and_only_with_a_bet_in(self):
        st, h = fresh()
        other = [u for u in st["players"] if u != h][0]
        self.assertEqual(bc.act(st, other, "deal", 0), "Only the shoe holder deals.")
        self.assertEqual(bc.act(st, h, "deal", 0), "Wait for at least one bet before dealing.")
        self.assertNotIn("deal", [o["a"] for o in bc.options(st, h)])
        go(st, other, "bet:P:20")
        self.assertIn("deal", [o["a"] for o in bc.options(st, h)])
        go(st, h, "deal")
        self.assertEqual(st["phase"], "result")
        self.assertEqual(bc.act(st, h, "deal", 0), "The cards are already dealt.")
        self.assertEqual(bc.act(st, other, "bet:P:20", 0), "Bets are closed for this round.")

    def test_sit_clear_and_repeat(self):
        st, h = fresh()
        p = [u for u in st["players"] if u != h][0]
        go(st, p, "bet:P:100"); go(st, p, "bet:T:20")
        go(st, p, "clear")
        self.assertEqual((st["chips"][str(p)], st["rnd"]["bets"]), (START, {}))
        go(st, p, "bet:B:60")
        go(st, p, "sit")
        self.assertEqual((st["chips"][str(p)], st["rnd"]["bets"], p in st["rnd"]["sit"]), (START, {}, True))
        go(st, p, "bet:B:60")
        self.assertNotIn(p, st["rnd"]["sit"])
        go(st, h, "deal")
        go(st, h, "next")                                                   # round 2
        self.assertIn("repeat", [o["a"] for o in bc.options(st, p)])
        go(st, p, "repeat")
        self.assertEqual(st["rnd"]["bets"][str(p)], {"B": 60})
        self.assertEqual(bc.act(st, p, "repeat", 0) is None, True)           # repeating again replaces, never doubles
        self.assertEqual(st["rnd"]["bets"][str(p)], {"B": 60})

    def test_everyone_sitting_out_skips_the_round_and_it_counts(self):
        st, h = fresh(3, rounds=5)
        for u in st["players"]:
            go(st, u, "sit")
        self.assertEqual((st["phase"], st["rnd"]["no"]), ("bet", 2))
        self.assertIn("no_bets", [e["a"] for e in st["log"]])

    def test_the_shoe_moves_to_the_next_seat_each_round(self):
        st, h = fresh(3, rounds=6)
        holders = []
        for _ in range(6):
            holders.append(st["rnd"]["holder"])
            go(st, st["rnd"]["holder"], "bet:P:20")
            go(st, st["rnd"]["holder"], "deal")
            if st["phase"] == "result":
                go(st, st["rnd"]["holder"], "next")
        seats = st["players"]
        i = seats.index(holders[0])
        self.assertEqual(holders, [seats[(i + k) % 3] for k in range(6)])


class IssuingChipsTests(SimpleTestCase):
    def test_everyone_starts_with_the_same_stack_which_counts_as_invested(self):
        st, h = fresh(4)
        self.assertEqual(set(st["chips"].values()), {START})
        self.assertEqual(set(st["invested"].values()), {START})

    def test_chips_can_be_issued_any_time_and_go_into_the_account(self):
        st, h = fresh()
        p = [u for u in st["players"] if u != h][0]
        go(st, p, "add:500")
        self.assertEqual((st["chips"][str(p)], st["invested"][str(p)]), (START + 500, START + 500))
        go(st, p, "bet:P:100"); go(st, h, "deal")                             # during the result too
        go(st, p, "add:20")
        self.assertEqual(st["invested"][str(p)], START + 520)
        self.assertEqual(bc.public_view(st, p, 0)["players"][st["players"].index(p)]["net"], net(st, p))

    def test_issuing_does_not_change_net_only_chips_and_invested(self):
        st, h = fresh()
        p = [u for u in st["players"] if u != h][0]
        before = net(st, p)
        go(st, p, "add:1000")
        self.assertEqual(net(st, p), before)

    def test_bad_amounts_are_refused(self):
        st, h = fresh()
        p = [u for u in st["players"] if u != h][0]
        for bad in ("add:0", "add:10", "add:25", "add:-20", "add:abc", "add:", f"add:{bc.ISSUE_MAX + 20}"):
            self.assertTrue(bc.act(st, p, bad, 0), bad)
        self.assertEqual(st["invested"][str(p)], START)

    def test_total_issued_is_capped(self):
        st, h = fresh()
        p = [u for u in st["players"] if u != h][0]
        for _ in range(9):
            go(st, p, f"add:{bc.ISSUE_MAX}")
        self.assertIn("over a whole match", bc.act(st, p, f"add:{bc.ISSUE_MAX}", 0))

    def test_a_broke_player_cannot_bet_until_they_issue_chips(self):
        st, h = fresh()
        p = [u for u in st["players"] if u != h][0]
        go(st, p, "bet:P:1000")
        go(st, h, "bet:P:20")
        go(st, h, "deal")                                                     # p loses everything or doubles; force the stack
        st["chips"][str(p)] = 0
        go(st, h, "next")
        self.assertNotIn(p, bc._eligible(st))
        self.assertEqual([o["a"] for o in bc.options(st, p)], ["add"])
        self.assertIn("Issue some chips", bc.act(st, p, "bet:P:20", 0))
        go(st, p, "add:100")
        self.assertIn(p, bc._eligible(st))
        go(st, p, "bet:P:20")

    def test_issued_chips_work_in_the_next_bet_even_mid_betting(self):
        st, h = fresh()
        p = [u for u in st["players"] if u != h][0]
        go(st, p, "bet:P:1000")
        self.assertIn("enough chips", bc.act(st, p, "bet:B:20", 0))
        go(st, p, "add:100")
        go(st, p, "bet:B:100")

    def test_final_account_shows_chips_invested_and_net(self):
        st, h = fresh(2, rounds=1)
        p = [u for u in st["players"] if u != h][0]
        go(st, p, "add:500")
        rig(st, "5S", "2H", "3D", "3C")                                       # Player natural 8
        go(st, p, "bet:P:100"); go(st, h, "deal"); go(st, h, "next")
        self.assertEqual(st["phase"], "over")
        rows = {r["id"]: r for r in st["summary"]}
        self.assertEqual(rows[p], {"id": p, "chips": START + 500 + 100, "invested": START + 500, "net": 100, "left": False})
        self.assertEqual(rows[h]["net"], 0)
        self.assertEqual(st["winner"], p)
        self.assertEqual(st["summary"][0]["id"], p)


class RoundFlowTests(SimpleTestCase):
    def test_round_result_waits_then_next_round_opens_by_itself_or_by_the_holder(self):
        st, h = fresh(2)
        p = [u for u in st["players"] if u != h][0]
        go(st, p, "bet:P:20"); go(st, h, "deal")
        self.assertEqual(bc.act(st, p, "next", 0), "Only the shoe holder opens the next round.")
        bc.settle(st, 1000)
        self.assertEqual(st["phase"], "result")                               # not yet
        self.assertTrue(bc.settle(st, bc.RESULT_MS + 1))
        self.assertEqual((st["phase"], st["rnd"]["no"]), ("bet", 2))

    def test_the_match_ends_after_the_chosen_number_of_rounds(self):
        for rounds in (1, 3, 10):
            st, h = fresh(3, rounds=rounds)
            played = 0
            while st["phase"] != "over":
                holder = st["rnd"]["holder"]
                go(st, holder, "bet:P:20")
                go(st, holder, "deal")
                played += 1
                go(st, holder, "next")
            self.assertEqual((played, st["round_no"]), (rounds, rounds))
            self.assertEqual(st["tally"]["P"] + st["tally"]["B"] + st["tally"]["T"], rounds)

    def test_history_and_tally_record_every_round(self):
        st, h = fresh(2, rounds=3)
        p = [u for u in st["players"] if u != h][0]
        rig(st, "5S", "2H", "3D", "3C")                                       # P natural 8, no pair
        go(st, p, "bet:P:20"); go(st, h, "deal")
        self.assertEqual(st["hist"], [{"w": "P", "pp": False, "bp": False, "nat": True, "pt": 8, "bt": 5}])
        self.assertEqual(st["tally"], {"P": 1, "B": 0, "T": 0, "PP": 0, "BP": 0, "N": 1})

    def test_a_new_shoe_is_shuffled_when_few_cards_are_left(self):
        st, h = fresh(2)
        st["shoe"] = st["shoe"][:bc.CUT_AT - 1]
        p = [u for u in st["players"] if u != h][0]
        go(st, p, "bet:P:20"); go(st, h, "deal"); go(st, h, "next")
        self.assertGreater(len(st["shoe"]), 300)
        self.assertEqual(st["reshuffles"], 1)

    def test_a_round_never_runs_out_of_cards(self):
        st, h = fresh(2)
        st["shoe"] = st["shoe"][:bc.CUT_AT]                                    # exactly the cut: a round uses at most six
        p = [u for u in st["players"] if u != h][0]
        go(st, p, "bet:P:20"); go(st, h, "deal")
        self.assertEqual(st["phase"], "result")
        self.assertEqual(st["reshuffles"], 0)


class TimerAndLeavingTests(SimpleTestCase):
    def test_time_up_players_who_did_not_bet_sit_out_and_miss_a_round_then_the_cards_go_out(self):
        st, h = fresh(3)
        a, b = [u for u in st["players"] if u != h]
        go(st, a, "bet:P:20"); go(st, h, "sit")
        self.assertTrue(bc.settle(st, bc.BET_MS + 1))
        self.assertEqual(st["phase"], "result")
        self.assertEqual(st["timeouts"].get(str(b)), 1)
        self.assertEqual(st["timeouts"].get(str(h), 0), 0)                     # the holder was waiting for b, not at fault

    def test_holder_is_at_fault_only_when_everyone_had_decided(self):
        st, h = fresh(3)
        a, b = [u for u in st["players"] if u != h]
        go(st, a, "bet:P:20"); go(st, b, "sit")
        self.assertTrue(bc.settle(st, bc.BET_MS + 1))
        self.assertEqual(st["timeouts"].get(str(h)), 1)

    def test_nobody_betting_for_the_whole_time_skips_the_round(self):
        st, h = fresh(3)
        self.assertTrue(bc.settle(st, bc.BET_MS + 1))
        self.assertEqual(st["rnd"]["no"], 2)

    def test_nothing_happens_before_the_deadline(self):
        st, h = fresh()
        self.assertFalse(bc.settle(st, 1000))

    def test_three_missed_rounds_take_a_player_off_the_table(self):
        st = bc.new_table([1, 2, 3], 50, 0)
        now = 0
        for _ in range(40):
            if st["left"] or st["phase"] == "over":
                break
            now += 10 ** 6
            bc.settle(st, now)
        self.assertTrue(st["left"] or st["phase"] == "over")

    def test_betting_clears_the_missed_count(self):
        st, h = fresh(3)
        p = [u for u in st["players"] if u != h][0]
        st["timeouts"][str(p)] = 2
        go(st, p, "bet:P:20")
        self.assertEqual(st["timeouts"][str(p)], 0)

    def test_leaving_before_the_deal_gives_the_bets_back(self):
        st, h = fresh(3)
        p = [u for u in st["players"] if u != h][0]
        go(st, p, "bet:P:100")
        go(st, p, "leave")
        self.assertEqual((st["chips"][str(p)], st["rnd"]["bets"]), (START, {}))
        self.assertEqual(bc.act(st, p, "bet:P:20", 0), "You are not at this table.")

    def test_the_shoe_holder_leaving_passes_the_shoe_on(self):
        st, h = fresh(3)
        go(st, h, "leave")
        self.assertNotEqual(st["rnd"]["holder"], h)
        self.assertNotIn(st["rnd"]["holder"], st["left"])

    def test_leaving_when_two_play_ends_the_match(self):
        st, h = fresh(2)
        go(st, st["players"][0], "leave")
        self.assertEqual(st["phase"], "over")
        self.assertEqual(sum(r["chips"] for r in st["summary"]), 2 * START)

    def test_closing_the_table_during_betting_returns_every_chip(self):
        st, h = fresh(3)
        a, b = [u for u in st["players"] if u != h]
        go(st, a, "bet:P:100"); go(st, b, "bet:B:200")
        go(st, a, "leave"); go(st, b, "leave")
        self.assertEqual(st["phase"], "over")
        self.assertEqual(sorted(st["chips"].values()), [START] * 3)

    def test_left_players_are_skipped_for_the_shoe(self):
        st, h = fresh(4, rounds=6)
        gone = [u for u in st["players"] if u != h][0]
        go(st, gone, "leave")
        for _ in range(3):
            holder = st["rnd"]["holder"]
            self.assertNotEqual(holder, gone)
            go(st, holder, "bet:P:20"); go(st, holder, "deal"); go(st, holder, "next")


class PrivacyTests(SimpleTestCase):
    def test_view_never_contains_the_shoe_and_is_json(self):
        st, h = fresh(3)
        for who in st["players"]:
            v = bc.public_view(st, who, 0)
            self.assertIsInstance(v["shoe"], int)
            self.assertNotIn('"shoe": [', json.dumps(v))
        go(st, h, "bet:P:20"); go(st, h, "deal")
        v = bc.public_view(st, h, 0)
        self.assertEqual(len(v["table"]["p"]) >= 2 and len(v["table"]["b"]) >= 2, True)
        json.dumps(v)

    def test_everyones_cards_are_face_up_and_bets_are_public(self):
        st, h = fresh(3)
        a = [u for u in st["players"] if u != h][0]
        go(st, a, "bet:T:60")
        other = [u for u in st["players"] if u not in (a,)][0]
        row = [p for p in bc.public_view(st, other, 0)["players"] if p["id"] == a][0]
        self.assertEqual(row["bets"], {"T": 60})


class FuzzTests(SimpleTestCase):
    """Random players, random bets, random timers: chips are conserved against the house, nobody goes below zero, the match
    always ends, nobody is ever stuck."""

    def test_random_matches(self):
        for n in (2, 3, 5, 7):
            for seed in range(10):
                rng = random.Random(n * 100 + seed)
                st = bc.new_table(list(range(1, n + 1)), rng.choice((3, 8, 15)), 0)
                now, steps = 0, 0
                while st["phase"] != "over":
                    steps += 1
                    self.assertLess(steps, 20000, "stuck")
                    json.dumps(st)
                    acts = []
                    for u in st["players"]:
                        for o in bc.options(st, u):
                            if o["a"] == "bet":
                                spot = rng.choice(bc.SPOTS)
                                top = max(o["min"], min(o["avail"], 400)) // o["step"]
                                acts.append((u, f"bet:{spot}:{rng.randrange(1, top + 1) * o['step']}"))
                            elif o["a"] == "add":
                                if rng.random() < 0.1:
                                    acts.append((u, f"add:{rng.randrange(1, 30) * o['step']}"))
                            else:
                                acts.append((u, o["a"]))
                    if not acts or rng.random() < 0.03:
                        self.assertTrue(st["deadline"], f"nobody can act in {st['phase']}")
                        now += 10 ** 6
                        bc.settle(st, now)
                    else:
                        u, a = rng.choice(acts)
                        err = bc.act(st, u, a, now)
                        self.assertTrue(err is None or a.startswith("bet:"), (u, a, err))      # only a too-big bet may be refused
                    invested = sum(st["invested"].values())
                    self.assertEqual(sum(bc.holdings(st, u) for u in st["players"]), invested - st["house"])
                    self.assertTrue(all(c >= 0 for c in st["chips"].values()), st["chips"])
                self.assertTrue(st["summary"])
                self.assertEqual(sum(r["chips"] for r in st["summary"]), sum(st["invested"].values()) - st["house"])


# ---------------------------------------------------------------------------------------------
# The screens
# ---------------------------------------------------------------------------------------------
User = get_user_model()


class BaccaratScreensTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cache.clear()
        cls.users = []
        for i, name in enumerate(("Meera", "Raj", "Asmita")):
            u = User.objects.create_user(username=f"96000000{i}0", password="x", first_name=name, last_name="T", is_active=True)
            ResidentProfile.objects.create(user=u, house_number=str(i + 1))
            join(u)
            cls.users.append(u)
        cls.outsider = User.objects.create_user(username="9600000099", password="x", first_name="Out", last_name="Side", is_active=True)
        ResidentProfile.objects.create(user=cls.outsider, house_number="9")
        join(cls.outsider)

    def start(self, rounds="20"):
        host, a, b = self.users
        self.client.force_login(host)
        r = self.client.post(reverse("game_challenge"), {"game": "baccarat", "opponents": [a.pk, b.pk], "rounds": rounds})
        self.assertEqual(r.status_code, 302)
        ch = GameChallenge.objects.get(game="baccarat")
        for u in (a, b):
            self.client.force_login(u)
            self.client.post(reverse("game_update", args=[ch.pk]), {"answer": "accepted"})
        return GameSession.objects.get(challenge=ch)

    def move(self, s, uid, m):
        self.client.force_login(User.objects.get(pk=uid))
        return self.client.post(reverse("game_move", args=[s.pk]), {"action": "bc", "move": m})

    def test_lobby_offers_baccarat_and_asks_how_many_rounds(self):
        self.client.force_login(self.users[0])
        html = self.client.get(reverse("games")).content.decode()
        self.assertIn("Baccarat", html)
        self.assertIn('name="rounds"', html)
        self.assertIn("How many rounds", html)

    def test_invitation_remembers_the_number_of_rounds(self):
        host, a, b = self.users
        self.client.force_login(host)
        self.client.post(reverse("game_challenge"), {"game": "baccarat", "opponents": [a.pk], "rounds": "30"})
        self.assertEqual(GameChallenge.objects.get(game="baccarat").time_control, "30 rounds")

    def test_a_silly_number_of_rounds_becomes_twenty(self):
        host, a, b = self.users
        self.client.force_login(host)
        self.client.post(reverse("game_challenge"), {"game": "baccarat", "opponents": [a.pk], "rounds": "999"})
        self.assertEqual(GameChallenge.objects.get(game="baccarat").time_control, "20 rounds")

    def test_table_opens_when_everyone_answers(self):
        s = self.start("10")
        self.assertEqual(s.state["rounds"], 10)
        self.assertEqual(sorted(s.state["players"]), sorted(u.pk for u in self.users))
        self.assertEqual(s.current_turn_id, s.state["rnd"]["holder"])

    def test_at_most_seven_players(self):
        self.client.force_login(self.users[0])
        extra = []
        for i in range(7):
            u = User.objects.create_user(username=f"95000000{i}0", password="x", first_name=f"P{i}", is_active=True)
            ResidentProfile.objects.create(user=u, house_number="1")
            join(u)
            extra.append(u.pk)
        self.client.post(reverse("game_challenge"), {"game": "baccarat", "opponents": extra, "rounds": "10"})
        self.assertFalse(GameChallenge.objects.filter(game="baccarat").exists())

    def test_a_round_through_the_views_pays_out_and_never_leaks_the_shoe(self):
        s = self.start("10")
        holder = s.state["rnd"]["holder"]
        other = [u.pk for u in self.users if u.pk != holder][0]
        self.assertEqual(self.move(s, other, "deal").json()["error"], "Only the shoe holder deals.")
        self.assertEqual(self.move(s, other, "bet:P:100").status_code, 200)
        self.assertEqual(self.move(s, other, "add:500").status_code, 200)
        self.assertEqual(self.move(s, holder, "deal").status_code, 200)
        s.refresh_from_db()
        st = s.state
        self.assertEqual(st["phase"], "result")
        self.assertEqual(st["invested"][str(other)], START + 500)
        self.assertEqual(sum(st["chips"].values()), sum(st["invested"].values()) - st["house"])
        body = self.client.get(reverse("game_state", args=[s.pk])).json()["game"]
        self.assertEqual(body["state"], {})                                       # the raw state is never sent
        self.assertNotIn('"shoe": [', json.dumps(body))
        self.assertEqual(body["bc"]["last"]["round"], 1)

    def test_a_bad_move_and_strangers_are_refused(self):
        s = self.start()
        self.assertEqual(self.move(s, self.users[0].pk, "nonsense").status_code, 400)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("game_play", args=[s.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("game_move", args=[s.pk]), {"action": "bc", "move": "bet:P:20"}).status_code, 403)

    def test_the_game_page_loads_with_its_script(self):
        s = self.start()
        self.client.force_login(self.users[0])
        html = self.client.get(reverse("game_play", args=[s.pk])).content.decode()
        self.assertIn("games-baccarat.js", html)
        self.assertIn("bc-game", html)

    def test_finishing_sets_the_winner_on_the_challenge(self):
        s = self.start("10")
        s.state["rounds"] = 1
        s.save(update_fields=["state"])
        holder = s.state["rnd"]["holder"]
        other = [u.pk for u in self.users if u.pk != holder][0]
        self.move(s, other, "bet:P:20")
        self.move(s, holder, "deal")
        self.move(s, holder, "next")
        s.refresh_from_db()
        self.assertFalse(s.is_active)
        self.assertEqual(s.state["phase"], "over")
