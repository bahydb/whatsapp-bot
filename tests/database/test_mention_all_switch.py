import unittest
import asyncio
from unittest.mock import patch, AsyncMock

from app.features.group_mentions.mention_all import may_mention_all
from app.messages.router import process_incoming_message
from app.features.group_mentions.mention_all import read_announcement
from app.database import get_setting, set_setting
from tests._helpers import make_message


class TestMentionAllSwitch(unittest.TestCase):
    def setUp(self):
        self._orig_mention_all = get_setting("mention_all_allow_all_members", "0")
        self._orig_right_hand = get_setting("right_hand_numbers", "")
        # Ensure default setting is restored
        set_setting("mention_all_allow_all_members", "0")
        set_setting("right_hand_numbers", "")

    def tearDown(self):
        set_setting("mention_all_allow_all_members", self._orig_mention_all)
        set_setting("right_hand_numbers", self._orig_right_hand)

    def test_parse_mention_all_only_accepts_arabic_command(self):
        # -منشن الكل works
        self.assertEqual(read_announcement("-منشن الكل السلام عليكم"), "السلام عليكم")
        self.assertEqual(read_announcement("-منشن الكل"), "")

        # @all and @الكل are removed and must NOT trigger Mention All
        self.assertIsNone(read_announcement("@all"))
        self.assertIsNone(read_announcement("-@all"))
        self.assertIsNone(read_announcement("@الكل"))
        self.assertIsNone(read_announcement("-@الكل"))

    def _allowed(self, sender, **details):
        message = make_message({"chatId": "group_mention@g.us", "author": sender}, **details)
        return asyncio.run(may_mention_all(message))

    def test_switch_off_restricts_to_authorized_numbers(self):
        set_setting("mention_all_allow_all_members", "0")
        self.assertTrue(self._allowed("966500000201@c.us", is_owner=True))
        self.assertTrue(self._allowed("966500000201@c.us", is_right_hand=True))
        with patch("app.features.group_mentions.mention_all.ALSO_ALLOWED", ["966500000202"]):
            self.assertTrue(self._allowed("966500000202@c.us"))
            self.assertFalse(self._allowed("966500000203@c.us"))
        self.assertFalse(self._allowed("966500000203@c.us"))

    def test_switch_on_allows_all_group_members(self):
        set_setting("mention_all_allow_all_members", "1")
        self.assertTrue(self._allowed("966500000203@c.us"))
        self.assertTrue(self._allowed("100000000000001@lid"))

    @patch("app.whatsapp.get_group_participants", new_callable=AsyncMock, return_value=["966500000204@c.us"])
    @patch("app.whatsapp.send_text", new_callable=AsyncMock, return_value={"status_code": 201})
    def test_webhook_routing_with_switch(self, mock_send, _participants):
        payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_m_1",
                "chatId": "group_mention@g.us",
                "from": "group_mention@g.us",
                "author": "966500000227@c.us",
                "body": "-منشن الكل تنبيه للجميع",
                "fromMe": False,
                "hasMedia": False
            }
        }

        # Case A: Switch is OFF -> command ignored for ordinary member
        set_setting("mention_all_allow_all_members", "0")
        asyncio.run(process_incoming_message(payload))
        mock_send.assert_not_called()

        # Case B: Switch is ON -> command triggers for ordinary member
        set_setting("mention_all_allow_all_members", "1")
        asyncio.run(process_incoming_message(payload))
        self.assertEqual(mock_send.call_args[1]["chat_id"], "group_mention@g.us")
        self.assertEqual(mock_send.call_args[1]["text"], "📢 *@all*\n\nتنبيه للجميع\n\n@966500000204")


if __name__ == "__main__":
    unittest.main()
