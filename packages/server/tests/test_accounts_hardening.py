"""Sign-in hardening: admin sessions are short and separate from play sessions, the login
throttle counts per client address, and a token's last use is written at most once a minute."""

import pytest
from account_helpers import PASSWORD, Accounts
from builders import FakeClock
from taleweaver_server.application.accounts import LoginThrottle
from taleweaver_server.domain.errors import TooManyAttemptsError, UnauthorizedError


async def test_an_admin_token_works_only_in_the_admin_and_a_play_token_only_in_play() -> None:
    a = Accounts()
    mira = await a.add_user()
    _, admin_token = await a.login.execute("mira", PASSWORD, scope="admin")
    _, play_token = await a.login.execute("mira", PASSWORD)
    assert await a.authenticate.execute(admin_token, scope="admin") == mira
    assert await a.authenticate.execute(play_token) == mira
    with pytest.raises(UnauthorizedError):
        await a.authenticate.execute(admin_token)
    with pytest.raises(UnauthorizedError):
        await a.authenticate.execute(play_token, scope="admin")


async def test_an_admin_session_ends_after_twelve_idle_hours() -> None:
    a = Accounts()
    await a.add_user()
    _, token = await a.login.execute("mira", PASSWORD, scope="admin")
    a.clock.advance(hours=11)
    await a.authenticate.execute(token, scope="admin")
    a.clock.advance(hours=13)
    with pytest.raises(UnauthorizedError):
        await a.authenticate.execute(token, scope="admin")


async def test_an_admin_session_ends_after_seven_days_however_busy() -> None:
    a = Accounts()
    await a.add_user()
    _, token = await a.login.execute("mira", PASSWORD, scope="admin")
    for _ in range(15):  # used every 11 hours: 165 hours in all, still under a week
        a.clock.advance(hours=11)
        await a.authenticate.execute(token, scope="admin")
    a.clock.advance(hours=11)  # 176 hours: past the week, though used 11 hours ago
    with pytest.raises(UnauthorizedError):
        await a.authenticate.execute(token, scope="admin")


async def test_failures_from_one_address_never_lock_out_another() -> None:
    a = Accounts()
    await a.add_user()
    for _ in range(5):
        with pytest.raises(UnauthorizedError):
            await a.login.execute("mira", "wrong password", client="10.0.0.9")
    with pytest.raises(TooManyAttemptsError):
        await a.login.execute("mira", PASSWORD, client="10.0.0.9")
    assert (await a.login.execute("mira", PASSWORD, client="10.0.0.1"))[0].username == "mira"


async def test_one_address_gets_twenty_failures_across_all_names() -> None:
    a = Accounts()
    await a.add_user()
    for i in range(20):
        with pytest.raises(UnauthorizedError):
            await a.login.execute(f"user{i:02}", "wrong password", client="10.0.0.9")
    with pytest.raises(TooManyAttemptsError):
        await a.login.execute("mira", PASSWORD, client="10.0.0.9")
    assert (await a.login.execute("mira", PASSWORD, client="10.0.0.1"))[0].username == "mira"
    a.clock.advance(minutes=16)
    assert (await a.login.execute("mira", PASSWORD, client="10.0.0.9"))[0].username == "mira"


def test_only_failures_count_against_an_address() -> None:
    throttle = LoginThrottle(FakeClock())
    for i in range(19):
        throttle.attempt(f"user{i}", "10.0.0.9")
    for _ in range(10):  # players behind one router signing in fine
        throttle.attempt("mira", "10.0.0.9")
        throttle.succeeded("mira", "10.0.0.9")
    throttle.attempt("hal", "10.0.0.9")  # the 20th failure
    with pytest.raises(TooManyAttemptsError):
        throttle.attempt("zed", "10.0.0.9")


async def test_a_token_is_touched_at_most_once_a_minute() -> None:
    a = Accounts()
    await a.add_user()
    _, token = await a.login.execute("mira", PASSWORD)
    (stored,) = a.store.data.tokens.values()
    a.clock.advance(seconds=30)
    await a.authenticate.execute(token)
    assert a.store.data.tokens[stored.id].last_used_at == stored.last_used_at
    a.clock.advance(seconds=40)
    await a.authenticate.execute(token)
    assert a.store.data.tokens[stored.id].last_used_at == a.clock()
