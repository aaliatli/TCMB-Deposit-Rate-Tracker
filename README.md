# TCMB Mevduat Faiz İzleme

Hazine Bilanço Yönetimi için **TL mevduat faizi karar destek sistemi**. TCMB EVDS'ten
vade bazında mevduat faizlerini ve politika göstergesini çeker, kalite kontrolünden
geçirir, faiz aktarımını tahmin eder, bankanın kendi fiyatlama pozisyonunu piyasayla
karşılaştırır ve Claude ile **sayısal olarak doğrulanmış** haftalık not üretir.

> Fiyatlama önerisi vermez. Karar alan kişiye seçenekleri ve etkilerini sayılarla gösterir.

![dashboard](docs/dashboard.jpg)

---

## Hangi soruya cevap veriyor?

Mevduat fiyatlamasından sorumlu bir yöneticinin her hafta sorduğu sorular:

| Soru | Panelde nerede |
|---|---|
| Piyasa bu hafta ne yaptı, hangi vadede? | Vade özeti, getiri eğrisi |
| Olağan dışı bir hareket var mı? | Anomali tablosu (z-skor) |
| Politika faizi değişimi mevduata ne kadar ve ne hızla yansıyor? | Aktarım (pass-through) analizi |
| Biz piyasanın neresindeyiz, bunun yıllık maliyeti ne? | Fiyatlama pozisyonu |
| Politika faizi X bp değişirse piyasayı takip etmek bize kaça mal olur? | Senaryo analizi |
| Bunu yönetime kısa bir notla nasıl anlatırım? | Yapay zeka notu + doğrulama |

## Mimari

```mermaid
flowchart LR
    EVDS[TCMB EVDS API] -->|evds_client| Q[quality.validate]
    DEMO[Sentetik demo kaynak] --> Q
    Q -->|UPSERT, idempotent| DB[(SQLite<br/>observations<br/>ingest_runs<br/>bank_pricing<br/>commentaries)]
    DB --> A[analytics<br/>metrics · pricing]
    A --> F[build_facts<br/>olgu JSON]
    F --> LLM[Claude]
    LLM --> V{validator<br/>sayısal dayanak}
    V -->|dayanaksız sayı| LLM
    V --> API
    A --> API[FastAPI]
    API --> UI[Dashboard]
```

| Katman | Klasör | Sorumluluk | Kural |
|---|---|---|---|
| Veri hattı | `app/pipeline/` | Çek → doğrula → yükle → çalışmayı kaydet | Tek yazma yolu |
| Depolama | `app/db.py` | Uzun format seri tablosu, çalışma logu | Yeni seri = şema değişikliği yok |
| Analitik | `app/analytics/` | Spread, eğri, aktarım, anomali, fiyatlama | Saf fonksiyon, I/O yok |
| Yapay zeka | `app/ai/` | Olgu seti → Claude notu → doğrulama | Model yalnızca olgulardaki sayıları kullanabilir |
| Servis | `app/api/` | HTTP + orkestrasyon | İş mantığı içermez |
| Arayüz | `web/` | Dashboard | Yalnızca API'yi tüketir |

### Önemli tasarım kararları

- **Kaynaktan bağımsız seri anahtarları.** Analitik `DEP_3M` gibi iç anahtarlar kullanır;
  EVDS kodu sadece `config.py`'de. Kaynak değişirse (ör. kurum içi DWH) üst katmanlar etkilenmez.
- **İdempotent yükleme ve revizyon takibi.** Aynı haftayı tekrar çekmek kopya üretmez;
  revize edilen değerler güncellenir ve `revisions` sayacı artar. `--incremental` son
  8 haftayı yeniden çekerek geç gelen revizyonları yakalar.
- **İleriye bakma yanlılığı yok.** Günlük politika faizi, haftalık mevduat tarihine
  `asof` ile hizalanır: o gün bilinmeyen bir değer o haftaya girmez (testli).
- **Anomali referansı şoku içermez.** Son haftanın z-skoru, o hafta hariç önceki 26 haftaya
  göre hesaplanır; aksi halde büyük şok kendi standart sapmasını şişirip kendini gizler.
- **Kalite iki seviyeli.** `error` satırı reddeder (aralık dışı, bilinmeyen seri),
  `warning` yükler ama raporlar (sıçrama, boşluk, bayat veri, eksik seri). Her rapor
  `ingest_runs` tablosunda saklanır ve arayüzde görünür.

## Yapay zeka çıktısının doğrulanması

LLM'e serbest veri vermek yerine analitik katmanın ürettiği **olgu JSON'u** verilir ve
yalnızca oradaki sayıları kullanması istenir. Ardından `app/ai/validator.py`:

1. Metindeki tüm sayıları çıkarır (Türkçe biçim: `%30,01`, `42.000`, `−111`),
2. Tarihleri ve madde numaralarını ayıklar,
3. Her sayıyı olgu setine karşı eşleştirir; meşru dönüşümlere izin verir
   (111 bp = 1,11 puan, "111 bp düştü" = −111),
4. Eşleşmeyen sayı varsa listeyi modele geri gönderir ve **bir kez düzeltme** ister,
5. Hâlâ geçmiyorsa notu gizlemez; dayanaksız sayıları **işaretli** gösterir ve
   "insan incelemesi gerekli" der.

Claude erişimi yoksa aynı olgulardan kural tabanlı not üretilir; o da aynı doğrulayıcıdan geçer.
Bu davranışın tamamı sahte bir istemciyle test edilmiştir (`tests/test_ai.py`).

## Faiz aktarımı modeli

Dağıtılmış gecikmeli OLS, son 156 hafta:

```
Δmevduat_t = a + Σ_{j=0..8} b_j · Δpolitika_{t−j} + e_t
```

- `b_0`: aynı hafta aktarım, `Σ b_j`: 8 haftalık kümülatif aktarım (1,00 = tam aktarım)
- Yarılanma: kümülatif aktarımın yarısına ulaşılan hafta
- Senaryo analizi bu profili kullanır: `beklenen piyasa değişimi = Σ_{j≤h} b_j × şok`

Tahminci, bilinen katsayılarla üretilmiş veride doğru değerleri geri buluyor (testli).
Sınırlamalar: doğrusal ve simetrik varsayım (artış/indirim aktarımı farklı olabilir),
rejim değişikliklerine duyarlı. Asimetrik model doğal bir sonraki adım.

## Kurulum ve çalıştırma

Python 3.11+ gerekir.

```powershell
py -m pip install -r requirements.txt
```

```powershell
py -m app.pipeline.ingest --source demo
```

```powershell
py -m uvicorn app.api.main:app --port 8000
```

Tarayıcıda `http://localhost:8000` açılır. API dokümantasyonu: `http://localhost:8000/docs`.

### Gerçek TCMB verisiyle

1. evds3.tcmb.gov.tr üzerinden üye olup **Profilim → API Key** ile anahtar alın.
2. `.env.example` dosyasını `.env` olarak kopyalayıp `EVDS_API_KEY` alanını doldurun.
3. Çalıştırın:

```powershell
py -m app.pipeline.ingest --source evds --start 2023-01-01
```

> Seri kodları (`TP.TRY.MT01…06`, `TP.APIFON4`) `app/config.py` içindedir; ilk kullanımda
> EVDS seri ağacından doğrulanmalıdır. Kodlar yanlışsa kalite raporu `missing_series`
> uyarısı verir.

### Claude ile not üretimi

```powershell
ant auth login
```

ya da `.env` içinde `ANTHROPIC_API_KEY`. Kimlik bilgisi yoksa sistem otomatik olarak
kural tabanlı nota geçer ve bunun nedenini arayüzde gösterir. Model: `claude-opus-5-5`
(`LLM_MODEL` ile değiştirilebilir).

### Testler

```powershell
py -m pytest -q
```

23 test: veri kalitesi, idempotent yükleme, EVDS yanıt çözümleme ve anahtarın URL'e
sızmaması, ileriye bakma yanlılığı, aktarım tahmincisinin doğruluğu, z-skor,
fiyatlama/senaryo aritmetiği, doğrulayıcı (Türkçe sayı biçimleri, halüsinasyon yakalama),
LLM düzeltme döngüsü ve API uç noktaları.

## API

| Uç nokta | Açıklama |
|---|---|
| `GET /api/overview` | Son hafta özeti, veri kaynağı, son çalışma |
| `GET /api/history?weeks=52` | Zaman serileri |
| `GET /api/curve` | Getiri eğrisi (bugün, −4, −13, −52 hafta) |
| `GET /api/pass-through` | Vade bazında aktarım katsayıları |
| `GET /api/anomalies` | Son 26 haftadaki anomaliler |
| `GET/PUT /api/pricing` | Banka kotasyonları ve bakiyeleri, piyasaya göre pozisyon |
| `GET /api/scenario?shock_bp=-100&horizon_weeks=8` | Politika şoku senaryosu |
| `POST /api/commentary?mode=llm\|rule` | Haftalık not üret ve doğrula |
| `GET /api/runs` | Veri hattı çalışmaları ve kalite raporları |
| `POST /api/ingest?source=demo\|evds` | Artımlı veri güncelleme |

## Proje yapısı

```
app/
  config.py              seri tanımları, ortam değişkenleri
  db.py                  SQLite şeması, upsert, çalışma logu
  pipeline/
    evds_client.py       EVDS istemcisi (yeniden deneme, hata sınıflandırma)
    demo_source.py       deterministik sentetik veri
    quality.py           veri kalite kontrolleri
    ingest.py            CLI + orkestrasyon
  analytics/
    metrics.py           özet, eğri, aktarım, anomali
    pricing.py           pozisyon ve senaryo
  ai/
    commentary.py        olgu seti, Claude çağrısı, düzeltme döngüsü, kural tabanlı yedek
    validator.py         sayısal dayanak doğrulayıcı
  api/main.py            FastAPI
web/                     dashboard (HTML/CSS/JS, Chart.js)
tests/                   pytest
```

## Demo verisi hakkında

`--source demo` ile gelen seriler **gerçek değildir**. Kademeli bir politika patikası ve
vadeye göre farklı hız/primle kısmi aktarım varsayan basit bir modelle üretilir
(`app/pipeline/demo_source.py`). Arayüz bu durumda "DEMO · sentetik veri" etiketini
gösterir; Claude notu da bunu belirtmek zorundadır.

## Sonraki adımlar

- Asimetrik aktarım (artış/indirim ayrı katsayı) ve rejim kırılması testi
- Kurum içi mevduat bakiyesi ve kanal verisiyle hacim-faiz esnekliği tahmini
- Zamanlanmış artımlı çalışma ve uyarı (anomali olduğunda bildirim)
- Rakip banka kotasyonlarıyla (kamuya açık vitrin faizleri) karşılaştırma
