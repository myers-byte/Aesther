import pytest

from aether.access import Access, AccessError, NotSignedIn, Refused

GOOD = "correct horse battery"


@pytest.fixture
def access(tmp_path):
    clock = [1000.0]
    made = Access(tmp_path / "access.sqlite3", clock=lambda: clock[0])
    made.now = clock
    return made


def test_the_first_account_needs_the_code_from_the_folder(access):
    assert not access.ready
    code = access.setup_code()
    assert access.code_file.stat().st_mode & 0o077 == 0
    with pytest.raises(Refused):
        access.set_up("guess", "omar", GOOD)
    token = access.set_up(code, "omar", GOOD)
    assert access.person(token).can("admin") and access.setup_code() is None
    with pytest.raises(Refused):
        access.set_up(code, "eve", GOOD)


def test_signing_in_is_slowed_after_wrong_tries(access):
    access.add("omar", "admin", GOOD)
    for _ in range(5):
        with pytest.raises(NotSignedIn):
            access.sign_in("omar", "wrong password", address="1.2.3.4")
    with pytest.raises(Refused, match="wait"):
        access.sign_in("omar", GOOD, address="1.2.3.4")
    access.sign_in("omar", GOOD, address="5.6.7.8")
    access.now[0] += 60
    assert access.sign_in("omar", GOOD, address="1.2.3.4")
    with pytest.raises(NotSignedIn):
        access.sign_in("nobody", GOOD)


def test_sessions_end(access):
    access.add("omar", "admin", GOOD)
    token = access.sign_in("omar", GOOD)
    access.now[0] += 11 * 3600
    assert access.person(token)
    access.now[0] += 13 * 3600
    assert access.person(token) is None
    token = access.sign_in("omar", GOOD)
    access.change("omar", password="another long password")
    assert access.person(token) is None and access.person("") is None


def test_roles_and_the_last_admin(access):
    access.add("omar", "admin", GOOD)
    access.add("ana", "viewer", GOOD)
    ana = access.person(access.sign_in("ana", GOOD))
    assert ana.may("vm", "web", "watch") and not ana.may("vm", "web", "use")
    for change in ({"role": "viewer"}, {"disabled": True}):
        with pytest.raises(AccessError, match="last admin"):
            access.change("omar", **change)
    with pytest.raises(AccessError, match="last admin"):
        access.remove("omar", "REMOVE:omar")
    with pytest.raises(Refused):
        access.add_key(ana, "ci", "admin")
    key = access.add_key(ana, "ci", "viewer")["key"]
    assert access.key_person(key).role == "viewer"
    access.change("ana", disabled=True)
    assert access.key_person(key) is None


def test_a_guest_link_opens_only_what_it_names(access):
    link = access.add_link("demo", [{"kind": "vm", "id": "web", "rights": ["use"]}], hours=1, people=1)
    session = access.join(link["token"], "Sam")
    sam = access.person(session)
    assert sam.may("vm", "web", "use") and sam.may("vm", "web", "watch")
    assert not sam.may("vm", "web", "power") and not sam.may("vm", "db", "use") and not sam.may("lab", "web", "use")
    assert not sam.can("viewer")
    with pytest.raises(Refused):
        access.join(link["token"], "Max")
    with pytest.raises(NotSignedIn):
        access.join("made-up", "Max")
    access.now[0] += 3601
    assert access.person(session) is None
    link = access.add_link("demo", [{"kind": "ai", "rights": ["use"]}])
    session = access.join(link["token"], "Sam")
    access.revoke(link["id"])
    assert access.person(session) is None


def test_nothing_secret_is_stored_readable(access):
    access.add("omar", "admin", GOOD)
    token = access.sign_in("omar", GOOD)
    link = access.add_link("demo", [{"kind": "ai", "rights": ["use"]}])
    stored = access.path.read_bytes()
    for secret in (GOOD, token, link["token"]):
        assert secret.encode() not in stored
