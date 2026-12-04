import os
from unittest import skipUnless
from uuid import uuid4

from django.core.cache import caches
from django.core.cache.backends.redis import RedisCache
from django.test import SimpleTestCase, override_settings, tag


@tag("redis_integration")
@skipUnless(os.environ.get("RUN_REDIS_INTEGRATION_TESTS") == "1", "Real Redis tests are opt-in.")
@override_settings(CACHES={
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": os.environ.get("CACHE_URL", "redis://redis:6379/1"),
        "KEY_PREFIX": f"sanaap_integration_{uuid4().hex}",
    },
})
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
