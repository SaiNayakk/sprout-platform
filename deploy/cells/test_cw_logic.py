"""Every rule of cw_logic.py against the incident that taught it.   python -m unittest deploy/cells/test_cw_logic.py"""
import unittest

from cw_logic import Cfg, Obs, PeerView, WitView, decide, flapping, peer_holds_me, peer_lost, replay_from, should_rebuild_copy

A = Cfg(cell='a', peer='b', preferred='b')
B = Cfg(cell='b', peer='a', preferred='b')


def alive(state='NORMAL', **kw):
    return PeerView(fresh=True, state=state, healthy=True, **dict({'at': 1000}, **kw))


def act(state, o, c=A):
    d = decide(state, o, c)
    return d.action if d else None


class Fencing(unittest.TestCase):
    def test_own_address_silent_fences_after_a_minute_not_before(self):
        self.assertIsNone(act('NORMAL', Obs(addr_down_for=59, peer_seen=True)))
        self.assertEqual(act('NORMAL', Obs(addr_down_for=60)), 'FENCE')

    def test_a_crashing_host_restarts_itself_in_30_s_and_is_not_a_failure(self):
        self.assertIsNone(act('NORMAL', Obs(hosts_down={'trading': 27})))

    def test_a_host_that_stays_down_fences_the_cell_and_says_why(self):
        d = decide('NORMAL', Obs(hosts_down={'trading': 61}), A)
        self.assertEqual((d.action, d.declared_down), ('FENCE', True))
        self.assertIn('trading', d.reason)

    def test_a_host_that_keeps_crashing_counts_as_down(self):
        self.assertEqual(act('NORMAL', Obs(flapping=True)), 'FENCE')

    def test_crashes_are_counted_per_host(self):
        """2026-10-28: Docker started five hosts together; each coming up counted once, five counted as a crash loop."""
        self.assertFalse(flapping({'edge': [1], 'trading': [2], 'money': [3], 'street': [4], 'web': [5]}, A))
        self.assertTrue(flapping({'edge': [1], 'trading': [2, 100, 200]}, A))

    def test_unreachable_to_the_other_cell_says_it_is_out_after_two_minutes(self):
        """2026-11-07: on mobile data the phone's tunnel took requests and never answered them, while its own check of its address
        and its witness beats got through: nothing took its customers over for hours."""
        self.assertIsNone(act('NORMAL', Obs(addr_unseen_for=119, peer_seen=True)))
        d = decide('NORMAL', Obs(addr_unseen_for=120), A)
        self.assertEqual((d.action, d.declared_down), ('FENCE', True))

    def test_fenced_for_its_address_then_unseen_says_it_is_out(self):
        self.assertEqual(act('FENCED', Obs(addr_unseen_for=120)), 'FENCE')

    def test_once_out_the_witness_lets_the_other_cell_take_it(self):
        o = Obs(peer_declared_for=30, wit=WitView(reachable=True, seen=True, age=5, state='FENCED', declared_down=True))
        self.assertEqual(peer_lost(o, B), 'it has said it is out')

    def test_slow_but_answering_waits_five_minutes(self):
        self.assertIsNone(act('NORMAL', Obs(sick_for=299)))
        self.assertEqual(act('NORMAL', Obs(sick_for=300)), 'FENCE')


class Takeover(unittest.TestCase):
    def test_a_silent_address_is_lost_after_two_minutes(self):
        self.assertIsNone(act('NORMAL', Obs(peer_gone_for=119, peer_seen=True, good_for=500)))
        self.assertEqual(act('NORMAL', Obs(peer_gone_for=120, peer_seen=True, good_for=500)), 'TAKEOVER')

    def test_never_seen_is_never_lost(self):
        self.assertIsNone(act('NORMAL', Obs(peer_gone_for=9999, peer_seen=False, good_for=500)))

    def test_a_sick_peer_that_still_answers_gets_ten_minutes(self):
        """2026-10-09: an overloaded cell was taken over at two minutes while it served."""
        self.assertIsNone(act('NORMAL', Obs(peer_bad_for=599, peer_seen=True, good_for=500)))
        self.assertEqual(act('NORMAL', Obs(peer_bad_for=600, peer_seen=True, good_for=500)), 'TAKEOVER')

    def test_a_peer_that_announced_it_is_out_is_taken_in_thirty_seconds(self):
        """Audit: a dead host took 13.5 minutes. The cell fences itself and says so; the other cell believes it."""
        self.assertEqual(act('NORMAL', Obs(peer_declared_for=30, peer_seen=True, good_for=500)), 'TAKEOVER')

    def test_the_lan_showing_the_peer_well_stops_a_takeover_that_cloudflare_asks_for(self):
        """The cells cannot see each other through Cloudflare, but the LAN shows both up: nobody takes anybody."""
        o = Obs(peer_gone_for=999, peer_seen=True, good_for=500, lan=alive('NORMAL'))
        self.assertIsNone(act('NORMAL', o))

    def test_the_lan_cannot_override_a_peer_that_declared_itself_out(self):
        o = Obs(peer_declared_for=40, peer_seen=True, good_for=500, lan=alive('FENCED'))
        self.assertEqual(act('NORMAL', o), 'TAKEOVER')

    def test_a_cell_that_is_not_healthy_itself_takes_nobody_over(self):
        self.assertIsNone(act('NORMAL', Obs(peer_gone_for=999, peer_seen=True, good_for=0)))

    def test_a_failed_attempt_waits(self):
        self.assertIsNone(act('NORMAL', Obs(peer_gone_for=999, peer_seen=True, good_for=500, retry_wait=True)))


class ReturningCell(unittest.TestCase):
    def test_2026_10_09_a_fenced_cell_must_not_unfence_before_the_takeover_finishes(self):
        """The phone unfenced after 65 s healthy, while the laptop was 40 s from holding it."""
        o = Obs(good_for=65, cf=alive('NORMAL', peer_ok_for=0))
        self.assertIsNone(act('FENCED', o))

    def test_it_unfences_after_210_s_healthy(self):
        self.assertEqual(act('FENCED', Obs(good_for=210)), 'UNFENCE')

    def test_it_unfences_in_30_s_when_the_other_cell_reports_it_sees_it_healthy(self):
        """Audit: after both addresses were silent for 3 minutes, writes stayed refused for 3.5 minutes more."""
        o = Obs(good_for=30, cf=alive('NORMAL', peer_ok_for=20))
        self.assertEqual(act('FENCED', o), 'UNFENCE')

    def test_it_unfences_in_30_s_when_the_other_cell_is_fenced_too_and_sees_it(self):
        """Audit: both cells fenced after a shared outage waited 211 s, each for the other to be NORMAL."""
        o = Obs(good_for=30, cf=alive('FENCED', peer_ok_for=20))
        self.assertEqual(act('FENCED', o), 'UNFENCE')

    def test_but_not_while_the_other_cell_is_taking_it_over(self):
        o = Obs(good_for=30, cf=alive('TAKING_OVER', peer_ok_for=0))
        self.assertIsNone(act('FENCED', o))

    def test_2026_10_28_not_even_after_210_s_healthy_while_the_other_cell_is_taking_it_over(self):
        """The laptop unfenced 51 s after fencing (it had been healthy longer) while the phone took it over: both served its customers."""
        o = Obs(good_for=500, lan=alive('TAKING_OVER'))
        self.assertIsNone(act('FENCED', o))

    def test_a_serving_cell_fences_when_the_other_cell_starts_taking_it_over(self):
        """The other cell no longer replicates from here: a write taken here now would be missing from what serves these customers."""
        d = decide('NORMAL', Obs(good_for=500, peer_seen=True, cf=alive('TAKING_OVER')), A)
        self.assertEqual((d.action, d.declared_down), ('FENCE', False))

    def test_a_stale_taking_over_is_not_believed(self):
        self.assertIsNone(act('NORMAL', Obs(good_for=500, peer_seen=True, cf=PeerView(fresh=False, state='TAKING_OVER'))))

    def test_2026_10_29_a_cell_fenced_for_its_address_says_it_is_out_once_its_hosts_stay_down(self):
        """Its services all stopped, its cellwatch kept beating: without saying it is out, the witness never grants the takeover."""
        d = decide('FENCED', Obs(addr_down_for=200, hosts_down={'edge': 61, 'trading': 61}), A)
        self.assertEqual((d.action, d.declared_down), ('FENCE', True))
        self.assertIsNone(act('FENCED', Obs(addr_down_for=200, hosts_down={'edge': 61}, declared=True)))
        self.assertIsNone(act('FENCED', Obs(addr_down_for=200, hosts_down={'edge': 30})))

    def test_a_fenced_cell_whose_host_is_still_down_never_unfences(self):
        self.assertIsNone(act('FENCED', Obs(good_for=999, hosts_down={'money': 5})))

    def test_a_cell_in_normal_that_finds_itself_held_fences_at_once(self):
        o = Obs(cf=alive('HOLDING', holding='a'))
        self.assertEqual(act('NORMAL', o), 'TAKEN_OVER')

    def test_held_is_seen_on_the_lan_too(self):
        o = Obs(lan=alive('HOLDING', holding='a'))
        self.assertEqual(act('NORMAL', o), 'TAKEN_OVER')

    def test_a_stale_status_is_not_believed(self):
        o = Obs(cf=PeerView(fresh=False, state='HOLDING', holding='a'))
        self.assertFalse(peer_holds_me(o, A))

    def test_2026_12_18_a_cell_started_fenced_stays_fenced_while_peer_is_unreachable(self):
        """A returning cell whose saved state was stale must not unfence on the 210 s timer without hearing from the peer."""
        o = Obs(good_for=999, peer_seen=True, startup_fenced=True)
        self.assertIsNone(act('FENCED', o))

    def test_a_cell_started_fenced_unfences_once_a_fresh_peer_sees_it_not_held(self):
        self.assertEqual(act('FENCED', Obs(good_for=30, peer_seen=True, startup_fenced=True, cf=alive('NORMAL', peer_ok_for=15))), 'UNFENCE')
        self.assertEqual(act('FENCED', Obs(good_for=30, peer_seen=True, startup_fenced=True, lan=alive('FENCED', peer_ok_for=15))), 'UNFENCE')

    def test_a_cell_started_fenced_becomes_taken_over_when_peer_holds_it(self):
        o = Obs(good_for=999, peer_seen=True, startup_fenced=True, cf=alive('HOLDING', holding='a'))
        self.assertEqual(act('FENCED', o), 'TAKEN_OVER')

    def test_a_cell_started_fenced_waits_while_peer_is_taking_it_over(self):
        o = Obs(good_for=999, peer_seen=True, startup_fenced=True, cf=alive('TAKING_OVER', peer_ok_for=60))
        self.assertIsNone(act('FENCED', o))

    def test_a_taken_over_cell_with_stale_startup_state_waits_for_peer_before_resume_stale(self):
        self.assertIsNone(act('TAKEN_OVER', Obs(peer_gone_for=999, good_for=120, startup_fenced=True)))
        self.assertEqual(act('TAKEN_OVER', Obs(peer_gone_for=999, good_for=120, startup_fenced=False)), 'RESUME_STALE')


class StaleClaims(unittest.TestCase):
    def test_after_a_failback_the_holders_last_status_means_nothing(self):
        """Found by the first automatic failback: B became NORMAL, read A's status from 14 s earlier (still 'holding b'),
        and fenced itself again."""
        o = Obs(normal_at=2000, cf=alive('HOLDING', holding='a', at=1990))
        self.assertIsNone(act('NORMAL', o))

    def test_a_claim_published_after_this_cell_became_normal_counts(self):
        """2026-10-09: the phone unfenced at 16:57:59 and the laptop said it held it at 16:58:27."""
        o = Obs(normal_at=2000, cf=alive('HOLDING', holding='a', at=2028))
        self.assertEqual(act('NORMAL', o), 'TAKEN_OVER')

    def test_a_cell_that_just_took_its_customers_back_resumes_when_the_holder_has_let_go(self):
        o = Obs(good_for=25, gave_back_recently=True, cf=alive('NORMAL'))
        self.assertEqual(act('TAKEN_OVER', o), 'RESUME')

    def test_but_not_if_the_holder_still_holds_them(self):
        o = Obs(good_for=25, gave_back_recently=True, cf=alive('HOLDING', holding='a'))
        self.assertIsNone(act('TAKEN_OVER', o))

    def test_and_not_a_cell_that_never_gave_back(self):
        o = Obs(good_for=999, gave_back_recently=False, cf=alive('NORMAL'))
        self.assertIsNone(act('TAKEN_OVER', o))


class HolderDies(unittest.TestCase):
    """Audit run 3: the phone, holding cell B's customers, went off the network; cell B stayed fenced with nobody serving them."""

    def test_a_taken_over_cell_resumes_when_its_holder_has_been_gone_five_minutes(self):
        o = Obs(peer_gone_for=301, good_for=120)
        self.assertEqual(act('TAKEN_OVER', o), 'RESUME_STALE')

    def test_not_before(self):
        self.assertIsNone(act('TAKEN_OVER', Obs(peer_gone_for=299, good_for=120)))

    def test_not_while_the_lan_still_shows_the_holder(self):
        self.assertIsNone(act('TAKEN_OVER', Obs(peer_gone_for=999, good_for=120, lan=alive('HOLDING', holding='a'))))

    def test_but_a_holder_whose_cellwatch_alone_survives_does_not_stop_it(self):
        """Audit: the phone's cellwatch outlived its services and answered over the LAN, saying it was not well."""
        sick = PeerView(fresh=True, state='HOLDING', healthy=False, holding='a', at=1000)
        self.assertEqual(act('TAKEN_OVER', Obs(peer_gone_for=999, good_for=120, lan=sick)), 'RESUME_STALE')

    def test_not_while_this_cell_is_itself_unwell(self):
        self.assertIsNone(act('TAKEN_OVER', Obs(peer_gone_for=999, good_for=30)))

    def test_a_holder_that_returns_steps_down_when_the_cell_it_holds_has_resumed(self):
        o = Obs(holding_since=1000, cf=alive('NORMAL', resumed_at=1500))
        self.assertEqual(act('HOLDING', o, B), 'YIELD')       # whichever cell it is
        self.assertEqual(act('HOLDING', o, A), 'YIELD')

    def test_but_not_for_a_resume_older_than_its_hold(self):
        o = Obs(holding_since=2000, cf=alive('NORMAL', resumed_at=1500))
        self.assertIsNone(act('HOLDING', o, A))


class BothTookEachOther(unittest.TestCase):
    """Audit: with neither able to see the other, both took over and ended HOLDING each other for good."""

    def test_the_other_cell_yields_and_the_preferred_one_keeps_what_it_took(self):
        o = Obs(cf=alive('HOLDING', holding='a'))
        self.assertEqual(act('HOLDING', o, A), 'YIELD')       # the phone gives way
        self.assertIsNone(act('HOLDING', Obs(cf=alive('HOLDING', holding='b')), B))   # the laptop keeps

    def test_also_while_a_takeover_is_in_progress(self):
        self.assertEqual(act('TAKING_OVER', Obs(cf=alive('HOLDING', holding='a')), A), 'YIELD')


class Failback(unittest.TestCase):
    def holding(self, **kw):
        return alive('HOLDING', holding='a', fb_ready=True, **kw)

    def test_a_stable_healthy_cell_asks_for_its_customers_back(self):
        self.assertEqual(act('TAKEN_OVER', Obs(good_for=180, cf=self.holding())), 'FAILBACK')

    def test_not_before_it_has_been_stable(self):
        self.assertIsNone(act('TAKEN_OVER', Obs(good_for=179, cf=self.holding())))

    def test_not_until_the_holder_is_ready(self):
        v = alive('HOLDING', holding='a', fb_ready=False)
        self.assertIsNone(act('TAKEN_OVER', Obs(good_for=999, cf=v)))

    def test_not_after_a_failed_attempt(self):
        self.assertIsNone(act('TAKEN_OVER', Obs(good_for=999, cf=self.holding(), retry_wait=True)))

    def test_it_can_use_the_lan_when_cloudflare_is_silent(self):
        self.assertEqual(act('TAKEN_OVER', Obs(good_for=999, lan=self.holding())), 'FAILBACK')


class PeerLostReasons(unittest.TestCase):
    def test_reasons_are_named(self):
        self.assertEqual(peer_lost(Obs(peer_gone_for=130), A), 'its address is silent')
        self.assertEqual(peer_lost(Obs(peer_bad_for=700), A), 'it answers but cannot serve')
        self.assertIsNone(peer_lost(Obs(), A))


class Witness(unittest.TestCase):
    """A third party outside both cells (deploy/witness): it holds each cell's lease, the cell's last beat."""

    def wit(self, age, state='NORMAL', healthy=True, declared=False):
        return WitView(reachable=True, seen=True, age=age, state=state, healthy=healthy, declared_down=declared)

    def test_blind_to_each_other_but_the_witness_sees_it_alive_so_nobody_is_taken_over(self):
        o = Obs(peer_gone_for=500, peer_seen=True, good_for=500, wit=self.wit(4))
        self.assertIsNone(act('NORMAL', o))
        self.assertIsNone(act('NORMAL', o, B))

    def test_a_lapsed_lease_is_lost_in_90_s_not_120_and_a_mobile_blip_is_not_a_death(self):
        self.assertIsNone(act('NORMAL', Obs(peer_gone_for=40, peer_seen=True, good_for=500, wit=self.wit(89))))
        d = decide('NORMAL', Obs(peer_gone_for=35, peer_seen=True, good_for=500, wit=self.wit(91)), A)
        self.assertEqual(d.action, 'TAKEOVER')
        self.assertIn('lease', d.reason)

    def test_the_home_network_still_vetoes_a_lapsed_lease(self):
        o = Obs(peer_gone_for=35, peer_seen=True, good_for=500, wit=self.wit(120), lan=alive())
        self.assertIsNone(act('NORMAL', o))

    def test_a_cell_that_says_it_is_out_is_taken_over_even_though_its_lease_is_live(self):
        o = Obs(peer_declared_for=31, peer_seen=True, good_for=500, wit=self.wit(3, state='FENCED', declared=True))
        self.assertEqual(act('NORMAL', o), 'TAKEOVER')

    def test_a_witness_that_cannot_be_reached_changes_nothing(self):
        self.assertEqual(act('NORMAL', Obs(peer_gone_for=120, peer_seen=True, good_for=500, wit=WitView())), 'TAKEOVER')
        self.assertIsNone(act('NORMAL', Obs(peer_gone_for=119, peer_seen=True, good_for=500, wit=WitView())))

    def test_a_sick_cell_that_still_beats_is_not_vetoed(self):
        o = Obs(peer_bad_for=700, peer_seen=True, good_for=500, wit=self.wit(3, healthy=False))
        self.assertEqual(act('NORMAL', o), 'TAKEOVER')


class MissingCopy(unittest.TestCase):
    """2026-10-12: the laptop's copy of the phone's database was gone for eight days; nothing made it again and the alert repeated every 30 s."""

    def test_it_is_made_again_once_it_has_been_missing_for_a_minute(self):
        self.assertFalse(should_rebuild_copy('NORMAL', 59, True, True, False))
        self.assertTrue(should_rebuild_copy('NORMAL', 60, True, True, False))

    def test_not_while_the_other_cell_cannot_be_copied_from(self):
        self.assertFalse(should_rebuild_copy('NORMAL', 600, True, False, False))

    def test_not_for_a_cell_never_seen_working(self):
        self.assertFalse(should_rebuild_copy('NORMAL', 600, False, True, False))

    def test_not_after_a_failed_attempt_until_the_wait_is_over(self):
        self.assertFalse(should_rebuild_copy('NORMAL', 600, True, True, True))

    def test_never_while_this_cell_holds_or_takes_over_the_other_or_is_handing_back(self):
        for s in ('TAKING_OVER', 'HOLDING', 'TAKEN_OVER', 'FAILING_BACK'):
            self.assertFalse(should_rebuild_copy(s, 600, True, True, False), s)

    def test_a_fenced_cell_may_make_it(self):
        self.assertTrue(should_rebuild_copy('FENCED', 600, True, True, False))


class ReplayFromTest(unittest.TestCase):
    NOW = 1_800_000_000

    def test_a_copy_heard_from_lately_replays_from_a_little_before_then_and_misses_nothing(self):
        self.assertEqual(replay_from(self.NOW - 600, self.NOW, 72), (self.NOW - 720, None))

    def test_not_knowing_when_the_copy_last_heard_replays_the_whole_journal_without_claiming_a_gap(self):
        # after a restart the subscription's worker isn't running and the time is unknown: this once alerted "71 h ago"
        since, gap = replay_from(0, self.NOW, 72)
        self.assertEqual(since, self.NOW - 71 * 3600)
        self.assertIsNone(gap)

    def test_a_copy_older_than_the_journal_says_how_many_hours_may_be_missing(self):
        since, gap = replay_from(self.NOW - 80 * 3600, self.NOW, 72)
        self.assertEqual(since, self.NOW - 71 * 3600)
        self.assertAlmostEqual(gap, 80 + 120 / 3600)


if __name__ == '__main__':
    unittest.main()
