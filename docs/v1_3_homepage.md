# v1.3 · Ana sayfa performansı

## Bulgular

13 Aralık 2026 tarihinde v1.2 (`73bffce`) üzerinde üç misafir isteği ölçüldü. Ziyaret kaydını tetiklememek için `DNT: 1` gönderildi. Her sayfada 20 kart vardı.

| İstek | Uygulama (ms) | SQL çalıştırma (ms) | Diğer süre (ms) | SQL sayısı |
| --- | ---: | ---: | ---: | ---: |
| 1 | 618,4 | 116,0 | 502,4 | 8 |
| 2 | 976,4 | 105,7 | 870,7 | 10 |
| 3 | 231,3 | 48,7 | 182,6 | 9 |

Daha önce görülen 3.101,6 ms uygulama süresi bu ölçümlerde tekrarlanmadı. Eski `python` metriği, toplam süreden SQL çalıştırma süresini çıkarır. İşlemcide geçen sürenin yanı sıra beklemeleri ve sorgu sonuçlarının yüklenmesini de içerebilir. Bu nedenle tek bir canlı ölçüm gecikmenin nedenini kesin olarak göstermiyor.

Yerel profilde önbellek boşken 20 kartı hazırlamak ortanca 16,30 ms sürdü. Bunun 12,46 ms'si `safe_markdownify` içinde geçti. Ana sayfa son 500 entry içinden 20 tanesini rastgele seçiyor. Önceki sürümde 300 kayıtlık ortak önbelleğe 500 kart birden sığmıyordu. Sık kullanılan kartlar da 120 saniyede bir yeniden işleniyordu.

## Yerel karşılaştırma

Aynı yerel SQLite kopyası, Django test istemcisi, DEBUG kapalı, aynı rastgele seçimler ve tek uygulama süreci kullanıldı. Örnek havuzda Türkçe düz metinler, uzun yazılar, bağlantılar, kaynaklar, matematik, kullanıcı ve entry referansları vardı. Her koşulda ilk istek süre ortancasının dışında tutuldu. Süreler sunucudaki sayfa üretimini kapsar.

| Deneme | v1.2 (ms) | v1.3 (ms) |
| --- | ---: | ---: |
| Misafir, her istekte önbellek boş, 21 istek | 26,53 | 24,01 |
| Misafir, aynı 20 kart hazır, 21 istek | 9,37 | 9,31 |
| Misafir, 100 ardışık rastgele seçim | 18,34 | 11,64 |
| Üye, her istekte önbellek boş, 21 istek | 30,45 | 29,38 |
| Üye, aynı 20 kart hazır, 21 istek | 13,23 | 13,90 |

100 rastgele istekte toplam 2.000 karttan yeniden üretilenler 1.083'ten 495'e düştü. Kart hazırlama süresinin ortancası 8,67 ms'den 2,41 ms'ye indi. Aynı kartlar hazırken anlamlı bir hız artışı görülmedi. Üye ölçümünde 0,67 ms artış vardı. Canlı kazanç, isteklerin süreçlere dağılımına ve sıklığına bağlı.

## Davranış ve sınırlar

- Rastgele seçim, sayfa başına 20 kart, sol menü, oylar, kaydetme, yetkiler ve ziyaret ölçümü korunur. Yalnızca herkese açık kart gövdesi saklanır. Tam sayfalar önbelleğe alınmaz.
- Her uygulama sürecinde en fazla 600 kartlık ayrı bir bellek önbelleği bulunur. 16 KiB üzerindeki HTML gösterilir ama saklanmaz. Saklanan gövdelerin toplam üst sınırı süreç başına yaklaşık 9,4 MiB'dir. Python nesneleri ve anahtarlar ek bellek kullanır.
- Anahtar, entry kimliği, güncelleme zamanı ve metin özetini içerir. İşaretçi içerebilen kartlarda eski 120 saniyelik süre korunur. Diğerleri en fazla bir saat tutulur. Entry metni değiştiğinde süre dolmadan yeni anahtar kullanılır.
- Markdown ve HTML temizleme adımları korunur. Metinde karşılığı olmayan bağlantı, görsel ve biçimlendirme işaretleri için bazı taramalar atlanır.
- Eski ve yeni sürümde aynı seçimlerle üretilen 20 üye ve 20 misafir sayfası CSRF değerleri dışında birebir eşleşti. Chromium'da 1280 ve 390 piksel genişliklerde kartlar, uzun entry açma ve kapama, giriş, soru, tek entry, profil ve yedi istatistik sekmesi sınandı.
- SQLite'ta 970 testin 957'si geçti. Atlanan 13 satır kilidi testi dahil MySQL 8.0.46 üzerinde 132 test geçti. Önceden bilinen `Question.slug` için `mysql.W003` uyarısı sürüyor. JavaScript paketindeki 58 test geçti. PDF testleri için [v1.2'deki yerel font ayarları](v1_2_pages.md) kullanıldı.

## Yayın sonrasında ölçüm

Şema ve statik dosya değişikliği yok. v1.3 yüklendikten ve web uygulaması yeniden başlatıldıktan sonra ilk açılış ile sonraki istekleri ayrı değerlendir. Tarayıcının Network bölümünde ana belge yanıtının `Server-Timing` başlığına bakılabilir.

| Alan | Kapsam |
| --- | --- |
| `home-data` | Liste seçimi, sürüm bilgileri ve kullanıcı etkileşimleri |
| `home-cards` | Önbellek ve kartların HTML hazırlığı. Açıklama yeniden üretilen kart sayısını verir |
| `home-template` | Şablon üretimi ve bu sırada çalışan sorgular |
| `home-cpu` | Görünümün çalıştığı iş parçacığındaki CPU süresi |

İlk üç değer ana görünümde geçen ardışık sürelerdir. `home-cpu` ve `db` bunlarla örtüşür, toplama eklenmemelidir. Süreler milisaniye cinsindendir. Uygulama süresi CPU süresinden çok büyükse kart maliyetine ek olarak bekleme süreleri incelenmelidir.
