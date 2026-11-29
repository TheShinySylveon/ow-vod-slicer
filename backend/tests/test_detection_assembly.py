"""Game assembly fixes found by the November 2026 full-match test.

The real 19-minute clip (one Escort win, 3-0) came out as two overlapping
games with no result because:
  1. the few-second VICTORY banner fell between 10 s coarse samples,
  2. the long post-match rank screen ("COMPETITIVE - VICTORY!") was not a
     result signal,
  3. the dense end pass saw the banner but never recorded the result, and
  4. the side-swap hero select split the match in two.

Run with the bundled Python (see test_critical_fixes.py). No network access.
"""

import json
import os
import shutil
import tempfile
import unittest

import test_critical_fixes as base  # noqa: F401  (sets up desktop env first)
from test_critical_fixes import FakeClient, _ok_reply

from app.workers.detection import classify
from app.workers.detection.assembly import build_games_from_classifications
from app.workers.detection.constants import CLASSIFY_SYSTEM, ALL_STATES
from app.workers.detection import refinement
from app.workers.detection.refinement import _apply_end_result, new_match_hero_selects


def timeline(*spans):
    """spans: (start, end_inclusive, state, extra_dict) at 10 s steps."""
    frames = []
    for start, end, state, *extra in spans:
        for ts in range(start, end + 1, 10):
            frames.append({"timestamp": float(ts), "state": state, "confidence": "high",
                           **(extra[0] if extra else {})})
    return frames


def real_match_coarse_labels():
    """Coarse labels as seen on the real clip, with the rank screen labelled."""
    return timeline(
        (0, 150, "queue"),
        (160, 160, "map_vote"),
        (170, 180, "hero_ban"),
        (190, 190, "hero_select"),
        (200, 620, "gameplay"),
        (630, 640, "round_transition"),
        (650, 670, "hero_select"),          # side swap: DEFEND
        (680, 990, "gameplay"),
        (1000, 1000, "cards"),              # team pose right after the banner
        (1010, 1020, "replay"),             # POTG
        (1030, 1100, "rank_summary", {"result": "victory"}),
        (1110, 1130, "queue"),
    )


class RankSummaryAnchorTests(unittest.TestCase):
    def test_real_match_is_one_game_with_victory(self):
        games = build_games_from_classifications(real_match_coarse_labels(), 1140)
        self.assertEqual(len(games), 1, games)
        g = games[0]
        self.assertEqual(g["game_result"], "victory")
        self.assertEqual(g["start_ts"], 190.0)          # first hero select, not the swap
        self.assertEqual(g["end_ts"], 1005.0)           # where the match ended, not after the rank screen
        self.assertFalse(g["needs_review"])

    def test_banner_and_rank_screen_make_one_game(self):
        cls = real_match_coarse_labels()
        for c in cls:
            if c["timestamp"] == 1000.0:
                c["state"] = "victory"
        games = build_games_from_classifications(cls, 1140)
        self.assertEqual(len(games), 1, games)
        self.assertEqual(games[0]["game_result"], "victory")

    def test_rank_screen_needs_a_readable_confident_result(self):
        for extra in ({"result": None}, {"result": "won?"}, {"result": "victory", "confidence": "low"}):
            with self.subTest(extra=extra):
                cls = real_match_coarse_labels()
                for c in cls:
                    if c["state"] == "rank_summary":
                        c.update(extra)
                games = build_games_from_classifications(cls, 1140)
                self.assertTrue(all(g["game_result"] is None for g in games), games)

    def test_back_to_back_matches_get_their_own_results(self):
        first = real_match_coarse_labels()[:-3]  # drop trailing queue
        second = timeline(
            (1110, 1110, "map_vote"),
            (1120, 1120, "hero_select"),
            (1130, 1700, "gameplay"),
            (1710, 1720, "potg"),
            (1730, 1780, "rank_summary", {"result": "defeat"}),
        )
        games = build_games_from_classifications(first + second, 1800)
        self.assertEqual([g["game_result"] for g in games], ["victory", "defeat"])
        self.assertEqual(games[1]["start_ts"], 1120.0)
        self.assertEqual(games[1]["end_ts"], 1730.0)  # through the POTG frames at 1710-1720

    def test_start_search_stops_at_this_matchs_bans(self):
        cls = timeline(
            (0, 0, "hero_select"),
            (10, 300, "gameplay"),               # earlier match, result missed
            (310, 310, "map_vote"),
            (320, 320, "hero_ban"),
            (330, 330, "hero_select"),
            (340, 900, "gameplay"),
            (910, 910, "victory"),
        )
        games = build_games_from_classifications(cls, 1000)
        anchored = [g for g in games if g["game_result"] == "victory"]
        self.assertEqual(len(anchored), 1)
        self.assertEqual(anchored[0]["start_ts"], 330.0)


class OrphanBridgeTests(unittest.TestCase):
    def test_side_swap_does_not_split_an_orphan_match(self):
        cls = [c for c in real_match_coarse_labels() if c["state"] != "rank_summary"]
        games = build_games_from_classifications(cls, 1140)
        self.assertEqual(len(games), 1, games)
        self.assertEqual(games[0]["start_ts"], 190.0)
        self.assertIsNone(games[0]["game_result"])
        self.assertEqual(games[0]["review_reason"], "no_result")

    def test_post_game_screens_still_separate_orphans(self):
        cls = timeline(
            (0, 300, "gameplay"),
            (310, 320, "endorsement"),
            (330, 330, "hero_select"),
            (340, 700, "gameplay"),
        )
        games = build_games_from_classifications(cls, 800)
        self.assertEqual(len(games), 2, games)

    def test_long_break_still_separates_orphans(self):
        cls = timeline(
            (0, 300, "gameplay"),
            (310, 420, "hero_select"),   # 120 s with no gameplay
            (430, 800, "gameplay"),
        )
        games = build_games_from_classifications(cls, 900)
        self.assertEqual(len(games), 2, games)


class DenseEndResultTests(unittest.TestCase):
    def _dense(self, *states):
        return [{"timestamp": 990.0 + 3 * i, "state": s, "confidence": "high"} for i, s in enumerate(states)]

    def test_banner_in_dense_frames_fills_missing_result(self):
        game = {"start_ts": 190.0, "end_ts": 1000.0, "game_result": None,
                "needs_review": True, "review_reason": "no_result"}
        _apply_end_result(game, 0, self._dense("gameplay", "gameplay", "victory", "cards"))
        self.assertEqual(game["game_result"], "victory")
        self.assertFalse(game["needs_review"])

    def test_other_review_reasons_stay_flagged(self):
        game = {"game_result": None, "needs_review": True}
        _apply_end_result(game, 0, self._dense("gameplay", "defeat"))
        self.assertEqual(game["game_result"], "defeat")
        self.assertTrue(game["needs_review"])

    def test_anchored_result_is_not_overwritten(self):
        game = {"game_result": "victory", "needs_review": False}
        _apply_end_result(game, 0, self._dense("gameplay", "defeat"))
        self.assertEqual(game["game_result"], "victory")

    def test_low_confidence_banner_is_ignored(self):
        game = {"game_result": None, "needs_review": True, "review_reason": "no_result"}
        frames = self._dense("gameplay", "victory")
        frames[1]["confidence"] = "low"
        _apply_end_result(game, 0, frames)
        self.assertIsNone(game["game_result"])
        self.assertTrue(game["needs_review"])

    def test_rank_screen_result_is_used_when_no_banner(self):
        game = {"game_result": None, "needs_review": True, "review_reason": "no_result"}
        frames = self._dense("gameplay", "potg")
        frames.append({"timestamp": 1030.0, "state": "rank_summary", "result": "Victory", "confidence": "medium"})
        _apply_end_result(game, 0, frames)
        self.assertEqual(game["game_result"], "victory")


class SplitScanTests(unittest.TestCase):
    """split_long_games must not split a match at its side swap."""

    def _states(self, *spans):
        return timeline(*spans)

    def test_side_swap_is_not_a_new_match(self):
        cls = self._states((290, 620, "gameplay"), (630, 640, "round_transition"),
                           (650, 670, "hero_select"), (680, 990, "gameplay"))
        self.assertEqual(new_match_hero_selects(cls), [])

    def test_hero_select_after_post_game_is_a_new_match(self):
        cls = self._states((0, 300, "gameplay"), (310, 330, "potg"), (340, 350, "queue"),
                           (360, 380, "hero_select"), (390, 700, "gameplay"))
        picks = new_match_hero_selects(cls)
        self.assertEqual([c["timestamp"] for c in picks], [360.0])

    def test_hero_select_after_bans_is_a_new_match(self):
        cls = self._states((0, 300, "gameplay"), (310, 310, "loading_screen"),
                           (320, 320, "map_vote"), (330, 340, "hero_ban"),
                           (350, 360, "hero_select"), (370, 700, "gameplay"))
        self.assertEqual([c["timestamp"] for c in new_match_hero_selects(cls)], [350.0])


class EndExtensionTests(unittest.TestCase):
    def test_extension_stops_at_rank_screen(self):
        dense = [(i, 1005.0 + 3 * i, "unused") for i in range(30)]
        labels = (["potg"] * 6) + (["cards"] * 2) + (["rank_summary"] * 22)
        saved = (refinement.extract_frames_at_interval, refinement.classify_frames_with_claude,
                 refinement.current_api_key)
        try:
            refinement.current_api_key = lambda: "sk-test"
            refinement.extract_frames_at_interval = lambda *a, **k: (dense, 0.0)
            refinement.classify_frames_with_claude = lambda frames, **k: [
                {"timestamp": ts, "state": labels[i], "confidence": "high"} for i, ts, _ in frames]
            games = refinement.extend_game_ends("vod.mp4", [{"start_ts": 200.0, "end_ts": 1002.0,
                                                             "game_result": "victory"}], tempfile.gettempdir())
        finally:
            (refinement.extract_frames_at_interval, refinement.classify_frames_with_claude,
             refinement.current_api_key) = saved
        last_card_ts = 1005.0 + 3 * 7
        self.assertEqual(games[0]["end_ts"], last_card_ts + 5.0)


class PromptAndTriageTests(unittest.TestCase):
    def test_prompt_and_states_know_the_rank_screen(self):
        self.assertIn("rank_summary", ALL_STATES)
        self.assertIn('"rank_summary"', CLASSIFY_SYSTEM)
        self.assertIn('"result"', CLASSIFY_SYSTEM)

    def test_triage_rank_screens_are_rechecked_by_sonnet(self):
        tmp = tempfile.mkdtemp(prefix="vod-slicer-triage-")
        saved = {n: getattr(classify, n) for n in
                 ("current_api_key", "load_feedback_prompt_additions", "update_progress", "make_client")}
        try:
            frames = []
            for i in range(100):
                path = os.path.join(tmp, f"f{i}.jpg")
                with open(path, "wb") as f:
                    f.write(b"\xff\xd8fakejpeg")
                frames.append((i, float(i * 10), path))

            def behaviour(i, kw):
                n = sum(1 for b in kw["messages"][0]["content"] if b["type"] == "image")
                reply = _ok_reply(n)
                if kw["model"] == "claude-haiku-5-5":
                    states = ["gameplay"] * n
                    if i == 0:
                        states[10] = "rank_summary"
                    reply.content[1].text = json.dumps(
                        [{"state": s, "confidence": "high", "result": "victory"} for s in states])
                return reply

            client = FakeClient(behaviour)
            classify._claude_breaker.record_success()
            classify.current_api_key = lambda: "sk-test"
            classify.load_feedback_prompt_additions = lambda: ""
            classify.update_progress = lambda *a, **k: None
            classify.make_client = lambda key: client
            results = classify.classify_two_pass(frames)
            sonnet = [kw for _, kw in client.calls if kw["model"] == "claude-sonnet-5-5"]
            self.assertTrue(sonnet, "rank screen was not sent for refinement")
            self.assertEqual(len(results), 100)
        finally:
            for n, v in saved.items():
                setattr(classify, n, v)
            shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__":
    unittest.main()
