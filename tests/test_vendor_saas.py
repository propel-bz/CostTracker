"""T12 acceptance-criteria tests: Vendor/SaaS per-slice compute (Fathom /
Notion / HubSpot).

Traces: spec.md R6; plan.md Component C3, `vendor_slice` mechanism.

Most tests are pure unit tests against `app.compute.vendor_saas` with fake
adapters / pre-resolved word-count and allocation dicts -- no DB or network
required. A handful of `@requires_db` tests additionally exercise the real
T14 `resolve_category_total` gate against a live Postgres instance, per the
same convention as tests/test_manual_bill_total.py:

    docker run -d --name trypropel-t12-test -p 5544:5432 \\
        -e POSTGRES_PASSWORD=test -e POSTGRES_DB=sonic_cost_dashboard_test \\
        postgres:16
    APP_DATABASE_URL=postgresql://postgres:test@localhost:5544/sonic_cost_dashboard_test \\
        .venv/bin/python -m pytest tests/test_vendor_saas.py -v
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.compute.vendor_saas import (
    EXCLUDED_ORG_IDS,
    POOL_RULING_BLOCK_WHOLE_POOL,
    POOL_RULING_SHOW_BUT_FLAG,
    VENDOR_SLICES,
    CostFactRow,
    compute_customer_io_slice,
    compute_fathom_slice,
    compute_hubspot_slice,
    compute_notion_slice,
    compute_vendor_saas_slices,
    resolve_customer_io_deliveries,
    resolve_fathom_words,
    resolve_notion_words,
    summarize_org_vendor_saas,
)
from tests.conftest import requires_db

PERIOD = date(2026, 7, 1)
ORGS = ["1", "2"]

FATHOM_COMPUTED = ("computed", Decimal("96.00"))
NOTION_COMPUTED = ("computed", Decimal("60.00"))
HUBSPOT_COMPUTED = ("computed", Decimal("890.00"))
BLOCKED_NO_BILL = ("blocked", "no manual_bill_total entered for vendor_saas (hubspot) / 2026-07-01")


# --------------------------------------------------------------------------
# AC1 -- three independent vendor_saas rows per org/period, each Computed or
# Blocked.
# --------------------------------------------------------------------------

def test_ac1_three_independent_rows_each_org_each_computed_or_blocked():
    fathom_rows = compute_fathom_slice(
        PERIOD, ORGS, {"1": Decimal("100"), "2": Decimal("300")}, FATHOM_COMPUTED,
    )
    notion_rows = compute_notion_slice(
        PERIOD, ORGS, {"1": Decimal("50"), "2": Decimal("50")}, [], NOTION_COMPUTED,
    )
    hubspot_rows = compute_hubspot_slice(
        PERIOD, ORGS, {"1": Decimal("500"), "2": Decimal("1500")}, HUBSPOT_COMPUTED,
    )
    all_rows = fathom_rows + notion_rows + hubspot_rows

    # T1 (specs/004-gap-vendor-cost-sources, ADR-0038 SS3): VENDOR_SLICES now
    # also admits "customer_io" (inert until T3 wires
    # resolve_customer_io_deliveries/compute_customer_io_slice), so this
    # test -- which only drives the three ORIGINAL compute_*_slice functions
    # -- compares against that fixed three-slice set explicitly rather than
    # the (now four-value) module constant.
    ORIGINAL_VENDOR_SLICES = {"fathom", "notion", "hubspot"}
    for org_id in ORGS:
        slices = {r.vendor_slice for r in all_rows if r.org_id == org_id}
        assert slices == ORIGINAL_VENDOR_SLICES, f"org {org_id} missing a vendor slice: {slices}"

    for row in all_rows:
        assert row.state in ("computed", "blocked")
        # Constructing CostFactRow already enforces the CHECK invariants in
        # __post_init__ (see test_check_constraint_invariant below); getting
        # this far means every row passed it.


def test_ac1_customer_io_now_a_fourth_slice_in_the_module_constant():
    """T3: VENDOR_SLICES is no longer inert for customer_io -- a producer
    (compute_customer_io_slice, wired into compute_vendor_saas_slices) now
    actually emits it, so the module constant is asserted directly here
    (unlike the fixed three-slice ORIGINAL_VENDOR_SLICES set above, which
    only drives the three original compute_*_slice functions by hand)."""
    assert VENDOR_SLICES == ("fathom", "notion", "hubspot", "customer_io")
    customer_io_rows = compute_customer_io_slice(
        PERIOD, ORGS, {"1": Decimal("40"), "2": Decimal("60")}, ("computed", Decimal("50.00")),
    )
    assert {r.vendor_slice for r in customer_io_rows} == {"customer_io"}
    assert all(r.state in ("computed", "blocked") for r in customer_io_rows)


def test_check_constraint_invariant_rejects_malformed_rows():
    """Mirrors cost_fact's CHECK (state='blocked') = (amount_usd IS NULL) and
    (state='blocked') = (blocked_reason IS NOT NULL)."""
    with pytest.raises(ValueError):
        CostFactRow(
            org_id="1", period=PERIOD, vendor_slice="fathom", state="blocked",
            amount_usd=Decimal("10.00"),  # invalid: blocked with a non-null amount
            method=None, proxy_metric=None, proxy_share=None,
            blocked_reason="x", pool_degraded=False, run_id=None, computed_at="now",
        )
    with pytest.raises(ValueError):
        CostFactRow(
            org_id="1", period=PERIOD, vendor_slice="fathom", state="computed",
            amount_usd=None,  # invalid: computed with a null amount
            method=None, proxy_metric=None, proxy_share=None,
            blocked_reason=None, pool_degraded=False, run_id=None, computed_at="now",
        )


# --------------------------------------------------------------------------
# AC2 -- R6's stated test verbatim: exactly one of three vendor bills
# missing -> org's figure = SUM of the two present slices AND a separate
# Blocked record names the missing vendor.
# --------------------------------------------------------------------------

def test_ac2_r6_missing_one_bill_sum_of_two_present_plus_named_blocked_record():
    fathom_words = {"1": Decimal("100"), "2": Decimal("300")}
    notion_words = {"1": Decimal("200"), "2": Decimal("200")}
    hubspot_allocated = {"1": Decimal("500"), "2": Decimal("1500")}

    rows = []
    rows += compute_fathom_slice(PERIOD, ORGS, fathom_words, FATHOM_COMPUTED)
    rows += compute_notion_slice(PERIOD, ORGS, notion_words, [], NOTION_COMPUTED)
    rows += compute_hubspot_slice(PERIOD, ORGS, hubspot_allocated, BLOCKED_NO_BILL)  # HubSpot bill missing

    org1_total, org1_blocked = summarize_org_vendor_saas(rows, "1")
    fathom_org1 = next(r for r in rows if r.org_id == "1" and r.vendor_slice == "fathom")
    notion_org1 = next(r for r in rows if r.org_id == "1" and r.vendor_slice == "notion")
    hubspot_org1 = next(r for r in rows if r.org_id == "1" and r.vendor_slice == "hubspot")

    assert fathom_org1.state == "computed"
    assert notion_org1.state == "computed"
    assert hubspot_org1.state == "blocked"
    assert "hubspot" in hubspot_org1.blocked_reason.lower()

    # "the org's vendor/SaaS figure = SUM of the two present slices"
    assert org1_total == fathom_org1.amount_usd + notion_org1.amount_usd
    # "a separate Blocked record names the missing vendor"
    assert org1_blocked == ["hubspot"]


# --------------------------------------------------------------------------
# AC3 -- Fathom/Notion word-count share; HubSpot spend-share of
# already-allocated cost; missing API key blocks only that vendor's slice.
# --------------------------------------------------------------------------

def test_ac3_fathom_wordcount_share_hand_computed():
    rows = compute_fathom_slice(
        PERIOD, ORGS, {"1": Decimal("100"), "2": Decimal("300")}, FATHOM_COMPUTED,
    )
    org1 = next(r for r in rows if r.org_id == "1")
    # share = 100 / 400 = 0.25; amount = 0.25 * 96.00 = 24.00
    assert org1.proxy_share == Decimal("0.250000")
    assert org1.amount_usd == Decimal("24.00")
    assert org1.method == "word-count-share"


def test_ac3_customer_io_delivered_email_share_hand_computed():
    """T3 mirror of test_ac3_fathom_wordcount_share_hand_computed."""
    rows = compute_customer_io_slice(
        PERIOD, ORGS, {"1": Decimal("30"), "2": Decimal("90")}, ("computed", Decimal("120.00")),
    )
    org1 = next(r for r in rows if r.org_id == "1")
    # share = 30 / 120 = 0.25; amount = 0.25 * 120.00 = 30.00
    assert org1.proxy_share == Decimal("0.250000")
    assert org1.amount_usd == Decimal("30.00")
    assert org1.method == "delivered-email-share"
    assert org1.proxy_metric == "delivered_emails"
    assert org1.vendor_slice == "customer_io"


def test_ac3_hubspot_spend_share_hand_computed():
    rows = compute_hubspot_slice(
        PERIOD, ORGS, {"1": Decimal("500"), "2": Decimal("1500")}, HUBSPOT_COMPUTED,
    )
    org1 = next(r for r in rows if r.org_id == "1")
    # share = 500 / 2000 = 0.25; amount = 0.25 * 890.00 = 222.50
    assert org1.proxy_share == Decimal("0.250000")
    assert org1.amount_usd == Decimal("222.50")
    assert org1.method == "spend-share"


def test_ac3_missing_fathom_key_blocks_only_fathom_slice():
    fathom_rows = compute_fathom_slice(
        PERIOD, ORGS, {}, FATHOM_COMPUTED,
        source_unavailable_reason="FATHOM_API_KEY not set (T7 MissingCredentialError) -- Fathom source unavailable",
    )
    notion_rows = compute_notion_slice(
        PERIOD, ORGS, {"1": Decimal("50"), "2": Decimal("50")}, [], NOTION_COMPUTED,
    )
    hubspot_rows = compute_hubspot_slice(
        PERIOD, ORGS, {"1": Decimal("500"), "2": Decimal("1500")}, HUBSPOT_COMPUTED,
    )

    assert all(r.state == "blocked" for r in fathom_rows)
    assert all("fathom" in r.blocked_reason.lower() for r in fathom_rows)
    # Category is NOT blocked: the other two slices compute normally.
    assert all(r.state == "computed" for r in notion_rows)
    assert all(r.state == "computed" for r in hubspot_rows)


def test_ac3_measured_zero_is_computed_not_blocked():
    """All in-scope orgs genuinely used 0 words this period -- a real,
    measured zero, not an unmeasurable/blocked state (R2)."""
    rows = compute_fathom_slice(PERIOD, ORGS, {"1": Decimal("0"), "2": Decimal("0")}, FATHOM_COMPUTED)
    assert all(r.state == "computed" for r in rows)
    assert all(r.amount_usd == Decimal("0.00") for r in rows)


def test_open_question_zero_total_denominator_with_nonzero_bill_currently_computes_zero():
    """Documents, does NOT newly assert-as-correct, an open design question
    surfaced on QA review: every measurable org's proxy metric is 0 for the
    period, but the vendor bill itself is nonzero. Current (unchanged)
    behaviour -- matching `test_ac3_measured_zero_is_computed_not_blocked`'s
    already-established precedent -- computes $0.00 for every org via the
    0/0 -> 0 share fallthrough, on the reasoning that a verified all-zero
    proxy metric is a real measured zero (R2), not an unmeasurable one. A
    competing reading (allocating $0.00 to everyone while a real nonzero
    bill exists silently drops that bill from the reported totals) is
    equally defensible and was NOT resolved by this ticket -- see the T12
    completion report. This test exists so any future change to this
    fallthrough is a deliberate, reviewed decision, not an accidental
    behaviour change."""
    rows = compute_fathom_slice(
        PERIOD, ORGS, {"1": Decimal("0"), "2": Decimal("0")}, ("computed", Decimal("96.00")),
    )
    assert all(r.state == "computed" for r in rows)
    assert all(r.amount_usd == Decimal("0.00") for r in rows)


def test_ac3_notion_per_org_fetch_error_blocks_only_that_org_not_whole_slice():
    """A per-org Notion API failure (not a missing key) isolates to that org
    -- the other org's Notion slice still computes (R4)."""
    words = {"1": Decimal("0"), "2": Decimal("400")}  # org "1" errored, excluded via unmeasurable
    rows = compute_notion_slice(PERIOD, ORGS, words, unmeasurable_org_ids=["1"], bill_state=NOTION_COMPUTED)
    org1 = next(r for r in rows if r.org_id == "1")
    org2 = next(r for r in rows if r.org_id == "2")
    assert org1.state == "blocked"
    assert org2.state == "computed"
    assert org2.pool_degraded is True  # show-but-flag default: sibling flagged, not blocked
    assert org2.amount_usd == Decimal("60.00")  # sole measured org gets the full bill


# --------------------------------------------------------------------------
# AC4 -- HubSpot spend-share denominator excludes 65/780 and follows the T2
# pool ruling.
# --------------------------------------------------------------------------

def test_ac4_hubspot_denominator_excludes_65_and_780():
    org_ids_with_excluded = ["1", "2", "65", "780"]
    allocated = {"1": Decimal("500"), "2": Decimal("1500"), "65": Decimal("999999"), "780": Decimal("999999")}
    rows = compute_hubspot_slice(PERIOD, org_ids_with_excluded, allocated, HUBSPOT_COMPUTED)

    result_org_ids = {r.org_id for r in rows}
    assert result_org_ids == {"1", "2"}, "orgs 65/780 must never appear in cost_fact output (R5)"

    org1 = next(r for r in rows if r.org_id == "1")
    # Denominator must be 500+1500=2000, NOT inflated by 65/780's huge figures.
    assert org1.proxy_share == Decimal("0.250000")
    assert org1.amount_usd == Decimal("222.50")


def test_ac4_pool_ruling_show_but_flag_default_blocks_only_unmeasurable_org():
    allocated = {"1": Decimal("500"), "2": None}  # org 2's upstream allocation incomplete
    rows = compute_hubspot_slice(
        PERIOD, ORGS, allocated, HUBSPOT_COMPUTED, pool_ruling=POOL_RULING_SHOW_BUT_FLAG,
    )
    org1 = next(r for r in rows if r.org_id == "1")
    org2 = next(r for r in rows if r.org_id == "2")
    assert org2.state == "blocked"
    assert org1.state == "computed"
    assert org1.pool_degraded is True
    assert org1.amount_usd == Decimal("890.00")  # sole measured org absorbs the whole bill


def test_ac4_pool_ruling_block_whole_pool_blocks_every_org():
    allocated = {"1": Decimal("500"), "2": None}
    rows = compute_hubspot_slice(
        PERIOD, ORGS, allocated, HUBSPOT_COMPUTED, pool_ruling=POOL_RULING_BLOCK_WHOLE_POOL,
    )
    assert all(r.state == "blocked" for r in rows)
    assert all("pool blocked" in r.blocked_reason for r in rows)


def test_ac4_missing_pool_ruling_value_rejected():
    with pytest.raises(ValueError):
        compute_hubspot_slice(
            PERIOD, ORGS, {"1": Decimal("500"), "2": Decimal("1500")}, HUBSPOT_COMPUTED,
            pool_ruling="not-a-real-ruling",
        )


# --------------------------------------------------------------------------
# Fathom/Notion resolve+join helpers, against fake T7-shaped adapters
# (no live credentials/network).
# --------------------------------------------------------------------------

class _FakeSonicDB:
    def __init__(
        self, meeting_to_org=None, org_to_notion_db=None, all_orgs=None,
        customer_io_deliveries=None, customer_io_raise_exc=None,
    ):
        self._meeting_to_org = meeting_to_org or {}
        self._org_to_notion_db = org_to_notion_db or {}
        self._all_orgs = all_orgs
        self._customer_io_deliveries = customer_io_deliveries or {}
        self._customer_io_raise_exc = customer_io_raise_exc
        self.customer_io_received_periods = []  # T3 evidence: period(s) this fake was called with

    def get_org_meeting_ids(self, period_ym):
        return self._meeting_to_org

    def get_org_notion_databases(self):
        return self._org_to_notion_db

    def get_customer_io_email_deliveries(self, period_ym):
        """T3: mirrors the real `SonicDB.get_customer_io_email_deliveries`
        shape -- `{org_id: delivered_email_count}` for the calendar month."""
        self.customer_io_received_periods.append(period_ym)
        if self._customer_io_raise_exc:
            raise self._customer_io_raise_exc
        return self._customer_io_deliveries

    def get_all_orgs(self):
        """C5 AC4 / ADR-0027 support: mirrors the real `SonicDB.get_all_orgs`
        shape (`[{"org_id": str, "domain": str}, ...]`, already excluding the
        two R5 domains). Defaults to every org id referenced anywhere in this
        fake plus "1"/"2" (this file's module-level `ORGS`), each given a
        non-R5-excluded domain, so tests that don't care about domain
        exclusion are unaffected by `compute_vendor_saas_slices`'s own
        domain-based re-derivation. Pass `all_orgs=` explicitly to test
        exclusion behavior."""
        if self._all_orgs is not None:
            return self._all_orgs
        ids = set(self._meeting_to_org.values()) | set(self._org_to_notion_db.keys()) | {"1", "2"}
        return [{"org_id": oid, "domain": f"org{oid}.example.com"} for oid in ids]


class _FakeFathomSource:
    def __init__(self, words_by_meeting=None, raise_exc=None):
        self._words = words_by_meeting or {}
        self._raise_exc = raise_exc
        self.received_periods = []  # C5 AC7 evidence: every period this fake was called with

    def word_counts_by_meeting(self, meeting_ids, period=None):
        self.received_periods.append(period)
        if self._raise_exc:
            raise self._raise_exc
        return self._words


class _FakeNotionSource:
    def __init__(self, words_by_db=None, raise_for_db=None):
        self._words = words_by_db or {}
        self._raise_for_db = raise_for_db or {}
        self.received_periods = []  # C5 AC7 evidence: every period this fake was called with

    def word_count_for_database(self, database_id, period=None):
        self.received_periods.append(period)
        if database_id in self._raise_for_db:
            raise self._raise_for_db[database_id]
        return self._words.get(database_id, 0)


def test_resolve_fathom_words_org_with_no_meetings_is_a_real_zero():
    sonic_db = _FakeSonicDB(meeting_to_org={"m1": "1"})
    fathom = _FakeFathomSource(words_by_meeting={"m1": 100})
    words, reason = resolve_fathom_words(sonic_db, fathom, ORGS, "2026-07")
    assert reason is None
    assert words["1"] == Decimal("100")
    assert words["2"] == Decimal("0")  # org "2" had zero meetings -- real zero, not unmeasurable


def test_resolve_fathom_words_missing_source_is_global_unavailable():
    words, reason = resolve_fathom_words(_FakeSonicDB(), None, ORGS, "2026-07")
    assert words == {}
    assert reason is not None and "FATHOM_API_KEY" in reason


def test_resolve_fathom_words_api_error_is_global_unavailable_for_this_run():
    sonic_db = _FakeSonicDB(meeting_to_org={"m1": "1"})
    fathom = _FakeFathomSource(raise_exc=RuntimeError("HTTP 500"))
    words, reason = resolve_fathom_words(sonic_db, fathom, ORGS, "2026-07")
    assert words == {}
    assert reason is not None and "Fathom API error" in reason


def test_resolve_notion_words_per_org_error_isolated():
    sonic_db = _FakeSonicDB(org_to_notion_db={"1": "db1", "2": "db2"})
    notion = _FakeNotionSource(words_by_db={"db2": 400}, raise_for_db={"db1": RuntimeError("HTTP 404")})
    words, errors, reason = resolve_notion_words(sonic_db, notion, ORGS, "2026-07")
    assert reason is None
    assert errors == ["1"]
    assert words["2"] == Decimal("400")
    assert "1" not in words  # org 1's word count is unmeasurable, not defaulted to 0


def test_resolve_notion_words_org_with_no_linked_database_is_a_real_zero():
    sonic_db = _FakeSonicDB(org_to_notion_db={"1": "db1"})  # org "2" has no database linked
    notion = _FakeNotionSource(words_by_db={"db1": 100})
    words, errors, reason = resolve_notion_words(sonic_db, notion, ORGS, "2026-07")
    assert errors == []
    assert words["2"] == Decimal("0")


# --------------------------------------------------------------------------
# T3 -- resolve_customer_io_deliveries, mirroring resolve_fathom_words's
# shape (single batched Sonic read, not per-org).
# --------------------------------------------------------------------------

def test_resolve_customer_io_deliveries_org_with_no_deliveries_is_a_real_zero():
    sonic_db = _FakeSonicDB(customer_io_deliveries={"1": 25})
    deliveries, reason = resolve_customer_io_deliveries(sonic_db, ORGS, "2026-07")
    assert reason is None
    assert deliveries["1"] == Decimal("25")
    assert deliveries["2"] == Decimal("0")  # org "2" had zero deliveries -- real zero, not unmeasurable


def test_resolve_customer_io_deliveries_sonic_read_error_is_global_unavailable():
    sonic_db = _FakeSonicDB(customer_io_raise_exc=RuntimeError("connection reset"))
    deliveries, reason = resolve_customer_io_deliveries(sonic_db, ORGS, "2026-07")
    assert deliveries == {}
    assert reason is not None and "Sonic read error" in reason


# --------------------------------------------------------------------------
# C5 AC7 -- resolve_fathom_words/resolve_notion_words MUST pass the run's
# resolved target period through to F4's adapters (fathom_source.word_counts_
# by_meeting(..., period=...) / notion_source.word_count_for_database(...,
# period=...)), not leave it at the default None. F4's per-period cache is
# adapter-level-proven (test_sonic_source_adapters.py) but inert unless this
# wiring passes period through -- these tests prove the wiring itself.
# --------------------------------------------------------------------------

def test_ac7_resolve_fathom_words_forwards_period_to_adapter_not_default_none():
    sonic_db = _FakeSonicDB(meeting_to_org={"m1": "1"})
    fathom = _FakeFathomSource(words_by_meeting={"m1": 100})
    resolve_fathom_words(sonic_db, fathom, ORGS, "2026-07")
    assert fathom.received_periods == ["2026-07"], (
        "resolve_fathom_words must call word_counts_by_meeting(..., period=period_ym), "
        f"got {fathom.received_periods!r}"
    )


def test_ac7_resolve_notion_words_forwards_period_to_adapter_not_default_none():
    sonic_db = _FakeSonicDB(org_to_notion_db={"1": "db1", "2": "db2"})
    notion = _FakeNotionSource(words_by_db={"db1": 100, "db2": 200})
    resolve_notion_words(sonic_db, notion, ORGS, "2026-07")
    assert notion.received_periods == ["2026-07", "2026-07"], (
        "resolve_notion_words must call word_count_for_database(..., period=period_ym) "
        f"for every org, got {notion.received_periods!r}"
    )


def test_ac7_fathom_cache_genuine_hit_end_to_end_through_resolve_fathom_words():
    """Strongest AC7 evidence: wires REAL F4 adapters (FathomSource +
    InMemoryVendorWordcountCache), mocks only the HTTP layer, and proves a
    second resolve_fathom_words call for the SAME period does not re-fetch --
    i.e. the cache is genuinely engaged end-to-end through this module's own
    call site, not merely exercised at the adapter's own unit-test level."""
    from unittest.mock import MagicMock, patch

    from sonic_source_adapters import FathomSource, InMemoryVendorWordcountCache

    cache = InMemoryVendorWordcountCache()
    fathom = FathomSource("real-key", cache=cache)
    sonic_db = _FakeSonicDB(meeting_to_org={"m1": "1"})

    resp = MagicMock()
    resp.json.return_value = [{"text": "hello world foo"}]  # 3 words
    resp.raise_for_status.return_value = None

    with patch("requests.get", return_value=resp) as mock_get:
        words_first, reason_first = resolve_fathom_words(sonic_db, fathom, ORGS, "2026-07")
        assert reason_first is None
        assert words_first["1"] == Decimal("3")
        assert mock_get.call_count == 1

        words_second, reason_second = resolve_fathom_words(sonic_db, fathom, ORGS, "2026-07")
        assert reason_second is None
        assert words_second["1"] == Decimal("3")
        assert mock_get.call_count == 1, (
            "second resolve_fathom_words call for the SAME period must be a cache HIT -- "
            "no additional Fathom API call"
        )


def test_ac7_notion_cache_genuine_hit_end_to_end_through_resolve_notion_words():
    """Same proof as above for Notion, whose full crawl is multi-hour (RK7) --
    this is the case where an inert cache is most costly."""
    from unittest.mock import MagicMock, patch

    from sonic_source_adapters import InMemoryVendorWordcountCache, NotionSource

    cache = InMemoryVendorWordcountCache()
    notion = NotionSource("real-key", cache=cache)
    sonic_db = _FakeSonicDB(org_to_notion_db={"1": "db1"})

    def _mocks():
        get_resp = [
            MagicMock(json=lambda: {"data_sources": [{"id": "ds-1"}]}),
            MagicMock(json=lambda: {
                "results": [{
                    "type": "paragraph", "has_children": False,
                    "paragraph": {"rich_text": [{"plain_text": w} for w in ["alpha", "beta"]]},
                }],
                "has_more": False,
            }),
        ]
        post_resp = MagicMock(json=lambda: {"results": [{"id": "page-1"}], "has_more": False})
        return get_resp, post_resp

    get_resp, post_resp = _mocks()
    with patch("requests.post", return_value=post_resp) as mock_post, \
         patch("requests.get", side_effect=get_resp) as mock_get:
        words_first, errors_first, reason_first = resolve_notion_words(sonic_db, notion, ORGS, "2026-07")
        assert reason_first is None and errors_first == []
        assert words_first["1"] == Decimal("2")
        get_calls_after_first = mock_get.call_count
        post_calls_after_first = mock_post.call_count
        assert get_calls_after_first > 0

    with patch("requests.post", return_value=post_resp) as mock_post, \
         patch("requests.get", side_effect=[]) as mock_get:
        words_second, errors_second, reason_second = resolve_notion_words(sonic_db, notion, ORGS, "2026-07")
        assert reason_second is None and errors_second == []
        assert words_second["1"] == Decimal("2")
        assert mock_get.call_count == 0, (
            "second resolve_notion_words call for the SAME period must be a cache HIT -- "
            "the multi-hour crawl must be skipped entirely"
        )
        assert mock_post.call_count == 0


# --------------------------------------------------------------------------
# Integration: real T14 manual_bill_total gate wired into the top-level
# compute_vendor_saas_slices entry point.
# --------------------------------------------------------------------------

@requires_db
def test_integration_compute_vendor_saas_slices_against_real_manual_bill_gate(db_conn):
    from app.cli.manual_bill_total import upsert_manual_bill_total

    upsert_manual_bill_total(
        db_conn, cost_type="vendor_saas", vendor_slice="fathom", period=PERIOD,
        amount_usd=Decimal("96.00"), entered_by="finops@example.com", source="Fathom invoice",
    )
    upsert_manual_bill_total(
        db_conn, cost_type="vendor_saas", vendor_slice="notion", period=PERIOD,
        amount_usd=Decimal("60.00"), entered_by="finops@example.com", source="Notion invoice",
    )
    # HubSpot bill deliberately not entered -- R6's stated test.

    sonic_db = _FakeSonicDB(
        meeting_to_org={"m1": "1", "m2": "2"},
        org_to_notion_db={"1": "db1", "2": "db2"},
    )
    fathom = _FakeFathomSource(words_by_meeting={"m1": 100, "m2": 300})
    notion = _FakeNotionSource(words_by_db={"db1": 200, "db2": 200})

    rows = compute_vendor_saas_slices(
        db_conn, sonic_db, fathom, notion, PERIOD, ORGS,
        org_allocated_so_far_excl_vendor={"1": Decimal("500"), "2": Decimal("1500")},
    )

    org1_total, org1_blocked = summarize_org_vendor_saas(rows, "1")
    # T3: customer_io's manual bill also isn't entered here, so it joins hubspot
    # as blocked (sorted alphabetically by summarize_org_vendor_saas).
    assert org1_blocked == ["customer_io", "hubspot"]
    fathom_org1 = next(r for r in rows if r.org_id == "1" and r.vendor_slice == "fathom")
    notion_org1 = next(r for r in rows if r.org_id == "1" and r.vendor_slice == "notion")
    assert fathom_org1.state == "computed" and fathom_org1.amount_usd == Decimal("24.00")
    assert notion_org1.state == "computed" and notion_org1.amount_usd == Decimal("30.00")
    assert org1_total == Decimal("54.00")


# --------------------------------------------------------------------------
# T3 -- customer_io wired into compute_vendor_saas_slices: manual-bill gate
# blocks/unblocks independently of the other three vendors, and 65/780
# exclusion applies to it too (via the shared in-scope-org re-derivation).
# --------------------------------------------------------------------------

@requires_db
def test_t3_no_manual_bill_blocks_customer_io_only_other_three_unaffected(db_conn):
    from app.cli.manual_bill_total import upsert_manual_bill_total

    upsert_manual_bill_total(
        db_conn, cost_type="vendor_saas", vendor_slice="fathom", period=PERIOD,
        amount_usd=Decimal("96.00"), entered_by="finops@example.com", source="Fathom invoice",
    )
    upsert_manual_bill_total(
        db_conn, cost_type="vendor_saas", vendor_slice="notion", period=PERIOD,
        amount_usd=Decimal("60.00"), entered_by="finops@example.com", source="Notion invoice",
    )
    upsert_manual_bill_total(
        db_conn, cost_type="vendor_saas", vendor_slice="hubspot", period=PERIOD,
        amount_usd=Decimal("890.00"), entered_by="finops@example.com", source="HubSpot invoice",
    )
    # customer_io bill deliberately NOT entered.

    sonic_db = _FakeSonicDB(
        meeting_to_org={"m1": "1", "m2": "2"},
        org_to_notion_db={"1": "db1", "2": "db2"},
        customer_io_deliveries={"1": 30, "2": 90},
    )
    fathom = _FakeFathomSource(words_by_meeting={"m1": 100, "m2": 300})
    notion = _FakeNotionSource(words_by_db={"db1": 200, "db2": 200})

    rows = compute_vendor_saas_slices(
        db_conn, sonic_db, fathom, notion, PERIOD, ORGS,
        org_allocated_so_far_excl_vendor={"1": Decimal("500"), "2": Decimal("1500")},
    )

    customer_io_rows = [r for r in rows if r.vendor_slice == "customer_io"]
    assert {r.org_id for r in customer_io_rows} == {"1", "2"}
    assert all(r.state == "blocked" for r in customer_io_rows)
    assert all("customer_io" in r.blocked_reason.lower() for r in customer_io_rows)

    fathom_rows = [r for r in rows if r.vendor_slice == "fathom"]
    notion_rows = [r for r in rows if r.vendor_slice == "notion"]
    hubspot_rows = [r for r in rows if r.vendor_slice == "hubspot"]
    assert all(r.state == "computed" for r in fathom_rows)
    assert all(r.state == "computed" for r in notion_rows)
    assert all(r.state == "computed" for r in hubspot_rows)


@requires_db
def test_t3_manual_bill_entered_each_org_customer_io_is_delivered_share_of_total(db_conn):
    from app.cli.manual_bill_total import upsert_manual_bill_total

    upsert_manual_bill_total(
        db_conn, cost_type="vendor_saas", vendor_slice="customer_io", period=PERIOD,
        amount_usd=Decimal("120.00"), entered_by="finops@example.com", source="Customer.io invoice",
    )

    sonic_db = _FakeSonicDB(customer_io_deliveries={"1": 30, "2": 90})

    rows = compute_vendor_saas_slices(
        db_conn, sonic_db, None, None, PERIOD, ORGS,
        org_allocated_so_far_excl_vendor={"1": Decimal("500"), "2": Decimal("1500")},
    )

    customer_io_org1 = next(r for r in rows if r.org_id == "1" and r.vendor_slice == "customer_io")
    customer_io_org2 = next(r for r in rows if r.org_id == "2" and r.vendor_slice == "customer_io")
    # share = 30/120 = 0.25 -> 0.25 * 120.00 = 30.00; share = 90/120 = 0.75 -> 90.00
    assert customer_io_org1.state == "computed" and customer_io_org1.amount_usd == Decimal("30.00")
    assert customer_io_org2.state == "computed" and customer_io_org2.amount_usd == Decimal("90.00")
    # fathom/notion sources are None here -- verifies customer_io resolves independently
    # of the Fathom/Notion adapters (their own slices simply block, unrelated to this AC).
    fathom_org1 = next(r for r in rows if r.org_id == "1" and r.vendor_slice == "fathom")
    assert fathom_org1.state == "blocked"


@requires_db
def test_t3_customer_io_excludes_65_and_780(db_conn):
    from app.cli.manual_bill_total import upsert_manual_bill_total

    upsert_manual_bill_total(
        db_conn, cost_type="vendor_saas", vendor_slice="customer_io", period=PERIOD,
        amount_usd=Decimal("120.00"), entered_by="finops@example.com", source="Customer.io invoice",
    )

    org_ids_with_excluded = ["1", "2", "65", "780"]
    all_orgs = [
        {"org_id": "1", "domain": "acme.example.com"},
        {"org_id": "2", "domain": "beta.example.com"},
        {"org_id": "65", "domain": "trypropelai"},
        {"org_id": "780", "domain": "trypropelai"},
    ]
    sonic_db = _FakeSonicDB(
        customer_io_deliveries={"1": 30, "2": 90, "65": 999_999, "780": 999_999},
        all_orgs=all_orgs,
    )

    rows = compute_vendor_saas_slices(
        db_conn, sonic_db, None, None, PERIOD, org_ids_with_excluded,
        org_allocated_so_far_excl_vendor={
            "1": Decimal("500"), "2": Decimal("1500"), "65": Decimal("999999"), "780": Decimal("999999"),
        },
    )

    customer_io_rows = [r for r in rows if r.vendor_slice == "customer_io"]
    result_org_ids = {r.org_id for r in customer_io_rows}
    assert result_org_ids == {"1", "2"}, (
        "orgs 65/780 must never appear in a customer_io cost_fact row (R11/R5) -- "
        f"got {result_org_ids}"
    )
    org1 = next(r for r in customer_io_rows if r.org_id == "1")
    # Denominator must be 30+90=120, NOT inflated by 65/780's huge delivery counts.
    assert org1.amount_usd == Decimal("30.00")


# --------------------------------------------------------------------------
# C5 AC4 / ADR-0027 -- HubSpot spend-share denominator (and the Fathom/Notion
# pools) must exclude the two R5 orgs by DOMAIN, never a hardcoded numeric
# org_id, via compute_vendor_saas_slices (the one entry point with a live
# sonic_db connection).
# --------------------------------------------------------------------------

def test_ac4_r5_exclusion_is_domain_based_not_hardcoded_numeric_id():
    """An org whose sonic.organisation.domain is R5-excluded must be
    excluded from every vendor_saas slice -- including the HubSpot
    spend-share denominator -- even though its numeric org_id is NOT 65/780.
    This is the case ADR-0027 exists for: a hardcoded {"65", "780"} check
    would NOT catch this org on a differently-shaped Sonic instance (e.g. the
    dev host), silently reproducing the exact no-op ADR-0027 found."""
    from unittest.mock import patch

    org_ids = ["1", "2", "9"]  # org "9" carries an R5-excluded DOMAIN here
    all_orgs = [
        {"org_id": "1", "domain": "acme.example.com"},
        {"org_id": "2", "domain": "beta.example.com"},
        {"org_id": "9", "domain": "trypropelai"},  # R5-excluded by domain, not by numeric id
    ]
    sonic_db = _FakeSonicDB(
        meeting_to_org={"m1": "1", "m2": "2", "m9": "9"},
        org_to_notion_db={"1": "db1", "2": "db2", "9": "db9"},
        all_orgs=all_orgs,
    )
    fathom = _FakeFathomSource(words_by_meeting={"m1": 100, "m2": 300, "m9": 999_999})
    notion = _FakeNotionSource(words_by_db={"db1": 200, "db2": 200, "db9": 999_999})

    bills = {
        "fathom": ("computed", Decimal("96.00")),
        "notion": ("computed", Decimal("60.00")),
        "hubspot": ("computed", Decimal("890.00")),
        "customer_io": ("blocked", "no manual_bill_total entered for vendor_saas (customer_io) / 2026-07-01"),
    }
    with patch(
        "app.compute.manual_totals.resolve_category_total",
        lambda conn, cost_type, vendor_slice, period: bills[vendor_slice],
    ):
        rows = compute_vendor_saas_slices(
            object(), sonic_db, fathom, notion, PERIOD, org_ids,
            org_allocated_so_far_excl_vendor={
                "1": Decimal("500"), "2": Decimal("1500"), "9": Decimal("999999"),
            },
        )

    result_org_ids = {r.org_id for r in rows}
    assert result_org_ids == {"1", "2"}, (
        "org 9 has an R5-excluded DOMAIN and must never appear in cost_fact output, even "
        f"though its numeric org_id (9) is not 65/780 -- got {result_org_ids}"
    )
    org1_hubspot = next(r for r in rows if r.org_id == "1" and r.vendor_slice == "hubspot")
    # Denominator must be 500+1500=2000, NOT inflated by org 9's huge allocation.
    assert org1_hubspot.proxy_share == Decimal("0.250000")
    assert org1_hubspot.amount_usd == Decimal("222.50")


def test_ac7_period_threaded_through_compute_vendor_saas_slices_top_level_entry():
    """AC7 evidence at the top-level entry point (not just the resolve_*
    helpers directly): a real compute_vendor_saas_slices call must forward
    the run's resolved period to both vendor adapters."""
    from unittest.mock import patch

    sonic_db = _FakeSonicDB(meeting_to_org={"m1": "1"}, org_to_notion_db={"1": "db1"})
    fathom = _FakeFathomSource(words_by_meeting={"m1": 100})
    notion = _FakeNotionSource(words_by_db={"db1": 200})

    bills = {
        "fathom": ("computed", Decimal("96.00")),
        "notion": ("computed", Decimal("60.00")),
        "hubspot": ("blocked", "no bill"),
        "customer_io": ("blocked", "no bill"),
    }
    with patch(
        "app.compute.manual_totals.resolve_category_total",
        lambda conn, cost_type, vendor_slice, period: bills[vendor_slice],
    ):
        compute_vendor_saas_slices(
            object(), sonic_db, fathom, notion, PERIOD, ORGS,
            org_allocated_so_far_excl_vendor={o: None for o in ORGS},
        )

    assert fathom.received_periods == ["2026-07"]
    assert notion.received_periods == ["2026-07"]
