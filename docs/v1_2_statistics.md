# v1.2 ilk çalışma · Site İstatistikleri

13 Aralık 2026 tarihinde kullanıcı v1.1 için PythonAnywhere Web Reload işlemini tamamladığını bildirdi. Bu çalışma `5937ee2` sürümünden ayrıldı. Canlı sunucuda yeniden ölçüm yapılmadı.

## Değişiklikler

- Sekme bağlantıları seçilen bölümü sunucudan getirir. Sekme geçişi yeni bir sayfa isteği yapar. İlk açılışta yalnızca seçilen bölümün verileri hesaplanır. Varsayılan bölüm Kelime Analizi olarak kalır.
- Ziyaretçiler sekmesinde soru ve yanıt metinleri taranmaz. Genel sekmesi yalnızca bugünün ziyaretçi özetini kullanır. İstatistik görüntüleme ve filtreleme ziyaret sayımının dışında kalır.
- Genel sekmesinde bir kullanıcının soru veya yanıtı olup olmadığı ayrı varlık sorgularıyla belirlenir. İki oy toplamı tek sorguyla alınır. Yanıt sıralamasındaki yazar ve başlık bilgileri aynı sorguda gelir.
- Kelime Analizi ve Genel metinleri gruplar halinde okur. Genel sekmesi sözcük sıklıklarını hesaplamaz. Türkçe harf normalizasyonu korunur.
- Kaynaklar sekmesinde sıralama kimlikler üzerinden yapılır ve yalnızca seçilen sayfanın kaynak ayrıntıları yüklenir.

## Yerel karşılaştırma

Django test istemcisi, SQLite, aynı örnek veri ve oturum açmış kullanıcıyla çalıştırıldı. Örnekler 300 soru, 3.000 yanıt, 120 kaynak ve 10.405 ziyaret kaydı içeriyordu. Her bölümde ilk ısınma isteği hariç beş isteğin ortanca süresi ve son isteğin sorgu sayısı alındı. Sürelere tarayıcı ve ağ dahil değildir.

| Bölüm | Önceki sorgu | Yeni sorgu | Önceki süre (ms) | Yeni süre (ms) |
| --- | ---: | ---: | ---: | ---: |
| Ziyaretçiler | 34 | 9 | 72,0 | 5,3 |
| Kelime Analizi | 34 | 7 | 71,9 | 33,5 |
| Genel | 34 | 11 | 71,8 | 27,9 |
| Kullanıcılar | 34 | 7 | 72,3 | 3,0 |
| Sorular ve Yanıtlar | 34 | 7 | 73,8 | 3,0 |
| Beğeniler ve Kaydetmeler | 34 | 7 | 73,2 | 4,3 |
| Kaynaklar | 34 | 8 | 72,9 | 5,2 |

Yedi panelin metinleri güncel saat hariç aynı kaldı. Tarayıcıda sekmeler, filtreler, geri dönüş, Türkçe arama, kaynak sayfalaması ve 390 piksel genişlikte grafik kontrol edildi. Şema ve paket değişikliği yok.

İlgili 45 test geçti. Genel pakette 959 testin 945'i geçti, 13'ü atlandı. Önceki sürümde de görülen `test_complete_notes_do_not_need_the_python_fallback_reader` hatası devam ediyor.

```bash
python manage.py test core.test_statistics_tabs core.test_visitor_statistics core.test_word_statistics core.test_reference_entries core.tests.VisitorTrackingTests
```

Kelime Analizi ve Genel hâlâ tüm soru ve yanıt metinlerini tarar. Kaynak kullanımı için yanıt metinleri taranır. Bu bölümlerde ek iyileştirme için canlı veri hacmiyle uyumlu ayrı bir ölçüm gerekir.
