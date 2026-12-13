# v1.5 · Arama, sohbet ve Yakamoz

## Arama

Başlık ve entry sonuçları HTML ve JSON yollarında aynı filtreleri kullanır. Önce tür, kimlik ve oluşturulma tarihi seçilir. Veritabanı bunları eskiden yeniye sıralar. Aynı zamana denk gelen başlıklar entry’lerden önce gelir. Aynı tür içinde kimlik sıralaması sayfalar arası kaymayı önler. Django yalnızca seçili sayfadaki nesneleri kullanıcı ve başlık bilgileriyle topluca getirir. HTML sayfasında 15 içerik ve ayrı listede en fazla 10 kullanıcı gösterilir.

Tarih aralığı İstanbul saatine göre ilk günün başlangıcından son günü takip eden gece yarısına kadar hesaplanır. Arama planı incelenirken SQLite tarih aralıklarında mevcut oluşturulma tarihi indekslerini kullandı. Metnin herhangi bir yerinde eşleşme arayan sorgular hâlâ tarama yapabilir. Yeni indeks eklenmedi.

Üst çubukta 20 öneri için bir fazla satır istenir. Sonraki sayfa olup olmadığı bu satırdan anlaşılır. Toplam sayıyı kullanan eski istemciler için normal yanıt korunur. Öneri ve ek sonuç uçlarında bir istekte en çok 100 kayıt istenebilir. Kullanıcı yazmayı sürdürürse veya kutuyu kapatırsa eski istek iptal edilir. Arama sonuçlarındaki ok doğrudan ilgili entry’ye gider. Gelişmiş aramada tek pencere kullanılır.

## Arka plan

- Görünür sekmede üst çubuk 15 saniye, açık sohbet 5 saniye aralıkla yenilenir. Gizli sekmede sohbet kontrolü durur. Sekmeye dönünce açık panel yeni mesajları ister. Sohbet taslağı korunur.
- Uyumlu tarayıcılarda aynı hesabın sekmeleri üst çubuk sayılarını BroadcastChannel ile paylaşır. Web Locks desteklendiğinde aynı anda yapılan istekler de birleştirilir. Destek yoksa tek sekme davranışı korunur. Mesaj metinleri paylaşılmaz.
- Okunma zamanı geriye gitmez. Yeni mesaj yokken her sorguda aynı profil satırı yazılmaz. Sohbet geçmişi kişiye özel olduğu için önbelleğe alınmaz.

## Yerel karşılaştırma

v1.4 (`bb98f2c`) ve v1.5 aynı örnek verilerle, 300 başlık ve 3.070 entry içeren SQLite kopyasında ölçüldü. Üye oturumunda bir ısınma isteğinden sonra yedi Django test istemcisi isteğinin ortancası alındı. Sorgular ayrı bir istekte sayıldı. Ağ ve tarayıcı süresi dahil değildir.

| İstek | v1.4 | v1.5 | SQL sorguları |
| --- | ---: | ---: | ---: |
| Tüm sonuçlar, ilk sayfa | 21,03 ms | 4,02 ms | 22 → 8 |
| “bilgi”, üçüncü sayfa | 22,17 ms | 5,05 ms | 38 → 9 |
| Ek sonuçlar, 150 kayıt sonrası | 17,50 ms | 1,19 ms | 19 → 5 |
| Üst çubukta “konu” önerileri | 1,21 ms | 0,69 ms | 5 → 4 |
| Yeni mesaj gelmeyen açık sohbet | 1,52 ms | 0,98 ms | 6 → 5 |
| Tek sekmede üst çubuk sayacı, önbellek hazır | 0,63 ms | 0,63 ms | 4 → 4 |

## Tema ve yazı tipleri

Yakamoz, koyu deniz mavisi üzerine kırık beyaz metin, turkuaz bağlantılar ve kayısı rengi ikincil düğmelerle Gelasio kullanır. Mevcut profiller ve varsayılan tema değişmez.

Kataloğa 21 aile eklendi. Google Fonts üzerinden dönen dosyalarda Latin harfleri, rakamlar ve ÇĞİÖŞÜçğıöşü karakterlerinin eşlemeleri fontTools ile denetlendi. Seçilen yazı tipi mevcut Google Fonts altyapısıyla yüklenir. Tüm katalog indirilmez.

- Serif grubunda Aleo, Besley, Gelasio, Kreon ve Yrsa
- Sans grubunda Bricolage Grotesque, Commissioner, Fira Sans, Instrument Sans, Onest, Plus Jakarta Sans ve Red Hat Text
- Eş aralıklı yazı tiplerinde Cousine, Fira Mono, Red Hat Mono ve Victor Mono
- Başlık grubunda Comfortaa, DM Serif Text ve Yeseva One
- El yazısı grubunda Caveat Brush ve Mali

## Doğrulama ve yayın

- SQLite üzerinde 990 testten 977'si geçti. Atlanan 13 eşzamanlılık testi dahil MySQL 8.0.46 üzerinde 196 test geçti. Önceden bilinen `Question.slug` uzunluğu uyarısı `mysql.W003` devam ediyor. JavaScript paketinde 63 test geçti.
- Chromium’da arama sonuçları 320, 390, 768 ve 1280 piksel genişlikte denendi. Gelişmiş arama, daha fazla sonuç, klavye seçimi, taslak, görünürlük geçişi ve tema kaydı kontrol edildi.
- Migration ve yeni uygulama bağımlılığı yok. PythonAnywhere'de ana dal güncellendikten sonra `manage.py check --deploy`, `manage.py collectstatic --noinput` ve Web Reload gerekir. Canlı sonuçlar ayrıca ölçülmelidir.
