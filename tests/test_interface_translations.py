import re
from pathlib import Path
from string import Formatter

import pytest
from jinja2 import Environment, FileSystemLoader

from app.services.i18n import LANG_META, TRANSLATIONS

ROOT = Path(__file__).resolve().parents[1]


def fields(text):
    return sorted(name for _, name, _, _ in Formatter().parse(text) if name is not None)


@pytest.mark.parametrize("lang", LANG_META)
def test_interface_catalog_matches_english(lang):
    labels = TRANSLATIONS[lang]
    assert labels.keys() == TRANSLATIONS["en"].keys()
    for key, english in TRANSLATIONS["en"].items():
        assert labels[key].strip(), key
        assert fields(labels[key]) == fields(english), key
        if lang != "en" and key.startswith(("ui_", "construction.message.", "construction_disclaimer")):
            assert labels[key] != english, key


@pytest.mark.parametrize("lang", LANG_META)
def test_rendered_interface_uses_selected_language(lang):
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=True)
    labels = TRANSLATIONS[lang]
    page = env.get_template("index.html").render(
        t=labels, current_lang=lang, LANG_META=LANG_META, settings={}
    )
    assert labels["social_description"] in page
    assert "{email}" in labels["ui_sent"]
    assert page.count(labels["rights"]) == 2
    assert labels["construction_disclaimer"] in page
    assert labels["share_default_text"] in page
    js = (ROOT / "public/static/app.js").read_text(encoding="utf-8")
    for prop in set(re.findall(r"\bcopy\.(\w+)", js)):
        attr = re.sub("[A-Z]", lambda m: "-" + m[0].lower(), prop)
        assert re.search(f'data-{attr}="[^"]+"', page), prop
    if lang != "en":
        assert "All rights reserved" not in page
        offline = (ROOT / "public/static/offline.js").read_text(encoding="utf-8")
        assert f"{lang}: [" in offline
