from conftest import make_watcher

from ticketbot.config import DEFAULT_PRICE_REGEX
from ticketbot.watchers import decide, evaluate, page_text

PAGE = """
<html><head><style>.x{}</style><script>var s = "Book now £1";</script></head>
<body>
  <div class="perf">Tue 8 Dec — <span class="price">£25</span> <span class="price">£45.50</span></div>
  <div class="perf">Wed 9 Dec — SOLD OUT</div>
  <p>Seats from £79</p>
</body></html>
"""


def test_page_text_drops_scripts_and_styles():
    text = page_text(PAGE)
    assert "var s" not in text and ".x" not in text
    assert "SOLD OUT" in text


def test_contains_is_case_insensitive():
    ev = evaluate(make_watcher(contains="sold out"), PAGE)
    assert ev.matched and ev.reasons == ["页面出现了「sold out」"]


def test_script_text_does_not_count():
    assert not evaluate(make_watcher(contains="Book now"), PAGE).matched


def test_not_contains():
    assert not evaluate(make_watcher(contains=None, not_contains="SOLD OUT"), PAGE).matched
    assert evaluate(make_watcher(contains=None, not_contains="Returns only"), PAGE).matched


def test_price_with_css_scope():
    w = make_watcher(contains=None, css=".price", price_regex=DEFAULT_PRICE_REGEX, max_price=30)
    ev = evaluate(w, PAGE)
    assert ev.prices == [25.0, 45.5] and ev.min_price == 25.0 and ev.matched


def test_price_above_limit_not_matched():
    w = make_watcher(contains=None, price_regex=DEFAULT_PRICE_REGEX, max_price=20)
    ev = evaluate(w, PAGE)
    assert ev.min_price == 25.0 and not ev.matched


def test_all_conditions_must_hold():
    w = make_watcher(contains="Seats from", price_regex=DEFAULT_PRICE_REGEX, max_price=20)
    assert not evaluate(w, PAGE).matched


def test_decide_only_on_change_of_state():
    w = make_watcher(contains="SOLD OUT")
    ev = evaluate(w, PAGE)
    first = decide(w, ev, {})
    assert first.notify and first.kind == "match"
    again = decide(w, ev, {"last_matched": True})
    assert not again.notify


def test_decide_cheaper():
    w = make_watcher(contains=None, price_regex=DEFAULT_PRICE_REGEX, max_price=30)
    ev = evaluate(w, PAGE)
    d = decide(w, ev, {"last_matched": True, "last_notified_price": 28})
    assert d.notify and d.kind == "cheaper" and "£25" in d.message
    assert not decide(w, ev, {"last_matched": True, "last_notified_price": 25}).notify


def test_decide_page_changed():
    w = make_watcher(contains=None, notify_on_change=True)
    ev = evaluate(w, PAGE)
    assert not decide(w, ev, {}).notify  # 第一次只记下来
    assert not decide(w, ev, {"last_hash": ev.content_hash}).notify
    d = decide(w, ev, {"last_hash": "something-else"})
    assert d.notify and d.kind == "changed"
