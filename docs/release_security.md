# V1 güvenlik geçişi

Bu sürümün canlıya geçişi ayrı bir işlemdir. V1 için GitHub main commit'i
`53e2f63`, önceki üç yerel performans değişikliğiyle birlikte `c7b46ef`.
Yerel etiketler `v1-20261212` ve `v1-local-20261212`. PythonAnywhere'de
kullanılacak geri dönüş commit'ini ayrıca sunucuda kaydedin.

## Güncelleme öncesinde

1. Web uygulaması ve PDF görevi için mevcut kod sürümünü, sanal ortamı ve
   ortam değişkenlerinin kaynağını kaydedin. MySQL ve media yedeklerinin
   okunabildiğini doğrulayın. Git yedeği bunları içermez.
2. Git takibinden çıkan `.env` güncelleme sırasında çalışma dizininden
   kalkabilir. Önce sunucudaki dosyayı proje dışına yalnızca sahibi
   okuyabilecek şekilde yedekleyin. Örneğin Bash üzerinde

   ```bash
   cd ~/hafifAyaklar
   umask 077
   backup=$(mktemp -d "$HOME/hafif-v1.XXXXXXXX")
   git rev-parse HEAD > "$backup/commit"
   if test -f .env; then cp .env "$backup/.env" && chmod 600 "$backup/.env"; fi
   printf '%s\n' "$backup"
   ```

3. Hem web hem de görev sürecinin okuduğu güvenli ayarlarda
   `DJANGO_ENV=production`, güçlü ve kalıcı bir `DJANGO_SECRET_KEY`
   (en az 50 karakter), gerçek `DATABASE_URL` ve gerekli diğer ayarları
   doğrulayın. Güncelleme sonrasında gerekirse yedeklenen yapılandırmayı
   geri yerleştirin. Anahtar değişimi oturumları kapatabilir. Eski Git
   geçmişine girmiş gerçek anahtarlar varsa yenileyin. Örneği canlıda kullanmayın.
4. [Django 5.2 veritabanı koşullarını](https://docs.djangoproject.com/en/5.2/ref/databases/)
   doğrulayın. MySQL en az 8.0.11 olmalı. Ayrı bir sanal ortamda projenin
   requirements.txt dosyasını ve uyumlu MySQL sürücüsünü kurun. Önceki
   sanal ortamı geri dönüş için saklayın. Yeni ortamda önce
   `python manage.py check --deploy` ve `python manage.py migrate --plan`
   çalıştırın. Bağlantının beklenen MySQL veritabanına gittiğini doğrulayın.
5. [Giriş sınırının ayarlarını](login_rate_limit.md) doğrulayın. PythonAnywhere
   [X-Real-IP bilgisini sağlar](https://help.pythonanywhere.com/pages/WebAppClientIPAddresses/).
   Cloudflare kullanımı doğrulanmadan ona güvenmeyin. Doğrulama bitince
   `LOGIN_RATE_LIMIT_PROXY_VERIFIED=True` ile korumayı açın ve günlük sayaç
   temizliğini ayarlayın. Öncesinde core.W010 uyarısı beklenir.
6. Yedekler ve kontroller tamamlanınca `migrate`, `collectstatic --noinput`
   ve `check --deploy` çalıştırın. Web ve PDF görevini yeni ortamla yeniden
   başlatın. İki ayrı ağdan normal giriş, Kenarda, dosya ve PDF akışlarını
   deneyin. Yeni yüklemelerde izin verilen dosya türleri core/validators.py
   içindedir. Mevcut dosyalar değişmez. Medyayı tercihen ayrı bir alan
   adından ve uygun Content-Type ile sunun.

## Geri dönüş

Sunucuda kaydedilen commit'i ayrı bir dizinde açın. Web ve PDF görevini
önceki sanal ortam, kod ve özel ayarlarla tekrar başlatın. Önceki statik
dosyaları yeniden toplayıp giriş ve yazı akışlarını kontrol edin. 0071 yalnızca
yeni sayaç tablosu ekler. Eski sürüm bu tabloyu kullanmaz. Tabloyu silmek veya
veritabanını geçmişe almak gerekmez. Yeni kullanıcı yazılarını koruyun.
