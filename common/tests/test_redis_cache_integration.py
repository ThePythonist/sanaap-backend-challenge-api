import os
from unittest import skipUnless
from uuid import uuid4

from django.core.cache import caches
from django.core.cache.backends.redis import RedisCache
from django.test import SimpleTestCase, tag


@tag("redis_integration")
@skipUnless(os.environ.get("RUN_REDIS_INTEGRATION_TESTS") == "1", "Real Redis tests are opt-in.")
class RedisCacheIntegrationTests(SimpleTestCase):
    def test_configured_cache_round_trip(self):
        cache = caches["default"]
        self.assertIsInstance(cache, RedisCache)
        key = f"integration:{uuid4().hex}"
        try:
            cache.set(key, {"document_id": 42}, timeout=10)
            self.assertEqual(cache.get(key), {"document_id": 42})
        finally:
            cache.delete(key)
        self.assertIsNone(cache.get(key))
