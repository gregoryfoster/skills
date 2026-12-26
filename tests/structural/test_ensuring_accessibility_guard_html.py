"""`a11y_html.py`: the static and render tiers' checker (#790 release 2).

Decisions 2 and 3 settled one stdlib checker with two entry points:

- **template mode** (`check_template`) reads raw Jinja, Blade or HTML source.
  `guard` copies it with `test_a11y_static.py`, and `audit` runs the skill's
  own copy with `python3` over any repo's templates, PHP ones included;
- **document mode** (`check_document`) reads a rendered page or an HTMX
  fragment. `test_a11y_render.py` runs it over the repo's own URLs.

It ports power-map's lxml checker (`tests/api/admin/a11y.py`, read-only) onto
`html.parser`, so neither the consumer nor this repo needs lxml, and adds the
baseline's lint rules: `title=` is not a name, an icon-only control needs one,
and an `<img>` needs `alt`. Template syntax it can't see through is skipped
and counted, never guessed: a false negative, not a false positive.

The copied tests are exercised here end to end, in a throwaway project run
under this repo's pytest, with the fixtures a drafted conftest would give.
"""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.utils.nested_pytest import nested_pytest_env

REPO_ROOT = Path(__file__).resolve().parents[2]
GUARD = REPO_ROOT / "skills" / "ensuring-accessibility" / "assets" / "guard"
CHECKER = GUARD / "a11y_html.py"


def _load():
    spec = importlib.util.spec_from_file_location("a11y_html_under_test", CHECKER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def h():
    return _load()


def _rules(findings) -> list:
    return sorted(f.rule for f in findings)


class TestTemplateNames:
    def test_an_unlabelled_input_is_a_finding_with_its_line(self, h):
        found, _ = h.check_template('<form>\n  <input name="q">\n</form>\n')
        assert [(f.rule, f.line) for f in found] == [("control-name", 2)]

    @pytest.mark.parametrize(
        "src",
        [
            '<input name="q" aria-label="Search">',
            '<span id="l">Search</span><input aria-labelledby="l">',
            '<label for="q">Search</label><input id="q">',
            "<label>Search <input></label>",
            '<input type="hidden" name="csrf">',
            '<input type="submit">',
            '<input type="button" value="Go">',
            '<input type="image" src="go.png" alt="Go">',
            '<label for="s">Kind</label><select id="s"><option>a</option></select>',
            "<label>Notes<textarea></textarea></label>",
        ],
    )
    def test_each_name_source_names_a_control(self, h, src):
        found, _ = h.check_template(src)
        assert found == [], src

    def test_a_placeholder_is_not_a_label_and_says_so(self, h):
        found, _ = h.check_template('<input placeholder="Search">')
        assert _rules(found) == ["control-name"]
        assert "placeholder" in found[0].message

    def test_an_empty_aria_label_is_no_name(self, h):
        found, _ = h.check_template('<select aria-label="  "></select>')
        assert _rules(found) == ["control-name"]

    def test_a_wrapping_label_names_only_its_first_control(self, h):
        found, _ = h.check_template("<label>Range <input> to <input></label>")
        assert [(f.rule, f.line) for f in found] == [("control-name", 1)]
        assert len(found) == 1

    def test_a_wrapping_label_with_for_names_its_target_not_its_child(self, h):
        src = '<label for="b">B <input id="a"></label><input id="b">'
        found, _ = h.check_template(src)
        assert _rules(found) == ["control-name"]

    def test_an_input_image_without_alt_is_a_finding(self, h):
        found, _ = h.check_template('<input type="image" src="go.png">')
        assert _rules(found) == ["control-name"]


class TestTemplateIconOnly:
    @pytest.mark.parametrize(
        "src",
        [
            '<button><i class="fa fa-x" aria-hidden="true"></i></button>',
            '<a href="/x"><svg aria-hidden="true"></svg></a>',
            "<button></button>",
            '<a href="/x"><img src="x.png" alt=""></a>',
        ],
    )
    def test_a_control_with_no_name_is_a_finding(self, h, src):
        found, _ = h.check_template(src)
        assert _rules(found) == ["icon-only-name"], src

    @pytest.mark.parametrize(
        "src",
        [
            '<button aria-label="Close"><i aria-hidden="true"></i></button>',
            "<button>Save</button>",
            '<a href="/x"><img src="x.png" alt="Home"></a>',
            "<button>{{ _('Save') }}</button>",
            "<button>{{ $label }}</button>",
            "<a href='/x'>@lang('nav.home')</a>",
            "<button>{% trans %}Save{% endtrans %}</button>",
            '<a name="anchor"></a>',
        ],
    )
    def test_text_alt_or_template_output_names_it(self, h, src):
        found, _ = h.check_template(src)
        assert found == [], src


class TestTemplateTitleAndImg:
    def test_a_title_attribute_is_a_finding(self, h):
        found, _ = h.check_template('<span title="Archived">A</span>')
        assert _rules(found) == ["title-attr"]

    @pytest.mark.parametrize(
        "src",
        [
            '<iframe src="/m" title="Map"></iframe>',
            '<span data-title="x">A</span>',
            "<title>Page</title>",
            '<a href="/x?title=y">Next</a>',
        ],
    )
    def test_what_is_not_a_title_attribute_passes(self, h, src):
        found, _ = h.check_template(src)
        assert found == [], src

    def test_an_img_without_alt_is_a_finding_and_empty_alt_is_fine(self, h):
        found, _ = h.check_template('<img src="a.png"><img src="b.png" alt="">')
        assert [(f.rule, f.line) for f in found] == [("img-alt", 1)]


class TestThScope:
    """#887 point 3. `baseline.md` named the lint as the guard for `<th scope>`
    and nothing read it: two adopters had 77 headers without one. The rule is
    strict, by the operator's choice on 2026-12-25: a table with one header row
    is not exempt, although WCAG (H63) lets it go without. 63 of the 77 were in
    such tables, so an exemption would have missed them."""

    def test_a_header_with_no_scope_is_a_finding_with_its_line(self, h):
        src = "<table>\n<tr><th>Name</th>\n<th scope='col'>Age</th></tr></table>"
        found, skipped = h.check_template(src)
        assert [(f.rule, f.line) for f in found] == [("th-scope", 2)]
        assert skipped == []

    @pytest.mark.parametrize("scope", ["col", "row", "colgroup", "rowgroup", "COL"])
    def test_each_scope_value_passes(self, h, scope):
        assert h.check_template(f'<th scope="{scope}">Name</th>') == ([], [])

    @pytest.mark.parametrize("attr", ['scope=""', "scope", 'scope="column"'])
    def test_a_value_html_does_not_define_is_a_finding(self, h, attr):
        found, _ = h.check_template(f"<th {attr}>Name</th>")
        assert _rules(found) == ["th-scope"]

    @pytest.mark.parametrize(
        "src",
        [
            '<th scope="{{ s }}">Name</th>',
            '<th scope="{% if r %}row{% else %}col{% endif %}">Name</th>',
            '<th :scope="kind">Name</th>',
            '<th scope="col" {% if wide %}class="w"{% endif %}>Name</th>',
        ],
    )
    def test_a_templated_value_and_a_readable_scope_both_pass(self, h, src):
        assert h.check_template(src) == ([], [])

    def test_a_tag_built_by_template_syntax_is_skipped_and_counted(self, h):
        found, skipped = h.check_template("<th {{ attrs }}>Name</th>")
        assert found == [] and [s.line for s in skipped] == [1]

    def test_a_partial_with_no_table_is_read_too(self, h):
        found, _ = h.check_template("<tr><th>Name</th></tr>")
        assert _rules(found) == ["th-scope"]

    def test_a_data_cell_needs_none(self, h):
        assert h.check_template("<tr><td>1</td></tr>") == ([], [])

    def test_a_rendered_page_is_not_held_to_it(self, h):
        # A Markdown library writes a bare `<th>`, and the render tier has no
        # allow list: a rule stricter than WCAG would leave no way to green.
        assert h.check_document("<table><tr><th>Name</th></tr></table>") == []


class TestTemplateSyntax:
    def test_a_tag_built_by_template_syntax_is_skipped_and_counted(self, h):
        found, skipped = h.check_template(
            "<input {{ attrs }}>\n<input {% if x %}disabled{% endif %}>"
        )
        assert found == []
        assert [s.line for s in skipped] == [1, 2]

    def test_a_blade_directive_in_a_tag_is_skipped(self, h):
        found, skipped = h.check_template("<input @if($x) disabled @endif>")
        assert found == [] and len(skipped) == 1

    def test_template_syntax_inside_a_quoted_value_is_still_checked(self, h):
        found, skipped = h.check_template('<input value="{{ v }}">')
        assert _rules(found) == ["control-name"] and skipped == []

    def test_a_templated_id_cannot_be_matched_so_is_skipped(self, h):
        found, skipped = h.check_template('<input id="{{ field.id }}">')
        assert found == [] and len(skipped) == 1

    def test_comments_are_not_markup(self, h):
        src = "{# <input> #}\n{{-- <img src=x> --}}\n<!-- <button></button> -->\n<p>ok</p>"
        found, _ = h.check_template(src)
        assert found == []

    def test_lines_survive_a_multiline_comment(self, h):
        src = "{#\n<input>\n#}\n<input>"
        found, _ = h.check_template(src)
        assert [f.line for f in found] == [4]

    def test_script_and_style_bodies_are_not_markup(self, h):
        src = "<script>const s = '<input>';</script><style>a[title]{}</style>"
        found, _ = h.check_template(src)
        assert found == []


class TestDocument:
    def test_a_full_page_resolves_every_reference(self, h):
        page = (
            "<!doctype html><html lang=en><body>"
            '<label for="missing">X</label><input id="q" aria-label="Q" '
            'aria-describedby="hint gone"><p id="hint">h</p></body></html>'
        )
        found = h.check_document(page)
        assert _rules(found) == ["dangling-ref", "dangling-ref"]
        assert {f.message.split("'")[1] for f in found} == {"missing", "gone"}

    def test_a_fragment_is_exempt_from_reference_checks(self, h):
        frag = '<tr><td><input aria-describedby="on-parent" aria-label="Q"></td></tr>'
        assert h.is_full_document(frag) is False
        assert h.check_document(frag) == []

    def test_a_label_on_the_page_names_a_control_anywhere(self, h):
        page = '<html><body><input id="q"><div><label for="q">Search</label></div></body></html>'
        assert h.check_document(page) == []

    def test_an_empty_label_names_nothing(self, h):
        page = '<html><body><label for="q"> </label><input id="q"></body></html>'
        assert _rules(h.check_document(page)) == ["control-name"]

    def test_control_count(self, h):
        page = "<input aria-label=a><select aria-label=b></select><textarea></textarea><button>x</button>"
        assert h.count_controls(page) == 4

    def test_document_mode_does_not_lint_title(self, h):
        # A vendored widget may write `title`; the lint tier owns that rule.
        page = '<html><body><span title="t">x</span></body></html>'
        assert h.check_document(page) == []


class TestCli:
    def _cli(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, str(CHECKER), *args],
            capture_output=True,
            text=True,
            cwd=cwd,
        )

    def test_template_findings_are_tsv_and_exit_1(self, tmp_path):
        (tmp_path / "a.html").write_text("<p>\n<input>\n<input {{ x }}>\n")
        r = self._cli("--template", str(tmp_path / "a.html"))
        assert r.returncode == 1, r.stderr
        rows = [line.split("\t") for line in r.stdout.splitlines()]
        assert rows[0][:4] == ["finding", str(tmp_path / "a.html"), "2", "control-name"]
        assert rows[1][:3] == ["skipped", str(tmp_path / "a.html"), "3"]

    def test_clean_files_are_exit_0(self, tmp_path):
        (tmp_path / "a.html").write_text("<p>ok</p>")
        r = self._cli("--template", str(tmp_path / "a.html"))
        assert r.returncode == 0 and r.stdout == ""

    def test_a_missing_file_is_exit_2(self, tmp_path):
        r = self._cli("--template", str(tmp_path / "nope.html"))
        assert r.returncode == 2

    def test_help_and_no_files(self):
        assert self._cli("--help").returncode == 0
        assert self._cli("--template").returncode == 2


def _project(tmp_path: Path, conftest: str, files: dict) -> Path:
    proj = tmp_path / "proj"
    a11y = proj / "tests" / "a11y"
    a11y.mkdir(parents=True)
    for name in ("a11y_html.py", "test_a11y_static.py", "test_a11y_render.py"):
        (a11y / name).write_bytes((GUARD / name).read_bytes())
    (a11y / "conftest.py").write_text(conftest)
    for rel, body in files.items():
        p = proj / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", str(proj)], check=True, env=env)
    subprocess.run(["git", "-C", str(proj), "add", "-A"], check=True, env=env)
    return proj


def _pytest(proj: Path, test: str) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env = nested_pytest_env(proj.parent, base)
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            "no:xdist",
            f"tests/a11y/{test}",
        ],
        cwd=proj,
        capture_output=True,
        text=True,
        env=env,
    )


STATIC_CONFTEST = """
import pytest

@pytest.fixture
def a11y_template_paths():
    return ["templates/"]

@pytest.fixture
def a11y_static_allow():
    return {ALLOW}
"""


class TestCopiedStaticTest:
    def test_passes_on_clean_templates(self, tmp_path):
        proj = _project(
            tmp_path,
            STATIC_CONFTEST.replace("{ALLOW}", "{}"),
            {"templates/a.html": "<button>Save</button>"},
        )
        r = _pytest(proj, "test_a11y_static.py")
        assert r.returncode == 0, r.stdout + r.stderr

    def test_fails_naming_path_line_and_rule(self, tmp_path):
        proj = _project(
            tmp_path,
            STATIC_CONFTEST.replace("{ALLOW}", "{}"),
            {"templates/a.html": "<p>\n<input>", "other/b.html": "<input>"},
        )
        r = _pytest(proj, "test_a11y_static.py")
        assert r.returncode == 1
        assert "templates/a.html:2 control-name" in r.stdout
        assert "other/b.html" not in r.stdout

    def test_an_allowlisted_finding_passes_and_a_stale_entry_fails(self, tmp_path):
        allow = '{"templates/a.html:title-attr": "legacy tooltip, #12"}'
        proj = _project(
            tmp_path,
            STATIC_CONFTEST.replace("{ALLOW}", allow),
            {"templates/a.html": '<span title="t">x</span>'},
        )
        assert _pytest(proj, "test_a11y_static.py").returncode == 0
        (proj / "templates/a.html").write_text("<span>x</span>")
        r = _pytest(proj, "test_a11y_static.py")
        assert r.returncode == 1 and "stale" in r.stdout

    def test_no_template_scanned_is_a_failure_not_a_pass(self, tmp_path):
        proj = _project(
            tmp_path, STATIC_CONFTEST.replace("{ALLOW}", "{}"), {"src/x.py": "x = 1\n"}
        )
        r = _pytest(proj, "test_a11y_static.py")
        assert r.returncode == 1 and "no template" in r.stdout


RENDER_CONFTEST = """
import pytest

PAGES = {PAGES}

@pytest.fixture
def a11y_urls():
    return list(PAGES)

@pytest.fixture
def a11y_request():
    def get(path):
        return PAGES[path]
    return get

@pytest.fixture
def a11y_min_controls():
    return {FLOOR}
"""


def _render_conftest(pages: dict, floor: int) -> str:
    return RENDER_CONFTEST.replace("{PAGES}", repr(pages)).replace(
        "{FLOOR}", str(floor)
    )


class TestCopiedRenderTest:
    GOOD = (200, '<html><body><label for="q">Q</label><input id="q"></body></html>')

    def test_passes_on_named_controls_above_the_floor(self, tmp_path):
        proj = _project(tmp_path, _render_conftest({"/": self.GOOD}, 1), {})
        r = _pytest(proj, "test_a11y_render.py")
        assert r.returncode == 0, r.stdout + r.stderr

    def test_a_non_200_fails(self, tmp_path):
        proj = _project(
            tmp_path, _render_conftest({"/": self.GOOD, "/x": (302, "")}, 1), {}
        )
        r = _pytest(proj, "test_a11y_render.py")
        assert r.returncode == 1 and "/x" in r.stdout and "302" in r.stdout

    def test_a_finding_fails_naming_the_url(self, tmp_path):
        bad = (200, "<html><body><input></body></html>")
        proj = _project(tmp_path, _render_conftest({"/bad": bad}, 0), {})
        r = _pytest(proj, "test_a11y_render.py")
        assert r.returncode == 1 and "/bad" in r.stdout and "control-name" in r.stdout

    def test_below_the_control_floor_is_vacuous(self, tmp_path):
        proj = _project(tmp_path, _render_conftest({"/": self.GOOD}, 50), {})
        r = _pytest(proj, "test_a11y_render.py")
        assert r.returncode == 1 and "floor" in r.stdout


class TestCodeReview:
    """CR 5336–5338, 5342, 5344, 5345 and 5348 (#790 release 2)."""

    def test_5336_omitted_end_tags_close_and_never_exhaust_the_stack(self, h):
        options = "<option>x" * 600
        page = f'<html><body><select aria-label="s">{options}</select></body></html>'
        assert h.check_document(page) == []
        rows = "<tr><td>x" * 600
        found, _ = h.check_template(f"<table>{rows}</table>")
        assert found == []

    def test_5336_an_implied_end_closes_what_is_open_inside_it(self, h):
        # A browser closes the first <li>, and the label open inside it, so
        # the second item's input is not wrapped by that label.
        src = "<ul><li><label>Pick <li><input></ul>"
        found, _ = h.check_template(src)
        assert _rules(found) == ["control-name"]

    def test_5336_an_inner_list_item_stays_inside_its_own_list(self, h):
        src = "<ul><li><label>Outer<ul><li>x</ul> <input></label></ul>"
        assert h.check_template(src)[0] == []

    def test_5337_a_hidden_input_takes_no_label(self, h):
        src = (
            '<label><input type="hidden" name="r" value="0">'
            '<input type="checkbox" name="r"> Remember me</label>'
        )
        assert h.check_template(src) == ([], [])
        assert h.check_document(f"<html><body>{src}</body></html>") == []

    @pytest.mark.parametrize(
        ("src", "rules"),
        [
            ('<button @click="open = !open"><svg></svg></button>', ["icon-only-name"]),
            ('<input type="text" @input.debounce="search">', ["control-name"]),
            ('<input :aria-label="label">', []),
            ('<input x-bind:aria-labelledby="id">', []),
            ('<button x-text="label"></button>', []),
            ('<img :alt="photo.caption" :src="photo.url">', []),
        ],
    )
    def test_5338_alpine_attributes_are_attributes(self, h, src, rules):
        found, skipped = h.check_template(src)
        assert _rules(found) == rules and skipped == [], src

    def test_5338_a_blade_directive_in_a_tag_is_still_skipped(self, h):
        found, skipped = h.check_template("<input @disabled($locked)>")
        assert found == [] and len(skipped) == 1

    def test_5338_a_bound_id_is_unjudgeable(self, h):
        found, skipped = h.check_template('<input :id="field.id">')
        assert found == [] and len(skipped) == 1

    @pytest.mark.parametrize(
        "src",
        [
            '<link rel="alternate" type="application/rss+xml" title="Feed" href="/f">',
            '<abbr title="Web Content Accessibility Guidelines">WCAG</abbr>',
            '<style title="print">a{}</style>',
        ],
    )
    def test_5342_metadata_and_abbr_titles_are_not_tooltips(self, h, src):
        found, _ = h.check_template(src)
        assert found == [], src

    def test_5344_an_unreadable_file_does_not_hide_the_others(self, tmp_path):
        (tmp_path / "a.html").write_text("<input>")
        (tmp_path / "b.blade.php").write_bytes("<p>caf\xe9</p>".encode("latin-1"))
        r = subprocess.run(
            [
                sys.executable,
                str(CHECKER),
                "--template",
                str(tmp_path / "a.html"),
                str(tmp_path / "b.blade.php"),
            ],
            capture_output=True,
            text=True,
        )
        assert r.returncode == 2
        assert "control-name" in r.stdout and "b.blade.php" in r.stderr

    def test_5345_a_doctype_makes_a_full_document(self, h):
        page = '<!doctype html><title>x</title><main><input aria-describedby="gone" aria-label="Q">'
        assert h.is_full_document(page) is True
        assert _rules(h.check_document(page)) == ["dangling-ref"]

    def test_5348_angle_brackets_inside_template_tags_are_not_markup(self, h):
        src = '{% if a<b %}<label for="x">X</label>{% endif %}<input id="x">'
        assert h.check_template(src)[0] == []

    def test_5348_a_slash_does_not_close_an_html_element(self, h):
        assert h.check_template('<label for="a"/>Name<input id="a">')[0] == []

    def test_5348_a_slash_does_close_an_svg_element(self, h):
        src = '<button><svg><path d="M0 0"/></svg>Close</button>'
        assert h.check_template(src)[0] == []
