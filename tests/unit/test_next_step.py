"""The panel says what to do next, whatever state it is in."""
import unittest

from rhino_inside_qgis.app.state import AppState, LinkStatus, RhinoStatus


class NextStep(unittest.TestCase):
    def test_every_state_has_a_sentence_that_points_somewhere(self):
        for rhino in RhinoStatus:
            for link in LinkStatus:
                text = AppState(rhino=rhino, link=link).next_step
                self.assertTrue(text and text.endswith((".", "Rhino.")), (rhino, link, text))

    def test_the_journey(self):
        self.assertIn("Start Rhino", AppState().next_step)
        self.assertIn("New link", AppState(rhino=RhinoStatus.RUNNING).next_step)
        self.assertIn("Go live", AppState(rhino=RhinoStatus.RUNNING, link=LinkStatus.MANUAL).next_step)
        self.assertIn("Live:", AppState(rhino=RhinoStatus.RUNNING, link=LinkStatus.LIVE).next_step)
        self.assertIn("Close QGIS", AppState(rhino=RhinoStatus.RESTART_REQUIRED).next_step)


if __name__ == "__main__":
    unittest.main()
