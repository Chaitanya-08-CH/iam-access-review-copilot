from app.security.rate_limit import RateLimiter


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def test_limit_applies_per_key_and_ends_with_the_window() -> None:
    clock = Clock()
    limiter = RateLimiter(2, 60, clock)
    assert [limiter.try_add("a") for _ in range(3)] == [True, True, False]
    assert limiter.try_add("b")
    clock.now = 59.9
    assert not limiter.try_add("a")
    clock.now = 60
    assert limiter.try_add("a")


def test_take_back_and_clear() -> None:
    limiter = RateLimiter(1, 60, Clock())
    limiter.try_add("a")
    limiter.take_back("a")
    assert limiter.try_add("a")
    limiter.clear("a")
    assert limiter.try_add("a")
    limiter.take_back("unknown")
