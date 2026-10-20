"""YourData/user_profile.toml: read, trimmed, and checked field by field."""
import pytest

import file_management
from file_management import load_user_profile

GOOD = '''
stanowisko = "Junior Python Developer"
technologie = ["Python", "SQL"]
wynagrodzenie = "8000 PLN"
lokalizacja = "Wrocław"
tryb_pracy = "Zdalnie"
preferencje = """
Mentoring,
small team.
"""
'''


@pytest.fixture
def profile(tmp_path, monkeypatch):
    path = tmp_path / "user_profile.toml"
    monkeypatch.setattr(file_management, "USER_PROFILE", path)
    return path


def test_the_example_profile_loads():
    data = load_user_profile()
    assert data["stanowisko"] == "Junior Python Developer" and data["technologie"][0] == "Python"


def test_text_is_trimmed_and_multiline_preferences_kept(profile):
    profile.write_text(GOOD, encoding="utf-8")
    data = load_user_profile()
    assert data["preferencje"] == "Mentoring,\nsmall team." and data["lokalizacja"] == "Wrocław"


@pytest.mark.parametrize("change, message", [
    (lambda t: t.replace('stanowisko = "Junior Python Developer"', ""), "stanowisko is missing"),
    (lambda t: t.replace('"Junior Python Developer"', "5"), 'stanowisko must be text in quotes, e.g. stanowisko = "..." (it is 5)'),
    (lambda t: t.replace('["Python", "SQL"]', '"Python, SQL"'), 'technologie must be a list, e.g. technologie = ["Python", "SQL"]'),
    (lambda t: t.replace('["Python", "SQL"]', '["Python", 3]'), "technologie must be a list"),
    (lambda t: t.replace('wynagrodzenie = "8000 PLN"', "wynagrodzenie = 8000"), "wynagrodzenie must be text in quotes"),
])
def test_a_wrong_field_is_named(profile, change, message):
    profile.write_text(change(GOOD), encoding="utf-8")
    with pytest.raises(SystemExit) as stop:
        load_user_profile()
    assert "needs fixing (see YourData.example/user_profile.toml)" in str(stop.value) and message in str(stop.value)


def test_broken_toml_and_a_missing_file_are_explained(profile):
    with pytest.raises(SystemExit, match="user_profile.toml not found"):
        load_user_profile()
    profile.write_text('stanowisko = "unclosed\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="user_profile.toml has an error"):
        load_user_profile()
