"""Tests for the app path prefix helpers ."""

import pytest

from appkit_auth import public_path as public_path_module
from appkit_auth.public_path import (
    app_slug,
    default_session_cookie_name,
    public_path,
    public_prefix,
    public_url,
    safe_redirect_path,
    strip_public_prefix,
    use_public_prefix,
)
from appkit_auth.testing import set_public_path_prefix


@pytest.fixture
def knai(monkeypatch: pytest.MonkeyPatch) -> None:
    set_public_path_prefix(monkeypatch, "/knai")


class TestPublicPrefix:
    @pytest.mark.parametrize(
        ("frontend_path", "expected"),
        [("", ""), ("/", ""), ("/knai", "/knai"), ("knai/", "/knai")],
    )
    def test_normalized(
        self, monkeypatch: pytest.MonkeyPatch, frontend_path: str, expected: str
    ) -> None:
        set_public_path_prefix(monkeypatch, frontend_path)
        assert public_prefix() == expected

    def test_no_prefix_until_a_source_is_named(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            public_path_module, "_source", public_path_module._site_root
        )
        assert public_prefix() == ""

    def test_source_is_read_on_every_use(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Restores the source after the test.
        monkeypatch.setattr(
            public_path_module, "_source", public_path_module._site_root
        )
        prefixes = iter(["/a", "/b"])
        use_public_prefix(lambda: next(prefixes))
        assert [public_prefix(), public_prefix()] == ["/a", "/b"]


class TestDerivedNames:
    @pytest.mark.parametrize(
        ("frontend_path", "slug", "cookie"),
        [
            ("", "", "reflex_session"),
            ("/knai", "knai", "knai_session"),
            ("/apps/my-app", "apps_my_app", "apps_my_app_session"),
        ],
    )
    def test_slug_and_cookie(
        self,
        monkeypatch: pytest.MonkeyPatch,
        frontend_path: str,
        slug: str,
        cookie: str,
    ) -> None:
        set_public_path_prefix(monkeypatch, frontend_path)
        assert app_slug() == slug
        assert default_session_cookie_name() == cookie


@pytest.mark.usefixtures("knai")
class TestPublicPath:
    def test_absolute_path_gets_prefix(self) -> None:
        assert public_path("/icons/a.svg") == "/knai/icons/a.svg"

    @pytest.mark.parametrize(
        "path",
        ["/knai/icons/a.svg", "/knai", "https://x/a.svg", "a.svg", "//cdn/a.svg", ""],
    )
    def test_unchanged(self, path: str) -> None:
        assert public_path(path) == path

    def test_similar_prefix_still_prefixed(self) -> None:
        assert public_path("/knaix/a.svg") == "/knai/knaix/a.svg"


def test_public_path_at_site_root() -> None:
    assert public_path("/icons/a.svg") == "/icons/a.svg"


class TestStripPublicPrefix:
    @pytest.mark.usefixtures("knai")
    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            ("/knai/login", "/login"),
            ("/knai", "/"),
            ("/knai/", "/"),
            ("/login", "/login"),
            ("/knaix/login", "/knaix/login"),
            ("", ""),
        ],
    )
    def test_with_prefix(self, path: str, expected: str) -> None:
        assert strip_public_prefix(path) == expected

    def test_at_site_root(self) -> None:
        assert strip_public_prefix("/knai/login") == "/knai/login"


class TestPublicUrl:
    @pytest.mark.usefixtures("knai")
    @pytest.mark.parametrize(
        ("base", "path", "expected"),
        [
            ("https://x", "/oauth/cb", "https://x/knai/oauth/cb"),
            ("https://x/", "/oauth/cb", "https://x/knai/oauth/cb"),
            ("https://x", "", "https://x/knai"),
            # base URL already carries the prefix: not added twice
            ("https://x/knai", "/oauth/cb", "https://x/knai/oauth/cb"),
            ("https://x/knai/", "", "https://x/knai"),
            ("http://localhost:8080", "/a", "http://localhost:8080/knai/a"),
        ],
    )
    def test_with_prefix(self, base: str, path: str, expected: str) -> None:
        assert public_url(base, path) == expected

    def test_at_site_root(self) -> None:
        assert public_url("https://x/", "/a") == "https://x/a"
        assert public_url("https://x") == "https://x"


class TestSafeRedirectPath:
    """Post-login targets come from the browser, so they are not trusted."""

    @pytest.mark.parametrize("path", ["/profile", "/users/7", "/a/b?c=d", "/"])
    def test_local_paths_pass_through(self, path: str) -> None:
        assert safe_redirect_path(path) == path

    @pytest.mark.parametrize(
        "path",
        [
            # Verified: Reflex resolves asPath "https://evil.com/x" and
            # "//evil.com/pwn" to a path of "//evil.com/pwn" -- a
            # protocol-relative URL that navigates off-site.
            "//evil.com/pwn",
            "///evil.com",
            "/\\evil.com",
            "https://evil.com",
            "evil.com",
            "",
        ],
    )
    def test_off_site_targets_are_rejected(self, path: str) -> None:
        assert safe_redirect_path(path) == ""

    @pytest.mark.parametrize(
        "path",
        [
            "/docs/a%20b",
            "/search?q=%3Creflex.Var%3Ex%3C%2Freflex.Var%3E",
            "/a/b?c=d&e=f#section",
            "/knai/profile?tab=1",
            "/users/%C3%A4~_-.x",
        ],
    )
    def test_encoded_and_query_paths_pass_through(self, path: str) -> None:
        assert safe_redirect_path(path) == path

    @pytest.mark.parametrize(
        "path",
        [
            "/<reflex.Var>x</reflex.Var>",
            "/<reflex.Var>-</reflex.Var>",
            "/a?b=<reflex.Var>0</reflex.Var>",
            "/a<b",
            "/a>b",
        ],
    )
    def test_reflex_var_markup_is_rejected(self, path: str) -> None:
        assert safe_redirect_path(path) == ""

    @pytest.mark.parametrize(
        "path",
        [
            # Browsers strip tab, CR and LF, so these become "//evil.com".
            "/\t/evil.com",
            "/\n/evil.com",
            "/\r/evil.com",
            "/ /evil.com",
            "/a\x00b",
            "/a\x7fb",
        ],
    )
    def test_whitespace_and_control_characters_are_rejected(self, path: str) -> None:
        assert safe_redirect_path(path) == ""
