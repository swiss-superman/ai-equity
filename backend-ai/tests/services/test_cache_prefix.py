"""Per-company cache invalidation.

``flush_namespace`` deletes every company's entries, which is too blunt after
correcting one company's demo rows. ``delete_prefix`` scopes the delete to one
company so a running server stops serving the pre-fix payload immediately
instead of for the rest of the six-hour TTL.
"""

import fnmatch

import pytest

from src.services import cache_service as cs


class _FakeRedis:
    def __init__(self, keys=()):
        self.keys = set(keys)
        self.scan_patterns = []

    def ping(self):
        return True

    def scan_iter(self, match, count=500):
        self.scan_patterns.append(match)
        for key in sorted(self.keys):
            if fnmatch.fnmatch(key, match):
                yield key

    def delete(self, *keys):
        removed = 0
        for key in keys:
            if key in self.keys:
                self.keys.discard(key)
                removed += 1
        return removed


@pytest.fixture
def cache(monkeypatch):
    def _make(keys=()):
        fake = _FakeRedis(keys)
        monkeypatch.setattr(cs, "get_redis", lambda: fake)
        return cs.CacheService(), fake

    return _make


def test_delete_prefix_removes_only_that_company(cache):
    service, fake = cache(
        [
            "eq:ratios:aaa:latest",
            "eq:ratios:aaa:2025-03-31",
            "eq:ratios:bbb:latest",
        ]
    )

    removed = service.delete_prefix("ratios", "aaa:")

    assert removed == 2
    assert fake.keys == {"eq:ratios:bbb:latest"}


def test_delete_prefix_does_not_cross_namespaces(cache):
    service, fake = cache(
        ["eq:ratios:aaa:latest", "eq:financials:aaa:4"]
    )

    assert service.delete_prefix("ratios", "aaa:") == 1
    assert fake.keys == {"eq:financials:aaa:4"}


def test_delete_prefix_with_no_matches_is_a_noop(cache):
    service, fake = cache(["eq:ratios:bbb:latest"])

    assert service.delete_prefix("ratios", "aaa:") == 0
    assert fake.keys == {"eq:ratios:bbb:latest"}


def test_empty_prefix_clears_the_whole_namespace(cache):
    service, fake = cache(["eq:ratios:aaa:latest", "eq:ratios:bbb:latest"])

    assert service.delete_prefix("ratios") == 2
    assert fake.keys == set()


def test_delete_prefix_is_safe_without_redis(monkeypatch):
    monkeypatch.setattr(cs, "get_redis", lambda: None)
    service = cs.CacheService()

    assert service.delete_prefix("ratios", "aaa:") == 0


def test_delete_prefix_swallows_backend_errors(cache):
    service, fake = cache(["eq:ratios:aaa:latest"])

    def boom(*_keys):
        raise RuntimeError("redis went away")

    fake.delete = boom

    assert service.delete_prefix("ratios", "aaa:") == 0
