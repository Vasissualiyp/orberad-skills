import json
import os
from pathlib import Path

import pytest
from orberad.testing import browser
from playwright.sync_api import expect

SIZES = {"desktop": {"viewport": {"width": 1280, "height": 800}}, "phone": browser.PHONE}
pytestmark = pytest.mark.e2e


def _row(page, name):
    return page.locator(f'.sk-row[data-skill="{name}"]')


def _field(page, fid):
    return page.locator(f'.sk-field[data-field="{fid}"]')


def _button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def _toast(page, text):
    expect(page.locator(".toasts")).to_contain_text(text)


def test_list_open_change_override_reset_and_stale(app):
    with app.page() as (page, watch):
        app.open(page)
        expect(page.locator(".sk-row")).to_have_count(4)
        expect(page.locator(".sk-head-line")).to_contain_text("4 skills")
        expect(_row(page, "relay-build").locator(".sk-chip")).to_have_text(["settings"])
        expect(_row(page, "broken-schema").locator(".sk-chip")).to_have_text(["bad schema"])

        _row(page, "relay-build").click()
        expect(page.locator(".sk-field")).to_have_count(8)
        assert "skill=relay-build" in page.url
        app.open(page, "?skill=relay-build")
        expect(_button(page, "Save")).to_be_disabled()
        _field(page, "parallel").locator("input").fill("2")
        expect(_field(page, "parallel").locator(".sk-source")).to_have_text("general")
        _button(page, "Save").click()
        _toast(page, "Saved")
        expect(_row(page, "relay-build").locator(".sk-chip")).to_have_text(["settings", "changed"])
        assert json.loads(app.orberad("skills", "get", "relay-build"))["parallel"] == 2

        page.locator(".sk-group select").select_option("g-demo-project")
        expect(page.locator(".sk-group select")).to_have_value("g-demo-project")
        expect(_field(page, "parallel").locator(".sk-source")).to_have_text("general")
        review = _field(page, "review")
        review.locator("select").select_option("opencode")
        review.locator("input").fill("demo/small")
        expect(review.locator(".sk-source")).to_have_text("group")
        _button(page, "Save").click()
        expect(_row(page, "relay-build").locator(".sk-chip")).to_have_text(
            ["settings", "changed", "1 project"]
        )
        page.reload()
        expect(_field(page, "review").locator("input")).to_have_value("demo/small")
        page.locator(".sk-group select").select_option("")
        expect(_field(page, "review").locator("input")).to_have_value("sonnet")
        page.locator(".sk-group select").select_option("g-demo-project")
        _button(page, "Use general settings").click()
        page.get_by_role("dialog").get_by_role("button", name="Reset", exact=True).click()
        expect(_field(page, "review").locator("input")).to_have_value("sonnet")
        expect(_field(page, "review").locator(".sk-source")).to_have_text("default")

        page.locator(".sk-group select").select_option("")
        expect(_field(page, "push").locator("input")).not_to_be_checked()
        app.orberad("skills", "set", "relay-build", "push=true")
        _field(page, "parallel").locator("input").fill("4")
        watch.allow("409")
        _button(page, "Save").click()
        _toast(page, "Changed elsewhere: reloaded")
        expect(_field(page, "push").locator("input")).to_be_checked()
        expect(_field(page, "parallel").locator("input")).to_have_value("2")
        browser.assert_clean(watch)


def test_local_errors_discard_and_keyboard(app):
    with app.page() as (page, watch):
        app.open(page, "?skill=relay-build")
        sent = []
        page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
        _field(page, "parallel").locator("input").fill("9")
        expect(_field(page, "parallel").locator(".field-error")).to_have_text(
            "must be between 1 and 6"
        )
        expect(_button(page, "Save")).to_be_disabled()
        _row(page, "plain-notes").click()
        page.get_by_role("dialog").get_by_role("button", name="Cancel").click()
        expect(_field(page, "parallel").locator("input")).to_have_value("9")
        _button(page, "Revert").click()
        expect(_field(page, "parallel").locator("input")).to_have_value("3")
        assert sent == []

        _field(page, "branch_prefix").locator("input").fill("demo/")
        _field(page, "branch_prefix").locator("input").press("Control+Enter")
        _toast(page, "Saved")
        _field(page, "branch_prefix").locator("input").press("Escape")
        expect(page.locator(".sk-open")).to_have_count(0)
        page.keyboard.press("Enter")
        expect(page.locator(".sk-field")).to_have_count(8)
        _row(page, "plain-notes").click()
        expect(page.locator(".sk-open")).to_contain_text("declares no settings")
        app.open(page, "?skill=nothing")
        expect(page.locator(".sk-open")).to_have_count(0)
        page.wait_for_url("**/app/x/skills")
        browser.assert_clean(watch)


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("size", ["desktop", "phone"])
def test_pictures(app, tmp_path, size, theme):
    shots = Path(os.environ.get("ORBERAD_SHOTS") or tmp_path)
    with app.page(SIZES[size], theme) as (page, watch):
        app.orberad("skills", "set", "relay-build", "parallel=2")
        app.open(page, "?skill=relay-build")
        expect(page.locator(".sk-field")).to_have_count(8)
        shots.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=shots / f"skills-{size}-{theme}.png")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        if size == "phone":
            page.locator(".sk-actions").scroll_into_view_if_needed()
            expect(_button(page, "Save")).to_be_in_viewport()
        browser.assert_clean(watch)


def test_filter_from_nine_skills_on(app):
    for number in range(5):
        skill = Path(os.environ["HOME"]) / ".claude" / "skills" / f"extra-{number}"
        skill.mkdir()
        (skill / "SKILL.md").write_text(f"---\nname: extra-{number}\n---\n")
    with app.page() as (page, watch):
        app.open(page)
        expect(page.locator(".sk-row")).to_have_count(9)
        page.keyboard.press("/")
        expect(page.locator(".sk-search")).to_be_focused()
        page.keyboard.type("short notes")
        expect(page.locator(".sk-row .sk-name")).to_have_text(["plain-notes"])
        page.locator(".sk-search").fill("no such skill")
        expect(page.locator(".sk-list")).to_contain_text("No skills match.")
        browser.assert_clean(watch)


def test_markup_in_a_description_stays_text(app):
    markup = "<img src=x onerror=window.__hit=1><b>bold</b>"
    skill = Path(os.environ["HOME"]) / ".claude" / "skills" / "markup"
    skill.mkdir()
    (skill / "SKILL.md").write_text(f"---\ndescription: {markup}\n---\n")
    with app.page() as (page, watch):
        app.open(page)
        expect(_row(page, "markup").locator(".sk-desc")).to_have_text(markup)
        _row(page, "markup").click()
        expect(page.locator(".sk-open")).to_contain_text("declares no settings")
        assert page.locator(".sk img, .sk b").count() == 0
        assert page.evaluate("window.__hit") is None
        browser.assert_clean(watch)
