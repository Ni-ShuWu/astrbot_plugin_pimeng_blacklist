"""Regression coverage for /bl_check without a running AstrBot or network."""

import importlib
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch


def load_plugin():
    package = ModuleType("_pimeng_blacklist_query_test")
    package.__path__ = [str(Path(__file__).resolve().parents[1])]
    astrbot = ModuleType("astrbot")
    astrbot.__path__ = []
    api = ModuleType("astrbot.api")
    api.__path__ = []
    api.logger = Mock()
    api.AstrBotConfig = dict
    event = ModuleType("astrbot.api.event")
    event.AstrMessageEvent = object

    def passthrough(*args, **kwargs):
        return lambda func: func

    event.filter = SimpleNamespace(
        command=passthrough,
        event_message_type=passthrough,
        EventMessageType=SimpleNamespace(ALL=0, GROUP_MESSAGE=1),
    )
    star = ModuleType("astrbot.api.star")
    star.Context = object
    star.Star = object
    modules = {
        module.__name__: module for module in (package, astrbot, api, event, star)
    }
    for filename, symbol in (
        ("api", "PimengAPI"),
        ("handler", "EventHandler"),
        ("notice", "NoticeHandler"),
    ):
        module = ModuleType(f"{package.__name__}.{filename}")
        setattr(module, symbol, object)
        modules[module.__name__] = module
    with patch.dict(sys.modules, modules):
        return importlib.import_module(f"{package.__name__}.main")


class BlacklistQueryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        module = load_plugin()
        self.api = SimpleNamespace(check_blacklist=AsyncMock())
        self.plugin = module.PimengBlacklistPlugin.__new__(module.PimengBlacklistPlugin)
        self.plugin.api = self.api
        self.plugin.service = module.BlacklistService(
            self.api, module.BlacklistCache(), 300, Mock()
        )
        self.plugin._background_tasks = set()
        self.plugin._safe_sync_blacklist = AsyncMock()
        self.event = SimpleNamespace(plain_result=lambda text: text)

    async def command(self, user_type):
        responses = [
            result async for result in self.plugin.cmd_check(self.event, "12345", user_type)
        ]
        self.assertEqual(len(responses), 1)
        return responses[0]

    async def test_repeated_user_failure_remains_failure_and_is_not_cached(self):
        self.api.check_blacklist.return_value = {"success": False, "message": "timeout"}
        self.assertIn("Query failed: timeout", await self.command("user"))
        second = await self.command("user")
        self.assertIn("Query failed: timeout", second)
        self.assertNotIn("not blacklisted", second)
        self.assertEqual(self.api.check_blacklist.await_count, 2)
        self.assertIsNone(self.plugin.service.get_cached_query("12345", "user"))

    async def test_group_failure_then_recovery_caches_successful_negative(self):
        self.api.check_blacklist.side_effect = [
            {"success": False, "message": "HTTP 503"},
            {"success": True, "in_blacklist": False},
        ]
        self.assertIn("Query failed: HTTP 503", await self.command("group"))
        self.assertIn("is not blacklisted", await self.command("group"))
        self.assertIn("is not blacklisted (cached)", await self.command("group"))
        self.assertEqual(self.api.check_blacklist.await_count, 2)
        self.api.check_blacklist.assert_awaited_with("12345", "group")

    async def test_old_failure_cache_is_ignored_and_positive_can_be_cached(self):
        self.plugin.service.set_cached_query("12345", "user", {"success": False})
        self.api.check_blacklist.return_value = {
            "success": True, "in_blacklist": True, "data": {"level": 2},
        }
        self.assertIn("is blacklisted (real-time)", await self.command("user"))
        self.assertIn("is blacklisted (cached)", await self.command("user"))
        self.api.check_blacklist.assert_awaited_once_with("12345", "user")
