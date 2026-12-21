# Zaxira nusxalar: lokal + Backblaze B2 (server tashqarisida)

`backup` xizmati (`deploy/docker-compose.shared.yml`) har kuni soat **03:00** da (Toshkent vaqti):

1. `pg_dump` → `backups/pizzashop-<vaqt>.dump` (serverda, 14 kun saqlanadi);
2. `age` bilan **shifrlaydi** (serverda faqat ochiq kalit bor, ochish kaliti faqat sizda);
3. Backblaze B2 ga yuklaydi: `daily/…dump.age`, oyning 1-kuni qo'shimcha `monthly/…dump.age`;
4. **Yakshanba** kuni oxirgi zaxirani vaqtinchalik bazaga tiklab ko'radi va B2 dagi nusxani yuklab olib,
   yuborilgani bilan solishtiradi (sha256). Natija Telegram monitoring guruhiga (`TELEGRAM_ALERT_CHAT_ID`) keladi.

Biror qadam ishlamasa, darhol Telegram'ga ❌ xabar keladi.

Serverdagi kalitlarda **o'chirish huquqi yo'q**. Eski fayllarni B2 ning o'zi o'chiradi (Lifecycle Rules), shuning
uchun server buzib kirilsa ham zaxiralarni o'chirib bo'lmaydi.

---

## 1. Shifrlash kalitini yaratish (bir marta)

Serverda:

```sh
docker run --rm alpine sh -c "apk add -q age && age-keygen"
```

Chiqqan natija:

```
# public key: age1qyqsz...           ← OCHIQ kalit: serverdagi .env ga
AGE-SECRET-KEY-1QX...                 ← YOPIQ kalit: faqat o'zingizda!
```

- **`AGE-SECRET-KEY-…`** qatorini parol menejeriga yoki qog'ozga yozib, xavfsiz joyda saqlang.
  **U yo'qolsa, zaxiralarni hech kim, hatto siz ham ocha olmaysiz.** Uni serverga, git'ga yoki chatga qo'ymang.
- `age1…` qatorini serverdagi `.env` ga `BACKUP_AGE_RECIPIENT=` qilib yozing.

## 2. Serverdagi `.env` ga qo'shish

```
BACKUP_AGE_RECIPIENT=age1...
B2_BUCKET=pizzashop-backup-2026
B2_ENDPOINT=s3.us-east-005.backblazeb2.com
B2_REGION=us-east-005
B2_WRITE_KEY_ID=...      # pizzashop-server-write (Write Only) → keyID
B2_WRITE_KEY=...         #                                     → applicationKey
B2_READ_KEY_ID=...       # pizzashop-server-read  (Read Only)  → keyID
B2_READ_KEY=...          #                                     → applicationKey
BACKUP_HOUR=3
```

`TELEGRAM_BOT_TOKEN` va `TELEGRAM_ALERT_CHAT_ID` allaqachon bo'lsa, ogohlantirishlar o'zi ishlaydi.

## 3. B2 da eski fayllarni avtomatik o'chirish (Lifecycle Rules)

Backblaze → **Buckets** → `pizzashop-backup-2026` → **Lifecycle Settings** → **Use custom lifecycle rules**:

| File Path (prefix) | Days Till Hide | Days Till Delete |
|---|---|---|
| `daily/`   | 30  | 1 |
| `monthly/` | 365 | 1 |

Natijada so'nggi 30 kunlik har kungi zaxira va so'nggi 12 oylik har oylik zaxira saqlanadi.

## 4. Ishga tushirish va birinchi tekshiruv

Kod `main` ga chiqqach (deploy avtomatik), serverda:

```sh
cd /opt/pizzashop
C="docker compose -f deploy/docker-compose.shared.yml --project-directory ."
$C up -d backup                        # .env dagi yangi qiymatlar bilan qayta ishga tushadi
$C exec backup pizzashop-backup once   # hozir bitta zaxira (lokal + B2)
$C exec backup pizzashop-backup check  # tiklash testi + B2 dagi nusxani tekshirish
$C logs --tail 30 backup
```

Backblaze sahifasida `daily/` papkasida `.dump.age` fayli paydo bo'lishi kerak.

## 5. Zaxiradan tiklash (favqulodda)

1. Backblaze sahifasidan (yoki `rclone` bilan) kerakli `…dump.age` faylini yuklab oling.
2. Yopiq kalitni `key.txt` fayliga yozib, faylni oching:
   ```sh
   docker run --rm -v "$PWD:/w" -w /w alpine sh -c "apk add -q age && age -d -i key.txt -o pizzashop.dump pizzashop-XXXX.dump.age"
   ```
3. Bazaga tiklang (**diqqat: hozirgi ma'lumotlar o'rniga yoziladi**):
   ```sh
   $C stop web bot courierbot scheduler
   $C exec -T db pg_restore -U pizzashop -d pizzashop --clean --if-exists --no-owner < pizzashop.dump
   $C up -d
   ```
4. `key.txt` ni darhol o'chiring.

Yopiq kalit to'g'ri saqlanganini bilish uchun buni birinchi zaxiradan keyin **bir marta sinab ko'ring**:
1-2-qadamlarni bajarib, fayl ochilsa yetarli.
