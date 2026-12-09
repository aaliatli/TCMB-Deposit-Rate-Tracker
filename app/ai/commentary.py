from __future__ import annotations

import json
import logging

from app import config
from app.ai import validator

log = logging.getLogger("commentary")

SYSTEM_PROMPT = """Sen bir bankanın Hazine Bilanço Yönetimi ekibi için haftalık TL mevduat piyasası notu yazan bir analistsin.
Okuyucular mevduat fiyatlama kararı veren yöneticiler; kısa, net ve sayıya dayalı yaz.

Kurallar:
- YALNIZCA kullanıcı mesajındaki OLGULAR JSON'unda bulunan sayıları kullan. Yeni sayı hesaplama, tahmin etme, yuvarlama dışında dönüştürme yapma.
  (İzin verilen tek dönüşüm: baz puanı puana çevirmek, ör. -111 bp = -1,11 puan; ve işareti kelimeyle ifade etmek, ör. "111 bp düştü".)
- Oranları Türkçe biçimde yaz: %30,01. Değişim ve farkları baz puan (bp) olarak yaz.
- Olgularda olmayan bir şey hakkında (makro haberler, rakip bankalar, gelecek kararlar) yorum yapma.
- Aktarım katsayıları tarihsel tahmindir; bunu "tarihsel ortalamada" gibi ifadelerle belirt, kesinlik iddia etme.
- Fiyatlama önerisi verme; karar alıcıya seçenekleri ve etkilerini sayılarla göster.
- data_note alanı "sentetik" diyorsa notun başında verinin demo amaçlı sentetik olduğunu belirt.

Biçim (Markdown, en fazla ~250 kelime):
**Özet** — 2-3 cümle
**Vade bazında görünüm** — madde işaretleri
**Dikkat çeken hareketler** — anomali varsa, yoksa "Olağan dışı hareket yok."
**Fiyatlama pozisyonu** — bankanın piyasaya göre konumu ve maliyet etkisi
"""


def build_facts(snapshot: dict, pts: list, anomalies: list[dict], position: dict | None,
                data_source: str) -> dict:
    return {
        "data_note": "sentetik demo verisi" if data_source == "demo" else "TCMB EVDS",
        "as_of": snapshot["as_of"],
        "policy_rate_pct": snapshot["policy_rate"],
        "policy_chg_4w_bp": snapshot["policy_chg_4w_bp"],
        "maturities": [
            {k: r[k] for k in ("label", "rate", "chg_1w_bp", "chg_4w_bp", "chg_13w_bp",
                               "spread_policy_bp", "anomaly")}
            for r in snapshot["rows"]
        ],
        "pass_through_8w_historical": [
            {"label": p.label, "same_week": p.beta_impact, "cumulative_8w": p.beta_cum,
             "half_life_weeks": p.half_life_weeks}
            for p in pts
        ],
        "anomalies_last_26w": [
            {"label": a["label"], "date": a["date"], "chg_bp": a["chg_bp"], "zscore": a["zscore"]}
            for a in anomalies[:5]
        ],
        "bank_position": None if not position else {
            "bank_wavg_rate_pct": position["bank_wavg_rate"],
            "market_wavg_rate_same_mix_pct": position["market_wavg_rate_same_mix"],
            "annual_cost_vs_market_mn_try": position["annual_cost_vs_market_mn"],
            "by_maturity": [
                {"label": r["label"], "bank_rate": r["bank_rate"], "market_rate": r["market_rate"],
                 "gap_bp": r["gap_bp"], "annual_cost_vs_market_mn_try": r["annual_cost_vs_market_mn"]}
                for r in position["rows"]
            ],
        },
    }


def _fmt_pct(x: float) -> str:
    return f"%{x:.2f}".replace(".", ",")


def _fmt_num(x: float, nd: int = 1) -> str:
    return f"{x:+.{nd}f}".replace(".", ",")


def _fmt_bp(x: float | None) -> str:
    return "—" if x is None else f"{x:+.0f} bp"


def rule_based(facts: dict) -> str:
    rows = facts["maturities"]
    tot = next((r for r in rows if r["label"] == "Toplam"), rows[-1])
    lines = []
    if "sentetik" in facts["data_note"]:
        lines.append("_Not: Bu rapor sentetik demo verisiyle üretilmiştir._\n")
    lines.append("**Özet**")
    direction = "geriledi" if (tot["chg_4w_bp"] or 0) < 0 else "yükseldi"
    lines.append(
        f"{facts['as_of']} haftasında toplam TL mevduat faizi {_fmt_pct(tot['rate'])} oldu; "
        f"son 4 haftada {_fmt_bp(tot['chg_4w_bp'])} ile {direction}. "
        f"Politika göstergesi {_fmt_pct(facts['policy_rate_pct'])} "
        f"(4 haftalık değişim {_fmt_bp(facts['policy_chg_4w_bp'])})."
    )
    lines.append("\n**Vade bazında görünüm**")
    for r in rows:
        lines.append(f"- {r['label']}: {_fmt_pct(r['rate'])}, haftalık {_fmt_bp(r['chg_1w_bp'])}, "
                     f"politikaya göre fark {_fmt_bp(r['spread_policy_bp'])}")
    lines.append("\n**Dikkat çeken hareketler**")
    recent = [a for a in facts["anomalies_last_26w"] if a["date"] == facts["as_of"]]
    if recent:
        for a in recent:
            lines.append(f"- {a['label']}: haftalık {_fmt_bp(a['chg_bp'])} (z-skor {_fmt_num(a['zscore'], 2)})")
    else:
        lines.append("Olağan dışı hareket yok.")
    pos = facts.get("bank_position")
    if pos:
        lines.append("\n**Fiyatlama pozisyonu**")
        lines.append(f"Bankanın ağırlıklı ortalama mevduat maliyeti {_fmt_pct(pos['bank_wavg_rate_pct'])}, "
                     f"aynı vade dağılımında piyasa {_fmt_pct(pos['market_wavg_rate_same_mix_pct'])}. "
                     f"Piyasa ortalamasına göre yıllık faiz gideri farkı "
                     f"{_fmt_num(pos['annual_cost_vs_market_mn_try'])} mn TL.")
        for r in pos["by_maturity"]:
            lines.append(f"- {r['label']}: banka {_fmt_pct(r['bank_rate'])} / piyasa {_fmt_pct(r['market_rate'])} "
                         f"({_fmt_bp(r['gap_bp'])})")
    return "\n".join(lines)


def _llm_call(client, messages: list[dict]) -> tuple[str, str]:
    resp = client.beta.messages.create(
        model=config.LLM_MODEL,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        messages=messages,
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("Model isteği reddetti (refusal).")
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    if not text:
        raise RuntimeError(f"Boş yanıt (stop_reason={resp.stop_reason}).")
    return text, resp.model


def llm_commentary(facts: dict, client=None, max_repairs: int = 1) -> dict:
    import anthropic

    client = client or anthropic.Anthropic()
    facts_json = json.dumps(facts, ensure_ascii=False, indent=1)
    messages = [{"role": "user", "content": f"OLGULAR:\n```json\n{facts_json}\n```\n\nHaftalık notu yaz."}]

    text, model = _llm_call(client, messages)
    report = validator.validate(text, facts)
    attempts = 1
    while not report["passed"] and attempts <= max_repairs:
        bad = ", ".join(f"'{u['raw']}' (…{u['context']}…)" for u in report["ungrounded"][:10])
        messages += [
            {"role": "assistant", "content": text},
            {"role": "user", "content":
                "Otomatik doğrulama, notta OLGULAR'da karşılığı olmayan şu sayıları buldu: "
                f"{bad}. Bu sayıları ya olgulardaki doğru değerle değiştir ya da cümleden çıkar. "
                "Notun tamamını düzeltilmiş haliyle yeniden yaz."},
        ]
        text, model = _llm_call(client, messages)
        report = validator.validate(text, facts)
        attempts += 1
    report["attempts"] = attempts
    return {"engine": model, "text": text, "validation": report}


def generate(facts: dict, mode: str | None = None, client=None) -> dict:
    mode = mode or config.COMMENTARY_MODE
    if mode != "rule":
        try:
            return llm_commentary(facts, client=client)
        except Exception as exc:
            log.warning("LLM notu üretilemedi, kural tabanlı yedeğe geçiliyor: %s", exc)
            fallback_reason = (
                "Claude kimlik bilgisi bulunamadı (ant auth login ya da ANTHROPIC_API_KEY)"
                if "authentication" in str(exc).lower() else f"{type(exc).__name__}: {exc}")
    else:
        fallback_reason = "COMMENTARY_MODE=rule"
    text = rule_based(facts)
    report = validator.validate(text, facts)
    report["attempts"] = 1
    report["fallback_reason"] = fallback_reason
    return {"engine": "rule", "text": text, "validation": report}
