"""
Ommaviy oferta va Maxfiylik siyosati — BOSHLANG'ICH QORALAMA (yurist ko'rib chiqishi shart).
Kvadrat qavsdagi [ ... ] joylarni kompaniya ma'lumotlari bilan to'ldiring (admin panel → Huquqiy hujjatlar).
Bu matnlar faqat bir marta, migratsiya orqali bazaga yoziladi (apps/core/migrations/0010_legal_pages_seed.py);
keyingi o'zgarishlar admin panelda qilinadi.
"""

OFFER_TITLE_UZ = "Ommaviy oferta (taom buyurtma qilish va yetkazib berish shartlari)"
OFFER_TITLE_RU = "Публичная оферта (условия заказа и доставки еды)"

PRIVACY_TITLE_UZ = "Maxfiylik siyosati (shaxsga doir ma'lumotlarni qayta ishlash)"
PRIVACY_TITLE_RU = "Политика конфиденциальности (обработка персональных данных)"

OFFER_UZ = """\
Ushbu hujjat [Kompaniya nomi] (STIR: [STIR], manzil: [Yuridik manzil]; keyingi o'rinlarda — "Sotuvchi") tomonidan \
O'zbekiston Respublikasi Fuqarolik kodeksining 367-moddasiga muvofiq e'lon qilingan ommaviy ofertadir. \
Saytda, Telegram bot yoki Telegram Mini App orqali buyurtma berish ushbu shartlarni to'liq qabul qilish (aksept) \
hisoblanadi (Fuqarolik kodeksining 370-moddasi).

## 1. Atamalar
- Mijoz — buyurtma beruvchi jismoniy shaxs.
- Buyurtma — Mijoz tanlagan taomlar, yetkazib berish usuli va to'lov usuli.
- Keshbek (bonus) — Sotuvchi tomonidan beriladigan, keyingi buyurtmalarda chegirma sifatida ishlatiladigan ballar.

## 2. Buyurtma berish
- Buyurtma berish uchun Mijoz telefon raqamini SMS kod orqali tasdiqlaydi.
- Mijoz kiritgan ma'lumotlar (ism, telefon, manzil) to'g'riligi uchun o'zi javobgar.
- Buyurtma ish vaqtida qabul qilinadi. Oldindan buyurtma kamida 30 daqiqa keyingi vaqtga beriladi.
- Taom stop-listda bo'lsa (masalliq tugagan), Sotuvchi Mijozga xabar beradi va almashtirish yoki bekor qilishni taklif qiladi.

## 3. Narx va to'lov
- Narxlar so'mda, buyurtma berish paytida saytda ko'rsatilgan narx amal qiladi. Narx har doim serverda qayta hisoblanadi.
- Yetkazib berish narxi masofaga qarab hisoblanadi va buyurtma tasdiqlanishidan oldin ko'rsatiladi.
- To'lov usullari: naqd pul (kuryerga yoki kassada), bank kartasiga o'tkazma, Click.
- Karta yoki Click orqali to'lovda buyurtma to'lov tasdiqlangandan keyin tayyorlana boshlaydi. \
30 daqiqa ichida to'lanmagan buyurtma avtomatik bekor qilinadi.

## 4. Yetkazib berish
- Yetkazib berish vaqti taxminiy bo'lib, ob-havo va yo'l holatiga qarab o'zgarishi mumkin.
- Kuryer manzilga yetib kelgach, Mijoz bilan bog'lanadi. Mijoz bilan bog'lanib bo'lmasa, kuryer 10 daqiqa kutadi.
- Mijoz olib ketish yoki restoranda stol band qilish usulini ham tanlashi mumkin.

## 5. Bekor qilish va qaytarish
- Oshxona tayyorlashni boshlamaguncha Mijoz buyurtmani saytda o'zi bekor qilishi mumkin.
- Tayyorlash boshlangandan keyin bekor qilish faqat telefon orqali, Sotuvchi bilan kelishilgan holda amalga oshiriladi.
- Bekor qilingan buyurtma uchun ishlatilgan keshbek va promokod Mijozga qaytariladi. \
Oldindan to'langan summa [N] ish kuni ichida Mijoz to'lagan usul bilan qaytariladi.
- Taom sifati yoki tarkibi buyurtmaga mos kelmasa, Mijoz buyurtma olingan kunning o'zida [Telefon] orqali murojaat qiladi. \
Sotuvchi taomni almashtiradi yoki pulni qaytaradi ("Iste'molchilarning huquqlarini himoya qilish to'g'risida"gi Qonun).

## 6. Keshbek, promokod va aksiyalar
- Keshbek yetkazilgan buyurtma summasidan foizda hisoblanadi va keyingi buyurtmalarda chegirma sifatida ishlatiladi.
- Keshbek bilan buyurtma summasining belgilangan foizigacha to'lash mumkin. Keshbek naqd pulga almashtirilmaydi va \
boshqa shaxsga o'tkazilmaydi.
- Promokod va aksiyalarning shartlari (muddati, foydalanish soni) ularning o'zida ko'rsatiladi.
- Mijoz profilini o'chirsa, keshbek balansi ham o'chadi.

## 7. Javobgarlik
- Sotuvchi taomlar sifati va sanitariya talablariga rioya qilinishi uchun javobgar.
- Mijoz noto'g'ri manzil yoki telefon ko'rsatgani sababli yetkazilmagan buyurtma uchun Sotuvchi javobgar emas.
- Allergiya bo'yicha ma'lumot taom tarkibida ko'rsatilgan. Savollar bo'lsa, buyurtmadan oldin murojaat qiling.

## 8. Nizolarni hal qilish
Nizolar muzokaralar yo'li bilan, kelishuvga erishilmasa O'zbekiston Respublikasi qonunchiligiga muvofiq \
sud tartibida hal qilinadi.

## 9. Sotuvchi rekvizitlari
- [Kompaniya nomi]
- STIR: [STIR]
- Manzil: [Yuridik manzil]
- Bank: [Bank nomi], h/r: [Hisob raqami], MFO: [MFO]
- Telefon: [Telefon], e-mail: [E-mail]
"""

PRIVACY_UZ = """\
Ushbu siyosat [Kompaniya nomi] (keyingi o'rinlarda — "Biz") sayt, Telegram bot va Telegram Mini App orqali \
to'playdigan shaxsga doir ma'lumotlarni qanday qayta ishlashini tushuntiradi. Biz O'zbekiston Respublikasining \
"Shaxsga doir ma'lumotlar to'g'risida"gi Qonuniga (O'RQ-547) amal qilamiz. Saytdan foydalanish va buyurtma berish \
orqali siz ushbu siyosatga rozilik bildirasiz.

## 1. Qanday ma'lumotlarni to'playmiz
- Ism, telefon raqami (SMS kod bilan tasdiqlanadi), xohishga ko'ra email, jinsi va tug'ilgan sana.
- Yetkazib berish manzili va xaritadagi koordinatalar, podyezd, qavat, xonadon, kuryer uchun izoh.
- Telegram ID va username (Telegram orqali kirsangiz), Google akkaunt identifikatori (Google orqali kirsangiz).
- Buyurtmalar tarixi, baholar va sharhlar, sevimli taomlar, keshbek tarixi.
- Texnik ma'lumotlar: IP manzil, brauzer turi, kirish vaqti (xavfsizlik va firibgarlikdan himoya uchun).
- Kuryerlar uchun: ish paytida GPS joylashuvi (faqat Online holatida).

## 2. Nima uchun ishlatamiz
- Buyurtmani qabul qilish, tayyorlash va yetkazib berish, siz bilan bog'lanish.
- Soxta buyurtmalardan himoya (telefonni SMS orqali tasdiqlash).
- Keshbek, tug'ilgan kun chegirmasi va aksiyalar.
- Buyurtma holati haqida xabar yuborish (Telegram, brauzer bildirishnomalari).
- Hisob-kitob va qonunchilikda talab qilinadigan hisobotlar.

## 3. Kimlarga beriladi
Ma'lumotlaringiz sotilmaydi. Faqat xizmat ko'rsatish uchun zarur bo'lgan hajmda quyidagilarga uzatiladi:
- Kuryer: ismingiz, telefon va manzil (faqat sizning buyurtmangiz yetkazilayotgan vaqtda).
- Eskiz.uz: SMS tasdiqlash kodini yuborish uchun telefon raqami.
- Telegram: bot orqali xabar yuborish uchun.
- Google: "Google bilan kirish" tanlansa.
- OpenStreetMap: manzilni xaritada tanlaganingizda xarita plitkalari yuklanadi.
- Davlat organlari: faqat qonunda belgilangan hollarda.

## 4. Qayerda va qancha saqlanadi
- Ma'lumotlar [O'zbekiston Respublikasi hududida joylashgan serverlarda] saqlanadi.
- Profil ma'lumotlari — profilni o'chirguningizcha.
- Tugagan buyurtmalardagi manzil, koordinatalar va izoh — 1 yil, keyin avtomatik o'chiriladi. \
Buyurtma summasi va tarkibi hisob-kitob uchun qoladi.
- Kirish jurnallari (IP, brauzer) — 90 kun. Kuryerning GPS joylashuvi — 7 kun.
- Zaxira nusxalar shifrlangan holda saqlanadi va muddati o'tgach o'chiriladi.

## 5. Huquqlaringiz
- Ma'lumotlaringizni ko'rish va tuzatish: shaxsiy kabinetda.
- Profilni o'chirish: kabinet → "Profilimni o'chirish". Profil darhol o'chiriladi, buyurtmalar esa ismingiz, \
telefoningiz va manzilingizsiz (anonim) holda qoladi.
- Rozilikni qaytarib olish va savollar: [E-mail] yoki [Telefon].

## 6. Xavfsizlik
Ulanish HTTPS orqali shifrlanadi. Xodimlar parollari faqat xesh ko'rinishida saqlanadi. Har bir xodim faqat o'z \
vazifasi uchun kerakli ma'lumotni ko'radi, xodimlarning muhim harakatlari o'zgartirib bo'lmaydigan jurnalga yoziladi.

## 7. O'zgarishlar
Siyosat o'zgarsa, yangi versiya shu sahifada e'lon qilinadi va keyingi buyurtmangizda unga rozilik so'raladi.

Operator: [Kompaniya nomi], STIR: [STIR], manzil: [Yuridik manzil], telefon: [Telefon], e-mail: [E-mail].
"""

OFFER_RU = """\
Настоящий документ является публичной офертой [Название компании] (ИНН: [ИНН], адрес: [Юридический адрес]; \
далее — «Продавец») в соответствии со статьёй 367 Гражданского кодекса Республики Узбекистан. Оформление заказа \
на сайте, в Telegram-боте или Telegram Mini App означает полное принятие (акцепт) этих условий (статья 370 ГК РУз).

## 1. Термины
- Клиент — физическое лицо, оформляющее заказ.
- Заказ — выбранные Клиентом блюда, способ доставки и способ оплаты.
- Кешбэк (бонусы) — баллы Продавца, которые используются как скидка в следующих заказах.

## 2. Оформление заказа
- Для заказа Клиент подтверждает номер телефона SMS-кодом.
- Клиент отвечает за правильность указанных данных (имя, телефон, адрес).
- Заказы принимаются в рабочее время. Предзаказ — не ранее чем через 30 минут.
- Если блюдо в стоп-листе, Продавец сообщит Клиенту и предложит замену или отмену.

## 3. Цена и оплата
- Цены в сумах; действует цена, указанная на сайте в момент заказа. Цена всегда пересчитывается на сервере.
- Стоимость доставки зависит от расстояния и показывается до подтверждения заказа.
- Способы оплаты: наличными (курьеру или в кассе), перевод на банковскую карту, Click.
- При оплате картой или Click заказ начинают готовить после подтверждения оплаты. \
Заказ, не оплаченный в течение 30 минут, отменяется автоматически.

## 4. Доставка
- Время доставки ориентировочное и может меняться из-за погоды и дорожной ситуации.
- По прибытии курьер связывается с Клиентом; если связаться не удаётся, курьер ждёт 10 минут.
- Клиент также может выбрать самовывоз или бронирование стола.

## 5. Отмена и возврат
- Пока кухня не начала готовить, Клиент может отменить заказ на сайте сам.
- После начала приготовления отмена возможна только по телефону, по согласованию с Продавцом.
- При отмене использованный кешбэк и промокод возвращаются. Предоплата возвращается в течение [N] рабочих дней \
тем же способом.
- Если качество или состав блюда не соответствуют заказу, Клиент обращается в день получения по [Телефон]. \
Продавец заменит блюдо или вернёт деньги (Закон «О защите прав потребителей»).

## 6. Кешбэк, промокоды и акции
- Кешбэк начисляется в процентах от суммы доставленного заказа и используется как скидка в следующих заказах.
- Кешбэком можно оплатить заказ до установленного процента. Кешбэк не обменивается на деньги и не передаётся.
- Условия промокодов и акций указаны в них самих.
- При удалении профиля баланс кешбэка аннулируется.

## 7. Ответственность
- Продавец отвечает за качество блюд и соблюдение санитарных норм.
- Продавец не отвечает за недоставку из-за неверно указанного адреса или телефона.
- Информация об аллергенах указана в составе блюд; при вопросах обратитесь до заказа.

## 8. Разрешение споров
Споры решаются путём переговоров, а при недостижении согласия — в судебном порядке по законодательству \
Республики Узбекистан.

## 9. Реквизиты Продавца
- [Название компании]
- ИНН: [ИНН]
- Адрес: [Юридический адрес]
- Банк: [Название банка], р/с: [Расчётный счёт], МФО: [МФО]
- Телефон: [Телефон], e-mail: [E-mail]
"""

PRIVACY_RU = """\
Настоящая политика объясняет, как [Название компании] (далее — «Мы») обрабатывает персональные данные, собранные \
через сайт, Telegram-бот и Telegram Mini App. Мы соблюдаем Закон Республики Узбекистан «О персональных данных» \
(ЗРУ-547). Пользуясь сайтом и оформляя заказ, вы соглашаетесь с этой политикой.

## 1. Какие данные мы собираем
- Имя, номер телефона (подтверждается SMS-кодом), по желанию — email, пол и дата рождения.
- Адрес доставки и координаты на карте, подъезд, этаж, квартира, комментарий для курьера.
- Telegram ID и username (при входе через Telegram), идентификатор Google (при входе через Google).
- История заказов, оценки и отзывы, избранные блюда, история кешбэка.
- Технические данные: IP-адрес, тип браузера, время входа (для безопасности и защиты от мошенничества).
- Для курьеров: GPS-местоположение во время работы (только в статусе Online).

## 2. Для чего мы их используем
- Приём, приготовление и доставка заказа, связь с вами.
- Защита от фиктивных заказов (подтверждение телефона по SMS).
- Кешбэк, скидка в день рождения и акции.
- Уведомления о статусе заказа (Telegram, уведомления браузера).
- Учёт и отчётность, требуемая законодательством.

## 3. Кому передаются
Мы не продаём ваши данные. Они передаются только в объёме, необходимом для оказания услуги:
- Курьеру: имя, телефон и адрес (только во время доставки вашего заказа).
- Eskiz.uz: номер телефона для отправки SMS-кода.
- Telegram: для отправки сообщений ботом.
- Google: если выбран «Вход через Google».
- OpenStreetMap: при выборе адреса на карте загружаются фрагменты карты.
- Государственным органам: только в случаях, предусмотренных законом.

## 4. Где и сколько хранятся
- Данные хранятся [на серверах, расположенных на территории Республики Узбекистан].
- Данные профиля — до удаления профиля.
- Адрес, координаты и комментарий в завершённых заказах — 1 год, затем удаляются автоматически. \
Сумма и состав заказа сохраняются для учёта.
- Журналы входа (IP, браузер) — 90 дней. GPS-местоположение курьера — 7 дней.
- Резервные копии хранятся в зашифрованном виде и удаляются по истечении срока.

## 5. Ваши права
- Просмотр и исправление данных: в личном кабинете.
- Удаление профиля: кабинет → «Удалить мой аккаунт». Профиль удаляется сразу, заказы остаются без вашего имени, \
телефона и адреса (анонимно).
- Отзыв согласия и вопросы: [E-mail] или [Телефон].

## 6. Безопасность
Соединение шифруется по HTTPS. Пароли сотрудников хранятся только в виде хешей. Каждый сотрудник видит только \
данные, нужные для его работы; важные действия сотрудников записываются в неизменяемый журнал.

## 7. Изменения
При изменении политики новая версия публикуется на этой странице, и при следующем заказе запрашивается согласие с ней.

Оператор: [Название компании], ИНН: [ИНН], адрес: [Юридический адрес], телефон: [Телефон], e-mail: [E-mail].
"""
