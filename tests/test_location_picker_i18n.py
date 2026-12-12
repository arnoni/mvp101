import pytest

from app.services.i18n import LANG_META, TRANSLATIONS


def test_picker_language_list_matches_language_menu():
    assert TRANSLATIONS.keys() == LANG_META.keys()
    assert TRANSLATIONS["en"]["map_drop"] == "Drop a pin on the map"
    assert TRANSLATIONS["en"]["map_coverage"] == (
        "We currently cover Da Nang only. More cities are planned."
    )


@pytest.mark.parametrize("lang", LANG_META)
def test_picker_translations_do_not_depend_on_english_fallback(lang):
    english = TRANSLATIONS["en"]
    labels = TRANSLATIONS[lang]
    keys = {key for key in english if key.startswith("map_")} | {
        "input_label", "location_input", "location", "placeholder", "location_placeholder",
        "modal_close", "parsed_as", "parsing_link", "parsing_location", "coordinates_not_set",
        "error_short_url_blocked", "error_location_not_supported", "error_location_input",
        "error_location_check",
    }
    for key in keys:
        assert labels[key].strip(), key
        # Product names can be identical across languages.
        if lang != "en" and key not in {"map_apple", "map_google"}:
            assert labels[key] != english[key], key
