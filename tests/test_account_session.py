"""Account recovery checks without contacting Supabase."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from httpx import ConnectTimeout
from utils import auth


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.sb = Mock()
        self.state = dict(sb_access_token="old", sb_refresh_token="original", compound_df="private")
        fake = patch.object(auth, "st", session_state=self.state)
        self.ui = fake.start()
        self.addCleanup(fake.stop)

    def test_rotated_pair_used_on_next_rerun(self):
        self.sb.auth.set_session.return_value.session = SimpleNamespace(
            access_token="new", refresh_token="rotated",
            user=SimpleNamespace(email="test@example.test", user_metadata={}))
        self.assertTrue(auth._is_authenticated(self.sb))
        self.assertTrue(auth._is_authenticated(self.sb))
        self.sb.auth.set_session.assert_called_with("new", "rotated")
        self.assertEqual(self.state["compound_df"], "private")

    def test_missing_session_clears_previous_workspace(self):
        self.sb.auth.set_session.return_value.session = None
        self.assertFalse(auth._is_authenticated(self.sb))
        self.assertEqual(self.state, {})

    def test_timeout_blocks_render_without_discarding_work(self):
        self.sb.auth.set_session.side_effect = ConnectTimeout("offline")
        self.ui.stop.side_effect = SystemExit
        with self.assertRaises(SystemExit):
            auth._is_authenticated(self.sb)
        self.assertEqual(self.state["compound_df"], "private")
