# v1.6 · Okuma performansı ve Kehribar

## Sayfa açılışı

- Ana sayfada ve giriş yapılmadan açılan başlık ve tek entry sayfalarında kullanılmayan yanıt editörü betiği ve yardımcı pencereler kaldırıldı. Başlıkların sol menü betiği ilgili sayfalarda, taslak önizleme betiği üye oturumunda yüklenir.
- Üst çubukta mevcut küçük logo dosyaları ekran yoğunluğuna göre seçilir. Paylaşılan oy ve kaydetme betiğinin sürüm parametresi sayfalar arasında aynı tutulur. Kullanıcı bir web yazı tipi seçtiğinde tarayıcı stil bağlantısını doğrudan HTML'de görür.
- Yayınlanmış diyagramların temel görünümü ortak CSS'te kalır. Diyagram bulunan içerik, doğrudan düzenleme bağlantısı veya Diyagram düğmesi ilk kez kullanıldığında düzenleyici modülü, pencereler ve ek stiller birlikte yüklenir. İlk açılışta ağ beklemesi olabilir. Aynı sayfadaki sonraki kullanımlar yüklenmiş dosyaları paylaşır.
- Editördeki @ ve # önerileri görünür ekran alanına göre yerleşir. Önceki sorgunun gecikmiş yanıtı yeni seçimi veya kapatılmış menüyü değiştirmez.
- Kehribar, Besley ile sıcak kâğıt, bakır ve zeytin tonlarını kullanan isteğe bağlı bir temadır. Varsayılanlar ve mevcut profiller korunur.

## Tek entry ve başlık

Başlık sayfasındaki 10'lu sayfalama, filtreler ve sıralama korunur. Tek entry bağlantısında “Tüm yanıtları göster” ilk 20 yanıtı getirir. Kalanlar 300'erli gruplarla otomatik gelir. Gizlendiğinde devam eden istek tamamlanır, yeni istek açılana kadar bekler. Hata sonrası yeniden deneme yüklenen kartları korur. Kelime sayısı ilgili menü açıldığında hesaplanır.

İlk istekte `X-Entry-Cursor: start`, sonraki isteklerde `X-Entry-Next` başlığındaki imzalı değer kullanılır. Konum, odak entry'ye bağlıdır ve zaman ile kimlik sırasını izler. Önceki kart silinse bile devam edilebilir. Eski istemciler konum başlığı olmadan tüm listeyi alır. Yanıtlar kişiye özeldir, önbelleğe alınmaz.

## Ölçüm ve doğrulama

Canlı v1.5'te misafir olarak 390 ve 1280 pikselde ana sayfa, başlık ve tek entry incelendi. Her sayfada diyagram CSS'i ve yanıt editörü betiği indiriliyordu. Aşağıdaki karşılaştırma yerel Chromium'da v1.5 (`d1067cd`) ve v1.6 arasında, aynı SQLite verisiyle yapıldı. 390 piksel, 300 entry'li başlıkta tek entry bağlantısı, misafir oturumu, sürüm başına beş açılışın ortancası. İki sürümde de odak dışındaki 299 farklı kartın geldiği doğrulandı.

| Ölçüm | v1.5 | v1.6 |
| --- | ---: | ---: |
| İlk belgenin ve aynı kaynaktaki kaynakların açılmış boyutu | 508.115 bayt | 283.806 bayt |
| İlk açılıştaki istek sayısı | 24 | 20 |
| İlk DOM elemanı sayısı | 1.068 | 537 |
| LCP | 324 ms | 320 ms |
| CLS | 0 | 0 |
| Tıklamadan ilk yanıtın DOM'a eklenmesine | 350 ms | 66 ms |
| Tıklamadan son yanıtın DOM'a eklenmesine | 354 ms | 364 ms |

Boyutlar sıkıştırılmış ağ aktarımını ölçmez. LCP değişimi küçük ve gürültüye açık. 60'lık devam grupları altı istek gerektirdiği için 300 seçildi. Tam liste süresinde kazanç görülmedi. Ek ağ gidiş dönüşü canlıda süreyi artırabilir. Yayın sonrası aynı sayfalar yeniden ölçülmeli.

- SQLite üzerinde 998 testin 985'i geçti. Atlanan 13 eşzamanlılık testi dahil 165 test MySQL 8.0.46 üzerinde geçti. Mevcut Question.slug uzunluğu uyarısı mysql.W003 devam ediyor.
- Node üzerinde 65 test geçti. Django sistem kontrolü ve migration denetimi temiz.
- Chromium'da 320, 390, 768 ve 1280 pikselde ilgili akışlar denendi. Diyagram ekleme ve görüntüleme, son gruptaki formül, taslak, kelime sayısı, öneri seçimi ve temanın kaydı kontrol edildi. Fiziksel mobil klavye ölçümü yapılmadı.

## Yayın

Yeni bağımlılık veya migration yok. PythonAnywhere'de kod güncellendikten sonra `manage.py check --deploy`, `manage.py collectstatic --noinput` ve Web Reload uygulanır. Yeni `static/html/diagram_modals.html` dosyası dahil statik dosyalar aynı alan adından sunulmalı. Yayın sonrasında hem misafir hem de üye akışları kontrol edilmeli.
