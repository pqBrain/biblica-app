"""Regression tests of the Biblica AI panel: conversations that mixed up or got lost, Stop that did
not stop, errors not shown. They need no library: the fake chat CLI answers (fake_claude.py).

    uv run --with 'pytest>=8' --with playwright==1.57.0 pytest tools/webapp/e2e/test_fix_chat_ui.py
"""
from __future__ import annotations

import json

import pytest
from playwright.sync_api import expect

LIST, CUR = "biblica.chat.list.v1", "biblica.chat.v1"


@pytest.fixture
def chat(server, open_page):
    if not server["fake_chat"]:
        pytest.skip("the chat tests need the fake CLI")

    def make():
        p = open_page()
        page = p.go("#/ask")
        expect(page.locator("#chat-input")).to_be_visible()
        return p, page
    return make


def ask(page, text):
    page.fill("#chat-input", text)
    page.press("#chat-input", "Enter")


def done(page, n=1):
    """n answers, all finished"""
    expect(page.locator(".msg.asst .msg-tools")).to_have_count(n, timeout=30000)
    expect(page.locator("#chat-stop")).to_be_hidden(timeout=30000)


def store(page, key):
    return json.loads(page.evaluate("k => localStorage.getItem(k)", key))


def test_a_question_sent_from_the_history_is_shown_and_keeps_its_conversation(chat):
    """Asked while the history list was open, the answer came unseen behind the list; a click on
    another conversation then put this one's id on the other's messages, and lost the question."""
    _, page = chat()
    ask(page, "first question")
    done(page)
    page.click("#chat-new")
    page.click("#chat-hist")
    expect(page.locator(".hist-open")).to_have_count(1)
    ask(page, "slow second question")
    expect(page.locator(".msg.user .bubble")).to_have_text("slow second question")   # not the list
    done(page)
    convs = store(page, LIST)
    assert sorted(c["title"] for c in convs) == ["first question", "slow second question"]
    for c in convs:
        assert [m["text"] for m in c["messages"] if m["role"] == "user"] == [c["title"]]


def test_the_waiting_question_stays_in_its_conversation(chat):
    """Between an answer and the question waiting behind it there was a third of a second in which
    another conversation could be opened: the question was then asked there."""
    _, page = chat()
    ask(page, "old question")
    done(page)
    page.click("#chat-new")
    page.evaluate("""() => { window.idle = 0; new MutationObserver(() => {
        if (document.getElementById('chat-stop').hidden && document.querySelector('.msg-q')) window.idle++;
      }).observe(document.getElementById('chat-root'), { subtree: true, childList: true, attributes: true }); }""")
    ask(page, "slow question")
    ask(page, "waiting question")
    expect(page.locator(".msg-q")).to_have_count(1)
    done(page, 2)
    assert page.evaluate("window.idle") == 0            # never free while a question waits
    assert [m["text"] for m in store(page, CUR)["messages"] if m["role"] == "user"] == ["slow question", "waiting question"]


def test_stop_works_while_the_connection_is_lost(chat):
    """Stop pressed while the page was reconnecting did nothing: it went on trying for minutes."""
    p, page = chat()
    page.route("**/api/chat**", lambda r: r.abort())
    ask(page, "question without a network")
    expect(page.locator(".msg-status .st")).to_contain_text("reconnecting", timeout=10000)
    page.click("#chat-stop")
    expect(page.locator("#chat-send")).to_be_visible(timeout=6000)
    expect(page.locator(".msg-err")).to_have_text("Stopped.")
    p.errors.clear()


def test_stop_does_not_wait_for_a_server_that_never_answers(chat):
    p, page = chat()
    page.route("**/api/chat/stop", lambda r: None)      # neither an answer nor an error
    ask(page, "slow question")
    expect(page.locator(".msg.asst .md")).to_contain_text("Il", timeout=15000)
    page.click("#chat-stop")
    expect(page.locator(".msg-err")).to_have_text("Stopped.", timeout=4500)
    page.unroute("**/api/chat/stop")
    p.errors.clear()


def test_stop_keeps_the_text_being_typed(chat):
    """Stop gives the waiting questions back to the box, and threw away what was typed there."""
    _, page = chat()
    ask(page, "slow question")
    ask(page, "waiting question")
    page.fill("#chat-input", "half a thought")
    page.click("#chat-stop")
    expect(page.locator("#chat-send")).to_be_visible()
    v = page.input_value("#chat-input")
    assert "waiting question" in v and "half a thought" in v


def test_two_tabs_send_a_waiting_question_once(chat):
    """A second tab opened during an answer takes over the waiting question as well: both tabs
    sent it, and it was answered (and paid) twice."""
    p, page = chat()
    ask(page, "slow question")
    ask(page, "waiting question")
    expect(page.locator(".msg-q")).to_have_count(1)
    tab = p.ctx.new_page()
    tab.goto(p.base + "/#/ask")
    done(page, 2)
    done(tab, 2)
    conv = store(page, CUR)["conv"]
    turns = page.evaluate("c => fetch('/api/chat/turns?conversation=' + c).then(r => r.json())", conv)["turns"]
    assert len(turns) == 2, turns


def test_a_conversation_still_being_answered_in_another_tab_is_picked_up(chat):
    """Opened from the history while another tab waits for its answer, a conversation showed an
    empty bubble for ever."""
    p, page = chat()
    tab = p.ctx.new_page()
    tab.goto(p.base + "/#/ask")
    expect(tab.locator("#chat-input")).to_be_visible()
    ask(page, "slow question")
    expect(page.locator(".msg.asst .md")).to_contain_text("Il", timeout=15000)
    tab.click("#chat-hist")
    tab.click(".hist-open")
    expect(tab.locator(".msg.asst .md")).to_contain_text("fine.", timeout=20000)
    done(tab)


def test_an_expired_sign_in_says_so(chat):
    """After the Cloudflare Access session ends, the question is redirected to its sign-in page:
    the panel said "Connection lost: reconnecting" for minutes, then "Failed to fetch"."""
    p, page = chat()
    page.route("**/api/chat**", lambda r: r.fulfill(status=302, headers={"Location": "https://login.example/cdn-cgi/access/login"}))
    ask(page, "question after a week")
    expect(page.locator(".msg-err")).to_contain_text("sign-in has expired", timeout=8000)
    expect(page.locator("#chat-send")).to_be_visible()
    p.errors.clear()


def test_the_history_search_is_not_wiped_by_reading(chat):
    """With no open conversation, each page turned in the Reader redrew the history list: the
    scroll position and the focus of its search box were lost."""
    _, page = chat()
    ask(page, "first question")
    done(page)
    page.click("#chat-new")
    page.click("#chat-hist")
    page.focus("#hist-q")
    page.keyboard.type("fir")
    page.evaluate("document.dispatchEvent(new Event('biblica:journey'))")
    page.keyboard.type("st")
    expect(page.locator("#hist-q")).to_have_value("first")
