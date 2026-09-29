import logging
from datetime import date

import pytest

from sensei_kumite.pricing_catalog import clear_pricing_catalog_cache, load_pricing_catalog


@pytest.fixture(autouse=True)
def clear_catalog_cache():
    clear_pricing_catalog_cache()
    yield
    clear_pricing_catalog_cache()


def test_bundled_catalog_resolves_provider_prefix_and_versioned_model():
    pricing = load_pricing_catalog().resolve("openai:gpt-4o-mini-2024-07-18")

    assert pricing is not None
    assert pricing.provider == "openai"
    assert pricing.catalog_model == "gpt-4o-mini"
    assert pricing.max_output_tokens == 16384
    assert pricing.calculate_token_cost({"input_tokens": 100, "output_tokens": 20}) == pytest.approx(
        (100 * 0.15 / 10**6, 20 * 0.60 / 10**6)
    )


def test_catalog_resolves_langchain_provider_alias():
    pricing = load_pricing_catalog().resolve("gemini-2.5-flash", provider="google_genai")

    assert pricing is not None
    assert pricing.provider == "google"
    assert pricing.catalog_model == "gemini-2.5-flash"


@pytest.mark.parametrize("model", ["gpt-6-luna", "openai:gpt-6-luna", "gpt-6-luna-2026-09-22"])
def test_luna_pricing_includes_cache_and_reasoning_tokens(model):
    pricing = load_pricing_catalog().resolve(model)

    assert pricing is not None
    assert pricing.catalog_model == "gpt-6-luna"
    assert pricing.max_output_tokens == 128000
    input_cost, output_cost = pricing.calculate_token_cost({
        "input_tokens": 1000,
        "output_tokens": 200,
        "input_token_details": {"cache_read": 400, "cache_creation": 100},
        "output_token_details": {"reasoning": 150},
    })
    assert input_cost == pytest.approx((500 * 0.10 + 400 * 0.01 + 100 * 0.125) / 10**6)
    assert output_cost == pytest.approx(200 * 0.50 / 10**6)


def test_custom_exact_model_overrides_bundled_catalog(tmp_path):
    custom_catalog = tmp_path / "custom.yml"
    custom_catalog.write_text(
        """
version: 1
provider: openai
updated_at: 2026-07-27
source: https://example.test/pricing
models:
  - name: gpt-4o-mini
    max_output_tokens: 1234
    token_pricing:
      - input_per_million_tokens: 9
        output_per_million_tokens: 11
""".strip(),
        encoding="utf-8",
    )

    pricing = load_pricing_catalog(str(custom_catalog)).resolve("gpt-4o-mini", provider="openai")

    assert pricing is not None
    assert pricing.max_output_tokens == 1234
    assert pricing.source == "https://example.test/pricing"
    assert pricing.calculate_token_cost({"input_tokens": 10, "output_tokens": 5}) == pytest.approx(
        (90 / 10**6, 55 / 10**6)
    )


def test_effective_dates_select_the_price_for_the_requested_day(tmp_path):
    custom_catalog = tmp_path / "dated.yml"
    custom_catalog.write_text(
        """
version: 1
provider: custom
updated_at: 2026-07-27
source: https://example.test/pricing
models:
  - name: dated-model
    max_output_tokens: 1000
    token_pricing:
      - effective_to: 2026-08-01
        input_per_million_tokens: 1
        output_per_million_tokens: 2
      - effective_from: 2026-08-01
        input_per_million_tokens: 3
        output_per_million_tokens: 4
""".strip(),
        encoding="utf-8",
    )
    catalog = load_pricing_catalog(str(custom_catalog))

    old_pricing = catalog.resolve("dated-model", provider="custom", requested_date=date(2026, 7, 31))
    new_pricing = catalog.resolve("dated-model", provider="custom", requested_date=date(2026, 8, 1))

    assert old_pricing is not None
    assert new_pricing is not None
    assert old_pricing.calculate_token_cost({"input_tokens": 1})[0] == pytest.approx(1 / 10**6)
    assert new_pricing.calculate_token_cost({"input_tokens": 1})[0] == pytest.approx(3 / 10**6)


def test_invalid_custom_catalog_fails_instead_of_silently_ignoring_it(tmp_path):
    custom_catalog = tmp_path / "invalid.yml"
    custom_catalog.write_text(
        """
version: 1
provider: custom
updated_at: 2026-07-27
source: https://example.test/pricing
models:
  - name: broken-model
    token_pricing:
      - input_per_million_tokens: -1
        output_per_million_tokens: 2
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Invalid pricing catalog"):
        load_pricing_catalog(str(custom_catalog))


def test_duplicate_custom_model_warns_and_last_file_takes_precedence(tmp_path, caplog):
    pricing_folder = tmp_path / "pricing"
    pricing_folder.mkdir()
    catalog_template = """
version: 1
provider: openai
updated_at: 2026-07-27
source: https://example.test/pricing
models:
  - name: duplicate-model
    max_output_tokens: 1000
    token_pricing:
      - input_per_million_tokens: {input_price}
        output_per_million_tokens: 2
""".strip()
    first_file = pricing_folder / "10_openai.yml"
    last_file = pricing_folder / "90_openai_overrides.yml"
    first_file.write_text(catalog_template.format(input_price=1), encoding="utf-8")
    last_file.write_text(catalog_template.format(input_price=9), encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="Info Logger"):
        pricing = load_pricing_catalog(str(pricing_folder)).resolve("duplicate-model", provider="openai")

    assert pricing is not None
    assert pricing.calculate_token_cost({"input_tokens": 1})[0] == pytest.approx(9 / 10**6)
    assert "defined more than once" in caplog.text
    assert str(first_file) in caplog.text
    assert str(last_file) in caplog.text
    assert "takes precedence" in caplog.text
