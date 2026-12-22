"""PDK-04: the static leaderboard site builds deterministically from results/ only."""

from __future__ import annotations

import gzip
import ast
import hashlib
import html
import io
import logging
import json
import os
import posixpath
import re
import runpy
import shutil
import struct
import subprocess
import sys
import zlib
from collections import defaultdict
from copy import deepcopy
from functools import lru_cache, partial
from html.parser import HTMLParser
from pathlib import Path
from types import MappingProxyType
from urllib.parse import urlsplit

import build_site
import leaderboard as lb
import pytest
import render_social_card
from paddock_site import data as site_data
from paddock_site import layout

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "leaderboard"
# The repository name the site must never link: it was never created.
RETIRED_REPOSITORY = (
    "laceyenterprises/paddock"  # publication-scan: allow(private-repo): absent
)
#: The one link back to the company, in every footer and on the contact page.
LACEY_LINK = '<a href="https://www.laceyenterprises.com">Lacey Enterprises</a>'
#: An href or src that is root-relative ("/x"); "//" and absolute URLs do not match.
ROOT_RELATIVE = re.compile(r"""\b(?:href|src)\s*=\s*["']?/(?!/)""", re.IGNORECASE)
ABSOLUTE_LINK = re.compile(
    r"""\b(?:href|src)\s*=\s*["']?(https?:)?//([^"'\s>]*)""", re.IGNORECASE
)


#: The committed card template, captured before any test swaps in a synthetic one.
CARD_TEMPLATE = build_site.CARD_TEMPLATE
SYNTHETIC_CARD = (
    "<!doctype html><p>synthetic card</p><svg><!-- broadcast-mark --></svg>\n"
)


def test_missing_single_report_names_the_requested_export(tmp_path):
    missing = tmp_path / "missing.raw.json.gz"
    with pytest.raises(lb.ResultsError) as exc:
        build_site.build(FIXTURE, reports=missing)
    assert str(exc.value.__cause__.filename) == str(missing)


def _png(width: int, height: int) -> bytes:
    """A blank one-bit greyscale PNG built with the standard library."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        crc = zlib.crc32(kind + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    rows = (b"\0" + b"\0" * ((width + 7) // 8)) * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 1, 0, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


@pytest.fixture
def synthetic_card(tmp_path_factory, monkeypatch) -> Path:
    """A synthetic card template and a PNG stamped with its source's SHA-256."""
    card = tmp_path_factory.mktemp("card")
    template = card / "social_card.html"
    template.write_text(SYNTHETIC_CARD, encoding="utf-8")
    monkeypatch.setattr(build_site, "CARD_TEMPLATE", template)
    png = card / "social-card.png"
    png.write_bytes(
        build_site.stamp_png(
            _png(*build_site.CARD_SIZE),
            build_site.CARD_KEY,
            build_site.card_source_hash(build_site.card_source()),
        )
    )
    monkeypatch.setattr(build_site, "CARD_PNG", png)
    return card


def _text_files(files):
    return [(name, text) for name, text in files.items() if isinstance(text, str)]


def _row(page: str, label: str) -> str:
    """The board table row whose model cell is ``label``."""
    rows = [row for row in page.split("<tr>") if f"<b>{label}</b>" in row]
    assert rows, label
    return rows[0]


def test_site_builds_deterministically_from_fixtures(tmp_path: Path):
    first = build_site.build(FIXTURE)
    moved = tmp_path / "elsewhere" / "results"
    shutil.copytree(FIXTURE, moved)
    assert build_site.build(FIXTURE) == first
    assert build_site.build(moved) == first
    assert set(first) == (
        {name for name, _ in build_site.PAGES}
        | {
            "paddock.css",
            "paddock.js",
            "standings.js",
            "learn/learn.js",
            "favicon.svg",
            "social-card.png",
            # The fixture holds review-delta at two task versions.
            build_site.EARLIER_TASKS,
        }
        | {
            build_site.board_filename(b)
            for b in lb.boards(lb.load_results(FIXTURE).records)
        }
        | set(site_data.build(lb.load_results(FIXTURE), FIXTURE.parent / "tasks"))
    )


def test_site_from_gzip_matches_site_from_plain_results(tmp_path):
    results = tmp_path / "results"
    shutil.copytree(FIXTURE, results)
    expected = build_site.build(results)
    for path in results.glob("*.json"):
        document = lb.load_results(results).documents[path.name]
        lb.write_document(path.with_suffix(".json.gz"), document)
        path.unlink()
    assert build_site.build(results) == expected


def _is_tag_manager_link(scheme: str, target: str) -> bool:
    return scheme == "https:" and target.startswith("www.googletagmanager.com/")


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://www.googletagmanager.com/gtm.js?id=GTM-P52SNL3D", True),
        ("https://www.googletagmanager.com/ns.html?id=GTM-P52SNL3D", True),
        ("http://www.googletagmanager.com/gtm.js", False),
        ("//www.googletagmanager.com/gtm.js", False),
        ("https://www.googletagmanager.com.example/gtm.js", False),
        ("https://www.googletagmanager.com@other.example/gtm.js", False),
        ("https://www.google-analytics.com/analytics.js", False),
    ],
)
def test_tag_manager_external_link_allowance(url, allowed):
    scheme, target = ABSOLUTE_LINK.search(f'src="{url}"').groups()
    assert _is_tag_manager_link(scheme, target) is allowed


def _is_company_link(scheme: str, target: str) -> bool:
    return scheme == "https:" and target == "www.laceyenterprises.com"


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://www.laceyenterprises.com", True),
        ("http://www.laceyenterprises.com", False),
        ("//www.laceyenterprises.com", False),
        ("https://laceyenterprises.com", False),
        ("https://www.laceyenterprises.com/careers", False),
        ("https://www.laceyenterprises.com.example", False),
        ("https://www.laceyenterprises.com@other.example", False),
        ("https://www.example.com", False),
    ],
)
def test_company_external_link_allowance(url, allowed):
    scheme, target = ABSOLUTE_LINK.search(f'href="{url}"').groups()
    assert _is_company_link(scheme, target) is allowed


def test_built_html_links_only_relatively_and_to_the_public_names(committed_pages):
    for files in (build_site.build(FIXTURE), committed_pages[0]):
        for name, page in _text_files(files):
            assert "github.io" not in page, name
            assert RETIRED_REPOSITORY not in page, name
            assert not ROOT_RELATIVE.search(page), name
            for scheme, target in ABSOLUTE_LINK.findall(page):
                assert scheme, f"{name}: protocol-relative link //{target}"
                public_link = (
                    target == "agentpaddock.ai/"
                    or target.startswith("github.com/laceyenterprises/agentpaddock")
                    or _is_company_link(scheme, target)
                )
                vendor_evidence = name == "methodology.html" and target.startswith(
                    (
                        "developers.openai.com/codex/",
                        "code.claude.com/docs/en/",
                        "opencode.ai/docs/",
                        "www.antigravity.google/docs/",
                        "raw.githubusercontent.com/earendil-works/pi/main/packages/coding-agent/",
                        "hermes-agent.nousresearch.com/docs/",
                    )
                )
                font_link = scheme == "https:" and (
                    target.startswith("fonts.googleapis.com/")
                    or target == "fonts.gstatic.com"
                )
                assert (
                    public_link
                    or vendor_evidence
                    or font_link
                    or _is_tag_manager_link(scheme, target)
                ), f"{name}: {target}"
            canonical = re.findall(r'rel="canonical" href="([^"]+)"', page)
            assert canonical in ([], ["https://agentpaddock.ai/"]), name
        assert (
            "https://github.com/laceyenterprises/agentpaddock"
            in files["methodology.html"]
        )


def test_every_footer_and_the_contact_page_link_back_to_lacey_enterprises(tmp_path):
    files = build_site.build(_site_tree(tmp_path))
    for name, page in _html_pages(files).items():
        footer = _between(page, '<footer class="footer">', "</footer>")
        # Only the company name is linked: same tab, no target, no rel.
        line = f"<p>A {LACEY_LINK} project · MIT licensed · © 2026 Lacey Enterprises LLC</p>"
        assert footer.count(line) == 1, name
        # The disclaimer still names the company without linking it.
        assert layout.FOOTER_DISCLAIMER in footer, name
        # No other link to the company: the footer's one, plus the contact page's.
        expected = 2 if name == "contact/index.html" else 1
        assert page.count("laceyenterprises.com") == expected, name
    assert f"run by {LACEY_LINK}." in _main(files["contact/index.html"])
    assert "<a" not in layout.FOOTER_DISCLAIMER


def test_a_result_without_a_price_source_renders_cost_unknown():
    index = build_site.build(FIXTURE)["board-coding-v1.html"]
    unpriced = _row(index, "nova/coder-unpriced")
    unknown_source = _row(index, "local/coder-tiny")
    for row in (unpriced, unknown_source):
        assert '<td class="cost">unknown</td>' in row
        assert "$" not in row
    assert "$0.72" in _row(index, "acme/coder-large")
    assert '<span class="tag">invoice</span>' in _row(index, "bolt/coder-small")
    assert '<span class="tag">list</span>' in _row(index, "acme/coder-large")
    assert "not measured (0/1)" in build_site.build(FIXTURE)["board-review-v1.html"]
    assert "list = published-rate · invoice = provider-invoice-reconciled" in index


def test_pages_show_boards_matrix_tasks_changelog_and_methodology():
    files = build_site.build(FIXTURE)
    index = files["leaderboard.html"]
    assert "<h3>review</h3>" in index and "task version 2" in index
    assert "Also: task version 1 · 1 task · 1 entry →" in index
    assert "95% Wilson" in index
    assert "not measured" in files["board-review-v1.html"]
    assert "beta-cli" in index.split('class="caveat"')[1].split("</p>")[0]
    assert "alpha-cli" not in index.split('class="caveat"')[1].split("</p>")[0]
    matrix = files["matrix.html"]
    assert "Tokens per pass" in matrix and '<path class="bar"' in matrix
    assert "coding: 2/3" in matrix
    tasks = files["tasks.html"]
    assert "coding-alpha" in tasks and "discriminates" in tasks
    changelog = files["changelog.html"]
    assert (
        "FIXGRADE-01" in changelog
        and "1 rows tagged <code>pre-FIXGRADE-01</code>" in changelog
    )
    methodology = files["methodology.html"]
    assert (
        "Price table 2026-01-02" in methodology
        and "provider-invoice-reconciled" in methodology
    )
    assert 'id="fairness"' in methodology and "Vendor-default tools." in methodology


def test_committed_results_chart_shows_measured_tokens(committed_pages):
    files, _ = committed_pages
    matrix = files["matrix.html"]
    assert 'aria-label="Tokens per pass by board row"' in matrix
    assert '<path class="bar"' in matrix


def test_tokens_chart_counts_only_incomplete_measurements():
    results = lb.load_results(FIXTURE)
    record = results.records[0]
    measured = dict(
        record,
        verdict="failed",
        excludedBecause=None,
        model=dict(record["model"], reasoning=None),
        tokens={"input": 5, "cache": 0, "output": 5},
    )
    missing = dict(
        measured,
        model=dict(measured["model"], reasoning="high"),
        tokens={"input": None, "cache": None, "output": None},
    )
    results.records[:] = [measured, missing]
    chart = build_site.tokens_chart(results)
    assert "1 board row has incomplete token measurements." in chart
    assert "At least one pass" in chart
    assert "No current board row meets both conditions." in chart


def test_matrix_charts_current_boards_and_links_every_other_board():
    files = build_site.build(FIXTURE)
    chart = files["matrix.html"].split("<h2>Tokens per pass</h2>", 1)[1]
    # review v2 is the suite's current board; v1 is linked, not charted.
    assert "<title>review · task version 2 · " in chart
    assert "review · task version 1 · " not in chart
    assert '<a href="board-review-v1.html">review · task version 1</a>' in chart
    assert "not measured" in files["board-review-v1.html"]


def test_committed_matrix_reaches_every_board_and_task_version(committed_pages):
    results = lb.load_results()
    files, _ = committed_pages
    matrix, tasks = files["matrix.html"], files["tasks.html"]
    earlier = files[build_site.EARLIER_TASKS]
    charted, others = build_site.current_boards(lb.boards(results.records))
    assert len(charted) == len({board["suite"] for board in charted})
    for board in charted:
        measured = any(row["tokens_per_pass"] is not None for row in board["rows"])
        bar = f"<title>{build_site.esc(build_site.board_title(board))} · "
        assert (bar in matrix) == measured, board["suite"]
    for board in others:
        name = build_site.board_filename(board)
        assert name in files and f'<a href="{name}">' in matrix
        assert f"<title>{build_site.esc(build_site.board_title(board))} · " not in matrix
    assert f'<a href="{build_site.EARLIER_TASKS}">' in tasks
    # Each task version appears on exactly one of the two pages.
    for task in lb.discrimination(results.records):
        row = (
            f"<tr><td>{build_site.esc(task['task'])}</td>"
            f'<td class="num">{task["task_version"]}</td>'
        )
        assert (row in tasks) != (row in earlier), task["task"]


def test_tasks_page_keeps_each_task_at_its_newest_scored_version():
    results = lb.load_results(FIXTURE)
    excluded = dict(
        next(row for row in results.records if row["task"] == "review-delta"),
        task_version=3,
        excludedBecause="infra:agent_error",
    )
    results.records.append(excluded)
    tasks = build_site.tasks_page(results)
    earlier = build_site.earlier_tasks_page(results)
    v1 = '<tr><td>review-delta</td><td class="num">1</td>'
    v2 = '<tr><td>review-delta</td><td class="num">2</td>'
    v3 = '<tr><td>review-delta</td><td class="num">3</td>'
    assert v2 in tasks and v1 not in tasks
    assert v1 in earlier and v2 not in earlier
    assert v3 not in tasks + earlier
    assert all("newest version with scored attempts" in page for page in (tasks, earlier))
    assert '<a href="tasks-earlier.html">1 earlier task version</a>' in tasks
    assert "<tr><td>coding-alpha</td>" in tasks and "coding-alpha" not in earlier


def test_rebuild_removes_earlier_tasks_page_when_no_longer_needed(
    tmp_path, synthetic_card, capsys
):
    results = tmp_path / "results"
    shutil.copytree(FIXTURE, results)
    out = tmp_path / "site"
    args = ["--results", str(results), "--out", str(out)]
    assert build_site.main(args) == 0
    archive = out / build_site.EARLIER_TASKS
    assert archive.is_file()
    for path in results.glob("*.json"):
        document = json.loads(path.read_text())
        if "records" not in document:
            continue
        document["records"] = [
            r for r in document["records"] if r.get("task_version", 1) == 1
        ]
        path.write_text(json.dumps(document))
    archived_page = archive.read_text()
    assert build_site.main(args) == 0
    assert not archive.exists()
    assert "tasks-earlier.html" not in (out / "tasks.html").read_text()
    archive.write_text(archived_page)
    capsys.readouterr()
    assert build_site.main([*args, "--check"]) == 1
    assert "is stale: tasks-earlier.html" in capsys.readouterr().err
    assert archive.is_file()
    assert build_site.main(args) == 0
    assert build_site.main([*args, "--check"]) == 0
    archive.mkdir()
    sentinel = archive / "keep.txt"
    sentinel.write_text("unrelated")
    for mode in ([], ["--check"]):
        capsys.readouterr()
        assert build_site.main([*args, *mode]) == 1
        assert f"expected a file at {archive}, found a directory" in capsys.readouterr().err
        assert sentinel.read_text() == "unrelated"
    target = archive.rename(out / "unrelated")
    archive.symlink_to(target, target_is_directory=True)
    assert build_site.main([*args, "--check"]) == 1
    assert build_site.main(args) == 0
    assert not archive.is_symlink()
    assert (target / "keep.txt").read_text() == "unrelated"


def test_committed_fairness_findings_and_sources_are_rendered():
    results = lb.load_results()
    page = build_site.methodology_page(results)
    for audit in results.fairness["audits"]:
        assert f"{audit['harness']}: checklist evidence" in page
        for item in audit["evidence"]:
            assert f"<td>{item['id']}</td><td>{item['status']}</td>" in page
            assert build_site.esc(item["notes"]) in page
            for source in item["sources"]:
                assert build_site.esc(source) in page
    assert "maintainer sign-off" in page


def test_audited_without_sign_off_remains_provisional_and_escapes_evidence():
    results = deepcopy(lb.load_results(FIXTURE))
    audit = results.fairness["audits"][0]
    audit.update(
        status="audited",
        sign_off=None,
        evidence=[
            {
                "id": "tools",
                "status": "pass",
                "notes": '<script>"finding"</script>',
                "sources": [
                    "https://vendor.example/defaults?a=1&b=2",
                    "lib/python/gym/standalone.py:82",
                    "records[model.reasoning=<unknown>]",
                    "javascript:alert(1)",
                ],
            }
        ],
    )
    assert "alpha-cli" in build_site.fairness_banner(results)
    page = build_site.methodology_page(results)
    assert (
        "<script>" not in page.split('<main class="wrap">', 1)[1].split("</main>", 1)[0]
    )
    assert "&lt;script&gt;&quot;finding&quot;&lt;/script&gt;" in page
    assert (
        'href="https://vendor.example/defaults?a=1&amp;b=2" rel="noopener noreferrer"'
        in page
    )
    assert '/blob/main/lib/python/gym/standalone.py#L82"' in page
    assert "records[model.reasoning=&lt;unknown&gt;]" in page
    assert 'href="javascript:' not in page
    audit.update(status="passed", sign_off="Fixture sign-off")
    assert "alpha-cli" not in build_site.fairness_banner(results)


@pytest.mark.parametrize(
    "stale_file",
    [
        "index.html",
        "paddock.css",
        "favicon.svg",
        "social-card.png",
        "board-review-v2.html",
    ],
)
def test_cli_writes_then_checks(tmp_path: Path, capsys, stale_file):
    out = tmp_path / "site"
    assert build_site.main(["--results", str(FIXTURE), "--out", str(out)]) == 0
    assert (
        build_site.main(["--results", str(FIXTURE), "--out", str(out), "--check"]) == 0
    )
    (out / stale_file).write_text("stale", encoding="utf-8")
    assert (
        build_site.main(["--results", str(FIXTURE), "--out", str(out), "--check"]) == 1
    )
    assert stale_file in capsys.readouterr().err


def test_cli_refuses_invalid_results(tmp_path: Path, capsys):
    broken = tmp_path / "results"
    shutil.copytree(FIXTURE, broken)
    (broken / "2026-01-03-fixture-run.json").write_text("{}", encoding="utf-8")
    assert (
        build_site.main(["--results", str(broken), "--out", str(tmp_path / "site")])
        == 1
    )
    assert "does not validate" in capsys.readouterr().err
    assert not (tmp_path / "site").exists()


def _resolve(name: str, link: str) -> str:
    """The output file a relative ``link`` on page ``name`` points at."""
    path = urlsplit(link).path
    if not path:
        return name
    if path.endswith("/"):
        path += "index.html"
    return posixpath.normpath(posixpath.join(posixpath.dirname(name), path))


def _local_links(name: str, page: str) -> set[str]:
    return {
        _resolve(name, attrs["href"])
        for tag, attrs in Elements(page).items
        if tag == "a" and "href" in attrs and not urlsplit(attrs["href"]).scheme
    }


@pytest.fixture(scope="module")
def fixture_pages():
    return MappingProxyType(build_site.build(FIXTURE))


@pytest.mark.parametrize("name", [name for name, _ in build_site.PAGES])
def test_every_page_links_to_every_other(name: str, fixture_pages):
    page = fixture_pages[name]
    assert {other for other, _ in build_site.PAGES} <= _local_links(name, page)


@pytest.mark.parametrize("values", [(0, 0), (1, 1000)])
def test_short_token_bars_have_nonnegative_forward_segments(monkeypatch, values):
    results = lb.load_results(FIXTURE)
    board = lb.boards(results.records)[0]
    rows = [dict(board["rows"][0], tokens_per_pass=value) for value in values]
    monkeypatch.setattr(lb, "boards", lambda records: [dict(board, rows=rows)])
    chart = build_site.tokens_chart(results)
    forward = re.findall(r'd="M[0-9.,]+h(-?[0-9.]+)a', chart)
    assert len(forward) == 2
    assert all(float(segment) >= 0 for segment in forward)


@pytest.mark.parametrize(
    "source",
    [
        "scripts/../../leaderboard.py:1",
        "scripts/./leaderboard.py:1",
        "scripts//leaderboard.py:1",
        "scripts/leaderboard.py:0",
        "scripts/leaderboard.py:1junk",
    ],
)
def test_fairness_source_does_not_link_unnormalized_repository_paths(source):
    assert (
        build_site.fairness_source(source) == f"<code>{build_site.esc(source)}</code>"
    )


def test_fairness_repository_link_preserves_selector_context():
    source = "results/fixture.json:45 records[harness.name=codex].model.provider_id"
    rendered = build_site.fairness_source(source)
    assert '/blob/main/results/fixture.json#L45"' in rendered
    assert source in rendered


class Elements(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.items = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        self.items.append((tag, dict(attrs)))


@pytest.fixture(scope="module")
def parse_elements():
    @lru_cache(maxsize=512)
    def parse(page):
        # Key by HTML so the regression probes still parse their modified pages.
        return tuple(
            (tag, MappingProxyType(attrs)) for tag, attrs in Elements(page).items
        )

    return parse


def test_every_page_has_tag_manager_consent_defaults_and_disclosure(tmp_path):
    consent = """<!-- Google consent defaults: analytics storage denied in the EEA, UK, Switzerland and listed territories; no consent UI; ad storage off everywhere -->
<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}
gtag('consent','default',{ad_storage:'denied',ad_user_data:'denied',ad_personalization:'denied',analytics_storage:'granted'});
gtag('consent','default',{ad_storage:'denied',ad_user_data:'denied',ad_personalization:'denied',analytics_storage:'denied',region:['AT','BE','BG','HR','CY','CZ','DK','EE','FI','FR','DE','GR','HU','IS','IE','IT','LV','LI','LT','LU','MT','NL','NO','PL','PT','RO','SK','SI','ES','SE','GB','CH','AX','GF','GP','MQ','RE','YT','MF','GI','JE','GG','IM']});</script>"""
    loader = """<!-- Google Tag Manager -->
<script>(function(w,d,s,l,i){w[l]=w[l]||[];w[l].push({'gtm.start':
new Date().getTime(),event:'gtm.js'});var f=d.getElementsByTagName(s)[0],
j=d.createElement(s),dl=l!='dataLayer'?'&l='+l:'';j.async=true;j.src=
'https://www.googletagmanager.com/gtm.js?id='+i+dl;f.parentNode.insertBefore(j,f);
})(window,document,'script','dataLayer','GTM-P52SNL3D');</script>
<!-- End Google Tag Manager -->"""
    disclosure = (
        "This site uses Google Analytics to count visits. "
        "Google Tag Manager loads on every page; analytics cookies are disabled for visitors in the EEA, the UK, Switzerland and listed territories."
    )
    out = tmp_path / "site"
    assert build_site.GTM_CONTAINER_ID == "GTM-P52SNL3D"
    assert build_site.main(["--results", str(FIXTURE), "--out", str(out)]) == 0
    pages = sorted(out.rglob("*.html"))
    assert {page.relative_to(out).as_posix() for page in pages} == {
        name for name in build_site.build(FIXTURE) if name.endswith(".html")
    }
    for path in pages:
        page = path.read_text(encoding="utf-8")
        head = page.split("<head>", 1)[1].split("</head>", 1)[0]
        footer = page.split('<footer class="footer">', 1)[1].split("</footer>", 1)[0]
        for block in (consent, loader):
            assert page.count(block) == 1, path.name
        assert (
            head.index('<meta name="viewport"')
            < head.index("<title>")
            < head.index(consent)
            < head.index(loader)
        )
        assert head.index("<script>") == head.index(consent) + consent.index("<script>")
        assert page.count("GTM-P52SNL3D") == 1, path.name
        assert page.count("www.googletagmanager.com/gtm.js") == 1, path.name
        assert "<noscript>" not in page and "<iframe" not in page, path.name
        assert footer.count(disclosure) == 1, path.name
        assert "gtag/js" not in page and "googletagmanager.com/gtag" not in page


def test_every_local_link_and_anchor_resolves():
    files = build_site.build(FIXTURE)
    elements = {
        name: Elements(text).items
        for name, text in files.items()
        if name.endswith(".html")
    }
    for name, items in elements.items():
        for _, attrs in items:
            if "href" not in attrs:
                continue
            link = urlsplit(attrs["href"])
            if link.scheme:
                continue
            target = _resolve(name, attrs["href"])
            assert target in files, (name, target)
            if link.fragment:
                assert any(a.get("id") == link.fragment for _, a in elements[target]), (
                    name,
                    link,
                )


def test_brand_assets_and_navigation_on_every_page():
    files = build_site.build(FIXTURE)
    for name, page in files.items():
        if not name.endswith(".html"):
            continue
        elements = Elements(page).items
        assert page.count('<symbol id="broadcast"') == 1
        assert "translate(9 0) skewX(-10)" in page
        for color in ("#007BFF", "#00C27A", "#E0703A"):
            assert color in page
        assert 'fill="var(--ink)"' in page and page.count('fill="var(--paper)"') == 3
        root = layout.up(name)
        assert (
            f'<link rel="icon" href="{root}favicon.svg" type="image/svg+xml">' in page
        )
        assert f'<link rel="stylesheet" href="{root}paddock.css">' in page
        assert f'<script src="{root}paddock.js" defer></script>' in page
        assert 'aria-label="Agent Paddock home"' in page and "PADDOCK" in page
        assert page.count("fonts.googleapis.com/css2?") == 1 and "display=swap" in page
        # A page with its own view switches (PDW-07) loads one shared script for them.
        own = f'<script src="{root}{standings_pages.SCRIPT_NAME}" defer></script>'
        assert page.count(own) == (1 if name == "standings/index.html" else 0), name
        assert (
            page.count("<script")
            == 3 + page.count(own) + 2 * (name == "learn/index.html")
            and "<style" not in page
        )
        if name == "learn/index.html":
            assert page.count('<script type="application/json" id="learn-data">') == 1
            assert page.count('<script src="learn.js" defer></script>') == 1
        assert "<h1>" in page and page.count("<h1>") == 1
        assert {other for other, _ in build_site.PAGES} <= _local_links(name, page)
        # Every link marked current points at the page itself (a board page
        # belongs to the leaderboard, earlier task versions to Tasks), and the
        # page is marked somewhere.
        current_links = [a for t, a in elements if t == "a" and "aria-current" in a]
        assert all(a["aria-current"] == "page" for a in current_links), name
        current = {_resolve(name, a["href"]) for a in current_links}
        if name.startswith("board-"):
            expected = {build_site.LEADERBOARD}
        elif name == build_site.EARLIER_TASKS:
            expected = {"tasks.html"}
        elif name == "index.html":
            # Home is linked by the lockup, which carries no current mark.
            expected = set()
        else:
            expected = {name}
        assert current == expected, name
        assert f"{build_site.REPO_URL}/blob/main/LICENSE" in page
        assert "© 2026 Lacey Enterprises LLC" in page
    favicon = files["favicon.svg"]
    assert "prefers-color-scheme: dark" in favicon
    assert "skewX(-10)" in favicon
    assert all(color in favicon for color in ("#007BFF", "#00C27A", "#E0703A"))


def test_overview_features_one_board_per_suite_and_preserves_old_anchors():
    results = lb.load_results(FIXTURE)
    files = build_site.build(FIXTURE)
    index = files["leaderboard.html"]
    current = index.split('<h2 id="current-boards">')[1].split("</section>")[0]
    assert "<table" not in index
    assert "<h1>Leaderboard</h1>" in index and build_site.DESCRIPTION in index
    assert index.count(build_site.TASK_VERSIONS) == 1
    assert f"<b>{len(results.records)}</b><span>result rows</span>" in index
    boards = lb.boards(results.records)
    cards = re.findall(r'<article class="card".*?</article>', current)
    assert len(cards) == len({b["suite"] for b in boards})
    for board in boards:
        anchor = build_site.board_anchor(board)
        assert index.count(f'id="{anchor}"') == 1
        card = next(c for c in cards if f"<h3>{board['suite']}</h3>" in c)
        assert f'id="{anchor}"' in card
        assert f'href="{build_site.board_filename(board)}"' in card
    for card in cards:
        anchor = re.search(r'id="([^"]+)"', card)[1]
        board = next(b for b in boards if build_site.board_anchor(b) == anchor)
        assert card.count('<li class="tower-row">') == min(5, len(board["rows"]))
    assert "Earlier task versions" not in index and "earlier-boards" not in index


def _three_board_suite(tmp_path: Path) -> Path:
    """The fixture plus a synthetic suite with boards v1 (5 tasks, 1 entry),
    v2 (5 tasks, 2 entries) and v3 (1 task, 1 entry)."""
    results = tmp_path / "results"
    shutil.copytree(FIXTURE, results)
    (name,) = [p.name for p in FIXTURE.glob("*.json")]
    document = deepcopy(lb.load_results(FIXTURE).documents[name])
    first, other = document["records"][0], document["records"][3]
    plan = [(1, 5, (first,)), (2, 5, (first, other)), (3, 1, (first,))]
    records = []
    for version, tasks, templates in plan:
        for task in range(1, tasks + 1):
            for template in templates:
                record = deepcopy(template)
                record.update(
                    run_id=f"triad-{len(records):03d}",
                    suite="triad",
                    task=f"triad-{task}",
                    task_version=version,
                )
                records.append(record)
    document.update(id="triad-run", records=records)
    lb.write_document(results / f"{document['date']}-triad-run.json", document)
    return results


def test_featured_board_has_the_most_tasks_and_lists_the_others(tmp_path: Path):
    results = _three_board_suite(tmp_path)
    triad = [
        b for b in lb.boards(lb.load_results(results).records) if b["suite"] == "triad"
    ]
    assert build_site.featured_board(triad)["task_version"] == 2
    files = build_site.build(results)
    assert build_site.build(results) == files
    index = files["leaderboard.html"]
    (card,) = [
        c
        for c in re.findall(r'<article class="card".*?</article>', index)
        if "<h3>triad</h3>" in c
    ]
    assert card.startswith('<article class="card" id="triad-v2">')
    assert '<p class="kicker">task version 2 · 5 tasks · 2 entries</p>' in card
    also = re.findall(
        r'<li><a id="([^"]+)" href="([^"]+)">Also: ([^<]+)</a></li>', card
    )
    assert also == [
        ("triad-v3", "board-triad-v3.html", "task version 3 · 1 task · 1 entry →"),
        ("triad-v1", "board-triad-v1.html", "task version 1 · 5 tasks · 1 entry →"),
    ]
    assert card.index('<ul class="also">') > card.index('<div class="tower">')
    for version in (1, 2, 3):
        assert index.count(f'id="triad-v{version}"') == 1
    assert "<details><summary>1 task</summary>" in files["board-triad-v3.html"]
    assert "<details><summary>5 tasks</summary>" in files["board-triad-v1.html"]
    assert "Earlier task versions" not in index


def test_featured_board_tie_breaks():
    def board(version, tasks, rows):
        return {"task_version": version, "tasks": ["t"] * tasks, "rows": [{}] * rows}

    assert (
        build_site.featured_board([board(1, 5, 9), board(2, 5, 1)])["task_version"] == 2
    )
    assert (
        build_site.featured_board([board(1, 6, 1), board(2, 5, 9)])["task_version"] == 1
    )
    # Duplicate versions exercise the defensive fallback, outside lb.boards output.
    a, b = board(1, 5, 1), board(1, 5, 2)
    assert (
        build_site.featured_board([b, a]) is b
        and build_site.featured_board([a, b]) is b
    )
    assert build_site.plural(1, "task") == "1 task"
    assert build_site.plural(0, "entry", "entries") == "0 entries"


def test_each_board_page_preserves_its_own_values_and_tasks():
    results = lb.load_results(FIXTURE)
    files = build_site.build(FIXTURE)
    for board in lb.boards(results.records):
        page = files[build_site.board_filename(board)]
        assert page.count('<table class="tower-table">') == 1
        assert 'viewBox="0 0 120 14"' in page
        assert page.count("<section id=") == 1
        assert f"<h1>{board['suite']}</h1>" in page
        assert f"Board · task version {board['task_version']}" in page
        assert "<details><summary>" in page
        assert build_site.COMPARABILITY in page
        for task in board["tasks"]:
            assert f"<li>{task}</li>" in page
        rows = page.split("<tbody>")[1].split("</tbody>")[0].split("<tr>")[1:]
        assert len(rows) == len(board["rows"])
        for html_row, row in zip(rows, board["rows"]):
            assert (
                f"<b>{build_site.esc(build_site.model_label(row['key']))}</b>"
                in html_row
            )
            assert build_site.finish(row) in html_row
            low, high = row["ci"]
            assert f"{build_site.pct(low)}–{build_site.pct(high)}" in html_row
            assert f"<td>{row['tasks']}</td>" in html_row
            assert build_site.tokens_cell(row) in html_row
            assert build_site.cost_cell(row) in html_row
            if row["mean_score"] is not None:
                assert f"<td>{row['mean_score']:.2f}</td>" in html_row
            assert f">{sum(row['excluded'].values())}</td>" in html_row
            assert f'title="{build_site.excluded_text(row["excluded"])}"' in html_row
        headers = [a for t, a in Elements(page).items if t == "th"]
        assert len(headers) == 10 and all(a.get("scope") == "col" for a in headers)


def test_matrix_shades_each_suite_cell_by_its_pass_rate():
    results = lb.load_results(FIXTURE)
    page = build_site.matrix_page(results)
    assert '<table class="grid matrix">' in page and '<td class="empty">' in page
    assert 'aria-label="No rows">·' in page
    for by_suite in lb.matrix(results.records)["cells"].values():
        for (suite, version), summary in by_suite.items():
            shade = round((summary["rate"] or 0) * 24)
            label = f"{suite}{'' if version == 1 else f' v{version}'}"
            assert (
                f'class="cell s{shade}">{label}: {summary["passed"]}/{summary["n"]}'
                in page
            )


def test_matrix_shade_classes_replace_inline_styles():
    # A class per shade step keeps the matrix, with thousands of cells, inside
    # its cold-load budget; the stylesheet defines every step once.
    files = build_site.build(FIXTURE)
    page, css = files["matrix.html"], files["paddock.css"]
    assert "--shade" not in page and "style=" not in page.split("<table", 1)[1]
    steps = [int(step) for step in re.findall(r'class="cell s(\d+)"', page)]
    assert steps and all(0 <= step <= build_site.SHADE_STEPS for step in steps)
    for step in range(build_site.SHADE_STEPS + 1):
        assert f".cell.s{step}{{--shade:{step}%}}" in css
    assert "background: color-mix(in srgb, var(--blue) var(--shade)" in css


def test_task_runs_list_letters_without_per_run_markup():
    tasks = build_site.tasks_page(lb.load_results(FIXTURE))
    runs = re.findall(r'<td class="note">(.*?)</td>', tasks)
    assert runs and all("<code>" not in cell for cell in runs)
    assert all(re.search(r": [PF]+(; |$)", cell) for cell in runs)


def test_committed_results_overview_size(committed_pages):
    files, _ = committed_pages
    assert len(files["leaderboard.html"].encode("utf-8")) < 150_000
    assert len(files["index.html"].encode("utf-8")) < 150_000


def test_board_filenames_cannot_escape_output_directory():
    board = {"suite": "../synthetic suite", "task_version": 1}
    name = build_site.board_filename(board)
    assert "/" not in name and name.startswith("board-") and name.endswith("-v1.html")


#: Where a generated page may say "paddock" without the product name "Agent Paddock".
PRODUCT_NAME_ALLOWLIST = re.compile(
    r"Agent\s+Paddock"  # the product name itself
    r'|>AGENT</span><span class="wordmark-name">PADDOCK<'  # the stacked lockup
    r"|\bpaddock (?:run|show|baseline|lock)\b"  # the command
    r"|\bpaddock\.css\b"  # the stylesheet path
    r"|\bpaddock\.js\b"  # the menu script path
    r'|<meta name="paddock-site" content="pdw-1">'  # the activation marker
    r"|agentpaddock"  # the domain, repository and distribution
    r"|\bPADDOCK_[A-Z0-9_]+"  # environment variables
    r'|"paddock-site-[a-z]+/v\d+"'  # site data schema ids (PDW-03)
    r"|'paddock-live/v\d+'"  # the live feed schema id the home script checks (PDW-04)
    r'|"paddock-(?:run|bench)"'  # the trust level and its origin, as JSON values
    r"|>Independent and open source: about the paddock<"  # the results note (PDW-07)
    r"|</svg>Paddock run</span>"  # the trust badge's label (PDW-09)
    r"|(?s:<pre\b[^>]*><code>.*?</code></pre>)"  # commands quoted verbatim (PDW-09)
    r"|<code>[^<]*</code>"  # inline code: paths and commands
    r"|Learn the paddock in 60 seconds\."
    r"|main standings count only Reproduced and Paddock run\."
)


def _stray_product_names(page: str) -> list[str]:
    return re.findall(
        r"(?i).{0,30}paddock.{0,30}", PRODUCT_NAME_ALLOWLIST.sub("", page)
    )


@pytest.mark.parametrize(
    ("text", "stray"),
    [
        ("the eval bench that preceded Agent Paddock", False),
        ("run <code>paddock run --suite coding</code>", False),
        ('<a href="https://agentpaddock.ai/">', False),
        ('<link rel="stylesheet" href="paddock.css">', False),
        ("set PADDOCK_NO_DOCKER=1", False),
        ("the eval bench that preceded Paddock", True),
        ('aria-label="Paddock home"', True),
        ("<title>Tasks · Paddock</title>", True),
        ('<span class="wordmark">PADDOCK</span>', True),
        ("the paddock commit", True),
        ("<h2>Learn the paddock in 60 seconds.</h2>", False),
        ("Learn the paddock commit", True),
    ],
)
def test_product_name_allowlist(text, stray):
    assert bool(_stray_product_names(text)) is stray


def test_no_page_names_the_product_bare_paddock():
    for name, page in _text_files(build_site.build(FIXTURE)):
        assert not _stray_product_names(page), (name, _stray_product_names(page))


#: Pages whose hero follows its prototype's eyebrow (PDW-07).
PROTOTYPE_HEROES = {"standings/index.html", "entries/index.html"}


def test_every_page_title_and_eyebrow_names_agent_paddock():
    files = build_site.build(FIXTURE)
    for name, page in files.items():
        if not name.endswith(".html"):
            continue
        head = page.split("<head>", 1)[1].split("</head>", 1)[0]
        titles = re.findall(r"<title>(.*?)</title>", head)
        assert len(titles) == 1 and titles[0].endswith(" · Agent Paddock"), name
    for name, _ in build_site.PAGES:
        if name in PROTOTYPE_HEROES:
            # Pages rebuilt from a prototype carry its own eyebrow over the h1.
            assert re.search(r'<p class="st-eyebrow">.*?</p><h1>', files[name]), name
            continue
        if name == "index.html":
            # Home's eyebrow says what the board is; the header names the product.
            assert re.search(
                '<span class="eyebrow">The open leaderboard for coding agents</span><h1>',
                files[name],
            )
            continue
        assert '<span class="eyebrow">Agent Paddock</span><h1>' in files[name], name
    methodology = files["methodology.html"]
    assert "the eval bench that preceded Agent Paddock," in methodology
    assert "Agent Paddock commit it ran at" in methodology


def _css_rules(css: str) -> dict[str, str]:
    rules: dict[str, str] = {}
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        rules.setdefault(selector.strip(), "")
        rules[selector.strip()] += body
    return rules


def test_header_and_footer_render_the_one_stacked_lockup(monkeypatch):
    lockup = build_site.brand()
    assert re.fullmatch(
        r'<a class="brand" href="index.html" aria-label="Agent Paddock home">'
        r'<svg viewBox="0 0 100 100" aria-hidden="true"><use href="#broadcast"/></svg>'
        r'<span class="wordmark"><span class="wordmark-agent">AGENT</span>'
        r'<span class="wordmark-name">PADDOCK</span></span></a>',
        lockup,
    )
    for name, page in build_site.build(FIXTURE).items():
        if not name.endswith(".html"):
            continue
        # A nested page's lockup links home through its relative prefix.
        lockup = layout.brand(layout.up(name))
        header = page.split('<header class="nav">', 1)[1].split("</header>", 1)[0]
        footer = page.split('<footer class="footer">', 1)[1].split("</footer>", 1)[0]
        assert header.count(lockup) == 1 and footer.count(lockup) == 1, name
        assert page.count("wordmark-agent") == 2, name
    # Both renderings come from layout.brand(): replacing it replaces both.
    monkeypatch.setattr(layout, "brand", lambda root="": "<i>synthetic lockup</i>")
    page = build_site.build(FIXTURE)["index.html"]
    assert (
        page.count("<i>synthetic lockup</i>") == 2
        and "wordmark" not in page.split("</head>")[1]
    )


def test_lockup_styles_follow_the_brand_spec():
    style = layout.CSS
    rules = _css_rules(style)
    phone = _css_rules(
        style.split("@media (max-width: 640px) {", 1)[1].split("\n}\n", 1)[0]
    )

    def declares(rules: dict[str, str], selector: str, *declarations: str) -> None:
        body = " ".join(rules[selector].split())
        for declaration in declarations:
            assert declaration in body, (selector, declaration, body)

    declares(
        rules,
        ".wordmark",
        "flex-direction: column;",
        "align-items: flex-start;",
        "font-style: italic;",
        "line-height: .95;",
        '"Saira"',
    )
    declares(
        rules,
        ".wordmark-agent",
        "font-weight: 500;",
        "letter-spacing: .04em;",
        "font-size: 13px;",
    )
    declares(
        rules,
        ".wordmark-name",
        "font-weight: 800;",
        "letter-spacing: .01em;",
        "font-size: 21px;",
    )
    declares(rules, ".brand svg", "width: 34px;", "height: 34px;")
    declares(rules, ".footer .brand svg", "width: 46px;", "height: 46px;")
    declares(rules, ".footer .wordmark-agent", "font-size: 17px;")
    declares(rules, ".footer .wordmark-name", "font-size: 28px;")
    declares(phone, ".nav .brand svg", "width: 32px;", "height: 32px;")
    declares(phone, ".nav .wordmark-agent", "font-size: 12px;")
    declares(phone, ".nav .wordmark-name", "font-size: 19px;")
    # AGENT is 0.6 x PADDOCK at every size, within a pixel.
    for agent, name in ((13, 21), (17, 28), (12, 19)):
        assert abs(agent - name * 0.6) < 1
    # Both lines inherit the brand text colour (ink in the header and the light footer).
    for selector, body in rules.items():
        if "wordmark" in selector:
            assert "color" not in body, selector
            assert not re.search(r"--(muted|tower-mute|ink-2)", body), selector
    declares(rules, ".brand", "color: var(--ink);")
    declares(rules, ".footer .brand", "color: var(--ink);")
    page = build_site.build(FIXTURE)["index.html"]
    assert "family=Saira:ital,wght@1,500;1,800&amp;" in page
    assert page.count("fonts.googleapis.com/css2?") == 1


def _meta(page: str) -> list[tuple[str, str]]:
    head = page.split("<head>", 1)[1].split("</head>", 1)[0]
    return [
        (attrs.get("property") or attrs.get("name"), attrs["content"])
        for tag, attrs in Elements(head).items
        if tag == "meta"
        and ("property" in attrs or "name" in attrs)
        and attrs.get("name") != "viewport"
    ]


def test_every_page_carries_the_social_card_meta():
    files = build_site.build(FIXTURE)
    pages = [name for name in files if name.endswith(".html")]
    route_urls = {route.file: route.url for route in build_site.ROUTES}
    urls = set()
    for name in pages:
        page = files[name]
        meta = _meta(page)
        tags = dict(meta)
        assert len(tags) == len(meta), name
        title = html.unescape(re.search(r"<title>(.*?)</title>", page)[1])
        url = route_urls.get(name, "https://agentpaddock.ai/" + name)
        alt = build_site.CARD_ALT
        assert tags == {
            "paddock-site": "pdw-1",
            "og:type": "website",
            "og:site_name": "Agent Paddock",
            "og:title": title,
            "og:description": build_site.DESCRIPTION,
            "og:url": url,
            "og:image": "https://agentpaddock.ai/social-card.png",
            "og:image:width": "1200",
            "og:image:height": "630",
            "og:image:type": "image/png",
            "og:image:alt": alt,
            "twitter:card": "summary_large_image",
            "twitter:title": title,
            "twitter:description": build_site.DESCRIPTION,
            "twitter:image": "https://agentpaddock.ai/social-card.png",
            "twitter:image:alt": alt,
        }, name
        for value in tags.values():
            if "://" in value:
                assert value.startswith("https://agentpaddock.ai/"), (name, value)
        urls.add(tags["og:url"])
        # The tags sit in the head, after the title and before the Tag Manager.
        head = page.split("</head>", 1)[0]
        assert head.index("<title>") < head.index('property="og:type"')
        assert head.index('name="twitter:image:alt"') < head.index("<script>")
    assert len(urls) == len(pages)
    assert any(name.startswith("board-") for name in pages)


def test_social_card_png_is_written_at_card_size_and_deterministically(tmp_path):
    outs = [tmp_path / "first", tmp_path / "second"]
    for out in outs:
        assert build_site.main(["--results", str(FIXTURE), "--out", str(out)]) == 0
    data = (outs[0] / "social-card.png").read_bytes()
    assert data == build_site.CARD_PNG.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR"
    assert struct.unpack(">II", data[16:24]) == (1200, 630)
    first = sorted(
        path.relative_to(outs[0]).as_posix()
        for path in outs[0].rglob("*")
        if path.is_file()
    )
    assert first == sorted(
        path.relative_to(outs[1]).as_posix()
        for path in outs[1].rglob("*")
        if path.is_file()
    )
    for name in first:
        assert (outs[0] / name).read_bytes() == (outs[1] / name).read_bytes(), name


def test_committed_social_card_matches_its_source():
    assert build_site.card_problem(build_site.CARD_PNG.read_bytes()) == ""


@pytest.mark.parametrize("check", [False, True])
def test_missing_card_reports_how_to_render_it(tmp_path, capsys, synthetic_card, check):
    build_site.CARD_PNG.unlink()
    argv = ["--results", str(FIXTURE), "--out", str(tmp_path / "site")]
    assert build_site.main([*argv, *(["--check"] if check else [])]) == 1
    assert capsys.readouterr().err == (
        "social-card.png is missing; run python3 scripts/render_social_card.py\n"
    )
    assert not (tmp_path / "site").exists()


@pytest.mark.parametrize("length", range(8, 16))
def test_truncated_png_header_is_reported_as_invalid(length):
    png = build_site.PNG_SIGNATURE + b"\0" * (length - 8)
    assert build_site.card_problem(png) == "social-card.png is not a PNG"


def test_check_reports_a_card_rendered_from_another_source(
    tmp_path, capsys, monkeypatch, synthetic_card
):
    out = tmp_path / "site"
    argv = ["--results", str(FIXTURE), "--out", str(out)]
    assert build_site.main(argv) == 0
    assert "warning" not in capsys.readouterr().err
    assert build_site.main([*argv, "--check"]) == 0
    capsys.readouterr()
    template = synthetic_card / "social_card.html"
    template.write_text(SYNTHETIC_CARD.replace("synthetic", "edited"), "utf-8")
    assert build_site.main([*argv, "--check"]) == 1
    err = capsys.readouterr().err
    assert "social-card.png was rendered from a different card source" in err
    assert "scripts/render_social_card.py" in err
    # Re-stamping the PNG for the edited source makes the card current again.
    png = synthetic_card / "social-card.png"
    source_hash = build_site.card_source_hash(build_site.card_source())
    png.write_bytes(
        build_site.stamp_png(png.read_bytes(), build_site.CARD_KEY, source_hash)
    )
    assert build_site.main(argv) == 0
    assert build_site.main([*argv, "--check"]) == 0
    # The mark is part of the card source: changing it stales the card too.
    monkeypatch.setattr(build_site, "MARK", "<rect/>")
    assert build_site.main([*argv, "--check"]) == 1
    assert "different card source" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("png", "problem"),
    [
        (b"not a png", "social-card.png is not a PNG"),
        (_png(600, 315), "social-card.png is 600x315, not 1200x630"),
        (_png(1200, 630), "social-card.png was rendered from a different card source"),
    ],
)
def test_check_names_the_card_problem(tmp_path, capsys, synthetic_card, png, problem):
    out = tmp_path / "site"
    argv = ["--results", str(FIXTURE), "--out", str(out)]
    assert build_site.main(argv) == 0
    (synthetic_card / "social-card.png").write_bytes(png)
    assert build_site.main(argv) == 0
    assert problem in capsys.readouterr().err
    assert build_site.main([*argv, "--check"]) == 1
    assert problem in capsys.readouterr().err


def test_stamp_replaces_the_card_hash_and_keeps_the_image():
    blank = _png(1200, 630)
    once = build_site.stamp_png(blank, build_site.CARD_KEY, "a" * 64)
    twice = build_site.stamp_png(once, build_site.CARD_KEY, "b" * 64)
    assert build_site.png_text(twice) == {build_site.CARD_KEY: "b" * 64}
    assert [kind for kind, _ in build_site.png_chunks(twice)] == [
        b"IHDR",
        b"tEXt",
        b"IDAT",
        b"IEND",
    ]
    assert build_site.png_size(twice) == (1200, 630)
    assert (
        twice.replace(twice[33 : 33 + 12 + len(build_site.CARD_KEY) + 65], b"") == blank
    )


@pytest.mark.parametrize(
    "override", ["missing-browser", "", "not-executable", "directory"]
)
def test_invalid_chrome_override_never_falls_back(tmp_path, monkeypatch, override):
    browser = tmp_path / "browser"
    browser.write_text("#!/bin/sh\n", encoding="utf-8")
    browser.chmod(0o755)
    (tmp_path / "not-executable").touch()
    (tmp_path / "directory").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("CHROME", override)
    monkeypatch.setattr(render_social_card, "CANDIDATES", (str(browser),))
    with pytest.raises(SystemExit, match="CHROME does not name an executable browser"):
        render_social_card.find_chrome()


@pytest.mark.parametrize("mode", ["path", "command", "automatic"])
def test_chrome_discovery_accepts_executables(tmp_path, monkeypatch, mode):
    browser = tmp_path / "browser"
    browser.write_text("#!/bin/sh\n", encoding="utf-8")
    browser.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(render_social_card, "CANDIDATES", ("browser",))
    if mode == "automatic":
        monkeypatch.delenv("CHROME", raising=False)
    else:
        monkeypatch.setenv("CHROME", str(browser) if mode == "path" else "browser")
    assert render_social_card.find_chrome() == str(browser)


@pytest.mark.parametrize("returncode", [0, 17])
def test_render_failure_includes_bounded_browser_diagnostics(monkeypatch, returncode):
    popen = subprocess.Popen

    def failing_browser(command, **kwargs):
        return popen(
            [
                sys.executable,
                "-c",
                "import sys; sys.stderr.write('x' * 131072 + '\\nlaunch failed\\n'); "
                f"sys.exit({returncode})",
            ],
            **kwargs,
        )

    monkeypatch.setattr(render_social_card.subprocess, "Popen", failing_browser)
    with pytest.raises(SystemExit) as error:
        render_social_card.render("<p>card</p>", "browser", timeout=5)
    message = str(error.value)
    assert f"Chrome exited ({returncode}) without a complete screenshot" in message
    assert message.endswith("launch failed")
    assert len(message) < 8300


class Text(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.skip = 0
        self.text = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("style", "script", "title")

    def handle_endtag(self, tag):
        self.skip -= tag in ("style", "script", "title")

    def handle_data(self, data):
        if not self.skip:
            self.text.append(data)


def test_card_template_holds_the_stacked_lockup_and_no_data(monkeypatch):
    monkeypatch.setattr(build_site, "CARD_TEMPLATE", CARD_TEMPLATE)
    source = build_site.card_source()
    template = CARD_TEMPLATE.read_text(encoding="utf-8")
    # The mark comes from the site's one MARK, never a copy in the template.
    assert template.count(build_site.CARD_MARK_SLOT) == 1
    assert "translate(9 0) skewX(-10)" not in template
    assert source.count(build_site.MARK) == 1
    assert '<svg viewBox="0 0 100 100" aria-hidden="true">' + build_site.MARK in source
    assert (
        '<div class="wordmark"><span class="wordmark-agent">AGENT</span>'
        '<span class="wordmark-name">PADDOCK</span></div>' in source
    )
    css = " ".join(source.split("<style>", 1)[1].split("</style>", 1)[0].split())
    for declaration in (
        ".lockup svg { width: 176px; height: 176px;",
        ".wordmark-agent { font-weight: 500; font-size: 60px;",
        ".wordmark-name { font-weight: 800; font-size: 100px;",
        'font-family: "Saira", sans-serif; font-style: italic; color: #FFFFFF;',
        'font-family: "JetBrains Mono", monospace;',
        "background: #0E1116;",
        "width: 1200px; height: 630px;",
    ):
        assert declaration in css, declaration
    text = " ".join(" ".join(Text(source).text).split())
    assert "An open leaderboard for coding agents" in text
    assert (
        "Model × harness on real repository tasks, graded by a checker the agent "
        "never sees." in text
    )
    assert "agentpaddock.ai" in text
    # Decoration, not data: the tower positions are the only digits on the card.
    assert re.findall(r"\d", text) == ["1", "2", "3", "4", "5"]


# ---------- PDW-02: the shared layout and the page registry ----------

from paddock_site import glyphs as site_glyphs  # noqa: E402
from paddock_site import routes as site_routes  # noqa: E402

WEB_DESIGN = Path(__file__).resolve().parents[1] / "design" / "web"
PUBLISHED_GLYPHS = set(site_glyphs.published_ids())


def _html_pages(files):
    return {name: page for name, page in files.items() if name.endswith(".html")}


def _between(page: str, start: str, end: str) -> str:
    assert page.count(start) == 1, start
    return page.split(start, 1)[1].split(end, 1)[0]


@pytest.mark.parametrize(
    ("active", "header_marks"),
    [
        ("leaderboard.html", 0),
        ("learn/index.html", 2),
        ("contact/index.html", 1),
        ("methodology.html", 0),
    ],
)
@pytest.mark.parametrize(
    "filename", ["board-example.html", "boards/example/index.html"]
)
def test_document_uses_output_path_for_links_and_active_route_for_marks(
    active, header_marks, filename
):
    page = build_site.document("Example", active, "<h1>Example</h1>", filename=filename)
    root = "../" * filename.count("/")
    for asset in ("paddock.css", "paddock.js", "favicon.svg"):
        assert f'"{root}{asset}"' in page
    assert f'property="og:url" content="{build_site.SITE_URL}{filename}"' in page
    header = _between(page, '<header class="nav">', "</header>")
    footer = _between(page, '<footer class="footer">', "</footer>")
    assert {r.file for r in build_site.ROUTES} <= _local_links(filename, footer)
    for section, count in ((header, header_marks), (footer, 1)):
        assert f'class="brand" href="{root}index.html"' in section
        marked = re.findall(r'<a href="([^"]+)" aria-current="page"', section)
        assert marked == [root + active] * count


def test_sprite_reads_and_parses_each_path_once_and_returns_independent_lists(
    tmp_path, monkeypatch
):
    paths = [tmp_path / "first.svg", tmp_path / "second.svg"]
    for path, glyph_id in zip(paths, ("first", "second")):
        path.write_text(
            f'<svg><symbol id="{glyph_id}"></symbol></svg>', encoding="utf-8"
        )
    reads = []
    read_text = Path.read_text

    def counted_read(path, *args, **kwargs):
        reads.append(path)
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counted_read)
    for path, glyph_id in zip(paths, ("first", "second")):
        first = site_glyphs.sprite(path=path)
        symbols = site_glyphs.published_symbols(path)
        symbols.clear()
        assert site_glyphs.sprite(path=path) == first
        assert site_glyphs.published_ids(path) == [glyph_id]
        assert reads.count(path) == 1


def test_documented_navigation_order_matches_registry():
    readme = (Path(__file__).resolve().parents[1] / "design/web/README.md").read_text(
        encoding="utf-8"
    )
    documented = []
    for line in readme.splitlines():
        cells = [cell.strip().strip("`") for cell in line.split("|")]
        if len(cells) == 8 and cells[3].lower() == "bar":
            documented.append(cells[1])
    expected = [
        "/" + route.path
        for route in site_routes.nav_routes(build_site.ROUTES, site_routes.BAR)
    ]
    assert documented == expected


def test_every_registered_route_builds_into_the_output(tmp_path):
    out = tmp_path / "site"
    assert build_site.main(["--results", str(FIXTURE), "--out", str(out)]) == 0
    assert (
        build_site.main(["--results", str(FIXTURE), "--out", str(out), "--check"]) == 0
    )
    for route in build_site.ROUTES:
        path = out / route.file
        assert path.is_file(), route.path
        page = path.read_text(encoding="utf-8")
        # Today's board pages keep the titles their builders give them.
        if route.builder is None:
            assert f"<title>{html.escape(route.title)} · Agent Paddock</title>" in page
    # The registry names each route once, by path and by output file.
    assert len({r.path for r in build_site.ROUTES}) == len(build_site.ROUTES)
    assert len({r.file for r in build_site.ROUTES}) == len(build_site.ROUTES)


def test_data_page_builders_follow_the_registry_interface():
    files = build_site.build(FIXTURE)
    inputs = site_routes.Build(
        None,
        {
            name: json.loads(text)
            for name, text in files.items()
            if name.startswith("data/")
        },
        build_site.ROUTES,
    )
    for route in build_site.ROUTES:
        if route.path in build_site.DATA_PAGES:
            assert route.builder(inputs) == files[route.file]


def test_every_page_carries_the_site_marker_once_in_its_head():
    for name, page in _html_pages(build_site.build(FIXTURE)).items():
        head = page.split("<head>", 1)[1].split("</head>", 1)[0]
        assert head.count('<meta name="paddock-site" content="pdw-1">') == 1, name
        assert page.count('name="paddock-site"') == 1, name


def test_every_page_has_the_nav_the_menu_panel_and_the_footer():
    routes = build_site.ROUTES
    bar = site_routes.nav_routes(routes, site_routes.BAR)
    menu = site_routes.nav_routes(routes, site_routes.BAR, site_routes.PANEL)
    assert [r.label for r in bar] == [
        "Learn",
        "Races",
        "Standings",
        "Garage",
        "Pit wall",
    ]
    assert [r.label for r in menu] == [
        "Learn",
        "Races",
        "Standings",
        "Garage",
        "Pit wall",
        "Community",
        "Drivers",
        "An entry's season",
        "Rulebook",
        "Dictionary",
        "Race it yourself",
        "Contact and about",
    ]
    for name, page in _html_pages(build_site.build(FIXTURE)).items():
        header = _between(page, '<header class="nav">', "</header>")
        wide = _between(header, '<nav class="nav-wide" aria-label="Main">', "</nav>")
        panel = _between(
            header,
            '<nav class="nav-panel" id="site-menu" aria-label="Menu" hidden>',
            "</nav>",
        )
        footer = _between(page, '<footer class="footer">', "</footer>")
        assert _local_links(name, wide) == {r.file for r in bar}, name
        assert _local_links(name, panel) == {r.file for r in menu}, name
        # The panel draws one glyph per item.
        assert panel.count("<use href=") == len(menu), name
        # The menu button controls the panel and starts closed; it draws both strokes.
        button = _between(
            header, '<button type="button" class="nav-burger"', "</button>"
        )
        assert (
            'aria-expanded="false"' in button and 'aria-controls="site-menu"' in button
        )
        assert layout.MENU_STROKES in button and layout.CLOSE_STROKES in button
        # Without JavaScript the footer still reaches every page.
        assert {r.file for r in routes} <= _local_links(name, footer), name
        assert (
            layout.FOOTER_DISCLAIMER in footer and layout.FOOTER_INDEPENDENCE in footer
        )
        # The current page is marked in the bar and the panel when it is in them.
        for route in menu:
            mark = f'href="{layout.href(route.file, name)}" aria-current="page"'
            expected = 1 if route.file == name else 0
            assert panel.count(mark) == expected, (name, route.path)
            if route in bar:
                assert wide.count(mark) == expected, (name, route.path)


def test_every_nav_glyph_is_a_published_symbol():
    for route in site_routes.nav_routes(
        build_site.ROUTES, site_routes.BAR, site_routes.PANEL
    ):
        assert route.nav_glyph in PUBLISHED_GLYPHS, route.path
    expected = {
        "learn/": "track-map",
        "races/": "race-calendar",
        "standings/": "timing-tower",
        "garage/": "setup-sheet",
        "pit-wall/": "pit-wall",
        "community/": "entry",
        "drivers/": "driver",
        "entries/": "podium",
        "rulebook/": "rulebook",
        "dictionary/": "briefing",
        "race-it-yourself/": "pit-lane",
        "contact/": "pit-board",
    }
    assert {r.path: r.nav_glyph for r in build_site.ROUTES if r.nav_glyph} == expected


def test_every_page_inlines_the_sprite_exactly_once_and_uses_only_its_symbols():
    published = site_glyphs.published_symbols()
    for name, page in _html_pages(build_site.build(FIXTURE)).items():
        assert page.count('<svg class="symbols"') == 1, name
        sprite = _between(page, '<svg class="symbols"', "</svg>")
        assert all(page.count(symbol) == 1 for symbol in published), name
        ids = re.findall(r'<symbol id="([^"]+)"', page)
        assert len(ids) == len(set(ids)), name
        uses = set(re.findall(r'<use href="#([^"]+)"', page))
        assert uses <= set(ids), (name, uses - set(ids))
        assert "<symbol" not in page.replace(sprite, ""), name


def test_the_stylesheet_carries_the_design_tokens_once_and_pages_none():
    files = build_site.build(FIXTURE)
    css = files["paddock.css"]
    tokens = (Path(__file__).resolve().parents[1] / "design" / "tokens.css").read_text(
        encoding="utf-8"
    )
    assert css.startswith(tokens) and css.count(tokens) == 1
    # One definition of each token: the page styles carry no copy of their own.
    assert css.count("--paper: #FFFFFF;") == 1
    for name, page in _html_pages(files).items():
        assert page.count("paddock.css") == 1, name
        assert "--paper:" not in page, name


def test_registry_rejects_a_builder_for_an_unregistered_route():
    with pytest.raises(KeyError, match="unregistered"):
        site_routes.registry({"nowhere/": lambda results: ""})
    replaced = site_routes.registry({"learn/": lambda results: "built"})
    learn = next(r for r in replaced if r.path == "learn/")
    assert learn.builder(None) == "built" and learn.file == "learn/index.html"
    assert all(r.builder is None for r in replaced if r.path != "learn/")


def test_placeholders_carry_no_numbers_and_link_home():
    files = build_site.build(FIXTURE)
    for route in build_site.ROUTES:
        if route.builder is not None:
            continue
        page = files[route.file]
        main = _between(page, '<main class="wrap">', "</main>")
        text = " ".join(" ".join(Text(main).text).split())
        assert not re.search(r"\d", text), (route.path, text)
        assert build_site.LEADERBOARD in _local_links(route.file, main), route.path
        assert f"<h1>{html.escape(route.title)}</h1>" in main


@pytest.mark.parametrize(
    ("race_type", "mark", "red"),
    [
        ("coding", "coding-worker", False),
        ("fix", "diff", False),
        ("hard-fix", "ci-failed", True),
        ("review", "review", False),
        ("hard-review", "red-team", True),
        ("docs", "documents", False),
        ("rca", "search", False),
    ],
)
def test_race_type_roundel(race_type, mark, red):
    roundel = site_glyphs.roundel(race_type)
    assert '<use href="#roundel"/>' in roundel and f'<use href="#{mark}"/>' in roundel
    assert ("roundel-red" in roundel) is red
    label = site_glyphs.RACE_TYPES[race_type][0]
    assert f'role="img" aria-label="{label}"' in roundel
    assert 'aria-hidden="true"' in site_glyphs.roundel(race_type, labelled=False)
    sprite = layout.sprite()
    symbol = re.search(rf'<symbol id="{mark}"[^>]*>(.*?)</symbol>', sprite)
    assert symbol, mark
    assert ("--pdk-red" in symbol[1]) is red
    # The frame is the published roundel glyph; the marks are not published ones.
    assert "roundel" in PUBLISHED_GLYPHS and mark not in PUBLISHED_GLYPHS


def test_menu_script_toggles_the_panel_and_ships_once():
    files = build_site.build(FIXTURE)
    script = files["paddock.js"]
    for needle in ("aria-expanded", "site-menu", "Escape", "(min-width: 720px)"):
        assert needle in script
    css = files["paddock.css"]
    assert "@media (min-width: 720px)" in layout.CSS
    assert ".nav-burger[hidden], .nav-panel[hidden] { display: none; }" in css


def test_design_reference_is_committed_and_never_shipped():
    readme = (WEB_DESIGN / "README.md").read_text(encoding="utf-8")
    prototypes = sorted(path.name for path in WEB_DESIGN.glob("*.dc.html"))
    assert prototypes and "Main.dc.html" in prototypes
    for prototype in prototypes:
        assert f"`{prototype.removesuffix('.dc.html')}" in readme, prototype
    assert (WEB_DESIGN / "data" / "live.example.json").is_file()
    route_map = readme.split("## Route map in the site generator", 1)[1]
    for route in build_site.ROUTES:
        assert f"| `/{route.path}` | `{route.file}` |" in route_map, route.path
        if route.nav_glyph:
            assert f"`{route.nav_glyph}`" in route_map, route.path
    for name, content in build_site.build(FIXTURE).items():
        assert not name.endswith(".dc.html"), name
        if isinstance(content, str):
            assert ".dc.html" not in content and "support.js" not in content, name
            assert "DCLogic" not in content, name


# ---------------------------------------------------------------- site data (PDW-03)
#
# A small synthetic results tree: a paddock bench document (trusted by default),
# a fork document (self-reported by default) and four local tasks. The golden
# files under tests/fixtures/site-data/ are its whole data output; regenerate
# them after an intended change with PADDOCK_WRITE_SITE_GOLDEN=1.

SITE_GOLDEN = Path(__file__).resolve().parent / "fixtures" / "site-data"
SENTINELS = (
    "COUNT_CHECK_SENTINEL",
    "COUNT_LABEL_SENTINEL",
    "HIDDEN_CHECK_SENTINEL",
    "HIDDEN_LABEL_SENTINEL",
    "FACT_SENTINEL",
    "FACT_LABEL_SENTINEL",
    "UNLISTED_SENTINEL",
)
BENCH = "2026-01-05-bench.json"
FORK = "2026-01-06-fork.json"
REVIEW_CARD = """name = "Alpha circuit"
pitch = "Review a proposed change."
challenge = "hard-review"
infographic = "hard-review"

[[checkpoints]]
check = "read_files"
label = "Read the code"
disclose = "label"

[[checkpoints]]
check = "COUNT_CHECK_SENTINEL"
label = "COUNT_LABEL_SENTINEL"
disclose = "count"

[[checkpoints]]
check = "fact:FACT_SENTINEL"
label = "FACT_LABEL_SENTINEL"
disclose = "label"

[[checkpoints]]
check = "verdict_right"
label = "Right verdict"
disclose = "label"

[[checkpoints]]
check = "HIDDEN_CHECK_SENTINEL"
label = "HIDDEN_LABEL_SENTINEL"
disclose = "hidden"
"""


#: The rest of the review race's task.toml: enough for track-facts to stage it.
ALPHA_TASK = """
[dispatch]
prompt = "prompt.md"

[[stages]]
run = "stage.sh"

[result_schema]
verdict = { type = "string" }

[verifier]
entrypoint = "verifier.py"
"""
#: Each synthetic task's public prompt. The docs prompt's first paragraph runs
#: past the excerpt's word limit.
PROMPTS = {
    "hard-review-alpha": "# Review the alpha change\n\n"
    "Read change.diff and pr.md before you judge the change.\n\n"
    "Write bench-result.json with your findings.\n",
    "docs-beta": "Bring the guide up to date. "
    + " ".join(f"word{index}" for index in range(70))
    + "\n\nDOCS_SECOND_PARAGRAPH stays out of an excerpt.\n",
    "fix-gamma": "Fix the gamma bug.\n",
    "coding-old": "Solve the old race.\n",
}


def _checks(**failed: bool) -> list[dict]:
    names = {
        "read": "read_files",
        "count": "COUNT_CHECK_SENTINEL",
        "fact": "fact:FACT_SENTINEL",
        "verdict": "verdict_right",
        "hidden": "HIDDEN_CHECK_SENTINEL",
    }
    checks = [
        {"name": name, "ok": not failed.get(short, False), "required": True}
        for short, name in names.items()
    ]
    return checks + [{"name": "UNLISTED_SENTINEL", "ok": False, "required": False}]


def _site_tree(tmp_path: Path, trust: dict | None = None) -> Path:
    """Write the synthetic tree; returns its results directory."""
    results = tmp_path / "results"
    shutil.copytree(FIXTURE, results)
    (results / "2026-01-03-fixture-run.json").unlink()
    raw = json.loads((results / "prices" / "2026-01-02.json").read_text())
    table = lb.PriceTable(raw["date"], raw["models"], raw["note"])
    runner = lb.PADDOCK_BENCH_RUNNER
    configs = {
        name: {"harness": name, "runner": runner}
        for name in ("alpha-cli", "beta-cli", "gamma-cli")
    }
    hashes = {name: lb.config_hash(descriptor) for name, descriptor in configs.items()}
    identities = {
        "A": ("alpha-cli", "acme/coder-large", "high"),
        "C": ("alpha-cli", "acme/coder-large", "low"),
        "D": ("beta-cli", "acme/coder-large", "high"),
        "B": ("beta-cli", "bolt/coder-small", None),
        "F": ("alpha-cli", "local/coder-tiny", None),
        "E": ("gamma-cli", "bolt/coder-small", "max"),
    }
    counter = iter(range(1, 1000))

    def record(who, task, suite, version, verdict, attempt, wall, checks=None, **extra):
        harness, provider, reasoning = identities[who]
        tokens = {"input": 1000, "cache": 4000, "output": 100 * attempt}
        row = {
            "run_id": f"synthetic-{next(counter):03d}",
            "suite": suite,
            "task": task,
            "task_version": version,
            "attempt": attempt,
            "harness": {
                "name": harness,
                "version": None,
                "config_hash": hashes[harness],
            },
            "model": {"provider_id": provider, "reasoning": reasoning},
            "verdict": verdict,
            "score": None,
            "tokens": tokens,
            "wall_seconds": wall,
            "paddock_commit": None,
            "excludedBecause": None,
            "cost": lb.price_cost(tokens, provider, table),
        }
        if checks is not None:
            row["checks"] = checks
        row.update(extra)
        return row

    review = ("hard-review-alpha", "hard-review", 2)
    docs = ("docs-beta", "docs", 1)
    bench = [
        record("A", *review, "passed", 1, 100.0, _checks()),
        record("A", *review, "passed", 2, 120.0, _checks()),
        record("A", *review, "failed", 3, 90.0, _checks(read=True)),
        record("A", *review, "error", 4, None, excludedBecause="infra:error"),
        record("D", *review, "passed", 1, 80.0, _checks()),
        record("D", *review, "failed", 2, 85.0, _checks(verdict=True)),
        record("D", *review, "passed", 3, 70.0),
        record("B", *review, "failed", 1, 200.0, _checks(read=True)),
        record("B", *review, "passed", 2, 210.0, _checks()),
        record("B", *review, "passed", 3, 190.0, _checks()),
        record("C", *review, "failed", 1, 300.0, _checks(hidden=True)),
        record("C", *review, "failed", 2, 310.0, _checks(count=True)),
        record("C", *review, "failed", 3, 320.0, _checks()),
        record("F", *review, "failed", 1, 400.0, _checks(fact=True)),
        record("F", *review, "passed", 2, 410.0, _checks()),
        record("A", *docs, "passed", 1, 60.0),
        record("A", *docs, "passed", 2, 61.0),
        record("A", *docs, "failed", 3, 62.0),
        record("D", *docs, "passed", 1, 50.0),
        record("D", *docs, "failed", 2, 51.0),
        record("D", *docs, "passed", 3, 52.0),
        # Out of attempt order on purpose: the first result is attempt 1.
        record("B", *docs, "failed", 2, 40.0),
        record("B", *docs, "passed", 1, 41.0),
        record("B", *docs, "failed", 3, 42.0),
        record("C", *docs, "failed", 1, 30.0),
        record("C", *docs, "passed", 2, 31.0),
        record("C", *docs, "passed", 3, 32.0),
        record("A", "fix-gamma", "fix", 1, "passed", 1, 20.0),
        record("B", "fix-gamma", "fix", 1, "failed", 1, 21.0),
        record("C", "fix-gamma", "fix", 1, "passed", 1, None),
        # Published races below the calendar threshold, without matching local files.
        record("A", "coding-old", "coding", 1, "passed", 1, 10.0),
        record("A", "coding-elsewhere", "coding", 1, "passed", 1, 10.0),
    ]
    fork = [
        record("E", *review, "passed", 1, 10.0, _checks()),
        record("E", *docs, "passed", 1, 10.0),
    ]

    def document(name, records, **source):
        date, doc_id = name[:10], name[11:].removesuffix(".json")
        used = {row["harness"]["name"] for row in records}
        lb.write_document(
            results / name,
            {
                "schema": lb.SCHEMA,
                "id": doc_id,
                "date": date,
                "source": {
                    "description": "Synthetic site-data fixture.",
                    "evidence": "tests/test_build_site.py",
                    **source,
                },
                "price_table": "2026-01-02",
                "harness_configs": {
                    hashes[name]: configs[name] for name in sorted(used)
                },
                "records": records,
            },
        )

    document(BENCH, bench, kind="import")
    document(
        FORK,
        fork,
        kind="import",
        fork={
            "repository": "https://example.com/community/paddock",
            "commit": "a" * 40,
        },
    )
    if trust is not None:
        (results / "meta" / "trust.json").write_text(
            json.dumps({"schema": "paddock-trust/v1", "documents": trust})
        )
    tasks = tmp_path / "tasks"
    for task_id, suite, version, title, card in (
        ("hard-review-alpha", "hard-review", 2, "Synthetic review race", REVIEW_CARD),
        ("docs-beta", "docs", 1, "Synthetic docs race", None),
        ("fix-gamma", "fix", 1, "Synthetic fix race", None),
        ("coding-old", "coding", 2, "Synthetic bumped race", None),
    ):
        (tasks / task_id).mkdir(parents=True)
        (tasks / task_id / "task.toml").write_text(
            f'id = "{task_id}"\ntask_version = {version}\n'
            f'title = "{title}"\nsuite = "{suite}"\n'
            + (ALPHA_TASK if task_id == "hard-review-alpha" else "")
        )
        (tasks / task_id / "prompt.md").write_text(PROMPTS[task_id])
        if card:
            (tasks / task_id / "track.toml").write_text(card)
    # The review race is a whole task, so track-facts stages it: two files.
    alpha = tasks / "hard-review-alpha"
    (alpha / "stage.sh").write_text(
        "set -eu\nprintf 'one\\ntwo\\nthree\\n' > \"$1/change.diff\"\n"
        "printf 'notes\\n' > \"$1/pr.md\"\n"
    )
    (alpha / "verifier.py").write_text("# synthetic\n")
    for directory in ("expected", "hidden"):
        (alpha / directory).mkdir()
        (alpha / directory / "answer.txt").write_text("ANSWER_SENTINEL\n")
    return results


def _site_files(results: Path) -> dict[str, str]:
    return site_data.build(lb.load_results(results), results.parent / "tasks")


def _site_json(files: dict[str, str], name: str):
    return json.loads(files[f"data/{name}"])


def test_site_data_matches_the_golden_file_per_schema(tmp_path, monkeypatch):
    files = _site_files(_site_tree(tmp_path))
    if os.environ.get("PADDOCK_WRITE_SITE_GOLDEN") == "1":
        shutil.rmtree(SITE_GOLDEN, ignore_errors=True)
        for name, text in files.items():
            path = SITE_GOLDEN / name.removeprefix("data/")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    golden = {
        "data/" + path.relative_to(SITE_GOLDEN).as_posix(): path.read_text("utf-8")
        for path in sorted(SITE_GOLDEN.rglob("*.json"))
    }
    assert files == golden
    schemas = {
        _site_json(files, name.removeprefix("data/"))["schema"] for name in files
    }
    assert schemas == set(site_data.SCHEMAS.values())
    for name, text in files.items():
        value = json.loads(text)
        assert {"schema", "generatedAt", "basis"} <= set(value), name
        assert value["generatedAt"] == (
            "2026-01-06" if name == "data/community.json" else "2026-01-05"
        ), name
    # The same tree elsewhere builds the same bytes.
    assert _site_files(_site_tree(tmp_path / "again")) == files


def test_site_data_counts_only_trusted_documents(tmp_path):
    files = _site_files(_site_tree(tmp_path))
    community = _site_json(files, "community.json")
    by_document = {row["document"] + ".json": row for row in community["documents"]}
    assert by_document[BENCH]["trust"] == "paddock-run"
    assert by_document[BENCH]["trustOrigin"] == "paddock-bench"
    assert by_document[FORK]["trust"] == "self-reported"
    assert by_document[FORK]["counted"] is False
    listed = {(row["car"], row["trust"]) for row in community["entries"]}
    assert ("gamma-cli", "self-reported") in listed
    assert ("alpha-cli", "paddock-run") in listed
    for name, text in files.items():
        if name != "data/community.json":
            assert "gamma-cli" not in text, name
            assert FORK.removesuffix(".json") not in text, name
    standings = _site_json(files, "standings.json")
    assert standings["state"] == "live"
    assert standings["basis"]["documents"] == [BENCH.removesuffix(".json")]
    # A maintainer sign-off elevates the fork; it then counts in standings.
    signed = {
        "level": "reproduced",
        "evidence": ["https://example.com/evidence"],
        "sign_off": "maintainer",
    }
    elevated = _site_files(_site_tree(tmp_path / "signed", {FORK: signed}))
    rows = _site_json(elevated, "standings.json")["entries"]
    fork_rows = [row for row in rows if row["car"] == "gamma-cli"]
    assert [row["trust"] for row in fork_rows] == ["reproduced"]
    assert fork_rows[0]["place"] == 1


@pytest.mark.parametrize("copy_record", [dict, deepcopy], ids=["shallow", "deep"])
def test_site_data_resolves_trust_for_copied_first_results(
    tmp_path, monkeypatch, copy_record
):
    signed = {
        "level": "reproduced",
        "evidence": ["https://example.com/evidence"],
        "sign_off": "maintainer",
    }
    results = _site_tree(tmp_path, {FORK: signed})
    expected = _site_files(results)
    first_results = lb.first_results
    monkeypatch.setattr(
        lb,
        "first_results",
        lambda documents: [copy_record(record) for record in first_results(documents)],
    )
    assert _site_files(results) == expected


def test_an_empty_trusted_set_awaits_sign_off_and_never_falls_back(tmp_path):
    demoted = {BENCH: {"level": "self-reported", "evidence": [], "sign_off": None}}
    files = _site_files(_site_tree(tmp_path, demoted))
    standings = _site_json(files, "standings.json")
    assert standings["state"] == "awaiting-trust-sign-off"
    assert standings["generatedAt"] is None
    assert standings["entries"] == [] and standings["partial"] == []
    assert _site_json(files, "races.json")["races"] == []
    drivers = _site_json(files, "drivers.json")
    assert drivers["ladders"] == [] and drivers["sameDriverDifferentCar"] == []
    assert not [
        name for name in files if name.startswith(("data/races/", "data/entries/"))
    ]
    for name in ("standings.json", "races.json", "drivers.json"):
        assert _site_json(files, name)["state"] == "awaiting-trust-sign-off"
    community = _site_json(files, "community.json")
    assert community["state"] == "live"
    assert {row["trust"] for row in community["documents"]} == {"self-reported"}
    assert community["entries"]
    # The committed fixture's single run document is not the bench: awaiting too.
    fixture = site_data.build(lb.load_results(FIXTURE), FIXTURE.parent / "tasks")
    assert json.loads(fixture["data/standings.json"])["state"] == (
        "awaiting-trust-sign-off"
    )


def test_site_data_discloses_checkpoints_only_as_the_track_card_says(tmp_path):
    results = _site_tree(tmp_path)
    files = _site_files(results)
    for name, text in files.items():
        for sentinel in SENTINELS:
            assert sentinel not in text, (name, sentinel)
        assert "fact:" not in text, name
    race = _site_json(files, "races/hard-review-alpha.json")
    assert race["checkpoints"] == ["Read the code", "Right verdict"]
    # Count checkpoint, docs fact (forced to count) and the unlisted check.
    assert race["moreChecks"] == 3
    # 13 counted runs record checks (one does not; the infra row never counts).
    assert race["funnel"]["all"] == [13, 11, 8, 6]
    assert race["funnel"]["byCar"]["beta-cli"][0] == 5
    assert race["classification"]["retirements"] == {
        "checkpoints": [
            {"checkpoint": 1, "label": "Read the code", "runs": 1},
            {"checkpoint": 2, "label": "Right verdict", "runs": 0},
        ],
        "undisclosed": 2,
        "unclassified": 0,
        "unrecorded": 0,
    }
    assert [row["lapSeconds"] for row in race["classification"]["finishers"]] == [
        80.0,
        100.0,
    ]
    stages = next(
        row
        for row in _site_json(files, "races.json")["races"]
        if row["id"] == "hard-review-alpha"
    )["stages"]
    assert [row["label"] for row in stages["checkpoints"]] == [
        "Read the code",
        "Right verdict",
    ]
    assert stages["moreChecks"] == 3
    # A race whose runs record no checks has no checkpoints at all.
    docs = _site_json(files, "races/docs-beta.json")
    assert docs["checkpoints"] is None and docs["funnel"] is None
    assert docs["classification"]["retirements"] is None
    # Turning the hidden checkpoint into a counted one adds one to the count
    # and names nothing new.
    card = results.parent / "tasks" / "hard-review-alpha" / "track.toml"
    card.write_text(
        card.read_text().replace('disclose = "hidden"', 'disclose = "count"')
    )
    recount = _site_json(_site_files(results), "races/hard-review-alpha.json")
    assert recount["moreChecks"] == 4
    assert recount["checkpoints"] == race["checkpoints"]


def test_site_data_ranges_places_and_ties_equal_leaderboard(tmp_path):
    results = _site_tree(tmp_path)
    files = _site_files(results)
    loaded = lb.load_results(results)
    calendar = {("hard-review", "hard-review-alpha", 2), ("docs", "docs-beta", 1)}
    assert [
        (row["challenge"], row["id"], row["version"])
        for row in json.loads(files["data/races.json"])["races"]
        if row["calendar"]
    ] == sorted(calendar, key=lambda key: key[1])
    grouped: dict = {}
    for record in lb.first_results({BENCH: loaded.documents[BENCH]}):
        if (record["suite"], record["task"], record["task_version"]) in calendar:
            grouped.setdefault(site_data.identity(record), []).append(record)
    expected = [
        {"key": key, **lb.summarize(records)}
        for key, records in grouped.items()
        if len(records) == len(calendar)
    ]
    expected.sort(key=lb.standing_key)
    standings = _site_json(files, "standings.json")["entries"]
    assert [(row["car"], row["driver"], row["map"]) for row in standings] == [
        (key[0], key[2], key[3]) for key in (row["key"] for row in expected)
    ]
    for row, want, (place, tie) in zip(standings, expected, lb.places(expected)):
        assert (row["k"], row["n"], row["rate"]) == (
            want["passed"],
            want["n"],
            want["rate"],
        )
        assert (
            (row["lo"], row["hi"]) == want["ci"] == lb.wilson(want["passed"], want["n"])
        )
        assert (row["place"], row["tie"]) == (place, tie)
        assert row["costPerPass"] == want["cost_per_pass"]["usd"]
    assert [(row["place"], row["tie"]) for row in standings] == [
        (1, True),
        (1, True),
        (3, False),
        (4, False),
    ]
    partial = _site_json(files, "standings.json")["partial"]
    assert [(row["driver"], row["place"]) for row in partial] == [
        ("local/coder-tiny", None)
    ]
    assert partial[0]["costPerPass"] is None
    # Races count every counted run; ladders match leaderboard on the same runs.
    alpha = next(
        row
        for row in _site_json(files, "races.json")["races"]
        if row["id"] == "hard-review-alpha"
    )
    review_runs = [
        record
        for record in loaded.documents[BENCH]["records"]
        if record["task"] == "hard-review-alpha" and lb.included(record)
    ]
    summary = lb.summarize(review_runs)
    assert (alpha["k"], alpha["n"]) == (summary["passed"], summary["n"]) == (7, 14)
    assert alpha["difficulty"] == lb.difficulty(7, 14) == 4
    ladder = _site_json(files, "drivers.json")["ladders"]
    assert [(row["driver"], row["car"]) for row in ladder] == [
        ("acme/coder-large", "alpha-cli")
    ]
    assert [level["map"] for level in ladder[0]["levels"]] == ["low", "high"]
    high = [
        r
        for r in review_runs
        if site_data.identity(r)[0] == "alpha-cli" and r["model"]["reasoning"] == "high"
    ]
    assert ladder[0]["levels"][1]["costPerRun"] == lb.cost_per_run(high)["usd"]
    assert (ladder[0]["levels"][1]["lo"], ladder[0]["levels"][1]["hi"]) == lb.wilson(
        2, 3
    )
    sets = _site_json(files, "drivers.json")["sameDriverDifferentCar"]
    assert [
        (row["driver"], row["map"], [c["car"] for c in row["cars"]]) for row in sets
    ] == [("acme/coder-large", "high", ["alpha-cli", "beta-cli"])]


def test_calendar_keeps_every_candidate_when_no_entry_is_established(tmp_path):
    results = lb.load_results(_site_tree(tmp_path))
    data = site_data.model(results, tmp_path / "tasks")
    candidates = {
        key for key, runs in data.runs.items() if len(runs) >= lb.DIFFICULTY_MIN_RUNS
    }
    assert candidates == {
        ("hard-review", "hard-review-alpha", 2),
        ("docs", "docs-beta", 1),
    }
    assert {race.key for race in data.calendar} == candidates
    assert data.left_off == {}


def test_common_calendar_places_entries_over_the_same_races(tmp_path):
    results = _site_tree(tmp_path)
    loaded = lb.load_results(results)
    document = loaded.documents[BENCH]
    template = next(row for row in document["records"] if row["task"] == "docs-beta")
    config = template["harness"]["config_hash"]
    document["harness_configs"] = {config: document["harness_configs"][config]}
    table = loaded.price_tables[document["price_table"]]
    records = []

    def add(task, who, attempt=1, *, version=1, **changes):
        provider = f"acme/{who}"
        records.append(
            {
                **template,
                "run_id": f"synthetic-calendar-{len(records)}",
                "suite": "coding",
                "task": task,
                "task_version": version,
                "attempt": attempt,
                "model": {**template["model"], "provider_id": provider},
                "cost": lb.price_cost(template["tokens"], provider, table),
                **changes,
            }
        )

    core = [f"coding-common-{index:02}" for index in range(38)]
    established = ("alpha", "beta", "gamma", "delta")
    coverage = dict.fromkeys(core, (*established, "rookie-full", "rookie-partial"))
    coverage.update(
        {
            "coding-boundary": ("alpha", "beta", "gamma", "rookie-full"),
            "coding-newer": ("alpha", "beta", "rookie-partial"),
            "coding-sparse": ("gamma", "delta"),
            "coding-recent": ("alpha", "delta"),
        }
    )
    for task, entries in coverage.items():
        version = 2 if task == "coding-newer" else 1
        for index in range(10):
            add(
                task,
                entries[index % len(entries)],
                index // len(entries) + 1,
                version=version,
            )
    # The older version had full coverage. The new version joins on its own runs.
    for who in established:
        add("coding-newer", who)
    # This entry has 39 candidate first runs. Retrying and running a race below
    # the ten-run minimum can't establish it, and an excluded attempt can't place it.
    for attempt in range(1, 10):
        add("coding-trial", "rookie-partial", attempt)
    add(
        "coding-boundary",
        "rookie-partial",
        verdict="error",
        excludedBecause="infra:error",
    )
    document["records"] = records
    lb.write_document(results / BENCH, document)

    files = build_site.build(results)
    races = _site_json(files, "races.json")
    calendar = {(task, 1) for task in [*core, "coding-boundary"]}
    assert {
        (r["id"], r["version"]) for r in races["races"] if r["calendar"]
    } == calendar
    assert {
        r["id"]: r["establishedCoverage"]
        for r in races["races"]
        if "establishedCoverage" in r
    } == {
        "coding-newer": {"k": 2, "n": 4},
        "coding-sparse": {"k": 2, "n": 4},
        "coding-recent": {"k": 2, "n": 4},
    }

    standings = _site_json(files, "standings.json")
    placed = {row["driver"]: row for row in standings["entries"]}
    assert set(placed) == {"acme/alpha", "acme/beta", "acme/gamma", "acme/rookie-full"}
    assert {row["driver"]: row["place"] for row in standings["partial"]} == {
        "acme/delta": None,
        "acme/rookie-partial": None,
    }
    for row in placed.values():
        entry = _site_json(files, f"entries/{row['id']}.json")
        assert row["n"] == entry["totals"]["n"] == len(calendar)
        assert {
            (race["race"], race["version"])
            for race in entry["races"]
            if race["calendar"]
        } == calendar
        page = files[f"entries/{row['id']}/index.html"]
        assert set(re.findall(r'data-race="([^"]+)"', page)) == {
            task for task, _ in calendar
        }
    alpha = _site_json(files, f"entries/{placed['acme/alpha']['id']}.json")
    assert ("coding-newer", 2, False) in {
        (race["race"], race["version"], race["calendar"]) for race in alpha["races"]
    }
    newer = _site_json(files, "races/coding-newer.json")
    assert (newer["n"], newer["k"], newer["rate"]) == (10, 10, 1.0)
    assert newer["classification"]["starters"] == 3
    assert races["challenges"][0]["n"] == 10 * len(calendar)

    rule = standings["basis"]["calendar"]
    assert "75% of established entries" in rule
    assert "40 or more counted first runs" in rule
    grid = files["races/index.html"]
    assert html.escape(rule) in grid
    assert html.escape(rule) in files["standings/index.html"]
    assert "Newer races not yet run by most of the field" in grid
    assert "2 of 4 established entries" in grid
    assert 'href="coding-newer/index.html"' in grid
    newer_page = files["races/coding-newer/index.html"]
    assert "10 of 10 runs finished" in newer_page
    assert '<a href="../index.html">Back to races</a>' in newer_page
    assert "This race is off the standings calendar." in newer_page
    assert "Each entry's first run of this race. Rank finishers" in newer_page


def test_disjoint_established_entries_leave_the_calendar_empty(tmp_path):
    results = _site_tree(tmp_path)
    document = lb.load_results(results).documents[BENCH]
    templates = {
        site_data.identity(row): row
        for row in document["records"]
        if row["verdict"] == lb.PASSED and lb.included(row)
    }
    cohorts = list(templates.values())[:2]
    document["records"] = [
        dict(
            template,
            run_id=f"split-{cohort}-{race}-{attempt}",
            suite="coding",
            task=f"coding-split-{cohort}-{race:02}",
            task_version=1,
            attempt=attempt,
        )
        for cohort, template in enumerate(cohorts)
        for race in range(site_data.ESTABLISHED_MIN_RUNS)
        for attempt in range(1, lb.DIFFICULTY_MIN_RUNS + 1)
    ]
    configs = document["harness_configs"]
    used = {row["harness"]["config_hash"] for row in cohorts}
    document["harness_configs"] = {key: configs[key] for key in used}
    lb.write_document(results / BENCH, document)

    files = build_site.build(results)
    standings = _site_json(files, "standings.json")
    assert standings["basis"]["calendarRaces"] == 0
    assert standings["entries"] == standings["partial"] == []
    races = _site_json(files, "races.json")["races"]
    assert len(races) == 2 * site_data.ESTABLISHED_MIN_RUNS
    assert all(
        not race["calendar"] and race["establishedCoverage"] == {"k": 1, "n": 2}
        for race in races
    )

    assert "No entry has raced the whole calendar yet" in files["standings/index.html"]
    grid = files["races/index.html"]
    assert "No race is on the calendar yet." in grid
    assert "1 of 2 established entries" in grid
    for race in races:
        path = f'{race["id"]}/index.html'
        assert f'href="{path}"' in grid
        page = files[f"races/{path}"]
        assert "This race is off the standings calendar." in page
        assert '<a href="../index.html">Back to races</a>' in page


def test_site_data_entry_lists_every_first_result(tmp_path):
    files = _site_files(_site_tree(tmp_path))
    standings = _site_json(files, "standings.json")
    for row in standings["entries"] + standings["partial"]:
        entry = _site_json(files, f"entries/{row['id']}.json")
        assert entry["totals"] == {"k": row["k"], "n": row["n"], "rate": row["rate"]}
        assert (entry["place"], entry["tie"]) == (row["place"], row["tie"])
    alpha = next(row for row in standings["entries"] if row["car"] == "alpha-cli")
    entry = _site_json(files, f"entries/{alpha['id']}.json")
    assert [(r["race"], r["calendar"], r["passed"]) for r in entry["races"]] == [
        ("coding-elsewhere", False, True),
        ("coding-old", False, True),
        ("docs-beta", True, True),
        ("fix-gamma", False, True),
        ("hard-review-alpha", True, True),
    ]
    assert entry["medianLapSeconds"] == 80.0
    assert entry["fullCalendar"] is True


def test_task_version_bump_keeps_published_calendar_and_places(tmp_path):
    results = _site_tree(tmp_path)
    before = build_site.build(results)
    manifest = tmp_path / "tasks/hard-review-alpha/task.toml"
    manifest.write_text(
        manifest.read_text().replace("task_version = 2", "task_version = 3")
    )
    after = build_site.build(results)
    assert after["data/standings.json"] == before["data/standings.json"]

    def calendar(files):
        return [
            (race["id"], race["version"], race["n"])
            for race in _site_json(files, "races.json")["races"]
            if race["calendar"]
        ]

    assert (
        calendar(after)
        == calendar(before)
        == [
            ("docs-beta", 1, 12),
            ("hard-review-alpha", 2, 14),
        ]
    )
    race_file = "races/hard-review-alpha/index.html"
    assert "Review the alpha change" in before[race_file]
    assert "Review the alpha change" not in after[race_file]
    assert "Read the code" not in after[race_file]
    assert "HIDDEN_CHECK_SENTINEL" not in after[race_file]

    # A newly published task version takes over once it has enough graded runs.
    document = json.loads(lb.read_document_text(results / BENCH))
    document["id"], document["date"] = "later", "2026-01-07"
    document["records"] = [
        {**run, "run_id": f"new-{run['run_id']}", "task_version": 3}
        for run in document["records"]
        if run["task"] == "hard-review-alpha"
    ]
    later = results / "2026-01-07-later.json"
    lb.write_document(
        later,
        {
            **document,
            "records": [
                {**run, "excludedBecause": "infra:version_excluded"}
                for run in document["records"]
            ],
        },
    )
    assert calendar(build_site.build(results)) == calendar(before)
    lb.write_document(later, document)
    with_new_results = build_site.build(results)
    assert calendar(with_new_results) == [
        ("docs-beta", 1, 12),
        ("hard-review-alpha", 3, 14),
    ]
    assert "Review the alpha change" in with_new_results[race_file]


def test_results_as_of_is_visible_on_home_standings_and_boards(tmp_path):
    files = build_site.build(_site_tree(tmp_path))
    date = _site_json(files, "standings.json")["generatedAt"]
    assert date == "2026-01-05"
    for name in ("index.html", "standings/index.html"):
        assert f'Results as of <time datetime="{date}">{date}</time>' in files[name]
    for name in ("leaderboard.html", "board-hard-review-v2.html"):
        assert (
            'Results as of <time datetime="2026-01-06">2026-01-06</time>' in files[name]
        )


@pytest.mark.parametrize(
    ("tag", "kind", "date"),
    [
        ("pre-TOCMARKER-01", "grading", "2026-10-18"),
        ("pre-HRDEFECT-01", "task", "2026-12-12"),
        ("pre-CODEXEFFORT-01", "harness", "2026-10-14"),
        ("pre-UNKNOWN", None, None),
    ],
)
def test_site_excludes_tagged_records_from_board_and_standings(
    tmp_path, tag, kind, date
):
    results = _site_tree(tmp_path)
    shutil.copy(
        lb.DEFAULT_RESULTS / "meta/changelog.json", results / "meta/changelog.json"
    )
    path = results / BENCH
    document = json.loads(lb.read_document_text(path))
    affected = document["records"][0]
    affected["excludedBecause"] = tag
    lb.write_document(path, document)
    if kind is None:
        with pytest.raises(lb.ResultsError, match="neither infra:<reason>"):
            build_site.build(results)
        return

    loaded = lb.load_results(results)
    entry = next(item for item in loaded.changelog if item["excludes"] == tag)
    assert (entry["kind"], entry["date"]) == (kind, date)
    files = build_site.build(results)
    board = files["board-hard-review-v2.html"]
    assert tag in board
    assert tag in files["changelog.html"]
    row = next(
        row
        for row in _site_json(files, "standings.json")["entries"]
        if row["car"] == "alpha-cli" and row["map"] == "high"
    )
    race = _site_json(files, "races/hard-review-alpha.json")
    assert race["n"] == 13
    assert row["k"] == 2  # the next counted attempt supplies the first result


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"verdict": "failed"}, "published verdict passed, export verdict failed"),
        (
            {"excludedBecause": "pre-CODEXEFFORT-01"},
            "published excludedBecause None, export excludedBecause pre-CODEXEFFORT-01",
        ),
        (
            {"windowLimited": True},
            "published windowLimited False, export windowLimited True",
        ),
    ],
)
def test_site_check_detects_grading_drift_even_when_output_is_current(
    tmp_path, capsys, change, message
):
    results = _site_tree(tmp_path)
    bench = results / BENCH
    document = json.loads(lb.read_document_text(bench))
    document["id"] = "eval-bench"
    bench.unlink()
    lb.write_document(results / "2026-01-05-eval-bench.json", document)
    args = ["--results", str(results), "--out", str(tmp_path / "site")]
    assert build_site.main(args) == 0
    source = tmp_path / "incoming.json"
    source.write_text(
        json.dumps(
            {
                "schema": "eval-bench-evidence/v2",
                "generatedAt": "2026-01-07",
                "rows": [
                    {
                        "runId": "synthetic-001",
                        "verdict": "passed",
                        "excludedBecause": None,
                    },
                ],
            }
        )
    )
    check = [*args, "--check", "--reports", str(source)]
    assert build_site.main(check) == 0
    raw = json.loads(source.read_text())
    raw["rows"][0].update(change)
    source.write_text(json.dumps(raw))
    assert build_site.main(check) == 1
    assert message in capsys.readouterr().err


def test_window_limited_attempt_flags_its_board_and_standings_entry(tmp_path):
    results = _site_tree(tmp_path)
    path = results / BENCH
    document = json.loads(lb.read_document_text(path))
    # Flag an entry from a later attempt, even when its first attempt supplies the score.
    document["records"][1]["windowLimited"] = True
    document["records"][3]["windowLimited"] = True  # already excluded as infra
    document["records"][4]["windowLimited"] = False
    lb.write_document(path, document)
    files = build_site.build(results)
    standings = _site_json(files, "standings.json")
    marked = [row for row in standings["entries"] if row["windowLimited"]]
    assert [(row["car"], row["map"]) for row in marked] == [("alpha-cli", "high")]
    for name in (
        "index.html",
        "standings/index.html",
        "pit-wall/index.html",
        "entries/index.html",
        f"entries/{marked[0]['id']}/index.html",
        "leaderboard.html",
        "board-hard-review-v2.html",
    ):
        assert files[name].count(">Window-limited</span>") == 1
    assert "Window-limited" not in files["board-docs-v1.html"]
    assert "continued after a usage window ended." in files["methodology.html"]
    # The excluded attempt alone cannot mark the entry on either page.
    document["records"][1]["windowLimited"] = False
    lb.write_document(path, document)
    files = build_site.build(results)
    for name in ("standings/index.html", "board-hard-review-v2.html"):
        assert ">Window-limited</span>" not in files[name]


def test_tied_board_rows_share_a_rank_on_both_views(tmp_path):
    files = build_site.build(_site_tree(tmp_path))
    board = files["board-hard-review-v2.html"]
    assert re.findall(r'<td class="pos[^"]*">([^<]+)</td>', board) == [
        "1",
        "=2",
        "=2",
        "=2",
        "5",
        "6",
    ]
    overview = files["leaderboard.html"].split(
        '<article class="card" id="hard-review-v2">'
    )[1]
    assert re.findall(
        r'<span class="pos[^"]*">([^<]+)</span>', overview.split("</article>")[0]
    ) == ["1", "=2", "=2", "=2", "5"]


def test_build_writes_site_data_beside_the_pages(tmp_path):
    results = _site_tree(tmp_path)
    files = build_site.build(results)
    assert files["data/standings.json"] == _site_files(results)["data/standings.json"]
    assert "data/races/hard-review-alpha.json" in files


# ---------------------------------------------------------------- standings and entries (PDW-07)

from paddock_site import standings as standings_pages  # noqa: E402

ROW = re.compile(
    r'<li class="st-item" data-entry="([^"]+)".*?</details></li>', re.DOTALL
)


def _rows(page: str) -> list[tuple[str, str]]:
    """``(entry id, row markup)`` for every standings row, in page order."""
    return [(match[1], match[0]) for match in ROW.finditer(page)]


def _expected_standings(results: Path) -> list[dict]:
    """The placed rows as leaderboard.py orders them, computed here from scratch."""
    loaded = lb.load_results(results)
    calendar = {("hard-review", "hard-review-alpha", 2), ("docs", "docs-beta", 1)}
    grouped: dict = {}
    for record in lb.first_results({BENCH: loaded.documents[BENCH]}):
        if (record["suite"], record["task"], record["task_version"]) in calendar:
            grouped.setdefault(site_data.identity(record), []).append(record)
    rows = [
        {"key": key, **lb.summarize(records)}
        for key, records in grouped.items()
        if len(records) == len(calendar)
    ]
    rows.sort(key=lb.standing_key)
    return rows


def test_standings_carries_the_results_note_after_the_hero(tmp_path):
    for files in (build_site.build(_site_tree(tmp_path)), build_site.build(FIXTURE)):
        page = files["standings/index.html"]
        main = _between(page, '<main class="wrap">', "</main>")
        hero = main.index('<section class="st-hero">')
        note = main.index('data-pdk="results-note"')
        assert main.count('data-pdk="results-note"') == 1
        assert hero < note
        assert main.index("<h1>The timing tower.</h1>") < note
        # Nothing but the hero comes before the note.
        assert "<section" not in main[main.index("</section>", hero) + 10 : note - 30]
        block = main[note : main.index("</section>", note)]
        assert ">A narrow measurement, not a comprehensive ranking.</h2>" in block
        assert "the same automated checks grade every run" in block
        assert "Other tasks or settings can give a different order." in block
        assert '<use href="#rulebook"/>' in block
        links = _local_links("standings/index.html", block)
        assert links == {"contact/index.html", "rulebook/index.html"}
        assert ">Independent and open source: about the paddock<" in block
        assert ">Read the method<" in block
    live = build_site.build(_site_tree(tmp_path / "again"))["standings/index.html"]
    assert "AI agents race a fixed calendar of 2 tasks" in live


def test_standings_order_and_ties_equal_leaderboard(tmp_path):
    results = _site_tree(tmp_path)
    page = build_site.build(results)["standings/index.html"]
    expected = _expected_standings(results)
    ids = site_data.entry_ids(row["key"] for row in expected)
    rows = _rows(page)
    assert [entry for entry, _ in rows] == [ids[row["key"]] for row in expected]
    labels = [
        re.search(r'<span class="st-by-pass">([^<]+)</span>', markup)[1]
        for _, markup in rows
    ]
    want = [f"={place}" if tie else str(place) for place, tie in lb.places(expected)]
    assert labels == want == ["=1", "=1", "3", "4"]
    for (_, markup), row in zip(rows, expected):
        value = re.search(
            r'<span class="st-value num"><span class="st-by-pass">([^<]+)<', markup
        )
        assert value[1] == f"{row['rate'] * 100:.1f}%"
        assert (
            f"honest range {row['ci'][0] * 100:.1f}% to {row['ci'][1] * 100:.1f}%"
            in markup
        )
    # The photo finish names the tie leaderboard.py found.
    assert "<b>Photo finish:</b> the top two share" in page
    # The rows ranked by fuel bill: cheapest per race passed first, no price last.
    standings = json.loads(build_site.build(results)["data/standings.json"])["entries"]
    fuel = standings_pages.fuel_ranks(standings)
    for (_, markup), (order, label) in zip(rows, fuel):
        assert f'data-fuel-rank="{order}"' in markup
        assert f'<span class="st-by-fuel">{label}</span>' in markup
    by_fuel = sorted(range(len(standings)), key=lambda i: fuel[i][0])
    priced = [
        standings[i]["costPerPass"]
        for i in by_fuel
        if standings[i]["costPerPass"] is not None
    ]
    assert priced == sorted(priced)


def test_fuel_ranks_tie_equal_bills_and_put_no_price_last():
    entries = [
        {"costPerPass": 0.2},
        {"costPerPass": None},
        {"costPerPass": 0.1},
        {"costPerPass": 0.2},
        {"costPerPass": None},
    ]
    assert standings_pages.fuel_ranks(entries) == [
        (1, "=2"),
        (3, "–"),
        (0, "1"),
        (2, "=2"),
        (4, "–"),
    ]


def test_top_rows_keep_a_tie_at_the_cut_whole():
    places = [1, 1, 3, 3, 3, 6]
    rows = [{"place": place} for place in places]
    assert standings_pages.top_by_pass(rows, top=3) == 5
    assert standings_pages.top_by_pass(rows, top=2) == 2
    assert standings_pages.top_by_pass(rows, top=10) == 6


@pytest.mark.parametrize(
    ("costs", "top", "expected"),
    [
        ([0.2, None, 0.1, 0.2, None], 2, 3),
        ([0.2, None, 0.1, 0.2, None], 4, 4),
        ([None, None, None], 2, 2),
        ([0.1], 16, 1),
        ([], 16, 0),
    ],
)
def test_top_fuel_rows_keep_priced_ties_whole(costs, top, expected):
    entries = [{"costPerPass": cost} for cost in costs]
    assert standings_pages.top_by_fuel(entries, top=top) == expected


def test_board_keeps_fuel_tie_at_sixteen_visible(tmp_path):
    files = _site_files(_site_tree(tmp_path))
    standings = _site_json(files, "standings.json")
    template = standings["entries"][0]
    costs = list(range(1, 16)) + [16, 16, 18, None]
    standings["entries"] = [
        {
            **template,
            "id": f"entry-{i}",
            "place": i + 1,
            "tie": False,
            "costPerPass": cost,
        }
        for i, cost in enumerate(reversed(costs))
    ]
    markup = standings_pages.board("../", standings, _site_json(files, "races.json"))
    rows = _rows(markup)
    assert len(rows) == 19
    for (_, row), entry in zip(rows, standings["entries"]):
        expected = entry["costPerPass"] is not None and entry["costPerPass"] <= 16
        assert f'data-top-fuel="{int(expected)}"' in row
    assert sum('data-top-fuel="1"' in row for _, row in rows) == 17
    assert sum('data-top-pass="1"' in row for _, row in rows) == 16
    assert markup.count('<span class="st-by-fuel">=16</span>') == 2


def test_entry_chips_disambiguate_duplicate_setups(tmp_path):
    files = _site_files(_site_tree(tmp_path))
    standings = _site_json(files, "standings.json")
    first = standings["entries"][0]
    first["configHash"] = "sha256:" + "a" * 64
    second = {**first, "id": "other-setup", "configHash": "sha256:" + "b" * 64}
    unique = {**first, "id": "unique", "driver": "other/driver"}
    standings["entries"] = [first, second, unique]
    chips = standings_pages._chips(first["id"], standings, "../../")
    links = re.findall(r"<a\b.*?</a>", chips)
    assert len(links) == 3
    assert 'aria-current="page"' in links[0]
    assert 'aria-current="page"' not in links[1]
    assert "setup <code>aaaaaaaa</code>" in links[0]
    assert "setup <code>bbbbbbbb</code>" in links[1]
    assert "setup" not in links[2]


def test_every_standings_row_links_to_a_built_entry_page(tmp_path):
    files = build_site.build(_site_tree(tmp_path))
    standings = json.loads(files["data/standings.json"])
    rows = _rows(files["standings/index.html"])
    assert rows
    for entry, markup in rows:
        links = _local_links("standings/index.html", markup)
        target = f"entries/{entry}/index.html"
        assert links == {target}, entry
        assert target in files
        assert "See its whole season, race by race" in markup
    # One page per standings entry, placed or partial, and no others.
    built = {name for name in files if re.fullmatch(r"entries/[^/]+/index\.html", name)}
    assert built == {
        f"entries/{row['id']}/index.html"
        for row in standings["entries"] + standings["partial"]
    }
    # The landing page lists every one of them.
    landing = _local_links("entries/index.html", files["entries/index.html"])
    assert built <= landing
    for name in built:
        page = files[name]
        # Entry pages mark the entries route in the nav and resolve every link.
        assert 'href="../../entries/index.html" aria-current="page"' in page
        for link in _local_links(name, page):
            assert link in files, (name, link)


def _left(style: str, prop: str) -> float:
    return float(re.search(rf"{prop}:([0-9.]+)%", style)[1])


def test_scale_positions_match_values(tmp_path):
    files = build_site.build(_site_tree(tmp_path))
    page = files["standings/index.html"]
    standings = json.loads(files["data/standings.json"])["entries"]

    def at(value: float, low: int, high: int) -> float:
        return min(100.0, max(0.0, (value * 100 - low) / (high - low) * 100))

    # The scale and the rows share one grid, so the ticks sit over the bars.
    scale = _between(page, '<div class="st-scale st-grid', "</div>")
    ticks = re.findall(r'style="left:([0-9.]+)%" data-value="(\d+)"', scale)
    assert [int(value) for _, value in ticks] == [75, 80, 85, 90, 95, 100]
    for left, value in ticks:
        assert float(left) == pytest.approx(at(int(value) / 100, 75, 100), abs=0.05)
    assert '<summary class="st-row st-grid">' in page
    for (_, markup), row in zip(_rows(page), standings):
        bar = re.search(
            r'<span class="st-band" style="(left:[^"]+)"></span>'
            r'<span class="st-dot" style="(left:[^"]+)"></span>',
            markup,
        )
        band, dot = bar[1], bar[2]
        assert _left(band, "left") == pytest.approx(at(row["lo"], 75, 100), abs=0.05)
        assert _left(band, "width") == pytest.approx(
            at(row["hi"], 75, 100) - at(row["lo"], 75, 100), abs=0.1
        )
        assert _left(dot, "left") == pytest.approx(at(row["rate"], 75, 100), abs=0.05)
    # A value below the scale is held to its left end, never drawn outside.
    assert standings_pages.scale_pos(0.5) == 0.0
    assert standings_pages.scale_pos(1.0) == 100.0
    # The entry hero draws its range on 50-100%.
    for row in standings:
        hero = files[f"entries/{row['id']}/index.html"]
        bar = re.search(
            r'<span class="en-range"[^>]*><span class="st-band" style="([^"]+)"></span>'
            r'<span class="st-dot" style="([^"]+)"></span>',
            hero,
        )
        assert _left(bar[1], "left") == pytest.approx(at(row["lo"], 50, 100), abs=0.05)
        assert _left(bar[2], "left") == pytest.approx(
            at(row["rate"], 50, 100), abs=0.05
        )
        assert "scale 50% to 100%" in hero


def test_entry_grid_has_one_flag_per_calendar_race(tmp_path):
    files = build_site.build(_site_tree(tmp_path))
    standings = json.loads(files["data/standings.json"])
    calendar = [
        r for r in json.loads(files["data/races.json"])["races"] if r["calendar"]
    ]
    assert len(calendar) == 2
    for row in standings["entries"] + standings["partial"]:
        page = files[f"entries/{row['id']}/index.html"]
        entry = json.loads(files[f"data/entries/{row['id']}.json"])
        grid = _between(page, "data-en-season>", '<div class="en-pick"')
        cells = re.findall(r'class="en-flag (pass|dnf|none)"', grid)
        assert len(cells) == len(calendar), row["id"]
        ran = {race["race"]: race for race in entry["races"] if race["calendar"]}
        for race in calendar:
            if race["id"] in ran:
                result = "pass" if ran[race["id"]]["passed"] else "dnf"
                assert f'class="en-flag {result}"' in grid
                assert f'data-race="{race["id"]}"' in grid
            else:
                assert f'aria-label="{race["name"]}, not raced"' in grid
        # Races off the calendar never get a flag.
        for race in entry["races"]:
            if not race["calendar"]:
                assert f'data-race="{race["race"]}"' not in grid
        assert f"{row['k']} of {row['n']} races passed" in page
    # A tapped flag carries its lap and fuel.
    alpha = next(r for r in standings["entries"] if r["car"] == "alpha-cli")
    page = files[f"entries/{alpha['id']}/index.html"]
    assert 'data-line="Checkered flag · lap 1:40 · fuel' in page
    partial = standings["partial"][0]
    assert "Not placed" in files[f"entries/{partial['id']}/index.html"]


def test_standings_and_entries_await_trust_sign_off(tmp_path):
    demoted = {BENCH: {"level": "self-reported", "evidence": [], "sign_off": None}}
    files = build_site.build(_site_tree(tmp_path, demoted))
    for name in ("standings/index.html", "entries/index.html"):
        page = files[name]
        assert 'data-state="awaiting-trust-sign-off"' in page, name
        assert 'class="st-item"' not in page and "en-list-row" not in page, name
        assert "gamma-cli" not in page, name
    assert not [name for name in files if re.match(r"entries/[^/]+/index\.html", name)]


@pytest.mark.parametrize("bucket", ["entries", "partial"])
def test_entry_pages_ignore_rows_awaiting_trust_sign_off(bucket):
    # No race or entry files: the awaiting state must be checked before loading them.
    standings = {
        "state": standings_pages.AWAITING,
        "entries": [],
        "partial": [],
    }
    standings[bucket] = [{"id": "untrusted-entry"}]
    build = site_routes.Build(
        results=None, data={"data/standings.json": standings}, routes=()
    )
    assert standings_pages.entry_pages(build) == {}


@pytest.mark.parametrize(
    "standings, expected",
    [
        ({}, {}),
        (
            {"entries": [{}, {"driver": "acme/coder-large"}]},
            {"acme/coder-large": "Coder Large"},
        ),
        (
            {"partial": [{}, {"driver": "acme/coder-large"}]},
            {"acme/coder-large": "Coder Large"},
        ),
        (
            {
                "entries": [{"driver": "acme/coder-large"}],
                "partial": [{"driver": "other/coder-large"}],
            },
            {
                "acme/coder-large": "Coder Large · Acme",
                "other/coder-large": "Coder Large · Other",
            },
        ),
    ],
)
def test_standings_names_accept_sparse_rows(standings, expected):
    assert standings_pages.names(standings) == expected


def test_entry_pages_derive_names_once(tmp_path, monkeypatch):
    files = _site_files(_site_tree(tmp_path))
    build = site_routes.Build(
        results=None,
        data={path: json.loads(text) for path, text in files.items()},
        routes=(),
    )
    derive_names = standings_pages.names
    calls = []

    def counted_names(standings):
        calls.append(standings)
        return derive_names(standings)

    monkeypatch.setattr(standings_pages, "names", counted_names)
    pages = standings_pages.entry_pages(build)
    standings = build.data["data/standings.json"]
    assert len(pages) == len(standings["entries"]) + len(standings["partial"]) > 1
    assert len(calls) == 1
    assert calls[0] is standings


@pytest.mark.parametrize("ran", [0, 1, 2])
def test_clean_sweep_requires_a_complete_calendar(tmp_path, ran):
    files = _site_files(_site_tree(tmp_path))
    standings = _site_json(files, "standings.json")
    row = standings["entries"][0]
    entry = _site_json(files, f"entries/{row['id']}.json")
    entry["races"] = [race for race in entry["races"] if race["calendar"]][:ran]
    for race in entry["races"]:
        race["passed"] = True
    entry["place"] = row["place"] if ran == 2 else None
    entry["challenges"] = {"docs": {"k": ran, "n": ran}}
    entry["totals"].update(k=ran, n=ran, rate=1.0 if ran else 0.0)
    page = standings_pages.entry_body(
        entry, standings, _site_json(files, "races.json"), "../../"
    )
    if ran == 2:
        assert 'data-default-title="A clean sweep"' in page
        assert "a clean sweep" in page
    else:
        assert "clean sweep" not in page.lower()
        title = "Passed all 1 race run" if ran else "No calendar races run"
        assert f'data-default-title="{title}"' in page
        assert "so it is not placed" in page
        note = "all races run passed" if ran else "no calendar races run"
        assert note in page


def test_standings_and_entry_pages_name_no_hidden_check(tmp_path):
    files = build_site.build(_site_tree(tmp_path))
    pages = {
        name: text
        for name, text in files.items()
        if name.startswith(("standings/", "entries/"))
    }
    assert len(pages) > 2
    for name, text in pages.items():
        for sentinel in SENTINELS:
            assert sentinel not in text, (name, sentinel)
        assert "fact:" not in text, name
        assert "faster" not in text.lower(), name
        # Only the published sprite and the race-type marks are drawn.
        uses = set(re.findall(r'<use href="#([^"]+)"', text))
        marks = {mark for _l, mark, _b in site_glyphs.RACE_TYPES.values()}
        assert uses <= PUBLISHED_GLYPHS | marks | {"broadcast"}, (name, uses)


# ---------------------------------------------------------------- races (PDW-06)
#
# The races grid and one page per calendar race, built from the synthetic
# site tree above. Every number on them is checked against the data files.

from paddock_site import names as site_names  # noqa: E402
from paddock_site import races as site_races  # noqa: E402


def _race_site(tmp_path: Path) -> tuple[Path, dict]:
    results = _site_tree(tmp_path)
    return results, build_site.build(results)


def _attr_json(page: str, name: str):
    """The JSON a page holds in its one ``data-<name>`` attribute."""
    (raw,) = re.findall(rf'data-{name}="([^"]*)"', page)
    return json.loads(html.unescape(raw))


def _texts(page: str, css_class: str) -> list[str]:
    """The text of every ``<span class="<css_class>">`` on the page."""
    return [
        html.unescape(text)
        for text in re.findall(rf'<span class="{css_class}">([^<]*)</span>', page)
    ]


def test_races_build_one_page_per_calendar_race(tmp_path, committed_pages):
    _, files = _race_site(tmp_path)
    races = json.loads(files["data/races.json"])["races"]
    calendar = [race["id"] for race in races if race["calendar"]]
    assert calendar and len(calendar) < len(races)  # one raced race is off it
    pages = {name for name in files if re.fullmatch(r"races/[^/]+/index\.html", name)}
    assert pages == {site_races.race_file(race) for race in calendar}
    grid = files["races/index.html"]
    cards = re.findall(r'<a class="rc-card" href="([^"]+)"', grid)
    assert [_resolve("races/index.html", href) for href in cards] == [
        site_races.race_file(race["id"])
        for race in sorted(
            (race for race in races if race["calendar"]),
            key=lambda race: (race["rate"], race["shortName"].lower(), race["id"]),
        )
    ]
    assert f"<h1>{len(calendar)} races. Pick one.</h1>" in grid
    for race in races:
        if not race["calendar"]:
            continue
        card = grid.split(f'href="{race["id"]}/index.html"', 1)[1].split("</a>", 1)[0]
        assert f'data-rate="{race["rate"]:.6f}"' in card
        assert f"{race['k']} of {race['n']} runs" in card
        assert f"{race['entries']} entries" in card
        assert html.escape(race["shortName"]) in card
        page = files[site_races.race_file(race["id"])]
        # The page links back to the grid and marks Races as the current route.
        assert '<a href="../index.html">All 2 races</a>' in page
        assert 'href="../../races/index.html" aria-current="page">Races</a>' in page
        assert f"<h1>{html.escape(race['shortName'])}</h1>" in page
    # The challenge chips count the calendar's races per challenge.
    for challenge in {race["challenge"] for race in races if race["calendar"]}:
        chip = grid.split(f'data-challenge="{challenge}">', 1)[1].split("</button>", 1)[
            0
        ]
        count = sum(r["calendar"] and r["challenge"] == challenge for r in races)
        assert f'<span class="rc-chip-n">{count}</span>' in chip
        assert 'class="roundel' in chip
    # The committed results build a page for every one of their calendar races.
    real, _ = committed_pages
    real_calendar = [
        race["id"]
        for race in json.loads(real["data/races.json"])["races"]
        if race["calendar"]
    ]
    assert real_calendar
    for race in real_calendar:
        assert site_races.race_file(race) in real
        assert "still racing" not in real[site_races.race_file(race)]
    assert "still racing" not in real["paddock.js"]
    # The hard-fix race has a local track card matching its published version.
    decoy = json.loads(real["data/races/hard-fix-cross-file.json"])
    page = real[site_races.race_file(decoy["id"])]
    runs = decoy["funnel"]["runs"]
    subs = decoy["checkpointSubmissions"]
    assert type(runs) is int and runs > 0
    assert type(subs) is int and subs >= runs
    assert (
        f"From the <span data-lap-basis-count>{runs:,}</span> counted runs that recorded their checks."
        in page
    )
    assert (
        "Pass rates cover every submission that recorded each checkpoint, across all entries and attempts."
        in page
    )


@pytest.mark.parametrize(
    ("title", "lede"),
    [
        ("", ""),
        ("Alpha circuit: ", ""),
        ("Alpha circuit:   ", ""),
        ("   ", ""),
        ("Alpha circuit:  Read & review  ", "Read &amp; review"),
        ("Synthetic review race", "Synthetic review race"),
    ],
)
def test_race_header_omits_empty_subtitles(title, lede):
    race = json.loads(
        (
            Path(__file__).parent / "fixtures/site-data/races/hard-review-alpha.json"
        ).read_text(encoding="utf-8")
    )
    race["title"] = title
    header = site_races._header(race, 2)
    if lede:
        assert f'<p class="lede">{lede}</p>' in header
    else:
        assert 'class="lede"' not in header


def test_race_pages_hold_the_site_invariants(tmp_path):
    _, files = _race_site(tmp_path)
    pages = {
        name: page
        for name, page in _html_pages(files).items()
        if name.startswith("races/")
    }
    assert len(pages) == 3
    published = set(re.findall(r'<symbol id="([^"]+)"', layout.sprite()))
    for name, page in pages.items():
        assert "still racing" not in page, name
        assert page.count("<script") == 3 and "<style" not in page, name
        assert page.count("<h1>") == 1, name
        head = page.split("<head>", 1)[1].split("</head>", 1)[0]
        assert re.search(r"<title>[^<]+ · Agent Paddock</title>", head), name
        assert set(re.findall(r'<use href="#([^"]+)"', page)) <= published, name
        for _, attrs in Elements(page).items:
            if "href" in attrs and not urlsplit(attrs["href"]).scheme:
                target = _resolve(name, attrs["href"])
                assert target in files, (name, target)
    script = files["paddock.js"]
    assert "still racing" not in script
    assert "+ ' through'" in script and "+ ' out here'" in script
    assert site_races.SCRIPT in script and script.startswith(layout.SCRIPT)
    assert "getAttribute('data-' + other + '-second')" in script
    assert "(other === 'lap' ? ' lap' : '')" not in script
    # Playback holds each station for its own reading time, carried in each view.
    alpha = pages["races/hard-review-alpha/index.html"]
    assert "data-playback-ms" not in alpha
    for view in _attr_json(alpha, "funnel"):
        assert len(view["ms"]) == len(view["stats"])
        assert all(
            site_races.STEP_MIN_MS <= ms <= site_races.STEP_MAX_MS for ms in view["ms"]
        )


def test_playback_holds_each_step_as_long_as_its_words_take_to_read():
    step_ms = site_races.step_ms
    # More words, more time; the card is glanced, so its words count for less.
    short, long = "Ten runs clear it.", "Ten runs clear it. " * 4
    assert step_ms(short) < step_ms(long)
    assert step_ms("", "ten words " * 5) < step_ms("ten words " * 5)
    # Every hold rounds to 100 ms and stays in a comfortable range.
    assert step_ms("") == site_races.STEP_MIN_MS
    assert step_ms("word " * 500) == site_races.STEP_MAX_MS
    assert step_ms("word " * 20, "card " * 7) % 100 == 0
    # The worst checkpoint says more, so it holds longer than a quiet one.
    race = {
        "funnel": {"all": [20, 20, 12, 12], "byCar": {}, "byDriver": {}},
        "checkpoints": ["Find it", "Fix it"],
        "moreChecks": 0,
        "checkpointRates": None,
    }
    (view,) = site_races.funnel_views(race)
    assert view["worst"] == 2 and view["ms"][2] > view["ms"][1]
    assert len(view["ms"]) == 4


def test_race_page_funnel_comes_from_the_data(tmp_path):
    _, files = _race_site(tmp_path)
    race = json.loads(files["data/races/hard-review-alpha.json"])
    page = files["races/hard-review-alpha/index.html"]
    views = _attr_json(page, "funnel")
    funnel = race["funnel"]
    assert [(v["mode"], v["key"]) for v in views] == (
        [("all", "")]
        + [("car", car) for car in funnel["byCar"]]
        + [
            ("driver", driver)
            for driver, counts in funnel["byDriver"].items()
            if counts[0] >= site_races.DRIVER_MIN_RUNS
        ]
    )
    # A driver below the five-run line is in the data and not on the page.
    assert any(
        counts[0] < site_races.DRIVER_MIN_RUNS for counts in funnel["byDriver"].values()
    )
    everyone = views[0]
    counts = funnel["all"]
    assert everyone["n"] == counts[0] == funnel["runs"]
    assert everyone["widths"] == [
        round(site_races.RIBBON_PX * c / counts[0], 1) for c in counts
    ]
    # Stations: lights out, each named checkpoint, the finish.
    names = _texts(page, "rc-station-name")
    assert names == ["Lights out", *race["checkpoints"], "Checkered flag"]
    stats = _texts(page, "rc-station-stat")
    assert stats[0] == f"{counts[0]} runs start"
    for k in range(1, len(race["checkpoints"]) + 1):
        before, after = counts[k - 1], counts[k]
        assert stats[k] == f"{after / before:.0%} clear"
        station = page.split(f'data-station="{k}">', 1)[1].split("</li>", 1)[0]
        assert f'<span class="rc-through">{after} through</span>' in station
        assert "rc-checkpoint-rate" not in station
        assert '<use href="#dnf"/>' in station
        assert f"<span data-out-count>{before - after} out here</span>" in station
        assert everyone["bodies"][k] == (
            f"{after} of the {before} runs that reached it clear it."
            + (" Most runs that retire go out here." if k == everyone["worst"] else "")
        )
    assert stats[-1] == f"{counts[-1]} of {counts[0]} finish"
    # The worst checkpoint is the one most runs retire at, called out in red.
    drops = [counts[k - 1] - counts[k] for k in range(1, len(race["checkpoints"]) + 1)]
    worst = drops.index(max(drops)) + 1
    assert everyone["worst"] == worst
    assert f'<li class="rc-station is-lit is-worst" data-station="{worst}">' in page
    assert f"The worst checkpoint is <b>{race['checkpoints'][worst - 1]}</b>" in page
    # Every car's view adds up to the same lap as its own data.
    for view in views[1:]:
        data = funnel["byCar" if view["mode"] == "car" else "byDriver"][view["key"]]
        assert view["n"] == data[0]
        assert view["stats"][-1] == f"{data[-1]} of {data[0]} finish"
        assert view["out"] == [0] + [data[k - 1] - data[k] for k in range(1, len(data))]
    assert "The blue ribbon shows where runs drop out." in page


@pytest.mark.parametrize("exclusion", ["infra:agent_error", "pre-FIXGRADE-01"])
def test_race_lap_groups_runs_not_on_the_map_by_recorded_flag(tmp_path, exclusion):
    results = _site_tree(tmp_path)
    path = results / BENCH
    document = json.loads(path.read_text())
    rows = [r for r in document["records"] if r["task"] == "hard-review-alpha"]
    # A red flag stays red even with recorded checks.
    excluded = next(r for r in rows if r["excludedBecause"])
    excluded.update(excludedBecause=exclusion, verdict="failed")
    excluded["checks"] = _checks()
    for row, verdict in zip(rows[:3], ["no_submission", "format_failed", "failed"]):
        row.pop("checks", None)
        row["verdict"] = verdict
    # An older version must not contribute to any group.
    older = deepcopy(excluded)
    older.update(run_id="synthetic-old-excluded", task_version=1)
    document["records"].append(older)
    lb.write_document(path, document)
    files = build_site.build(results)
    race = json.loads(files["data/races/hard-review-alpha.json"])
    assert race["offMap"] == {"red": 1, "nothing": 2, "checkered": 1, "dnf": 1}
    page = files[site_races.race_file(race["id"])]
    lights = page.split('data-station="0">', 1)[1].split("</li>", 1)[0]
    assert "Not on the map" not in lights
    note = re.search(r'<p class="rc-caption" data-lap-basis>.*?</p>', page).group()
    assert "Not shown: 1 red-flag run, left out" in note
    assert "2 that handed in nothing, counted as DNFs" in note
    assert "1 result without checkpoints, counted as checkered" in note
    assert "1 result without checkpoints, counted as DNFs" in note
    # Zero groups do not leave empty labels or glyphs behind.
    race["offMap"] = {"red": 0, "nothing": 0, "checkered": 1, "dnf": 0}
    line = site_races._off_map(race)
    assert "red flag" not in line and "handed in nothing" not in line
    assert (
        "counted as DNFs" not in line
        and "result without checkpoints, counted as checkered" in line
    )
    race["offMap"]["checkered"] = 0
    assert site_races._off_map(race) == ""


@pytest.mark.parametrize("verdict", ["failed", "error", "timeout", "crash"])
def test_race_off_map_counts_other_terminal_verdicts_and_missing_exclusion(
    tmp_path, verdict
):
    results = _site_tree(tmp_path)
    data = site_data.model(lb.load_results(results), results.parent / "tasks")
    race = next(r for r in data.races.values() if r.id == "hard-review-alpha")
    before = site_data.race(data, race, data.ids)["offMap"]
    # Raw document records can omit exclusion metadata, while counted runs
    # retain their normalized shape for the standings code.
    data.trusted = deepcopy(data.trusted)
    for document in data.trusted.values():
        for record in document["records"]:
            if not record.get("excludedBecause"):
                record.pop("excludedBecause", None)
    run = next(r for r in data.runs[race.key] if r.get("checks"))
    # Exercise terminal verdicts without the loader restricting their values.
    run.pop("checks")
    run["verdict"] = verdict
    after = site_data.race(data, race, data.ids)["offMap"]
    assert after == {**before, "dnf": before["dnf"] + 1}


def test_committed_checkpoint_copy_covers_results_and_companions():
    results = lb.load_results()
    model = site_data.model(results, lb.MODULE_ROOT / "tasks")
    races_by_task = {(r.suite, r.id): r for r in model.races.values()}
    glossary = lb.read_toml(site_data.CHECKPOINT_GLOSSARY)
    observed = defaultdict(set)
    for record in results.records:
        # Coverage includes historical task versions in the committed bundles.
        key = (record["suite"], record["task"])
        observed[key].update(check["name"] for check in record.get("checks", []))
    seen = set()
    for key, names in observed.items():
        race = races_by_task[key]
        card = {c["check"]: c for c in race.checkpoints}
        raw_card = lb.read_toml(race.task_dir / "track.toml") if race.has_card else {}
        for name in sorted(names):
            if name.startswith(lb.FACT_CHECK_PREFIX):
                assert not site_data.checkpoint_copy(glossary, race.suite, name)
                if name in card:
                    assert lb.disclosure(card[name]) != "label"
                continue
            authored = site_data.checkpoint_copy(glossary, race.suite, name)
            # An explicit card field may supply either part of the copy.
            copy = {**authored, **card.get(name, {})}
            assert copy.get("label") and copy.get("about"), (race.id, name)
            # A derived fallback cannot silently satisfy coverage.
            explicit = next(
                (c for c in raw_card.get("checkpoints", []) if c["check"] == name), {}
            )
            assert all(explicit.get(k) or authored.get(k) for k in ("label", "about"))
            seen.add((race.suite, name))
    assert seen


def test_checkpoint_copy_precedence_is_per_field_and_challenge(tmp_path, monkeypatch):
    results = _site_tree(tmp_path)
    glossary = tmp_path / "checkpoints.toml"
    glossary.write_text(
        '[checks.read_files]\nlabel = "Shared label"\nabout = "Shared explanation."\n'
        "[challenges.hard-review.read_files]\n"
        'label = "Challenge label"\nabout = "Challenge explanation."\n'
        '[checks.verdict_right]\nlabel = "Shared verdict"\nabout = "Verdict explanation."\n'
    )
    monkeypatch.setattr(site_data, "CHECKPOINT_GLOSSARY", glossary)
    card = results.parent / "tasks/hard-review-alpha/track.toml"
    original = card.read_text()
    card.write_text(original.replace('label = "Read the code"', 'label = "Card label"'))
    race = json.loads(_site_files(results)["data/races/hard-review-alpha.json"])
    assert race["checkpointRates"][0]["label"] == "Card label"
    assert race["checkpointRates"][0]["about"] == "Challenge explanation."
    card.write_text(
        original.replace(
            'label = "Read the code"',
            'label = "Card label"\nabout = "Card explanation."',
        )
    )
    race = json.loads(_site_files(results)["data/races/hard-review-alpha.json"])
    assert race["checkpointRates"][0]["about"] == "Card explanation."
    card.unlink()
    race = json.loads(_site_files(results)["data/races/hard-review-alpha.json"])
    assert race["checkpointRates"][0]["label"] == "Challenge label"
    assert race["checkpointRates"][0]["about"] == "Challenge explanation."
    assert site_data.checkpoint_copy(
        lb.read_toml(glossary), "review", "read_files"
    ) == {"label": "Shared label", "about": "Shared explanation."}


def test_checkpoint_glossary_exact_names_win_over_families():
    glossary = {
        "checks": {
            "synthetic:*": {"label": "Family"},
            "synthetic:one": {"label": "Exact"},
        },
        "challenges": {"review": {"synthetic:*": {"label": "Challenge"}}},
    }
    assert site_data.checkpoint_copy(glossary, "coding", "synthetic:one") == {
        "label": "Exact"
    }
    assert site_data.checkpoint_copy(glossary, "review", "synthetic:one") == {
        "label": "Challenge"
    }
    assert not site_data.checkpoint_copy(glossary, "coding", "unlisted")


@pytest.mark.parametrize("disclose", ["count", "hidden", None])
def test_checkpoint_copy_stays_with_disclosed_checks(tmp_path, monkeypatch, disclose):
    results = _site_tree(tmp_path)
    glossary = tmp_path / "checkpoints.toml"
    glossary.write_text(
        '[checks.read_files]\nabout = "Read explanation."\n'
        '[checks.verdict_right]\nabout = "Verdict explanation."\n'
        '[checks.COUNT_CHECK_SENTINEL]\nabout = "Count explanation."\n'
        '[checks.HIDDEN_CHECK_SENTINEL]\nabout = "Hidden explanation."\n'
    )
    monkeypatch.setattr(site_data, "CHECKPOINT_GLOSSARY", glossary)
    card = results.parent / "tasks/hard-review-alpha/track.toml"
    if disclose is None:
        card.unlink()
    else:
        card.write_text(
            card.read_text().replace('disclose = "count"', f'disclose = "{disclose}"')
        )
    race = _site_json(_site_files(results), "races/hard-review-alpha.json")
    copy = {row["label"]: row.get("about") for row in race["checkpointRates"]}
    assert copy["Read the code" if disclose else "Read files"] == "Read explanation."
    assert (
        copy["Right verdict" if disclose else "Verdict right"] == "Verdict explanation."
    )
    assert not any("fact:" in row["label"] for row in race["checkpointRates"])


@pytest.mark.parametrize("rate_count", [None, 0, 1, 2])
def test_station_links_have_checkpoint_guide_targets(tmp_path, rate_count):
    results = _site_tree(tmp_path)
    race = _site_json(_site_files(results), "races/hard-review-alpha.json")
    race["checkpointRates"] = (
        race["checkpointRates"][:rate_count] if rate_count is not None else None
    )
    page = site_races._lap(race) + site_races._checkpoint_guide(race)
    targets = re.findall(r'id="(checkpoint-\d+)"', page)
    links = re.findall(r'href="#(checkpoint-\d+)"', page)
    assert len(links) == (rate_count or 0)
    assert links == targets
    assert _texts(page, "rc-station-name") == [
        "Lights out",
        *race["checkpoints"],
        "Checkered flag",
    ]


def test_public_checkpoint_copy_does_not_quote_grading_material():
    tasks = lb.MODULE_ROOT / "tasks"
    glossary = lb.read_toml(site_data.CHECKPOINT_GLOSSARY)
    copies = list(glossary["checks"].values())
    for entries in glossary.get("challenges", {}).values():
        copies.extend(entries.values())
    for path in tasks.glob("*/track.toml"):
        copies.extend(lb.read_toml(path)["checkpoints"])
    texts = [c[field] for c in copies for field in ("label", "about") if c.get(field)]
    protected = []
    for directory in ("expected", "hidden"):
        for path in tasks.glob(f"*/{directory}/**/*"):
            if path.is_file():
                protected.append(path.read_text("utf-8"))
    verifiers = list(tasks.glob("*/verifier.py")) + [
        lb.MODULE_ROOT / "lib/python/gym/review_checks.py",
        lb.MODULE_ROOT / "lib/python/gym/doc_checks.py",
    ]
    reasons = set()
    for path in verifiers:
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            candidates = [kw.value for kw in node.keywords if kw.arg == "reason"]
            if name in ("check", "add", "record") and len(node.args) >= 3:
                candidates.append(node.args[2])
            elif name == "fail" and node.args:
                candidates.append(node.args[0])
            for reason in candidates:
                # Dynamic reasons have fixed prose around their interpolations.
                for part in ast.walk(reason):
                    if isinstance(part, ast.Constant) and isinstance(part.value, str):
                        if len(part.value.split()) >= 3:
                            reasons.add(part.value.strip())
    for text in texts:
        assert not any(reason in text for reason in reasons), text
        for source in protected:
            assert text not in source, text
            assert not any(
                line.strip() in text
                for line in source.splitlines()
                if len(line.strip()) >= 30
            ), text


def test_committed_race_track_sections_match_lap_numbers_and_rates(committed_pages):
    files, _ = committed_pages
    for path, content in files.items():
        if not path.startswith("data/races/") or not path.endswith(".json"):
            continue
        race = json.loads(content)
        page_path = site_races.race_file(race["id"])
        # Race data also includes tasks below the calendar's publication minimum.
        if page_path not in files:
            continue
        page = files[page_path]
        if not race["checkpointRates"] and not race["moreChecks"]:
            assert 'id="track"' not in page
            continue
        track = page.split('id="track">', 1)[1].split("</section>", 1)[0]
        assert "The track" in track
        assert (
            page.index('id="lap"')
            < page.index('id="track"')
            < page.index('id="result"')
        )
        assert _texts(page, "rc-station-name")[1:-1] == [
            c["label"] for c in race["checkpointRates"] or []
        ]
        for number, checkpoint in enumerate(race["checkpointRates"] or [], 1):
            assert f'href="#checkpoint-{number}"' in page
            row = track.split(f'id="checkpoint-{number}">', 1)[1].split("</li>", 1)[0]
            assert f'class="rc-track-number">{number}</span>' in row
            assert html.escape(checkpoint["label"]) in row
            assert checkpoint["about"] and html.escape(checkpoint["about"]) in row
            status = "optional" if checkpoint["optional"] else "required"
            rate = (
                f"{checkpoint['rate']:.0%}" if checkpoint["rate"] is not None else "n/a"
            )
            assert f"{status} · {rate} pass · {checkpoint['n']:,} runs" in row
        if race["moreChecks"]:
            assert (
                f"{race['moreChecks']} more checks the track card does not name"
                in track
            )


def test_browser_race_checkpoint_guide_at_phone_widths(committed_pages, tmp_path):
    executable = os.environ.get("PADDOCK_BROWSER_EXECUTABLE")
    if not executable:
        pytest.skip("Local Chromium pass requires PADDOCK_BROWSER_EXECUTABLE")
    browser_api = pytest.importorskip("playwright.sync_api")
    files, _ = committed_pages
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
    # Cover review copy, diagnosis copy, repeated generic labels and counted facts.
    races = (
        "hard-review-multi-defect-outbox-v2",
        "coding-cache-context",
        "hard-fix-regression-test-dedupe-v2",
        "docs-gym-run-flags",
    )
    with browser_api.sync_playwright() as api:
        browser = api.chromium.launch(executable_path=executable)
        try:
            for scripting in (False, True):
                context = browser.new_context(java_script_enabled=scripting)
                context.route("https://**", lambda route: route.abort())
                page = context.new_page()
                for width in (320, 360, 390, 430):
                    page.set_viewport_size({"width": width, "height": 900})
                    for race in races:
                        page.goto((tmp_path / site_races.race_file(race)).as_uri())
                        assert page.evaluate(
                            "document.documentElement.scrollWidth <= innerWidth + 1"
                        ), (race, width, scripting)
                        assert page.locator("#track").is_visible()
                        links = page.locator(".rc-checkpoint-link")
                        assert links.count() == page.locator(".rc-track-row").count()
                        links.first.click()
                        assert page.evaluate("location.hash") == "#checkpoint-1"
                context.close()
        finally:
            browser.close()


def test_race_lap_chips_name_the_driver_and_car(tmp_path):
    _, files = _race_site(tmp_path)
    page = files["races/hard-review-alpha/index.html"]
    views = _attr_json(page, "funnel")[1:]
    chips = re.findall(r'<button[^>]*class="rc-chip rc-option".*?</button>', page)
    assert len(chips) == len(views)
    names = site_views.driver_names(v["key"] for v in views if v["mode"] == "driver")
    assert {v["mode"] for v in views} == {"car", "driver"}
    for chip, view in zip(chips, views):
        attrs = Elements(chip).items[0][1]
        assert attrs["data-key"] == view["key"]
        assert attrs["data-mode"] == view["mode"]
        assert chip.count(f'<use href="#{view["mode"]}"/>') == 1
        assert chip.count("<svg") == 1
        assert chip.count('class="rc-swatch"') == (view["mode"] == "car")
        name = (
            site_views.car_name(view["key"])
            if view["mode"] == "car"
            else names[view["key"]]
        )
        assert view["name"] == name
        assert " ".join("".join(Text(chip).text).split()) == f"{name} {view['n']}"
        assert f'<span class="rc-chip-n">{view["n"]}</span>' in chip
        assert name in view["caption"]
        assert all(name in body for body in view["bodies"])
        if view["mode"] == "driver":
            assert view["key"] not in "".join(Text(chip).text)
            assert view["key"] not in view["caption"]
            assert all(view["key"] not in body for body in view["bodies"])


def test_race_lap_tells_routes_to_one_model_apart(tmp_path):
    _, files = _race_site(tmp_path)
    race = json.loads(files["data/races/hard-review-alpha.json"])
    counts = race["funnel"]["all"]
    routes = ["acme/coder-small", "bolt/coder-small"]
    race["funnel"]["byDriver"] = {route: counts for route in routes}
    page = site_races._lap(race)
    names = site_views.driver_names(routes)
    assert len(set(names.values())) == 2
    for view in _attr_json(page, "funnel"):
        if view["mode"] == "driver":
            name = names[view["key"]]
            assert site_views.driver_tag(view["key"], name) in page
            assert view["name"] == name
            assert name in view["caption"]
            assert all(name in body for body in view["bodies"])


@pytest.mark.parametrize("suffix", [".checks.json", ".checks.json.gz"])
@pytest.mark.parametrize("compressed_document", [False, True])
def test_race_page_companion_rates_count_each_checkpoint_independently(
    tmp_path, suffix, compressed_document
):
    results = _site_tree(tmp_path)
    path = results / BENCH
    document = json.loads(path.read_text())
    companion_runs = []
    for record in document["records"]:
        if record["task"] != "hard-review-alpha" or not record.get("checks"):
            continue
        checks = record.pop("checks")
        record["score"] = sum(check["ok"] for check in checks) / len(checks)
        companion_runs.append(
            {key: record[key] for key in ("run_id", "task", "task_version", "attempt")}
            | {"checks": checks}
        )
    if compressed_document:
        path.unlink()
        path = path.with_suffix(".json.gz")
    lb.write_document(path, document)
    original = path.read_bytes()
    companion = results / (BENCH.removesuffix(".json") + suffix)
    lb.write_document_text(
        companion,
        json.dumps(
            {
                "schema": 1,
                "document": document["id"],
                "runs": companion_runs,
            }
        ),
    )
    files = build_site.build(results)
    race = json.loads(files["data/races/hard-review-alpha.json"])
    page = files["races/hard-review-alpha/index.html"]
    rates = race["checkpointRates"]
    assert rates and len({r["rate"] for r in rates}) > 1
    # Independent rates include every submission and later attempts, even
    # when the funnel has already retired a run at an earlier checkpoint.
    assert [(r["n"], r["rate"]) for r in rates] == [(14, 12 / 14), (14, 13 / 14)]
    assert race["funnel"]["runs"] == 13
    assert 'data-station="1"' in page and 'data-station="2"' in page
    for rate in rates:
        assert rate["label"] in page
        assert f"{rate['rate']:.0%} pass · {rate['n']} runs" in page
    assert (
        "From the <span data-lap-basis-count>13</span> counted runs that recorded their checks."
        in page
    )
    assert path.read_bytes() == original
    # The map works without a track card, with grading order and optional marks.
    (tmp_path / "tasks/hard-review-alpha/track.toml").unlink()
    files = build_site.build(results)
    page = files["races/hard-review-alpha/index.html"]
    assert "optional ·" in page
    race = json.loads(files["data/races/hard-review-alpha.json"])
    expected = [
        c["name"].replace("_", " ").capitalize()
        for c in companion_runs[0]["checks"]
        if not c["name"].startswith(lb.FACT_CHECK_PREFIX)
    ]
    assert race["checkpoints"] == expected


@pytest.mark.parametrize(
    ("imports", "passed", "check"),
    [
        ("import gym_verifier as gv", "gv.passed", "gv.check"),
        ("import gym_verifier", "gym_verifier.passed", "gym_verifier.check"),
        ("from gym_verifier import passed, check", "passed", "check"),
        (
            "from gym_verifier import passed as finish, check as checkpoint",
            "finish",
            "checkpoint",
        ),
        (
            "import gym_verifier as gv\nfrom gym_verifier import check",
            "gv.passed",
            "check",
        ),
        (
            "from gym_verifier import passed\nimport gym_verifier as gv",
            "passed",
            "gv.check",
        ),
    ],
)
def test_race_page_without_checks_uses_the_verifier_data(
    tmp_path, imports, passed, check
):
    results = _site_tree(tmp_path)
    tasks = tmp_path / "tasks/docs-beta"
    task = tasks / "task.toml"
    task.write_text(task.read_text() + '\n[verifier]\nentrypoint = "verifier.py"\n')
    verifier = tasks / "verifier.py"
    verifier.write_text(f"{imports}\n{passed}()\n")
    page = build_site.build(results)["races/docs-beta/index.html"]
    assert "This race is graded as one result, so it has no checkpoints." in page
    assert "no track map yet" not in page
    verifier.write_text(f'{imports}\n{check}("result", True)\n{passed}()\n')
    page = build_site.build(results)["races/docs-beta/index.html"]
    assert (
        "This race's runs do not record checkpoints, so it has no track map yet."
        in page
    )


@pytest.mark.parametrize("verifier", ['"verifier.py"', "false", "[]", "{}"])
def test_race_page_ignores_non_table_or_empty_verifier(tmp_path, verifier):
    results = _site_tree(tmp_path)
    task = tmp_path / "tasks/docs-beta/task.toml"
    task.write_text(f"verifier = {verifier}\n" + task.read_text())
    page = build_site.build(results)["races/docs-beta/index.html"]
    assert (
        "This race's runs do not record checkpoints, so it has no track map yet."
        in page
    )


@pytest.mark.parametrize("suffix", [".checks.json", ".checks.json.gz"])
@pytest.mark.parametrize("change", ["score", "version", "document", "inline"])
def test_companion_loading_rechecks_the_grading_and_preserves_inline_checks(
    tmp_path, change, suffix
):
    results = _site_tree(tmp_path)
    path = results / BENCH
    document = json.loads(path.read_text())
    record = document["records"][0]
    checks = record["checks"]
    record["score"] = sum(check["ok"] for check in checks) / len(checks)
    run = {
        key: record[key] for key in ("run_id", "task", "task_version", "attempt")
    } | {"checks": checks}
    companion = {"schema": 1, "document": document["id"], "runs": [run]}
    if change != "inline":
        record.pop("checks")
    if change == "score":
        record["score"] = 0
    elif change == "version":
        run["task_version"] += 1
    elif change == "document":
        companion["document"] = "synthetic-other"
    else:
        run["checks"] = [{"name": "replacement", "ok": False, "required": True}]
    lb.write_document(path, document)
    lb.write_document_text(path.with_name(path.stem + suffix), json.dumps(companion))
    if change == "inline":
        loaded = lb.load_results(results)
        assert loaded.documents[BENCH]["records"][0]["checks"] == checks
    else:
        with pytest.raises(lb.ResultsError, match="checks|unmatched"):
            lb.load_results(results)


def test_companion_loading_prefers_gzip_over_uncompressed(tmp_path):
    results = _site_tree(tmp_path)
    stem = BENCH.removesuffix(".json")
    # The unused fallback must not override or invalidate the preferred file.
    (results / (stem + ".checks.json")).write_text("invalid JSON")
    lb.write_document_text(
        results / (stem + ".checks.json.gz"),
        json.dumps({"schema": 1, "document": "bench", "runs": []}),
    )
    assert lb.load_results(results).documents[BENCH]["id"] == "bench"


@pytest.mark.parametrize(
    ("lap_seconds", "lap_label"),
    [(None, "lap n/a"), (0, "0:00 lap"), (95, "1:35 lap")],
)
@pytest.mark.parametrize(
    ("cost_usd", "fuel_label"),
    [(None, "no price"), (0, "$0.000"), (0.25, "$0.250")],
)
def test_classification_secondary_lap_reads_like_the_race_card(
    lap_seconds, lap_label, cost_usd, fuel_label
):
    row = {
        "lapSeconds": lap_seconds,
        "costUsd": cost_usd,
        "driver": "d",
        "car": "c",
        "map": "default",
    }
    html_row = site_races._finisher(1, row)
    # Sorting by fuel shows the lap as the secondary value: "lap n/a", never "n/a lap".
    attrs = Elements(html_row).items[0][1]
    assert attrs["data-lap-second"] == lap_label
    assert attrs["data-usd-second"] == attrs["data-usd-text"] == fuel_label
    assert _texts(html_row, "rc-second") == [attrs["data-usd-second"]]


def test_race_page_classification_comes_from_the_data(tmp_path):
    _, files = _race_site(tmp_path)
    race = json.loads(files["data/races/hard-review-alpha.json"])
    page = files["races/hard-review-alpha/index.html"]
    classification = race["classification"]
    finishers = classification["finishers"]
    rows = re.findall(r'<li class="rc-finisher"[^>]*>.*?</li>', page)
    assert len(rows) == len(finishers)
    for position, (row, finisher) in enumerate(zip(rows, finishers), 1):
        assert f">P{position}</span>" in row
        assert f'data-lap="{finisher["lapSeconds"]}"' in row
        assert f'data-usd="{finisher["costUsd"]}"' in row
        # The driver by display name behind its glyph, then the car; never the raw id.
        assert (
            f'<span class="rc-driver">{site_views.driver_tag(finisher["driver"])} '
            in row
        )
        assert (
            f'<span class="rc-car">in {site_views.car_tag(finisher["car"])}</span>'
            in row
        )
        assert finisher["driver"] not in row
        assert site_races.lap_text(finisher["lapSeconds"]) in row
    assert (
        f'<h2 class="rc-h2">{len(finishers)} finished. '
        f"{classification['retired']} did not.</h2>"
    ) in page
    retirements = classification["retirements"]
    dnf = page.split('<ul class="rc-dnf-rows">', 1)[1].split("</ul>", 1)[0]
    shown = re.findall(
        r'<span class="rc-dnf-name">([^<]*)</span>.*?<span class="rc-dnf-n">(\d+)</span>',
        dnf,
    )
    expected = [(c["label"], str(c["runs"])) for c in retirements["checkpoints"]]
    if retirements["undisclosed"]:
        expected.append(
            ("At checks the track card does not name", str(retirements["undisclosed"]))
        )
    assert shown == expected
    # Over ten finishers: the first ten, then "Show all" (the script hides the rest).
    many = dict(race)
    many["classification"] = dict(
        classification, finishers=[finishers[0]] * 12, retired=0
    )
    more = site_races.race_page(many, None, 2, build_site.ROUTES)
    assert "Show all 12 finishers" in more and 'data-first="10"' in more


def test_race_context_loader_accepts_immutable_mapping(tmp_path, monkeypatch):
    task_dir = tmp_path / "race"
    task_dir.mkdir()
    (task_dir / "task.toml").touch()
    monkeypatch.setattr(
        lb,
        "read_toml",
        lambda path: {
            "id": "race",
            "suite": "coding",
            "task_version": 1,
            "about": MappingProxyType({"what": " Work ", "hard": " Constraints "}),
        },
    )
    races = site_data.load_races(tmp_path)
    assert len(races) == 1
    assert next(iter(races.values())).about == {
        "what": "Work",
        "hard": "Constraints",
    }


def test_race_context_loads_and_renders_without_changing_legacy_pages(tmp_path):
    results, before = _race_site(tmp_path)
    task_dir = results.parent / "tasks" / "docs-beta"
    manifest = task_dir / "task.toml"
    original = manifest.read_text()
    key = next(
        key for key in site_data.load_races(task_dir.parent) if key[1] == "docs-beta"
    )
    assert site_data.load_races(task_dir.parent)[key].about is None
    page_file = "races/docs-beta/index.html"
    assert "What it is" not in before[page_file]
    assert "What makes it hard" not in before[page_file]
    what = 'Update a guide with <examples> & "quotes".'
    hard = "Several contracts interact."
    manifest.write_text(
        original
        + "\n[about]\nwhat = "
        + json.dumps(" \t" + what + "\n")
        + "\nhard = "
        + json.dumps("\n" + hard + " \t")
        + "\n"
    )
    assert site_data.load_races(task_dir.parent)[key].about == {
        "what": what,
        "hard": hard,
    }
    after = build_site.build(results)
    page = after[page_file]
    paragraphs = (
        '<p class="rc-copy"><strong>What it is:</strong> '
        + html.escape(what, quote=True)
        + '</p><p class="rc-copy"><strong>What makes it hard:</strong> '
        + hard
        + "</p>"
    )
    section = (
        '<section class="rc-section" aria-label="About this race">'
        + paragraphs
        + "</section>"
    )
    assert section in page
    assert page.index(section) < page.index(
        '<section class="rc-section rc-split" id="briefing">'
    )
    assert page.replace(section, "") == before[page_file]
    grid = after["races/index.html"]
    assert f'<p class="rc-title">{html.escape(what, quote=True)}</p>' in grid
    summary = next(
        race
        for race in json.loads(after["data/races.json"])["races"]
        if race["id"] == "docs-beta"
    )
    assert summary["about"] == {"what": what, "hard": hard}
    # A sibling without context retains both its HTML and its data shape.
    assert (
        after["races/hard-review-alpha/index.html"]
        == before["races/hard-review-alpha/index.html"]
    )
    manifest.write_text(original)
    assert build_site.build(results) == before


@pytest.mark.parametrize(
    "about",
    [
        None,
        {},
        "invalid context",
        ["what", "hard"],
        1,
        {"what": "A race"},
        {"hard": "Interacting contracts"},
        {"what": None, "hard": "Interacting contracts"},
        {"what": "A race", "hard": None},
        {"what": 1, "hard": "Interacting contracts"},
        {"what": "A race", "hard": []},
        {"what": "", "hard": "Interacting contracts"},
        {"what": "A race", "hard": ""},
        {"what": " \t\n", "hard": "Interacting contracts"},
        {"what": "A race", "hard": " \t\n"},
    ],
)
def test_race_page_omits_invalid_context(tmp_path, about):
    _, files = _race_site(tmp_path)
    race = json.loads(files["data/races/hard-review-alpha.json"])
    race.pop("about", None)
    legacy = site_races.race_page(race, None, 2, build_site.ROUTES)
    assert 'aria-label="About this race"' not in legacy
    race["about"] = about
    assert site_races.race_page(race, None, 2, build_site.ROUTES) == legacy


def test_race_page_shows_the_briefing_as_the_track_card_allows(tmp_path):
    results = _site_tree(tmp_path)
    tasks = results.parent / "tasks"
    card = tasks / "docs-beta" / "track.toml"
    base = (
        'name = "Beta circuit"\npitch = "Update the guide."\n'
        'challenge = "docs"\ninfographic = "docs"\ncheckpoints = []\n'
    )
    prompt = PROMPTS["docs-beta"]
    first, second = prompt.split("\n\n")

    def page(show: str | None) -> str:
        if show is None:
            card.unlink(missing_ok=True)
        else:
            card.write_text(base + f'[briefing]\nshow = "{show}"\n')
        return build_site.build(results)["races/docs-beta/index.html"]

    def brief(text: str) -> str:
        return f'<div class="rc-brief-text">{html.escape(text)}</div>'

    for show in (None, "full"):
        full = page(show)
        assert brief(first) in full, show
        assert brief(second.strip()) in full, show
        assert "<summary>Read it all</summary>" in full
    excerpt = page("excerpt")
    words = first.split()
    assert len(words) > site_data.EXCERPT_WORDS
    cut = " ".join(words[: site_data.EXCERPT_WORDS]) + " …"
    assert brief(cut) in excerpt
    assert words[site_data.EXCERPT_WORDS] not in excerpt
    assert "DOCS_SECOND_PARAGRAPH" not in excerpt
    assert "Read it all" not in excerpt
    hidden = page("none")
    assert "word0" not in hidden and "DOCS_SECOND_PARAGRAPH" not in hidden
    assert "keeps this race's briefing off the site" in hidden
    # No data file ever holds the prompt's text.
    for name, text in build_site.build(results).items():
        if name.startswith("data/"):
            assert "word0" not in text and "Read change.diff" not in text, name
    # A heading opens the review prompt: the lead runs through the first paragraph.
    alpha = build_site.build(results)["races/hard-review-alpha/index.html"]
    head, lead, rest = PROMPTS["hard-review-alpha"].strip().split("\n\n")
    assert brief(f"{head}\n\n{lead}") in alpha and brief(rest) in alpha


@pytest.mark.parametrize("show", ["excerpt", "full"])
@pytest.mark.parametrize("separator", ["\n\n\n\n", "\n \n\t\n\n"])
def test_briefing_skips_blank_paragraphs_after_heading(tmp_path, show, separator):
    results = _site_tree(tmp_path)
    task = results.parent / "tasks" / "hard-review-alpha"
    heading, lead, rest = PROMPTS["hard-review-alpha"].strip().split("\n\n")
    (task / "prompt.md").write_text(heading + separator + lead + "\n\n" + rest)
    card = task / "track.toml"
    card.write_text(card.read_text() + f'\n[briefing]\nshow = "{show}"\n')

    files = build_site.build(results)
    page = files["races/hard-review-alpha/index.html"]
    assert '<div class="rc-brief-text"></div>' not in page
    if show == "excerpt":
        assert f'<div class="rc-brief-text">{html.escape(lead)}</div>' in page
        assert "Read it all" not in page
        assert rest not in page
    else:
        opening, disclosure = page.split("<details", 1)
        assert html.escape(lead) in opening
        assert html.escape(rest) in disclosure


@pytest.mark.parametrize("prompt_bytes", [None, b"\xff"])
def test_site_build_tolerates_unreadable_track_prompt(tmp_path, prompt_bytes):
    results = _site_tree(tmp_path)
    prompt = results.parent / "tasks" / "hard-review-alpha" / "prompt.md"
    if prompt_bytes is None:
        prompt.unlink()
    else:
        prompt.write_bytes(prompt_bytes)

    files = build_site.build(results)
    race = json.loads(files["data/races/hard-review-alpha.json"])
    assert race["track"] is None
    assert race["briefing"] == {"show": "full", "words": None}
    page = files["races/hard-review-alpha/index.html"]
    assert "On the track ·" not in page
    assert '<div class="rc-brief-text">' not in page
    for chip in site_races.sealed_circuit(lb.track_conditions()):
        assert f"<li>{html.escape(chip)}</li>" in page


def test_no_page_names_a_checkpoint_the_track_card_hides(tmp_path):
    results, files = _race_site(tmp_path)
    for name, text in _text_files(files):
        for sentinel in (*SENTINELS, "ANSWER_SENTINEL"):
            assert sentinel not in text, (name, sentinel)
        if name.endswith(".html"):
            assert "fact:" not in text, name
    # Disclosing a counted checkpoint by label names it; hidden and counted
    # checkpoints stay unnamed on every page.
    card = results.parent / "tasks" / "hard-review-alpha" / "track.toml"
    card.write_text(
        card.read_text().replace(
            'label = "COUNT_LABEL_SENTINEL"\ndisclose = "count"',
            'label = "COUNT_LABEL_SENTINEL"\ndisclose = "label"',
        )
    )
    shown = build_site.build(results)["races/hard-review-alpha/index.html"]
    assert "COUNT_LABEL_SENTINEL" in shown
    assert "HIDDEN_LABEL_SENTINEL" not in shown and "FACT_LABEL_SENTINEL" not in shown


def test_race_page_track_files_and_sealed_circuit_come_from_track_facts(tmp_path):
    results, files = _race_site(tmp_path)
    page = files["races/hard-review-alpha/index.html"]
    facts = lb.track_facts(
        results.parent / "tasks" / "hard-review-alpha", lb.load_results(results)
    )
    staged = facts["staged"]
    assert (staged["files"], staged["lines"]) == (2, 4)
    assert f"On the track · {staged['files']} files, {staged['lines']} lines" in page
    chips = site_races.sealed_circuit(facts["conditions"])
    assert facts["conditions"] == lb.track_conditions()
    assert chips[:4] == [
        "2 processor cores",
        "2 GiB memory",
        "256 processes at most",
        "60-minute time limit",
    ]
    for chip in chips:
        assert f"<li>{html.escape(chip)}</li>" in page
    # A race without a card has no staged counts, and the same sealed circuit.
    docs = files["races/docs-beta/index.html"]
    assert "On the track ·" not in docs
    for chip in chips:
        assert f"<li>{html.escape(chip)}</li>" in docs


def test_races_grid_awaits_trust_sign_off_without_cards(tmp_path):
    demoted = {BENCH: {"level": "self-reported", "evidence": [], "sign_off": None}}
    results = _site_tree(tmp_path, demoted)
    files = build_site.build(results)
    grid = files["races/index.html"]
    assert "<h1>Races are on their way.</h1>" in grid
    assert "rc-card" not in grid and "data-races-grid" not in grid
    assert not [name for name in files if re.fullmatch(r"races/.+/index\.html", name)]


@pytest.mark.parametrize(
    ("about", "description"),
    [
        (None, "Legacy title"),
        ({}, "Legacy title"),
        ({"hard": "No what field"}, "Legacy title"),
        ("invalid context", "Legacy title"),
        ({"what": None}, "Legacy title"),
        ({"what": ""}, "Legacy title"),
        ({"what": " \t\n"}, "Legacy title"),
        ({"what": 42}, "Legacy title"),
        ({"what": ["Review code"]}, "Legacy title"),
        ({"what": " Review code \n"}, "Review code"),
        ({"what": "Review <code> & contracts"}, "Review <code> & contracts"),
    ],
)
def test_race_card_description_handles_sparse_context(about, description):
    race = {
        "challenge": "review",
        "shortName": "X",
        "title": "Legacy title",
        "about": about,
        "rate": None,
        "k": 0,
        "n": 0,
        "entries": 0,
        "medianLapSeconds": None,
        "medianCostUsd": None,
        "stages": None,
    }
    card = site_races.race_card(race, "x/index.html")
    assert f'<p class="rc-title">{html.escape(description, quote=True)}</p>' in card
    race.pop("about")
    race.pop("title")
    assert '<p class="rc-title">' not in site_races.race_card(race, "x/index.html")


def test_card_stage_bars_mark_the_weakest_in_red():
    race = {
        "id": "hard-review-x",
        "challenge": "hard-review",
        "shortName": "X",
        "title": "T",
        "rate": 0.4,
        "k": 4,
        "n": 10,
        "entries": 3,
        "medianLapSeconds": 125.0,
        "medianCostUsd": 0.0421,
        "stages": {
            "checkpoints": [
                {"label": "Read", "recorded": 10, "clearRate": 0.9},
                {"label": "Verdict", "recorded": 10, "clearRate": 0.5},
                {"label": "Clean", "recorded": 10, "clearRate": 1.0},
            ],
            "moreChecks": 2,
        },
    }
    card = site_races.race_card(race, "x/index.html")
    assert re.findall(r'<li class="rc-stage([^"]*)">', card) == ["", " is-weak", ""]
    assert '<span class="rc-rate is-red">40%</span>' in card
    assert "and 2 more checks" in card
    assert "2:05 lap" in card and "$0.042 a run" in card
    race["stages"] = None
    assert "Stages not recorded yet." in site_races.race_card(race, "x/index.html")
    race.update(rate=None, k=0, n=0)
    uncounted = site_races.race_card(race, "x/index.html")
    assert 'data-rate=""' in uncounted
    assert '<span class="rc-rate">n/a</span>' in uncounted
    assert "0 of 0 runs" in uncounted


@pytest.mark.parametrize(
    ("task_id", "suite", "card", "name"),
    [
        ("coding-pr-not-found-terminal", "coding", None, "Pull request not found"),
        ("rca-fk-drain", "rca", None, "Foreign-key drain"),
        (
            "hard-review-decoy-job-leases",
            "hard-review",
            "Job lease circuit",
            "Decoy job leases",
        ),
        ("community-thing", "coding", "Thing circuit", "Thing circuit"),
        ("coding-pr-db-fix", "coding", None, "Pull request database fix"),
    ],
)
def test_short_names_spell_out_acronyms(task_id, suite, card, name):
    assert site_names.short_name(task_id, suite, card) == name


def test_every_local_task_has_a_short_name():
    tasks = Path(__file__).resolve().parents[1] / "tasks"
    races = {race.id: race for race in site_data.load_races(tasks).values()}
    for path in tasks.glob("*/task.toml"):
        race = races[path.parent.name]
        authored = site_names.SHORT_NAMES.get(race.id)
        if authored is None:
            assert race.has_card, race.id
            authored = lb.read_toml(path.with_name("track.toml")).get("name")
        assert isinstance(authored, str) and authored.strip(), race.id
        assert race.short_name == authored, race.id


# ---------------------------------------------------------------- explainer pages (PDW-09)

from paddock_site import community as site_community  # noqa: E402
from paddock_site import contact as site_contact  # noqa: E402
from paddock_site import dictionary as site_dictionary  # noqa: E402
from paddock_site import pit_lane as site_pit_lane  # noqa: E402
from paddock_site import rulebook as site_rulebook  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
CODE_BOX = re.compile(
    r'<div class="code">.*?<pre[^>]*><code>(.*?)</code></pre>', re.DOTALL
)


def _main(page: str) -> str:
    return _between(page, '<main class="wrap">', "</main>")


def _indented_in(code: str, source: str) -> bool:
    """``code`` appears in ``source`` line for line, at one common indent."""
    lines = code.split("\n")
    source_lines = source.splitlines()
    for start, line in enumerate(source_lines):
        indent = line[: len(line) - len(line.lstrip())]
        if line != indent + lines[0]:
            continue
        window = source_lines[start : start + len(lines)]
        if window == [(indent + x) if x else x.rstrip() for x in lines] or window == [
            indent + x for x in lines
        ]:
            return True
    return False


def test_pit_lane_commands_equal_the_readme_and_contributing_text():
    page = build_site.build(FIXTURE)["race-it-yourself/index.html"]
    boxes = [html.unescape(code) for code in CODE_BOX.findall(page)]
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    contributing = (REPO / "CONTRIBUTING.md").read_text(encoding="utf-8")
    runners = (REPO / "design" / "guide" / "race-it-yourself.md").read_text("utf-8")
    # Clone and install, the standalone config, the run, from-run, validate.
    assert len(boxes) == 3
    install, config, run = boxes
    from_run = site_pit_lane.command(site_pit_lane.COMMANDS["from-run"])
    validate = site_pit_lane.command(site_pit_lane.COMMANDS["validate"])
    assert (
        f'href="{layout.REPO_URL}/blob/main/CONTRIBUTING.md#submit-results-a-run-bundle">Convert and check your run bundle</a>'
        in page
    )
    assert install.startswith(
        "git clone https://github.com/laceyenterprises/agentpaddock"
    )
    assert _indented_in(install, readme.split("## Quick start", 1)[1])
    # The README's runner section lives in the guide the README links to.
    assert "design/guide/race-it-yourself.md#runners-pdk-01" in readme
    assert config.startswith('runner = "standalone"') and "[standalone]" in config
    assert _indented_in(config, runners)
    bundle = contributing.split("## Submit results: a run bundle", 1)[1].split(
        "\n## ", 1
    )[0]
    assert "python3 -m gym.cli run" in run and _indented_in(run, bundle)
    assert "scripts/leaderboard.py from-run" in from_run and _indented_in(
        from_run, bundle
    )
    assert "leaderboard.py validate" in validate and _indented_in(validate, bundle)
    # Six steps, one copy button per code box, and the fallback in the script.
    main = _main(page)
    assert main.count('<li class="step"') == 6
    assert main.count('class="copy"') == len(boxes)
    script = build_site.build(FIXTURE)["paddock.js"]
    assert "Select and copy" in script and "execCommand('copy')" in script
    # A tap on the card advances, except inside a code box.
    assert "closest('.code, a, button, summary')" in script


def test_pit_lane_pager_labels_follow_the_step_headings():
    page = build_site.build(FIXTURE)["race-it-yourself/index.html"]
    chips = _between(page, '<div class="pager"', "</div>")
    headings = re.findall(r"<h3>(.*?)</h3>", _main(page))
    assert len(headings) == 6
    for number, title in enumerate(headings, start=1):
        assert f'aria-label="Step {number}: {title}"' in chips
        assert f'>{number}<span class="pager-title"> · {title}</span></button>' in chips


def test_pit_lane_styles_keep_chips_compact_and_copy_above_code():
    css = build_site.build(FIXTURE)["paddock.css"]
    pager = _between(css, ".steps-live .pager {", "}")
    assert "display: flex" in pager and "flex-wrap: wrap" in pager
    assert "grid-template-columns" not in pager
    chip = _between(css, "\n.pager .chip {", "}")
    assert "text-overflow: ellipsis" in chip
    assert ".pager-title { display: none;" in css
    assert ".pager-title { display: inline; }" in css
    current = _between(css, '.pager .chip[aria-current="step"] {', "}")
    assert "color: var(--paper)" in current
    copy = _between(css, ".copy {", "}")
    assert "bottom:" not in copy and "position: absolute" not in copy
    pre = _between(css, ".code pre {", "}")
    assert "padding: 18px;" in pre and "overflow-x: auto" in pre
    assert "\n.steps h3 {" not in css
    assert ".step-head h3 {" in css


def test_pit_lane_refuses_a_missing_source_block(tmp_path):
    (tmp_path / "README.md").write_text("# Title\n\n## Quick start\n\nNo code.\n")
    with pytest.raises(site_pit_lane.SourceError):
        site_pit_lane.command(site_pit_lane.COMMANDS["install"], tmp_path)
    text = "## A\n\n1. Step:\n\n   ```bash\n   one \\\n     two\n   ```\n\n## B\n\n```\nthree\n```\n"
    assert site_pit_lane.fenced_blocks(text, "## A") == ["one \\\n  two"]


def test_pit_lane_keeps_source_anchors_internal_and_links_the_contributing_guide():
    page = build_site.build(FIXTURE)["race-it-yourself/index.html"]
    repo = "https://github.com/laceyenterprises/agentpaddock/blob/main/"
    expected = (
        "README.md#quick-start",
        "design/guide/race-it-yourself.md#runners-pdk-01",
        "design/guide/race-it-yourself.md#runners-pdk-01",
        "CONTRIBUTING.md#submit-results-a-run-bundle",
        "CONTRIBUTING.md#submit-results-a-run-bundle",
        "CONTRIBUTING.md#trust-levels",
    )
    for number, target in enumerate(expected, start=1):
        step = _between(page, f'id="step-{number}"', '<div class="step-foot">')
        citations = re.findall(r'<p class="from">From <a href="([^"]+)">', step)
        assert citations == []
        source = site_pit_lane.STEPS[number - 1].source
        if source is None:
            source = site_pit_lane.COMMANDS[
                (site_pit_lane.STEPS[number - 1].commands or ("from-run",))[0]
            ]
        assert source.href == repo + target
    results_step = _between(page, 'id="step-5"', "</li>")
    assert not CODE_BOX.findall(results_step)
    assert "#submit-results-a-run-bundle" in results_step


def test_every_dictionary_term_has_a_sprite_symbol_and_the_index_is_covered():
    index = json.loads(
        (REPO / "design" / "glyphs" / "index.json").read_text(encoding="utf-8")
    )
    terms = site_dictionary.terms(54)
    assert [t.glyph for t in terms] == [
        item["id"]
        for item in index
        if item["group"] not in site_dictionary.SKIPPED_GROUPS
    ]
    assert {t.glyph for t in terms} <= PUBLISHED_GLYPHS
    page = build_site.build(FIXTURE)["dictionary/index.html"]
    main = _main(page)
    for term in terms:
        card = _between(main, f'id="term-{term.glyph}">', "</li>")
        assert f'<use href="#{term.glyph}"/>' in card, term.glyph
        assert f"<h3>{html.escape(term.term)}</h3>" in card, term.glyph
    # The contact glyph is a term of its own, and it leads to the contact page.
    pit_board = _between(main, 'id="term-pit-board">', "</li>")
    assert 'href="../contact/index.html"' in pit_board
    assert "Where you meet it: Contact and about" in pit_board
    # The empty route path names Home; it must not become an empty href.
    for glyph in ("mileage", "team-radio"):
        card = _between(main, f'id="term-{glyph}">', "</li>")
        assert 'href="../index.html"' in card, glyph
        assert "Where you meet it: Home" in card, glyph
    # Search and group chips ride on the script; the content reads without it.
    assert 'type="search"' in main and 'data-chips="group"' in main
    assert "Race calendar" in main


def test_dictionary_calendar_count_comes_from_the_site_data():
    assert "All 7 races" in site_dictionary.terms(7)[15].meaning
    assert not re.search(r"\d", site_dictionary.terms(0)[15].meaning)


@pytest.mark.parametrize(
    "meaning",
    ["Literal {name}", "Literal {", "Literal }", "Literal {calendar}"],
)
def test_dictionary_fallback_meanings_preserve_braces(tmp_path, meaning):
    index = tmp_path / "index.json"
    index.write_text(
        json.dumps(
            [{"id": "new-term", "group": "cast", "meaning": f"New term: {meaning}"}]
        ),
        encoding="utf-8",
    )
    (term,) = site_dictionary.terms(7, index)
    assert term.term == "New term"
    assert term.meaning == meaning


def test_every_rule_restates_a_source_section_that_exists():
    rules = site_rulebook.rules(54)
    assert len(rules) == 16
    assert {r.glyph for r in rules} <= PUBLISHED_GLYPHS
    methodology = build_site.build(FIXTURE)["methodology.html"]
    for rule in rules:
        source = rule.source
        if source.document == site_rulebook.METHODOLOGY:
            assert f"<h3>{source.section}</h3>" in methodology, rule.title
            continue
        text = (REPO / source.document).read_text(encoding="utf-8")
        headings = {
            line.lstrip("#").strip()
            for line in text.splitlines()
            if line.startswith("#")
        }
        assert source.section in headings, (rule.title, source)
    main = _main(build_site.build(FIXTURE)["rulebook/index.html"])
    assert main.count('<details class="rule">') == 16
    assert 'class="from"' not in main
    assert "contributing-md" not in main
    assert (
        f'href="{layout.REPO_URL}/blob/main/CONTRIBUTING.md">the contributing guide</a>'
        in main
    )
    assert 'href="../methodology.html"' in main


def test_contact_page_has_the_pit_board_the_mailto_and_the_challenge_subject():
    page = build_site.build(FIXTURE)["contact/index.html"]
    main = _main(page)
    hero = _between(main, '<div class="page-hero explain-hero">', "</div>")
    assert '<use href="#pit-board"/>' in hero
    assert '<use href="#team-radio"/>' not in main
    assert 'href="mailto:hello@agentpaddock.ai"' in main
    assert 'href="mailto:hello@agentpaddock.ai?subject=Result%20challenge"' in main
    assert 'href="https://github.com/laceyenterprises/agentpaddock/issues"' in main
    assert f"run by {LACEY_LINK}." in main
    for title in (
        "Ask about the program",
        "Challenge a result",
        "Suggest a race or an entry",
        "Race it yourself",
    ):
        assert f"<h3>{title}</h3>" in main, title
    assert 'id="about"' in main
    # The footer's two lines are on this page too, and it links Contact and about.
    footer = _between(page, '<footer class="footer">', "</footer>")
    assert layout.FOOTER_DISCLAIMER in footer and layout.FOOTER_INDEPENDENCE in footer
    assert ">Contact and about</a>" in footer


def test_community_shows_examples_until_real_records_exist(tmp_path):
    results = _site_tree(tmp_path)
    files = build_site.build(results)
    main = _main(files["community/index.html"])
    # The fork document is self-reported: a real card with its badge, no empty state.
    # Driver, then car, each bold behind its glyph; the raw route id is not shown.
    assert (
        f"{site_views.driver_tag('bolt/coder-small')} · {site_views.car_tag('gamma-cli')}"
        in main
    )
    assert "<b>bolt/coder-small</b>" not in main
    assert "The board is empty for now" not in main
    assert '<span class="badge badge-self badge-sm">' in main
    community = json.loads(files["data/community.json"])
    real = [e for e in community["entries"] if e["trust"] != "paddock-run"]
    assert main.count('class="tile result"') == len(real) + 1  # board + fork tab
    for entry in real:
        assert f"<b>{entry['k']} of {entry['n']}</b>" in main
    # Without a community record: the honest empty state and examples only.
    data = {
        "data/community.json": {
            **community,
            "documents": [
                d for d in community["documents"] if d["trust"] == "paddock-run"
            ],
            "entries": [e for e in community["entries"] if e["trust"] == "paddock-run"],
        }
    }
    route = next(r for r in build_site.ROUTES if r.path == "community/")
    empty = site_community.body(route, data)
    assert "The board is empty for now" in empty
    assert 'class="tile result"' not in empty
    assert empty.count('<span class="tag-example">EXAMPLE</span>') == 3
    assert 'href="../race-it-yourself/index.html"' in empty
    # Tabs and the trust ladder with every badge.
    for key in ("entries", "tracks", "forks"):
        assert f'role="tabpanel" id="tab-{key}"' in empty
    ladder = _between(empty, '<ol class="ladder">', "</ol>")
    assert [label for label, _c, _m in site_community.kit.TRUST.values()] == [
        "Self-reported",
        "Re-graded",
        "Reproduced",
        "Paddock run",
    ]
    for label, _css, _meaning in site_community.kit.TRUST.values():
        assert f"</svg>{label}</span>" in ladder


def test_explainer_page_numbers_come_from_the_site_data(tmp_path):
    files = build_site.build(_site_tree(tmp_path))
    races = json.loads(files["data/races.json"])["basis"]["calendarRaces"]
    assert races > 0
    assert f"a fixed calendar of {races} tasks" in files["contact/index.html"]
    assert (
        f"{races} races is a small sample, and the range says how sure the board can be."
        in files["rulebook/index.html"]
    )
    assert f"All {races} races, grouped by challenge" in files["dictionary/index.html"]
    assert site_contact.CHALLENGE_SUBJECT == "Result challenge"


# ---------------------------------------------------------------- home (PDW-04)

from paddock_site import home as site_home  # noqa: E402
from paddock_site import site_config  # noqa: E402

#: Numbers and names the prototype shows as samples; the real page computes its own.
PROTOTYPE_SAMPLES = (
    "96.3%",
    "52 of the 54",
    "17.9%",
    "Tool calls v2",
    "$0.035",
    "$0.285",
    "GPT-6.1 Sol",
    "Gemini 3.8 Flash",
    "Qwen 3.8 27B",
    "87.5% to 99.0%",
)


def _home(files) -> str:
    return _between(files["index.html"], '<main class="wrap">', "</main>")


def _readme_footer_lines() -> list[str]:
    readme = (WEB_DESIGN / "README.md").read_text(encoding="utf-8")
    bullet = readme.split("**Every page's footer**", 1)[1].split("\n- **", 1)[0]
    lines = re.findall(r'"([^"]+)"', " ".join(bullet.split()))
    assert len(lines) == 2, lines
    return lines


def test_home_builds_from_the_site_data_fixtures(tmp_path):
    results = _site_tree(tmp_path)
    files = build_site.build(results)
    assert build_site.build(results) == files
    main = _home(files)
    standings = json.loads(files["data/standings.json"])
    races = json.loads(files["data/races.json"])
    # The photo finish names the tied leaders from the data.
    leaders = [e for e in standings["entries"] if e["place"] == 1]
    assert len(leaders) == 2 and all(e["tie"] for e in leaders)
    finish = _between(main, '<section class="home-pf">', "</section>")
    assert "A photo finish." in finish
    assert (
        f"Two entries finished {leaders[0]['k']} of the {leaders[0]['n']} races."
        in finish
    )
    for leader in leaders:
        assert site_home.entry_html(leader) in finish
    assert finish.count('<a class="home-leader" href="standings/index.html">') == 2
    assert site_home.pct(leaders[0]["rate"]) in finish
    # The hardest race and the challenge row read races.json.
    calendar = [r for r in races["races"] if r["calendar"]]
    hardest = min(calendar, key=lambda r: r["rate"])
    card = _between(main, '<a class="home-card home-card-dark"', "</a>")
    assert (
        html.escape(hardest["name"]) in card and site_home.pct(hardest["rate"]) in card
    )
    assert f"of {hardest['n']} runs finished" in card
    for row in races["challenges"]:
        members = [r for r in calendar if r["challenge"] == row["challenge"]]
        assert row["races"] == len(members)
        assert (row["k"], row["n"]) == (
            sum(r["k"] for r in members),
            sum(r["n"] for r in members),
        )
        label = site_glyphs.RACE_TYPES[row["challenge"]][0]
        assert f"{label} · {site_home.pct(row['rate'])} average pass rate" in main
    # The hardest challenge is preselected; its detail teaches the lesson
    # its numbers show instead of restating the heading.
    pressed = re.findall(
        r'<button type="button" class="challenge-card" data-pick="challenge" '
        r'aria-pressed="true".*?<span class="challenge-name">([^<]+)</span>',
        main,
    )
    assert pressed == ["Hard review"]
    assert "The hardest challenge." not in main
    # This calendar has no Hard fix race to compare with, so no lesson.
    assert "hard-fix" not in {row["challenge"] for row in races["challenges"]}
    assert "Agents review worse than they fix" not in main
    # No prototype sample value reaches the page.
    text = " ".join(" ".join(Text(main).text).split())
    for sample in PROTOTYPE_SAMPLES:
        assert sample not in text, sample
    assert "Learn the paddock in 60 seconds." in main
    assert "Seven challenges. One is brutal." in main


def _challenge_row(challenge: str, k: int, n: int) -> dict:
    lo, hi = lb.wilson(k, n)
    return {
        "challenge": challenge,
        "races": 3,
        "n": n,
        "k": k,
        "rate": k / n,
        "lo": lo,
        "hi": hi,
    }


def _review_panel(rows: list[dict]) -> str:
    main = site_home.challenges({"challenges": rows})
    panels = re.findall(
        r'<div class="home-detail-panel" data-panel="challenge">(.*?)</div>', main
    )
    return panels[list(site_glyphs.RACE_TYPES).index("hard-review")]


def test_hard_review_lesson_follows_the_challenge_data():
    review, fix = (
        _challenge_row("hard-review", 60, 100),
        _challenge_row("hard-fix", 90, 100),
    )
    coding = _challenge_row("coding", 80, 100)
    panel = _review_panel([coding, fix, review])
    assert (
        f"Agents review worse than they fix: {site_home.pct(review['rate'])} here, "
        f"{site_home.pct(fix['rate'])} on hard fixes." in panel
    )
    lesson = "Agents review worse than they fix"
    # Hard review no longer below Hard fix: the line is dropped.
    level = _challenge_row("hard-fix", 60, 100)
    assert lesson not in _review_panel([coding, level, review])
    # Below on the dot but the honest ranges overlap: no winner, no line.
    close = _challenge_row("hard-fix", 66, 100)
    assert close["rate"] > review["rate"] and close["lo"] <= review["hi"]
    assert lesson not in _review_panel([coding, close, review])
    # Another challenge is the lowest: Hard review is not the hardest, no line.
    worst = _challenge_row("coding", 40, 100)
    assert lesson not in _review_panel([worst, fix, review])
    # No Hard fix row to compare against: no line.
    assert lesson not in _review_panel([coding, review])
    # Nothing restates the heading in any panel.
    assert "The hardest challenge." not in site_home.challenges(
        {"challenges": [coding, fix, review]}
    )


def test_home_challenges_link_to_their_filtered_calendar(tmp_path):
    files = build_site.build(_site_tree(tmp_path))
    main = _home(files)
    rows = {
        row["challenge"]: row
        for row in json.loads(files["data/races.json"])["challenges"]
    }
    tiles = re.findall(r'<button[^>]*class="challenge-card"[^>]*>', main)
    panels = re.findall(
        r'<div class="home-detail-panel" data-panel="challenge">(.*?)</div>', main
    )
    assert len(tiles) == len(panels) == len(site_glyphs.RACE_TYPES)
    for slug, tile, panel in zip(site_glyphs.RACE_TYPES, tiles, panels):
        address = f"races/?challenge={slug}"
        assert f'data-challenge="{slug}"' in tile
        assert f'data-races-url="{address}"' in tile
        if slug in rows:
            count = rows[slug]["races"]
            words = f"{count} {'race' if count == 1 else 'races'} on the calendar"
        else:
            words = "No race of this challenge is on the calendar yet"
        assert f'<a href="{address}">{words}</a>' in panel


def test_home_challenge_picker_navigates_only_when_already_selected():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required to execute the home JavaScript")
    picker = site_home.SCRIPT.split("  function picker(", 1)[1].split(
        "  // The challenge row:", 1
    )[0]
    script = (
        """
const assert = require('node:assert/strict');
function button(selected, slug) {
  return {
    attrs: {'aria-pressed': String(selected), 'data-races-url': 'races/?challenge=' + slug},
    getAttribute(key) { return this.attrs[key]; },
    setAttribute(key, value) { this.attrs[key] = value; },
    addEventListener(event, callback) { this[event] = callback; }
  };
}
var buttons = [button(true, 'hard-review'), button(false, 'docs')];
var panels = [{}, {}], navigations = [];
var root = {querySelectorAll(selector) {
  if (selector.includes('"cast"')) return [];
  return selector.includes('data-pick') ? buttons : panels;
}};
var window = {location: {assign(url) { navigations.push(url); }}};
var each = (items, fn) => items.forEach(fn);
var enter = () => {};
function picker("""
        + picker
        + """
assert.deepEqual(panels.map(p => p.hidden), [false, true]);
buttons[0].click();
assert.deepEqual(navigations, ['races/?challenge=hard-review']);
navigations.length = 0;
buttons[1].click();
assert.deepEqual(navigations, []);
assert.deepEqual(buttons.map(b => b.attrs['aria-pressed']), ['false', 'true']);
assert.deepEqual(panels.map(p => p.hidden), [true, false]);
buttons[1].click();
assert.deepEqual(navigations, ['races/?challenge=docs']);
"""
    )
    subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True, timeout=10
    )


#: A minimal DOM for the races grid script: elements with attributes, events
#: and a ``hidden`` property, and NodeList-like query results.
_RACES_DOM = """
const assert = require('node:assert/strict');
// NodeList-like query results have indexed items and forEach, but no filter.
function nodeList(items) {
  return Object.assign({length: items.length, forEach: items.forEach.bind(items)}, items);
}
function element(attrs = {}) {
  return {
    attrs, hidden: false, events: {},
    style: {removeProperty() {}, setProperty() {}},
    getAttribute(key) { return this.attrs[key]; },
    setAttribute(key, value) { this.attrs[key] = value; },
    addEventListener(event, callback) { this.events[event] = callback; },
    focus() { document.activeElement = this; }
  };
}
"""


@pytest.mark.parametrize("challenge", ["hard-review", "docs", "unknown", None])
def test_races_script_reads_and_updates_the_challenge_address(challenge):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required to execute the races JavaScript")
    harness = (
        _RACES_DOM
        + """
var chips = ['all', 'hard-review', 'docs'].map(c => element({'data-challenge': c}));
var sorts = ['hard', 'name'].map(s => element({'data-sort': s}));
var group = element();
group.querySelectorAll = () => nodeList(chips);
chips.forEach(c => c.parentNode = group);
sorts.forEach(s => s.parentNode = element());
var cards = ['docs', 'hard-review', 'hard-review', 'docs'].map((c, i) =>
  element({'data-challenge': c, 'data-rate': String(i), 'data-name': String(4 - i)}));
var grid = element({'data-first': '2'});
grid.querySelectorAll = () => nodeList(cards);
grid.appendChild = () => {};
var scroll = element();
scroll.parentNode = element();
var controls = element();
controls.querySelectorAll = s => nodeList(s === '[data-challenge]' ? chips : sorts);
controls.querySelector = () => scroll;
var more = element();
var document = {querySelector(s) {
  return {'[data-races-grid]': grid, '[data-races-controls]': controls,
    '[data-races-more]': more}[s] || null;
}};
var address = new URL('https://example.com/races/?keep=yes#calendar');
var challenge = JSON.parse(process.argv[1]);
if (challenge !== null) address.searchParams.set('challenge', challenge);
var replacements = [];
var window = {
  location: {href: address.href},
  history: {replaceState(state, title, url) {
    replacements.push(url);
    window.location.href = url;
  }},
  addEventListener() {}
};
var getComputedStyle = () => ({getPropertyValue: () => '1'});
"""
    )
    assertions = """
var expected = ['docs', 'hard-review'].includes(challenge) ? challenge : 'all';
assert.equal(chips.find(c => c.attrs['aria-checked'] === 'true').attrs['data-challenge'], expected);
assert.equal(cards.filter(c => !c.hidden).length, 2);
assert.ok(cards.filter(c => !c.hidden).every(c =>
  expected === 'all' || c.attrs['data-challenge'] === expected));
assert.equal(replacements.length, 0);
chips[2].events.click();
assert.equal(new URL(window.location.href).searchParams.get('challenge'), 'docs');
assert.equal(new URL(window.location.href).searchParams.get('keep'), 'yes');
assert.equal(new URL(window.location.href).hash, '#calendar');
assert.ok(cards.filter(c => !c.hidden).every(c => c.attrs['data-challenge'] === 'docs'));
document.activeElement = chips[2];
group.events.keydown({key: 'ArrowRight', preventDefault() {}});
assert.equal(chips[0].attrs['aria-checked'], 'true');
assert.equal(new URL(window.location.href).searchParams.has('challenge'), false);
assert.equal(cards.filter(c => !c.hidden).length, 2);
more.events.click();
assert.equal(cards.filter(c => !c.hidden).length, cards.length);
sorts[1].events.click();
assert.equal(cards.filter(c => !c.hidden).length, cards.length);
"""
    subprocess.run(
        [node, "-e", harness + site_races.SCRIPT + assertions, json.dumps(challenge)],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )


def test_home_fuel_card_compares_a_shared_finish(tmp_path):
    standings = {
        "entries": [
            {
                "id": "a",
                "driver": "d/one",
                "car": "pi",
                "map": "default",
                "place": 1,
                "costPerPass": 0.04,
            },
            {
                "id": "b",
                "driver": "d/two",
                "car": "pi",
                "map": "high",
                "place": 1,
                "costPerPass": 0.32,
            },
            {
                "id": "c",
                "driver": "d/three",
                "car": "codex",
                "map": "low",
                "place": 3,
                "costPerPass": 0.01,
            },
        ]
    }
    card = site_home.fuel_card(standings)
    assert "Same finish. 8× the mileage." in card
    # Each entry names its driver, car and engine map in bold behind their
    # glyphs; a default map with no recorded setting says so. The card is a
    # link, so the map carries no info button: the standings it leads to explain it.
    pi, tag, driver = (
        site_views.car_tag("pi"),
        site_views.map_tag,
        site_views.driver_tag,
    )
    assert (
        f"{driver('d/one')} in {pi} · {tag('default', 'pi', 'd/one', explain=False)} "
        "passes a race for $0.040." in card
    )
    assert ">not</span> recorded</b>" in card
    assert "map-info" not in card and "<button" not in card
    assert "Pi default" not in card
    assert f"{driver('d/two')} in {pi} · {tag('high', 'pi')} pays $0.320." in card
    # Without two priced entries sharing a place, the card makes no comparison.
    alone = site_home.fuel_card({"entries": standings["entries"][1:]})
    assert "Same finish" not in alone and "The fuel bill." in alone
    free = site_home.fuel_card(
        {"entries": [dict(standings["entries"][0], costPerPass=0.0)]}
    )
    assert "best-placed priced entry" in free


def test_home_without_trusted_results_says_so(tmp_path):
    demoted = {BENCH: {"level": "self-reported", "evidence": [], "sign_off": None}}
    main = _home(build_site.build(_site_tree(tmp_path, demoted)))
    assert "The grid is forming." in main and "home-leader" not in main
    assert "Not decided yet" in main
    assert "a fixed calendar of tasks" in main
    # The committed leaderboard fixture is not trusted either, and still builds.
    assert "The grid is forming." in _home(build_site.build(FIXTURE))


@pytest.mark.parametrize(
    ("finishes", "dnfs", "expected"),
    [
        (1, 3, ["passed", "dnf", "dnf", "dnf"]),
        (0, 3, ["dnf", "dnf", "dnf"]),
        (3, 0, ["passed", "passed", "passed"]),
        (0, 0, []),
        (3, 1, ["passed", "dnf", "passed", "passed"]),
        (3, 3, ["passed", "dnf", "passed", "dnf"]),
        (1, 6, ["passed", "dnf", "dnf", "dnf"]),
    ],
)
def test_home_sample_ticks_fill_budget_with_unpaired_results(finishes, dnfs, expected):
    entries = {}
    for i in range(max(finishes, dnfs)):
        entries[str(i)] = {
            "driver": f"Driver {i}",
            "car": "Car",
            "races": [
                {
                    "calendar": True,
                    "passed": passed,
                    "challenge": "coding",
                    "name": f"Race {i}",
                }
                for passed, count in ((True, finishes), (False, dnfs))
                if i < count
            ],
        }
    standings = {"entries": [{"id": key} for key in entries]}
    ticks = site_home.sample_ticks(standings, entries)
    assert [tick["kind"] for tick in ticks] == expected + ["rerun"]
    assert len({(tick["who"], tick["kind"]) for tick in ticks}) == len(ticks)


def test_home_ticker_drops_prototype_kinds_and_preserves_supported_flags():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required to execute the ticker JavaScript")
    # Execute the emitted normalizer, using its actual alias and flag tables.
    tables = site_home.SCRIPT.split("  var FLAGS = ", 1)[1].split("  var stamp =", 1)[0]
    normalizer = site_home.SCRIPT.split("  var text = function", 1)[1].split(
        "  var samples = [];", 1
    )[0]
    script = (
        "var FLAGS = "
        + tables
        + "var each = function (list, fn) { list.forEach(fn); };\n"
        + "var text = function"
        + normalizer
        + """
var tick = function (kind, extra) {
  return Object.assign({kind: kind, who: 'Driver in Car', what: 'Run'}, extra);
};
var invalid = Object.getOwnPropertyNames(Object.prototype).concat(['unknown']);
var rejected = clean(invalid.map(function (kind) { return tick(kind); }));
var aliases = clean(Object.keys(KINDS).map(function (kind) { return tick(kind.toUpperCase()); }));
var reruns = clean([
  tick('dnf', {infra: true}), tick('constructor', {infrastructure: true}),
  tick('__proto__', {rerun: true}), tick('unknown', {flagName: 'RED · RERUN'})
]);
var mixed = clean([tick('passed'), tick('constructor'), tick('__proto__'), tick('dnf')]);
console.log(JSON.stringify({rejected: rejected, aliases: aliases, reruns: reruns, mixed: mixed}));
"""
    )
    result = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True, timeout=10
    )
    normalized = json.loads(result.stdout)
    assert normalized["rejected"] == []
    assert [t["kind"] for t in normalized["aliases"]] == list(
        site_home.TICK_ALIASES.values()
    )
    assert [t["kind"] for t in normalized["reruns"]] == ["rerun"] * 4
    assert [t["kind"] for t in normalized["mixed"]] == ["passed", "dnf"]
    assert all(
        tick["kind"] in site_home.TICK_FLAGS
        for ticks in normalized.values()
        for tick in ticks
    )


@pytest.mark.parametrize(
    "samples", [[], [{"kind": "passed", "who": "Driver", "what": "Run"}]]
)
def test_home_ticker_without_layers_exits_cleanly(samples):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required to execute the ticker JavaScript")
    script = (
        """
var ticker = {
  querySelector: function () { return {querySelectorAll: function () { return []; }}; },
  getAttribute: function () { return JSON.stringify("""
        + json.dumps(samples)
        + """); }
};
var root = {
  querySelectorAll: function () { return []; },
  querySelector: function (selector) { return selector === '[data-ticker]' ? ticker : null; }
};
var document = {querySelector: function () { return root; }};
var window = {};
"""
        + site_home.SCRIPT
    )
    subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True, timeout=10
    )


def test_home_ticker_rebuilds_live_layers_without_replace_children():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required to execute the ticker JavaScript")
    rebuild = site_home.SCRIPT.split("  function rebuild(list) {", 1)[1].split(
        "  document.addEventListener", 1
    )[0]
    script = (
        """
const assert = require('node:assert/strict');
var old = {}, children = [old], layers = [], ticks = [], at = 1;
var stack = {
  get firstChild() { return children[0]; },
  removeChild: function (child) { assert.equal(child, children.shift()); },
  appendChild: function (child) { children.push(child); }
};
var FLAGS = {passed: ['flag-checkered', 'CHECKERED'], dnf: ['dnf', 'DNF']};
var template = {cloneNode: function () {
  var fields = {};
  return {fields: fields, querySelector: function (selector) {
    return fields[selector] = {setAttribute: function (key, value) { this[key] = value; }};
  }};
}};
var activate = function (layer, active) { layer.active = active; };
var each = function (list, fn) { Array.prototype.forEach.call(list, fn); };
var timer = 42, cleared, remaining = 0, synced = 0;
var clearTimeout = function (id) { cleared = id; };
var TICK_FIRST_MS = 3500;
var syncTicker = function () { synced += 1; };
function rebuild(list) {
"""
        + rebuild
        + """
var live = [
  {kind: 'passed', who: 'Driver', what: 'Run', when: 'Now'},
  {kind: 'dnf', who: 'Other', what: 'Failed run', when: 'Earlier'}
];
rebuild(live);
assert.equal(at, 0);
assert.equal(children.length, 2);
assert.ok(!children.includes(old));
children.forEach(function (layer, i) {
  assert.equal(layer.active, i === 0);
  assert.equal(layer.fields['[data-flag] use'].href, '#' + FLAGS[live[i].kind][0]);
  assert.equal(layer.fields['[data-flag-name]'].textContent, FLAGS[live[i].kind][1]);
  ['who', 'what', 'when'].forEach(function (field) {
    assert.equal(layer.fields['[data-' + field + ']'].textContent, live[i][field]);
  });
});
assert.equal(cleared, 42);
assert.equal(timer, null);
assert.equal(remaining, TICK_FIRST_MS);
assert.equal(synced, 1);
rebuild(live.slice(0, 1));
assert.equal(children.length, 1);
assert.equal(children[0].active, true);
assert.equal(remaining, TICK_FIRST_MS);
"""
    )
    subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True, timeout=10
    )


def test_home_ticker_stacks_and_crossfades_without_motion():
    css = site_home.CSS
    assert ".home-ticks { display: grid; }" in css
    tick = css.split(".home-tick {", 1)[1].split("}", 1)[0]
    assert "grid-area: 1 / 1" in tick
    assert "opacity: 0" in tick and "visibility: hidden" in tick
    assert "transition: opacity .6s var(--ease), visibility 0s linear .6s" in tick
    assert "transform" not in tick and "animation" not in tick
    reduced = css.split("@media (prefers-reduced-motion: reduce)", 1)[1]
    assert ".home-tick { transition: none; }" in reduced
    assert "enter(tick)" not in site_home.SCRIPT


def test_home_ticker_dwell_gives_longer_text_more_reading_time():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required to execute the ticker JavaScript")
    dwell = site_home.SCRIPT.split("  var TICK_FIRST_MS", 1)[1].split(
        "  function activate", 1
    )[0]
    result = subprocess.run(
        [
            node,
            "-e",
            "var TICK_FIRST_MS"
            + dwell
            + """
console.log(JSON.stringify([0, 60, 61, 100, 1000].map(function (n) {
  var hold = tickDwell({who: 'x'.repeat(Math.floor(n / 2)), what: 'y'.repeat(Math.ceil(n / 2))});
  require('node:assert/strict').ok(TICK_FIRST_MS < hold);
  return hold;
})));
""",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    holds = json.loads(result.stdout)
    assert holds == [4500, 4500, 4520, 5300, 6000]
    assert all(4500 <= hold <= 6000 for hold in holds)


def test_home_ticker_pauses_and_resumes_the_remaining_reading_time():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required to execute the ticker JavaScript")
    timer = site_home.SCRIPT.split("  var ticks = samples, at = 0;", 1)[1].split(
        "  function rebuild", 1
    )[0]
    script = (
        """
const assert = require('node:assert/strict');
var now = 0, jobs = new Map(), next = 0;
var performance = {now: () => now};
var setTimeout = (fn, delay) => { jobs.set(++next, {fn, due: now + delay}); return next; };
var clearTimeout = id => jobs.delete(id);
function advance(ms) {
  now += ms;
  for (const [id, job] of jobs) if (job.due <= now) { jobs.delete(id); job.fn(); }
}
var reduce = false, document = {hidden: false}, window = {};
var samples = [{who: 'Driver', what: 'Run'}, {who: 'Other', what: 'Run'}];
var layers = samples.map(() => ({
  classList: {toggle: function (_, active) { this.active = active; }},
  setAttribute: function (key, value) { this[key] = value; },
  toggleAttribute: function (key, value) { this[key] = value; }
}));
var ticks = samples, at = 0;
"""
        + timer
        + """
syncTicker();
assert.ok(TICK_FIRST_MS < tickDwell(samples[0]));
// Pausing the first hold preserves its remainder.
advance(1000);
hovering = true; syncTicker();
advance(30000); assert.equal(at, 0);
hovering = false; syncTicker();
advance(2499); assert.equal(at, 0);
advance(1); assert.equal(at, 1);
assert.equal(layers[0]['aria-hidden'], 'true');
assert.equal(layers[0].inert, true);
assert.equal(layers[1]['aria-hidden'], 'false');
assert.equal(layers[1].inert, false);
// The incoming run gets its full dwell after the fade.
advance(5099); assert.equal(at, 1);
advance(1); assert.equal(at, 0);
for (const reason of ['hovering', 'focused', 'hidden', 'offscreen', 'reduce']) {
  advance(1000);
  const before = at;
  function pause(value) {
    if (reason === 'hovering') hovering = value;
    if (reason === 'focused') focused = value;
    if (reason === 'hidden') document.hidden = value;
    if (reason === 'offscreen') onScreen = !value;
    if (reason === 'reduce') reduce = value;
    syncTicker();
  }
  pause(true); advance(30000); assert.equal(at, before);
  pause(false); advance(4099); assert.equal(at, before);
  advance(1); assert.equal(at, (before + 1) % ticks.length);
}
"""
    )
    subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True, timeout=10
    )


def test_home_ticker_reads_the_configured_feed_and_falls_back_to_labelled_samples(
    tmp_path,
):
    results = _site_tree(tmp_path)
    main = _home(build_site.build(results))
    ticker = _between(main, '<section class="home-ticker"', "</section>")
    feed = re.search(r'data-feed="([^"]*)"', ticker)[1]
    assert (
        feed == site_config.DEFAULT_LIVE_FEED_URL == "https://api.agentpaddock.ai/live"
    )
    assert 'data-source="sample"' in ticker
    assert (
        f'<span class="home-ticker-stamp" data-stamp>{site_home.SAMPLE_STAMP}</span>'
        in ticker
    )
    assert site_home.SAMPLE_STAMP == "Sample runs"
    samples = json.loads(html.unescape(re.search(r'data-samples="([^"]*)"', ticker)[1]))
    kinds = [tick["kind"] for tick in samples]
    assert set(kinds) == {"passed", "dnf", "rerun"} and kinds[-1] == "rerun"
    standings = json.loads(build_site.build(results)["data/standings.json"])
    names = {site_home.entry_name(e) for e in standings["entries"]}
    assert all(t["who"] in names for t in samples if t["kind"] != "rerun")
    # The first sample is drawn on the page without JavaScript.
    assert html.escape(samples[0]["who"]) in ticker
    layers = re.findall(r'<div class="home-tick[^"]*" data-tick ([^>]*)>', ticker)
    assert len(layers) == len(samples)
    assert layers[0] == 'aria-hidden="false"'
    assert all(state == 'aria-hidden="true" inert' for state in layers[1:])
    assert ticker.count('class="home-tick is-active"') == 1
    for sample in samples:
        assert html.escape(sample["who"]) in ticker
        assert html.escape(sample["what"]) in ticker
    # An infrastructure rerun is the red flag, never DNF.
    assert site_home.TICK_FLAGS["rerun"] == ("flag-red", "RED · RERUN")
    for word in ("rerun", "red", "infra", "infrastructure"):
        assert site_home.TICK_ALIASES[word] == "rerun"
    script = build_site.build(results)["paddock.js"]
    assert script.count(site_home.SCRIPT) == 1
    for needle in (
        "'paddock-live/v1'",
        "AbortController",
        "4000",
        "t.infra === true",
        "Live from the bench",
        "useSamples()",
        "textContent",
    ):
        assert needle in site_home.SCRIPT, needle
    assert "innerHTML" not in site_home.SCRIPT
    assert site_home.SCRIPT.index("t.infra === true") < site_home.SCRIPT.index("KINDS[")
    # The feed URL is a setting: overridden, turned off or refused.
    other = _home(build_site.build(results, {"live_feed_url": "live.json"}))
    assert 'data-feed="live.json"' in other
    off = _home(build_site.build(results, {"live_feed_url": ""}))
    assert 'data-feed=""' in off


@pytest.mark.parametrize(
    "value",
    [
        "http://api.agentpaddock.ai/live",
        "https://user:" + "secret@api.example/live",  # built from fragments
        "/live",
        "javascript:alert(1)",
        'live.json" onload="x',
        "//api.agentpaddock.ai/live",
        3,
    ],
)
def test_site_config_refuses_a_bad_feed_url(value):
    with pytest.raises(site_config.ConfigError):
        site_config.resolve({"live_feed_url": value})


def test_site_config_cli_override_and_refusals(tmp_path, capsys):
    assert site_config.resolve() == {"live_feed_url": site_config.DEFAULT_LIVE_FEED_URL}
    with pytest.raises(site_config.ConfigError, match="unknown"):
        site_config.resolve({"live_feed": "x"})
    config = tmp_path / "site.json"
    config.write_text('{"live_feed_url": "data/live.json"}', encoding="utf-8")
    out = tmp_path / "out"
    args = ["--results", str(FIXTURE), "--out", str(out), "--config", str(config)]
    assert build_site.main(args) == 0
    assert 'data-feed="data/live.json"' in (out / "index.html").read_text("utf-8")
    assert build_site.main(args + ["--check"]) == 0
    config.write_text('["not an object"]', encoding="utf-8")
    assert build_site.main(args) == 1
    assert "site config refused" in capsys.readouterr().err


def test_home_tiles_and_roundels_use_glyph_set_symbols_only(tmp_path):
    files = build_site.build(_site_tree(tmp_path))
    main = _home(files)
    marks = {mark for _label, mark, _body in site_glyphs.RACE_TYPES.values()}
    uses = re.findall(r'<use href="#([^"]+)"', main)
    assert set(uses) <= PUBLISHED_GLYPHS | marks
    # Race-type marks appear only inside a roundel frame.
    for mark in marks:
        assert main.count(f'<use href="#{mark}"/>') == main.count(
            f'<use href="#roundel"/><g transform="translate(5.4 5.4) scale(0.55)"><use href="#{mark}"/>'
        )
    learn = _between(main, '<div class="cast-grid"', "</div>")
    tiles = re.findall(r'<button type="button" class="cast-tile".*?</button>', learn)
    assert [re.search(r'<use href="#([^"]+)"', t)[1] for t in tiles] == [
        "driver",
        "car",
        "engine-map",
        "tires",
        "team-radio",
        "stewards",
        "fuel",
    ]
    assert [re.search(r"<span>([^<]+)</span>", t)[1] for t in tiles] == [
        term for term, _glyph, _body in site_home.CAST
    ]
    assert "Not scored yet." in main
    row = _between(main, "data-challenge-row>", "</div>")
    roundels = re.findall(r'<svg class="roundel roundel-([a-z-]+)', row)
    assert roundels == list(site_glyphs.RACE_TYPES) and len(roundels) == 7
    for glyph, _name in site_home.TICK_FLAGS.values():
        assert glyph in PUBLISHED_GLYPHS
    for glyph in (
        "start-lights",
        "flag-green",
        "photo-finish",
        "rulebook",
        "fuel-bill",
    ):
        assert re.search(rf'<use href="#{glyph}"(?:\s[^>]*)?/>', main), glyph
    # The tiles are 4 columns below 720 px and 7 across wider.
    css = files["paddock.css"]
    assert (
        ".cast-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));"
        in css
    )
    wide = site_home.CSS.split("@media (min-width: 720px) {", 1)[1].split("\n}\n", 1)[0]
    assert ".cast-grid { grid-template-columns: repeat(7, minmax(0, 1fr)); }" in wide


def test_home_swipe_cue_shows_below_720_px_only(tmp_path):
    main = _home(build_site.build(_site_tree(tmp_path)))
    cue = _between(
        main, '<div class="swipe-cue swipe-only" aria-hidden="true">', "</div>"
    )
    assert "Swipe for all seven" in cue and cue.count("data-dot") == 7
    assert '<span class="challenge-fade swipe-only" aria-hidden="true">' in main
    css = site_home.CSS
    wide = css.split("@media (min-width: 720px) {", 1)[1].split("\n}\n", 1)[0]
    assert ".swipe-only { display: none; }" in wide
    assert ".swipe-only" not in css.replace(wide, "")
    # Below 720 px the row scrolls sideways with narrower cards so the next peeks.
    rules = _css_rules(css.replace(wide, ""))
    assert "overflow-x: auto" in rules[".challenge-row"]
    assert "flex: 0 0 92px" in rules[".challenge-card"]
    assert "overflow: visible" in wide and "repeat(7, minmax(0, 1fr))" in wide
    # Touch targets: every home button and tile is at least 44 px tall.
    for selector in (
        ".cast-tile",
        ".challenge-card",
        ".home-start",
        ".home-why summary",
    ):
        height = re.search(r"min-height: (\d+)px", rules[selector])
        assert height and int(height[1]) >= 44, selector


def test_home_results_note_follows_the_photo_finish(tmp_path):
    main = _home(build_site.build(_site_tree(tmp_path)))
    note_at = main.index('data-pdk="results-note"')
    assert (
        main.index('<section class="home-pf">')
        < note_at
        < main.index('<section class="home-learn">')
    )
    note = _between(main, 'data-pdk="results-note"', "</section>")
    assert '<use href="#rulebook"/>' in note
    assert (
        site_home.RESULTS_NOTE_TITLE
        == "A narrow measurement, not a comprehensive ranking."
    )
    assert ">A narrow measurement, not a comprehensive ranking.</h2>" in note
    assert (
        "AI agents race a fixed calendar of 2 tasks, and the same automated checks grade every run. "
        "Other tasks or settings can give a different order." in note
    )
    # The heading carries the point; the paragraph does not repeat it.
    assert "comprehensive" not in _between(note, "<p>", "</p>")
    assert (
        '<a href="contact/index.html">Independent and open source: about the paddock</a>'
        in note
    )
    assert '<a href="rulebook/index.html">Read the method</a>' in note


def test_every_footer_carries_both_optics_lines_verbatim_and_links_contact(tmp_path):
    lines = _readme_footer_lines()
    assert lines == [layout.FOOTER_DISCLAIMER, layout.FOOTER_INDEPENDENCE]
    for name, page in _html_pages(build_site.build(_site_tree(tmp_path))).items():
        footer = _between(page, '<footer class="footer">', "</footer>")
        for line in lines:
            assert footer.count(line) == 1, (name, line)
        contact = layout.href("contact/index.html", name)
        assert re.search(
            rf'<a href="{re.escape(contact)}"( aria-current="page")?>Contact and about</a>',
            footer,
        ), name


# ---------------------------------------------------------------- the Learn page (PDW-05)
#
# The labs render from a drivers.json: the golden fixture above, or variants of
# it built here. Every number on the page must come from that file or from
# leaderboard.wilson.

from paddock_site import learn  # noqa: E402

DRIVERS_FIXTURE = SITE_GOLDEN / "drivers.json"


def _drivers() -> dict:
    return json.loads(DRIVERS_FIXTURE.read_text(encoding="utf-8"))


def _rung(engine_map: str, k: int, n: int, cost: float | None) -> dict:
    lo, hi = lb.wilson(k, n)
    return {
        "map": engine_map,
        "k": k,
        "n": n,
        "rate": k / n,
        "lo": lo,
        "hi": hi,
        "costPerRun": cost,
    }


def _car(car: str, k: int, n: int, place: int, cost: float | None = 0.01) -> dict:
    lo, hi = lb.wilson(k, n)
    return {
        "id": f"{car}-x",
        "car": car,
        "configHash": "sha256:" + "0" * 64,
        "k": k,
        "n": n,
        "rate": k / n,
        "lo": lo,
        "hi": hi,
        "place": place,
        "costPerPass": cost,
    }


def _embedded_view(page: str) -> dict:
    raw = re.search(
        r'<script type="application/json" id="learn-data">(.*?)</script>', page
    )
    return json.loads(raw[1])


def _main_text(page: str) -> str:
    main = _between(page, '<main class="wrap">', "</main>")
    return " ".join(" ".join(Text(main).text).split())


def test_learn_labs_render_from_the_drivers_fixture():
    drivers = _drivers()
    route = next(r for r in build_site.ROUTES if r.path == "learn/")
    page = learn.page(route, build_site.ROUTES, drivers)
    view = _embedded_view(page)
    assert view == learn.view(drivers)

    # The engine map: the fixture's one ladder, five levels always on the dial.
    ladder = drivers["ladders"][0]
    rungs = {rung["map"]: rung for rung in ladder["levels"]}
    (shown,) = view["engineMap"]["ladders"]
    assert list(shown["levels"]) == list(learn.LEVELS)
    for level in learn.LEVELS:
        tile = re.search(rf'<button[^>]*data-level="{level}"[^>]*>', page)[0]
        if level in rungs:
            assert 'aria-disabled="false"' in tile
            words = shown["levels"][level]
            rung = rungs[level]
            assert words["runs"] == f"{rung['k']} of {rung['n']} runs passed"
            assert words["range"] == (
                f"{rung['lo'] * 100:.1f}% to {rung['hi'] * 100:.1f}%"
            )
        else:
            assert 'aria-disabled="true"' in tile and "has not raced at" in tile
            assert shown["levels"][level] is None
    assert "Greyed out: medium, xhigh and max" in shown["caption"]
    # Best is the highest lower bound: high (0/3 at low has a range from 0%).
    assert shown["best"] == "high"
    best = shown["levels"]["high"]
    assert f'data-bind="em-pct" class="big">{best["pct"]}<' in page
    assert best["pct"] == f"{rungs['high']['rate'] * 100:.0f}%"
    assert (
        '<button type="button" class="level" data-level="high" aria-pressed="true"'
        in page
    )

    # Same driver, different car: both of the fixture's cars, bars from 80%.
    (cars,) = view["cars"]["sets"]
    assert [car["car"] for car in cars["cars"]] == ["alpha-cli", "beta-cli"]
    assert cars["floor"] == 80 and "Bars start at 80%" in cars["caption"]
    assert cars["cars"][0]["of"] == "2 of 2"
    assert cars["cars"][0]["usd"] == "$0.004"
    assert "coder-large at a high engine map, across all 2 races" in cars["sub"]

    # The honest ranges start from the lab's top result, held at its rate.
    ranges = view["ranges"]
    assert ranges["title"] == "How sure is 100%?"
    assert ranges["sizes"] == [9, 54, 162] and ranges["sizes"][ranges["start"]] == 54
    assert ranges["k"] == 54

    text = _main_text(page)
    for words in (
        "Does thinking harder help?",
        "Same driver. Different car.",
        "How sure is 100%?",
    ):
        assert words in text
    assert not re.search(r"(?i)\b(faster|fastest|quicker)\b", page)


def test_the_built_learn_page_embeds_the_view_of_its_own_drivers_json(
    tmp_path, committed_pages
):
    files = build_site.build(_site_tree(tmp_path))
    drivers = json.loads(files["data/drivers.json"])
    assert _embedded_view(files["learn/index.html"]) == learn.view(drivers)
    assert files["learn/learn.js"] == learn.SCRIPT
    assert learn.CSS in files["paddock.css"]
    # The committed results build too, with real ladders and cars.
    real, _ = committed_pages
    assert json.loads(real["data/standings.json"])["entries"]
    view = _embedded_view(real["learn/index.html"])
    # Ladders compare hard-review runs at the versions in the results.
    assert view == learn.view(json.loads(real["data/drivers.json"]))
    assert view["cars"]["sets"]


def test_best_level_is_the_highest_lower_bound_not_the_highest_rate():
    dial = {
        "low": _rung("low", 18, 20, 0.01),  # 90%, a tight range
        "high": _rung("high", 3, 3, 0.05),  # 100%, a wide one
    }
    assert dial["high"]["rate"] > dial["low"]["rate"]
    assert dial["low"]["lo"] > dial["high"]["lo"]
    assert learn.best_level(dial) == "low"
    # A tie on the lower bound goes to the higher rate, then the cheaper run.
    same = {"low": _rung("low", 5, 9, 0.02), "high": _rung("high", 5, 9, 0.01)}
    assert learn.best_level(same) == "high"
    unpriced = {"low": _rung("low", 5, 9, 0.02), "high": _rung("high", 5, 9, None)}
    assert learn.best_level(unpriced) == "low"


def test_engine_map_notes_are_written_from_the_numbers():
    dial = {
        "low": _rung("low", 2, 9, 0.01),
        "medium": _rung("medium", 8, 9, 0.012),
        "high": _rung("high", 9, 10, 0.05),
    }
    best = learn.best_level(dial)
    assert best == "high"
    low = learn.level_note("low", dial, best)
    assert low.startswith("At low, 22% of runs pass, for $0.010 a run.")
    # Ranges that do not overlap: clearly behind; the best costs 5x as much.
    assert dial["low"]["hi"] < dial["high"]["lo"]
    assert "Clearly behind high." in low
    assert "High costs 5.0 times as much per run." in low
    medium = learn.level_note("medium", dial, best)
    assert medium.startswith("Medium adds 67 points over low, for $0.002 more a run.")
    # Overlapping ranges are a statistical tie, and the cost ratio is named.
    assert dial["medium"]["hi"] >= dial["high"]["lo"]
    assert "overlaps high's, so the two are a statistical tie." in medium
    assert "High costs 4.2 times as much per run." in medium
    high = learn.level_note("high", dial, best)
    assert "within a few points of medium" in high
    assert "This is its best level here" in high
    assert "times as much" not in high
    # Under double the cost, no ratio is written.
    near = {"low": _rung("low", 8, 9, 0.010), "high": _rung("high", 9, 10, 0.019)}
    assert "times as much" not in learn.level_note("low", near, learn.best_level(near))
    # An unpriced level says so instead of inventing a cost.
    bare = {"low": _rung("low", 4, 9, None), "high": _rung("high", 9, 10, None)}
    note = learn.level_note("low", bare, "high")
    assert "no price on record" in note and "times as much" not in note


@pytest.mark.parametrize("levels", [[], ["default"], ["low"], ["default", "low"]])
def test_clearly_helped_requires_two_dial_levels(levels):
    ladder = {"levels": [_rung(level, 5, 9, 0.01) for level in levels]}
    assert learn.clearly_helped(ladder) is False


@pytest.mark.parametrize(
    "order",
    [
        ("low", "medium", "max", "default"),
        ("default", "max", "medium", "low"),
        ("medium", "low", "default", "max"),
    ],
)
@pytest.mark.parametrize(
    "bottom,top,helped", [(2, 9, True), (9, 2, False), (5, 6, False)]
)
def test_clearly_helped_compares_canonical_endpoints(order, bottom, top, helped):
    passes = {"low": bottom, "medium": 0, "max": top, "default": 9}
    ladder = {"levels": [_rung(level, passes[level], 9, 0.01) for level in order]}
    assert learn.clearly_helped(ladder) is helped


def test_engine_map_heading_counts_drivers_the_dial_shows_clearly_helped(tmp_path):
    drivers = _drivers()
    low, high = _rung("low", 2, 9, 0.01), _rung("high", 9, 9, 0.02)
    flat = [_rung("low", 5, 9, 0.01), _rung("high", 6, 9, 0.02)]
    assert high["lo"] > low["hi"] and flat[1]["lo"] <= flat[0]["hi"]
    drivers["ladders"] = [
        {"driver": "acme/coder-large", "car": "alpha-cli", "levels": [low, high]},
        {"driver": "bolt/coder-small", "car": "beta-cli", "levels": flat},
    ]
    lab = learn.engine_map_lab(drivers)
    assert lab["title"] == "Thinking harder clearly helps 1 of 2 drivers."
    assert (
        learn.engine_map_title(learn.pick_ladders(drivers["ladders"])) == lab["title"]
    )
    assert f"<h2>{lab['title']}</h2>" in learn.engine_map_html(lab)
    # Overlapping ranges are a tie, never a win.
    drivers["ladders"][0]["levels"] = flat
    assert learn.engine_map_lab(drivers)["title"] == (
        "Thinking harder clearly helps none of the 2 drivers."
    )
    drivers["ladders"][1]["levels"] = [low, high]
    drivers["ladders"][0]["levels"] = [low, high]
    assert learn.engine_map_lab(drivers)["title"] == (
        "Thinking harder clearly helps all 2 drivers."
    )
    # One driver is no field: the heading stays a question.
    drivers["ladders"] = drivers["ladders"][:1]
    assert learn.engine_map_lab(drivers)["title"] == "Does thinking harder help?"
    # The built page shows the count from its own drivers.json.
    files = build_site.build(_site_tree(tmp_path))
    built = json.loads(files["data/drivers.json"])
    title = learn.engine_map_title(learn.pick_ladders(built.get("ladders", [])))
    assert f"<h2>{html.escape(title, quote=True)}</h2>" in files["learn/index.html"]


def test_the_level_on_screen_is_held_across_drivers():
    drivers = _drivers()
    full = [
        _rung(level, k, 9, 0.01 * (i + 1))
        for i, (level, k) in enumerate(zip(learn.LEVELS, (3, 5, 6, 8, 7)))
    ]
    drivers["ladders"] = [
        {"driver": "acme/coder-large", "car": "alpha-cli", "levels": full},
        {
            "driver": "bolt/coder-small",
            "car": "beta-cli",
            "levels": [_rung("default", 4, 9, 0.01)]
            + [_rung("low", 4, 9, 0.01), _rung("medium", 7, 9, 0.02)],
        },
        # One dial level is no ladder: it never gets a chip.
        {"driver": "local/coder-tiny", "car": "alpha-cli", "levels": full[:1]},
    ]
    lab = learn.engine_map_lab(drivers)
    first, second = lab["ladders"]
    assert [ladder["name"] for ladder in lab["ladders"]] == [
        "coder-large",
        "coder-small",
    ]
    # Before any pick, each shows its best.
    assert learn.shown_level(first, None) == first["best"] == "xhigh"
    assert learn.shown_level(second, None) == second["best"] == "medium"
    # A held level the next driver has stays on screen ...
    for level in ("low", "medium"):
        assert learn.shown_level(second, level) == level
    # ... and one it lacks falls back to its best, with a note.
    for level in ("high", "xhigh", "max"):
        assert learn.shown_level(second, level) == "medium"
        assert second["fell"][level] == (
            f"It has not raced at {level} in this car, so this shows its best level, medium."
        )
        assert (
            second["why"][level] == f"coder-small has not raced at {level} in beta-cli"
        )
    assert set(first["show"]) == {"", *learn.LEVELS}
    assert all(first["show"][level] == level for level in learn.LEVELS)
    assert "It also raced at the car's own default, off this dial." in second["caption"]
    assert "Greyed out: high, xhigh and max" in second["caption"]
    # The script only looks the held level up; it holds what was on screen.
    assert "show[held || '']" in learn.SCRIPT
    assert "held = held || shown();" in learn.SCRIPT


def test_the_car_on_screen_is_held_across_drivers_and_falls_back_with_a_note():
    drivers = _drivers()
    drivers["sameDriverDifferentCar"] = [
        {
            "driver": "acme/coder-large",
            "map": "high",
            "cars": [_car("alpha-cli", 52, 54, 1), _car("beta-cli", 50, 54, 3)],
        },
        {
            "driver": "bolt/coder-small",
            "map": "default",
            "cars": [_car("gamma-cli", 51, 54, 2), _car("alpha-cli", 40, 54, 9, None)],
        },
    ]
    lab = learn.car_lab(drivers)
    first, second = lab["sets"]
    assert lab["start"] == 0 and first["driver"] == "acme/coder-large"
    assert learn.shown_car(first, None) == first["best"] == 0
    # Held alpha-cli: both drivers raced in it.
    assert first["cars"][learn.shown_car(first, "alpha-cli")]["car"] == "alpha-cli"
    assert second["cars"][learn.shown_car(second, "alpha-cli")]["car"] == "alpha-cli"
    # Held beta-cli: the second driver never raced in it, so its best car shows.
    assert learn.shown_car(second, "beta-cli") == second["best"] == 0
    assert second["fell"]["beta-cli"] == (
        "It has not raced in beta-cli, so this shows its best car."
    )
    assert "alpha-cli" not in second["fell"]
    assert second["cars"][1]["usd"] == "no price"
    assert "at the car's own default engine map, across all 54 races" in second["sub"]
    assert "heldCar = heldCar || cars.sets[set].cars[carIndex()].car;" in learn.SCRIPT


@pytest.mark.parametrize(
    ("rates", "floor"),
    [
        ((0.963, 0.944, 0.889), 80),
        ((0.963, 0.82), 80),
        ((0.963, 0.81), 75),
        ((0.9, 0.5), 45),
        ((1.0, 0.01), 0),
    ],
)
def test_the_car_bar_floor_drops_below_80_only_when_a_value_needs_it(rates, floor):
    assert learn.bar_floor(rates) == floor
    assert all(rate * 100 - floor >= 0 for rate in rates)
    caption = learn.floor_caption(floor, "beta-cli")
    assert caption.startswith(f"Bars start at {floor}%")
    if 0 < floor < 80:
        assert "lower than usual, so beta-cli still shows a bar" in caption


def test_car_bars_start_at_the_floor_in_the_view():
    drivers = _drivers()
    drivers["sameDriverDifferentCar"] = [
        {
            "driver": "acme/coder-large",
            "map": "high",
            "cars": [_car("alpha-cli", 50, 54, 1), _car("beta-cli", 30, 54, 2)],
        }
    ]
    (cars,) = learn.car_lab(drivers)["sets"]
    assert cars["floor"] == 50
    assert [car["w"] for car in cars["cars"]] == [
        f"{(50 / 54 * 100 - 50) / 50 * 100:.0f}%",
        f"{(30 / 54 * 100 - 50) / 50 * 100:.0f}%",
    ]
    assert cars["caption"].startswith("Bars start at 50%, lower than usual")


def test_honest_range_numbers_equal_leaderboard_wilson():
    table = learn.wilson_table()
    assert [len(rows) for rows in table] == [n + 1 for n in learn.SIZES]
    for rows, n in zip(table, learn.SIZES):
        for k, bounds in enumerate(rows):
            assert tuple(bounds) == lb.wilson(k, n)
    view = learn.view(_drivers())
    assert view["ranges"]["table"] == table
    assert view["ranges"]["z"] == f"{lb.Z_95:.2f}" == "1.96"
    for n in learn.SIZES:
        for k in (0, n // 2, n - 1, n):
            words = learn.range_view(k, n)
            lo, hi = lb.wilson(k, n)
            assert words["range"] == f"{lo * 100:.1f}% to {hi * 100:.1f}%"
            assert words["centre"] == f"{(lo + hi) / 2:.3f}"
            assert words["half"] == f"{(hi - lo) / 2:.3f}"
            assert words["p"] == f"{k / n:.3f}"
            # A perfect score's range: from its lower bound to 100%, never flat.
            assert words["perfect"] == f"{lb.wilson(n, n)[0] * 100:.1f}%"
            assert lb.wilson(n, n)[1] == 1.0 and lb.wilson(n, n)[0] < 1.0
    # The page shows the starting state's numbers and the perfect score's range.
    page = learn.body(_drivers(), "learn/index.html")
    start = learn.range_view(54, 54)
    assert f'data-bind="hr-range">{start["range"]}<' in page
    assert f'data-bind="hr-perfect">{start["perfect"]}<' in page
    assert "half-width = z × √(p(1 − p)/n + z²/4n²)" in page
    # The script reads the table; it computes no interval of its own.
    assert "ranges.table[size][passes]" in learn.SCRIPT
    assert "Math.sqrt" not in learn.SCRIPT


def test_range_pictures_have_live_numeric_alternatives_and_optional_formula():
    for n in learn.SIZES:
        for k in (0, n // 2, n - 2, n):
            picture = learn.range_pictures(k, n)
            low, high = lb.wilson(k, n)
            assert picture.count('<figure class="range-picture">') == 4
            assert f"The score: {k} of {n} = {k / n * 100:.1f}%" in picture
            assert f"Nudged toward 50%: {(low + high) * 50:.1f}%" in picture
            nudge = abs((low + high) / 2 - k / n)
            assert f"Nudge toward 50%: {nudge * 100:.1f} points." in picture
            assert picture.count('class="rp-arrow"') == int(nudge >= 1e-9)
            assert (
                f"±{(high - low) * 50:.1f} points: {low * 100:.1f}% to {high * 100:.1f}%"
                in picture
            )
            assert (
                f"Honest: {n}/{n}, {lb.wilson(n, n)[0] * 100:.1f}% to 100%" in picture
            )
            for count in learn.SIZES:
                passes = int(k / n * count + 0.5)
                a, b = lb.wilson(passes, count)
                assert f"{passes}/{count}: {(b - a) * 100:.1f} points" in picture
            first, last = (
                lb.wilson(int(k / n * count + 0.5), count)
                for count in (learn.SIZES[0], learn.SIZES[-1])
            )
            ratio = (first[1] - first[0]) / (last[1] - last[0])
            assert (
                f"{learn.SIZES[0]} to {learn.SIZES[-1]} races: "
                f"{ratio:.1f}× narrower range." in picture
            )
            assert "B (illustration):" in picture and "— tie" in picture
            assert 'class="rp-track" aria-hidden="true"' in picture
    page = learn.ranges_html(learn.view(_drivers())["ranges"])
    details = page.split("<details>", 1)[1].split("</details>", 1)[0]
    assert "<summary>The formula</summary>" in details
    assert '<pre class="formula">' in details
    assert "<pre" not in page.split("<details>", 1)[0]
    assert re.search(r"\.hr-ticks span \{[^}]*white-space: nowrap", learn.CSS)
    assert ".hr-ticks span:first-child { transform: none; }" in learn.CSS
    assert ".hr-ticks span:last-child { transform: translateX(-100%); }" in learn.CSS
    assert re.search(r"\.rp-axis \{[^}]*margin: 0 6px 12px", learn.CSS)
    assert re.search(r"\.rp-axis span \{[^}]*position: absolute", learn.CSS)
    assert re.search(r"\.rp-axis span \{[^}]*transform: translateX\(-50%\)", learn.CSS)
    assert re.search(r"\.rp-axis span:first-child \{[^}]*transform: none", learn.CSS)
    assert re.search(
        r"\.rp-axis span:last-child \{[^}]*transform: translateX\(-100%\)", learn.CSS
    )
    assert re.findall(r'<span style="left:(\d+)%">', picture) == ["0", "50", "100"] * 4


def test_range_pictures_update_with_passes_and_run_count_in_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is unavailable")
    script = learn.SCRIPT.split("  function rangePictures", 1)[1].split(
        "  // ---- same driver", 1
    )[0]
    # Exercise the actual handlers and compare every rendered state to the server's picture.
    harness = r"""
const vm = require('node:vm');
const input = JSON.parse(process.argv[1]);
const nodes = {}, chips = input.ranges.sizes.map((_, i) => ({
  getAttribute() { return String(i); },
  addEventListener(_, fn) {this.click = fn;}
}));
const states = [], bindings = new Set();
let context = {ranges: input.ranges, size: input.ranges.start, passes: input.ranges.k,
  pct: x => (x * 100).toFixed(1) + '%', bind(key) {bindings.add(key);}, press() {},
  all() {return chips;}, byId(id) {return nodes[id] ||= {style: {},
    addEventListener(_, fn) {this.click = fn;}};}};
vm.createContext(context);
vm.runInContext('function rangePictures' + input.script, context);
function record() {states.push({k: context.passes, n: input.ranges.sizes[context.size],
  picture: nodes['hr-pictures'].innerHTML});}
record();
for (const chip of chips) {
  chip.click(); record();
  for (let i = 0; i < 3; i++) {nodes['hr-less'].click(); record();}
  nodes['hr-more'].click(); record();
  while (!nodes['hr-less'].disabled) nodes['hr-less'].click();
  record();
  while (!nodes['hr-more'].disabled) {nodes['hr-more'].click(); record();}
}
console.log(JSON.stringify({states, bindings: [...bindings]}));
"""
    ranges = learn.view(_drivers())["ranges"]
    result = subprocess.run(
        [node, "-e", harness, json.dumps({"ranges": ranges, "script": script})],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    output = json.loads(result.stdout)
    targets = set(re.findall(r'data-bind="([^"]+)"', learn.ranges_html(ranges)))
    assert set(output["bindings"]) <= targets
    assert {"hr-k", "hr-range"} <= set(output["bindings"])
    seen = set()
    for state in output["states"]:
        assert state["picture"] == learn.range_pictures(state["k"], state["n"])
        seen.add((state["k"], state["n"]))
        if state["k"] * 2 == state["n"]:
            assert 'class="rp-arrow"' not in state["picture"]
    assert {(n // 2, n) for n in learn.SIZES if n % 2 == 0} <= seen


def test_home_hero_reads_race_then_the_lights_then_the_button():
    hero = site_home.hero()
    lights = hero.split('<div class="home-lights" data-lights>', 1)[1]
    order = re.findall(r'class="(home-go|home-lights-art|home-start)"', lights)
    assert order == ["home-go", "home-lights-art", "home-start"]
    rules = _css_rules(site_home.CSS)
    column = rules[".home-lights"]
    # One centred column: no second track, no side-by-side placement.
    assert "display: grid" in column and "justify-items: center" in column
    assert "grid-template-columns" not in column
    assert "grid-auto-flow" not in column
    for selector in (".home-go", ".home-lights-art", ".home-start"):
        assert "grid-column" not in rules[selector], selector
        assert "grid-row" not in rules[selector], selector
    # Nothing in the column clips the "Race!" pop.
    for selector in (".home-hero", ".home-lights", ".home-go"):
        assert "overflow" not in rules[selector], selector
        assert "contain" not in rules[selector], selector


def test_home_lights_reserve_controls_and_keep_the_foot_at_the_padding_edge():
    rules = _css_rules(site_home.CSS)
    for selector in (".home-lights", ".home-lights-art", ".home-go", ".home-start"):
        assert not re.search(r"margin[\w-]*:[^;]*-\d", rules[selector]), selector
    # One gap sits above and below the stand; "Race!" adds no margin of its own.
    assert re.search(r"(?:^|;)\s*gap: 18px", rules[".home-lights"])
    assert "margin: 0;" in rules[".home-go"]
    # The art's viewport runs from the housing's top edge to the stand's foot.
    assert 'viewBox="0 3 24 19.5"' in site_home.hero()
    assert "aspect-ratio: 24 / 19.5" in rules[".home-lights-art"]
    # The button is the last item, so its reserved slot meets the card's padding.
    assert site_home.hero().endswith("Run it again</button></div></section>")
    for selector, expected in (
        (
            ".home-go[hidden]",
            {"display": "flex", "visibility": "hidden", "animation": "none"},
        ),
        (".home-start[hidden]", {"display": "block", "visibility": "hidden"}),
    ):
        block = re.search(re.escape(selector) + r"\s*\{([^}]+)", site_home.CSS)[1]
        declarations = {
            name: value.strip()
            for name, value in re.findall(r"([\w-]+)\s*:\s*([^;]+)", block)
        }
        assert declarations.items() >= expected.items()
    assert 'data-go aria-live="polite" hidden' in site_home.hero()
    assert "data-start hidden" in site_home.hero()


def test_the_honest_ranges_start_at_an_example_without_a_trusted_result():
    drivers = _drivers()
    drivers.update(
        state="awaiting-trust-sign-off", ladders=[], sameDriverDifferentCar=[]
    )
    view = learn.view(drivers)
    assert view["ranges"]["title"] == "How sure is a pass rate?"
    assert view["ranges"]["k"] == round(learn.EXAMPLE_RATE * learn.START_SIZE)
    page = learn.body(drivers, "learn/index.html")
    assert page.count("No trusted results yet.") == 2
    assert "data-ladder" not in page and "data-set" not in page


def test_the_sector_stepper_and_flags_spell_out_dnf_at_first_use():
    page = learn.body(_drivers(), "learn/index.html")
    text = " ".join(" ".join(Text(page).text).split())
    first = text.index("DNF")
    assert text[first : first + len("DNF, short for did not finish")] == (
        "DNF, short for did not finish"
    )
    assert '<abbr title="did not finish">DNF</abbr>' in page
    assert "Did not finish: it missed a required check" in page
    # Four sectors, each with a jump target at least 44 px across.
    assert page.count('data-sector-panel="') == 4
    for panel, count in (("sector", 4), ("flag", 6)):
        panels = re.findall(rf'<div[^>]*data-{panel}-panel="\d+"[^>]*>', page)
        assert len(panels) == count
        # Every explanation reads without JavaScript; the script selects a panel.
        assert all(" hidden" not in tag for tag in panels)
    # Allow for the SVG scaling down inside the padded mobile track card.
    assert re.findall(r'class="hit" cx="\d+" cy="\d+" r="(\d+)"', page) == ["26"] * 4
    # After sector 4 a tap starts another lap.
    assert "(sector + 1) % stepper.points.length" in learn.SCRIPT
    view = learn.view(_drivers())["stepper"]
    assert view["last"] == "Another lap" and len(view["points"]) == 4
    # Six flags, every glyph from the published set.
    flags = re.findall(r'class="flag" data-flag="\d"', page)
    assert len(flags) == 6
    glyph_uses = set(re.findall(r'<use href="#([^"]+)"', page))
    assert glyph_uses <= PUBLISHED_GLYPHS
    # No number in the sector or flag copy: numbers come from the data.
    for _title, _glyph, body, notice in learn.SECTORS:
        assert not re.search(r"\d", body + notice)
    for _name, _glyph, counted, body in learn.FLAGS:
        assert not re.search(r"\d", counted + body)


def test_a_dnf_says_how_it_counts():
    # "It still counts, against the entry" read as a riddle: say it is a fail.
    plain = "counts as a fail"
    assert plain in learn.SECTORS[-1][3] and "still counts" not in learn.SECTORS[-1][3]
    dnf = {name: body for name, _, _, body in learn.FLAGS}["DNF"]
    assert dnf.endswith("It " + plain + ".")
    assert "not thrown out" in learn.SECTORS[-1][3]


def test_scrolling_drives_the_lap_once_on_a_phone():
    stops = learn.track_stops()
    # One stop per sector mark, in order along the track, from start to finish.
    assert len(stops) == len(learn.SECTOR_POINTS)
    assert stops[0] == 0.0 and stops[-1] == 1.0 and stops == sorted(stops)
    assert 0.3 < stops[1] < 0.4 and 0.7 < stops[2] < 0.8
    view = learn.view(_drivers())["stepper"]
    assert view["stops"] == stops and view["scrollHint"] == "Scroll to drive the lap"
    script = learn.SCRIPT
    # Phones only: below the width where the stepper goes two-column.
    assert "media('(max-width: 899px)')" in script
    assert (
        "@media (min-width: 900px) {\n  .learn { gap: 88px; }\n  .stepper {"
        in learn.CSS
    )
    # It gives way to reduced motion, a link into the page, a tap and a short screen.
    assert "(still && still.matches) || window.location.hash" in script
    assert "return function (event) { endLap(); action(event); };" in script
    assert "if (tall > room - 16 || start < pin)" in script
    # The run of scroll goes once the lap ends, and the page does not move.
    assert "run.spacer.parentNode.removeChild(run.spacer);" in script
    assert "if (shift) window.scrollBy(0, shift);" in script
    assert "html.style.overflowAnchor = 'none';" in script
    css = learn.CSS
    assert ".stepper.scrolly { position: sticky; top: var(--pin, 72px);" in css
    assert (
        ".stepper.scrolly .sector[hidden] { display: grid; visibility: hidden;" in css
    )


def test_browser_the_first_scroll_down_drives_the_lap_on_a_phone(
    committed_pages, tmp_path
):
    executable = os.environ.get("PADDOCK_BROWSER_EXECUTABLE")
    if not executable:
        pytest.skip("Local Chromium pass requires PADDOCK_BROWSER_EXECUTABLE")
    browser_api = pytest.importorskip("playwright.sync_api")
    files, _ = committed_pages
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
    learn_page = (tmp_path / "learn/index.html").as_uri()
    phone = {
        "viewport": {"width": 390, "height": 664},
        "is_mobile": True,
        "has_touch": True,
    }
    state = """() => {
      const s = document.querySelector('.stepper');
      return {
        scrolly: s.classList.contains('scrolly'),
        top: s.getBoundingClientRect().top,
        sector: [...document.querySelectorAll('[data-sector-panel]')].find(e => !e.hidden).dataset.sectorPanel,
      };
    }"""
    with browser_api.sync_playwright() as api:
        browser = api.chromium.launch(executable_path=executable)

        def open_page(**options):
            context = browser.new_context(**options)
            context.route("https://**", lambda route: route.abort())
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(learn_page)
            return context, page, errors

        try:
            context, page, errors = open_page(**phone, reduced_motion="no-preference")
            first = page.evaluate(state)
            assert first["scrolly"] and first["sector"] == "0"
            assert page.locator(".sector-actions").is_hidden()
            assert page.locator("#track-hint").inner_text() == "Scroll to drive the lap"
            seen, pinned, release = ["0"], set(), None
            for _ in range(80):
                before = page.evaluate(state)
                page.mouse.wheel(0, 80)
                page.wait_for_timeout(50)
                after = page.evaluate(state)
                if after["sector"] != seen[-1]:
                    seen.append(after["sector"])
                if (
                    before["scrolly"]
                    and after["scrolly"]
                    and before["top"] == after["top"]
                ):
                    pinned.add(round(after["top"]))
                if before["scrolly"] and not after["scrolly"]:
                    release = before["top"] - after["top"]
                    break
            # Scrolling drives every sector in order while the stepper holds still.
            assert seen == ["0", "1", "2", "3"]
            assert len(pinned) == 1
            # Letting go moves the stepper by the scroll alone, never by the run removed.
            assert release is not None and 0 <= release <= 80
            assert page.locator(".sector-actions").is_visible()
            assert (
                page.locator("#track-hint").inner_text()
                == "Tap the track to start another lap"
            )
            # The first scroll down only: back up and down again, it never pins.
            page.mouse.wheel(0, -8000)
            page.wait_for_timeout(100)
            for _ in range(30):
                page.mouse.wheel(0, 80)
                page.wait_for_timeout(30)
                assert not page.evaluate(state)["scrolly"]
            assert not errors, errors
            context.close()

            # A tap mid-lap hands the stepper back to taps, right where it is.
            context, page, errors = open_page(**phone, reduced_motion="no-preference")
            for _ in range(10):
                page.mouse.wheel(0, 80)
                page.wait_for_timeout(50)
            before = page.evaluate(state)
            assert before["scrolly"]
            page.locator("#track-hint").tap()
            after = page.evaluate(state)
            assert not after["scrolly"] and abs(after["top"] - before["top"]) < 1
            assert int(after["sector"]) == (int(before["sector"]) + 1) % 4
            assert not errors, errors
            context.close()

            # Reduced motion, a wide screen and a link into the page keep the tap stepper.
            for options, hash_ in (
                ({**phone, "reduced_motion": "reduce"}, ""),
                ({"viewport": {"width": 1280, "height": 800}}, ""),
                ({**phone, "reduced_motion": "no-preference"}, "#main-content"),
            ):
                context = browser.new_context(**options)
                context.route("https://**", lambda route: route.abort())
                page = context.new_page()
                page.goto(learn_page + hash_)
                assert not page.evaluate(state)["scrolly"], (options, hash_)
                assert page.locator(".sector-actions").is_visible()
                context.close()
        finally:
            browser.close()


def test_learn_driver_chips_keep_two_providers_of_one_model_apart():
    names = learn.driver_names(["fireworks/kimi-k3", "moonshot/kimi-k3", "acme/coder"])
    assert names == {
        "fireworks/kimi-k3": "fireworks/kimi-k3",
        "moonshot/kimi-k3": "moonshot/kimi-k3",
        "acme/coder": "coder",
    }
    assert learn.embed({"a": "</script><b>&"}) == (
        '{"a":"\\u003c/script\\u003e\\u003cb\\u003e\\u0026"}'
    )


# ---------------------------------------------------------------- garage, pit wall and drivers (PDW-08)
#
# The data pages read only the data files above. They are checked on the
# synthetic tree, whose drivers cover every garage state, and on the committed
# results.

from paddock_site import drivers as site_drivers  # noqa: E402
from paddock_site import garage as site_garage  # noqa: E402
from paddock_site import pit_wall as site_pit_wall  # noqa: E402
from paddock_site import views as site_views  # noqa: E402


def _data_pages(results: Path):
    files = build_site.build(results)
    return files, site_views.SiteData.parse(files)


@pytest.fixture(scope="module")
def committed_pages():
    return _data_pages(lb.DEFAULT_RESULTS)


def test_committed_hard_review_lesson_reads_the_challenge_data(committed_pages):
    files, _site = committed_pages
    rows = {
        row["challenge"]: row
        for row in json.loads(files["data/races.json"])["challenges"]
    }
    # Hard review is absent until results are published at its new task versions.
    review, fix = rows.get("hard-review"), rows.get("hard-fix")
    hardest = min(rows.values(), key=lambda row: row["rate"])
    panel = _review_panel(list(rows.values()))
    assert panel in files["index.html"]
    if hardest is review and fix and review["hi"] < fix["lo"]:
        assert (
            f"Agents review worse than they fix: {site_home.pct(review['rate'])} here, "
            f"{site_home.pct(fix['rate'])} on hard fixes." in panel
        )
    else:
        assert "Agents review worse than they fix" not in panel


@pytest.fixture
def data_page_site():
    return site_views.SiteData.parse(
        {
            "data/" + path.relative_to(SITE_GOLDEN).as_posix(): path.read_text("utf-8")
            for path in SITE_GOLDEN.rglob("*.json")
        }
    )


def _data_page_names(files) -> list[str]:
    return [
        name
        for name in files
        if name.startswith(("garage/", "pit-wall/", "drivers/"))
        and name.endswith(".html")
    ]


@pytest.mark.parametrize(
    "raced, defaults, expected",
    [
        (
            ["default"],
            ["medium (Codex default)"],
            "Coder has raced at one engine map only: the default (medium (Codex default)).",
        ),
        (
            ["default", "medium"],
            ["medium (Codex default)"],
            "No counted run has Coder at high; it has raced at "
            "the default (medium (Codex default)) and medium.",
        ),
        (
            ["default"],
            ["not recorded"],
            "Coder has raced at one engine map only: the default (not recorded).",
        ),
        (
            ["default"],
            [],
            "Coder has raced at one engine map only: the car's default.",
        ),
    ],
)
def test_garage_closed_map_reason_distinguishes_default(raced, defaults, expected):
    assert site_garage.level_reason("Coder", "high", raced, defaults) == expected


def test_garage_level_availability_comes_from_the_data(tmp_path):
    files, site = _data_pages(_site_tree(tmp_path))
    view = site_garage.model(site)
    drivers = {driver["id"]: driver for driver in view["drivers"]}

    def open_levels(driver: str) -> list[str]:
        return [level for level, why in drivers[driver]["levels"].items() if not why]

    # Every level a driver has a counted run at, in any car and any document
    # (trusted or not), is open; the rest are closed with a reason.
    raced = defaultdict(set)
    for entry in site.placed + site.partial + list(site.community["entries"]):
        raced[entry["driver"]].add(entry["map"])
    assert set(drivers) == set(raced)
    for driver, maps in raced.items():
        assert set(open_levels(driver)) == maps & set(site_views.LEVELS), driver
        assert list(drivers[driver]["levels"]) == list(site_views.LEVELS)
    assert open_levels("acme/coder-large") == ["low", "high"]
    assert drivers["acme/coder-large"]["levels"]["max"] == (
        "No counted run has Coder Large at max; it has raced at low and high."
    )
    # A level seen only in a self-reported document still opens the level.
    assert open_levels("bolt/coder-small") == ["default", "max"]
    assert drivers["local/coder-tiny"]["levels"]["high"] == (
        "Coder Tiny has raced at one engine map only: the default (not recorded)."
    )
    assert "It runs at one setting only." in drivers["local/coder-tiny"]["note"]
    # Featured drivers (a placed entry) first; a partial-only driver has no page.
    assert [d["id"] for d in view["drivers"] if d["featured"]] == [
        "acme/coder-large",
        "bolt/coder-small",
    ]
    assert drivers["local/coder-tiny"]["page"] is None

    # A raced entry carries its standings result; an unchecked one only its badge.
    key = site_garage.key
    top = site.placed[0]
    raced_entry = view["entries"][key(top["driver"], top["car"], top["map"])]
    assert (raced_entry["k"], raced_entry["n"], raced_entry["place"]) == (
        top["k"],
        top["n"],
        "=1st",
    )
    assert view["unverified"] == {
        key("bolt/coder-small", "gamma-cli", "max"): "self-reported"
    }
    assert key("bolt/coder-small", "gamma-cli", "max") not in view["entries"]
    # Open but unraced: acme at high in a car it never raced.
    unraced = key("acme/coder-large", "gamma-cli", "high")
    assert unraced not in view["entries"] and unraced not in view["unverified"]
    partial = view["entries"][key("local/coder-tiny", "alpha-cli", "default")]
    assert partial["place"] == "not placed" and not partial["placed"]

    page = files["garage/index.html"]
    main = _between(page, '<main class="wrap">', "</main>")
    assert view["start"] == [top["driver"], top["car"], top["map"]]
    assert main.count('aria-disabled="true"') == 4  # acme opens on low and high only
    assert 'data-state="unraced" hidden' in main
    assert f'href="../{site_garage.RACE_IT_YOURSELF}"' in main
    assert "Nobody has raced this yet." in main
    assert f'data-slot="pct">{site_views.pct(top["rate"])}<' in main
    embedded = json.loads(_between(page, 'id="garage-data">', "</script>"))
    assert embedded["drivers"] == view["drivers"]
    assert set(embedded["entries"]) == set(view["entries"])


def test_every_driver_in_a_livery_car_wears_a_blue_visor(committed_pages):
    # A car in its livery has an ink helmet; only a Lacey blue visor makes the
    # driver read in it, on a dark board and in Pi's blue livery alike.
    helmet = re.compile(
        r'<circle cx="528" cy="112" r="25" fill="([^"]+)"(?:/>|></circle>)'
        r'<rect x="532" y="101" width="24" height="12" rx="6" fill="([^"]+)"'
    )
    files, _ = committed_pages
    drawn = [
        (name, *match)
        for name, page in files.items()
        if name.endswith(".html") and isinstance(page, str)
        for match in helmet.findall(page)
    ]
    assert drawn and {name for name, *_ in drawn} == {"garage/index.html"}
    assert all(visor == "var(--blue)" for _, _, visor in drawn), drawn
    mock = (REPO / "design/web/Garage.dc.html").read_text("utf-8")
    assert helmet.findall(mock) == [("#111111", "{{acc}}")]


def test_garage_offers_every_committed_driver_and_its_levels(committed_pages):
    files, site = committed_pages
    view = site_garage.model(site)
    assert [level[0] for level in view["levels"]] == [
        "default",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]
    for driver in view["drivers"]:
        for level, why in driver["levels"].items():
            assert bool(why) != any(
                key.startswith(f"{driver['id']}|") and key.endswith(f"|{level}")
                for key in [*view["entries"], *view["unverified"]]
            ), (driver["id"], level)
    for entry in site.placed:
        raced = view["entries"][
            site_garage.key(entry["driver"], entry["car"], entry["map"])
        ]
        assert raced["placed"] and raced["pct"] == site_views.pct(entry["rate"])


@pytest.mark.parametrize("source", ["entries", "partial", "community", "none"])
def test_garage_start_skips_unsupported_maps(data_page_site, source):
    site = data_page_site
    candidate = deepcopy(site.placed[-1])
    for entry in site.placed + site.partial + site.community["entries"]:
        entry["map"] = "ultra"
    if source != "none":
        candidate["map"] = "high"
        if source == "community":
            candidate["trust"] = "self-reported"
            site.community["entries"].append(candidate)
        else:
            site.standings[source].append(candidate)
    view = site_garage.model(site)
    page = site_garage.body(site, "garage/index.html")
    if source == "none":
        assert view["start"] is None
        assert "data-garage" not in page
    else:
        assert view["start"] == [candidate["driver"], candidate["car"], "high"]
        assert 'data-map="high" aria-pressed="true"' in page
        assert 'data-slot="mapLast">high<' in page


def test_driver_labels_include_community_name_collisions(data_page_site):
    site = data_page_site
    community = deepcopy(site.community["entries"][0])
    community.update(driver="other/coder-large", trust="self-reported")
    site.community["entries"].append(community)
    name = "Coder Large · Acme"
    garage = {d["id"]: d["name"] for d in site_garage.model(site)["drivers"]}
    assert garage["other/coder-large"] == "Coder Large · Other"
    assert garage["acme/coder-large"] == name
    assert site_drivers.model(site)[0]["name"] == name
    assert site_pit_wall.model(site)["rows"][0]["driverName"] == name


def test_pit_wall_links_resolve_when_driver_slugs_collide(data_page_site):
    site = data_page_site
    replacements = {
        "acme/coder-large": "vendor/model_v1",
        "bolt/coder-small": "vendor/model-v1",
    }
    for entry in site.placed + site.partial + site.community["entries"]:
        entry["driver"] = replacements.get(entry["driver"], entry["driver"])
    route = next(r for r in build_site.ROUTES if r.file == site_drivers.INDEX)
    pages = site_drivers.pages(site, route, build_site.ROUTES)
    rows = site_pit_wall.model(site)["rows"]
    links = {row["driverPage"] for row in rows}
    assert len(links) == 2
    assert "drivers/vendor-model-v1/index.html" not in links
    assert links <= pages.keys()
    assert links <= _local_links(
        "pit-wall/index.html", site_pit_wall.body(site, "pit-wall/index.html")
    )
    assert links == {d["page"] for d in site_garage.model(site)["drivers"] if d["page"]}


@pytest.mark.parametrize(
    ("best_cost", "other_cost", "phrase"),
    [
        (None, None, "there is no fuel bill to compare."),
        (0.01, 0.02, "That is also its best entry."),
        (None, 0.02, "Its best entry has no pricing data to compare."),
        (0.03, 0.02, "Its best entry costs $0.030 a pass."),
    ],
)
def test_driver_fuel_note_handles_missing_prices(best_cost, other_cost, phrase):
    best = {"car": "codex", "map": "high", "costPerPass": best_cost}
    other = {"car": "pi", "map": "low", "costPerPass": other_cost}
    priced = [e for e in (best, other) if e["costPerPass"] is not None]
    driver = {
        "name": "Example",
        "best": best,
        "cheapest": min(priced, key=lambda e: e["costPerPass"]) if priced else None,
    }
    assert site_drivers.fuel_note(driver).endswith(phrase)


def _best_line(page: str) -> str:
    """The best-entry line of a built driver page: "in <car> at engine map <map> · fuel"."""
    panel = _between(page, '<div class="panel dark dv-best">', "</section>")
    return panel.split('<div class="dv-best-num">', 1)[1].split("</div>", 1)[1]


@pytest.mark.parametrize(
    ("car", "engine_map", "route", "label"),
    [
        # The car sent the level (the run's own session record, or the car's docs).
        ("codex", "default", "anthropic/claude-opus-5-5", "medium (Codex default)"),
        ("codex", "default", "moonshot/kimi-k3", "medium (Codex default)"),
        (
            "claude-code",
            "default",
            "anthropic/claude-sonnet-5-5",
            "medium (Claude Code default)",
        ),
        ("hermes", "default", "openai/gpt-6.1-sol", "medium (Hermes default)"),
        # These routes have a version split; most recorded runs sent medium.
        (
            "codex",
            "default",
            "fireworks/qwen3.8-max",
            "medium (Codex default)",
        ),
        (
            "codex",
            "default",
            "zai/glm-5.2",
            "medium (Codex default)",
        ),
        ("codex", "default", "openrouter/qwen3.8-27b", "not recorded"),
        # OpenCode and Pi send nothing.
        (
            "opencode",
            "default",
            "anthropic/claude-sonnet-5-5",
            "high (Anthropic default)",
        ),
        ("pi", "default", "moonshot/kimi-k3", "max (Moonshot default)"),
        (
            "pi",
            "default",
            "openai/gpt-6.1-sol",
            "medium (OpenAI default)",
        ),
        ("pi", "default", "together/deepseek-v4.1-flash", "not recorded"),
        # What reached the model is not recorded.
        ("codex", "default", "openai/gpt-6.1-sol", "not recorded"),
        ("claude-code", "default", "anthropic/claude-sonnet-5", "not recorded"),
        ("claude-code", "default", "fireworks/kimi-k3", "not recorded"),
        ("alpha-cli", "default", "acme/coder-large", "not recorded"),
        ("codex", "default", None, "not recorded"),
        # A named level reads as it is.
        ("codex", "high", "openai/gpt-6.1-sol", "high"),
        ("pi", "low", None, "low"),
        (None, "default", None, "the car's default"),
    ],
)
def test_engine_map_label_names_the_setting_that_ran(car, engine_map, route, label):
    assert site_views.map_label(engine_map, car, route) == label
    first, space, rest = label.partition(" ")
    glyph = site_glyphs.icon(site_views.map_glyph(engine_map))
    markup = site_views.map_tag(engine_map, car, route)
    if engine_map == "default":
        before, gap, last = rest.rpartition(" ")
        assert markup.startswith(
            f'<b class="ent"><span class="ent-lead">{glyph}{html.escape(first)}</span>'
            f'{space}{html.escape(before)}{gap}<span class="map-tail">{html.escape(last)}'
            '<span class="map-info"><button'
        )
        assert '<use href="#info"/>' in markup
        context = site_views.car_name(car) if car else ""
        if route:
            context += (
                f" on {site_views.model_name(route)} via {site_views.host_name(route)}"
            )
        accessible_name = "About this engine map" + (
            f" for {context.strip()}" if context else ""
        )
        assert f'aria-label="{html.escape(accessible_name)}"' in markup
        assert 'popover="auto"' in markup
        assert html.escape(site_views.map_tip(car, route)) in markup
    else:
        assert markup == (
            f'<b class="ent"><span class="ent-lead">{glyph}{html.escape(first)}</span>'
            f"{space}{html.escape(rest)}</b>"
        )
        assert "map-info" not in markup


@pytest.mark.parametrize(
    "car,route,note",
    [
        (
            "codex",
            "anthropic/claude-opus-5-5",
            "Codex sends its own default thinking level, medium, when an entry sets none.",
        ),
        (
            "claude-code",
            "anthropic/claude-opus-5-5",
            "Claude Code sends its own default effort, medium, when an entry sets none.",
        ),
        (
            "hermes",
            "openai/gpt-6.1-sol",
            "Hermes sends its default thinking level, medium, when its setting is left empty.",
        ),
        (
            "pi",
            "openai/gpt-6.1-sol",
            "Pi sends no thinking level for this model, so OpenAI's default applies: medium.",
        ),
        (
            "opencode",
            "anthropic/claude-sonnet-5-5",
            "OpenCode's setup for this model sets no thinking level, so Anthropic's default applies: adaptive thinking at high effort.",
        ),
        (
            "opencode",
            "anthropic/claude-opus-5-5",
            "OpenCode's setup for this model sets no thinking level, so Anthropic's default applies: adaptive thinking at medium effort.",
        ),
        (
            "codex",
            "zai/glm-5.2",
            "Codex 0.159 sends its default, medium, when an entry sets none; 42 earlier runs on Codex 0.124 sent none and got Z.ai's default, dynamic thinking at max effort.",
        ),
        (
            "codex",
            "fireworks/qwen3.8-max",
            "Codex 0.159 sends its default, medium, when an entry sets none; 22 earlier runs on Codex 0.124 sent none and got Fireworks' default, xhigh.",
        ),
        (
            "codex",
            "openrouter/qwen3.8-27b",
            "Codex sends no thinking level for this model, and OpenRouter publishes no default, so the level that ran is not recorded.",
        ),
        (
            "pi",
            "together/deepseek-v4.1-flash",
            "Pi sends no thinking level for this model, and Together publishes no default, so the level that ran is not recorded.",
        ),
        (
            "codex",
            "openai/gpt-6.1-sol",
            "The bench did not record which thinking level Codex sent to this model.",
        ),
        (
            "alpha-cli",
            "acme/coder-large",
            "The bench did not record which thinking level Alpha Cli sent to this model.",
        ),
        (
            "codex",
            None,
            "The bench did not record which thinking level Codex sent by default.",
        ),
        (
            "alpha-cli",
            None,
            "The bench did not record which thinking level Alpha Cli sent by default.",
        ),
        (
            "hermes",
            None,
            "Hermes sends its default thinking level, medium, when its setting is left empty.",
        ),
    ],
)
def test_default_map_tip_explains_the_evidence(car, route, note):
    assert site_views.map_tip(car, route) == note


@pytest.mark.parametrize(
    "car", ["claude-code", "hermes", "pi", "opencode", "alpha-cli"]
)
@pytest.mark.parametrize("who", ["car", "route"])
def test_default_map_tip_supports_new_evidenced_pairings(monkeypatch, car, who):
    route = "acme/coder-large"
    monkeypatch.setitem(site_views.DEFAULT_SETTINGS, (car, route), ("high", who))
    name = site_views.car_name(car)
    expected = (
        f"{name} sends its own default thinking level, high, when an entry sets none."
        if who == "car"
        else f"{name} sends no thinking level for this model, so Acme's default applies: high."
    )
    # Existing car-specific wording takes precedence over the generic fallback.
    if (car, who) in site_views.DEFAULT_TIPS:
        expected = site_views.DEFAULT_TIPS[(car, who)].format(
            car=name, host="Acme", setting="high"
        )
    assert site_views.map_tip(car, route) == expected


def test_map_info_escapes_accessible_context():
    markup = site_views.map_info("Evidence", context='Car on "Model" <route>')
    assert (
        'aria-label="About this engine map for Car on &quot;Model&quot; &lt;route&gt;"'
        in markup
    )


def test_every_vocabulary_word_stands_beside_a_published_glyph():
    vocab = (REPO / "design/vocabulary.md").read_text("utf-8")
    rows = re.findall(
        r'<tr><td width="56" align="center">(.*?)</td><td><b>(.*?)</b>', vocab
    )
    assert len(rows) > 40
    for cell, word in rows:
        # Livery names a car, so it shows the five livery colours instead of a glyph.
        if word == "Livery":
            assert 'src="guide/assets/livery-light.svg"' in cell
            assert 'srcset="guide/assets/livery-dark.svg"' in cell
            continue
        ids = re.findall(r'src="guide/assets/glyphs/([a-z-]+)-light\.svg"', cell)
        assert ids and set(ids) <= PUBLISHED_GLYPHS, word
        dark_ids = re.findall(r'srcset="guide/assets/glyphs/([a-z-]+)-dark\.svg"', cell)
        assert dark_ids == ids, word
    # The docs carry a light and a dark tile for every published glyph.
    tiles = REPO / "design/guide/assets/glyphs"
    for glyph in PUBLISHED_GLYPHS:
        for theme in ("light", "dark"):
            assert (tiles / f"{glyph}-{theme}.svg").is_file(), (glyph, theme)


@pytest.fixture(scope="module")
def glyph_source():
    return runpy.run_path(str(REPO / "design/glyphs/paddock_glyphs.py"))


@pytest.mark.parametrize(
    "share,expected_large_arc,endpoint",
    [
        (-0.1, None, None),
        (0, None, None),
        (0.25, "0", ["13.50", "12.00"]),
        (0.5, "0", ["8.00", "17.50"]),
        (0.75, "1", ["2.50", "12.00"]),
        (1, None, None),
        (1.1, None, None),
    ],
)
def test_share_arc_handles_empty_full_and_fractional_shares(
    glyph_source, share, expected_large_arc, endpoint
):
    path = glyph_source["share_arc"](8, 12, 5.5, share)
    if share <= 0:
        assert path == ""
    elif share >= 1:
        # A full circle needs two distinct semicircles, returning to its start.
        points = re.findall(r"-?\d+(?:\.\d+)?", path)
        assert path.count("A") == 2
        assert points[:2] == points[-2:] == ["8.00", "6.50"]
        assert points[7:9] == ["8.00", "17.50"]
    else:
        points = re.findall(r"-?\d+(?:\.\d+)?", path)
        assert path.count("A") == 1
        assert points[:2] == ["8.00", "6.50"]
        assert points[2:7] == ["5.5", "5.5", "0", expected_large_arc, "1"]
        assert points[7:9] == endpoint


def test_fuel_triad_arcs_partition_the_input_ring(glyph_source):
    body = next(g[4] for g in glyph_source["GLYPHS"] if g[0] == "fuel-triad")
    paths = re.findall(r'<path d="([^"]+)"', body)
    assert len(paths) == 2
    remainder, cached = [re.findall(r"-?\d+(?:\.\d+)?", path) for path in paths]
    # Same circle, clockwise sweeps, opposite endpoints: no full-circle underlay.
    assert remainder[2:7] == ["5.5", "5.5", "0", "0", "1"]
    assert cached[2:7] == ["5.5", "5.5", "0", "1", "1"]
    assert remainder[:2] == cached[-2:]
    assert remainder[-2:] == cached[:2]
    assert '<circle cx="8" cy="12"' not in body


def test_info_is_one_published_glyph():
    sprite = (REPO / "design/glyphs/paddock-glyphs.svg").read_text("utf-8")
    assert sprite.count('<symbol id="info" ') == 1
    index = json.loads((REPO / "design/glyphs/index.json").read_text("utf-8"))
    assert [g for g in index if g["id"] == "info"] == [
        {"id": "info", "group": "new", "meaning": "a note about this value"}
    ]


def _inside_control(page: str, at: int) -> bool:
    """Whether offset ``at`` of ``page`` sits inside an open ``<a>`` or ``<button>``."""
    before = page[:at]
    return any(
        before.rfind(f"<{tag} ") > before.rfind(f"</{tag}>")
        or before.rfind(f"<{tag}>") > before.rfind(f"</{tag}>")
        for tag in ("a", "button")
    )


def test_built_engine_map_labels_have_only_default_tips(committed_pages):
    files, _ = committed_pages
    count = 0
    for name, page in files.items():
        if not name.endswith(".html") or not isinstance(page, str):
            continue
        for match in re.finditer(
            r'<b class="ent">(?:(?!</b>).)*?href="#engine-map(?:-[^"]+)?"(?:(?!</b>).)*?</b>',
            page,
            re.S,
        ):
            # The separator dot that may lead the tag is not part of its label.
            label = html.unescape(
                re.sub(
                    r"<[^>]+>",
                    "",
                    match[0]
                    .replace(site_views.DOT, "")
                    .split('<span class="map-info">')[0],
                )
            )
            assert not any(
                word in label
                for word in ("sends none", "sent by", "setting not recorded")
            ), (name, label)
            default = (
                label == "not recorded"
                or label == "the car's default"
                or label.endswith(" default)")
            )
            has_tip = '<span class="map-info">' in match[0]
            # A control cannot hold another: inside a link or button the label
            # stands without its info button.
            assert has_tip == (default and not _inside_control(page, match.start()))
            count += default
    assert count > 100


def test_finisher_map_info_stays_with_last_word(committed_pages):
    files, _ = committed_pages
    rows = [
        row
        for name, page in files.items()
        if name.startswith("races/") and name.endswith(".html")
        for row in re.findall(r'<li class="rc-finisher"[^>]*>.*?</li>', page)
        if 'class="map-info"' in row
    ]
    assert rows
    for row in rows:
        assert re.search(
            r'<span class="map-tail">[^<\s]+<span class="map-info"><button', row
        )


def test_map_info_has_text_sized_glyph_and_24px_hit_area(committed_pages):
    files, _ = committed_pages
    css = files["paddock.css"]
    assert ".map-tail { white-space: nowrap; }" in css
    button = _between(css, ".map-info-button {", "}")
    assert "width: 1em; height: 1em;" in button
    assert "padding: max(0px, calc((24px - 1em) / 2))" in button
    assert "margin: calc(-1 * max(0px, (24px - 1em) / 2)) 0" in button
    assert "box-sizing: content-box" in button
    assert "font: inherit" in button
    assert "28px" not in button
    assert ".map-info-button:focus-visible { outline: 2px solid currentColor;" in css


def test_map_tip_resets_inherited_label_styles(committed_pages):
    files, _ = committed_pages
    tip = _between(files["paddock.css"], ".map-tip {", "}")
    assert "white-space: normal;" in tip
    assert "font: 400 15px/1.5 var(--body);" in tip


def test_garage_map_info_stays_with_last_word(committed_pages):
    files, _ = committed_pages
    assert re.search(
        r'<span class="map-tail"><span data-slot="mapLast">[^<\s]+</span>'
        r'<span class="map-info"(?: hidden)?><button',
        files["garage/index.html"],
    )
    assert "var lastSpace = mapLabel.lastIndexOf(' ')" in site_garage.SCRIPT
    assert (
        "slot('map').textContent = mapLabel.slice(0, lastSpace + 1)"
        in site_garage.SCRIPT
    )
    assert (
        "slot('mapLast').textContent = mapLabel.slice(lastSpace + 1)"
        in site_garage.SCRIPT
    )


def test_garage_uses_the_same_default_notes(committed_pages):
    _, site = committed_pages
    view = site_garage.model(site)
    for driver in view["drivers"]:
        for car, *_ in view["cars"]:
            assert driver["defaultTips"][car] == site_views.map_tip(car, driver["id"])
    assert "info.hidden = state.map !== 'default'" in site_garage.SCRIPT
    assert "d.defaultTips[state.car]" in site_garage.SCRIPT


#: A level a default-map label must name, unless it says the setting is not recorded.
_LEVEL_WORD = re.compile(r"\b(?:low|medium|high|xhigh|max)\b")


def _names_a_setting(label: str) -> bool:
    return label == site_views.NOT_RECORDED or bool(_LEVEL_WORD.search(label))


def test_every_default_map_entry_names_its_setting():
    docs = [
        path
        for path in lb.result_paths(lb.DEFAULT_RESULTS)
        if "eval-bench" in path.name
    ]
    assert docs
    seen = set()
    for path in docs:
        for record in json.loads(lb.read_document_text(path))["records"]:
            car, _, route, engine_map = site_data.identity(record)
            if engine_map == "default":
                seen.add((car, route))
    assert seen
    # A synthetic route and car the table has never heard of.
    seen |= {
        ("codex", "newhost/brand-new-model"),
        ("delta-cli", "newhost/brand-new-model"),
    }
    for car, route in sorted(seen):
        label = site_views.map_label("default", car, route)
        assert _names_a_setting(label), (car, route, label)

    assert site_views.map_label("default", "codex", "newhost/brand-new-model") == (
        "not recorded"
    )


def _car_default_without_level(text: str, cars: set[str]) -> list[str]:
    """Each "<Car> default" in ``text`` (tags stripped) not led by "<level> ("."""
    plain = html.unescape(re.sub(r"<[^>]+>", "", text))
    found = []
    for car in cars:
        for match in re.finditer(rf"\b{re.escape(car)} default\b", plain):
            if not re.search(
                r"(?:low|medium|high|xhigh|max) \($", plain[: match.start()]
            ):
                found.append(plain[max(0, match.start() - 40) : match.end() + 20])
    return found


def test_no_built_page_names_a_car_default_without_its_level(tmp_path, committed_pages):
    for files, site in (committed_pages, _data_pages(_site_tree(tmp_path))):
        cars = {
            site_views.car_name(entry["car"])
            for entry in site.placed + site.partial + list(site.community["entries"])
        } | set(site_views.CAR_NAMES.values())
        for name, content in files.items():
            if isinstance(content, str) and name.endswith(".html"):
                assert not _car_default_without_level(content, cars), name


def test_driver_best_entry_marks_the_car_and_bolds_the_setting(committed_pages):
    files, site = committed_pages
    drivers = site_drivers.model(site)
    assert drivers
    for driver in drivers:
        best = driver["best"]
        line = _best_line(files[driver["file"]])
        car = site_views.car_name(best["car"])
        assert line.startswith(
            f"<span>in {site_views.tag('car', car)}"
            f" at engine map {site_views.map_tag(best['map'], best['car'], best['driver'])} · "
        ), (driver["file"], line)
        assert '<use href="#car"/>' in line and "<b" in line


def test_default_map_entries_name_the_setting_that_ran(data_page_site, monkeypatch):
    site = data_page_site
    best = site.placed[0]
    best.update(car="codex", map="default")
    route = next(r for r in build_site.ROUTES if r.file == site_drivers.INDEX)

    def driver_page() -> str:
        pages = site_drivers.pages(site, route, build_site.ROUTES)
        return pages[site_drivers.model(site)[0]["file"]]

    # No evidence for this car and route: the page says so, and claims no default.
    page = driver_page()
    line = _best_line(page)
    assert '<use href="#car"/></svg>Codex</span></b> at engine map' in line
    assert (
        '<use href="#engine-map"/></svg>not</span> '
        '<span class="map-tail">recorded<span class="map-info">' in line
    )
    assert "Codex default" not in page
    # The car sent the level.
    settings = site_views.DEFAULT_SETTINGS
    monkeypatch.setitem(settings, ("codex", best["driver"]), ("medium", "car"))
    page = driver_page()
    line = _best_line(page)
    assert (
        '<use href="#engine-map"/></svg>medium</span> (Codex '
        '<span class="map-tail">default)<span class="map-info">' in line
    )
    # The entry's wins-and-slips panel names it the same way, explained; the
    # car-by-car row, a button, names it without the info button.
    assert page.count('medium</span> (Codex <span class="map-tail">default)') >= 2
    assert "medium</span> (Codex default)</b> · " in page
    # The car sent nothing: the route's default, under the route's host.
    monkeypatch.setitem(settings, ("codex", best["driver"]), ("xhigh", "route"))
    host = site_views.host_name(best["driver"])
    line = _best_line(driver_page())
    assert (
        f'<use href="#engine-map"/></svg>xhigh</span> ({host} '
        '<span class="map-tail">default)<span class="map-info">' in line
    )


def test_driver_tag_names_the_model_behind_the_driver_glyph():
    glyph = site_glyphs.icon("driver")
    assert site_views.driver_tag("anthropic/claude-opus-5-5") == (
        f'<b class="ent"><span class="ent-lead">{glyph}Claude</span> Opus 5.5</b>'
    )
    # A page that told two routes to one model apart passes its own name.
    assert site_views.driver_tag("fireworks/kimi-k3", "Kimi K3 · Fireworks") == (
        f'<b class="ent"><span class="ent-lead">{glyph}Kimi</span> K3 · Fireworks</b>'
    )


def test_race_finishers_show_driver_car_and_map_glyphs(tmp_path):
    _, files = _race_site(tmp_path)
    race = json.loads(files["data/races/hard-review-alpha.json"])
    page = files["races/hard-review-alpha/index.html"]
    rows = re.findall(r'<li class="rc-finisher"[^>]*>.*?</li>', page)
    assert rows
    for row, finisher in zip(rows, race["classification"]["finishers"]):
        who = _between(row, '<span class="rc-who">', '<span class="rc-values">')
        # helmet, then car, then gauge, in that order.
        marks = re.findall(r'<use href="#([a-z-]+)"/>', who)
        assert marks[:2] == ["driver", "car"] and marks[2].startswith("engine-map")
        assert (
            f">{html.escape(site_views.model_name(finisher['driver']).split(' ')[0])}<"
            in who
        )
        assert finisher["driver"] not in who


def test_entry_pages_and_board_rows_tag_the_driver(tmp_path):
    files = build_site.build(_site_tree(tmp_path))
    standings = json.loads(files["data/standings.json"])
    names = site_views.driver_names(
        row["driver"] for row in standings["entries"] + standings["partial"]
    )
    board = _main(files["standings/index.html"])
    home = _main(files["index.html"])
    for row in standings["entries"]:
        tag = site_views.driver_tag(row["driver"], names[row["driver"]])
        assert tag in board, row["driver"]
        entry = _main(files[f"entries/{row['id']}/index.html"])
        # The chips name every entry by its tag; the hero names its own driver.
        assert tag in entry
        hero = _between(entry, '<section class="en-hero">', "</h1>")
        assert hero.endswith(html.escape(names[row["driver"]]))
    for leader in (row for row in standings["entries"] if row["place"] == 1):
        assert site_views.driver_tag(leader["driver"], names[leader["driver"]]) in home


def test_no_built_file_says_provider_default(tmp_path, committed_pages):
    for files in (committed_pages[0], build_site.build(_site_tree(tmp_path))):
        for name, content in files.items():
            if isinstance(content, str):
                assert "provider default" not in content, name
    for module in (site_garage, site_home, site_races, standings_pages, site_views):
        assert "provider default" not in Path(module.__file__).read_text("utf-8")


def test_pages_deploys_when_the_site_code_changes():
    pages_yml = lb.MODULE_ROOT / ".github" / "workflows" / "pages.yml"
    workflow = pages_yml.read_text("utf-8")
    push = workflow.split("  push:", 1)[1].split("  workflow_dispatch:", 1)[0]
    paths = re.findall(r'^\s+- "([^"]+)"$', push, flags=re.M)
    # Everything the build reads code or styles from redeploys the site.
    for needed in (
        "results/**",
        "scripts/build_site.py",
        "scripts/paddock_site/**",
        "scripts/leaderboard.py",
        "design/tokens.css",
        "design/glyphs/**",
    ):
        assert needed in paths, needed


def test_pit_wall_sort_toggles_direction_and_keeps_missing_values_last():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is needed to exercise the pit wall script")
    harness = r"""
const assert = require('node:assert/strict');
function element(attrs = {}) {
  return {
    attrs, listeners: {},
    getAttribute(key) { return this.attrs[key]; },
    hasAttribute(key) { return key in this.attrs; },
    setAttribute(key, value) { this.attrs[key] = value; },
    addEventListener(event, fn) { this.listeners[event] = fn; }
  };
}
const heads = ['desc', 'asc'].map(dir => {
  const th = element({'aria-sort': 'none'});
  th.button = element({'data-dir': dir});
  th.querySelector = () => th.button;
  return th;
});
const rows = [[1, 0.02], [3, 0.01], [null, null], [3, 0.01]].map((values, i) => {
  const row = element({'data-i': String(i)});
  const cells = [
    element(values[0] === null ? {} : {'data-k': values[0], 'data-n': 4}),
    element({'data-usd': values[1] === null ? '' : String(values[1])})
  ];
  row.querySelectorAll = () => cells;
  return row;
});
const body = {rows: rows.slice(), appendChild(row) {
  this.rows.splice(this.rows.indexOf(row), 1); this.rows.push(row);
}};
const tools = {querySelectorAll: () => []};
const mode = element();
const wall = {
  querySelector: selector => ({
    '[data-pitwall-tools]': tools, 'tbody': body, '[data-pitwall-mode]': mode
  })[selector],
  querySelectorAll: () => heads
};
global.document = {querySelector: () => wall};
eval(process.argv[1]);
function click(column, order, direction) {
  heads[column].button.listeners.click();
  assert.deepEqual(body.rows.map(row => Number(row.getAttribute('data-i'))), order);
  assert.equal(heads[column].getAttribute('aria-sort'), direction);
  assert.equal(heads[1 - column].getAttribute('aria-sort'), 'none');
}
click(0, [1, 3, 0, 2], 'descending');
click(0, [0, 1, 3, 2], 'ascending');
click(0, [1, 3, 0, 2], 'descending');
click(1, [1, 3, 0, 2], 'ascending');
click(1, [0, 1, 3, 2], 'descending');
click(0, [1, 3, 0, 2], 'descending');
"""
    subprocess.run(
        [node, "-e", harness, site_pit_wall.SCRIPT],
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )


@pytest.mark.parametrize(
    ("k", "n", "tone"),
    [
        (0, 1, 1),
        (1, 3, 1),
        (1, 2, 2),
        (69, 100, 2),
        (7, 10, 3),
        (4, 5, 4),
        (9, 10, 5),
        (19, 20, 6),
        (53, 54, 6),
        (1, 1, 7),
    ],
)
def test_pit_wall_shades_by_the_token_bins(k, n, tone):
    assert site_pit_wall.bin_of(k, n) == tone


def _pit_wall_rows(page: str) -> list[dict]:
    body = _between(page, "<tbody>", "</tbody>")
    rows = []
    for row in re.findall(r"<tr (.*?)</tr>", body):
        cells = re.findall(r'data-k="(\d+)" data-n="(\d+)"', row)
        rows.append(
            {
                "car": re.search(r'data-car="([^"]+)"', row)[1],
                "cells": [(int(k), int(n)) for k, n in cells[:-1]],
                "total": tuple(map(int, cells[-1])),
            }
        )
    return rows


def _check_pit_wall(files, site) -> None:
    view = site_pit_wall.model(site)
    columns = view["columns"]
    assert [c["races"] for c in columns] and sum(c["races"] for c in columns) == len(
        site.calendar
    )
    assert [row["id"] for row in view["rows"]] == [e["id"] for e in site.placed]
    for row, entry in zip(view["rows"], site.placed):
        assert sum(cell["k"] for cell in row["cells"]) == entry["k"] == row["k"]
        assert (
            sum(cell["n"] for cell in row["cells"]) == entry["n"] == len(site.calendar)
        )
        for cell, column in zip(row["cells"], columns):
            assert cell["n"] == column["races"], (row["id"], column["challenge"])
    # The page shows exactly those numbers, in standings order.
    page = files["pit-wall/index.html"]
    shown = _pit_wall_rows(page)
    assert len(shown) == len(site.placed)
    for got, entry in zip(shown, site.placed):
        assert got["car"] == entry["car"]
        assert got["total"] == (entry["k"], entry["n"])
        assert sum(k for k, _ in got["cells"]) == entry["k"]
        assert got["cells"] == [
            (entry["challenges"][c["challenge"]]["k"], c["races"]) for c in columns
        ]
    # Every column sorts; the table and the car chips carry the sideways cue.
    assert page.count('class="pw-sort"') == len(columns) + 2
    assert page.count("data-hscroll ") + page.count("data-hscroll>") >= 2
    assert "Scroll sideways for every challenge" in page


def test_pit_wall_heatmap_totals_equal_standings(tmp_path, committed_pages):
    _check_pit_wall(*_data_pages(_site_tree(tmp_path)))
    _check_pit_wall(*committed_pages)


def test_fuel_gap_says_why_there_is_no_bill():
    gap, sentence = site_views.fuel_gap, site_views.fuel_gap_sentence
    # Unmetered runs never recorded their tokens; unpriced ones have no price.
    assert gap(7, 7, 50) == "7 runs unmetered" and gap(1, 1, 3) == "1 run unmetered"
    assert gap(3, 1, 50) == "3 runs unpriced"
    assert gap(0, 0, 0) == "no race passed" and gap(0, 0, 9) == ""
    assert sentence(7, 7, 50, 54) == (
        "7 of its 54 counted runs did not record their tokens, so there is no fuel bill."
    )
    assert sentence(3, 1, 50, 54).startswith(
        "3 of its 54 counted runs have no per-token"
    )
    assert sentence(0, 0, 0, 54) == "It passed no race, so there is no fuel bill."


def test_every_missing_fuel_bill_says_how_many_runs_lack_a_price(committed_pages):
    files, site = committed_pages
    standings = json.loads(files["data/standings.json"])
    for entry in standings["entries"] + standings["partial"]:
        # A bill exactly when every counted run is priced and some race passed.
        unpriced, unmetered = entry["unpricedRuns"], entry["unmeteredRuns"]
        assert 0 <= unmetered <= unpriced <= entry["n"], entry["id"]
        assert (entry["costPerPass"] is None) == (unpriced > 0 or entry["k"] == 0)
    wall = files["pit-wall/index.html"]
    fuel = re.findall(
        r'<td class="pw-cell pw-fuel" data-usd="([^"]*)">(.*?)</td>', wall
    )
    assert fuel and all(">–<" not in cell for _, cell in fuel)
    for usd, cell in fuel:
        if usd:
            continue
        # No bill: say so, say why in the cell, and the whole sentence on hover.
        assert '<span class="pw-noprice" title="' in cell and ">no price<small>" in cell
        assert re.search(r"<small>\d+ runs? (unmetered|unpriced)</small>", cell), cell
        assert "so there is no fuel bill." in cell
    # The timing tower says the same in its words.
    tower = files["standings/index.html"]
    assert "Not every run has a per-token price" not in tower
    # Token backfills can leave every placed entry fully metered.
    unmetered_explanation = (
        "counted runs did not record their tokens, so there is no fuel bill."
    )
    assert (unmetered_explanation in tower) == any(
        entry["unpricedRuns"] > 0 and entry["unmeteredRuns"] == entry["unpricedRuns"]
        for entry in site.placed
    )


def test_entry_chips_and_pit_wall_meta_keep_words_and_dots_together(committed_pages):
    files, site = committed_pages
    entry = next(
        name
        for name in sorted(files)
        if name.startswith("entries/")
        and name.endswith(".html")
        and name != "entries/index.html"
    )
    chips = _between(files[entry], '<nav class="en-chips"', "</nav>")
    # The chip's words are one text run in one box, so "in" never splits.
    for chip in re.findall(r"<a [^>]*>(.*?)</a>", chips):
        assert chip.count('<span class="en-chip-who">') == 1
        outside = re.sub(r'<span class="en-chip-who">.*</span>', "", chip)
        assert " in " not in outside and "·" not in outside
        assert site_views.DOT in chip
    wall = files["pit-wall/index.html"]
    metas = re.findall(r"<small>(.*?)</small></span></div></th>", wall, re.S)
    assert metas
    for meta in metas:
        # Each dot leads its item: the map's rides in the tag, the rank's in a span.
        assert meta.count(site_views.DOT) == 1
        assert re.search(
            r'<span class="pw-place">·&nbsp;=?\d+(st|nd|rd|th)</span>$', meta
        )


def test_browser_pit_wall_and_entry_chips_wrap_whole_at_phone_width(
    committed_pages, tmp_path
):
    executable = os.environ.get("PADDOCK_BROWSER_EXECUTABLE")
    if not executable:
        pytest.skip("Local Chromium pass requires PADDOCK_BROWSER_EXECUTABLE")
    browser_api = pytest.importorskip("playwright.sync_api")
    files, _ = committed_pages
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
    entries = [
        n
        for n in sorted(files)
        if n.startswith("entries/")
        and n.endswith("/index.html")
        and n != "entries/index.html"
    ]
    lines = r"""root => {
      const tops = el => { const r = document.createRange(); r.selectNodeContents(el);
        return new Set([...r.getClientRects()].map(x => Math.round(x.top))).size; };
      const dotEnds = [...root.querySelectorAll('.ent-sep, .pw-place')].filter(sep => {
        const next = sep.classList.contains('pw-place') ? sep : sep.nextElementSibling;
        return Math.abs(sep.getBoundingClientRect().top - next.getBoundingClientRect().top) > 4;
      }).length;
      const words = [...root.querySelectorAll('.en-chip-who')].map(el => {
        const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT); let n, split = 0;
        while ((n = w.nextNode())) { for (const word of n.textContent.split(/\s+/).filter(Boolean)) {
          const i = n.textContent.indexOf(word); const r = document.createRange();
          r.setStart(n, i); r.setEnd(n, i + word.length);
          if (new Set([...r.getClientRects()].map(x => Math.round(x.top))).size > 1) split += 1; } }
        return split; }).reduce((a, b) => a + b, 0);
      return { dotEnds, splitRanks: [...root.querySelectorAll('.pw-place')].filter(el => tops(el) > 1).length,
               splitWords: words };
    }"""
    with browser_api.sync_playwright() as api:
        browser = api.chromium.launch(executable_path=executable)
        try:
            context = browser.new_context(
                viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
            )
            context.route("https://**", lambda route: route.abort())
            page = context.new_page()
            for name in ("pit-wall/index.html", *entries[:6]):
                page.goto((tmp_path / name).as_uri())
                got = page.locator("main").evaluate(lines)
                assert got == {"dotEnds": 0, "splitRanks": 0, "splitWords": 0}, (
                    name,
                    got,
                )
            context.close()
        finally:
            browser.close()


def _check_driver_pages(files, site) -> None:
    featured = list(dict.fromkeys(entry["driver"] for entry in site.placed))
    slugs = site_drivers.slugs(featured)
    expected = {site_drivers.page_file(slugs[d]) for d in featured}
    built = {n for n in files if n.startswith("drivers/") and n != site_drivers.INDEX}
    assert built == expected
    index = files[site_drivers.INDEX]
    assert {f"drivers/{slugs[d]}/index.html" for d in featured} <= _local_links(
        site_drivers.INDEX, index
    )
    # The overview carries one pick row: a chip per driver page, in card order,
    # and none of them current.
    cards = re.findall(r'<a class="dv-card" href="([^"]+)"', index)
    assert index.count('<nav class="dv-pick"') == 1
    pick = _between(index, '<nav class="dv-pick"', "</nav>")
    hero, after = index.split('<nav class="dv-pick"', 1)
    assert 'class="page-hero"' in hero
    assert after.split("</nav>", 1)[1].startswith('<div class="dv-cards">')
    chips = re.findall(r'<a class="chip" href="([^"]+)"([^>]*)>', pick)
    assert (
        [href for href, _ in chips]
        == cards
        == [
            layout.href(site_drivers.page_file(slugs[d]), site_drivers.INDEX)
            for d in featured
        ]
    )
    assert all("aria-current" not in rest for _, rest in chips)
    names = site.driver_names
    for driver in featured:
        name = site_drivers.page_file(slugs[driver])
        page = files[name]
        entries = [e for e in site.placed if e["driver"] == driver]
        best = entries[0]
        assert f"<h1>{html.escape(names[driver])}</h1>" in page
        assert f'<span class="big-num">{site_views.pct(best["rate"])}</span>' in page
        assert page.count('class="dv-row"') == len(entries)
        assert page.count("data-slips=") == len(entries)
        # The page is marked as the drivers route and links back to every driver.
        mark = f'href="{layout.href(site_drivers.INDEX, name)}" aria-current="page"'
        assert mark in page
        assert {f"drivers/{slugs[d]}/index.html" for d in featured} <= _local_links(
            name, page
        )
        # Its own pick row lists every driver page and marks only this one.
        assert page.count('<nav class="dv-pick"') == 1
        pick = _between(page, '<nav class="dv-pick"', "</nav>")
        chips = re.findall(r'<a class="chip" href="([^"]+)"([^>]*)>', pick)
        assert [href for href, _ in chips] == [
            layout.href(site_drivers.page_file(slugs[d]), name) for d in featured
        ]
        assert [href for href, rest in chips if 'aria-current="page"' in rest] == [
            layout.href(name, name)
        ]
        assert "Cheapest way to run" in page or "no fuel bill to compare" in page


def test_every_driver_page_builds(tmp_path, committed_pages):
    _check_driver_pages(*_data_pages(_site_tree(tmp_path)))
    _check_driver_pages(*committed_pages)
    files, site = committed_pages
    assert len([n for n in files if n.startswith("drivers/")]) > 2


#: Elements HTML never closes, so a parser stack must not wait for them.
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link"}
_VOID |= {"meta", "source", "track", "wbr"}


class _Nesting(HTMLParser):
    """Each ``<a>`` or ``<button>`` opened inside another, with its ancestor."""

    def __init__(self, page: str):
        super().__init__()
        self.stack: list[tuple[str, str]] = []
        self.nested: list[tuple[str, str, str]] = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        if tag in _VOID:
            return
        cls = dict(attrs).get("class") or ""
        if tag in ("a", "button"):
            outer = [t for t in self.stack if t[0] in ("a", "button")]
            if outer:
                self.nested.append((outer[-1][0], outer[-1][1], f"{tag}.{cls}"))
        self.stack.append((tag, cls))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break


def test_no_built_page_puts_a_link_or_button_inside_another(committed_pages):
    # A control cannot hold another: the parser closes an outer button at an
    # inner one, and everything after falls out of the row.
    builds = (committed_pages[0], build_site.build(FIXTURE))
    walked = 0
    for files in builds:
        for name, page in files.items():
            if not name.endswith(".html") or not isinstance(page, str):
                continue
            walked += 1
            assert _Nesting(page).nested == [], name
    assert walked > len(build_site.ROUTES)


def _dv_rows(page: str) -> list[str]:
    return re.findall(r'<button type="button" class="dv-row".*?</button>', page, re.S)


def _skeleton(row: str) -> list[tuple[str, str]]:
    """The row's elements, tag and class, with the words of each tag left out."""
    words = re.sub(r'<b class="ent">.*?</b>', "<b></b>", row, flags=re.S)
    return [(tag, attrs.get("class", "")) for tag, attrs in Elements(words).items]


def test_driver_rows_lay_out_alike_and_keep_the_map_explanation(committed_pages):
    files, site = committed_pages
    explained = plain = 0
    for driver in site_drivers.model(site):
        page = files[driver["file"]]
        rows = _dv_rows(page)
        assert len(rows) == len(driver["entries"])
        for index, (row, entry) in enumerate(zip(rows, driver["entries"])):
            car, engine_map, route = entry["car"], entry["map"], entry["driver"]
            # Glyph and car, then the engine map and fuel, then the bar; the
            # percentage last: the same elements whether or not the map is explained.
            assert _skeleton(row) == [
                ("button", "dv-row"),
                ("span", "dv-livery"),
                ("span", "dv-row-main"),
                ("span", "dv-row-who"),
                ("b", ""),
                ("span", "dv-row-map"),
                ("b", ""),
                ("span", "dv-bar"),
                ("span", ""),
                ("span", "dv-pct"),
            ], (driver["file"], index)
            assert site_views.car_tag(car) in row
            label = site_views.map_tag(engine_map, car, route, explain=False)
            assert f'<span class="dv-row-map">{label} · ' in row
            assert "map-info" not in row
            # The row controls its panel, whose title names the same entry
            # with the map's explanation, reachable by keyboard and screen reader.
            assert f'aria-controls="slips-{index}"' in row
            panel = _between(
                page, f'<div class="dv-slips" id="slips-{index}"', '<div class="dv-cat'
            )
            explain = site_views.map_tag(engine_map, car, route)
            assert explain in panel
            if engine_map == "default":
                assert '<button type="button" class="map-info-button"' in explain
                assert site_views.map_tip(car, route) in html.unescape(explain)
                explained += 1
            else:
                plain += 1
    assert explained and plain


def test_driver_row_car_name_has_one_style(committed_pages):
    files, site = committed_pages
    rules = _css_rules(files["paddock.css"])
    selectors = [s.strip() for group in rules for s in group.split(",")]
    for driver in site_drivers.model(site):
        for row, entry in zip(_dv_rows(files[driver["file"]]), driver["entries"]):
            who = _between(
                row, '<span class="dv-row-who">', '<span class="dv-row-map">'
            )
            # One bold element holds the whole name, glyph and words.
            assert who == site_views.car_tag(entry["car"])
            assert who.count("<b ") == 1
    # No rule styles a word of the name apart: nothing in a row reaches a bare
    # span or the name's first word, and the shared first-word rule sets no type.
    rows = re.compile(r"\.dv-row(-main|-who)?(?![\w-])")
    for selector in selectors:
        *outer, last = re.split(r"[\s>+~]+", selector)
        if outer and rows.search(outer[-1]):
            assert last != "span" and "ent-lead" not in last, selector
    lead = rules[".ent-lead"]
    assert not re.search(r"\b(color|font[\w-]*)\s*:", lead), lead
    quiet = rules[".dv-row-map"]
    assert "color: var(--ink-2)" in quiet and "font-size: 14px" in quiet


def test_standings_rank_column_fits_the_widest_rank(committed_pages, tmp_path):
    for files in (committed_pages[0], _data_pages(_site_tree(tmp_path))[0]):
        standings = json.loads(files["data/standings.json"])
        entries = standings["entries"]
        board = _between(files["standings/index.html"], '<div class="st-board"', ">")
        labels = [standings_pages.place_label(r["place"], r["tie"]) for r in entries]
        labels += [label for _, label in standings_pages.fuel_ranks(entries)]
        assert f'style="--st-pos-ch:{max(map(len, labels))};"' in board
        page = _between(files["entries/index.html"], '<div class="st-page', ">")
        rows = entries + standings["partial"]
        widest = max(
            len(standings_pages.place_label(r["place"], r["tie"])) for r in rows
        )
        assert f'style="--st-pos-ch:{widest};"' in page
    rules = _css_rules(committed_pages[0]["paddock.css"])
    # The column is an auto track sized by the rank itself: never under its old
    # 34px, wide enough for every character of the widest rank, on one line.
    for selector in (".st-grid", ".en-list-row"):
        assert "grid-template-columns: auto 6px minmax(0, 1fr) 76px" in rules[selector]
    pos = "".join(body for s, body in rules.items() if s == ".st-pos")
    assert "min-width: max(34px, calc(var(--st-pos-ch, 2) * 1ch))" in pos
    assert "white-space: nowrap" in pos
    # The scale's first cell is a rank cell too, so its ticks stay over the bars.
    assert '<div class="st-scale st-grid' in committed_pages[0]["standings/index.html"]
    assert re.search(
        r'<div class="st-scale st-grid[^"]*"[^>]*><span class="st-pos"></span>',
        committed_pages[0]["standings/index.html"],
    )


@pytest.mark.parametrize(
    ("label", "source"),
    [
        (".st-tick", "standings"),
        (".hr-ticks span", "learn"),
        (".rp-axis span", "learn"),
    ],
)
def test_scale_tick_labels_stay_on_one_line_inside_the_axis(label, source):
    css = {"standings": standings_pages.CSS, "learn": learn.CSS}[source]
    rules = _css_rules(css)
    assert "white-space: nowrap" in rules[label]
    assert "transform: translateX(-50%)" in rules[label]
    assert "transform: none" in rules[f"{label}:first-child"]
    assert "transform: translateX(-100%)" in rules[f"{label}:last-child"]


def test_standings_scale_labels_give_way_at_its_ends_on_a_narrow_axis():
    css = standings_pages.CSS
    assert "container-type: inline-size" in _css_rules(css)[".st-ticks"]
    for query, tick in (("220px", "nth-last-child(2)"), ("180px", "nth-child(2)")):
        assert (
            f"@container (max-width: {query}) {{ .st-tick:{tick} {{ color: transparent; }} }}"
            in css
        )
    # The tick mark is drawn apart from the label's text, so it stays.
    assert "background: var(--viz-interval)" in _css_rules(css)[".st-tick::after"]


def _covers(selector: str, tag: str, attrs: dict) -> bool:
    """Whether a one-compound ``selector`` matches an element of ``tag``/``attrs``."""
    if re.search(r"[\s>+~]", selector):
        return False
    classes = set((attrs.get("class") or "").split())
    head = re.match(r"[a-z][a-z0-9]*", selector)
    if head and head[0] != tag:
        return False
    for kind, name in re.findall(r"([.\[])([\w-]+)", selector):
        if kind == "." and name not in classes:
            return False
        if kind == "[" and name not in attrs:
            return False
    return not re.search(r":", selector)


def test_the_hidden_attribute_always_hides(committed_pages, parse_elements):
    css = committed_pages[0]["paddock.css"]
    rules = _css_rules(css)
    hiding = {
        s.strip(): body
        for group, body in rules.items()
        for s in group.split(",")
        if "[hidden]" in s
    }
    showing = {
        s.strip(): body
        for group, body in rules.items()
        for s in group.split(",")
        if "[hidden]" not in s and re.search(r"(^|;)\s*display:\s*(?!none)", body)
    }
    checked = 0
    for files in (committed_pages[0], build_site.build(FIXTURE)):
        for name, page in files.items():
            if not name.endswith(".html") or not isinstance(page, str):
                continue
            for tag, attrs in parse_elements(page):
                if "hidden" not in attrs:
                    continue
                if not any(_covers(s, tag, attrs) for s in showing):
                    continue
                checked += 1
                # A class that sets a display has a [hidden] rule for it that
                # hides, or keeps the space but shows nothing (the home hero).
                assert any(
                    _covers(s, tag, attrs)
                    and re.search(r"display:\s*none|visibility:\s*hidden", body)
                    for s, body in hiding.items()
                ), (name, tag, attrs)
    assert checked
    # The races grid's "Show all" and a race's "Show all finishers" are buttons.
    assert "display: none" in rules[".btn[hidden]"]
    assert css.index(".btn[hidden]") > css.index(".btn {")
    # PR 88's home hero controls still keep their space while hidden.
    for keep in (".home-go[hidden]", ".home-start[hidden]"):
        assert "visibility: hidden" in rules[keep]
        assert not re.search(r"display:\s*none", rules[keep]), keep
    assert not re.search(r"\[hidden\][^{]*\{[^}]*!important", css)


def test_races_script_shows_all_only_while_cards_are_hidden():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required to execute the races JavaScript")
    # Synthetic calendar: one challenge fits the first screen, one does not.
    harness = (
        _RACES_DOM
        + """
var first = 12, few = 6, many = first + 1;
var chips = ['all', 'few', 'many'].map(c => element({'data-challenge': c}));
var sorts = ['hard', 'name'].map(s => element({'data-sort': s}));
var group = element();
group.querySelectorAll = () => nodeList(chips);
chips.forEach(c => c.parentNode = group);
sorts.forEach(s => s.parentNode = element());
var kinds = Array(few).fill('few').concat(Array(many).fill('many'));
var cards = kinds.map((c, i) =>
  element({'data-challenge': c, 'data-rate': String(i), 'data-name': 'race ' + i}));
var grid = element({'data-first': String(first)});
grid.querySelectorAll = () => nodeList(cards);
grid.appendChild = () => {};
var scroll = element();
scroll.parentNode = element();
var controls = element();
controls.querySelectorAll = s => nodeList(s === '[data-challenge]' ? chips : sorts);
controls.querySelector = () => scroll;
var more = element();
var document = {querySelector(s) {
  return {'[data-races-grid]': grid, '[data-races-controls]': controls,
    '[data-races-more]': more}[s] || null;
}};
var window = {
  location: {href: 'https://example.com/races/?challenge=few'},
  history: {replaceState(state, title, url) { window.location.href = url; }},
  addEventListener() {}
};
var getComputedStyle = () => ({getPropertyValue: () => '1'});
"""
    )
    assertions = """
var shown = () => cards.filter(c => !c.hidden).length;
// Every card of a small challenge shows, so there is nothing to show all of.
assert.equal(shown(), few);
assert.equal(more.hidden, true);
// A challenge over the first screen shows the first cards and the button.
chips[2].events.click();
assert.equal(shown(), first);
assert.equal(more.hidden, false);
assert.equal(more.textContent, 'Show all ' + many + ' races');
more.events.click();
assert.equal(shown(), many);
assert.equal(more.hidden, false);
assert.equal(more.textContent, 'Show fewer');
more.events.click();
assert.equal(shown(), first);
assert.equal(more.textContent, 'Show all ' + many + ' races');
// All: every challenge together is over the first screen again.
chips[0].events.click();
assert.equal(shown(), first);
assert.equal(more.hidden, false);
assert.equal(more.textContent, 'Show all ' + cards.length + ' races');
chips[1].events.click();
assert.equal(shown(), few);
assert.equal(more.hidden, true);
"""
    subprocess.run(
        [node, "-e", harness + site_races.SCRIPT + assertions],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )


def test_browser_races_show_all_is_hidden_until_cards_are(committed_pages, tmp_path):
    executable = os.environ.get("PADDOCK_BROWSER_EXECUTABLE")
    if not executable:
        pytest.skip("Local Chromium pass requires PADDOCK_BROWSER_EXECUTABLE")
    browser_api = pytest.importorskip("playwright.sync_api")
    files, _ = committed_pages
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
    races = json.loads(files["data/races.json"])
    counts = {row["challenge"]: row["races"] for row in races["challenges"]}
    first = site_races.GRID_FIRST
    small = next((c for c, n in counts.items() if n <= first), None)
    assert small is not None, f"No challenge with <= {first} races found"
    large = sum(counts.values()) > first  # every challenge together
    grid = (tmp_path / "races/index.html").as_uri()
    with browser_api.sync_playwright() as api:
        browser = api.chromium.launch(executable_path=executable)
        try:
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.route("https://**", lambda route: route.abort())
            more = page.locator("[data-races-more]")
            page.goto(f"{grid}?challenge={small}")
            assert more.evaluate("e => getComputedStyle(e).display") == "none"
            assert page.locator(".rc-card:visible").count() == counts[small]
            page.goto(grid)
            if large:
                assert more.evaluate("e => getComputedStyle(e).display") != "none"
                more.click()
                assert (
                    page.locator(".rc-card:visible").count()
                    == page.locator(".rc-card").count()
                )
                assert more.inner_text() == "Show fewer"
        finally:
            browser.close()


def test_pit_wall_sticky_entry_column_has_an_edge():
    rules = _css_rules(site_pit_wall.CSS)
    edge = rules[".pw-table th.pw-entry::after"]
    assert "left: 100%" in edge and "border-left: 1px solid var(--rule)" in edge
    assert "pointer-events: none" in edge
    assert "background: var(--paper)" in rules[".pw-table th.pw-entry"]


def test_data_pages_link_resolve_and_use_only_published_glyphs(committed_pages):
    files, _ = committed_pages
    names = _data_page_names(files)
    assert {"garage/index.html", "pit-wall/index.html", "drivers/index.html"} <= set(
        names
    )
    for name in names:
        page = files[name]
        for link in _local_links(name, page):
            assert link in files, (name, link)
        ids = set(re.findall(r'<symbol id="([^"]+)"', page))
        assert set(re.findall(r'<use href="#([^"]+)"', page)) <= ids, name
        assert page.count('<svg class="symbols"') == 1, name
        assert not _stray_product_names(page), (name, _stray_product_names(page))
        assert "faster" not in page.lower(), name
        head = page.split("<head>", 1)[1].split("</head>", 1)[0]
        assert re.findall(r"<title>(.*?)</title>", head)[0].endswith(" · Agent Paddock")


def test_data_pages_wait_for_trust_sign_off_without_numbers(tmp_path):
    demoted = {BENCH: {"level": "self-reported", "evidence": [], "sign_off": None}}
    files, _ = _data_pages(_site_tree(tmp_path, demoted))
    assert {n for n in files if n.startswith("drivers/")} == {site_drivers.INDEX}
    for name in ("garage/index.html", "pit-wall/index.html", site_drivers.INDEX):
        main = _between(files[name], '<main class="wrap">', "</main>")
        text = " ".join(" ".join(Text(main).text).split())
        assert "Waiting on checks." in text, name
        assert not re.search(r"\d", text), (name, text)
        assert "data-garage" not in main and "data-pitwall" not in main


@pytest.mark.parametrize(
    ("provider_id", "name"),
    [
        ("openai/gpt-6.1-sol", "GPT-6.1 Sol"),
        ("anthropic/claude-opus-5-5", "Claude Opus 5.5"),
        ("google/gemini-3.8-flash", "Gemini 3.8 Flash"),
        ("together/deepseek-v4.1-flash", "DeepSeek V4.1 Flash"),
        ("openrouter/qwen3.8-27b", "Qwen 3.8 27B"),
        ("zai/glm-5.2", "GLM 5.2"),
        ("moonshot/kimi-k3", "Kimi K3"),
    ],
)
def test_driver_names_read_like_the_design(provider_id, name):
    assert site_views.model_name(provider_id) == name


def test_driver_names_that_collide_name_their_host():
    names = site_views.driver_names(
        ["moonshot/kimi-k3", "fireworks/kimi-k3", "zai/glm-5.2"]
    )
    assert names == {
        "fireworks/kimi-k3": "Kimi K3 · Fireworks",
        "moonshot/kimi-k3": "Kimi K3 · Moonshot",
        "zai/glm-5.2": "GLM 5.2",
    }


def test_embedded_page_data_cannot_close_its_script():
    block = site_views.json_script("x", {"name": "</script><b>&"})
    assert block.count("</script>") == 1 and "<b>" not in block
    assert json.loads(
        _between(block, '<script type="application/json" id="x">', "</script>")
    ) == {"name": "</script><b>&"}


# The live ticker is the dynamic data source for the home page. Keep its
# endpoint contract here; synthetic API helpers are shared through a support module.
from api_test_support import (  # noqa: E402
    SEED_A,
    SEED_B,
    FakeS3,
    _template,
    auth,
    b64,
    expect,
    register,
    sign,
)
from paddock_api.app import Request  # noqa: E402
from paddock_api.canonical import canonical_json  # noqa: E402
from paddock_api.handler import handle_event  # noqa: E402
from paddock_api.storage import S3BundleBlobs  # noqa: E402

# -- public live ticker -------------------------------------------------------------


def live_document():
    return {
        "schema": "paddock-live/v1",
        "updated": "04:44Z",
        "updatedIso": "2026-11-03T04:44:58Z",
        "racing": 1,
        "ticks": [
            {
                "who": "Example driver",
                "what": "Example race",
                "kind": "racing",
                "flagName": "GREEN · RACING",
                "flag": "#00C27A",
                "when": "now",
            }
        ],
    }


def live_envelope(key_id, document=None, seed=SEED_A):
    document = live_document() if document is None else document
    return {
        "document": document,
        "key_id": key_id,
        "signature": b64(sign(seed, canonical_json(document).encode("utf-8"))),
    }


def put_live(api, envelope, token="tok-maint-0003"):
    body = envelope if isinstance(envelope, bytes) else json.dumps(envelope).encode()
    return api.handle(Request("PUT", "/live", auth(token), body))


def test_live_signed_round_trip_replaces_one_object_and_public_read_skips_auth(api):
    key = register(api, token="tok-maint-0003")
    doc = live_document()
    # Key ordering and transport whitespace do not affect signing.
    envelope = live_envelope(key, doc)
    expect(put_live(api, json.dumps(envelope, indent=2).encode()), 200)
    doc["ticks"] = []
    doc["racing"] = 0
    expect(put_live(api, live_envelope(key, doc)), 200)
    api.resolver.calls.clear()
    response = api.handle(Request("GET", "/live", {"authorization": "bad"}))
    assert response.body == doc
    assert response.headers["cache-control"] == "public, max-age=60"
    assert api.resolver.calls == []
    assert api.storage.blobs.objects == {
        "live.json": canonical_json(doc).encode("utf-8")
    }
    assert "signature" not in response.body and "key_id" not in response.body


def test_live_missing_document_is_safe_and_not_cached(api):
    response = api.handle(Request("GET", "/live", {}))
    expect(response, 404, "live_unavailable")
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "raw",
    [
        b'{"private":"stored-content-marker","private":2}',
        b'{"private":"stored-content-marker"}',
        b"\xff",
    ],
)
def test_live_invalid_stored_document_has_defined_error_and_logs_only_digest(
    api, caplog, raw
):
    api.storage.blobs.objects["live.json"] = raw
    with caplog.at_level(logging.INFO, logger="paddock_api"):
        result = handle_event(
            api, {"rawPath": "/live", "requestContext": {"http": {"method": "GET"}}}
        )
    assert result["statusCode"] == 503
    assert json.loads(result["body"])["error"] == "invalid_stored_live"
    assert result["headers"]["cache-control"] == "no-store"
    assert result["headers"]["access-control-allow-origin"] == "https://agentpaddock.ai"
    assert hashlib.sha256(raw).hexdigest() in caplog.text
    assert "stored-content-marker" not in caplog.text + result["body"]
    assert "unhandled" not in caplog.text


def test_live_header_merge_is_case_insensitive(api, monkeypatch):
    from paddock_api import handler

    key = register(api, token="tok-maint-0003")
    expect(put_live(api, live_envelope(key)), 200)
    monkeypatch.setattr(handler, "_HEADERS", {"Cache-Control": "no-store"})
    result = handle_event(
        api, {"rawPath": "/live", "requestContext": {"http": {"method": "GET"}}}
    )
    assert [
        (name, value)
        for name, value in result["headers"].items()
        if name.lower() == "cache-control"
    ] == [("cache-control", "public, max-age=60")]
    # The inverse casing must also respect the operation-specific override.
    monkeypatch.setattr(handler, "_HEADERS", {"cache-control": "no-store"})
    response = handler.to_event_response(
        handler.Response(200, {}, {"Cache-Control": "public, max-age=60"})
    )
    assert response["headers"] == {"cache-control": "public, max-age=60"}


@pytest.mark.parametrize(
    "origin",
    [
        "https://agentpaddock.ai",
        "https://example.org",
        "https://agentpaddock.ai.example.org",
    ],
)
@pytest.mark.parametrize("method", ["GET", "PUT", "OPTIONS", "DELETE"])
def test_live_cors_is_fixed_to_site_on_success_and_errors(api, origin, method):
    result = handle_event(
        api,
        {
            "rawPath": "/live",
            "requestContext": {"http": {"method": method}},
            "headers": {"origin": origin},
        },
    )
    assert result["headers"]["access-control-allow-origin"] == "https://agentpaddock.ai"
    if method == "OPTIONS":
        assert result["statusCode"] == 200
        assert result["headers"]["access-control-allow-methods"] == "GET, PUT, OPTIONS"
        assert (
            result["headers"]["access-control-allow-headers"]
            == "authorization, content-type"
        )


def test_live_lambda_success_headers_and_malformed_transport(api):
    key = register(api, token="tok-maint-0003")
    expect(put_live(api, live_envelope(key)), 200)
    event = {"rawPath": "/live", "requestContext": {"http": {"method": "GET"}}}
    result = handle_event(api, event)
    assert result["headers"]["cache-control"] == "public, max-age=60"
    assert json.loads(result["body"]) == live_document()
    result = handle_event(api, {**event, "isBase64Encoded": True, "body": "%%%"})
    assert result["statusCode"] == 400
    assert result["headers"]["cache-control"] == "no-store"
    assert result["headers"]["access-control-allow-origin"] == "https://agentpaddock.ai"


def test_live_requires_token_owned_key_and_current_maintainer_role(api):
    maint_key = register(api, token="tok-maint-0003")
    user_key = register(api, seed=SEED_B)
    envelope = live_envelope(maint_key)
    expect(
        api.handle(Request("PUT", "/live", {}, json.dumps(envelope).encode())),
        401,
        "unauthenticated",
    )
    expect(put_live(api, envelope, "tok-alice-0001"), 403, "key_not_owned")
    expect(
        put_live(api, live_envelope(user_key, seed=SEED_B), "tok-alice-0001"),
        403,
        "maintainer_required",
    )
    expect(put_live(api, live_envelope("unknown")), 404, "unknown_key")
    api.maintainers = frozenset()
    expect(put_live(api, envelope), 403, "maintainer_required")
    assert not api.storage.blobs.objects


@pytest.mark.parametrize("signature", [None, "", "bad", b64(bytes(64))])
def test_live_invalid_signatures_leave_previous_document_untouched(api, signature):
    key = register(api, token="tok-maint-0003")
    expect(put_live(api, live_envelope(key)), 200)
    previous = dict(api.storage.blobs.objects)
    envelope = live_envelope(key)
    envelope["signature"] = signature
    expect(put_live(api, envelope), 422, "invalid_live_signature")
    assert api.storage.blobs.objects == previous


def test_live_signature_binds_every_document_field_and_key(api):
    key = register(api, token="tok-maint-0003")
    envelope = live_envelope(key)
    envelope["document"]["racing"] = 2
    expect(put_live(api, envelope), 422, "invalid_live_signature")
    expect(
        put_live(api, live_envelope(key, seed=SEED_B)), 422, "invalid_live_signature"
    )


def test_live_and_submission_signed_schemas_are_disjoint(api):
    key = register(api, token="tok-maint-0003")
    manifest = {"key_id": key, "runs": []}
    # A valid signature does not bypass strict schema validation in either route.
    expect(put_live(api, live_envelope(key, manifest)), 400, "malformed_live")
    from paddock_api.app import ApiError, _parse_envelope

    with pytest.raises(ApiError) as error:
        _parse_envelope(
            json.dumps(
                {
                    "manifest": live_document(),
                    "signature": live_envelope(key)["signature"],
                }
            ).encode()
        )
    assert error.value.code == "malformed_manifest"


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema", "paddock-live/v2"),
        ("schema", None),
        ("updated", "04:45Z"),
        ("updatedIso", "2026-02-30T04:44:58Z"),
        ("updatedIso", "2026-11-03T04:44:58+00:00"),
        ("updatedIso", 123),
        ("racing", -1),
        ("racing", True),
        ("racing", 1.5),
        ("racing", "1"),
        ("ticks", {}),
        ("ticks", [live_document()["ticks"][0]] * 13),
        ("extra", "refused"),
    ],
)
def test_live_rejects_invalid_top_level_fields(api, field, value):
    key = register(api, token="tok-maint-0003")
    doc = live_document()
    doc[field] = value
    expect(put_live(api, live_envelope(key, doc)), 400, "malformed_live")
    assert not api.storage.blobs.objects


@pytest.mark.parametrize(
    "field,value",
    [
        ("who", ""),
        ("who", "x" * 257),
        ("what", "line\nbreak"),
        ("when", None),
        ("kind", "unknown"),
        ("kind", []),
        ("flag", "red"),
        ("flag", "#12345g"),
        ("extra", "refused"),
    ],
)
def test_live_rejects_invalid_tick_fields(api, field, value):
    key = register(api, token="tok-maint-0003")
    doc = live_document()
    doc["ticks"][0][field] = value
    expect(put_live(api, live_envelope(key, doc)), 400, "malformed_live")


@pytest.mark.parametrize("field", sorted(live_document()))
def test_live_requires_every_document_field(api, field):
    key = register(api, token="tok-maint-0003")
    doc = live_document()
    del doc[field]
    expect(put_live(api, live_envelope(key, doc)), 400, "malformed_live")


@pytest.mark.parametrize("field", sorted(live_document()["ticks"][0]))
def test_live_requires_every_tick_field(api, field):
    key = register(api, token="tok-maint-0003")
    doc = live_document()
    del doc["ticks"][0][field]
    expect(put_live(api, live_envelope(key, doc)), 400, "malformed_live")


@pytest.mark.parametrize("kind", ["racing", "passed", "dnf", "rerun"])
def test_live_accepts_all_kinds_and_twelve_ticks(api, kind):
    key = register(api, token="tok-maint-0003")
    doc = live_document()
    doc["ticks"][0]["kind"] = kind
    doc["ticks"] *= 12
    expect(put_live(api, live_envelope(key, doc)), 200)


@pytest.mark.parametrize(
    "body",
    [
        b"{}",
        b"[]",
        b'{"key_id":"a","key_id":"b"}',
        b"NaN",
    ],
)
def test_live_rejects_malformed_json_and_unsigned_documents(api, body):
    expect(put_live(api, body), 400, "malformed_live")
    expect(put_live(api, live_document()), 400, "malformed_live")


def test_live_rejects_extra_envelope_fields_or_missing_signature(api):
    key = register(api, token="tok-maint-0003")
    envelope = live_envelope(key)
    expect(put_live(api, {**envelope, "extra": "refused"}), 400, "malformed_live")
    del envelope["signature"]
    expect(put_live(api, envelope), 400, "malformed_live")


def test_live_s3_uses_only_live_object_and_closes_reader():
    class Missing(Exception):
        response = {"Error": {"Code": "NoSuchKey"}}

    class LiveS3(FakeS3):
        def get_object(self, **kwargs):
            assert kwargs == {"Bucket": "bucket", "Key": "live.json"}
            if "live.json" not in self.objects:
                raise Missing()
            self.stream = io.BytesIO(self.objects["live.json"]["Body"])
            return {"Body": self.stream}

    client = LiveS3()
    blobs = S3BundleBlobs(client, "bucket")
    assert blobs.get_live() is None
    blobs.put_live(b'{"example":1}')
    blobs.put_live(b'{"example":2}')
    assert list(client.objects) == ["live.json"]
    assert blobs.get_live() == b'{"example":2}'
    assert client.stream.closed
    Missing.response = {"Error": {"Code": "SlowDown"}}
    client.objects.clear()
    with pytest.raises(Missing):
        blobs.get_live()


def test_live_s3_checks_absence_with_scoped_list_and_preserves_denials(api):
    from dataclasses import replace

    class Denied(Exception):
        response = {"Error": {"Code": "AccessDenied"}}

    class LiveS3(FakeS3):
        list_allowed = True

        def get_object(self, **kwargs):
            assert kwargs == {"Bucket": "bucket", "Key": "live.json"}
            raise Denied()

        def list_objects_v2(self, **kwargs):
            assert kwargs == {
                "Bucket": "bucket",
                "Prefix": "live.json",
                "MaxKeys": 1,
            }
            if not self.list_allowed:
                raise Denied()
            keys = sorted(key for key in self.objects if key.startswith("live.json"))
            return {"Contents": [{"Key": key} for key in keys[:1]]}

    client = LiveS3()
    api.storage = replace(api.storage, blobs=S3BundleBlobs(client, "bucket"))
    # Missing GetObject under a prefix-only ListBucket grant can be AccessDenied.
    # A longer prefixed key is not the document itself.
    client.objects["live.json.backup"] = {}
    expect(api.handle(Request("GET", "/live", {})), 404, "live_unavailable")
    client.list_allowed = False
    with pytest.raises(Denied):
        api.storage.blobs.get_live()
    client.list_allowed = True
    client.objects["live.json"] = {}
    with pytest.raises(Denied):
        api.storage.blobs.get_live()


def test_live_template_routes_and_narrow_storage_permissions():
    template = _template()
    resources = template["Resources"]
    function = resources["SubmissionFunction"]["Properties"]
    assert function["ReservedConcurrentExecutions"] == {"!Ref": "ReservedConcurrency"}
    assert template["Parameters"]["ReservedConcurrency"]["Default"] == 5
    assert resources["SubmissionApi"]["Properties"]["DefaultRouteSettings"] == {
        "ThrottlingRateLimit": {"!Ref": "ThrottleRate"},
        "ThrottlingBurstLimit": {"!Ref": "ThrottleBurst"},
    }
    assert template["Parameters"]["ThrottleRate"]["Default"] == 5
    assert template["Parameters"]["ThrottleBurst"]["Default"] == 10
    encryption = resources["BundleBucket"]["Properties"]["BucketEncryption"]
    assert encryption["ServerSideEncryptionConfiguration"][0][
        "ServerSideEncryptionByDefault"
    ] == {"SSEAlgorithm": "AES256"}
    events = function["Events"]
    assert {
        (event["Properties"]["Method"], event["Properties"]["Path"])
        for event in events.values()
    } >= {
        ("GET", "/live"),
        ("PUT", "/live"),
        ("OPTIONS", "/live"),
    }
    policies = resources["SubmissionRole"]["Properties"]["Policies"]
    reads = [
        statement
        for policy in policies
        for statement in policy["PolicyDocument"]["Statement"]
        if "s3:GetObject" in statement["Action"]
    ]
    assert len(reads) == 1
    assert reads[0]["Resource"] == {"!Sub": "${BundleBucket.Arn}/live.json"}
    lists = [
        statement
        for policy in policies
        for statement in policy["PolicyDocument"]["Statement"]
        if "s3:ListBucket" in statement["Action"]
    ]
    assert lists == [
        {
            "Effect": "Allow",
            "Action": ["s3:ListBucket"],
            "Resource": {"!GetAtt": "BundleBucket.Arn"},
            "Condition": {"StringEquals": {"s3:prefix": "live.json"}},
        }
    ]


# PDW-10: cheap whole-site assertions run in the existing fast test file.
@pytest.fixture(scope="module")
def acceptance_sites(tmp_path_factory, committed_pages):
    return (
        build_site.build(_site_tree(tmp_path_factory.mktemp("site-acceptance"))),
        committed_pages[0],
    )


def _page_resources(name, elements):
    """First-party resources loaded by this document, once per cold visit."""
    resources = {name}
    for tag, attrs in elements:
        value = attrs.get("src")
        if tag == "link" and attrs.get("rel") in {"stylesheet", "icon"}:
            value = attrs.get("href")
        if value and not urlsplit(value).scheme:
            resources.add(_resolve(name, value))
    return resources


_COLD_LOAD_RAW_BUDGET = 768 * 1024
_COLD_LOAD_GZIP_BUDGET = 128 * 1024


def _page_cold_load_sizes(files, parse_elements):
    # Charge shared resources on every page, but measure them once per build.
    resource_sizes = {}
    for name, page in _html_pages(files).items():
        raw_size = gzip_size = 0
        for resource in _page_resources(name, parse_elements(page)):
            if resource not in resource_sizes:
                blob = files[resource]
                if isinstance(blob, str):
                    blob = blob.encode("utf-8")
                resource_sizes[resource] = len(blob), len(gzip.compress(blob, mtime=0))
            raw, compressed = resource_sizes[resource]
            raw_size += raw
            gzip_size += compressed
        yield name, raw_size, gzip_size


def test_every_page_has_a_bounded_cold_load(acceptance_sites, parse_elements):
    # Raw UTF-8 plus CSS/scripts/images: 768 KiB. Individually gzip-compressed
    # resources: 128 KiB. Fonts and the analytics service are third-party and
    # outside this reproducible first-party budget; the share card is not loaded.
    for files in acceptance_sites:
        for name, raw_size, gzip_size in _page_cold_load_sizes(files, parse_elements):
            assert raw_size <= _COLD_LOAD_RAW_BUDGET, name
            assert gzip_size <= _COLD_LOAD_GZIP_BUDGET, name


def test_all_page_links_resources_and_fragments_resolve(acceptance_sites, parse_elements):
    footer_lines = _readme_footer_lines()
    for files in acceptance_sites:
        pages = _html_pages(files)
        elements = {name: parse_elements(page) for name, page in pages.items()}
        ids = {
            name: {attrs["id"] for _, attrs in items if "id" in attrs}
            for name, items in elements.items()
        }
        for name, items in elements.items():
            for _, attrs in items:
                for attr in ("href", "src"):
                    value = attrs.get(attr)
                    if not value or urlsplit(value).scheme:
                        continue
                    link = urlsplit(value)
                    assert not link.netloc, (name, value)
                    target = _resolve(name, value)
                    assert target in files, (name, value)
                    if link.fragment:
                        assert link.fragment in ids[target], (name, value)
            footer = _between(pages[name], '<footer class="footer">', "</footer>")
            for line in footer_lines:
                assert footer.count(line) == 1, name
            assert "contact/index.html" in _local_links(name, footer), name


class ReadingHTML(HTMLParser):
    """Read text and controls as a client with scripting disabled would."""

    def __init__(self, page):
        super().__init__()
        self.stack = []
        self.main_text = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag not in {
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
            "use",
            "path",
        }:
            self.stack.append((tag, attrs))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, text):
        if any(
            tag in {"script", "style"} or "hidden" in attrs for tag, attrs in self.stack
        ):
            return
        if any(tag == "main" for tag, _ in self.stack):
            self.main_text.append(text)


def test_every_page_is_readable_without_javascript(acceptance_sites):
    for files in acceptance_sites:
        for name, page in _html_pages(files).items():
            reader = ReadingHTML(page)
            assert len(" ".join(reader.main_text).split()) >= 15, name
            assert re.search(r"<h1\b", page), name
            assert 'href="#main-content">Skip to content</a>' in page, name
            assert 'id="main-content" tabindex="-1"' in page, name
        learn_page = ReadingHTML(files["learn/index.html"])
        words = " ".join(" ".join(learn_page.main_text).split())
        for title, _, _, _ in learn.SECTORS:
            assert title in words
        for _, _, _, explanation in learn.FLAGS:
            assert explanation in words
        # These pages progressively collapse/filter server-rendered content.
        for name, markers in (
            ("index.html", ('data-panel="cast"', 'data-panel="challenge"')),
            ("learn/index.html", ("sector-panel", "flag-panel")),
            ("races/index.html", ("rc-card",)),
            ("standings/index.html", ("st-row",)),
        ):
            for marker in markers:
                tags = re.findall(rf"<[^>]*{marker}[^>]*>", files[name])
                assert tags, (name, marker)
                assert all(" hidden" not in tag for tag in tags), (name, marker)
        for name in _data_page_names(files):
            if name.startswith("drivers/"):
                for tag in re.findall(r"<[^>]*data-slips=[^>]*>", files[name]):
                    assert " hidden" not in tag, name


def test_shared_accessibility_and_motion_rules():
    css = layout.stylesheet(build_site.STYLE)
    assert ":focus-visible { outline: 3px solid var(--blue-ink)" in css
    assert "button, summary, select { min-height: 44px; min-width: 44px; }" in css
    assert "animation: none !important; transition: none !important;" in css
    # Reduced motion skips playback: Play shows the finish at once, in view.
    assert (
        "if (motion.matches) { step = last; selected = last; show(); land(true); return; }"
        in site_races.SCRIPT
    )
    assert "motion.addEventListener('change', motionChanged)" in site_races.SCRIPT
    assert "return reduce || document.hidden || hovering || focused" in site_home.SCRIPT
    assert "if (paused()) return;" in site_home.SCRIPT
    assert "if (reduce) { finishLights(); return; }" in site_home.SCRIPT
    assert (
        ".dv-pick { display: grid; grid-template-columns: minmax(0, 1fr);"
        in site_drivers.CSS
    )
    assert (
        ".dv-card:last-child:nth-child(3n + 1) { grid-column: 1 / -1; }"
        in site_drivers.CSS
    )
    # An image role flattens descendant buttons in the accessibility tree.
    assert 'role="group" aria-labelledby="track-label"' in learn.stepper_html(
        learn.view(_drivers())["stepper"]
    )


def _contrast(foreground, background):
    def luminance(color):
        rgb = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [
            c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb
        ]
        return sum(c * weight for c, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

    a, b = sorted((luminance(foreground), luminance(background)))
    return (b + 0.05) / (a + 0.05)


def test_reading_and_heatmap_tokens_meet_aa_contrast():
    tokens = layout.tokens_css()
    light, dark = tokens.split("@media (prefers-color-scheme: dark)", 1)
    for theme in (light, dark):
        values = dict(re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})", theme))
        for ground in ("paper", "soft"):
            for ink in ("ink", "ink-2", "muted", "blue-ink"):
                assert _contrast(values[ink], values[ground]) >= 4.5, (ground, ink)
        assert _contrast(values["paper"], values["blue-ink"]) >= 4.5
        for i in range(1, 8):
            ink = "viz-seq-ink-light" if i <= 4 else "viz-seq-ink-dark"
            assert _contrast(values[ink], values[f"viz-seq-{i}"]) >= 4.5, (i, ink)


def test_charts_have_screen_reader_names(acceptance_sites, parse_elements):
    for files in acceptance_sites:
        for name, page in _html_pages(files).items():
            items = parse_elements(page)
            ids = {attrs["id"] for _, attrs in items if "id" in attrs}
            for _, attrs in items:
                if attrs.get("role") == "img":
                    assert attrs.get("aria-label") or (
                        attrs.get("aria-labelledby")
                        and set(attrs["aria-labelledby"].split()) <= ids
                    ), (name, attrs)


@pytest.mark.parametrize(
    "fault", ("weight-raw", "weight-gzip", "link", "fragment", "no-script")
)
def test_acceptance_assertions_reject_regressions(acceptance_sites, fault, parse_elements):
    files = dict(acceptance_sites[0])
    if fault in ("weight-raw", "weight-gzip"):
        if fault == "weight-raw":
            files["paddock.css"] += " " * _COLD_LOAD_RAW_BUDGET
        else:
            # Deterministic mixed text exceeds the gzip budget without
            # exceeding the raw budget.
            files["paddock.css"] += hashlib.shake_256(b"cold-load").hexdigest(
                _COLD_LOAD_GZIP_BUDGET
            )
        # Keep the other budget satisfied on every page, so either missing
        # assertion makes its corresponding fault pass undetected.
        exceeds_target_budget = False
        for name, raw_size, gzip_size in _page_cold_load_sizes(files, parse_elements):
            if fault == "weight-raw":
                assert gzip_size <= _COLD_LOAD_GZIP_BUDGET, name
                exceeds_target_budget |= raw_size > _COLD_LOAD_RAW_BUDGET
            else:
                assert raw_size <= _COLD_LOAD_RAW_BUDGET, name
                exceeds_target_budget |= gzip_size > _COLD_LOAD_GZIP_BUDGET
        assert exceeds_target_budget, fault
        check = partial(
            test_every_page_has_a_bounded_cold_load, parse_elements=parse_elements
        )
    elif fault in ("link", "fragment"):
        target = "missing.html" if fault == "link" else "#missing-section"
        files["index.html"] += f'<a href="{target}">Broken</a>'
        check = partial(
            test_all_page_links_resources_and_fragments_resolve,
            parse_elements=parse_elements,
        )
    else:
        files["index.html"] = files["index.html"].replace(
            '<main class="wrap">', '<main class="wrap" hidden>'
        )
        check = test_every_page_is_readable_without_javascript
    with pytest.raises(AssertionError):
        check((files,))


@pytest.mark.parametrize(
    "scenario",
    (
        "native",
        "missing-match-media",
        "unpaired-panel",
        "missing-basis",
        "reworded-basis",
    ),
)
def test_browser_panel_startup_and_motion_changes(acceptance_sites, tmp_path, scenario):
    executable = os.environ.get("PADDOCK_BROWSER_EXECUTABLE")
    if not executable:
        pytest.skip("Local Chromium pass requires PADDOCK_BROWSER_EXECUTABLE")
    browser_api = pytest.importorskip("playwright.sync_api")
    files = dict(acceptance_sites[0])
    if scenario == "unpaired-panel":
        files["index.html"] = files["index.html"].replace(
            '<a class="home-more"',
            '<p data-panel="cast">Unpaired panel</p><a class="home-more"',
            1,
        )
    for name, content in _html_pages(files).items():
        if scenario == "missing-basis":
            files[name] = re.sub(r"<p[^>]*data-lap-basis>.*?</p>", "", content)
        elif scenario == "reworded-basis":
            files[name] = content.replace(" counted runs that", " eligible runs that")
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
    with browser_api.sync_playwright() as api:
        browser = api.chromium.launch(executable_path=executable)
        try:
            context = browser.new_context(reduced_motion="no-preference")
            context.route("https://**", lambda route: route.abort())
            if scenario == "missing-match-media":
                context.add_init_script("window.matchMedia = undefined;")
            page = context.new_page()
            page.set_default_timeout(5000)
            page.set_default_navigation_timeout(5000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))

            page.goto((tmp_path / "learn/index.html").as_uri())
            for marker in ("data-sector-panel", "data-flag-panel"):
                assert page.locator(f"[{marker}]:visible").count() == 1
                assert page.locator(f'[{marker}="0"]').is_visible()
            assert page.locator("[data-sector-panel]").count() == 4
            assert page.locator("[data-flag-panel]").count() == len(learn.FLAGS)
            page.locator('[data-flag="1"]').click()
            assert page.locator('[data-flag-panel="1"]').is_visible()
            assert page.locator("[data-flag-panel]:visible").count() == 1

            page.goto((tmp_path / "index.html").as_uri(), wait_until="domcontentloaded")
            assert not errors, errors
            assert page.locator('[data-panel="cast"]:visible').count() == 1
            start = page.locator("[data-start]")
            page.locator("[data-lights]").scroll_into_view_if_needed()
            page.wait_for_function(
                "document.querySelectorAll('.lamp.on').length > 0 || !document.querySelector('[data-go]').hidden",
                timeout=20000,
            )
            if page.locator("[data-go]").is_visible():
                start.click()
            assert start.is_hidden()
            if scenario == "native":
                # Changing the preference during the countdown completes it.
                page.emulate_media(reduced_motion="reduce")
                page.wait_for_function("!document.querySelector('[data-go]').hidden")
                assert page.locator("[data-go]").inner_text() == "Race!"
                assert (
                    page.locator("[data-art]").get_attribute("aria-label")
                    == "Start lights: all out"
                )
                assert start.is_hidden()
                page.emulate_media(reduced_motion="no-preference")
                start.click()
                assert start.is_hidden()
            assert not errors, errors

            race = next(
                name for name in _html_pages(files) if "data-funnel=" in files[name]
            )
            page.goto((tmp_path / race).as_uri())
            assert not errors, errors
            assert page.locator("[data-lap-controls]").is_visible()
            note = page.locator("[data-lap-basis]")
            original_note = (
                note.inner_text().split("Not shown:")[-1] if note.count() else None
            )
            page.locator('[role="radio"][data-mode="car"]').click()
            counts = page.locator("[data-funnel]").evaluate(
                "lap => JSON.parse(lap.dataset.funnel).find(view => view.mode === 'car')"
            )
            assert (
                page.locator(".rc-station-stat").first.inner_text()
                == counts["stats"][0]
            )
            if scenario != "missing-basis":
                assert page.locator("[data-lap-basis-count]").inner_text() == str(
                    counts["n"]
                )
            if scenario == "reworded-basis":
                assert " eligible runs" in page.locator("[data-lap-basis]").inner_text()
            if original_note is not None:
                assert note.inner_text().split("Not shown:")[-1] == original_note
                assert page.locator(".rc-station-card .rc-off-map").count() == 0
            play = page.locator("[data-lap-play]")
            play.click()
            assert play.inner_text() == "Racing…"
            if scenario == "native":
                page.emulate_media(reduced_motion="reduce")
                page.wait_for_function(
                    "document.querySelector('[data-lap-play]').textContent === 'Play the race'",
                    timeout=1000,
                )
                assert (
                    page.locator(".rc-station-card").last.get_attribute("aria-pressed")
                    == "true"
                )
            assert not errors, errors
            context.close()
        finally:
            browser.close()


def test_browser_playback_follows_the_running_step_on_a_phone(
    committed_pages, tmp_path
):
    executable = os.environ.get("PADDOCK_BROWSER_EXECUTABLE")
    if not executable:
        pytest.skip("Local Chromium pass requires PADDOCK_BROWSER_EXECUTABLE")
    browser_api = pytest.importorskip("playwright.sync_api")
    files, _ = committed_pages
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
    # A race whose lap has at least three checkpoints, so the page has to move.
    race = next(
        name
        for name, page in sorted(files.items())
        if name.startswith("races/")
        and isinstance(page, str)
        and page.count('class="rc-station ') >= 5
    )
    state = """() => {
      const stations = [...document.querySelectorAll('.rc-station')];
      const k = stations.findIndex(
        s => s.querySelector('.rc-station-card').getAttribute('aria-pressed') === 'true');
      const box = stations[k].getBoundingClientRect();
      const nav = document.querySelector('.nav').getBoundingClientRect().bottom;
      const panel = document.querySelector('[data-lap-panel]');
      return {
        k, y: scrollY, top: box.top - nav, bottom: box.bottom, room: innerHeight - nav,
        docked: panel.previousElementSibling === stations[k].querySelector('.rc-station-card'),
        home: panel.parentNode.classList.contains('rc-lap-copy'),
        label: document.querySelector('[data-lap-play]').textContent,
      };
    }"""
    with browser_api.sync_playwright() as api:
        browser = api.chromium.launch(executable_path=executable)
        try:
            context = browser.new_context(
                viewport={"width": 390, "height": 664},
                is_mobile=True,
                has_touch=True,
                reduced_motion="no-preference",
            )
            context.route("https://**", lambda route: route.abort())
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.clock.install()
            page.goto((tmp_path / race).as_uri())
            # Paused, the fake clock moves only when the test says so.
            page.clock.pause_at(page.evaluate("Date.now()") + 1000)
            ms = page.locator("[data-funnel]").evaluate(
                "lap => JSON.parse(lap.dataset.funnel)[0].ms"
            )
            play = page.locator("[data-lap-play]")
            play.scroll_into_view_if_needed()
            assert page.evaluate(state)["home"]
            play.click()
            page.wait_for_timeout(900)
            # The race starts on screen, its words under the running station.
            for k in range(3):
                now = page.evaluate(state)
                assert now["k"] == k and now["docked"], now
                assert now["top"] >= 0 and now["bottom"] <= 664, now
                assert now["label"] == "Racing…"
                page.clock.run_for(ms[k])
                page.wait_for_timeout(900)
            # A reader who scrolls takes the page back; the race runs on below.
            page.mouse.wheel(0, -300)
            page.wait_for_timeout(400)
            held = page.evaluate(state)
            page.clock.run_for(ms[3])
            page.wait_for_timeout(900)
            after = page.evaluate(state)
            assert after["k"] == held["k"] + 1 and after["docked"]
            assert abs(after["y"] - held["y"]) < 2
            # A tap on a station stops the race there.
            page.locator(".rc-station-card").nth(1).click()
            stopped = page.evaluate(state)
            assert stopped["k"] == 1 and stopped["docked"]
            assert stopped["label"] == "Play the race"
            page.clock.run_for(max(ms))
            assert page.evaluate(state)["k"] == 1
            # Another view puts the explanation back by the controls.
            car = page.locator('[role="radio"][data-mode="car"]')
            if car.count():
                car.click()
                assert page.evaluate(state)["home"]
            assert not errors, errors
            context.close()
        finally:
            browser.close()


def test_browser_widths_keyboard_and_no_script_reading(acceptance_sites, tmp_path):
    """Optional local browser pass; fast CI needs only the stdlib checks above.

    Install Playwright separately and set PADDOCK_BROWSER_EXECUTABLE to reuse a
    local Chromium. No browser download, server, or external request is needed.
    """
    executable = os.environ.get("PADDOCK_BROWSER_EXECUTABLE")
    if not executable:
        pytest.skip("Local Chromium pass requires PADDOCK_BROWSER_EXECUTABLE")
    browser_api = pytest.importorskip("playwright.sync_api")
    files = acceptance_sites[1]
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
    with browser_api.sync_playwright() as api:
        browser = api.chromium.launch(executable_path=executable)
        try:
            for scripting in (False, True):
                context = browser.new_context(
                    java_script_enabled=scripting, reduced_motion="reduce"
                )
                context.route("https://**", lambda route: route.abort())
                page = context.new_page()
                page.set_default_timeout(5000)
                page.set_default_navigation_timeout(5000)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                for width in (390, 768, 1440):
                    page.set_viewport_size({"width": width, "height": 950})
                    for name in _html_pages(files):
                        page.goto((tmp_path / name).as_uri())
                        assert page.evaluate(
                            "document.documentElement.scrollWidth <= innerWidth + 1"
                        ), (name, width, scripting)
                        assert page.locator("main").inner_text().strip(), name
                        unnamed = page.locator(
                            "button:visible, summary:visible"
                        ).evaluate_all(
                            """els => els.filter(e => !(e.textContent.trim() ||
                            e.getAttribute('aria-label') || e.getAttribute('aria-labelledby')))
                            .map(e => e.outerHTML)"""
                        )
                        assert not unnamed, (name, unnamed)
                        orphan = page.locator(".dv-cards, .rc-grid").evaluate_all(
                            """grids => grids.filter(grid => {
                              const cells = [...grid.children].filter(e => !e.hidden)
                                .map(e => e.getBoundingClientRect());
                              if (cells.length < 2) return false;
                              const last = cells[cells.length - 1];
                              const row = cells.filter(r => Math.abs(r.top-last.top) < 1);
                              return row.length === 1 && cells.some(r => r.width < last.width + 1 &&
                                r.top < last.top) && last.width < grid.clientWidth - 1;
                            }).map(e => e.className)"""
                        )
                        assert not orphan, (name, width, orphan)
                        if (
                            scripting
                            and name.startswith("races/")
                            and name != "races/index.html"
                        ):
                            play = page.locator("[data-lap-play]")
                            if play.count():
                                play.focus()
                                page.keyboard.press("Enter")
                                assert play.inner_text() == "Play the race", name
                assert not errors, errors
                if scripting:
                    page.set_viewport_size({"width": 390, "height": 950})
                    page.goto((tmp_path / "index.html").as_uri())
                    page.keyboard.press("Tab")
                    assert page.locator(".skip-link").evaluate(
                        "e => e === document.activeElement"
                    )
                    page.keyboard.press("Enter")
                    assert page.locator("#main-content").evaluate(
                        "e => e === document.activeElement"
                    )
                    menu = page.locator(".nav-burger")
                    menu.focus()
                    page.keyboard.press("Enter")
                    assert menu.get_attribute("aria-expanded") == "true"
                    page.keyboard.press("Escape")
                    assert menu.get_attribute("aria-expanded") == "false"
                    assert menu.evaluate("e => e === document.activeElement")
                    assert page.locator("[data-start]").is_hidden()
                    assert (
                        page.locator("[data-art]").get_attribute("aria-label")
                        == "Start lights: all out"
                    )
                    page.goto((tmp_path / "learn/index.html").as_uri())
                    sector = page.get_by_role("button", name=re.compile("^Sector 2:"))
                    sector.focus()
                    hit = sector.locator(".hit").bounding_box()
                    assert hit and min(hit["width"], hit["height"]) >= 44
                    page.keyboard.press("Enter")
                    assert page.locator('[data-sector-panel="1"]').is_visible()
                    page.locator('[data-flag="1"]').focus()
                    page.keyboard.press("Enter")
                    assert page.locator('[data-flag-panel="1"]').is_visible()
                context.close()
        finally:
            browser.close()


@pytest.mark.parametrize(
    "width,touch", [(1280, False), (320, True), (375, True), (430, True)]
)
def test_browser_engine_map_tips(committed_pages, tmp_path, width, touch):
    executable = os.environ.get("PADDOCK_BROWSER_EXECUTABLE")
    if not executable:
        pytest.skip("Local Chromium pass requires PADDOCK_BROWSER_EXECUTABLE")
    browser_api = pytest.importorskip("playwright.sync_api")

    def assert_tip_layout(note):
        assert note.evaluate("el => getComputedStyle(el).whiteSpace") == "normal"
        assert note.evaluate("el => getComputedStyle(el).fontWeight") == "400"
        assert note.evaluate("el => el.scrollWidth <= el.clientWidth")

    files, _ = committed_pages
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
    with browser_api.sync_playwright() as api:
        browser = api.chromium.launch(executable_path=executable)
        try:
            context = browser.new_context(
                viewport={"width": width, "height": 800},
                has_touch=touch,
                is_mobile=touch,
            )
            context.route("https://**", lambda route: route.abort())
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(
                (tmp_path / "drivers/anthropic-claude-opus-5-5/index.html").as_uri()
            )
            button = page.locator(".map-info-button").first
            note = button.locator("xpath=following-sibling::*[1]")
            button.scroll_into_view_if_needed()
            if not touch:
                button.hover()
                assert note.is_visible()
                # Move through real coordinates, including the edge between the button and tip.
                rect = note.bounding_box()
                assert rect
                page.mouse.move(
                    rect["x"] + rect["width"] / 2,
                    rect["y"] + rect["height"] / 2,
                    steps=30,
                )
                assert note.is_visible()
                button.hover()
                assert note.is_visible()
                page.mouse.move(0, 0)
                assert not note.is_visible()
            # Click pins the note, and the second click dismisses it, even when hover opened it.
            button.click()
            assert note.is_visible()
            page.wait_for_function(
                "document.querySelector('.map-info-button').getAttribute('aria-expanded') === 'true'"
            )
            rect = note.bounding_box()
            assert rect and rect["x"] >= 0 and rect["x"] + rect["width"] <= width
            assert_tip_layout(note)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if not touch:
                other = page.locator(".map-info-button").nth(1)
                other.hover()
                assert note.is_visible()
                assert not other.locator("xpath=following-sibling::*[1]").is_visible()
                page.mouse.move(0, 0)
                assert note.is_visible()
            button.click()
            assert not note.is_visible()
            page.mouse.move(0, 0)
            button.focus()
            page.keyboard.press("Enter")
            assert note.is_visible()
            page.keyboard.press("Escape")
            assert not note.is_visible()
            assert button.evaluate("el => el === document.activeElement")
            # The garage refreshes the explanation when a car/driver changes and hides it for named levels.
            page.goto((tmp_path / "garage/index.html").as_uri())
            page.locator('[data-driver="anthropic/claude-opus-5-5"]').click()
            page.locator('[data-car="codex"]').click()
            page.locator('[data-map="default"]').click()
            info = page.locator(".gr-result .map-info")
            assert info.is_visible()
            assert info.locator(".map-tip").text_content() == site_views.map_tip(
                "codex", "anthropic/claude-opus-5-5"
            )
            assert info.locator("button").get_attribute("aria-label") == (
                "About this engine map for Codex on Claude Opus 5.5"
            )
            info.locator("button").click()
            assert info.locator(".map-tip").is_visible()
            assert_tip_layout(info.locator(".map-tip"))
            page.locator('[data-car="opencode"]').click()
            assert info.locator(".map-tip").text_content() == site_views.map_tip(
                "opencode", "anthropic/claude-opus-5-5"
            )
            assert info.locator("button").get_attribute("aria-label") == (
                "About this engine map for OpenCode on Claude Opus 5.5"
            )
            assert not info.locator(".map-tip").is_visible()
            page.locator('[data-driver="openai/gpt-6.1-sol"]').click()
            assert info.locator("button").get_attribute("aria-label") == (
                "About this engine map for OpenCode on GPT-6.1 Sol"
            )
            page.locator('[data-map="high"]').click()
            assert not info.is_visible()
            assert not errors
        finally:
            browser.close()


def test_home_lights_autoplay_once_and_respect_reduced_motion():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is unavailable")
    script = (
        site_home._script()
        .split("  // Lights out:", 1)[1]
        .split("  // The live ticker:", 1)[0]
    )
    script = "// Lights out:" + script
    harness = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const script = process.argv[1];
for (const mode of ['observer', 'fallback', 'reduced']) {
  let interval = null, ms = null, observer = null, observed = null, disconnected = 0;
  const history = [];
  const art = {setAttribute(key, value) {this[key] = value; history.push(value);}};
  const lamps = Array.from({length: 5}, () => ({classList: {
    toggle(key, on) {this.on = on;}
  }}));
  const start = {hidden: true, textContent: 'Run it again',
    addEventListener(kind, fn) {this.click = fn;}};
  const go = {hidden: true};
  const lights = {querySelector(selector) {
    return {'[data-art]': art, '[data-start]': start, '[data-go]': go}[selector];
  }, querySelectorAll() {return lamps;}};
  const window = {};
  if (mode === 'observer') window.IntersectionObserver = function(fn) {
    observer = fn;
    this.observe = node => {observed = node;};
    this.disconnect = () => {disconnected++;};
  };
  vm.runInNewContext(script, {window, IntersectionObserver: window.IntersectionObserver,
    root: {querySelector() {return lights;}}, reduce: mode === 'reduced',
    start: null, go: null,
    each: (items, fn) => items.forEach(fn),
    setInterval(fn, delay) {interval = fn; ms = delay; return 1;},
    clearInterval() {interval = null;}});
  if (mode === 'reduced') {
    assert.equal(interval, null);
    assert.equal(go.hidden, false);
    assert.equal(start.hidden, true);
    assert.equal(art['aria-label'], 'Start lights: all out');
    continue;
  }
  assert.equal(start.hidden, true);
  assert.equal(go.hidden, true);
  if (mode === 'observer') {
    assert.equal(interval, null);
    assert.equal(observed, lights);
    observer([{isIntersecting: false}]);
    assert.equal(interval, null);
    observer([{isIntersecting: true}]);
    assert.equal(disconnected, 1);
  }
  assert.equal(ms, 650);
  for (let lit = 1; lit <= 5; lit++) {
    interval();
    assert.equal(lamps.filter(lamp => lamp.classList.on).length, lit);
    assert.equal(art['aria-label'], 'Start lights: ' + lit + ' of 5 lit');
  }
  interval();
  assert.equal(interval, null);
  assert.equal(go.hidden, false);
  assert.equal(start.hidden, false);
  assert.equal(start.textContent, 'Run it again');
  assert.equal(art['aria-label'], 'Start lights: all out');
  if (observer) {
    observer([{isIntersecting: true}]);
    assert.equal(interval, null);
  }
  start.click();
  assert.equal(go.hidden, true);
  assert.equal(typeof interval, 'function');
}
"""
    subprocess.run(
        [node, "-e", harness, script],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    hero = site_home.hero()
    assert re.search(r'data-go aria-live="polite" hidden>.*?Race!</p>', hero)
    assert "data-line" not in hero and "data-go-line" not in hero
    assert "Five red lights" not in hero and "Hold it" not in site_home._script()
    assert "text-transform" not in _css_rules(site_home.CSS)[".home-go"]


def test_built_pages_keep_internal_pointers_out_of_reader_text(acceptance_sites):
    for files in acceptance_sites:
        for name, page in _html_pages(files).items():
            text = " ".join(Text(page).text)
            assert not re.search(
                r"design/|track-facts|leaderboard\.py|PD[KW]-\d+", text
            ), name


def test_checkpoint_descriptions_are_one_sentence():
    import tomllib

    metadata = tomllib.loads((REPO / "results/meta/checkpoints.toml").read_text())
    descriptions = []

    def collect(table):
        for key, value in table.items():
            if key == "about":
                descriptions.append(value)
            elif isinstance(value, dict):
                collect(value)

    collect(metadata)
    assert descriptions
    for about in descriptions:
        assert about.startswith("Passes when "), about
        assert about.endswith(".") and len(re.findall(r"[.!?]", about)) == 1, about


@pytest.mark.parametrize("reduced", [False, True])
def test_browser_home_lights_start_on_view_and_finish_on_race(
    committed_pages, tmp_path, reduced
):
    executable = os.environ.get("PADDOCK_BROWSER_EXECUTABLE")
    if not executable:
        pytest.skip("Local Chromium pass requires PADDOCK_BROWSER_EXECUTABLE")
    browser_api = pytest.importorskip("playwright.sync_api")
    for name, content in committed_pages[0].items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
    with browser_api.sync_playwright() as api:
        browser = api.chromium.launch(executable_path=executable)
        try:
            context = browser.new_context(
                viewport={"width": 390, "height": 844},
                reduced_motion="reduce" if reduced else "no-preference",
            )
            context.route("https://**", lambda route: route.abort())
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script("""
                window.lampLabels = [];
                new MutationObserver(records => records.forEach(record => {
                    if (record.target.matches && record.target.matches('[data-art]'))
                        window.lampLabels.push(record.target.getAttribute('aria-label'));
                })).observe(document, {subtree: true, attributes: true, attributeFilter: ['aria-label']});
            """)
            page.goto((tmp_path / "index.html").as_uri(), wait_until="domcontentloaded")
            if not reduced:
                page.locator("[data-lights]").scroll_into_view_if_needed()
                page.wait_for_function(
                    "document.querySelectorAll('.lamp.on').length > 0"
                )
                assert page.locator("[data-start]").is_hidden()
                # Ticker visibility changes must not cancel the lamps' interval.
                page.locator("[data-ticker]").scroll_into_view_if_needed()
                page.locator("[data-lights]").scroll_into_view_if_needed()
            page.wait_for_function(
                "document.querySelector('[data-art]').getAttribute('aria-label') === 'Start lights: all out'",
                timeout=20000,
            )
            assert page.locator("[data-go]").inner_text() == "Race!"
            assert page.locator("[data-go]").is_visible()
            assert page.locator("[data-go]").get_attribute("aria-live") == "polite"
            assert page.locator("[data-line]").count() == 0
            assert page.locator("[data-start]").is_hidden() == reduced
            if not reduced:
                assert page.locator("[data-start]").inner_text() == "Run it again"
                page.locator("footer").scroll_into_view_if_needed()
                page.locator("[data-lights]").scroll_into_view_if_needed()
                assert page.locator(".lamp.on").count() == 0
                labels = page.evaluate("window.lampLabels")
                for lit in range(1, 6):
                    assert f"Start lights: {lit} of 5 lit" in labels
                page.locator("[data-start]").click()
                assert page.locator("[data-go]").is_hidden()
            assert not errors, errors
            context.close()
        finally:
            browser.close()


def test_garage_comparison_requires_two_placed_cars_and_setup_note_requires_two_setups(
    data_page_site,
):
    site = data_page_site
    original = site.placed[0]
    driver = original["driver"]
    site.standings["entries"] = [original]
    view = site_garage.model(site)
    assert next(d for d in view["drivers"] if d["id"] == driver)["tip"] == ""
    main = site_garage._result(view, view["start"], "../")
    assert 'data-slot="setups" hidden' in main
    assert 'class="gr-tip" hidden' in main

    second_setup = deepcopy(original)
    second_setup["id"] += "-other-setup"
    site.standings["entries"].append(second_setup)
    view = site_garage.model(site)
    main = site_garage._result(view, view["start"], "../")
    assert 'data-slot="setups">Raced in 2 setups of this car; this is the best.' in main
    assert next(d for d in view["drivers"] if d["id"] == driver)["tip"] == ""

    second_car = deepcopy(original)
    second_car.update(id=original["id"] + "-other-car", car="synthetic-car")
    site.standings["entries"].append(second_car)
    view = site_garage.model(site)
    tip = next(d for d in view["drivers"] if d["id"] == driver)["tip"]
    assert f"does best in {site_views.car_name(original['car'])}" in tip
