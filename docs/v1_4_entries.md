# v1.4 · Tek entry bağlantıları ve mobil görünüm

Başlık sayfasının sıralaması, filtreleri ve sayfa başına 10 entry düzeni korunur. Tek entry bağlantısında diğer yanıtlar ilk istekte hazırlanmaz. “Tüm yanıtları göster” aynı adresi `X-Entry-Section: replies` ve `X-Requested-With: XMLHttpRequest` başlıklarıyla çağırır. Sunucu başlık ve entry eşleşmesini tekrar kontrol eder. Kişiye özel işlemler içerdiği için hem sayfa hem de ek yanıtlar `no-store` kullanır.

- Diğer yanıtların tamamı ilk tıklamada tek seferde gelir. Çok uzun başlıklarda bu adım bekletebilir. Kapatıp açınca mevcut içerik korunur. Yeni yanıtlar için sayfa yenilenir.
- Bağlantı hatası veya beklenmeyen tam sayfa yanıtı yeniden denemeye izin verir. Açık editör ve taslak korunur.
- Matematik kütüphanesi yalnızca formül işareti veya MathML bulunduğunda yüklenir. Diyagram betiği editör veya diyagram bulunan sayfalarda yüklenir. Sonradan eklenen içerik de kontrol edilir.
- Geniş tablolar ve kod blokları kendi alanında kayar. Görseller kart sınırında kalır. Astra 6-3 mevcut temaların yanında isteğe bağlıdır.

## Yerel karşılaştırma

Aynı sentetik başlığa ait 80 entry, giriş yapmış üye, 360 piksel genişlikte Chromium. Boyutlar ana HTML belgesinin sıkıştırma sonrası açılmış halidir. Ek kaynaklar ve düğmeye basıldığında getirilen içerik dahil değildir.

| Tek entry ilk açılışı | v1.3 | v1.4 |
| --- | ---: | ---: |
| HTML (bayt) | 846.633 | 187.695 |
| DOM elemanı | 6.017 | 1.335 |
| LCP (ms) | 424 | 180 |
| CLS | 0 | 0 |
| Düğme denemesinde gözlenen en uzun olay süresi (ms) | 40 | 40 |

Tek yerel çalıştırmanın süreleri ağ ve önbellek koşullarına duyarlıdır. Olay süresi, yanıtların indirilme süresini veya gerçek ziyaretçilerin INP değerini ölçmez.

## Kontroller

- Django ve SQLite üzerinde 978 testten 965'i geçti. Atlanan 13 eşzamanlılık testi dahil MySQL 8.0.46 üzerinde seçili 148 test geçti. Mevcut `Question.slug` için `mysql.W003` uyarısı devam ediyor. PDF testlerinde [yerel proje fontları](v1_2_pages.md) kullanıldı.
- Chromium'da ana sayfa, başlık, tek entry, paylaşım, taslağın korunması, hata sonrası tekrar deneme, profil, yedi istatistik sekmesi, diyagram editörü ve matematik gösterimi denendi. Astra 6-3 ve Gece Modu kaydedildi. Uzun metin ve tablo örnekleri 320, 390 ve 768 pikselde test edildi.
- Şema değişikliği yok. Yayında yeni betikler ve güncellenmiş CSS dosyaları web uygulamasıyla birlikte sunulmalı. Statik dosyalar `STATIC_ROOT` üzerinden sunuluyorsa reload öncesi `python manage.py collectstatic --noinput` çalıştırılmalı. Yayın sonrası tek entry ve başlık bağlantıları ayrı kontrol edilmeli.
