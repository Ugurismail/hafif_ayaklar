# Login rate limiting

Prepared on the draft and security branch. Deployment is pending. Migration 0071
follows 0070_pdf_export_job and adds a separate table. See release_security.md
before updating a server. The middleware runs locally. In production it stays
off and emits core.W010 on check --deploy until the proxy chain is verified.

## Scope and behavior

- Public login and the configured Django admin login share the same budgets.
  Middleware resolves view names, not a hardcoded admin URL. It runs after CSRF
  validation and before credential validation/password hashing.
- A client network gets 60 attempts per 300 seconds; one normalized username
  from that network gets 10. Both successful and failed attempts count. Changing
  cookies, username casing or the server worker does not reset these counters.
- IPv4 uses one address, IPv4-mapped IPv6 is canonicalized to IPv4, native IPv6
  groups by /64 to limit address rotation. NFKC, trim and casefold normalize the
  username. MySQL collation aliases beyond this normalization are still bounded
  by the shared network budget.
- There is no global account lock. An attacker on another network cannot lock
  out the owner everywhere. People sharing one NAT or IPv6 /64 share the network
  budget; this is an explicit tradeoff, not perfect client identification.
- The window starts at the first attempt. Denied requests do not extend it.
  The response is HTTP 429 with Retry-After, no-store and a Turkish wait page.
  Existing sessions, reading pages, logout and GET login are not throttled.
- Unknown accounts receive the same limiting behavior. Passwords and raw
  usernames/IPs are never stored in the counter table. Keys are scope-separated
  HMAC-SHA256 digests using SECRET_KEY. Key rotation resets the effective budgets.
- Counter/IP-resolution errors return a generic 503 with Retry-After: they never
  silently disable protection. Error logs contain no submitted fields or headers.

## Shared database, expiry and concurrency

Migration 0071 adds LoginRateLimitBucket (digest primary key, attempts, indexed
expiry). No new production package, Redis service or LocMemCache is required.
The IP bucket is charged first so changing usernames cannot create unbounded
account buckets from one network during a window.

Creation commits before the row-lock transaction. This avoids a MySQL duplicate
insert/shared-lock deadlock reproduced in the first concurrency test. The short
transaction locks the bucket, checks expiry/limit, then increments. Password
hashing happens outside the transaction. A cleanup race retries up to 3 times;
continued failure rejects the attempt. This uses Django's normal read-committed
MySQL configuration; the current app does not use ATOMIC_REQUESTS.

Expired records can be reused, but cold records require maintenance. Run daily
in the production Web virtualenv after deployment:

```sh
cd /home/uia1/hafifAyaklar
/home/uia1/.virtualenvs/hafifAyaklar-v11/bin/python manage.py cleanup_login_rate_limits
```

The command deletes only expired counters in batches of 500 and rechecks expiry
when deleting. It does not delete accounts, active budgets or sessions. Check the scheduled
task's first log after installation. Expiry alone does not delete rows.

## Proxy trust and rollout gate

Do not deploy until the actual request path is confirmed. Confirm whether Cloudflare proxying is enabled for each hostname.

- Local/direct traffic: LOGIN_CLIENT_IP_SOURCE=remote_addr (local default).
  All arbitrary forwarded headers are ignored.
- PythonAnywhere: LOGIN_CLIENT_IP_SOURCE=pythonanywhere (hosted default).
  Only its overwritten X-Real-IP identifies the load balancer's upstream peer.
  Missing/invalid values fail closed, not back to the shared load balancer IP.
- For this hosted site set LOGIN_CLIENT_IP_SOURCE=pythonanywhere and
  LOGIN_TRUST_CLOUDFLARE=True. Cloudflare edge IPs are shared by many zones.
  When enforcement is on, both login forms require HTTPS, a Cloudflare peer,
  a matching site-specific header and a valid non-edge visitor address. A
  failed check returns 503 before authentication and consumes no counters.
  This applies only to login submissions. Other routes, analytics and origin
  access in general are outside this protection.
- Review Workers, stacked proxies, header removal and Pseudo IPv4 settings
  before rollout. Keep the bundled Cloudflare networks current.

### Site-specific login header

Keep Full (strict) TLS enabled. Set a request header transform on the intended
HTTPS hostname for the public and configured admin login paths. For this site
the filter is `(http.host eq "hafifayaklar.com" and ssl and ends_with(http.request.uri.path, "/login/"))`.
Use **Set static** to overwrite X-Hafif-Origin-Token with a dedicated random
32-byte value represented by 64 lowercase hexadecimal characters. Restrict
access to Cloudflare rules, where authorized readers can see this value.
Keep the token out of logs, screenshots, shell history and source control.
Treat it as a replayable shared secret. Prefer dedicated per-zone client
certificates if the host supports mutual TLS. Full (strict) alone validates
the server certificate and does not identify the connecting Cloudflare zone.

1. Back up the private environment file. Configure LOGIN_ORIGIN_TOKEN_SHA256
   with the lowercase SHA-256 hex digest of the **ASCII token text** without
   whitespace. Do not decode the hex token to bytes before hashing.
2. Keep LOGIN_RATE_LIMIT_PROXY_VERIFIED=False. Run Django checks and reload.
   In this mode login is unchanged and no counters are reserved. core.W010
   is expected. A malformed configured digest produces core.E013.
3. Open both login forms and try ordinary sign-ins on separate networks.
   Look for fresh `Login origin check: login GET origin-verified` and POST
   records, also for `admin:login`. Only CSRF-accepted POSTs reach this check.
   Investigate missing/invalid tokens, direct peers, edge addresses, missing
   configuration or insecure connections before enabling enforcement.
   These categories contain no request values and cannot count unique users.
4. After verification, set LOGIN_RATE_LIMIT_PROXY_VERIFIED=True, run
   `manage.py check --deploy` and reload. Confirm both forms work, verify
   independent network counters with normal tests and check the daily cleanup.
   Never stress test production. For rollback set the flag back to False
   and reload before disabling the header or rotating the secret. This
   disables Django throttling during verification. Repeat checks after rotation.

## Remaining limits

This is not a DDoS shield, MFA or a global defense against distributed password
guessing. Many attacker networks can each consume their own budget. Edge rules,
account recovery/MFA and supported Django migration remain separate work.
Signup, exports and other expensive endpoints need their own policies. SEC-07
is not closed in production until proxy configuration and deployment are verified.

## Primary references

- https://developers.cloudflare.com/fundamentals/security/protect-your-origin-server/
- https://developers.cloudflare.com/rules/transform/request-header-modification/create-dashboard/
- https://help.pythonanywhere.com/pages/WebAppClientIPAddresses
- https://developers.cloudflare.com/fundamentals/reference/http-headers/
- https://www.cloudflare.com/ips-v4/
- https://www.cloudflare.com/ips-v6/
- https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html
