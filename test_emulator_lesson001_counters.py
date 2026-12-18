"""PR #139 combined: independent counters for ACCEPTED saves (begin) vs COMPLETED writes (commit), and the smoke's
own on-device duplicate check (no save may still be held once the expected saves were released).
Lil Sibling (Muskegon, Grok Bot) for Mitch. LOCAL ONLY. Fakes prove the script's logic only; not emulator evidence.
"""
import unittest

import test_emulator_lesson001 as base

smoke = base.smoke
EXPECTED = {"progress": 2, "explanation": 1}


def check_save_counts(app, expected=EXPECTED):
    """Every accepted save must be exactly one completed write, and the totals must be what the lesson flow asks for."""
    for kind in ("progress", "explanation"):
        a, w = app.accepted[kind], app.writes[kind]
        if a != w:
            raise AssertionError(f"{kind}: app accepted {a} saves but {w} writes completed (duplicate or lost save)")
    for kind in ("progress", "explanation"):
        a, e = app.accepted[kind], expected[kind]
        if a != e:
            raise AssertionError(f"{kind}: app accepted {a} saves, the lesson flow makes {e} (duplicate save)")


class DuplicateSaveApp(base.FakeLessonApp):
    """BROKEN app: one Save tap starts TWO held saves of the same text (e.g. a doubled click handler). The screen looks
    exactly like the correct app: one 'Saving…', Save disabled, one release shows 'saved'."""

    def __init__(self, **kw):
        self.held_extra = []
        super().__init__(**kw)

    def start(self, barrier=False):
        super().start(barrier)
        self.held_extra = []  # a restart ends held coroutines

    def begin(self, kind, value):
        super().begin(kind, value)
        if kind == "explanation" and self.barrier:
            self.accepted[kind] += 1
            self.held_extra.append(value)

    def poll(self, dumped=False):
        if self.pending is None and self.held_extra and self.token and self.takes_token:
            self.token, self.releases = False, self.releases + 1
            self.commit("explanation", self.held_extra.pop())
            return
        super().poll(dumped)


class SaveCounterTest(unittest.TestCase):
    # Reuse the scenario runner without re-running FakeRunTest's own tests.
    setUp = base.FakeRunTest.setUp
    tearDown = base.FakeRunTest.tearDown
    run_with = base.FakeRunTest.run_with

    def test_correct_app_accepts_and_writes_each_save_exactly_once(self):
        app = self.run_with(base.FakeLessonApp())
        check_save_counts(app)
        self.assertEqual(app.accepted, EXPECTED)
        self.assertIn("no further lesson save is held", self.output)

    def test_two_starts_with_one_finished_write_fail_the_counter_check(self):
        app = DuplicateSaveApp()
        app.start(True)
        app.open, app.state, app.field = True, [2, True, 1], smoke.LESSON_EXPLANATION
        app.act(("save",))
        app.token = True
        app.poll()  # one release: one write finishes, the duplicate is still held
        self.assertEqual((app.accepted["explanation"], app.writes["explanation"]), (2, 1))
        with self.assertRaises(AssertionError) as ctx:
            check_save_counts(app)
        self.assertIn("accepted 2 saves but 1 writes completed", str(ctx.exception))

    def test_smoke_stops_when_a_duplicate_save_is_still_held(self):
        app = DuplicateSaveApp()
        with self.assertRaises(AssertionError) as ctx:
            self.run_with(app)
        self.assertIn("still held", str(ctx.exception))
        self.assertIn("explanation", str(ctx.exception))
        with self.assertRaises(AssertionError):
            check_save_counts(app)

    def test_smoke_check_leaves_no_token_behind_on_a_correct_app(self):
        app = self.run_with(base.FakeLessonApp())
        self.assertFalse(app.token)
        self.assertEqual(app.releases, 3)


if __name__ == "__main__":
    unittest.main()
