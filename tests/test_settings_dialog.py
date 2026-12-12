"""Settings dialog

The settings are four tabs with one topic each: Ziele, Berechnung, Daten and App. Every section
has a heading and one short sentence; longer help stays folded. The fields that go into
settings.json share one save bar, and the setup guide is a page of Daten. Read from
dashboard/index.html.
"""

# ruff: noqa: E501

import json
import re
from html.parser import HTMLParser

from jsdashboard import HTML

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class Node:
    def __init__(self, tag, attrs, parent=None):
        self.tag, self.attrs, self.parent, self.children = tag, dict(attrs), parent, []

    def find_all(self, pred):
        for c in self.children:
            if isinstance(c, Node):
                if pred(c):
                    yield c
                yield from c.find_all(pred)

    def find(self, pred):
        return next(self.find_all(pred), None)

    def by_id(self, id_):
        return self.find(lambda n: n.attrs.get("id") == id_)

    def classes(self):
        return (self.attrs.get("class") or "").split()

    def text(self):
        return "".join(c if isinstance(c, str) else c.text() for c in self.children)

    def inner(self):
        """innerHTML as the page's translation keys see it: whitespace collapsed, icons left out."""
        out = []
        for c in self.children:
            if isinstance(c, str):
                out.append(c.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\u00a0", "&nbsp;"))
            else:
                attrs = "".join(f' {k}="{(v or "").replace("&", "&amp;").replace(chr(34), "&quot;")}"' for k, v in c.attrs.items())
                out.append(f"<{c.tag}{attrs}>{c.inner()}</{c.tag}>")
        return re.sub(r"\s+", " ", "".join(out)).strip()


class Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root", [])
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.cur)
        self.cur.children.append(node)
        if tag not in VOID:
            self.cur = node

    def handle_endtag(self, tag):
        n = self.cur
        while n is not self.root and n.tag != tag:
            n = n.parent
        if n is not self.root:
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.children.append(data)


_start = HTML.index('<dialog class="help prefs" id="prefs"')
DIALOG_HTML = HTML[_start:HTML.index("</dialog>", _start) + len("</dialog>")]
_tree = Tree()
_tree.feed(DIALOG_HTML)
DIALOG = _tree.root
_i18n = HTML[HTML.index('<script type="application/json" id="i18n-en">'):]
ENGLISH = json.loads(_i18n[_i18n.index(">") + 1:_i18n.index("</script>")])
PANES = ["goals", "calc", "data", "app"]


def _js_list(name: str) -> list[str]:
    return re.findall(r'"(\w+)"', re.search(rf"const {name} = \[([^\]]*)\];", HTML).group(1))


def test_four_tabs_with_one_topic_each(given):
    """The dialog has the tabs Ziele, Berechnung, Daten and App, in this order, each controlling its own pane; the old tabs Allgemein, Verbindung and Einrichtung are gone."""
    tabs = list(DIALOG.find_all(lambda n: n.attrs.get("role") == "tab"))
    given(tabs=[t.text().strip() for t in tabs])
    assert [t.text().strip() for t in tabs] == ["Ziele", "Berechnung", "Daten", "App"]
    assert [t.attrs["data-pane"] for t in tabs] == PANES == _js_list("PANES")
    for t in tabs:
        pane = DIALOG.by_id(t.attrs["aria-controls"])
        assert pane is not None and pane.attrs.get("aria-labelledby") == t.attrs["id"]
    for old in ("pane-general", "pane-connection", "tab-setup"):
        assert DIALOG.by_id(old) is None


def test_every_link_into_the_settings_opens_an_existing_tab(given):
    """Every button that opens the settings names one of the four tabs or the setup guide, so no link leads to a tab that no longer exists."""
    targets = set(re.findall(r'(?:openPrefs|showPane)\("(\w+)"', HTML))
    given(targets=sorted(targets))
    assert targets <= set(PANES) | {"setup"}
    assert 'function openPrefs(pane = "goals"' in HTML


def test_each_section_has_a_heading_and_one_short_sentence(given):
    """Each section of the four tabs opens with a heading; directly under it stands at most one explaining sentence of up to 30 words. Longer help is folded away."""
    checked = []
    for name in PANES:
        pane = DIALOG.by_id(f"pane-{name}")
        for group in pane.find_all(lambda n: "prefs-group" in n.classes()):
            heading = group.find(lambda n: n.tag == "h3")
            assert heading is not None and heading.text().strip()
            body = group.find(lambda n: "prefs-fold-body" in n.classes()) if group.tag == "details" else group
            elements = [c for c in body.children if isinstance(c, Node) and c is not heading and c.tag != "summary" and c.attrs.get("id") != "setup-back"]
            subs = []
            for c in elements:  # the sentences right under the heading, up to the first field, list or button
                if c.tag != "p" or "sub" not in c.classes():
                    break
                if not c.attrs.get("id") and c.text().strip():
                    subs.append(c)
            checked.append((heading.text().strip(), len(subs)))
            assert len(subs) <= 1
            for p in subs:
                words = len(p.text().split())
                assert words <= 30, (heading.text(), words)
    given(sections=checked)
    assert len(checked) >= 10


def test_goals_and_calculation_share_one_save_bar(given):
    """The fields of settings.json sit in the Ziele and Berechnung tabs, inside the settings form; one save bar below the panes holds the save buttons and shows only on those two tabs."""
    form = DIALOG.by_id("settings-form")
    foot = DIALOG.by_id("prefs-foot")
    given(save_panes=_js_list("SAVE_PANES"))
    assert form.by_id("pane-goals") is not None and form.by_id("pane-calc") is not None
    assert form.by_id("pane-data") is None and form.by_id("pane-app") is None
    for field in ("set-steps", "goal-fields", "set-tz", "set-grip-left", "set-grip-right", "set-rmr-mode", "set-tef-mode", "set-adaptive-days", "set-active-factor"):
        assert form.by_id(field) is not None, field
    assert foot.by_id("settings-save") is not None and foot.by_id("settings-github") is not None and foot.by_id("settings-status") is not None
    assert DIALOG.find(lambda n: "prefs-body" in n.classes()).by_id("settings-save") is None
    assert _js_list("SAVE_PANES") == ["goals", "calc"]
    assert '$("prefs-foot").hidden = !SAVE_PANES.includes(pane);' in HTML


def test_goal_table_names_its_columns_once(given):
    """The goals are a table: one header row names Bereich, Kennzahl, Zielwert and bis (optional); on wide screens the per-field labels are hidden for screen readers only, on phones they show under each area."""
    head = re.search(r'html\("div", \{ class: "goal-row goal-head", "aria-hidden": "true" \}, \[\s*(.*?)\]\)\);', HTML, re.S).group(1)
    given(head=re.findall(r'T\("([^"]+)"\)', head))
    assert re.findall(r'T\("([^"]+)"\)', head) == ["Bereich", "Kennzahl", "Zielwert", "bis (optional)"]
    assert HTML.count('html("span", { class: "lbl", text: T(') == 3
    assert ".goal-row label .lbl { position: absolute; width: 1px; height: 1px;" in HTML
    phone = HTML[HTML.index("  .goal-head { display: none; }") - 300:HTML.index("  .goal-head { display: none; }") + 200]
    assert ".goal-row label .lbl { position: static;" in phone


def test_data_tab_folds_what_is_rarely_needed(given):
    """Under Daten the connection status stays open; Verbinden, Dateien and Einstellungsdatei are folded sections with their heading as the toggle. Verbinden opens by itself while no repository is connected."""
    pane = DIALOG.by_id("pane-data")
    folds = [d.find(lambda n: n.tag == "h3").text() for d in pane.find_all(lambda n: n.tag == "details" and "prefs-fold" in n.classes())]
    given(folds=folds)
    assert folds == ["Verbinden", "Dateien", "Einstellungsdatei"]
    assert all("open" not in d.attrs for d in pane.find_all(lambda n: n.tag == "details" and "prefs-fold" in n.classes()))
    assert 'if (!cred) $("connect-box").open = true;' in HTML
    assert DIALOG.by_id("connect-box").by_id("connect-form") is not None


def test_setup_guide_is_a_page_of_data_with_a_way_back(given):
    """The setup guide has no tab of its own: it opens from Daten, keeps the Daten tab marked and leads back with a button."""
    setup = DIALOG.by_id("pane-setup")
    given(heading=setup.by_id("setup-title").text())
    assert setup.attrs["aria-labelledby"] == "setup-title"
    assert setup.by_id("setup-back").text() == "← Zurück zu Daten"
    assert 'const tabPane = pane === "setup" ? "data" : pane;' in HTML
    assert '$("setup-back").addEventListener("click", () => showPane("data", true));' in HTML


def test_language_and_push_key_sit_with_the_app(given):
    """Language, installing, push notifications and the version are under App; the technical push key is folded and opens when it is missing."""
    app = DIALOG.by_id("pane-app")
    headings = [h.text() for h in app.find_all(lambda n: n.tag == "h3")]
    given(headings=headings)
    assert headings == ["Sprache", "Als App verwenden", "Push-Benachrichtigungen", "Über selftopo"]
    assert app.by_id("lang-seg") is not None
    assert app.by_id("push-key-box").tag == "details" and app.by_id("push-key-box").by_id("push-key") is not None
    assert 'if (!$("push-key").value) $("push-key-box").open = true;' in HTML


def test_every_text_of_the_dialog_has_an_english_entry(given):
    """Every heading, label, sentence, list item, folded summary, button and option in the dialog has an English entry, so the English page shows no German."""
    kinds = {"h2", "h3", "h4", "label", "summary", "button", "option", "p", "legend", "li"}
    missing, seen = [], 0
    for n in DIALOG.find_all(lambda n: n.tag in kinds):
        if n.attrs.get("id") in {"prefs-conn-status", "prefs-sync", "prefs-sync-run", "about-version", "push-status", "connect-status", "settings-lifts", "set-rmr-info", "set-tef-info"}:
            continue
        own = "".join(c for c in n.children if isinstance(c, str)).strip()
        if not re.search(r"\w\w", own) or any(isinstance(c, Node) and c.tag in {"input", "select", "summary", "div", "p", "ol", "ul", "pre"} for c in n.children):
            continue
        key = n.inner()
        seen += 1
        if key not in ENGLISH and n.attrs.get("lang") is None:
            missing.append(key)
    given(texts=seen, missing=missing)
    assert seen >= 40
    assert missing == []
