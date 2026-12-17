"""D62 (#429): "stay logged in" needs only Girder core's API keys, and the key the
module asks for is one Girder makes and SegQueue14's routes accept.

Against a real Girder on a scratch MongoDB (``needs_mongo``, through
``test_segqueue_server14``'s fixture; CI's server job, which refuses skips)::

    SEGQUEUE_TEST_MONGO=mongodb://localhost:27099 pytest tests/test_segqueue_server14_apikey.py

The module's own request is read from ``SegQueue14Lib.client``, so a change there
that Girder would refuse fails here, not on an annotator's laptop.
"""

import datetime
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_segqueue_server14 as base  # noqa: E402  (puts src/ and server/ on the path)

_EXTENSION14 = REPO / "slicer" / "SegQueue14"
if str(_EXTENSION14) not in sys.path:
    sys.path.insert(0, str(_EXTENSION14))

from SegQueue14Lib import client as client14  # noqa: E402

girder_db = base.girder_db
pytestmark = pytest.mark.needs_mongo


@pytest.fixture
def annotator(girder_db):
    from girder.models.user import User

    login = "d62-{}".format(datetime.datetime.now().strftime("%H%M%S%f"))
    user = User().createUser(login=login, password="not-a-real-password", firstName="D",
                             lastName="Sixtytwo", email=login + "@example.org")
    yield user
    User().remove(user)


def test_api_keys_are_on_in_a_default_girder(girder_db):
    """The janus check on #429 found them on; nothing in deploy/ turns them off."""
    from girder.models.setting import Setting
    from girder.settings import SettingKey

    assert Setting().get(SettingKey.API_KEYS) is True
    for path in (REPO / "deploy").rglob("*"):
        if path.is_file() and path.suffix in (".sh", ".yml", ".py", ".md", ""):
            assert "core.api_keys" not in path.read_text(errors="ignore"), path


def test_the_modules_key_is_made_and_its_tokens_pass_access_user(annotator):
    from girder.api.rest import ensureTokenScopes
    from girder.constants import TokenScope
    from girder.models.api_key import ApiKey

    key = ApiKey().createApiKey(annotator, "SegQueue14 on test", scope=client14.API_KEY_SCOPE,
                                days=client14.API_KEY_TOKEN_DAYS)
    user, token = ApiKey().createToken(key["key"])
    assert user["_id"] == annotator["_id"]
    assert token["scope"] == [TokenScope.USER_AUTH]
    ensureTokenScopes(token, TokenScope.USER_AUTH)  # what @access.user asks
    lifetime = token["expires"] - token["created"]
    assert datetime.timedelta(hours=23) < lifetime <= datetime.timedelta(days=1)
    ApiKey().remove(key)


def test_girder_refuses_user_auth_as_a_key_scope(annotator):
    """Why the module sends no scope: the obvious ``["core.user_auth"]`` is refused."""
    from girder.constants import TokenScope
    from girder.exceptions import ValidationException
    from girder.models.api_key import ApiKey

    with pytest.raises(ValidationException, match="Invalid scopes"):
        ApiKey().createApiKey(annotator, "x", scope=[TokenScope.USER_AUTH], days=1)


def test_a_narrower_scope_would_be_refused_by_every_segqueue14_route(annotator):
    from girder.api.rest import ensureTokenScopes
    from girder.constants import TokenScope
    from girder.exceptions import AccessException
    from girder.models.api_key import ApiKey

    key = ApiKey().createApiKey(annotator, "narrow", scope=[TokenScope.DATA_READ], days=1)
    _, token = ApiKey().createToken(key["key"])
    with pytest.raises(AccessException):
        ensureTokenScopes(token, TokenScope.USER_AUTH)
    ApiKey().remove(key)


def test_a_deleted_key_makes_no_more_tokens(annotator):
    from girder.exceptions import ValidationException
    from girder.models.api_key import ApiKey

    key = ApiKey().createApiKey(annotator, "gone", scope=client14.API_KEY_SCOPE, days=1)
    ApiKey().remove(key)
    with pytest.raises(ValidationException, match="Invalid API key"):
        ApiKey().createToken(key["key"])
