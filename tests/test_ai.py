from types import SimpleNamespace

from app.ai import commentary, validator
from app.analytics import metrics, pricing

FACTS = {
    "as_of": "2026-12-04",
    "policy_rate_pct": 28.0,
    "maturities": [{"label": "1 Aya Kadar", "rate": 30.01, "chg_1w_bp": -111.0, "spread_policy_bp": 201.0}],
    "bank_position": {"annual_cost_vs_market_mn_try": -36.5, "volume": 42000},
}


def test_parse_turkish_numbers():
    assert validator.parse_number("30,01") == 30.01
    assert validator.parse_number("42.000") == 42000
    assert validator.parse_number("42.000,5") == 42000.5
    assert validator.parse_number("−111") == -111


def test_grounded_text_passes_with_legit_transformations():
    text = ("2026-12-04 haftasında 1 aya kadar vadede faiz %30,01 oldu; 111 bp düştü "
            "(-1,11 puan). Politika %28,00, fark +201 bp. Yıllık etki -36,5 mn TL, "
            "bakiye 42.000 mn TL. Son 4 haftada ve 13 haftada...")
    rep = validator.validate(text, FACTS)
    assert rep["passed"], rep["ungrounded"]
    assert rep["numbers_checked"] >= 7


def test_hallucinated_number_is_caught():
    rep = validator.validate("1 aya kadar faiz %30,01; gelecek hafta %29,40 olması bekleniyor.", FACTS)
    assert not rep["passed"]
    assert [u["raw"] for u in rep["ungrounded"]] == ["29,40"]


def test_dates_and_section_numbers_ignored():
    rep = validator.validate("1. Özet\n4 Aralık 2026 itibarıyla 12.11.2026'dan beri %30,01.", FACTS)
    assert rep["passed"], rep["ungrounded"]


def _facts(weekly):
    snap = metrics.snapshot(weekly)
    book = {r["key"]: {"rate": r["rate"] + 0.1, "volume_mn": 1000} for r in snap["rows"] if r["key"] != "DEP_TOT"}
    return commentary.build_facts(snap, metrics.pass_through(weekly), metrics.anomalies(weekly),
                                  pricing.position(snap, book), "demo")


def test_rule_based_commentary_is_fully_grounded(weekly):
    res = commentary.generate(_facts(weekly), mode="rule")
    assert res["engine"] == "rule"
    assert res["validation"]["passed"], res["validation"]["ungrounded"]
    assert "sentetik" in res["text"]


class FakeClient:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        text = self.replies.pop(0)
        return SimpleNamespace(stop_reason="end_turn", model="fake-model",
                               content=[SimpleNamespace(type="text", text=text)])


def test_llm_repair_loop_fixes_hallucination():
    client = FakeClient(["Faiz %30,01, haftaya %25,00 olur.", "Faiz %30,01 oldu, 111 bp düştü."])
    res = commentary.llm_commentary(FACTS, client=client)
    assert res["validation"]["passed"] and res["validation"]["attempts"] == 2
    assert "25,00" in client.calls[1]["messages"][-1]["content"]
    assert client.calls[0]["model"] == "claude-opus-5-5"


def test_llm_unfixable_output_is_returned_flagged_not_hidden():
    client = FakeClient(["%99,99 uydurma", "%88,88 yine uydurma"])
    res = commentary.llm_commentary(FACTS, client=client)
    assert not res["validation"]["passed"]
    assert res["text"] == "%88,88 yine uydurma"


def test_llm_failure_falls_back_to_rule(weekly):
    class Broken:
        beta = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: (_ for _ in ()).throw(RuntimeError("down"))))
    res = commentary.generate(_facts(weekly), mode="llm", client=Broken())
    assert res["engine"] == "rule" and "down" in res["validation"]["fallback_reason"]
