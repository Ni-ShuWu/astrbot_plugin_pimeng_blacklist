"""Test QQ event routing and automatic-kick gating with no live bot or API."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from test_query_cache import load_plugin


class BlacklistHandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        plugin = load_plugin()
        self.service = Mock()
        self.service.is_group_blacklisted.return_value = False
        self.service.is_user_blacklisted.return_value = True
        self.service.get_user_data.return_value = {"level": 3, "reason": "test record"}
        self.handler = plugin.EventHandler(
            self.service, plugin.BlacklistCache(), False, False, True, Mock()
        )
        self.handler._check_kick_permission = AsyncMock(return_value=True)
        self.handler._kick_user = AsyncMock(return_value=True)
        self.handler._get_user_group_role = AsyncMock(return_value="member")
        self.context = object()
        self.event = SimpleNamespace(
            get_sender_id=lambda: "12345",
            get_group_id=lambda: "23456",
            is_wake_up=lambda: True,
            stop_event=Mock(),
        )

    async def test_private_as_returned_by_astrbot_skips_group_actions(self):
        self.event.get_group_id = lambda: ""
        result = await self.handler.handle_message(self.event, self.context)
        self.assertIn("You are blacklisted", result)
        self.service.is_group_blacklisted.assert_not_called()
        self.handler._kick_user.assert_not_awaited()

    async def test_auto_kick_off_still_allows_configured_message_interception(self):
        text = await self.handler.handle_message(self.event, self.context)
        self.assertIn("Blacklisted user intercepted", text)
        self.event.stop_event.assert_called_once()
        self.handler._check_kick_permission.assert_not_awaited()
        self.handler._kick_user.assert_not_awaited()

    async def test_auto_kick_on_and_permission_granted(self):
        self.handler.enable_auto_kick = True
        text = await self.handler.handle_message(self.event, self.context)
        self.assertIn("Kicked blacklisted user", text)
        self.handler._kick_user.assert_awaited_once_with("23456", "12345", self.event, self.context)

    async def test_auto_kick_on_and_permission_denied(self):
        self.handler.enable_auto_kick = True
        self.handler._check_kick_permission.return_value = False
        await self.handler.handle_message(self.event, self.context)
        self.handler._kick_user.assert_not_awaited()

    async def test_member_join_honors_disabled_auto_kick(self):
        self.assertFalse(await self.handler._handle_member_join(
            "23456", "12345", self.event, self.context
        ))
        self.handler._check_kick_permission.assert_not_awaited()
        self.handler._kick_user.assert_not_awaited()
