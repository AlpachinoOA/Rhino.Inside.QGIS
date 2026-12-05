"""Which buttons a problem gets (app/suggestions.py)."""
import unittest

from rhino_inside_qgis.app import suggestions


class SuggestionTests(unittest.TestCase):
    def test_a_paused_link_can_go_live_again_or_be_reviewed(self):
        keys = [key for _, key in suggestions.fixes("W_LIVE_PAUSED")]
        self.assertTrue({"go_live", "preview", "push", "pull"} <= set(keys))

    def test_far_from_origin_leads_to_placing_the_model_and_can_be_dismissed(self):
        keys = [key for _, key in suggestions.fixes("W_FAR_FROM_ORIGIN")]
        self.assertEqual(keys, ["place_model", "dismiss"])

    def test_information_can_be_dismissed_but_errors_are_not_hidden(self):
        self.assertEqual([k for _, k in suggestions.fixes("I_PROXY_RESTORED")], ["dismiss"])
        self.assertEqual(suggestions.fixes("E_MAPPING"), [])


if __name__ == "__main__":
    unittest.main()
